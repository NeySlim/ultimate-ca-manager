"""
Remote code signing (#537)
/api/v2/code-signing - profiles, the API keys bound to them, signatures and their journal

Only an API key bound to a profile signs. The file never reaches UCM: its Authenticode digest does.
"""
import base64
import binascii
import logging
import re
import uuid
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, request
from cryptography.hazmat.primitives import hashes
from sqlalchemy import or_

from auth import api_key_networks
from auth.session_reverify import confirm_account_holder
from auth.unified import AuthManager, require_auth
from models import APIKey, db
from models.code_signing import PENDING, SIGNED, CodeSignature, CodeSigningProfile, CodeSigningProfileKey
from services import code_signing
from services.audit_service import AuditService
from services.code_signing import authenticode, journal, profiles
from services.code_signing.errors import CertificateRefused, CodeSigningError, ContentRefused, TimestampFailed
from utils.datetime_utils import to_naive_utc
from utils.db_transaction import safe_commit
from utils.json_body import optional_json_object
from utils.pagination import paginate, parse_request_pagination
from utils.request_fields import CHECKED, CHECKED_SECRET, Body, Field, accepts, number
from utils.response import created_response, error_response, success_response
from utils.serial_format import canonical_serial
from utils.trusted_proxy import client_ip

logger = logging.getLogger(__name__)

bp = Blueprint('code_signing_v2', __name__, url_prefix='/api/v2/code-signing')

KEY_MAX_DAYS = 365
FILE_NAME_MAX = 255
# A request of MAX_REQUEST_BYTES in base64, with its line breaks
_REQUEST_CHARS = authenticode.MAX_REQUEST_BYTES * 3 // 2
_NOT_LINKED = 'This API key is not bound to this code signing profile'


def _actor():
    return g.current_user.username


def _refusal(exc):
    return error_response(str(exc), exc.status, details={'reason': exc.reason})


def _profile_or_404(profile_id):
    profile = db.session.get(CodeSigningProfile, profile_id)
    return (profile, None) if profile else (None, error_response('Code signing profile not found', 404))


def _name_taken():
    return error_response('A code signing profile already has this name', 409, details={'reason': 'name_taken'})


def _audit(action, profile, details):
    AuditService.log_action(action=action, resource_type='code_signing_profile', resource_id=str(profile['id']),
                            resource_name=profile['name'], details=details, success=True)


def _summary(shown):
    return (f"certificate {shown['certificate_refid']}, {'/'.join(shown['digest_algorithms'])}, "
            f"{'/'.join(shown['file_types'])}, {shown['hourly_quota']} an hour, "
            f"timestamp {'always' if shown['timestamp'] else 'none'}, "
            f"{'enabled' if shown['enabled'] else 'disabled'}")


# ---- Profiles ---------------------------------------------------------------------

@bp.route('/profiles', methods=['GET'])
@require_auth(['read:code_signing'])
def list_profiles():
    """Every profile, with its certificate, its keys and what should be fixed"""
    rows = CodeSigningProfile.query.order_by(CodeSigningProfile.name).all()
    return success_response(data=[profiles.describe(p) for p in rows], meta={'total': len(rows)})


@bp.route('/profiles/<int:profile_id>', methods=['GET'])
@require_auth(['read:code_signing'])
def get_profile(profile_id):
    """One profile"""
    profile, missing = _profile_or_404(profile_id)
    return missing or success_response(data=profiles.describe(profile))


@bp.route('/profiles', methods=['POST'])
@require_auth(['write:code_signing'])
@accepts(profiles.BODY)
def create_profile():
    """Create a profile. From then on the private key of its certificate leaves UCM by no route."""
    data, refused = optional_json_object()
    if refused:
        return refused
    for field in ('name', 'certificate_refid'):
        if field not in data:
            return error_response(f'{field} is required', 400, details={'reason': 'missing_field', 'field': field})
    behind = profiles.older_nodes()
    if behind:
        return error_response(
            'The private key of a profile is kept inside UCM only once every node runs 3.17 or later; still on '
            f'an older version: {", ".join(behind)}. Create this profile once the upgrade is complete.', 409,
            details={'reason': 'older_nodes', 'nodes': behind})
    if profiles.name_taken(data['name']):
        return _name_taken()
    try:
        profiles.check_certificate(data['certificate_refid'].strip())
    except profiles.ProfileRefused as exc:
        return _refusal(exc)
    profile = profiles.new_profile({k: v for k, v in data.items() if k in profiles.FIELDS}, _actor())
    db.session.add(profile)
    ok, err = safe_commit(logger, 'Failed to create the code signing profile', on_conflict=_name_taken)
    if not ok:
        return err
    shown = profiles.describe(profile)
    _audit('code_signing_profile_created', shown, 'Created code signing profile: ' + _summary(shown))
    return created_response(data=shown, message='Code signing profile created')


@bp.route('/profiles/<int:profile_id>', methods=['PUT'])
@require_auth(['write:code_signing'])
@accepts(profiles.BODY)
def update_profile(profile_id):
    """Change the fields sent; the others keep their value"""
    data, refused = optional_json_object()
    if refused:
        return refused
    profile, missing = _profile_or_404(profile_id)
    if missing:
        return missing
    if 'name' in data and profiles.name_taken(data['name'], but=profile.id):
        return _name_taken()
    was = profile.certificate_refid
    refid = (data.get('certificate_refid') or was).strip()
    if refid != was:
        try:
            profiles.check_certificate(refid)
        except profiles.ProfileRefused as exc:
            return _refusal(exc)
    profiles.write(profile, data)
    profile.updated_by = _actor()
    ok, err = safe_commit(logger, 'Failed to update the code signing profile', on_conflict=_name_taken)
    if not ok:
        return err
    shown = profiles.describe(profile)
    _audit('code_signing_profile_updated', shown, 'Updated code signing profile: ' + _summary(shown)
           + (f'; no longer {profiles.freed(was)}' if refid != was else ''))
    return success_response(data=shown, message='Code signing profile updated')


@bp.route('/profiles/<int:profile_id>', methods=['DELETE'])
@require_auth(['write:code_signing'])
def delete_profile(profile_id):
    """Delete a profile and revoke its keys. Its signatures stay in the journal under its name, and the
    private key of its certificate can be exported again."""
    profile, missing = _profile_or_404(profile_id)
    if missing:
        return missing
    was, refid = {'id': profile.id, 'name': profile.name}, profile.certificate_refid
    revoked = profiles.remove_profile(profile)
    ok, err = safe_commit(logger, 'Failed to delete the code signing profile')
    if not ok:
        return err
    _audit('code_signing_profile_deleted', was, f'Deleted code signing profile; {revoked} API key(s) revoked; '
           + profiles.freed(refid))
    return success_response(data={'revoked_keys': revoked}, message='Code signing profile deleted')


@bp.route('/profiles/<int:profile_id>/keys', methods=['POST'])
@require_auth(['write:code_signing'], session_only=True)
@accepts(Body({'name': profiles.NAME, 'expires_days': number(1, KEY_MAX_DAYS, text=False),
               'allowed_networks': CHECKED, 'password': CHECKED_SECRET, 'code': CHECKED_SECRET}))
def create_profile_key(profile_id):
    """Create the API key of a CI: it signs with this profile and does nothing else. Shown once."""
    data, refused = optional_json_object()
    if refused:
        return refused
    profile, missing = _profile_or_404(profile_id)
    if missing:
        return missing
    for field in ('name', 'expires_days'):
        if field not in data:
            return error_response(f'{field} is required', 400, details={'reason': 'missing_field', 'field': field})
    try:
        networks = api_key_networks.parse(data.get('allowed_networks'))
    except ValueError as exc:
        return error_response(str(exc), 400, details={'reason': 'invalid_value', 'field': 'allowed_networks'})
    most = current_app.config.get('API_KEY_MAX_PER_USER', 10)
    held = sum(not k.is_expired for k in APIKey.query.filter_by(user_id=g.user_id, is_active=True))
    if held >= most:
        return error_response(f'Maximum {most} active API keys per user', 400, {'current': held, 'max': most})
    # Last: an authenticator code is spent by the check
    refused = confirm_account_holder(g.current_user, data)
    if refused:
        return refused
    shown = {'id': profile.id, 'name': profile.name}
    name, username, key_reference = data['name'].strip(), _actor(), str(uuid.uuid4())
    try:
        made = AuthManager().create_api_key(
            g.user_id, name, [profiles.PERMISSION], expires_days=int(data['expires_days']), allowed_networks=networks,
            beside=lambda key_hash: CodeSigningProfileKey(
                profile_id=shown['id'], key_hash=key_hash, key_reference=key_reference, created_by=username))
    except RuntimeError:
        return error_response('Failed to create the API key', 500)
    _audit('code_signing_key_created', shown, f'Created API key {name} (id {made["id"]}, reference {key_reference}), '
           f'until {made["expires_at"]}'
           + (f', allowed from {", ".join(networks)}' if networks else ''))
    return created_response(data={**made, 'key_reference': key_reference, 'profile_id': shown['id'],
                                  'profile_name': shown['name']},
                            message="API key created. Save it now: it won't be shown again")


# ---- Signing ----------------------------------------------------------------------

_SIGN_BODY = Body({
    'profile': Field('the name or the id of a profile', lambda v: profiles.is_name(v) or (
        isinstance(v, int) and not isinstance(v, bool) and v > 0)),
    'request': Field(f'the base64 of at most {authenticode.MAX_REQUEST_BYTES} bytes',
                     lambda v: isinstance(v, str) and 0 < len(v) <= _REQUEST_CHARS),
    'file_name': Field(f'a text of 1 to {FILE_NAME_MAX} printable characters',
                       lambda v: profiles.is_name(v, FILE_NAME_MAX)),
})


def _decoded(text):
    try:
        return base64.b64decode(re.sub(r'\s', '', text), validate=True)
    except (binascii.Error, ValueError):
        return None


class _Refused(Exception):
    def __init__(self, status, reason, message, retry_after=None, **details):
        super().__init__(message)
        self.status, self.reason, self.retry_after = status, reason, retry_after
        self.details = {'reason': reason, **details}


@bp.route('/sign', methods=['POST'])
@require_auth(['sign:code_signing'])
def sign():
    """Sign the Authenticode digest of a file with the profile the API key is bound to"""
    key = db.session.get(APIKey, g.api_key_id) if g.auth_method == 'api_key' and g.api_key_id else None
    link = profiles.link_of(key)
    known = {'key_reference': link.key_reference if link else None}
    if key:
        mark = known['key_reference'] or f'key {key.id}'
        caller = f'API key {key.id} ({key.name}){profiles.reference_suffix(key)}'
    else:
        mark, caller = f'user {g.user_id}', f'session of {_actor()}'
    try:
        return _sign(key, known)
    except _Refused as refused:
        logger.info('Code signature refused to %s: %s', caller, refused.reason)
        journal.audit_refusal(mark, caller, refused.reason, str(refused), known.get('profile_name'))
        answer, status = error_response(str(refused), refused.status, details=refused.details)
        if refused.retry_after:
            answer.headers['Retry-After'] = str(refused.retry_after)
        return answer, status


def _checked_body():
    data, malformed = optional_json_object()
    if malformed:
        raise _Refused(400, 'request', 'The request body must be a JSON object')
    bad = _SIGN_BODY.refusal(data)
    if bad:
        raise _Refused(400, 'request', bad[0], field=bad[1]['field'])
    for field in ('profile', 'request'):
        if field not in data:
            raise _Refused(400, 'request', f'{field} is required', field=field)
    content = _decoded(data['request'])
    if content is None:
        raise _Refused(400, 'request', 'request is not valid base64', field='request')
    return data, content


def _sign(key, known):
    if key is None:
        raise _Refused(403, 'api_key_required', 'Code is signed with an API key created from a code signing '
                                                'profile, never from a session')
    data, content = _checked_body()
    linked, profile = profiles.linked_profile_id(key), profiles.named(data['profile'])
    if linked is None or profile is None or profile.id != linked:
        # The same answer whether the profile exists or not
        raise _Refused(403, 'not_linked', _NOT_LINKED)
    known['profile_name'] = profile.name
    if not profile.enabled:
        raise _Refused(403, 'profile_disabled', 'This code signing profile is disabled')
    try:
        digest = authenticode.read_signing_request(content)
        if digest.kind not in profile.kinds:
            raise _Refused(403, 'file_type', f'This profile signs {", ".join(profile.kinds)} files, not {digest.kind}')
        if digest.algorithm not in profile.algorithms:
            raise _Refused(403, 'digest_algorithm',
                           f'This profile signs {", ".join(profile.algorithms)} digests, not {digest.algorithm}')
        # Checked before the line is opened: what cannot be signed costs no quota
        signer = code_signing.load_signer(profile.certificate_refid)
        if profile.timestamp:
            code_signing.timestamp_authority()
        options = {'timestamp': profile.timestamp, 'program_name': profile.program_name,
                   'program_url': profile.program_url}
        refid, name, file_name = profile.certificate_refid, profile.name, data.get('file_name')
        signature_id = journal.reserve(
            profile.id, certificate_refid=refid, file_type=digest.kind, digest_algorithm=digest.algorithm,
            digest=digest.value.hex(), file_name=file_name, key_reference=known['key_reference'],
            key_name=key.name, key_prefix=key.key_prefix,
            username=_actor(), client_ip=client_ip(), **_certificate_of(signer.certificate))
        try:
            signed = code_signing.sign_code(content, refid, **options)
        except CodeSigningError:
            journal.release(signature_id)
            raise
        line = journal.complete(
            signature_id, **_certificate_of(signed.certificate),
            timestamp_serial=str(signed.timestamp_serial) if signed.timestamp_serial is not None else None,
            timestamp_time=to_naive_utc(signed.timestamp_time) if signed.timestamp_time else None)
    except ContentRefused as exc:
        raise _Refused(400, exc.reason, str(exc), field='request') from None
    except CertificateRefused as exc:
        raise _Refused(409, exc.reason, str(exc)) from None
    except TimestampFailed as exc:
        raise _Refused(503, f'timestamp_{exc.reason}', f'{exc}. Nothing was signed') from None
    except journal.ProfileChanged:
        raise _Refused(409, 'profile_changed', 'The profile was changed meanwhile: try again') from None
    except journal.QuotaReached as exc:
        raise _Refused(429, 'quota', str(exc), retry_after=exc.retry_after) from None
    except journal.JournalUnavailable:
        raise _Refused(503, 'journal', 'The signature could not be recorded, so none is returned: try again') from None
    except _Refused:
        raise
    except Exception as exc:
        # The open line stays: a signature may have been made
        db.session.rollback()
        logger.error('Code signature failed: %s', type(exc).__name__, exc_info=True)
        raise _Refused(500, 'failed', 'The signature failed: see the server log') from None
    shown = line.to_dict()
    AuditService.log_action(
        action='code_signed', resource_type='code_signature', resource_id=str(signature_id), resource_name=name,
        details=f"Signed {shown['file_type']} {shown['digest_algorithm']}:{shown['digest']} with profile {name}, "
                f"certificate serial {shown['certificate_serial']}, API key {shown['key_name']} "
                f"(reference {shown['key_reference']}), timestamp {shown['timestamp_serial'] or 'none'}", success=True)
    return success_response(data={
        'signature': base64.b64encode(signed.cms).decode(),
        **{field: shown[field] for field in (
            'id', 'profile_name', 'file_type', 'digest_algorithm', 'digest', 'certificate_serial',
            'certificate_sha256', 'timestamp_serial', 'timestamp_time')}})


def _certificate_of(certificate):
    return {'certificate_serial': str(certificate.serial_number),
            'certificate_sha256': certificate.fingerprint(hashes.SHA256()).hex()}


# ---- Journal ----------------------------------------------------------------------

def _instant(text):
    """An ISO 8601 date or instant, and whether it is a whole day."""
    try:
        return to_naive_utc(datetime.fromisoformat(text.replace('Z', '+00:00'))), len(text) == 10
    except (ValueError, OverflowError):
        raise ValueError('an ISO 8601 date, as 2027-01-31 or 2027-01-31T08:00:00Z') from None


def _hexadecimal(text):
    found = text.replace(':', '').strip().lower()
    return found if re.fullmatch(r'[0-9a-f]{1,128}', found) else None


def _by_digest(text):
    found = _hexadecimal(text)
    if found is None:
        raise ValueError('a digest in hexadecimal')
    return CodeSignature.digest == found


def _by_certificate(text):
    found = _hexadecimal(text)
    serials = {canonical_serial(text)} | ({str(int(found, 16))} if found else set())
    return or_(CodeSignature.certificate_refid == text, CodeSignature.certificate_sha256 == (found or text),
               CodeSignature.certificate_serial.in_(serials))


def _by_state(text):
    if text not in (PENDING, SIGNED):
        raise ValueError(f'{PENDING} or {SIGNED}')
    return CodeSignature.state == text


def _since(text):
    return CodeSignature.requested_at >= _instant(text)[0]


def _until(text):
    at, whole_day = _instant(text)
    return CodeSignature.requested_at < at + timedelta(days=1) if whole_day else CodeSignature.requested_at <= at


_FILTERS = {
    'digest': _by_digest,
    'profile': lambda text: CodeSignature.profile_name == text,
    'certificate': _by_certificate,
    'key': lambda text: or_(CodeSignature.key_reference == text, CodeSignature.key_name == text),
    'state': _by_state,
    'since': _since,
    'until': _until,
}


@bp.route('/signatures', methods=['GET'])
@require_auth(['read:code_signing'])
def list_signatures():
    """The journal, newest first. Filters: digest, profile, certificate, key, state, since, until"""
    query = CodeSignature.query
    for name, text in request.args.items():
        if name in ('page', 'per_page'):
            continue
        if name not in _FILTERS:
            return error_response(f'Unknown filter: {name}. Accepted filters: {", ".join(_FILTERS)}', 400,
                                  details={'reason': 'unknown_field', 'field': name})
        try:
            query = query.filter(_FILTERS[name](text.strip()))
        except ValueError as exc:
            return error_response(f'{name} must be {exc}', 400, details={'reason': 'invalid_value', 'field': name})
    page, per_page = parse_request_pagination()
    found = paginate(query.order_by(CodeSignature.id.desc()), page, per_page)
    # Few lines stay unfinished: their index answers, and the others were signed
    total, pending = found['meta']['total'], query.filter(CodeSignature.state == PENDING).count()
    return success_response(data=[row.to_dict() for row in found['items']],
                            meta={**found['meta'], 'signed': max(0, total - pending), 'pending': pending})


@bp.route('/signatures/<int:signature_id>', methods=['GET'])
@require_auth(['read:code_signing'])
def get_signature(signature_id):
    """One line of the journal"""
    row = db.session.get(CodeSignature, signature_id)
    return success_response(data=row.to_dict()) if row else error_response('Signature not found', 404)

"""Code signing profiles: one certificate, what may be signed with it, and the API keys it accepts."""
import json
import logging

from sqlalchemy import or_

from models import APIKey, AuditLog, Certificate, db
from models.code_signing import CodeSignature, CodeSigningProfile, CodeSigningProfileKey
from services.code_signing import authenticode
from services.code_signing.errors import CertificateRefused, ContentRefused, TimestampFailed
from services.code_signing.signer import load_signer
from services.code_signing.timestamp import timestamp_authority
from services.cert import same_key
from utils.datetime_utils import utc_isoformat, utc_now
from utils.kept_keys import kept_message, key_digest
from utils.request_fields import BOOL, Body, Field, number, nullable

logger = logging.getLogger(__name__)

PERMISSION = 'sign:code_signing'
NAME_MAX = 100
MAX_HOURLY_QUOTA = 3600
ALGORITHMS = tuple(authenticode.DIGESTS)
KINDS = tuple(authenticode.KINDS)
# The first version that keeps the key of a profile inside UCM: an older node of the cluster exports it
KEPT_FROM = '3.17-dev'


def is_name(value, most=NAME_MAX):
    return isinstance(value, str) and 0 < len(value.strip()) <= most and value.isprintable()


def _some_of(values):
    return Field('a list of one or more of: ' + ', '.join(values), lambda v: (
        isinstance(v, list) and bool(v) and all(isinstance(i, str) and i in values for i in v)))


def _written(writer):
    """A text the engine can write in a signature, judged by the engine itself."""
    def fits(value):
        try:
            writer(value)
            return isinstance(value, str)
        except (ContentRefused, TypeError, AttributeError):
            return False
    return fits


NAME = Field(f'a text of 1 to {NAME_MAX} printable characters', is_name)
FIELDS = {
    'name': NAME,
    'certificate_refid': Field('the refid of a certificate', lambda v: is_name(v, 36)),
    'digest_algorithms': _some_of(ALGORITHMS),
    'file_types': _some_of(KINDS),
    'program_name': nullable(Field('a text of 1 to 256 characters', _written(authenticode.check_program_name))),
    'program_url': nullable(Field('an http or https URL', _written(authenticode.check_program_url))),
    'timestamp': BOOL,
    'hourly_quota': number(1, MAX_HOURLY_QUOTA, text=False),
    'enabled': BOOL,
}
READ_ONLY = ('id', 'certificate', 'warnings', 'keys', 'quota_used', 'created_at', 'created_by', 'updated_at',
             'updated_by')
BODY = Body(FIELDS, read_only=READ_ONLY)
DEFAULTS = {'digest_algorithms': ['sha256'], 'file_types': list(KINDS), 'program_name': None, 'program_url': None,
            'timestamp': True, 'hourly_quota': 60, 'enabled': True}


class ProfileRefused(Exception):
    """A profile that cannot be saved as asked; ``reason`` is a stable code."""

    def __init__(self, reason, message, status=400):
        super().__init__(message)
        self.reason, self.status = reason, status


def older_nodes():
    """The nodes of the cluster that would still export the key of a profile."""
    from auth import api_key_networks
    return api_key_networks.nodes_not_enforcing(since=KEPT_FROM)


def _serves_https(refid) -> bool:
    """Whether UCM's HTTPS serves *refid*, or a certificate of the same key."""
    from services.https_binding import get_bound_refid
    served = get_bound_refid()
    if not served or served == refid:
        return bool(served)
    rows = Certificate.query.filter(Certificate.refid.in_((served, refid))).all()
    return len(rows) == 2 and len({key_digest(row) for row in rows}) == 1


def check_certificate(refid):
    """ProfileRefused when *refid* cannot sign code now, or is the certificate of UCM's own HTTPS."""
    try:
        load_signer(refid)
    except CertificateRefused as exc:
        raise ProfileRefused(exc.reason, str(exc)) from None
    if _serves_https(refid):
        raise ProfileRefused('https_certificate', 'This certificate serves the HTTPS of UCM, which writes its key '
                                                  'to a file at each renewal. Choose another certificate', 409)


def write(profile, data):
    """Put the fields of *data*, already checked by BODY, on *profile*."""
    for field in FIELDS.keys() & data.keys():
        value = data[field]
        if field in ('digest_algorithms', 'file_types'):
            order = ALGORITHMS if field == 'digest_algorithms' else KINDS
            value = json.dumps([v for v in order if v in value])
        elif field in ('name', 'certificate_refid'):
            value = value.strip()
        setattr(profile, field, value)


def name_taken(name, but=None):
    return CodeSigningProfile.query.filter(
        CodeSigningProfile.name == name.strip(), CodeSigningProfile.id != (but or 0)).first() is not None


def named(value):
    """The profile *value* names, by its id (a number) or its name (a text)."""
    from utils.row_id import row_id
    if isinstance(value, str):
        return CodeSigningProfile.query.filter_by(name=value).first()
    found = row_id(value)
    return db.session.get(CodeSigningProfile, found) if found else None


def link_of(key):
    """The link of the API key *key* to its profile, None without one."""
    return CodeSigningProfileKey.query.filter_by(key_hash=key.key_hash).first() if key is not None else None


def linked_profile_id(key):
    link = link_of(key)
    return link.profile_id if link else None


def reference_suffix(key) -> str:
    """What an audit text adds to name the key of a profile for good; '' for any other key."""
    link = link_of(key)
    return f' (reference {link.key_reference})' if link else ''


def signs_code(key) -> bool:
    """Whether *key* was made for a profile, bound to it still or not (a restore may drop the link)."""
    try:
        made_for_it = PERMISSION in json.loads(key.permissions or '[]')
    except (TypeError, ValueError):
        made_for_it = False
    return made_for_it or linked_profile_id(key) is not None


def session_only(key):
    """403 when another API key asks to change *key*, which signs code: its owner or an administrator
    does it, signed in (#537). None otherwise."""
    from flask import g
    from utils.response import error_response
    if getattr(g, 'auth_method', None) != 'api_key' or not signs_code(key):
        return None
    return error_response('Only a signed-in session regenerates, renames or revokes the key of a code signing '
                          'profile', 403)


def _certificate(refid):
    row = Certificate.query.filter_by(refid=refid).first()
    shown = {'refid': refid, 'problem': None}
    if row is not None:
        shown.update(id=row.id, name=row.descr, subject=row.subject, serial_number=row.serial_number,
                     valid_to=utc_isoformat(row.valid_to))
    try:
        load_signer(refid)
    except CertificateRefused as exc:
        shown['problem'] = {'reason': exc.reason, 'message': str(exc)}
    return shown


def _keys(profile):
    links = {link.key_hash: link.key_reference for link in CodeSigningProfileKey.query.filter_by(profile_id=profile.id)}
    rows = APIKey.query.filter(APIKey.key_hash.in_(links)).order_by(APIKey.id) if links else ()
    return [{'id': key.id, 'key_reference': links[key.key_hash], 'name': key.name,
             'key_prefix': key.key_prefix, 'allowed_networks': key.networks,
             'owner': key.user.username if key.user else None, 'owner_id': key.user_id,
             'usable': bool(key.is_active and not key.is_expired),
             'created_at': utc_isoformat(key.created_at), 'expires_at': utc_isoformat(key.expires_at),
             'last_used_at': utc_isoformat(key.last_used_at)} for key in rows]


def describe(profile) -> dict:
    from services.code_signing.journal import quota_used
    return {
        'id': profile.id, 'name': profile.name, 'certificate_refid': profile.certificate_refid,
        'certificate': _certificate(profile.certificate_refid),
        'digest_algorithms': profile.algorithms, 'file_types': profile.kinds,
        'program_name': profile.program_name, 'program_url': profile.program_url,
        'timestamp': profile.timestamp, 'hourly_quota': profile.hourly_quota,
        'enabled': profile.enabled, 'quota_used': quota_used(profile.id),
        'keys': _keys(profile), 'warnings': warnings(profile),
        'created_at': utc_isoformat(profile.created_at), 'created_by': profile.created_by,
        'updated_at': utc_isoformat(profile.updated_at), 'updated_by': profile.updated_by,
    }


def _exported(rows, cas) -> bool:
    """Whether the audit trail, or a key recovery, says the key these certificates, requests and CAs hold was
    handed out. An entry purged by the audit retention is not seen, nor a copy deleted since."""
    from models.auth_certificate import AuthCertificate
    from models.key_recovery import KeyRecoveryRequest
    from utils.serial_format import canonical_serial
    own, own_cas = [str(row.id) for row in rows], [str(ca.id) for ca in cas]
    told = [db.and_(AuditLog.action == 'private_key_exported', AuditLog.resource_type == 'certificate',
                    AuditLog.resource_id.in_(own)),
            db.and_(AuditLog.action == 'csr_key_exported', AuditLog.resource_id.in_(own)),
            db.and_(AuditLog.action == 'private_key_exported', AuditLog.resource_type == 'ca',
                    AuditLog.resource_id.in_(own_cas)),
            db.and_(AuditLog.action == 'ca_offline', AuditLog.resource_id.in_(own_cas),
                    AuditLog.details.like('%file_exported%'))]
    serials = {canonical_serial(row.serial_number) for row in rows if row.serial_number}
    enrolled = [str(e.id) for e in AuthCertificate.query.with_entities(AuthCertificate.id, AuthCertificate.cert_serial)
                if e.cert_serial and canonical_serial(e.cert_serial) in serials]
    if enrolled:
        told += [db.and_(AuditLog.action == 'user_certificate_exported', AuditLog.resource_id.in_(enrolled),
                         or_(AuditLog.details.like('%with private key%'), AuditLog.details.like('%private key only%'))),
                 db.and_(AuditLog.action == 'mtls_cert_download', AuditLog.resource_id.in_(enrolled),
                         AuditLog.details.like('%PKCS12%'))]
    if db.session.query(AuditLog.id).filter(AuditLog.success.is_(True), or_(*told)).first():
        return True
    return KeyRecoveryRequest.query.filter(KeyRecoveryRequest.cert_id.in_([row.id for row in rows]),
                                           KeyRecoveryRequest.recovered_at.isnot(None)).first() is not None


def _deployed(rows) -> bool:
    from models.deploy import DeployBinding
    from services.deploy import http as deploy_http
    for binding in DeployBinding.query.filter(DeployBinding.certificate_id.in_([row.id for row in rows])):
        if binding.key_path:
            return True
        try:
            if 'key_pem' in deploy_http.template_names(binding.target):
                return True
        except ValueError:
            continue
    return False


# imported_from of a row whose key came in with it; what the other values say of a key is not reliable
_IMPORTS = ('manual', 'opnsense', 'smart_import')


def _from_outside(rows, cas) -> bool:
    """Whether the key these rows hold came from outside UCM, or may have: the register of the keys UCM
    generated does not hold it, or only presumes it (held before 3.7), or an import brought it back.
    A renewal leaves ``imported_from`` on a row whose key it replaced."""
    from models.generated_key import GeneratedKeyRecord
    held = [row for row in (*rows, *cas) if row.prv]
    if any(row.imported_from in _IMPORTS and not getattr(row, 'renewed_at', None) for row in held):
        return True
    made_here = GeneratedKeyRecord.query.filter_by(public_key_sha256=key_digest(rows[0]), origin='generated').first()
    return made_here is None


def warnings(profile) -> list:
    """What the administrator should know of this profile: none of it holds the profile back."""
    found = []
    row = Certificate.query.filter_by(refid=profile.certificate_refid).first()
    if row is not None:
        rows, cas = same_key.holders(row)
        if _exported(rows, cas):
            found.append(('key_exported', 'The private key of this certificate was exported before: a copy may '
                                          'sign outside UCM. Prefer a new certificate'))
        if _deployed(rows):
            found.append(('key_deployed', 'A deployment sends the private key of this certificate: it stops '
                                          'receiving the key, and the copy already sent remains'))
        if _from_outside(rows, cas):
            found.append(('key_imported', 'UCM did not generate this private key, or cannot tell: a copy may exist elsewhere'))
        if (row.key_algo or '').upper().startswith('RSA') and row.key_bits and row.key_bits < 3072:
            found.append(('rsa_2048', 'RSA 3072 or more is recommended to sign code'))
    if not profile.timestamp:
        found.append(('no_timestamp', 'Without a timestamp, a signature stops being valid when the certificate '
                                      'expires'))
    else:
        try:
            timestamp_authority()
        except TimestampFailed as exc:
            found.append(('timestamp_unavailable', f'{exc}: this profile signs nothing until it is fixed'))
    return [{'code': code, 'message': message} for code, message in found]


def move_link(old_hash, new_hash):
    """A regenerated key keeps its profile; staged in the caller's transaction."""
    CodeSigningProfileKey.query.filter_by(key_hash=old_hash).update(
        {'key_hash': new_hash}, synchronize_session=False)


def drop_links(key_hashes):
    """Staged in the transaction that deletes the keys."""
    hashes = list(key_hashes)
    if hashes:
        CodeSigningProfileKey.query.filter(CodeSigningProfileKey.key_hash.in_(hashes)).delete(
            synchronize_session=False)


def freed(refid) -> str:
    """What an audit text says of the certificate a profile no longer names, once that is committed."""
    row = Certificate.query.filter_by(refid=refid).first()
    if row is None:
        return f'certificate {refid}, which no longer exists'
    named = f'certificate {refid} ({row.descr}, serial {row.serial_number})'
    if kept_message(row):
        return f'{named}: its private key stays reserved, another profile holds it'
    return f'{named}: its private key can be exported again'


def remove_profile(profile) -> int:
    """Stage the deletion of *profile*; its keys are revoked, its signatures keep its name."""
    from services.api_key_revocation import end_descendants
    hashes = [link.key_hash for link in CodeSigningProfileKey.query.filter_by(profile_id=profile.id)]
    revoked = 0
    for key in APIKey.query.filter(APIKey.key_hash.in_(hashes)).all() if hashes else ():
        revoked += bool(key.is_active)
        key.is_active = False
        end_descendants(key.key_hash)
    CodeSigningProfileKey.query.filter_by(profile_id=profile.id).delete(synchronize_session=False)
    CodeSignature.query.filter_by(profile_id=profile.id).update({'profile_id': None}, synchronize_session=False)
    db.session.delete(profile)
    return revoked


def new_profile(data, username) -> CodeSigningProfile:
    profile = CodeSigningProfile(created_by=username, updated_by=username, created_at=utc_now())
    write(profile, {**DEFAULTS, **data})
    return profile

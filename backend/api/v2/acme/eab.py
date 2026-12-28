"""ACME External Account Binding (EAB) routes (RFC 8555 §7.3.4)

Pre-shared HMAC credentials issued by UCM admins so external ACME
clients (cert-manager, certbot, lego...) can register an account on
the local ACME server. Single-use by design — once an account binds
to a credential it transitions to ``used``.
"""
import base64

from flask import request, g
from models import db, AcmeEabCredential, SystemConfig
from models.acme_models import clean_eab_profiles, clean_eab_quotas, clean_eab_validation_types
from services.audit_service import AuditService
from auth.unified import require_auth
from utils.response import success_response, error_response, no_content_response
from utils.db_transaction import safe_commit
from utils.request_fields import BOOL, CHECKED, Body, accepts, nullable, number, text, whole_number
from utils.randomness import csp_bytes
from utils.pagination import parse_request_pagination, parse_request_sort
from services.acme.dns_update.keys import invalidate_keys

from . import bp, logger


def _eab_required_value():
    cfg = SystemConfig.query.filter_by(key='acme_eab_required').first()
    return (cfg.value if cfg else 'false').lower() == 'true'


@bp.route('/api/v2/acme/eab-required', methods=['GET'])
@require_auth(['read:acme'])
def get_eab_required():
    return success_response(data={'eab_required': _eab_required_value()})


@bp.route('/api/v2/acme/eab-required', methods=['PUT', 'PATCH'])
@require_auth(['write:acme'])
@accepts(Body({'eab_required': BOOL}))
def set_eab_required():
    data = request.get_json() or {}
    if 'eab_required' not in data:
        return error_response('eab_required is required: true or false', 400,
                              details={'reason': 'missing_field', 'field': 'eab_required'})
    value = data['eab_required']
    cfg = SystemConfig.query.filter_by(key='acme_eab_required').first()
    if cfg:
        cfg.value = 'true' if value else 'false'
    else:
        db.session.add(SystemConfig(
            key='acme_eab_required',
            value='true' if value else 'false',
            description='Require External Account Binding for new ACME account registration'
        ))
    ok, err = safe_commit(logger, "Failed to update setting")
    if not ok:
        return err

    AuditService.log_action(
        action='acme.eab_required.update',
        resource_type='system_config',
        resource_id='acme_eab_required',
        details=f'EAB required set to {value}'
    )
    return success_response(data={'eab_required': value})


# Fields where null (or absent at creation) means no restriction (#491)
_LIMIT_FIELDS = (
    ('allowed_validation_types', clean_eab_validation_types),
    ('allowed_profiles', clean_eab_profiles),
    ('quotas', clean_eab_quotas),
)


def _clean_limits(data):
    """{field: cleaned value} of the limit fields *data* names; ValueError with a message."""
    return {field: clean(data[field]) for field, clean in _LIMIT_FIELDS if field in data}


def _with_usage(cred):
    from services.acme import eab_limits
    data = cred.to_dict()
    data['quota_usage'] = eab_limits.usage(cred)
    return data


_EAB_SORT = {
    'created_at': AcmeEabCredential.created_at,
    'label': AcmeEabCredential.label,
    'kid': AcmeEabCredential.kid,
    'status': AcmeEabCredential.status,
    'expires_at': AcmeEabCredential.expires_at,
    'used_at': AcmeEabCredential.used_at,
}


@bp.route('/api/v2/acme/eab-credentials', methods=['GET'])
@require_auth(['read:acme'])
def list_eab_credentials():
    """List EAB credentials.

    HMAC keys are NEVER returned here — only on the create endpoint, once.
    """
    # A page at a time, 200 by default (the former ceiling); meta.total says what is left
    page, per_page = parse_request_pagination(default_per_page=200, max_per_page=200)
    sort = parse_request_sort(_EAB_SORT, ('created_at', 'desc'), tiebreak=AcmeEabCredential.id)
    status_filter = request.args.get('status')
    q = AcmeEabCredential.query
    if status_filter:
        q = q.filter_by(status=status_filter)
    total = q.count()
    creds = q.order_by(*sort.clauses).offset((page - 1) * per_page).limit(per_page).all()
    return success_response(data=[_with_usage(c) for c in creds],
                            meta={'total': total, 'page': page, 'per_page': per_page})


@bp.route('/api/v2/acme/eab-credentials', methods=['POST'])
@require_auth(['write:acme'])
@accepts(Body({
    'label': nullable(text()), 'expires_in_days': nullable(number(1, 36500)), 'allowed_domains': CHECKED,
    'allowed_validation_types': CHECKED, 'allowed_profiles': CHECKED, 'quotas': CHECKED}))
def create_eab_credential():
    """Generate a new EAB credential.

    The HMAC key is returned in plain text **only in this response** —
    after this, only its base64 form is stored server-side. Show it once
    in the UI and let the user copy it to their ACME client config.
    """
    import secrets as _secrets
    from datetime import datetime, timedelta

    data = request.get_json() or {}
    label = (data.get('label') or '').strip()[:255] or None
    expires_in_days = data.get('expires_in_days')

    # Absent or null keeps the pre-restriction behaviour: unrestricted.
    raw_domains = data.get('allowed_domains')
    if raw_domains is None:
        allowed_domains = ['*']
    else:
        try:
            allowed_domains = AcmeEabCredential.clean_allowed_domains(raw_domains)
        except ValueError as e:
            return error_response(str(e), 400)
    try:
        limits = _clean_limits(data)
    except ValueError as e:
        return error_response(str(e), 400)

    expires_at = None
    if expires_in_days is not None:
        expires_at = datetime.utcnow() + timedelta(days=whole_number(expires_in_days))

    # 16-byte kid (URL-safe), 32-byte HMAC secret (256-bit), URL-safe base64 encoded
    # without padding — RFC 8555 §7.3.4 only specifies HMAC, doesn't mandate length.
    kid = _secrets.token_urlsafe(16)
    hmac_raw = csp_bytes(32)
    hmac_b64 = base64.urlsafe_b64encode(hmac_raw).rstrip(b'=').decode('ascii')

    user_id = getattr(g, 'user_id', None) or (getattr(g, 'current_user', None).id if getattr(g, 'current_user', None) else None)

    cred = AcmeEabCredential(
        kid=kid,
        hmac_key_b64=hmac_b64,
        label=label,
        created_by_user_id=user_id,
        expires_at=expires_at,
        status='active',
        allowed_domains=allowed_domains,
    )
    for field, value in limits.items():
        setattr(cred, field, value)
    db.session.add(cred)
    ok, err = safe_commit(logger, "Failed to create EAB credential")
    if not ok:
        return err

    AuditService.log_action(
        action='acme.eab_credential.create',
        resource_type='acme_eab_credential',
        resource_id=str(cred.id),
        details=f'Created EAB credential kid={kid} label={label or "(none)"}'
    )

    payload = cred.to_dict(include_secret=True)
    payload['hmac_key'] = hmac_b64
    return success_response(data=payload, message='EAB credential created', status=201)


@bp.route('/api/v2/acme/eab-credentials/<int:cred_id>', methods=['GET'])
@require_auth(['read:acme'])
def get_eab_credential(cred_id):
    cred = db.session.get(AcmeEabCredential, cred_id)
    if not cred:
        return error_response('EAB credential not found', 404)
    return success_response(data=_with_usage(cred))


@bp.route('/api/v2/acme/eab-credentials/<int:cred_id>', methods=['PATCH'])
@require_auth(['write:acme'])
@accepts(Body({
    'notes': nullable(text()), 'allowed_domains': CHECKED, 'allowed_validation_types': CHECKED,
    'allowed_profiles': CHECKED, 'quotas': CHECKED,
}, read_only=('id', 'kid', 'label', 'status', 'created_at', 'expires_at', 'used_at', 'used_by_account_id',
              'revoked_at', 'quota_usage')))
def patch_eab_credential(cred_id):
    """Patch mutable EAB credential fields."""
    cred = db.session.get(AcmeEabCredential, cred_id)
    if not cred:
        return error_response('EAB credential not found', 404)

    data = request.get_json() or {}
    # Validate before touching any field so a 400 leaves the row unchanged.
    allowed_domains = None
    if 'allowed_domains' in data:
        if data['allowed_domains'] is None:
            return error_response('allowed_domains cannot be null; use ["*"] or a list of patterns', 400)
        try:
            allowed_domains = AcmeEabCredential.clean_allowed_domains(data['allowed_domains'])
        except ValueError as e:
            return error_response(str(e), 400)
    try:
        limits = _clean_limits(data)
    except ValueError as e:
        return error_response(str(e), 400)

    if 'notes' in data:
        cred.notes = (data['notes'] or '').strip() or None

    if allowed_domains is not None:
        cred.allowed_domains = allowed_domains
    for field, value in limits.items():
        setattr(cred, field, value)
    ok, err = safe_commit(logger, "Failed to update EAB credential")
    if not ok:
        return err

    AuditService.log_action(
        action='acme.eab_credential.update',
        resource_type='acme_eab_credential',
        resource_id=str(cred_id),
        details=f'Updated EAB credential kid={cred.kid}'
    )
    return success_response(data=_with_usage(cred), message='EAB credential updated')


def _linked_dns_update_keys(cred_id):
    from models.acme_dns_update import AcmeDnsUpdateKey
    return AcmeDnsUpdateKey.query.filter_by(eab_credential_id=cred_id).all()


def _delete_linked_dns_update_keys(cred_id):
    """Fail-closed: SQLite does not enforce the FK cascade. Same transaction.

    Returns [(key_id, name)], captured before the commit."""
    from models.acme_dns_update import AcmeDnsUpdateKey
    linked = [(k.id, k.name) for k in _linked_dns_update_keys(cred_id)]
    AcmeDnsUpdateKey.query.filter_by(eab_credential_id=cred_id).delete(
        synchronize_session=False)
    return linked


def _revoke_linked_dns_update_keys(cred_id, now):
    """Revoke the active linked keys, same transaction. Returns [(key_id, name)]."""
    revoked = []
    for key in _linked_dns_update_keys(cred_id):
        if key.status == 'active':
            key.status = 'revoked'
            key.revoked_at = now
            revoked.append((key.id, key.name))
    return revoked


def _audit_linked_keys(keys, action, verb, kid):
    for key_id, name in keys:
        AuditService.log_action(
            action=action,
            resource_type='acme_dns_update_key',
            resource_id=str(key_id),
            resource_name=name,
            details=f'{verb} DNS UPDATE key {name}: EAB credential kid={kid} was removed',
            success=True,
        )


@bp.route('/api/v2/acme/eab-credentials/<int:cred_id>', methods=['DELETE'])
@require_auth(['delete:acme'])
def revoke_eab_credential(cred_id):
    """Revoke or permanently delete an EAB credential.

    * Active credentials are soft-revoked (status -> 'revoked'). Their active
      TSIG keys are revoked too.
    * Used or already-revoked credentials are permanently deleted, with their
      linked TSIG keys.
    """
    from utils.datetime_utils import utc_now as _utc_now
    cred = db.session.get(AcmeEabCredential, cred_id)
    if not cred:
        return error_response('EAB credential not found', 404)

    user_id = getattr(g, 'user_id', None) or (getattr(g, 'current_user', None).id if getattr(g, 'current_user', None) else None)

    if cred.status in ('revoked', 'used'):
        # Permanent delete
        kid = cred.kid
        was_used = cred.status == 'used'
        deleted_keys = _delete_linked_dns_update_keys(cred_id)
        from services.acme import eab_limits
        eab_limits.forget(kid)
        db.session.delete(cred)
        ok, err = safe_commit(logger, "Failed to delete EAB credential")
        if not ok:
            return err
        invalidate_keys()
        AuditService.log_action(
            action='acme.eab_credential.deleted',
            resource_type='acme_eab_credential',
            resource_id=str(cred_id),
            details=f'Permanently deleted {"used " if was_used else ""}EAB credential kid={kid}'
        )
        _audit_linked_keys(deleted_keys, 'acme.dns_update.key.delete', 'Deleted', kid)
        return no_content_response()

    # Soft-revoke for active credentials
    now = _utc_now()
    cred.status = 'revoked'
    cred.revoked_at = now
    cred.revoked_by_user_id = user_id
    kid = cred.kid
    revoked_keys = _revoke_linked_dns_update_keys(cred_id, now)
    ok, err = safe_commit(logger, "Failed to revoke EAB credential")
    if not ok:
        return err
    invalidate_keys()

    AuditService.log_action(
        action='acme.eab_credential.revoke',
        resource_type='acme_eab_credential',
        resource_id=str(cred_id),
        details=f'Revoked EAB credential kid={kid}'
    )
    _audit_linked_keys(revoked_keys, 'acme.dns_update.key.revoke', 'Revoked', kid)
    return success_response(data=cred.to_dict(), message='EAB credential revoked')

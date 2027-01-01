"""
ACME Client CA Accounts — multi-CA management.

CRUD over ``acme_client_accounts`` (the external ACME authorities UCM can
request certificates from: Let's Encrypt, ZeroSSL, ...). Each row is
one directory URL + its registration credentials and optional EAB. One row can
be flagged ``is_default`` and is used when a request does not select a CA.

Routes (all under /api/v2):
  GET    /acme/client/accounts              list
  POST   /acme/client/accounts              create (optional external key import)
  GET    /acme/client/accounts/<id>         detail
  PATCH  /acme/client/accounts/<id>         update
  DELETE /acme/client/accounts/<id>         delete (409 while issued orders or the proxy use it)
  POST   /acme/client/accounts/<id>/register  register with the CA
  POST   /acme/client/accounts/<id>/default   mark as default
  POST   /acme/client/accounts/<id>/change-key replace the account key (RFC 8555 §7.3.5)
  POST   /acme/client/accounts/<id>/deactivate deactivate upstream (RFC 8555 §7.3.6) + remove
"""

import logging

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from flask import g, request
from sqlalchemy import or_

from api.v2.acme_client import bp
from auth.unified import require_auth
from utils.acme_jwk import jws_alg_for_key
from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
from utils.key_codec import MalformedKey, load_private_key_any, normalize_private_key_pem
from utils.key_cost import RequestTooCostly
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from models import db
from models.acme_client_account import AcmeClientAccount
from models.acme_dns_update import AcmeDnsUpdateKey
from models.acme_models import AcmeClientOrder
from services.acme.acme_client_service import (
    ACCOUNT_KEY_TYPES, AcmeClientService, account_key_type_refusal, fips_private_key_refusal)
from services.acme import account_key_change
from services.acme.acme_proxy_account import chosen_account_id, lock_account, lock_accounts
from services.acme.outbound import UpstreamUrlRefused, validate_upstream_directory_url
from services.acme.dns_update import records as dns_update_records
from services.acme.dns_update.keys import invalidate_keys
from services.audit_service import AuditService
from services.deletion_blockers import acme_account_deletion_blockers, first_blocker

logger = logging.getLogger(__name__)


def _validate_imported_account_key(pem: str) -> str:
    """Validate an unencrypted PEM private key for use as an imported ACME
    account key. Returns the matching JWS algorithm (RS256, ES256, ES384, ML-DSA-*).
    Raises ValueError on any problem."""
    pem = pem.strip()
    try:
        key = load_private_key_any(pem)
    except (MalformedKey, RequestTooCostly) as e:
        raise ValueError(f'Invalid account key: {e}') from e
    except UnsupportedForKeyAlgorithm as e:  # an ML-DSA key without its seed
        raise ValueError(str(e)) from None
    except UnsupportedAlgorithm:
        raise ValueError('Invalid account key: this server cannot use keys of this type') from None
    except Exception:
        raise ValueError(
            'Invalid account key: expected an unencrypted RSA, ECDSA or ML-DSA private key in PEM format'
        )
    refusal = fips_private_key_refusal(key)
    if refusal:
        raise ValueError(refusal)
    if isinstance(key, rsa.RSAPrivateKey):
        if key.key_size < 2048:
            raise ValueError('RSA account keys must be at least 2048 bits')
    alg = jws_alg_for_key(key)
    if alg in ACCOUNT_KEY_TYPES:
        return alg
    if isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError('EC account keys must use the P-256 or P-384 curve')
    raise ValueError('Unsupported key type: RSA, ECDSA (P-256/P-384) and ML-DSA only')


def _directory_url_refusal(url: str):
    """The 400 of a directory URL the upstream door refuses, or None."""
    try:
        validate_upstream_directory_url(url, label='directory_url')
    except UpstreamUrlRefused as exc:
        return error_response(str(exc), 400, details={'reason': exc.reason, 'field': 'directory_url'})
    return None


def _ensure_unique_proxy_slug(slug: str, except_id: int = None) -> str:
    from services.acme.acme_proxy_account import normalize_proxy_slug
    slug = normalize_proxy_slug(slug)
    q = AcmeClientAccount.query.filter_by(proxy_slug=slug)
    if except_id is not None:
        q = q.filter(AcmeClientAccount.id != except_id)
    if q.first():
        raise ValueError(f'proxy_slug {slug!r} is already in use')
    return slug


def _apply_proxy_endpoint_fields(acct: AcmeClientAccount, data: dict) -> None:
    from services.acme.acme_proxy_account import slugify_proxy_label

    if 'proxy_enabled' in data:
        acct.proxy_enabled = bool(data.get('proxy_enabled'))

    if 'proxy_slug' in data:
        raw = (data.get('proxy_slug') or '').strip()
        if raw:
            acct.proxy_slug = _ensure_unique_proxy_slug(raw, except_id=acct.id)
        elif not acct.proxy_enabled:
            acct.proxy_slug = None
    elif acct.proxy_enabled and not acct.proxy_slug:
        base = slugify_proxy_label(acct.label)
        acct.proxy_slug = _ensure_unique_proxy_slug(base, except_id=acct.id)

    if acct.proxy_enabled and not acct.proxy_slug:
        acct.proxy_slug = _ensure_unique_proxy_slug(
            slugify_proxy_label(acct.label), except_id=acct.id
        )
    if not acct.proxy_enabled and 'proxy_slug' in data and not (data.get('proxy_slug') or '').strip():
        acct.proxy_slug = None


def _validate_timing_int(value, field: str, min_val: int, max_val: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f'{field} must be an integer')
    if n < min_val or n > max_val:
        raise ValueError(f'{field} must be between {min_val} and {max_val}')
    return n


def _apply_timing_fields(acct: AcmeClientAccount, data: dict) -> None:
    if 'order_poll_timeout_sec' in data:
        acct.order_poll_timeout_sec = _validate_timing_int(
            data['order_poll_timeout_sec'], 'order_poll_timeout_sec', 30, 600,
        )
    if 'order_poll_interval_sec' in data:
        acct.order_poll_interval_sec = _validate_timing_int(
            data['order_poll_interval_sec'], 'order_poll_interval_sec', 1, 30,
        )
    if 'http_timeout_sec' in data:
        acct.http_timeout_sec = _validate_timing_int(
            data['http_timeout_sec'], 'http_timeout_sec', 10, 120,
        )


def _apply_preferred_chain_field(acct: AcmeClientAccount, data: dict) -> None:
    if 'preferred_chain' not in data:
        return
    value = (data.get('preferred_chain') or '').strip()
    if value and len(value) > 255:
        raise ValueError('preferred_chain must be 255 characters or less')
    acct.preferred_chain = value or None


def _clear_other_defaults(except_id=None):
    q = AcmeClientAccount.query.filter(AcmeClientAccount.is_default.is_(True))
    if except_id is not None:
        q = q.filter(AcmeClientAccount.id != except_id)
    for acct in q.all():
        acct.is_default = False


@bp.route('/api/v2/acme/client/accounts', methods=['GET'])
@require_auth(['read:acme'])
def list_ca_accounts():
    """List all configured external ACME CA accounts.

    Each account has ``dns_update_key_count``: its DNS UPDATE keys of any status.
    The UI shows the keys of an account whose proxy is off, so they can be revoked.
    """
    accounts = AcmeClientAccount.query.order_by(
        AcmeClientAccount.is_default.desc(), AcmeClientAccount.label.asc()
    ).all()
    # One grouped query for the whole list.
    counts = dict(
        db.session.query(AcmeDnsUpdateKey.acme_client_account_id, db.func.count(AcmeDnsUpdateKey.id))
        .group_by(AcmeDnsUpdateKey.acme_client_account_id).all()
    )
    return success_response(data=[
        {**a.to_dict(), 'dns_update_key_count': counts.get(a.id, 0)} for a in accounts
    ])


@bp.route('/api/v2/acme/client/accounts/<int:account_id>', methods=['GET'])
@require_auth(['read:acme'])
def get_ca_account(account_id):
    acct = db.session.get(AcmeClientAccount, account_id)
    if not acct:
        return error_response('ACME account not found', 404)
    return success_response(data=acct.to_dict())


@bp.route('/api/v2/acme/client/accounts', methods=['POST'])
@require_auth(['write:acme'])
def create_ca_account():
    """Create a new external ACME CA account.

    Body: { directory_url, label, email, account_key_algorithm?, eab_kid?,
            eab_hmac_key?, is_default?, account_key_pem? }

    ``account_key_pem``: optional unencrypted PEM private key of an existing
    ACME account to import (key algorithm is derived from the key, the
    ``account_key_algorithm`` parameter is ignored when a key is provided).
    """
    data = request.json or {}

    directory_url = (data.get('directory_url') or '').strip()
    label = (data.get('label') or '').strip()
    email = (data.get('email') or '').strip()

    # Empty URL defaults to Let's Encrypt Production (matches the UI helper).
    if not directory_url:
        directory_url = AcmeClientAccount.LE_PRODUCTION_URL
    if len(directory_url) > 500:
        return error_response('directory_url too long (max 500 chars)', 400)
    if not label:
        return error_response('label is required', 400)
    if len(label) > 100:
        return error_response('label too long (max 100 chars)', 400)
    if _label_taken(label):
        return error_response(f'An ACME account labelled {label!r} already exists', 409)
    if not email:
        return error_response('email is required', 400)
    if len(email) > 254:
        return error_response('email too long (max 254 chars)', 400)

    refusal = _directory_url_refusal(directory_url)
    if refusal:
        return refusal

    # Multiple accounts per directory URL are explicitly allowed (#276) — the
    # row id is the account identity.

    algorithm = data.get('account_key_algorithm') or 'ES256'
    imported_key_pem = None
    account_key_pem = (data.get('account_key_pem') or '').strip()
    if account_key_pem:
        if len(account_key_pem) > 64 * 1024:
            return error_response('account_key_pem too large (max 64 KB)', 413)
        try:
            # Algorithm is derived from the imported key, not trusted from input.
            algorithm = _validate_imported_account_key(account_key_pem)
        except ValueError as exc:
            return error_response(str(exc), 400)
        # An ML-DSA key is kept as its seed, the one form the library reads back
        imported_key_pem = normalize_private_key_pem(account_key_pem)
    else:
        refusal = account_key_type_refusal(algorithm)
        if refusal:
            return error_response(f'Invalid account_key_algorithm: {refusal}', 400)

    is_default = bool(data.get('is_default'))
    # First account is implicitly the default so issuance has a target.
    if AcmeClientAccount.query.count() == 0:
        is_default = True
    if is_default:
        _clear_other_defaults()

    acct = AcmeClientAccount(
        directory_url=directory_url,
        label=label,
        email=email,
        account_key_algorithm=algorithm,
        eab_kid=(data.get('eab_kid') or '').strip() or None,
        eab_hmac_key=(data.get('eab_hmac_key') or '').strip() or None,
        is_default=is_default,
    )
    if imported_key_pem:
        # Same at-rest treatment as a generated key (encrypt_text is a no-op
        # when no master key is configured — mirrors _get_account_key).
        from security.encryption import encrypt_text
        acct.account_key = encrypt_text(imported_key_pem)
    try:
        _apply_timing_fields(acct, data)
        _apply_proxy_endpoint_fields(acct, data)
        _apply_preferred_chain_field(acct, data)
    except ValueError as exc:
        return error_response(str(exc), 400)
    db.session.add(acct)
    ok, err = safe_commit(logger, 'Failed to create ACME CA account')
    if not ok:
        return err
    invalidate_keys()  # proxy_enabled/slug/deletion change usable TSIG keys

    AuditService.log_action(
        action='acme_ca_account_create',
        resource_type='acme_client_account',
        resource_id=str(acct.id),
        resource_name=label,
        details=(
            f'Created ACME CA account {label} ({directory_url})'
            + (' with imported account key' if imported_key_pem else '')
        ),
        success=True,
    )
    return success_response(data=acct.to_dict(), status=201)


def _label_taken(label, except_id=None):
    """Labels are unique (migration 124): accounts sharing a directory URL are told apart by it."""
    query = AcmeClientAccount.query.filter(AcmeClientAccount.label == label)
    if except_id is not None:
        query = query.filter(AcmeClientAccount.id != except_id)
    return db.session.query(query.exists()).scalar()


def _existing_key_algorithm(acct):
    """Algorithm of the account key already held, None while there is no key."""
    return acct.held_key_algorithm()


@bp.route('/api/v2/acme/client/accounts/<int:account_id>', methods=['PATCH'])
@require_auth(['write:acme'])
def update_ca_account(account_id):
    """Update mutable fields of a CA account.

    Editable: label, email, account_key_algorithm, eab_kid, eab_hmac_key,
    is_default, preferred_chain. directory_url is immutable (it is the identity of the account;
    changing it would orphan the registration). EAB hmac is only overwritten
    when a non-empty value is supplied.
    """
    if (request.json or {}).get('is_default') is True:
        lock_accounts()    # the previous default is written too
    acct = db.session.get(AcmeClientAccount, account_id)
    if not acct:
        return error_response('ACME account not found', 404)

    data = request.json or {}

    if 'label' in data:
        label = (data.get('label') or '').strip()
        if not label or len(label) > 100:
            return error_response('label is required (max 100 chars)', 400)
        if _label_taken(label, acct.id):
            return error_response(f'An ACME account labelled {label!r} already exists', 409)
        acct.label = label
    if 'email' in data:
        email = (data.get('email') or '').strip()
        if not email or len(email) > 254:
            return error_response('email is required (max 254 chars)', 400)
        acct.email = email
    if 'account_key_algorithm' in data:
        algorithm = data.get('account_key_algorithm') or 'ES256'
        held = _existing_key_algorithm(acct)
        # The value already there is no choice: a form sends it back
        refusal = None if algorithm == (held or acct.account_key_algorithm) else account_key_type_refusal(algorithm)
        if refusal:
            return error_response(f'Invalid account_key_algorithm: {refusal}', 400)
        if held and algorithm != held:
            return error_response(
                f'account_key_algorithm cannot change: the account key is already {held}', 400)
        acct.account_key_algorithm = algorithm
    if 'eab_kid' in data:
        acct.eab_kid = (data.get('eab_kid') or '').strip() or None
    if 'eab_hmac_key' in data:
        hmac_val = (data.get('eab_hmac_key') or '').strip()
        if hmac_val:  # only overwrite when a real value is provided
            acct.eab_hmac_key = hmac_val
    if data.get('is_default') is True:
        _clear_other_defaults(except_id=acct.id)
        acct.is_default = True
    elif data.get('is_default') is False and acct.is_default:
        return error_response(
            'is_default cannot be unset: make another account the default instead', 400)

    try:
        _apply_timing_fields(acct, data)
        _apply_proxy_endpoint_fields(acct, data)
        _apply_preferred_chain_field(acct, data)
    except ValueError as exc:
        return error_response(str(exc), 400)

    ok, err = safe_commit(logger, 'Failed to update ACME CA account')
    if not ok:
        return err
    invalidate_keys()  # proxy_enabled/slug/deletion change usable TSIG keys

    AuditService.log_action(
        action='acme_ca_account_update',
        resource_type='acme_client_account',
        resource_id=str(acct.id),
        resource_name=acct.label,
        details=f'Updated ACME CA account {acct.label}',
        success=True,
    )
    return success_response(data=acct.to_dict())


def _remove_account_row(acct: AcmeClientAccount) -> None:
    """Detach orders and delete an account row; promotes a replacement default
    if needed. Does not commit — caller wraps in safe_commit."""
    was_default = acct.is_default
    AcmeClientOrder.query.filter_by(acme_client_account_id=acct.id).update(
        {AcmeClientOrder.acme_client_account_id: None}
    )
    # SQLite does not enforce the FK cascade: remove keys and expected values
    # in the same transaction so nothing outlives the account.
    from models.acme_dns_update import AcmeDnsUpdateKey, AcmeProxyDnsChallenge
    AcmeDnsUpdateKey.query.filter_by(acme_client_account_id=acct.id).delete(
        synchronize_session=False)
    AcmeProxyDnsChallenge.query.filter_by(acme_client_account_id=acct.id).delete(
        synchronize_session=False)
    db.session.delete(acct)
    if was_default:
        replacement = AcmeClientAccount.query.filter(
            AcmeClientAccount.id != acct.id
        ).order_by(AcmeClientAccount.id.asc()).first()
        if replacement:
            replacement.is_default = True


@bp.route('/api/v2/acme/client/accounts/<int:account_id>', methods=['DELETE'])
@require_auth(['delete:acme'])
def delete_ca_account(account_id):
    """Delete a CA account: 409 while issued orders renew through it or the ACME proxy is set
    to use it; other orders pinned to it are detached (set NULL)."""
    acct = db.session.get(AcmeClientAccount, account_id) if lock_account(account_id) else None
    if not acct:
        return error_response('ACME account not found', 404)
    blocker = first_blocker(acme_account_deletion_blockers(acct))
    if blocker:
        return error_response(blocker.message, blocker.status)

    label = acct.label
    _remove_account_row(acct)

    ok, err = safe_commit(logger, 'Failed to delete ACME CA account')
    if not ok:
        return err
    invalidate_keys()  # proxy_enabled/slug/deletion change usable TSIG keys
    dns_update_records.invalidate_cache()  # expected values of the account are gone

    AuditService.log_action(
        action='acme_ca_account_delete',
        resource_type='acme_client_account',
        resource_id=str(account_id),
        resource_name=label,
        details=f'Deleted ACME CA account {label}',
        success=True,
    )
    return success_response(message=f'Account {label} deleted')


def _forget_registration(acct: AcmeClientAccount, account_url: str) -> dict:
    """Clear the key and registration the CA no longer accepts from the account and from every
    other row that holds them: {id: label} of these rows."""
    rows = AcmeClientAccount.query.filter(
        or_(AcmeClientAccount.id == acct.id, AcmeClientAccount.account_url == account_url)).all()
    for row in rows:
        row.forget_registration()
    return {row.id: row.label for row in rows}


def _keep_deactivated_account(acct: AcmeClientAccount, used: str):
    """The ACME proxy was set to use the account, through the row labelled *used*, while the CA
    deactivated it: the rows stay, without their registration."""
    label = acct.label
    how, stays = 'it', 'it stays here, without its registration. Register it again'
    if used != label:
        how = f'the same account at the CA, through "{used}",'
        stays = f'both stay here, without their registration. Register "{used}" again'
    ok, err = safe_commit(logger, 'Failed to clear deactivated ACME CA account')
    if not ok:
        return err
    AuditService.log_action(
        action='acme_ca_account_deactivate',
        resource_type='acme_client_account',
        resource_id=str(acct.id),
        resource_name=label,
        details=f'Deactivated ACME CA account {label} upstream; kept for the ACME proxy, unregistered',
        success=True,
    )
    return error_response(
        f'Account {label} was deactivated at the CA, but the ACME proxy was set to use {how} meanwhile: '
        f'{stays}, or choose another upstream CA account, or none, in Public certificates > ACME Proxy.', 409)


@bp.route('/api/v2/acme/client/accounts/<int:account_id>/deactivate', methods=['POST'])
@require_auth(['delete:acme'])
def deactivate_ca_account(account_id):
    """Deactivate the ACME account upstream (RFC 8555 §7.3.6), then remove it.

    Deactivation is permanent and server-side: the CA will refuse any further
    use of the account (orders, renewal) with the same key. A failed one changes
    nothing here, so the user can retry or simply delete the row. On success the
    row is deleted, and other rows of the same account lose their registration;
    if the ACME proxy was set to use one of them meanwhile, the row stays (409).
    """
    acct = db.session.get(AcmeClientAccount, account_id)
    if not acct:
        return error_response('ACME account not found', 404)
    if not acct.is_registered():
        return error_response(
            'Account is not registered with the CA: use Delete to remove it locally', 400
        )
    # Before the CA is told: deactivation cannot be undone
    blocker = first_blocker(acme_account_deletion_blockers(acct, deactivate=True))
    if blocker:
        return error_response(blocker.message, blocker.status)

    label, account_url = acct.label, acct.account_url
    try:
        client = AcmeClientService(account=acct)
        success, message = client.deactivate_account()
        if not success:
            return error_response(message, 502)
    except Exception as e:
        logger.error(f'ACME CA account deactivation failed: {e}')
        return error_response('Deactivation failed', 502)

    lock_account(account_id)
    chosen = chosen_account_id()
    dead = _forget_registration(acct, account_url)
    if chosen in dead:
        return _keep_deactivated_account(acct, dead[chosen])
    _remove_account_row(acct)
    ok, err = safe_commit(logger, 'Failed to remove deactivated ACME CA account')
    if not ok:
        return err
    invalidate_keys()  # proxy_enabled/slug/deletion change usable TSIG keys
    dns_update_records.invalidate_cache()  # expected values of the account are gone

    AuditService.log_action(
        action='acme_ca_account_deactivate',
        resource_type='acme_client_account',
        resource_id=str(account_id),
        resource_name=label,
        details=f'Deactivated ACME CA account {label} upstream and removed it',
        success=True,
    )
    return success_response(message=f'Account {label} deactivated')


@bp.route('/api/v2/acme/client/accounts/<int:account_id>/change-key', methods=['POST'])
@require_auth(['delete:acme'])
def change_ca_account_key(account_id):
    """Replace the account key at the CA and here (RFC 8555 §7.3.5); the account stays the same.

    Body: { account_key_algorithm? }, by default the type of the present key. 409 while orders of the
    account await a validation or another change runs; 502 when the CA refuses or does not confirm.
    """
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return error_response('Request body must be a JSON object', 400)
    user = getattr(g, 'current_user', None)
    try:
        account_key_change.change_key(account_id, data.get('account_key_algorithm'),
                                      username=getattr(user, 'username', None))
    except account_key_change.KeyChangeRefused as exc:
        return error_response(str(exc), exc.status)
    except Exception as exc:
        db.session.rollback()
        logger.error(f'ACME CA account {account_id}: key change failed: {type(exc).__name__}')
        return error_response('Key change failed', 500)
    acct = db.session.get(AcmeClientAccount, account_id, populate_existing=True)
    return success_response(data=acct.to_dict(), message=f'Key of account {acct.label} changed')


@bp.route('/api/v2/acme/client/accounts/<int:account_id>/default', methods=['POST'])
@require_auth(['write:acme'])
def set_default_ca_account(account_id):
    """Mark a CA account as the default used when a request selects no CA."""
    acct = db.session.get(AcmeClientAccount, account_id)
    if not acct:
        return error_response('ACME account not found', 404)

    _clear_other_defaults(except_id=acct.id)
    acct.is_default = True
    ok, err = safe_commit(logger, 'Failed to set default ACME CA account')
    if not ok:
        return err

    AuditService.log_action(
        action='acme_ca_account_set_default',
        resource_type='acme_client_account',
        resource_id=str(acct.id),
        resource_name=acct.label,
        details=f'Set ACME CA account {acct.label} as default',
        success=True,
    )
    return success_response(data=acct.to_dict())


@bp.route('/api/v2/acme/client/accounts/<int:account_id>/register', methods=['POST'])
@require_auth(['write:acme'])
def register_ca_account(account_id):
    """Register (or re-register) the ACME account with its CA.

    Generates the account key if needed and performs newAccount (with EAB when
    the account has eab_kid/eab_hmac_key). Body may override the contact email.
    """
    acct = db.session.get(AcmeClientAccount, account_id)
    if not acct:
        return error_response('ACME account not found', 404)

    data = request.json or {}
    email = (data.get('email') or acct.email or '').strip()
    if not email or len(email) > 254:
        return error_response('A valid contact email is required', 400)

    refusal = _directory_url_refusal(acct.directory_url)
    if refusal:
        return refusal

    try:
        client = AcmeClientService(account=acct)
        success, message, account_url = client.register_account(email)
        if not success:
            return error_response(message, 400)

        acct.email = email
        ok, err = safe_commit(logger, 'Failed to persist ACME account registration')
        if not ok:
            return err

        AuditService.log_action(
            action='acme_ca_account_register',
            resource_type='acme_client_account',
            resource_id=str(acct.id),
            resource_name=acct.label,
            details=f'Registered ACME CA account {acct.label} ({acct.directory_url})',
            success=True,
        )
        return success_response(
            data={'account_url': account_url, 'account': acct.to_dict()},
            message=message,
        )
    except Exception as e:
        db.session.rollback()
        logger.error(f'ACME CA account registration failed: {e}')
        return error_response('Registration failed', 500)

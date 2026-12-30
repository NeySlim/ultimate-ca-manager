"""
SSH CA CRUD routes — list, get, import, create, update, delete.
"""

from flask import request, g

from auth.unified import hsm_binding_refusal, require_auth
from fips_mode import FipsRestricted
from services.hsm.base_provider import (HsmConfigError, HsmConnectionError, HsmError,
                                        HsmKeyDisabled, HsmKeyNotFoundError, HsmNoPublicKey, HsmWrongKey)
from services.hsm.key_binding import HsmKeyBound
from services.hsm.provider_guard import PROBLEM, sentence, told
from utils.ha import HaRestricted
from utils.response import success_response, error_response, created_response, no_content_response
from utils.pagination import parse_request_pagination
from services.ssh_ca_service import SSHCAService, normalize_key_type
from services.audit_service import AuditService
from models.ssh import SSHCertificateAuthority

from .helpers import bp, logger
from .validation import validate_ca_descr
from models import db


def _allowed_principals(data):
    """The allowed-principal patterns, a JSON list of non-empty strings, or None."""
    value = data.get('allowed_principals')
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise ValueError('allowed_principals must be a list of non-empty strings')
    return [p.strip() for p in value]


def _hsm_key_id(value):
    """A JSON integer above zero, never a boolean, a float or a string."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError('hsm_key_id must be a positive integer')
    return value


# HsmError subclasses at creation: (status, message); the provider's own text goes to the log
_HSM_ERRORS = (
    (HsmConnectionError, 503, 'The HSM provider of this key cannot be reached'),
    (HsmKeyNotFoundError, 409, 'The key is no longer on its HSM token: synchronize the provider'),
    (HsmWrongKey, 409, 'The key in the module is not the key of this CA'),
    (HsmConfigError, 400, 'The HSM provider of this key is misconfigured'),
)


def _hsm_error_response(e):
    if isinstance(e, (HsmNoPublicKey, HsmKeyDisabled)):  # as an X.509 CA on such a key is answered
        return error_response(sentence(e), 409, {'cause': e.cause}, PROBLEM)
    for kind, status, message in _HSM_ERRORS:
        if isinstance(e, kind):
            return error_response(told(e, message) if kind is HsmConnectionError else message, status)
    return error_response('The HSM refused the operation', 502)


def _opt_in(data, name):
    """An explicit opt-in, a JSON boolean that defaults to off."""
    value = data.get(name, False)
    if not isinstance(value, bool):
        raise ValueError(f'{name} must be a boolean')
    return value


@bp.route('/api/v2/ssh/cas', methods=['GET'])
@require_auth(['read:ssh_cas'])
def list_ssh_cas():
    """List all SSH CAs with optional filtering."""
    page, per_page = parse_request_pagination(default_per_page=20)
    # Without page or per_page every authority comes back, as for /api/v2/cas
    paginated = 'page' in request.args or 'per_page' in request.args
    search = request.args.get('search', '').strip()
    ca_types = request.args.getlist('type')

    query = SSHCertificateAuthority.query

    if ca_types:
        valid = [t for t in ca_types if t in SSHCertificateAuthority.VALID_CA_TYPES]
        if valid:
            query = query.filter(SSHCertificateAuthority.ca_type.in_(valid))

    if search:
        safe = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        query = query.filter(
            SSHCertificateAuthority.descr.ilike(f'%{safe}%', escape='\\')
        )

    query = query.order_by(SSHCertificateAuthority.created_at.desc(),
                           SSHCertificateAuthority.id.desc())
    if not paginated:
        items = query.all()
        return success_response(
            data=[ca.to_dict() for ca in items],
            meta={'total': len(items), 'page': 1, 'per_page': len(items), 'total_pages': 1})
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return success_response(
        data=[ca.to_dict() for ca in pagination.items],
        meta={
            'total': pagination.total,
            'page': page,
            'per_page': per_page,
            'total_pages': (pagination.total + per_page - 1) // per_page
        }
    )


@bp.route('/api/v2/ssh/cas/<int:ca_id>', methods=['GET'])
@require_auth(['read:ssh_cas'])
def get_ssh_ca(ca_id):
    """Get SSH CA details."""
    ca = db.session.get(SSHCertificateAuthority, ca_id)
    if not ca:
        return error_response('SSH CA not found', 404)

    return success_response(data=ca.to_dict())


@bp.route('/api/v2/ssh/cas/import', methods=['POST'])
@require_auth(['write:ssh_cas'])
def import_ssh_ca():
    """Import an existing SSH CA from a private key."""
    try:
        data = request.json or {}

        private_key = (data.get('private_key') or '').strip()
        if not private_key:
            return error_response('Private key is required', 400)
        if len(private_key) > 16384:
            return error_response('Private key data too large', 400)

        descr = (data.get('descr') or data.get('name') or '').strip()[:255]
        if not descr:
            return error_response('Description is required', 400)
        descr_err = validate_ca_descr(descr)
        if descr_err:
            return error_response(descr_err, 400)

        ca_type = (data.get('ca_type') or 'user').strip().lower()
        if ca_type not in ('user', 'host'):
            return error_response('Invalid CA type. Must be "user" or "host".', 400)
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'

        ca = SSHCAService.import_ca(
            descr=descr,
            ca_type=ca_type,
            private_key_pem=private_key,
            username=username,
            default_ttl=data.get('default_ttl'),
            max_ttl=data.get('max_ttl', 0),
            comment=data.get('comment'),
            allowed_principals=_allowed_principals(data),
            allow_any_principal=_opt_in(data, 'allow_any_principal'),
            allow_custom_key_id=_opt_in(data, 'allow_custom_key_id'),
        )

        AuditService.log_action(
            action='ssh_ca_imported',
            resource_type='ssh_ca',
            resource_id=str(ca.id),
            resource_name=ca.descr,
            details=f'SSH CA "{ca.descr}" imported ({ca_type}, {ca.key_type})',
            success=True,
            username=username,
        )

        try:
            from websocket.emitters import on_ssh_ca_created
            on_ssh_ca_created(ca.id, ca.descr, ca_type, username)
        except Exception:
            pass

        return created_response(
            data=ca.to_dict(),
            message='SSH CA imported successfully'
        )

    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except ValueError as e:
        AuditService.log_action(
            action='ssh_ca_import_failed',
            resource_type='ssh_ca',
            details=str(e)[:200],
            success=False,
            username=g.current_user.username if hasattr(g, 'current_user') else 'system',
        )
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f"Failed to import SSH CA: {e}")
        AuditService.log_action(
            action='ssh_ca_import_failed',
            resource_type='ssh_ca',
            details='Internal error during SSH CA import',
            success=False,
            username=g.current_user.username if hasattr(g, 'current_user') else 'system',
        )
        return error_response('Failed to import SSH CA', 500)


@bp.route('/api/v2/ssh/cas', methods=['POST'])
@require_auth(['write:ssh_cas'])
def create_ssh_ca():
    """Create a new SSH CA."""
    try:
        data = request.json or {}

        descr = (data.get('descr') or data.get('name') or '').strip()
        if not descr:
            return error_response('Description is required', 400)
        descr_err = validate_ca_descr(descr)
        if descr_err:
            return error_response(descr_err, 400)

        ca_type = (data.get('ca_type') or 'user').strip().lower()

        username = g.current_user.username if hasattr(g, 'current_user') else 'system'

        hsm_key_id = data.get('hsm_key_id')
        if hsm_key_id is not None:
            refusal = hsm_binding_refusal('an SSH CA')
            if refusal:
                return refusal
            hsm_key_id = _hsm_key_id(hsm_key_id)
            ca = SSHCAService.import_hsm_ca(
                descr=descr,
                ca_type=ca_type,
                hsm_key_id=hsm_key_id,
                username=username,
                default_ttl=data.get('default_ttl'),
                max_ttl=data.get('max_ttl', 0),
                default_extensions=data.get('default_extensions'),
                allowed_principals=_allowed_principals(data),
                allow_any_principal=_opt_in(data, 'allow_any_principal'),
                allow_custom_key_id=_opt_in(data, 'allow_custom_key_id'),
                comment=data.get('comment'),
            )
        else:
            key_type = normalize_key_type(data.get('key_type'))
            ca = SSHCAService.create_ca(
                descr=descr,
                ca_type=ca_type,
                key_type=key_type,
                username=username,
                default_ttl=data.get('default_ttl'),
                max_ttl=data.get('max_ttl', 0),
                default_extensions=data.get('default_extensions'),
                allowed_principals=_allowed_principals(data),
                allow_any_principal=_opt_in(data, 'allow_any_principal'),
                allow_custom_key_id=_opt_in(data, 'allow_custom_key_id'),
                comment=data.get('comment'),
            )

        AuditService.log_action(
            action='ssh_ca_created',
            resource_type='ssh_ca',
            resource_id=str(ca.id),
            resource_name=ca.descr,
            details=f'SSH CA "{ca.descr}" created ({ca_type}, {ca.key_type}{_hsm_detail(ca)})',
            success=True,
            username=username,
        )

        try:
            from websocket.emitters import on_ssh_ca_created
            on_ssh_ca_created(ca.id, ca.descr, ca_type, username)
        except Exception:
            pass

        return created_response(
            data=ca.to_dict(),
            message='SSH CA created successfully'
        )

    except (FipsRestricted, HaRestricted):
        raise  # the app handlers answer 400 (FIPS) and 409 (ha_mode)
    except HsmKeyBound as e:
        db.session.rollback()
        return error_response(str(e), 409)
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e), 400)
    except HsmError as e:
        db.session.rollback()
        logger.warning(f"SSH CA creation on an HSM key failed: {type(e).__name__}: {e}")
        return _hsm_error_response(e)
    except Exception as e:
        logger.error(f"Failed to create SSH CA: {e}")
        return error_response('Failed to create SSH CA', 500)


def _hsm_detail(ca):
    """', HSM key #3 'label' on provider 'name', SHA256:...' for an HSM CA's audit line."""
    if ca.key_source != 'hsm':
        return ''
    key = ca.hsm_key
    provider = key.provider.name if key is not None and key.provider is not None else ''
    return f", HSM key #{ca.hsm_key_id} '{key.label if key else ''}' on provider '{provider}', {ca.fingerprint}"


@bp.route('/api/v2/ssh/cas/<int:ca_id>', methods=['PUT'])
@require_auth(['write:ssh_cas'])
def update_ssh_ca(ca_id):
    """Update SSH CA metadata."""
    try:
        data = request.json or {}
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'

        kwargs = {}
        if 'descr' in data or 'name' in data:
            descr = (data.get('descr') or data.get('name') or '').strip()
            descr_err = validate_ca_descr(descr)
            if descr_err:
                return error_response(descr_err, 400)
            if descr:
                kwargs['descr'] = descr
        if 'default_ttl' in data:
            kwargs['default_ttl'] = data['default_ttl']
        if 'max_ttl' in data:
            kwargs['max_ttl'] = data['max_ttl']
        if 'comment' in data:
            kwargs['comment'] = data['comment']
        if 'default_extensions' in data:
            kwargs['default_extensions'] = data['default_extensions']
        if 'allowed_principals' in data:
            kwargs['allowed_principals'] = _allowed_principals(data)
        for flag in ('allow_any_principal', 'allow_custom_key_id'):
            if flag in data:
                kwargs[flag] = _opt_in(data, flag)

        ca = SSHCAService.update_ca(ca_id, **kwargs)

        AuditService.log_action(
            action='ssh_ca_updated',
            resource_type='ssh_ca',
            resource_id=str(ca.id),
            resource_name=ca.descr,
            details=f'SSH CA "{ca.descr}" updated',
            success=True,
            username=username,
        )

        try:
            from websocket.emitters import on_ssh_ca_updated
            on_ssh_ca_updated(ca.id, ca.descr, username)
        except Exception:
            pass

        return success_response(
            data=ca.to_dict(),
            message='SSH CA updated successfully'
        )

    except ValueError as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f"Failed to update SSH CA {ca_id}: {e}")
        return error_response('Failed to update SSH CA', 500)


@bp.route('/api/v2/ssh/cas/<int:ca_id>', methods=['DELETE'])
@require_auth(['delete:ssh_cas'])
def delete_ssh_ca(ca_id):
    """Delete an SSH CA."""
    ca = db.session.get(SSHCertificateAuthority, ca_id)
    if not ca:
        return error_response('SSH CA not found', 404)

    ca_name = ca.descr
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'

    try:
        SSHCAService.delete_ca(ca_id)

        AuditService.log_action(
            action='ssh_ca_deleted',
            resource_type='ssh_ca',
            resource_id=str(ca_id),
            resource_name=ca_name,
            details=f'SSH CA "{ca_name}" deleted',
            success=True,
            username=username,
        )

        try:
            from websocket.emitters import on_ssh_ca_deleted
            on_ssh_ca_deleted(ca_id, ca_name, username)
        except Exception:
            pass

        return no_content_response()

    except ValueError as e:
        return error_response(str(e), 409)
    except Exception as e:
        logger.error(f"Failed to delete SSH CA {ca_id}: {e}")
        return error_response('Failed to delete SSH CA', 500)

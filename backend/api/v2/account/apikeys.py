import json
import logging

from flask import request, g, current_app
from models import db
from models.api_key import APIKey
from auth.unified import AuthManager, require_auth, has_permission
from auth.permissions import VALID_RESOURCES, get_access, held_permissions
from services.audit_service import AuditService
from utils.response import success_response, error_response, created_response
from utils.db_transaction import safe_commit
from services.api_key_revocation import revoke_or_delete
from auth.session_reverify import confirm_account_holder
from auth import api_key_networks

from . import bp

logger = logging.getLogger(__name__)

_NARROW_CALLER = 'An API key can only grant the permissions it holds itself'


def _owner_permissions():
    """What the account holds on at least one CA (#464): a key may name a permission its owner
    holds on some CAs only, and holds it on those CAs alone (auth.unified.key_ca_scope)."""
    return held_permissions(get_access(g.current_user))


def _caller_can_grant(perm, owner_perms):
    """A scope is grantable only if both the owner and the requesting credential hold it."""
    caller_perms = list(g.permissions or []) + list(getattr(g, 'ca_scope', None) or {})
    if perm == '*':
        return '*' in owner_perms and '*' in caller_perms
    return has_permission(perm, owner_perms) and has_permission(perm, caller_perms)


def _session_proof():
    """A key outlives a password change: a session proves the holder again first. A key
    calling with its own credential is exempt, its child bounded by its scopes and expiry."""
    if getattr(g, 'auth_method', None) == 'api_key':
        return None
    return confirm_account_holder(g.current_user, request.get_json(silent=True))


def _caller_covers(api_key):
    """A key renames, revokes or deletes itself, or a sibling whose every scope it and its owner
    still hold: a narrow key that leaks cannot take down the owner's wider keys, and a sibling
    holding a scope the owner lost is left to a session, which covers them all."""
    if getattr(g, 'auth_method', None) != 'api_key' or api_key.id == getattr(g, 'api_key_id', None):
        return True
    try:
        perms = json.loads(api_key.permissions or '[]')
    except (TypeError, ValueError):
        return False
    owner_perms = _owner_permissions()
    return all(_caller_can_grant(p, owner_perms) for p in perms)


_NOT_COVERED = ('An API key can only manage a key whose every permission it and its owner both '
                'still hold; a signed-in session manages it')


_WIDER_NETWORKS = 'An API key can only create or regenerate a key limited to its own networks'


def _caller_key_networks():
    """Networks of the API key making the request: a key it creates stays inside them."""
    if getattr(g, 'auth_method', None) != 'api_key' or not getattr(g, 'api_key_id', None):
        return []
    key = db.session.get(APIKey, g.api_key_id)
    return key.networks if key else []


def _caller_key_expiry():
    """Expiry of the API key making the request: a key it creates cannot outlive it."""
    if getattr(g, 'auth_method', None) != 'api_key' or not getattr(g, 'api_key_id', None):
        return None
    key = db.session.get(APIKey, g.api_key_id)
    return key.expires_at if key else None


@bp.route('/api/v2/account/apikeys', methods=['GET'])
@require_auth()
def list_api_keys():
    """
    List all API keys for current user

    GET /api/account/apikeys
    """
    api_keys = APIKey.query.filter_by(
        user_id=g.user_id
    ).order_by(APIKey.created_at.desc()).all()

    scoped = get_access(g.current_user).scoped
    return success_response(
        data=[_with_scope(key, scoped) for key in api_keys],
        meta={'total': len(api_keys)}
    )


def _with_scope(api_key, scoped):
    """The key, with ``ca_scopes``: its permissions the owner holds on some CAs only, and those CAs."""
    from auth.permissions import ca_scopes_payload
    from auth.unified import key_ca_scope
    data = api_key.to_dict()
    data['ca_scopes'] = ca_scopes_payload(key_ca_scope(data['permissions'], scoped))
    return data


@bp.route('/api/v2/account/apikeys', methods=['POST'])
@require_auth(ca_scoped=True)
def create_api_key():
    """
    Create new API key

    POST /api/account/apikeys
    Body: {
        "name": "Automation Script",
        "permissions": ["read:cas", "write:certificates"],
        "expires_days": 365,  // optional, default 365
        "allowed_networks": ["192.0.2.0/24"]  // optional, any address when absent
    }

    Returns the key ONLY ONCE!
    """
    data = request.json

    # Validation
    if not data or not data.get('name'):
        return error_response('Name is required', 400)

    if not data.get('permissions'):
        return error_response('Permissions are required', 400)

    if not isinstance(data['permissions'], list):
        return error_response('Permissions must be a list', 400)

    # Validate permissions format — users cannot grant permissions they don't have
    user_perms = _owner_permissions()
    valid_categories = ['read', 'write', 'delete', 'admin']
    # Canonical resource set (ROLE_PERMISSIONS + admin-only resources) — see auth/permissions.py
    valid_resources = VALID_RESOURCES

    for perm in data['permissions']:
        if perm == '*':
            if '*' not in user_perms:
                return error_response('Only admins can create wildcard API keys', 403)
            if not _caller_can_grant('*', user_perms):
                return error_response(_NARROW_CALLER, 403)
            continue

        if ':' in perm:
            category, resource = perm.split(':', 1)
            if category not in valid_categories and category not in ['*']:
                return error_response(f'Invalid permission category: {category}', 400)
            if resource not in valid_resources and resource not in ['*']:
                return error_response(f'Invalid permission resource: {resource}', 400)
        else:
            return error_response(f'Invalid permission format: {perm}', 400)

        if not has_permission(perm, user_perms):
            return error_response(
                f'Cannot grant permission you do not have: {perm}',
                403,
            )
        if not _caller_can_grant(perm, user_perms):
            return error_response(_NARROW_CALLER, 403)

    try:
        networks = api_key_networks.parse(data.get('allowed_networks'))
    except ValueError as e:
        return error_response(str(e), 400)
    limits = _caller_key_networks()
    if limits and not networks:
        networks = limits
    elif not api_key_networks.within(networks, limits):
        return error_response(_WIDER_NETWORKS, 403)
    behind = api_key_networks.nodes_not_enforcing() if networks else []
    if behind:
        return error_response(
            'Source networks are enforced only once every node runs 3.1 or later; still on an older '
            f'version: {", ".join(behind)}. Create this key once the upgrade is complete.', 409,
            {'nodes': behind})

    # Check limit (max 10 keys per user by default). Expired keys don't
    # count - is_active alone doesn't capture that, expiry is derived live
    # (APIKey.is_expired) rather than persisted.
    max_keys = current_app.config.get('API_KEY_MAX_PER_USER', 10)
    existing_count = sum(
        1 for k in APIKey.query.filter_by(user_id=g.user_id, is_active=True).all()
        if not k.is_expired
    )

    if existing_count >= max_keys:
        return error_response(
            f'Maximum {max_keys} active API keys per user',
            400,
            {'current': existing_count, 'max': max_keys}
        )
    # Create API key
    auth_manager = AuthManager()

    # Resolve expiration:
    #   - key absent           -> default to 365 days
    #   - explicit None / 0    -> never expires
    #   - positive int         -> N days
    if 'expires_days' in data:
        raw_expires = data.get('expires_days')
    elif 'expires_in_days' in data:
        raw_expires = data.get('expires_in_days')
    else:
        raw_expires = 365

    if raw_expires in (None, 0, '', '0'):
        expires_days = None
    else:
        try:
            expires_days = int(raw_expires)
            if expires_days < 0:
                return error_response('expires_days must be >= 0', 400)
        except (TypeError, ValueError):
            return error_response('expires_days must be an integer or null', 400)
    # After the cheap refusals: an authenticator code is spent by the check
    refused = _session_proof()
    if refused:
        return refused

    try:
        key_info = auth_manager.create_api_key(
            user_id=g.user_id,
            name=data['name'],
            permissions=data['permissions'],
            expires_days=expires_days,
            not_after=_caller_key_expiry(),
            allowed_networks=networks,
        )

        AuditService.log_action(
            action='apikey_create',
            resource_type='api_key',
            resource_name=data['name'],
            details=f'Created API key: {data["name"]}'
                    + (f' (allowed from {", ".join(networks)})' if networks else ''),
            success=True
        )

        return created_response(
            data=key_info,
            message='API key created successfully. Save the key now - it won\'t be shown again!'
        )

    except Exception as e:
        current_app.logger.error(f"Error creating API key: {e}")
        return error_response('Failed to create API key', 500)


@bp.route('/api/v2/account/apikeys/<int:key_id>', methods=['GET'])
@require_auth()
def get_api_key(key_id):
    """
    Get API key details
    Note: Does NOT return the actual key (only hash stored)
    """
    api_key = APIKey.query.filter_by(
        id=key_id,
        user_id=g.user_id
    ).first()

    if not api_key:
        return error_response('API key not found', 404)

    return success_response(data=_with_scope(api_key, get_access(g.current_user).scoped))


@bp.route('/api/v2/account/apikeys/<int:key_id>', methods=['PATCH'])
@require_auth(ca_scoped=True)
def update_api_key(key_id):
    """
    Update API key (name only, can't change permissions)

    PATCH /api/account/apikeys/:id
    Body: {"name": "New Name"}
    """
    api_key = APIKey.query.filter_by(
        id=key_id,
        user_id=g.user_id
    ).first()

    if not api_key:
        return error_response('API key not found', 404)
    if not _caller_covers(api_key):
        return error_response(_NOT_COVERED, 403)

    data = request.json

    # Only allow updating name
    if 'name' in data:
        api_key.name = data['name']
        ok, _err = safe_commit(logger, "Failed to update API key")
        if not ok:
            return _err

    return success_response(
        data=api_key.to_dict(),
        message='API key updated'
    )


@bp.route('/api/v2/account/apikeys/<int:key_id>', methods=['DELETE'])
@require_auth(ca_scoped=True)
def delete_api_key(key_id):
    """
    Revoke/delete API key

    DELETE /api/account/apikeys/:id

    First call on a still-usable key revokes it (is_active=False, kept for
    audit history). Calling it again - or calling it on a key that has
    already expired - permanently removes the row; this is the only way
    to actually delete one.
    """
    api_key = APIKey.query.filter_by(
        id=key_id,
        user_id=g.user_id
    ).first()

    if not api_key:
        return error_response('API key not found', 404)
    if not _caller_covers(api_key):
        return error_response(_NOT_COVERED, 403)

    verb, err = revoke_or_delete(
        api_key, 'apikey', lambda verb, name: f'{verb} API key: {name}')
    if err:
        return err
    return success_response(message=f'API key {verb}')


@bp.route('/api/v2/account/apikeys/<int:key_id>/regenerate', methods=['POST'])
@require_auth(ca_scoped=True)
def regenerate_api_key(key_id):
    """
    Regenerate API key (creates new key, revokes old one)

    POST /api/account/apikeys/:id/regenerate

    Returns new key ONLY ONCE!
    """
    old_key = APIKey.query.filter_by(
        id=key_id,
        user_id=g.user_id
    ).first()

    if not old_key:
        return error_response('API key not found', 404)
    if not old_key.is_active or old_key.is_expired:
        return error_response('A revoked or expired key cannot be regenerated: create a new one', 409)

    try:
        old_perms = json.loads(old_key.permissions)
    except (TypeError, ValueError):
        return error_response('Failed to regenerate API key', 500)
    owner_perms = _owner_permissions()
    if not all(has_permission(p, owner_perms) for p in old_perms):
        return error_response('This key holds permissions you no longer have; delete it and create a new one', 403)
    if not all(_caller_can_grant(p, owner_perms) for p in old_perms):
        return error_response(_NARROW_CALLER, 403)
    # As at creation: a limited caller's key cannot regenerate a secret valid outside its networks
    networks, limits = old_key.networks, _caller_key_networks()
    if limits and not networks:
        networks = limits
    elif not api_key_networks.within(networks, limits):
        return error_response(_WIDER_NETWORKS, 403)
    # Last check before the write: an authenticator code is spent by it
    refused = _session_proof()
    if refused:
        return refused

    # Same permissions and lifetime as the old key (None: never expires)
    lifetime_days = None
    if old_key.expires_at and old_key.created_at:
        lifetime_days = max(1, round((old_key.expires_at - old_key.created_at).total_seconds() / 86400))
    auth_manager = AuthManager()

    try:
        new_key_info = auth_manager.create_api_key(
            user_id=g.user_id,
            name=old_key.name + ' (regenerated)',
            permissions=old_perms,
            expires_days=lifetime_days,
            not_after=_caller_key_expiry(),
            allowed_networks=networks,
        )

        # Revoke old key
        old_key.is_active = False
        db.session.commit()

        AuditService.log_action(
            action='apikey_regenerate',
            resource_type='api_key',
            resource_id=str(key_id),
            resource_name=old_key.name,
            details=f'Regenerated API key: {old_key.name}',
            success=True
        )

        return created_response(
            data=new_key_info,
            message='API key regenerated. Old key revoked. Save the new key now!'
        )

    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error regenerating API key: {e}")
        return error_response('Failed to regenerate API key', 500)

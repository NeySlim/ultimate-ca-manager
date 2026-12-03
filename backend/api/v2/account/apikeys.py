import hashlib
import json
import logging
import secrets

from flask import request, g, current_app
from models import db
from models.api_key import APIKey
from auth.unified import API_KEY_PREFIX, AuthManager, require_auth, has_permission
from auth.permissions import get_effective_permissions, VALID_RESOURCES
from services.audit_service import AuditService
from utils.response import success_response, error_response, created_response
from utils.db_transaction import safe_commit
from services.api_key_revocation import revoke_or_delete

from . import bp

logger = logging.getLogger(__name__)

_NARROW_CALLER = 'An API key can only grant the permissions it holds itself'
_NEEDS_READ = 'An API key needs read:apikeys to list or read the other keys of its account'
_NEEDS_WRITE = 'An API key needs write:apikeys to rename or revoke another key'
_CREATE_NEEDS_SESSION = 'An API key cannot create an API key; a signed-in session creates it'
_REGENERATE_NEEDS_SESSION = 'An API key regenerates only itself; a signed-in session regenerates another key'


def _is_api_key():
    return getattr(g, 'auth_method', None) == 'api_key'


def _scope_refusal(perm, key_id=None):
    """403 naming the scope an API key lacks to reach the keys of its account, or None.
    A session needs neither scope, and a key always reaches itself (``key_id``)."""
    if getattr(g, 'auth_method', None) != 'api_key':
        return None
    if key_id is not None and key_id == getattr(g, 'api_key_id', None):
        return None
    held = list(g.permissions or [])
    if perm == 'read:apikeys':
        return None if has_permission('read:apikeys', held) else error_response(_NEEDS_READ, 403)
    return None if has_permission('write:apikeys', held) else error_response(_NEEDS_WRITE, 403)


def _caller_can_grant(perm, owner_perms):
    """A scope is grantable only if both the owner and the requesting credential hold it."""
    caller_perms = g.permissions or []
    if perm == '*':
        return '*' in owner_perms and '*' in caller_perms
    return has_permission(perm, owner_perms) and has_permission(perm, caller_perms)


_NOT_COVERED = ('An API key can only manage a key whose every permission it and its owner both '
                'still hold; a signed-in session manages it')


def _caller_covers(api_key):
    """A key renames or revokes itself, or a sibling whose every scope it and its owner hold:
    a narrow key cannot take down the owner's wider keys. A session covers them all."""
    if not _is_api_key() or api_key.id == getattr(g, 'api_key_id', None):
        return True
    try:
        perms = json.loads(api_key.permissions or '[]')
    except (TypeError, ValueError):
        return False
    owner_perms = get_effective_permissions(g.current_user)
    return all(_caller_can_grant(p, owner_perms) for p in perms)


@bp.route('/api/v2/account/apikeys', methods=['GET'])
@require_auth()
def list_api_keys():
    """
    List all API keys for current user

    GET /api/account/apikeys
    """
    refused = _scope_refusal('read:apikeys')
    if refused:
        return refused
    api_keys = APIKey.query.filter_by(
        user_id=g.user_id
    ).order_by(APIKey.created_at.desc()).all()

    return success_response(
        data=[key.to_dict() for key in api_keys],
        meta={'total': len(api_keys)}
    )


@bp.route('/api/v2/account/apikeys', methods=['POST'])
@require_auth()
def create_api_key():
    """
    Create new API key

    POST /api/account/apikeys
    Body: {
        "name": "Automation Script",
        "permissions": ["read:cas", "write:certificates"],
        "expires_days": 365  // optional, default 365
    }

    Returns the key ONLY ONCE! A signed-in session only: a key made by a key
    would outlive the revocation of its maker.
    """
    if _is_api_key():
        return error_response(_CREATE_NEEDS_SESSION, 403)
    data = request.json

    # Validation
    if not data or not data.get('name'):
        return error_response('Name is required', 400)

    if not data.get('permissions'):
        return error_response('Permissions are required', 400)

    if not isinstance(data['permissions'], list):
        return error_response('Permissions must be a list', 400)

    # Validate permissions format — users cannot grant permissions they don't have
    user_perms = get_effective_permissions(g.current_user)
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

    try:
        key_info = auth_manager.create_api_key(
            user_id=g.user_id,
            name=data['name'],
            permissions=data['permissions'],
            expires_days=expires_days,
        )

        AuditService.log_action(
            action='apikey_create',
            resource_type='api_key',
            resource_name=data['name'],
            details=f'Created API key: {data["name"]}',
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
    refused = _scope_refusal('read:apikeys', key_id)
    if refused:
        return refused
    api_key = APIKey.query.filter_by(
        id=key_id,
        user_id=g.user_id
    ).first()

    if not api_key:
        return error_response('API key not found', 404)

    return success_response(data=api_key.to_dict())


@bp.route('/api/v2/account/apikeys/<int:key_id>', methods=['PATCH'])
@require_auth()
def update_api_key(key_id):
    """
    Update API key (name only, can't change permissions)

    PATCH /api/account/apikeys/:id
    Body: {"name": "New Name"}
    """
    refused = _scope_refusal('write:apikeys', key_id)
    if refused:
        return refused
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
@require_auth()
def delete_api_key(key_id):
    """
    Revoke/delete API key

    DELETE /api/account/apikeys/:id

    First call on a still-usable key revokes it (is_active=False, kept for
    audit history). Calling it again - or calling it on a key that has
    already expired - permanently removes the row, from a session only (403
    for an API key).
    """
    refused = _scope_refusal('write:apikeys', key_id)
    if refused:
        return refused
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


def _regenerate_in_place(api_key):
    """A key regenerating itself keeps its row (id, name, scopes, expiry): only the secret changes,
    so revoking or deleting that id still ends it. The update is conditional on the old secret
    and on the key being active, so a concurrent revoke or regeneration is never overwritten."""
    key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_prefix = key[:12]
    try:
        changed = APIKey.query.filter_by(id=api_key.id, key_hash=api_key.key_hash, is_active=True).update(
            {'key_hash': hashlib.sha256(key.encode()).hexdigest(), 'key_prefix': key_prefix},
            synchronize_session=False)
        if changed != 1:
            db.session.rollback()
            return error_response('This key changed meanwhile; it was not regenerated', 409)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error regenerating API key: {e}")
        return error_response('Failed to regenerate API key', 500)
    db.session.refresh(api_key)

    AuditService.log_action(
        action='apikey_regenerate',
        resource_type='api_key',
        resource_id=str(api_key.id),
        resource_name=api_key.name,
        details=f'Regenerated API key: {api_key.name}',
        success=True
    )
    data = api_key.to_dict()
    data['key'] = key
    return created_response(data=data, message='API key regenerated. The old secret no longer works. Save the new key now!')


@bp.route('/api/v2/account/apikeys/<int:key_id>/regenerate', methods=['POST'])
@require_auth()
def regenerate_api_key(key_id):
    """
    Regenerate an API key: from a session, a new key replaces it; by the key itself, a new secret on the same row

    POST /api/account/apikeys/:id/regenerate

    Returns new key ONLY ONCE! An API key regenerates only itself.
    """
    if _is_api_key() and key_id != getattr(g, 'api_key_id', None):
        return error_response(_REGENERATE_NEEDS_SESSION, 403)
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
    owner_perms = get_effective_permissions(g.current_user)
    if not all(has_permission(p, owner_perms) for p in old_perms):
        return error_response('This key holds permissions you no longer have; delete it and create a new one', 403)
    if not all(_caller_can_grant(p, owner_perms) for p in old_perms):
        return error_response(_NARROW_CALLER, 403)
    if _is_api_key():
        return _regenerate_in_place(old_key)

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

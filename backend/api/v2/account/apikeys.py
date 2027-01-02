import json
import logging
from datetime import timedelta

from flask import request, g, current_app
from models import db
from models.api_key import APIKey
from auth.unified import AuthManager, require_auth, has_permission
from auth.permissions import VALID_RESOURCES, get_access, held_permissions
from services.audit_service import AuditService
from utils.json_body import optional_json_object
from utils.request_fields import CHECKED, CHECKED_SECRET, Body, accepts, nullable, number, whole_number
from utils.response import success_response, error_response, created_response
from utils.db_transaction import safe_commit
from services.code_signing import profiles
from services.api_key_revocation import created_suffix, end_descendants, revoke_or_delete
from auth.session_reverify import confirm_account_holder
from auth import api_key_networks
from utils.datetime_utils import utc_now, utc_isoformat

from . import bp

logger = logging.getLogger(__name__)

_NARROW_CALLER = 'An API key can only grant the permissions it holds itself'
_NEEDS_READ = 'An API key needs read:apikeys to list or read the other keys of its account'
_NEEDS_WRITE = 'An API key needs write:apikeys to create, regenerate, rename or revoke another key'
_ANCESTOR = 'An API key cannot regenerate a key it descends from'
NAME_MAX = 100
_BAD_NAME = f'The name must be a text of 1 to {NAME_MAX} characters'


def _key_name(value):
    """The name, spaces at its ends dropped; None unless a text of 1 to NAME_MAX characters."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if 0 < len(value) <= NAME_MAX else None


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
    calling with its own credential is exempt, its child bounded by its scopes and expiry and
    ending with it."""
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


def _caller_key():
    """The API key making the request, None for a session."""
    if getattr(g, 'auth_method', None) != 'api_key' or not getattr(g, 'api_key_id', None):
        return None
    return db.session.get(APIKey, g.api_key_id)


def _caller_key_networks():
    """Networks of the API key making the request: a key it creates stays inside them."""
    key = _caller_key()
    return key.networks if key else []


def _caller_key_expiry():
    """Expiry of the API key making the request: a key it creates cannot outlive it."""
    key = _caller_key()
    return key.expires_at if key else None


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


# The holder's proof, read by confirm_account_holder
_PROOF = {'password': CHECKED_SECRET, 'code': CHECKED_SECRET}
_LIFETIME = nullable(number(0, 36500))


@bp.route('/api/v2/account/apikeys', methods=['POST'])
@require_auth(ca_scoped=True)
@accepts(Body({
    'name': CHECKED, 'permissions': CHECKED, 'expires_days': _LIFETIME, 'expires_in_days': _LIFETIME,
    'allowed_networks': CHECKED, **_PROOF}))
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

    Returns the key ONLY ONCE! Created by an API key (which needs write:apikeys), the key
    descends from it and stops working with it.
    """
    refused = _scope_refusal('write:apikeys')
    if refused:
        return refused
    data = request.get_json(silent=True)

    # Validation
    if not isinstance(data, dict) or 'name' not in data:
        return error_response('Name is required', 400)
    name = _key_name(data['name'])
    if name is None:
        return error_response(_BAD_NAME, 400)

    if not data.get('permissions'):
        return error_response('Permissions are required', 400)

    if not isinstance(data['permissions'], list):
        return error_response('permissions must be a list', 400)

    # Validate permissions format — users cannot grant permissions they don't have
    user_perms = _owner_permissions()
    valid_categories = ['read', 'write', 'delete', 'admin', 'export']
    # Canonical resource set (ROLE_PERMISSIONS + admin-only resources) — see auth/permissions.py
    valid_resources = VALID_RESOURCES

    for perm in data['permissions']:
        if perm == '*':
            if '*' not in user_perms:
                return error_response('Only admins can create wildcard API keys', 403)
            if not _caller_can_grant('*', user_perms):
                return error_response(_NARROW_CALLER, 403)
            continue

        if isinstance(perm, str) and ':' in perm:
            category, resource = perm.split(':', 1)
            if perm == profiles.PERMISSION:
                return error_response('The API key that signs code is created from its code signing profile', 400)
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
    if 'expires_days' in data and data.get('expires_in_days', data['expires_days']) != data['expires_days']:
        return error_response('expires_days and expires_in_days disagree: send expires_days only', 400,
                              details={'reason': 'invalid_value', 'field': 'expires_in_days'})
    if 'expires_days' in data:
        raw_expires = data.get('expires_days')
    elif 'expires_in_days' in data:
        raw_expires = data.get('expires_in_days')
    else:
        raw_expires = 365

    expires_days = whole_number(raw_expires) or None
    # After the cheap refusals: an authenticator code is spent by the check
    refused = _session_proof()
    if refused:
        return refused

    caller = _caller_key()
    try:
        key_info = auth_manager.create_api_key(
            user_id=g.user_id,
            name=name,
            permissions=data['permissions'],
            expires_days=expires_days,
            not_after=_caller_key_expiry(),
            allowed_networks=networks,
            parent_key_hash=caller.key_hash if caller else None,
        )

        AuditService.log_action(
            action='apikey_create',
            resource_type='api_key',
            resource_name=name,
            details=f'Created API key: {name}'
                    + (f' by API key {caller.id}' if caller else '')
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
    refused = _scope_refusal('read:apikeys', key_id)
    if refused:
        return refused
    api_key = APIKey.query.filter_by(
        id=key_id,
        user_id=g.user_id
    ).first()

    if not api_key:
        return error_response('API key not found', 404)

    return success_response(data=_with_scope(api_key, get_access(g.current_user).scoped))


@bp.route('/api/v2/account/apikeys/<int:key_id>', methods=['PATCH'])
@require_auth(ca_scoped=True)
@accepts(Body({'name': CHECKED}, read_only=(
    'id', 'key_prefix', 'permissions', 'created_at', 'expires_at', 'last_used_at', 'is_active', 'is_expired',
    'allowed_networks', 'ca_scopes')))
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
    refused = profiles.session_only(api_key)
    if refused:
        return refused

    data, refused = optional_json_object()
    if refused:
        return refused

    # Fixed at creation: sent back as they are they change nothing, sent changed they are refused
    stored = _with_scope(api_key, get_access(g.current_user).scoped)
    for field in ('permissions', 'allowed_networks', 'expires_at', 'is_active'):
        if field in data and data[field] != stored[field]:
            return error_response(f'{field} cannot be changed on an existing key: create a new key', 400,
                                  details={'reason': 'fixed_field', 'field': field})

    # Only allow updating name
    if 'name' in data:
        name = _key_name(data['name'])
        if name is None:
            return error_response(_BAD_NAME, 400)
        api_key.name = name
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
    already expired - permanently removes the row, from a session only (403
    for an API key). Either way the keys it created are revoked.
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


@bp.route('/api/v2/account/apikeys/<int:key_id>/regenerate', methods=['POST'])
@require_auth(ca_scoped=True)
@accepts(Body(_PROOF))
def regenerate_api_key(key_id):
    """
    Regenerate API key: a new secret on the same row, the old one revoked at once

    POST /api/account/apikeys/:id/regenerate

    The key keeps its id, name, permissions, networks and lifetime. Regenerated by itself it keeps
    its parent and the keys it created; by a session or another key, the keys it created are
    revoked, and the other key becomes its parent. Returns the new key ONLY ONCE!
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
    if not api_key.is_active or api_key.is_expired:
        return error_response('A revoked or expired key cannot be regenerated: create a new one', 409)
    caller = _caller_key()
    by_itself = caller is not None and caller.id == api_key.id
    # Its parent would be its own descendant: the cascade would end the caller, then the key
    if caller is not None and not by_itself \
            and api_key.key_hash in {a.key_hash for a in caller.ancestors() or []}:
        return error_response(_ANCESTOR, 403)
    # Its new secret signs code: a wide key does not get by this route what it cannot do itself (#537)
    refused = profiles.session_only(api_key)
    if refused:
        return refused

    try:
        perms = json.loads(api_key.permissions)
    except (TypeError, ValueError):
        return error_response('Failed to regenerate API key', 500)
    owner_perms = _owner_permissions()
    if not all(has_permission(p, owner_perms) for p in perms):
        return error_response('This key holds permissions you no longer have; delete it and create a new one', 403)
    if not all(_caller_can_grant(p, owner_perms) for p in perms):
        return error_response(_NARROW_CALLER, 403)
    # As at creation: a limited caller's key cannot regenerate a secret valid outside its networks
    networks, limits = api_key.networks, _caller_key_networks()
    if limits and not networks:
        networks = limits
    elif not api_key_networks.within(networks, limits):
        return error_response(_WIDER_NETWORKS, 403)
    # Last check before the write: an authenticator code is spent by it
    refused = _session_proof()
    if refused:
        return refused

    # Regenerated by itself: the same expiry; otherwise the same lifetime (None: never expires),
    # never past the key asking
    now, expires_at = utc_now(), None
    if by_itself:
        expires_at = api_key.expires_at
    elif api_key.expires_at and api_key.created_at:
        days = max(1, round((api_key.expires_at - api_key.created_at).total_seconds() / 86400))
        expires_at = now + timedelta(days=days)
    not_after = _caller_key_expiry()
    if not_after is not None and (expires_at is None or expires_at > not_after):
        expires_at = not_after

    key, key_hash, key_prefix = AuthManager.new_api_key_secret()
    old_hash = api_key.key_hash
    try:
        # The old secret keeps an inactive row, which no API key can delete: a merged archive
        # taken before cannot revive it
        retired = APIKey(user_id=api_key.user_id, key_hash=old_hash, key_prefix=api_key.key_prefix,
                         name=api_key.name, permissions=api_key.permissions,
                         created_at=api_key.created_at, expires_at=api_key.expires_at,
                         last_used_at=api_key.last_used_at, is_active=False,
                         allowed_networks=api_key.allowed_networks,
                         parent_key_hash=api_key.parent_key_hash)
        if by_itself:
            ended = 0
            APIKey.query.filter_by(parent_key_hash=old_hash).update(
                {'parent_key_hash': key_hash}, synchronize_session=False)
        else:
            ended = end_descendants(old_hash)
            if caller is not None:
                api_key.parent_key_hash = caller.key_hash
        api_key.key_hash, api_key.key_prefix = key_hash, key_prefix
        api_key.created_at, api_key.expires_at, api_key.last_used_at = now, expires_at, None
        api_key.allowed_networks = json.dumps(networks) if networks else None
        db.session.flush()  # the row leaves the old hash before the retired row takes it
        db.session.add(retired)
        profiles.move_link(old_hash, key_hash)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error regenerating API key: {e}")
        return error_response('Failed to regenerate API key', 500)

    AuditService.log_action(
        action='apikey_regenerate',
        resource_type='api_key',
        resource_id=str(key_id),
        resource_name=api_key.name,
        details=f'Regenerated API key: {api_key.name}' + profiles.reference_suffix(api_key)
                + (f' by API key {caller.id}' if caller and not by_itself else '')
                + created_suffix(ended),
        success=True
    )

    return created_response(
        data={
            'allowed_networks': api_key.networks,
            'key': key,
            'id': api_key.id,
            'name': api_key.name,
            'key_prefix': key_prefix,
            'permissions': perms,
            'created_at': utc_isoformat(api_key.created_at),
            'expires_at': utc_isoformat(api_key.expires_at),
        },
        message='API key regenerated. Old key revoked. Save the new key now!'
    )

"""
Advanced RBAC API - UCM
Custom roles and fine-grained permissions
"""

from flask import Blueprint, request
from auth.unified import require_auth
from utils.request_fields import CHECKED, Body, accepts, nullable, text
from utils.response import success_response, error_response
from auth.permissions import (
    BUILTIN_ROLES, CUSTOM_ROLE_GRANTABLE_PERMISSIONS, INHERITABLE_BUILTIN_ROLES, ROLE_SCOPABLE_PERMISSIONS,
    builtin_of, ca_scopes_payload, custom_role_chain, get_access, normalize_permission,
)
from services import rbac_scope
from models import db
from models.rbac import CustomRole, RolePermission
from services.audit.changes import changes, content
from services.audit_service import AuditService
import logging

logger = logging.getLogger(__name__)

bp = Blueprint('rbac_pro', __name__)

# What a custom role may grant: the scopes the API enforces, never a path to admin
AVAILABLE_PERMISSIONS = CUSTOM_ROLE_GRANTABLE_PERMISSIONS

@bp.route('/api/v2/rbac/permissions', methods=['GET'])
@require_auth(['admin:users'])
def list_permissions():
    """List all available permissions; ``meta.scopable`` those a role may limit to CAs."""
    return success_response(data=AVAILABLE_PERMISSIONS, meta={'scopable': ROLE_SCOPABLE_PERMISSIONS})

@bp.route('/api/v2/rbac/roles', methods=['GET'])
@require_auth(['read:users'])
def list_custom_roles():
    """List all custom roles"""
    roles = CustomRole.query.all()
    # One read: every row for a role's own ca_ids, those of existing CAs for what it inherits,
    # as the detail reads them (auth.permissions._scope_rows)
    from models import CA
    from models.ca_scope import CustomRoleCAScope
    scopes, live = {r.id: [] for r in roles}, {}
    if roles:
        for role_id, ca_id, existing in (
                db.session.query(CustomRoleCAScope.role_id, CustomRoleCAScope.ca_id, CA.id)
                .outerjoin(CA, CA.id == CustomRoleCAScope.ca_id)
                .filter(CustomRoleCAScope.role_id.in_(list(scopes)))):
            scopes[role_id].append(ca_id)
            if existing is not None:
                live.setdefault(role_id, set()).add(ca_id)
    scopes = {role_id: sorted(ids) for role_id, ids in scopes.items()}
    return success_response(data=[r.to_dict(scopes=scopes, inherited_by=live) for r in roles])

# Every built-in role name, not a copy of some of them: `auditor` was
# missing here, so a custom role could take the name of a built-in one
# while the other three were refused with a 409.
RESERVED_ROLE_NAMES = frozenset(BUILTIN_ROLES)
_ROLE_BODY = Body({
    'name': nullable(text()), 'description': CHECKED, 'permissions': CHECKED, 'inherits_from': CHECKED,
    'scoped_permissions': CHECKED, 'ca_ids': CHECKED,
}, read_only=('id', 'all_permissions', 'inherited_permissions', 'inherited_scopes', 'parent_name', 'is_system',
              'user_count', 'created_at', 'updated_at'))
MAX_ROLE_NAME_LEN = 64
MAX_ROLE_DESC_LEN = 500
MAX_ROLE_PERMS = 200


def _validate_scope(data, cleaned, role=None):
    """scoped_permissions and ca_ids of the request into ``cleaned``; an error response or None."""
    try:
        if 'scoped_permissions' in data:
            cleaned['scoped_permissions'] = rbac_scope.clean_scoped(
                data.get('scoped_permissions'), ROLE_SCOPABLE_PERMISSIONS, normalize_permission)
        if 'ca_ids' in data:
            cleaned['ca_ids'] = rbac_scope.clean_ca_ids(data.get('ca_ids'))
        permissions = cleaned.get('permissions', (role.permissions if role else None) or [])
        scoped = cleaned.get('scoped_permissions', (role.scoped_permissions if role else None) or [])
        rbac_scope.check_overlap(
            _overlap_side([normalize_permission(p) for p in permissions if isinstance(p, str)],
                          'permissions' in cleaned), scoped)
    except rbac_scope.ScopeError as e:
        return error_response(str(e), 400)
    # After the overlap check: both lists naming read:cas in one request stay a 400 (#504)
    folded = rbac_scope.fold_read_cas(permissions, scoped)
    if folded:
        cleaned['permissions'], cleaned['scoped_permissions'] = folded
    return None


def _overlap_side(permissions, sent):
    """The permissions an overlap is checked against: a stored read:cas beside write:cas is the
    one the read limit was folded into (#504), so a partial update limiting it again is no clash."""
    if sent or not rbac_scope.holds_write_cas(permissions):
        return permissions
    return [p for p in permissions if p != 'read:cas']


def _state(role) -> dict:
    return {'name': role.name, 'description': role.description, 'permissions': list(role.permissions or [])}


def _scope_details(role, before=None) -> str:
    now = rbac_scope.describe(role.scoped_permissions or [], rbac_scope.ca_ids_of('rbac_role', role.id))
    return now if before is None or before == now else f'{before} -> {now}'


def _parent_name(role) -> str:
    parent = db.session.get(CustomRole, role.inherits_from) if role.inherits_from else None
    return parent.name if parent else 'none'


def _parent_details(role, before=None) -> str:
    now = _parent_name(role)
    return f'inherits from: {now}' if before is None or before == now else f'inherits from: {before} -> {now}'


def _validate_role_payload(data, *, partial=False, role_id=None, stored=(), current_name=None):
    """Returns (cleaned_dict, error_response_or_None).

    Validates name (length, charset, reserved), description length,
    and permissions (list of strings, capped, each one in
    AVAILABLE_PERMISSIONS after legacy names are normalised; no wildcard).
    """
    cleaned = {}

    if 'name' in data or not partial:
        name = (data.get('name') or '').strip()
        if not name:
            return None, error_response("Role name is required", 400)
        if len(name) > MAX_ROLE_NAME_LEN:
            return None, error_response(f"Role name too long (max {MAX_ROLE_NAME_LEN})", 400)
        # A role named so before the name was reserved keeps it, unchanged; none takes it anew
        if name.lower() in RESERVED_ROLE_NAMES and name != (current_name or '').strip():
            return None, error_response(f"'{name}' is a reserved built-in role name", 409)
        # Charset: alnum, dash, underscore, space — no control chars / quotes
        import re as _re
        if not _re.fullmatch(r'[A-Za-z0-9 _\-]+', name):
            return None, error_response("Role name contains invalid characters", 400)
        cleaned['name'] = name

    if 'description' in data:
        desc = data.get('description') or ''
        if not isinstance(desc, str):
            return None, error_response("description must be a string", 400)
        if len(desc) > MAX_ROLE_DESC_LEN:
            return None, error_response(f"description too long (max {MAX_ROLE_DESC_LEN})", 400)
        cleaned['description'] = desc

    if 'permissions' in data:
        perms = data.get('permissions') or []
        if not isinstance(perms, list):
            return None, error_response("permissions must be a list", 400)
        if len(perms) > MAX_ROLE_PERMS:
            return None, error_response(f"Too many permissions (max {MAX_ROLE_PERMS})", 400)
        valid_keys = set(AVAILABLE_PERMISSIONS)
        # A permission the role already holds stays, ignored, rather than block the save
        kept = set(stored or ())
        normalized = []
        for p in perms:
            if not isinstance(p, str) or not p.strip():
                return None, error_response("permissions must be non-empty strings", 400)
            if len(p) > 100:
                return None, error_response("permission too long", 400)
            # Wildcards and admin-only scopes are refused: assigned roles now apply
            if normalize_permission(p) in valid_keys:
                p = normalize_permission(p)
            elif p not in kept:
                return None, error_response(f"Permission not grantable by a custom role: {p}", 400)
            if p not in normalized:
                normalized.append(p)
        cleaned['permissions'] = normalized

    if 'inherits_from' in data:
        inh = data.get('inherits_from')
        if inh is not None and (isinstance(inh, bool) or not isinstance(inh, int)):
            return None, error_response("inherits_from must be an integer role id", 400)
        if inh is not None:
            parent = db.session.get(CustomRole, inh)
            if parent is None:
                return None, error_response("Parent role not found", 404)
            # A refused parent already in place gives nothing: it does not block the save
            kept = db.session.get(CustomRole, role_id).inherits_from if role_id is not None else None
            if parent.is_system and builtin_of(parent) not in INHERITABLE_BUILTIN_ROLES and inh != kept:
                return None, error_response(
                    f"A custom role cannot inherit from '{parent.name}': of the built-in roles, "
                    "only Operator, Auditor and Viewer can be a parent", 400)
            if role_id is not None and role_id in {r.id for r in custom_role_chain(parent)}:
                return None, error_response("A role cannot inherit from itself or a descendant", 400)
        cleaned['inherits_from'] = inh

    return cleaned, None


@bp.route('/api/v2/rbac/roles', methods=['POST'])
@require_auth(['admin:users'])
@accepts(_ROLE_BODY)
def create_custom_role():
    """Create a custom role"""
    data = request.get_json() or {}
    cleaned, err = _validate_role_payload(data, partial=False)
    if err:
        return err
    err = _validate_scope(data, cleaned)
    if err:
        return err

    if CustomRole.query.filter(db.func.lower(CustomRole.name) == cleaned['name'].lower()).first():
        return error_response("Role already exists", 409)

    role = CustomRole(
        name=cleaned['name'],
        description=cleaned.get('description', ''),
        permissions=cleaned.get('permissions', []),
        scoped_permissions=cleaned.get('scoped_permissions') or None,
        inherits_from=cleaned.get('inherits_from')
    )
    db.session.add(role)
    try:
        db.session.flush()
        rbac_scope.write_ca_ids('rbac_role', role.id, cleaned.get('ca_ids', []))
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to create custom role: {e}")
        return error_response('Failed to create role', 500)
    
    AuditService.log_action(
        action='create',
        resource_type='rbac_role',
        resource_id=role.id,
        resource_name=role.name,
        details=f'Created custom role: {role.name}; {content(_state(role))}; {_scope_details(role)}; '
                f'{_parent_details(role)}',
        success=True
    )
    
    return success_response(data=role.to_dict(), message="Custom role created")

@bp.route('/api/v2/rbac/roles/<int:role_id>', methods=['GET'])
@require_auth(['read:users'])
def get_custom_role(role_id):
    """Get custom role details"""
    role = db.get_or_404(CustomRole, role_id)
    return success_response(data=role.to_dict())

@bp.route('/api/v2/rbac/roles/<int:role_id>', methods=['PUT'])
@require_auth(['admin:users'])
@accepts(_ROLE_BODY)
def update_custom_role(role_id):
    """Update a custom role"""
    role = db.get_or_404(CustomRole, role_id)
    data = request.get_json() or {}

    if getattr(role, 'is_system', False):
        return error_response("System roles cannot be modified", 403)

    cleaned, err = _validate_role_payload(data, partial=True, role_id=role_id,
                                          stored=role.permissions or [], current_name=role.name)
    if err:
        return err
    err = _validate_scope(data, cleaned, role)
    if err:
        return err
    before, scope_before, parent_before = _state(role), _scope_details(role), _parent_name(role)

    if 'name' in cleaned and cleaned['name'].lower() != role.name.lower():
        clash = CustomRole.query.filter(
            db.func.lower(CustomRole.name) == cleaned['name'].lower(),
            CustomRole.id != role_id,
        ).first()
        if clash:
            return error_response("Role name already exists", 409)

    if 'name' in cleaned and cleaned['name'].strip().lower() != role.name.strip().lower():
        from api.v2.sso.helpers import providers_using_custom_role
        cited = providers_using_custom_role(role.name)
        if cited:
            return error_response(
                f"Role is used by the role mapping of SSO provider(s): {', '.join(cited)}. "
                "Update the mapping first.", 409, details={'providers': cited})

    if 'name' in cleaned:
        role.name = cleaned['name']
    if 'description' in cleaned:
        role.description = cleaned['description']
    if 'permissions' in cleaned:
        role.permissions = cleaned['permissions']
    if 'inherits_from' in cleaned:
        role.inherits_from = cleaned['inherits_from']
    if 'scoped_permissions' in cleaned:
        role.scoped_permissions = cleaned['scoped_permissions'] or None
    if 'ca_ids' in cleaned:
        rbac_scope.write_ca_ids('rbac_role', role.id, cleaned['ca_ids'])

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update custom role {role_id}: {e}")
        return error_response('Failed to update role', 500)
    
    AuditService.log_action(
        action='update',
        resource_type='rbac_role',
        resource_id=role.id,
        resource_name=role.name,
        details=f'Updated custom role: {role.name}; {changes(before, _state(role))}; '
                f'{_scope_details(role, scope_before)}; '
                f'{_parent_details(role, parent_before)}',
        success=True
    )
    
    return success_response(data=role.to_dict(), message="Role updated")

@bp.route('/api/v2/rbac/roles/<int:role_id>', methods=['DELETE'])
@require_auth(['admin:users'])
def delete_custom_role(role_id):
    """Delete a custom role"""
    role = db.get_or_404(CustomRole, role_id)
    
    if role.is_system:
        return error_response("System roles cannot be deleted", 403)
    
    # Check if role is in use
    from models import User
    user_count = User.query.filter_by(custom_role_id=role_id).count()
    if user_count > 0:
        return error_response(f"Role is assigned to {user_count} user(s). Remove assignments first.", 409)
    if CustomRole.query.filter_by(inherits_from=role_id).count():
        return error_response("Other roles inherit from this role. Change them first.", 409)
    from api.v2.sso.helpers import providers_using_custom_role
    cited = providers_using_custom_role(role.name)
    if cited:
        return error_response(
            f"Role is used by the role mapping of SSO provider(s): {', '.join(cited)}. "
            "Update the mapping first.", 409, details={'providers': cited})
    
    role_name, state = role.name, _state(role)
    rbac_scope.drop_holder('rbac_role', role_id)
    db.session.delete(role)
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete custom role {role_id}: {e}")
        return error_response('Failed to delete role', 500)
    
    AuditService.log_action(
        action='delete',
        resource_type='rbac_role',
        resource_id=role_id,
        resource_name=role_name,
        details=f'Deleted custom role: {role_name}; {content(state)}',
        success=True
    )
    
    return success_response(message="Role deleted")

@bp.route('/api/v2/rbac/effective-permissions/<int:user_id>', methods=['GET'])
@require_auth(['admin:users'])
def get_effective_permissions(user_id):
    """Effective permissions of a user: exactly what authorisation applies. ``data`` lists
    those held on every CA, ``meta.ca_scopes`` those held on some CAs only (#464)."""
    from models import User
    user = db.get_or_404(User, user_id)
    access = get_access(user)
    return success_response(data=access.global_perms,
                            meta={'ca_scopes': ca_scopes_payload(access.scoped)})

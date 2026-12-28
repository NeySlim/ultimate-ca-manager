"""
Groups API v2.0
/api/v2/groups/* - User group management
"""

from flask import Blueprint, request, g
from auth.unified import require_auth
from utils.request_fields import CHECKED, LIST, Body, accepts, nullable, text
from utils.response import success_response, error_response, created_response, no_content_response
from models import db, User
from models.group import Group, GroupMember
from services.audit.changes import changes, content
from services.audit_service import AuditService

bp = Blueprint('groups_v2', __name__)

# Valid permissions for groups
# Derived from the permissions @require_auth actually enforces, so a group can
# only grant something that has an effect. The previous hardcoded list had
# drifted from the enforcement vocabulary (`read:certs` vs `read:certificates`,
# `write:users`/`export:audit` which no role grants), which was invisible while
# group permissions were never evaluated.
from auth.permissions import GROUP_GRANTABLE_PERMISSIONS as VALID_GROUP_PERMISSIONS
from auth.permissions import GROUP_SCOPABLE_PERMISSIONS
from services import rbac_scope


_GROUP_BODY = Body({
    'name': text(), 'description': nullable(text()), 'permissions': nullable(LIST), 'scoped_permissions': CHECKED,
    'ca_ids': CHECKED,
}, read_only=('id', 'member_count', 'members', 'created_at', 'updated_at'))


def validate_permissions(permissions):
    """Validate permissions list"""
    if not isinstance(permissions, list):
        return False, "permissions must be an array"
    if len(permissions) > 50:
        return False, "Too many permissions (max 50)"
    invalid = [p for p in permissions if p not in VALID_GROUP_PERMISSIONS]
    if invalid:
        return False, f"Invalid permissions: {invalid}"
    return True, None


def _validated_scope(data, group=None):
    """(scoped_permissions or None, ca_ids or None, folded) of the request, None where absent; or
    ScopeError. ``folded``: (permissions, scoped_permissions) to store instead, rbac_scope.fold_read_cas."""
    scoped = ca_ids = None
    if 'scoped_permissions' in data:
        scoped = rbac_scope.clean_scoped(data.get('scoped_permissions'), GROUP_SCOPABLE_PERMISSIONS)
    if 'ca_ids' in data:
        ca_ids = rbac_scope.clean_ca_ids(data.get('ca_ids'))
    from models.group import permission_list
    sent = 'permissions' in data
    permissions = (data.get('permissions') if sent else (permission_list(group.permissions) if group else [])) or []
    limited = scoped if scoped is not None else (permission_list(group.scoped_permissions) if group else [])
    # As a role (api.v2.rbac._overlap_side): stored read:cas beside write:cas is the folded limit (#504)
    checked = permissions if sent or not rbac_scope.holds_write_cas(permissions) else [
        p for p in permissions if p != 'read:cas']
    rbac_scope.check_overlap(checked, limited)
    return scoped, ca_ids, rbac_scope.fold_read_cas(permissions, limited)


def _state(group) -> dict:
    from models.group import permission_list
    return {'name': group.name, 'description': group.description, 'permissions': permission_list(group.permissions)}


def _scope_details(group, before=None) -> str:
    from models.group import permission_list
    now = rbac_scope.describe(permission_list(group.scoped_permissions), rbac_scope.ca_ids_of('group', group.id))
    return now if before is None or before == now else f'{before} -> {now}'


@bp.route('/api/v2/groups', methods=['GET'])
@require_auth(['read:groups'])
def list_groups():
    """
    List all groups
    
    GET /api/v2/groups
    Query params:
    - search: Search by name/description
    """
    search = request.args.get('search', '').strip()
    
    query = Group.query
    
    if search:
        safe_search = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        search_pattern = f'%{safe_search}%'
        query = query.filter(
            db.or_(
                Group.name.ilike(search_pattern, escape='\\'),
                Group.description.ilike(search_pattern, escape='\\')
            )
        )
    
    groups = query.order_by(Group.name).all()
    scopes = rbac_scope.ca_ids_by('group', [g.id for g in groups])
    return success_response(data=[g.to_dict(ca_ids=scopes.get(g.id)) for g in groups])


@bp.route('/api/v2/groups/available-permissions', methods=['GET'])
@require_auth(['read:groups'])
def list_group_permissions():
    """List the permissions a group may grant.

    Source of truth is GROUP_GRANTABLE_PERMISSIONS (derived from the scopes
    @require_auth actually enforces, minus admin:*/* — group membership must
    never be a path to administrator), so the picker can never offer a scope
    the backend would reject or that is silently inert.
    """
    return success_response(data=sorted(VALID_GROUP_PERMISSIONS),
                            meta={'scopable': GROUP_SCOPABLE_PERMISSIONS})


@bp.route('/api/v2/groups', methods=['POST'])
@require_auth(['write:groups'])
@accepts(_GROUP_BODY)
def create_group():
    """
    Create a new group
    
    POST /api/v2/groups
    {
        "name": "Certificate Operators",
        "description": "Team responsible for certificate management",
        "permissions": ["read:certs", "write:certs"]
    }
    """
    # Only admins can create groups
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)
    
    data = request.get_json()
    
    if not data.get('name'):
        return error_response("Group name is required", 400)
    
    if len(data['name']) > 100:
        return error_response("Group name too long (max 100 chars)", 400)
    
    if Group.query.filter_by(name=data['name']).first():
        return error_response("Group already exists", 409)
    
    # Validate permissions if provided
    permissions = data.get('permissions', [])
    if permissions:
        valid, error = validate_permissions(permissions)
        if not valid:
            return error_response(error, 400)
    
    try:
        scoped, ca_ids, folded = _validated_scope(data)
    except rbac_scope.ScopeError as e:
        return error_response(str(e), 400)
    if folded:
        permissions, scoped = folded

    group = Group(
        name=data['name'],
        description=data.get('description', '')[:500],
        permissions=permissions,
        scoped_permissions=scoped or None,
    )
    
    try:
        db.session.add(group)
        db.session.flush()
        rbac_scope.write_ca_ids('group', group.id, ca_ids or [])
        db.session.commit()
        AuditService.log_action(
            action='group_create',
            resource_type='group',
            resource_id=str(group.id),
            resource_name=group.name,
            details=f'Created group: {group.name}; {content(_state(group))}; {_scope_details(group)}',
            success=True
        )
        
        try:
            from websocket.emitters import on_group_created
            on_group_created(group.id, group.name, g.current_user.username)
        except Exception:
            pass
        
        return created_response(data=group.to_dict(), message="Group created")
    except Exception as e:
        db.session.rollback()
        return error_response('Failed to create group', 500)


@bp.route('/api/v2/groups/<int:group_id>', methods=['GET'])
@require_auth(['read:groups'])
def get_group(group_id):
    """Get group details with members"""
    group = db.session.get(Group, group_id)
    if not group:
        return error_response('Group not found', 404)
    return success_response(data=group.to_dict(include_members=True))


@bp.route('/api/v2/groups/<int:group_id>', methods=['PUT'])
@require_auth(['write:groups'])
@accepts(_GROUP_BODY)
def update_group(group_id):
    """Update a group"""
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)
    
    group = db.session.get(Group, group_id)
    if not group:
        return error_response('Group not found', 404)
    
    data = request.get_json()
    before = _state(group)
    
    if 'name' in data:
        if len(data['name']) > 100:
            return error_response("Group name too long (max 100 chars)", 400)
        existing = Group.query.filter_by(name=data['name']).first()
        if existing and existing.id != group_id:
            return error_response("Group name already exists", 409)
        group.name = data['name']
    
    if 'description' in data:
        group.description = data['description'][:500]
    
    if 'permissions' in data:
        valid, error = validate_permissions(data['permissions'])
        if not valid:
            return error_response(error, 400)
    try:
        scoped, ca_ids, folded = _validated_scope(data, group)
    except rbac_scope.ScopeError as e:
        db.session.rollback()
        return error_response(str(e), 400)
    scope_before = _scope_details(group)
    if 'permissions' in data:
        group.permissions = data['permissions']
    if folded:
        group.permissions, scoped = folded
    if scoped is not None:
        group.scoped_permissions = scoped or None
    if ca_ids is not None:
        rbac_scope.write_ca_ids('group', group.id, ca_ids)
    
    try:
        db.session.commit()
        AuditService.log_action(
            action='group_update',
            resource_type='group',
            resource_id=str(group_id),
            resource_name=group.name,
            details=f'Updated group: {group.name}; {changes(before, _state(group))}; '
                    f'{_scope_details(group, scope_before)}',
            success=True
        )
        return success_response(data=group.to_dict(), message="Group updated")
    except Exception as e:
        db.session.rollback()
        return error_response('Failed to update group', 500)


@bp.route('/api/v2/groups/<int:group_id>', methods=['DELETE'])
@require_auth(['delete:groups'])
def delete_group(group_id):
    """Delete a group"""
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)
    
    group = db.session.get(Group, group_id)
    if not group:
        return error_response('Group not found', 404)
    
    # Its requests would then be decided by anyone who may approve: the policies are changed first
    from models.policy import CertificatePolicy
    policies = [name for (name,) in db.session.query(CertificatePolicy.name).filter_by(
        approval_group_id=group_id).order_by(CertificatePolicy.name)]
    if policies:
        return error_response(
            f"Group is the approval group of: {', '.join(policies)}. Choose another group there first.", 409,
            details={'policies': policies})

    group_name = group.name
    state = {**_state(group), 'members': [name for (name,) in db.session.query(User.username).join(
        GroupMember, GroupMember.user_id == User.id).filter(GroupMember.group_id == group_id).order_by(User.username)]}
    try:
        rbac_scope.drop_holder('group', group_id)
        db.session.delete(group)
        db.session.commit()
        AuditService.log_action(
            action='group_delete',
            resource_type='group',
            resource_id=str(group_id),
            resource_name=group_name,
            details=f'Deleted group: {group_name}; {content(state)}',
            success=True
        )
        
        try:
            from websocket.emitters import on_group_deleted
            on_group_deleted(group_id, group_name, g.current_user.username)
        except Exception:
            pass
        
        return no_content_response()
    except Exception as e:
        db.session.rollback()
        return error_response('Failed to delete group', 500)


@bp.route('/api/v2/groups/<int:group_id>/members', methods=['GET'])
@require_auth(['read:groups'])
def list_group_members(group_id):
    """List members of a group"""
    group = db.session.get(Group, group_id)
    if not group:
        return error_response('Group not found', 404)
    return success_response(data=[m.to_dict() for m in group.members])


@bp.route('/api/v2/groups/<int:group_id>/members', methods=['POST'])
@require_auth(['write:groups'])
def add_group_member(group_id):
    """Add a user to a group"""
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)
    
    group = db.session.get(Group, group_id)
    if not group:
        return error_response('Group not found', 404)
    
    data = request.get_json()
    user_id = data.get('user_id')
    
    if not user_id:
        return error_response("user_id is required", 400)
    
    user = db.session.get(User, user_id)
    if not user:
        return error_response(f"User not found", 404)
    
    existing = GroupMember.query.filter_by(group_id=group_id, user_id=user_id).first()
    if existing:
        return error_response("User is already a member", 409)
    
    member = GroupMember(group_id=group_id, user_id=user_id)
    
    try:
        db.session.add(member)
        db.session.commit()
        AuditService.log_action(
            action='group_member_add',
            resource_type='group',
            resource_id=str(group_id),
            resource_name=group.name,
            details=f'Added user {user.username} to group {group.name}',
            success=True
        )
        return created_response(data=member.to_dict(), message="Member added")
    except Exception as e:
        db.session.rollback()
        return error_response('Failed to add member', 500)


@bp.route('/api/v2/groups/<int:group_id>/members/<int:user_id>', methods=['DELETE'])
@require_auth(['delete:groups'])
def remove_group_member(group_id, user_id):
    """Remove a user from a group"""
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)
    
    member = GroupMember.query.filter_by(group_id=group_id, user_id=user_id).first()
    if not member:
        return error_response('Member not found', 404)
    
    group = db.session.get(Group, group_id)
    user = db.session.get(User, user_id)
    username = user.username if user else f'#{user_id}'
    try:
        db.session.delete(member)
        db.session.commit()
        AuditService.log_action(
            action='group_member_remove',
            resource_type='group',
            resource_id=str(group_id),
            resource_name=group.name if group else str(group_id),
            details=f'Removed user {username} from group {group.name if group else group_id}',
            success=True
        )
        return no_content_response()
    except Exception as e:
        db.session.rollback()
        return error_response('Failed to remove member', 500)


@bp.route('/api/v2/groups/stats', methods=['GET'])
@require_auth(['read:groups'])
def get_groups_stats():
    """Get groups statistics"""
    total_groups = Group.query.count()
    total_members = GroupMember.query.count()
    
    return success_response(data={
        'total_groups': total_groups,
        'total_memberships': total_members
    })

"""
Custom Role Model - UCM Pro
"""

from models import db
from datetime import datetime
from utils.datetime_utils import utc_now, utc_isoformat

# System roles mirror the built-in roles, which users hold in ``User.role``.
SYSTEM_ROLE_USERS = {'Administrator': 'admin', 'Operator': 'operator',
                     'Auditor': 'auditor', 'Viewer': 'viewer', 'No access': 'none'}


class CustomRole(db.Model):
    """Custom role for fine-grained RBAC"""
    __tablename__ = 'pro_custom_roles'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text, default='')
    permissions = db.Column(db.JSON, default=list)  # List of permission strings
    # Held only on the CAs of custom_role_ca_scopes (step 184); NULL = none
    scoped_permissions = db.Column(db.JSON, nullable=True)
    inherits_from = db.Column(db.Integer, db.ForeignKey('pro_custom_roles.id'), nullable=True)
    is_system = db.Column(db.Boolean, default=False)  # Built-in roles can't be deleted
    created_at = db.Column(db.DateTime, default=utc_now)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    
    # Self-referential relationship for inheritance
    parent = db.relationship('CustomRole', remote_side=[id], backref='children')
    
    def get_all_permissions(self):
        """What the role grants, inherited permissions included (cycle-safe)."""
        from auth.permissions import custom_role_permissions
        return custom_role_permissions(self)
    
    def to_dict(self, ca_ids=None, scopes=None, inherited_by=None):
        """*ca_ids*: the role's CA ids when a list read them for every role; *scopes*: that map
        for every role; *inherited_by*: the same of existing CAs only, which the inherited scope reads."""
        if scopes is not None and ca_ids is None:
            ca_ids = scopes.get(self.id, [])
        from models import User
        builtin = SYSTEM_ROLE_USERS.get(self.name) if self.is_system else None
        try:
            query = (User.query.filter_by(role=builtin) if builtin
                     else User.query.filter_by(custom_role_id=self.id))
            user_count = query.count()
        except Exception:
            user_count = 0
        if builtin:
            # A built-in role grants what auth.permissions says, not its seeded row.
            from auth.permissions import builtin_role_shown_permissions
            permissions = all_permissions = builtin_role_shown_permissions(builtin)
        else:
            # Counted as the grid shows them: write:cas holds read:cas (#504)
            from auth.unified import with_implied
            permissions, all_permissions = self.permissions or [], with_implied(self.get_all_permissions())
        from services.rbac_scope import ca_ids_of
        from models.group import permission_list
        from auth.permissions import inherited_role_grants
        inherited, inherited_scopes = ([], {}) if builtin else inherited_role_grants(self, inherited_by)
        return {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'permissions': permissions,
            'all_permissions': all_permissions,
            # Granted on ca_ids only (#464); a built-in role has none
            'scoped_permissions': [] if builtin else permission_list(self.scoped_permissions),
            'ca_ids': [] if builtin else (ca_ids if ca_ids is not None else ca_ids_of('rbac_role', self.id)),
            'inherits_from': self.inherits_from,
            # What the parent chain grants: on every CA, and on some CAs only (#464)
            'inherited_permissions': inherited,
            'inherited_scopes': inherited_scopes,
            'parent_name': self.parent.name if self.parent else None,
            'is_system': self.is_system,
            'user_count': user_count,
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at)
        }


class RolePermission(db.Model):
    """Never read nor written: CA scopes live in custom_role_ca_scopes. Kept for older backups."""
    __tablename__ = 'pro_role_permissions'
    
    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(db.Integer, db.ForeignKey('pro_custom_roles.id'), nullable=False)
    permission = db.Column(db.String(100), nullable=False)
    resource_type = db.Column(db.String(50), nullable=True)  # e.g., 'ca', 'cert'
    resource_id = db.Column(db.Integer, nullable=True)  # Specific resource ID
    
    # Unique constraint
    __table_args__ = (db.UniqueConstraint('role_id', 'permission', 'resource_type', 'resource_id'),)
    
    def to_dict(self):
        return {
            'id': self.id,
            'role_id': self.role_id,
            'permission': self.permission,
            'resource_type': self.resource_type,
            'resource_id': self.resource_id
        }

"""Accounts, roles, groups and CAs for the CA scope tests (#464), removed after each test."""
import uuid

import pytest

from models import CA, User, db
from models.ca_scope import CustomRoleCAScope, GroupCAScope
from models.group import Group, GroupMember
from models.rbac import CustomRole

PASSWORD = 'ScopePass123!'


def tag():
    return uuid.uuid4().hex[:8]


class World:
    """Rows made through the ORM, deleted in dependency order by ``clean``."""

    def __init__(self, app):
        self.app = app
        self.made = {'cas': [], 'roles': [], 'groups': [], 'users': []}

    def ca(self, name=None):
        with self.app.app_context():
            refid = str(uuid.uuid4())
            row = CA(refid=refid, descr=name or f'scope-ca-{refid[:8]}', crt='-', subject='CN=s',
                     issuer='CN=s', serial=0)
            db.session.add(row)
            db.session.commit()
            self.made['cas'].append(row.id)
            return row.id

    def role(self, permissions=(), scoped=(), ca_ids=(), parent=None):
        with self.app.app_context():
            row = CustomRole(name=f'scope-role-{tag()}', permissions=list(permissions),
                             scoped_permissions=list(scoped) or None, inherits_from=parent)
            db.session.add(row)
            db.session.flush()
            db.session.add_all(CustomRoleCAScope(role_id=row.id, ca_id=c) for c in ca_ids)
            db.session.commit()
            self.made['roles'].append(row.id)
            return row.id

    def group(self, permissions=(), scoped=(), ca_ids=(), members=()):
        with self.app.app_context():
            row = Group(name=f'scope-group-{tag()}', permissions=list(permissions),
                        scoped_permissions=list(scoped) or None)
            db.session.add(row)
            db.session.flush()
            db.session.add_all(GroupCAScope(group_id=row.id, ca_id=c) for c in ca_ids)
            db.session.add_all(GroupMember(group_id=row.id, user_id=u) for u in members)
            db.session.commit()
            self.made['groups'].append(row.id)
            return row.id

    def user(self, role='none', custom_role=None, groups=()):
        with self.app.app_context():
            name = f'scope-user-{tag()}'
            row = User(username=name, email=f'{name}@example.test', role=role, active=True,
                       custom_role_id=custom_role)
            row.set_password(PASSWORD)
            db.session.add(row)
            db.session.flush()
            db.session.add_all(GroupMember(group_id=g, user_id=row.id) for g in groups)
            db.session.commit()
            self.made['users'].append(row.id)
            return row.id

    def login(self, user_id):
        """A test client signed in as ``user_id`` through the password route."""
        with self.app.app_context():
            name = db.session.get(User, user_id).username
        client = self.app.test_client()
        r = client.post('/api/v2/auth/login/password', json={'username': name, 'password': PASSWORD})
        assert r.status_code == 200, r.data
        return client, r.get_json()['data']

    def clean(self):
        with self.app.app_context():
            from models.api_key import APIKey
            from models.user import UserSession
            users, roles = self.made['users'], self.made['roles']
            groups, cas = self.made['groups'], self.made['cas']
            if users:
                APIKey.query.filter(APIKey.user_id.in_(users)).delete(synchronize_session=False)
                UserSession.query.filter(UserSession.user_id.in_(users)).delete(synchronize_session=False)
                GroupMember.query.filter(GroupMember.user_id.in_(users)).delete(synchronize_session=False)
                User.query.filter(User.id.in_(users)).delete(synchronize_session=False)
            if groups:
                GroupMember.query.filter(GroupMember.group_id.in_(groups)).delete(synchronize_session=False)
                GroupCAScope.query.filter(GroupCAScope.group_id.in_(groups)).delete(synchronize_session=False)
                Group.query.filter(Group.id.in_(groups)).delete(synchronize_session=False)
            if roles:
                CustomRoleCAScope.query.filter(CustomRoleCAScope.role_id.in_(roles)).delete(
                    synchronize_session=False)
                for role_id in reversed(roles):  # children first
                    CustomRole.query.filter_by(id=role_id).delete(synchronize_session=False)
            if cas:
                CustomRoleCAScope.query.filter(CustomRoleCAScope.ca_id.in_(cas)).delete(synchronize_session=False)
                GroupCAScope.query.filter(GroupCAScope.ca_id.in_(cas)).delete(synchronize_session=False)
                CA.query.filter(CA.id.in_(cas)).delete(synchronize_session=False)
            db.session.commit()


@pytest.fixture
def world(app):
    made = World(app)
    yield made
    made.clean()

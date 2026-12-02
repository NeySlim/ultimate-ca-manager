"""The built-in role `none` (#464): an account that holds nothing of its own.

A limit to some CAs only narrows what a custom role or a group grants; the built-in role is
added on top of it, and `viewer` reads every CA. `none` grants nothing, so an account built on
it holds exactly what its custom role and groups give. Accepted wherever a built-in role is
chosen (account creation, CSV import, SSO role mapping and default role), and its name is
reserved for a custom role.
"""
import io
import json
import uuid

import pytest

from auth.permissions import BUILTIN_ROLES, ROLE_PERMISSIONS, get_effective_permissions
from models import User, db
from models.rbac import SYSTEM_ROLE_USERS
from models.sso import SSOProvider

pytestmark = pytest.mark.usefixtures('drop_new_users')

PASSWORD = 'NoAccessPass123!'


def _tag():
    return uuid.uuid4().hex[:8]


def test_none_is_a_built_in_role_with_no_permission():
    assert 'none' in BUILTIN_ROLES
    assert ROLE_PERMISSIONS['none'] == []
    assert SYSTEM_ROLE_USERS['No access'] == 'none'


def test_an_account_created_as_none_holds_nothing_and_reads_nothing(app, auth_client):
    name = f'none-{_tag()}'
    r = auth_client.post('/api/v2/users', json={'username': name, 'password': PASSWORD,
                                                'email': f'{name}@example.test', 'role': 'none'})
    assert r.status_code in (200, 201), r.data
    assert r.get_json()['data']['role'] == 'none'
    with app.app_context():
        assert get_effective_permissions(User.query.filter_by(username=name).one()) == []

    c = app.test_client()
    login = c.post('/api/v2/auth/login/password', json={'username': name, 'password': PASSWORD})
    assert login.status_code == 200, login.data
    assert login.get_json()['data']['permissions'] == []
    assert c.get('/api/v2/certificates').status_code == 403
    assert c.get('/api/v2/cas').status_code == 403


def test_an_account_can_be_moved_to_none(app, auth_client, create_user):
    user = create_user(username=f'tonone-{_tag()}', role='viewer')
    r = auth_client.put(f"/api/v2/users/{user['id']}", json={'role': 'none'})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(User, user['id']).role == 'none'


def test_the_csv_import_keeps_none(app, auth_client):
    name = f'csvnone-{_tag()}'
    body = ('username,email,full_name,role,password\n'
            f'{name},{name}@example.test,No Access,none,{PASSWORD}\n')
    r = auth_client.post('/api/v2/users/import',
                         data={'file': (io.BytesIO(body.encode()), 'none.csv')},
                         content_type='multipart/form-data')
    assert r.status_code in (200, 201), r.data
    with app.app_context():
        assert User.query.filter_by(username=name).one().role == 'none'


def test_a_custom_role_cannot_be_called_none(auth_client):
    r = auth_client.post('/api/v2/rbac/roles', json={'name': 'None', 'permissions': ['read:cas']})
    assert r.status_code == 409, r.data


def test_a_custom_role_named_none_before_3_5_stays_editable(app, auth_client):
    """Made on 3.4, when `none` was free: saved under its own name, renamed only to a free one."""
    from models.rbac import CustomRole
    with app.app_context():
        row = CustomRole(name='None', permissions=['read:cas'])
        db.session.add(row)
        db.session.commit()
        role_id = row.id
    try:
        r = auth_client.put(f'/api/v2/rbac/roles/{role_id}',
                            json={'name': 'None', 'description': 'kept', 'permissions': ['read:cas']})
        assert r.status_code == 200, r.data
        assert auth_client.put(f'/api/v2/rbac/roles/{role_id}', json={'name': 'none'}).status_code == 409
        assert auth_client.put(f'/api/v2/rbac/roles/{role_id}', json={'name': 'viewer'}).status_code == 409
        renamed = f'was-none-{_tag()}'
        assert auth_client.put(f'/api/v2/rbac/roles/{role_id}', json={'name': renamed}).status_code == 200
        assert auth_client.put(f'/api/v2/rbac/roles/{role_id}', json={'name': 'None'}).status_code == 409
    finally:
        with app.app_context():
            CustomRole.query.filter_by(id=role_id).delete()
            db.session.commit()


@pytest.fixture
def provider(app):
    made = []

    def _make(**kw):
        with app.app_context():
            p = SSOProvider(name=f'none-sso-{_tag()}', provider_type='ldap', enabled=True,
                            auto_create_users=True, **kw)
            db.session.add(p)
            db.session.commit()
            made.append(p.id)
            return p.id

    yield _make
    with app.app_context():
        SSOProvider.query.filter(SSOProvider.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def test_the_sso_role_mapping_resolves_none_and_ranks_it_lowest(app, provider):
    from api.v2.sso.helpers import _resolve_mapped_roles, _resolve_role
    with app.app_context():
        p = db.session.get(SSOProvider, provider(role_mapping=json.dumps({'pki': 'none', 'ro': 'viewer'}),
                                                 default_role='none'))
        assert _resolve_mapped_roles(p, {'groups': ['pki']}) == ('none', None)
        assert _resolve_mapped_roles(p, {'groups': ['pki', 'ro']}) == ('viewer', None)
        p.role_mapping = None
        assert _resolve_role(p, {'groups': []}) == 'none'


def test_what_the_empty_role_choices_of_a_provider_do(app, provider):
    """The labels of the SSO form: a rule without base role gives the default role (Viewer when
    there is none) to a new account; no default role refuses whoever no rule admits."""
    from api.v2.sso.helpers import _resolve_mapped_roles, _resolve_role, sso_admission
    from models.rbac import CustomRole
    with app.app_context():
        custom = CustomRole(name=f'sso-scope-{_tag()}', permissions=['read:templates'])
        db.session.add(custom)
        db.session.commit()
        try:
            rule = json.dumps({'ops': {'role': None, 'custom_role': custom.name}})
            p = db.session.get(SSOProvider, provider(role_mapping=rule, default_role='auditor'))
            assert sso_admission(p, {'groups': ['ops']})
            assert _resolve_mapped_roles(p, {'groups': ['ops']})[0] is None
            assert _resolve_role(p, {'groups': ['ops']}) == 'auditor'
            p.default_role = ''
            assert sso_admission(p, {'groups': ['ops']})
            assert _resolve_role(p, {'groups': ['ops']}) == 'viewer'
            assert not sso_admission(p, {'groups': ['other']})
            p.role_mapping = None
            assert not sso_admission(p, {'groups': ['ops']})
            p.default_role = 'none'
            assert sso_admission(p, {'groups': []})
            db.session.rollback()
        finally:
            db.session.delete(db.session.get(CustomRole, custom.id))
            db.session.commit()


def test_a_provider_takes_none_as_its_default_role(auth_client):
    r = auth_client.post('/api/v2/sso/providers', json={
        'name': f'none-sso-{_tag()}', 'provider_type': 'oauth2', 'enabled': False,
        'default_role': 'none'})
    data = (r.get_json() or {}).get('data') or {}
    try:
        assert r.status_code in (200, 201), r.data
        assert data['default_role'] == 'none'
    finally:
        if data.get('id'):
            auth_client.delete(f"/api/v2/sso/providers/{data['id']}")

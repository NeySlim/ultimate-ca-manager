"""Every session answer names the permissions held on some CAs only (#464).

`permissions` lists what the account holds on every CA; `ca_scopes` maps each permission held
on some CAs only to their ids. The password sign-in, `/auth/verify`, the unlock and the LDAP
sign-in build it from the same place, so the interface gates on what the API enforces. An
administrator has none. The shapes are kept in contracts/api/auth_*_scoped.json.
"""
import json

import pytest

from models import User, UserSSOIdentity, db
from models.rbac import CustomRole
from tests.api_contract import assert_contract
from tests.ca_scope_support import PASSWORD, tag, world  # noqa: F401 (fixture)


@pytest.fixture
def limited(world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    role = world.role(permissions=['read:templates'], scoped=['read:certificates', 'write:certificates'],
                      ca_ids=[ca1])
    user = world.user(custom_role=role)
    world.group(scoped=['read:certificates'], ca_ids=[ca2], members=[user])
    expected = {'read:certificates': sorted([ca1, ca2]), 'write:certificates': [ca1]}
    return user, role, expected


def test_the_password_sign_in_and_the_session_check_name_the_scopes(world, limited):  # noqa: F811
    user, _role, expected = limited
    client, login = world.login(user)
    assert_contract('auth_login_password_scoped', login)
    assert login['permissions'] == ['read:templates']
    assert login['ca_scopes'] == expected
    verify = client.get('/api/v2/auth/verify').get_json()['data']
    assert_contract('auth_verify_scoped', verify)
    assert verify['ca_scopes'] == expected and verify['permissions'] == ['read:templates']


def test_the_unlock_names_the_scopes(world, limited):  # noqa: F811
    user, _role, expected = limited
    client, _login = world.login(user)
    assert client.post('/api/v2/auth/lock', json={'reason': 'manual'}).status_code == 200
    r = client.post('/api/v2/auth/unlock/password', json={'password': PASSWORD})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['ca_scopes'] == expected


def test_the_ldap_sign_in_names_the_scopes(app, monkeypatch, world, limited):  # noqa: F811
    import api.v2.sso.ldap_routes as ldap_routes
    from models.sso import SSOProvider, SSOSession
    from models.user import UserSession
    _user, role, expected = limited
    with app.app_context():
        role_name = db.session.get(CustomRole, role).name
        provider = SSOProvider(
            name=f'scope-ldap-{tag()}', provider_type='ldap', enabled=True, auto_create_users=True,
            ldap_server='ldap.example.test', ldap_port=389, ldap_base_dn='dc=example,dc=test',
            ldap_user_filter='(uid={username})', ldap_username_attr='uid', ldap_email_attr='mail',
            ldap_fullname_attr='cn', role_mapping=json.dumps({'pki': {'role': 'none', 'custom_role': role_name}}))
        db.session.add(provider)
        db.session.commit()
        provider_id = provider.id
    name = f'scopeldap{tag()}'
    monkeypatch.setattr(ldap_routes, '_ldap_authenticate_user', lambda p, u, pw, before_bind=None: ({
        'dn': f'uid={name}', 'uid': name, 'username': name, 'email': f'{name}@example.test',
        'fullname': name, 'groups': ['pki']}, None))
    try:
        r = app.test_client().post('/api/v2/sso/ldap/login', json={
            'username': name, 'password': 'pw', 'provider_id': provider_id})
        assert r.status_code == 200, r.data
        data = r.get_json()['data']
        assert data['role'] == 'none'
        # The role's own CA only: the group of the other account is not this one's
        assert data['ca_scopes'] == {'read:certificates': [expected['write:certificates'][0]],
                                     'write:certificates': expected['write:certificates']}
    finally:
        with app.app_context():
            ids = [u.id for u in User.query.filter_by(username=name)]
            UserSession.query.filter(UserSession.user_id.in_(ids)).delete(synchronize_session=False)
            UserSSOIdentity.query.filter(db.or_(UserSSOIdentity.user_id.in_(ids),
                                                UserSSOIdentity.provider_id == provider_id)).delete(
                synchronize_session=False)
            SSOSession.query.filter_by(provider_id=provider_id).delete()
            User.query.filter(User.id.in_(ids)).delete(synchronize_session=False)
            SSOProvider.query.filter_by(id=provider_id).delete()
            db.session.commit()


def test_an_administrator_has_no_scope(app):
    client = app.test_client()
    login = client.post('/api/v2/auth/login', json={'username': 'admin', 'password': 'changeme123'})
    assert login.get_json()['data']['ca_scopes'] == {}
    assert client.get('/api/v2/auth/verify').get_json()['data']['ca_scopes'] == {}

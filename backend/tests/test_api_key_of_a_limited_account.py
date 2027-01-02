"""An account that is not an administrator names the permissions of its key one by one (#536):
the server refuses it a wildcard, and takes every permission a role can hold."""
import uuid

import pytest

from auth.permissions import CUSTOM_ROLE_GRANTABLE_PERMISSIONS, ROLE_PERMISSIONS, ROLE_SCOPABLE_PERMISSIONS

PASSWORD = 'Str0ng!Passw0rd#9x'


@pytest.fixture
def account(app, auth_client, create_user):
    """Signs in an account of a built-in role, with a custom role of ``permissions`` when given."""
    roles, people = [], []

    def make(role, permissions=None, limits=None):
        name = f'key-{uuid.uuid4().hex[:8]}'
        user = create_user(username=name, password=PASSWORD, role=role)
        people.append(user['id'])
        if permissions:
            made = auth_client.post('/api/v2/rbac/roles', json={'name': name, 'permissions': permissions, **(limits or {})})
            assert made.status_code in (200, 201), made.data
            roles.append(made.get_json()['data']['id'])
            r = auth_client.put(f"/api/v2/users/{user['id']}", json={'custom_role_id': roles[-1]})
            assert r.status_code == 200, r.data
        client = app.test_client()
        login = client.post('/api/v2/auth/login/password', json={'username': name, 'password': PASSWORD})
        assert login.status_code == 200, login.data
        return client, login.get_json()['data']['permissions']

    yield make
    for user_id in people:
        auth_client.delete(f'/api/v2/users/{user_id}')
    for role_id in roles:
        auth_client.delete(f'/api/v2/rbac/roles/{role_id}')


def _create(client, permissions):
    return client.post('/api/v2/account/apikeys',
                       json={'name': 'limited', 'permissions': permissions, 'password': PASSWORD})


@pytest.mark.parametrize('role, extra', [
    *((role, None) for role in sorted(ROLE_PERMISSIONS) if '*' not in ROLE_PERMISSIONS[role] and ROLE_PERMISSIONS[role]),
    ('none', list(CUSTOM_ROLE_GRANTABLE_PERMISSIONS)),
])
def test_a_key_takes_everything_its_owner_is_told_it_holds(account, role, extra):
    client, held = account(role, extra)
    assert held and '*' not in held
    if extra:
        assert set(held) >= set(extra)
        # But signing code: only the key made from a code signing profile does (#537)
        r = _create(client, held)
        assert r.status_code == 400 and 'code signing profile' in r.get_json()['message'], r.data
    held = [p for p in held if p != 'sign:code_signing']
    r = _create(client, held)
    assert r.status_code == 201, r.data
    assert set(r.get_json()['data']['permissions']) == set(held)


def test_a_key_takes_what_its_owner_holds_on_some_cas(auth_client, account, create_ca):
    ca_id = create_ca(cn=f'Key scope {uuid.uuid4().hex[:6]}')['id']
    client, _ = account('none', ['read:dashboard'], {'ca_ids': [ca_id], 'scoped_permissions': ROLE_SCOPABLE_PERMISSIONS})
    told = client.get('/api/v2/auth/verify').get_json()['data']
    assert set(told['ca_scopes']) == set(ROLE_SCOPABLE_PERMISSIONS)
    r = _create(client, told['permissions'] + list(told['ca_scopes']))
    assert r.status_code == 201, r.data


@pytest.mark.parametrize('wildcard', ['*', 'read:*', 'export:*'])
def test_a_wildcard_is_for_an_administrator(account, wildcard):
    client, _ = account('none', ['read:certificates', 'read:private_keys', 'read:audit', 'export:audit'])
    assert _create(client, [wildcard]).status_code == 403


def test_the_key_of_an_account_that_reads_private_keys_exports_one(app, account, create_ca, create_cert):
    ca = create_ca(cn=f'Key export {uuid.uuid4().hex[:6]}')
    cert = create_cert(cn=f'k{uuid.uuid4().hex[:6]}.example.com', ca_id=ca['id'])
    client, held = account('none', ['read:certificates', 'read:private_keys'])
    key = _create(client, [p for p in held if p.startswith('read:')]).get_json()['data']['key']
    r = app.test_client().post(f"/api/v2/certificates/{cert['id']}/export", headers={'X-API-Key': key},
                               json={'format': 'pkcs12', 'password': 'Exp0rt!pass99'})
    assert r.status_code == 200, r.data

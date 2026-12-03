"""API keys and the CA scope (#464): a key holds its owner's scope, read again at each request.

The key stores permission names only. A permission its owner holds on some CAs only is held by
the key on those CAs, as they are at the request: a CA taken out of the owner's role is out of
every key at the next call. `*` and `read:*` stand for the limited permissions too. An account
may give a key a permission it holds on some CAs only; never one it does not hold at all.
"""
import pytest

from auth.unified import AuthManager
from models import db
from tests.ca_scope_support import PASSWORD, world  # noqa: F401 (fixture)


@pytest.fixture
def limited(world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    role = world.role(permissions=['read:templates'], scoped=['read:certificates', 'write:certificates'],
                      ca_ids=[ca1])
    user = world.user(custom_role=role)
    return {'user': user, 'role': role, 'ca1': ca1, 'ca2': ca2}


def _mint(client, permissions):
    r = client.post('/api/v2/account/apikeys', json={'name': 'scoped', 'permissions': permissions,
                                                     'password': PASSWORD})
    return r, (r.get_json() or {}).get('data') or {}


def _seen_by(app, key):
    """What the key holds at this request: (permissions, ca_scopes) of /auth/verify."""
    data = app.test_client().get('/api/v2/auth/verify', headers={'X-API-Key': key}).get_json()['data']
    return data['permissions'], data['ca_scopes']


def test_a_limited_account_mints_a_key_that_holds_its_scope(app, world, limited):  # noqa: F811
    client, _ = world.login(limited['user'])
    r, key = _mint(client, ['read:certificates', 'write:certificates', 'read:templates'])
    assert r.status_code == 201, r.data
    permissions, scopes = _seen_by(app, key['key'])
    assert permissions == ['read:templates']
    assert scopes == {'read:certificates': [limited['ca1']], 'write:certificates': [limited['ca1']]}
    # Closed where no route declares the scope
    assert app.test_client().get('/api/v2/discovery', headers={'X-API-Key': key['key']}).status_code == 403
    listed = client.get('/api/v2/account/apikeys').get_json()['data']
    assert next(k for k in listed if k['id'] == key['id'])['ca_scopes'] == scopes


def test_a_ca_taken_out_of_the_role_is_out_of_the_key_at_the_next_request(app, auth_client, world, limited):  # noqa: F811
    client, _ = world.login(limited['user'])
    _r, key = _mint(client, ['read:certificates'])
    assert _seen_by(app, key['key'])[1] == {'read:certificates': [limited['ca1']]}
    r = auth_client.put(f"/api/v2/rbac/roles/{limited['role']}", json={'ca_ids': [limited['ca2']]})
    assert r.status_code == 200, r.data
    assert _seen_by(app, key['key'])[1] == {'read:certificates': [limited['ca2']]}
    auth_client.put(f"/api/v2/rbac/roles/{limited['role']}", json={'scoped_permissions': []})
    assert _seen_by(app, key['key']) == ([], {})


@pytest.mark.parametrize('stored, expected', [
    (['read:*'], {'read:certificates'}),
    (['*'], {'read:certificates', 'write:certificates'}),
    (['write:*'], {'write:certificates'}),
])
def test_wildcards_stand_for_the_limited_permissions_too(app, limited, stored, expected):
    with app.app_context():
        key = AuthManager().create_api_key(limited['user'], 'wide', stored)['key']
    permissions, scopes = _seen_by(app, key)
    assert set(scopes) == expected
    assert all(ids == [limited['ca1']] for ids in scopes.values())
    assert not set(permissions) & expected


def test_an_account_cannot_give_a_key_what_it_holds_nowhere(world):  # noqa: F811
    ca1 = world.ca()
    reader = world.user(custom_role=world.role(scoped=['read:certificates'], ca_ids=[ca1]))
    client, _ = world.login(reader)
    r, _key = _mint(client, ['write:certificates'])
    assert r.status_code == 403 and 'Cannot grant permission you do not have' in r.get_data(as_text=True)


def test_a_key_cannot_mint_a_key_wider_than_itself(app, world, limited):  # noqa: F811
    # A key reaches other keys with write:apikeys, a global permission of the account
    role = world.role(permissions=['read:templates', 'write:apikeys'],
                      scoped=['read:certificates', 'write:certificates'], ca_ids=[limited['ca1']])
    client, _ = world.login(world.user(custom_role=role))
    _r, narrow = _mint(client, ['read:certificates', 'write:apikeys'])
    keyed = app.test_client()
    r = keyed.post('/api/v2/account/apikeys', headers={'X-API-Key': narrow['key']},
                   json={'name': 'child', 'permissions': ['write:certificates']})
    assert r.status_code == 403, r.data
    r = keyed.post('/api/v2/account/apikeys', headers={'X-API-Key': narrow['key']},
                   json={'name': 'child', 'permissions': ['read:certificates']})
    assert r.status_code == 201, r.data


def test_regenerating_keeps_a_limited_permission(world, limited):  # noqa: F811
    client, _ = world.login(limited['user'])
    _r, key = _mint(client, ['write:certificates'])
    r = client.post(f"/api/v2/account/apikeys/{key['id']}/regenerate", json={'password': PASSWORD})
    assert r.status_code in (200, 201), r.data


def test_an_admin_key_has_no_scope(app, auth_client):
    r = auth_client.post('/api/v2/account/apikeys', json={'name': 'admin-scope', 'permissions': ['*'],
                                                          'password': 'changeme123'})
    assert r.status_code == 201, r.data
    key = r.get_json()['data']
    try:
        assert _seen_by(app, key['key']) == (['*'], {})
    finally:
        with app.app_context():
            from models.api_key import APIKey
            APIKey.query.filter_by(id=key['id']).delete()
            db.session.commit()

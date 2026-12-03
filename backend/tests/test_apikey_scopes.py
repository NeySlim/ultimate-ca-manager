"""No API key creates a key or regenerates another one: a signed-in session does. A key acts on
itself without a scope; renaming or revoking another key of its account needs write:apikeys
(read:apikeys to list or read one), and it never deletes a key, it revokes.
A key regenerates itself on its own row: the old secret dies, nothing else is left behind."""
import json
import uuid

import pytest

from auth.permissions import CUSTOM_ROLE_GRANTABLE_PERMISSIONS, ROLE_PERMISSIONS
from models import db
from models.api_key import APIKey
from tests.conftest import get_json

BASE = '/api/v2/account/apikeys'
SCOPE = 'read:truststore'


def _login(app, username, password='TestPass123!'):
    c = app.test_client()
    r = c.post('/api/v2/auth/login', data=json.dumps({'username': username, 'password': password}),
               content_type='application/json')
    assert r.status_code == 200, r.data
    return c


@pytest.fixture
def account(app, create_user):
    """An operator signed in, its keys removed afterwards."""
    username = f'apikey-scopes-{uuid.uuid4().hex[:8]}'
    user = create_user(username=username, role='operator')
    session = _login(app, username)

    def make(permissions, name='k'):
        r = session.post(BASE, json={'name': name, 'permissions': permissions})
        assert r.status_code == 201, r.data
        return get_json(r)['data']
    yield session, make
    with app.app_context():
        APIKey.query.filter_by(user_id=user['id']).delete()
        db.session.commit()


def _as(app, key, method, url, body=None):
    kwargs = {'headers': {'X-API-Key': key['key']}}
    if body is not None:
        kwargs['json'] = body
    return getattr(app.test_client(), method)(url, **kwargs)


def _message(r):
    return get_json(r).get('message', '')


def test_a_key_without_the_scope_acts_on_itself_only(app, account):
    _, make = account
    key, sibling = make([SCOPE], 'self'), make([SCOPE], 'sibling')

    r = _as(app, key, 'post', BASE, {'name': 'child', 'permissions': [SCOPE]})
    assert r.status_code == 403 and 'signed-in session' in _message(r), r.data
    r = _as(app, key, 'get', BASE)
    assert r.status_code == 403 and 'read:apikeys' in _message(r), r.data
    r = _as(app, key, 'get', f"{BASE}/{sibling['id']}")
    assert r.status_code == 403 and 'read:apikeys' in _message(r), r.data
    for method, url, body in (('patch', f"{BASE}/{sibling['id']}", {'name': 'x'}),
                              ('delete', f"{BASE}/{sibling['id']}", None)):
        r = _as(app, key, method, url, body)
        assert r.status_code == 403 and 'write:apikeys' in _message(r), (method, url, r.data)
    r = _as(app, key, 'post', f"{BASE}/{sibling['id']}/regenerate", {})
    assert r.status_code == 403 and 'signed-in session' in _message(r), r.data
    with app.app_context():
        row = db.session.get(APIKey, sibling['id'])
        assert row.is_active and row.name == 'sibling'

    assert _as(app, key, 'get', f"{BASE}/{key['id']}").status_code == 200
    assert _as(app, key, 'patch', f"{BASE}/{key['id']}", {'name': 'renamed'}).status_code == 200


def _row(app, key_id):
    with app.app_context():
        k = db.session.get(APIKey, key_id)
        return {'id': k.id, 'name': k.name, 'permissions': k.permissions, 'expires_at': k.expires_at,
                'created_at': k.created_at, 'key_hash': k.key_hash, 'key_prefix': k.key_prefix,
                'is_active': k.is_active, 'user_id': k.user_id}


def _count(app, user_id):
    with app.app_context():
        return APIKey.query.filter_by(user_id=user_id).count()


def test_a_key_regenerates_itself_on_the_same_row(app, account):
    _, make = account
    key = make([SCOPE], 'self')
    before = _row(app, key['id'])
    rows = _count(app, before['user_id'])

    r = _as(app, key, 'post', f"{BASE}/{key['id']}/regenerate", {})
    assert r.status_code == 201, r.data
    fresh = get_json(r)['data']
    after = _row(app, key['id'])
    assert fresh['id'] == key['id'] and fresh['key'] != key['key']
    assert after['key_hash'] != before['key_hash'] and after['key_prefix'] == fresh['key'][:12]
    for field in ('id', 'name', 'permissions', 'expires_at', 'created_at', 'is_active'):
        assert after[field] == before[field], field
    assert _count(app, before['user_id']) == rows

    assert _as(app, key, 'get', f"{BASE}/{key['id']}").status_code == 401
    assert _as(app, fresh, 'get', f"{BASE}/{key['id']}").status_code == 200


@pytest.mark.parametrize('end', ['revoke', 'delete'])
def test_ending_the_regenerated_key_ends_its_new_secret(app, account, end):
    session, make = account
    key = make([SCOPE], 'self')
    fresh = get_json(_as(app, key, 'post', f"{BASE}/{key['id']}/regenerate", {}))['data']
    assert session.delete(f"{BASE}/{key['id']}").status_code == 200
    if end == 'delete':
        assert session.delete(f"{BASE}/{key['id']}").status_code == 200
    assert _as(app, fresh, 'get', f"{BASE}/{key['id']}").status_code == 401


def test_a_key_revokes_itself_but_never_deletes(app, account):
    session, make = account
    key = make([SCOPE], 'self')
    r = _as(app, key, 'delete', f"{BASE}/{key['id']}")
    assert r.status_code == 200 and _message(r) == 'API key revoked', r.data

    holder, sibling = make(['write:apikeys', SCOPE], 'holder'), make([SCOPE], 'sibling')
    assert _as(app, holder, 'delete', f"{BASE}/{sibling['id']}").status_code == 200
    r = _as(app, holder, 'delete', f"{BASE}/{sibling['id']}")
    assert r.status_code == 403 and 'signed-in session' in _message(r), r.data
    with app.app_context():
        assert db.session.get(APIKey, sibling['id']) is not None
    r = session.delete(f"{BASE}/{sibling['id']}")
    assert r.status_code == 200 and _message(r) == 'API key deleted', r.data


def test_the_scopes_let_a_key_manage_the_other_keys(app, account):
    _, make = account
    reader = make(['read:apikeys'], 'reader')
    holder = make(['write:apikeys', SCOPE], 'holder')
    sibling = make([SCOPE], 'sibling')

    r = _as(app, reader, 'get', BASE)
    assert r.status_code == 200 and get_json(r)['meta']['total'] == 3, r.data
    assert _as(app, reader, 'get', f"{BASE}/{sibling['id']}").status_code == 200
    assert _as(app, reader, 'delete', f"{BASE}/{sibling['id']}").status_code == 403

    assert _as(app, holder, 'patch', f"{BASE}/{sibling['id']}", {'name': 'renamed'}).status_code == 200
    r = _as(app, holder, 'delete', f"{BASE}/{sibling['id']}")
    assert r.status_code == 200 and _message(r) == 'API key revoked', r.data


@pytest.mark.parametrize('scopes', [['write:apikeys', SCOPE], ['write:*'], ['*']])
def test_no_key_creates_a_key_or_regenerates_another(app, auth_client, account, scopes):
    """Even a wildcard key: a key minted or regenerated by a key would outlive the revocation of its maker."""
    session, make = account
    admin = scopes != ['write:apikeys', SCOPE]
    if admin:
        holder = get_json(auth_client.post(BASE, json={'name': 'admin-key', 'permissions': scopes}))['data']
        sibling = get_json(auth_client.post(BASE, json={'name': 'admin-sib', 'permissions': [SCOPE]}))['data']
    else:
        holder, sibling = make(scopes, 'holder'), make([SCOPE], 'sibling')
    user_id = _row(app, holder['id'])['user_id']
    rows, before = _count(app, user_id), _row(app, sibling['id'])
    try:
        r = _as(app, holder, 'post', BASE, {'name': 'child', 'permissions': [SCOPE]})
        assert r.status_code == 403 and 'signed-in session' in _message(r), r.data
        r = _as(app, holder, 'post', f"{BASE}/{sibling['id']}/regenerate", {})
        assert r.status_code == 403 and 'signed-in session' in _message(r), r.data
        assert _count(app, user_id) == rows
        assert _row(app, sibling['id']) == before
    finally:
        if admin:
            with app.app_context():
                for k in (holder, sibling):
                    db.session.delete(db.session.get(APIKey, k['id']))
                db.session.commit()


def test_an_admin_key_revokes_another_users_key_but_does_not_delete_it(app, auth_client, account):
    _, make = account
    victim = make([SCOPE], 'victim')
    with app.app_context():
        owner_id = db.session.get(APIKey, victim['id']).user_id
    r = auth_client.post(BASE, json={'name': 'admin-key', 'permissions': ['*']})
    admin_key = get_json(r)['data']
    url = f"/api/v2/users/{owner_id}/apikeys/{victim['id']}"
    r = _as(app, admin_key, 'delete', url)
    assert r.status_code == 200 and _message(r) == 'API key revoked', r.data
    r = _as(app, admin_key, 'delete', url)
    assert r.status_code == 403 and 'signed-in session' in _message(r), r.data
    with app.app_context():
        assert db.session.get(APIKey, victim['id']) is not None
        db.session.delete(db.session.get(APIKey, admin_key['id']))
        db.session.commit()


def test_a_session_needs_neither_scope(app, account):
    session, make = account
    key = make([SCOPE], 'k')
    assert session.get(BASE).status_code == 200
    assert session.post(f"{BASE}/{key['id']}/regenerate", json={}).status_code == 201


@pytest.mark.parametrize('role', ['operator', 'auditor', 'viewer'])
def test_the_built_in_roles_hold_both_scopes(app, create_user, role):
    assert {'read:apikeys', 'write:apikeys'} <= set(ROLE_PERMISSIONS[role])
    username = f'apikey-role-{role}-{uuid.uuid4().hex[:6]}'
    user = create_user(username=username, role=role)
    session = _login(app, username)
    r = session.post(BASE, json={'name': 'manager', 'permissions': ['read:apikeys', 'write:apikeys']})
    assert r.status_code == 201, r.data
    with app.app_context():
        APIKey.query.filter_by(user_id=user['id']).delete()
        db.session.commit()


def test_a_custom_role_may_grant_both_scopes():
    assert {'read:apikeys', 'write:apikeys'} <= set(CUSTOM_ROLE_GRANTABLE_PERMISSIONS)


@pytest.mark.parametrize('race', ['revoked', 'regenerated'])
def test_regeneration_in_place_never_overwrites_a_concurrent_change(app, account, race):
    from api.v2.account.apikeys import _regenerate_in_place
    _, make = account
    key = make([SCOPE], 'self')
    with app.test_request_context():
        stale = db.session.get(APIKey, key['id'])
        db.session.expunge(stale)
        change = {'is_active': False} if race == 'revoked' else {'key_hash': 'concurrent'}
        APIKey.query.filter_by(id=key['id']).update(change, synchronize_session=False)
        db.session.commit()
        r = _regenerate_in_place(stale)
        status = r[1] if isinstance(r, tuple) else r.status_code
        assert status == 409
        row = db.session.get(APIKey, key['id'])
        assert row.key_hash == ('concurrent' if race == 'regenerated' else stale.key_hash)


def _state(app, key_id):
    with app.app_context():
        db.session.expire_all()
        key = db.session.get(APIKey, key_id)
        return None if key is None else (key.name, bool(key.is_active))


def test_a_key_cannot_rename_or_revoke_a_wider_sibling(app, account):
    _, make = account
    narrow = make(['write:apikeys'], 'narrow')
    wide = make(['write:apikeys', 'write:certificates'], 'wide')
    r = _as(app, narrow, 'patch', f'{BASE}/{wide["id"]}', {'name': 'taken'})
    assert r.status_code == 403 and 'it and its owner both' in _message(r), r.data
    r = _as(app, narrow, 'delete', f'{BASE}/{wide["id"]}')
    assert r.status_code == 403 and 'it and its owner both' in _message(r), r.data
    assert _state(app, wide['id']) == ('wide', True)


def test_a_key_manages_a_sibling_it_covers(app, account):
    _, make = account
    narrow = make(['write:apikeys'], 'narrow')
    wide = make(['write:apikeys', 'write:certificates'], 'wide')
    assert _as(app, wide, 'patch', f'{BASE}/{narrow["id"]}', {'name': 'renamed'}).status_code == 200
    assert _as(app, wide, 'delete', f'{BASE}/{narrow["id"]}').status_code == 200
    assert _state(app, narrow['id']) == ('renamed', False)

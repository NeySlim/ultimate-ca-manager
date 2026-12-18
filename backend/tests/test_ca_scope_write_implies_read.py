"""write:cas is held on every CA, and holds read:cas on every CA with it (#504).

A role with write:cas and read:cas limited to some CAs reads every CA: the limit has no effect.
An API key scoped to ``['write:cas']`` reads a CA by id. A read:cas limited without write:cas and
any other write permission keep their scope. Runs on PostgreSQL too through UCM_TEST_APP_PG_URL.
"""
import pytest

from auth.unified import AuthManager, has_permission
from tests.ca_scope_support import world  # noqa: F401 (fixture)


@pytest.mark.usefixtures('drop_new_cas_and_certificates')
def test_a_writer_creates_a_ca_under_a_parent_outside_its_read_limit(world, two, create_ca):  # noqa: F811
    ca1, _ca2 = two
    parent = create_ca(cn='Write implies read parent')
    client, _ = world.login(world.user(custom_role=world.role(
        permissions=['write:cas'], scoped=['read:cas'], ca_ids=[ca1])))
    r = client.post('/api/v2/cas', json={
        'type': 'intermediate', 'parentCAId': parent['id'], 'commonName': 'Write implies read child',
        'organization': 'Test Org', 'country': 'US', 'keyAlgo': 'RSA', 'keySize': 2048,
        'validityYears': 5, 'hashAlgorithm': 'sha256'})
    assert r.status_code in (200, 201), r.data
    child = r.get_json()['data']
    assert child['parent_id'] == parent['id'] and child['descr'] == 'Write implies read child', child


@pytest.mark.parametrize('held, expected', [
    (['write:cas'], True),
    (['write:*'], True),
    (['read:cas'], True),
    (['write:certificates'], False),
    (['delete:cas'], False),
    ([], False),
])
def test_read_cas_is_held_with_write_cas(held, expected):
    assert has_permission('read:cas', held) is expected


def test_no_other_permission_is_implied():
    assert not has_permission('read:certificates', ['write:certificates'])
    assert not has_permission('delete:cas', ['write:cas'])
    assert not has_permission('write:cas', ['read:cas'])


@pytest.fixture
def two(world):  # noqa: F811
    return world.ca(), world.ca()


def _ids(r):
    assert r.status_code == 200, r.data
    return {row['id'] for row in r.get_json()['data']}


def test_a_writer_with_a_limited_read_reads_every_ca(world, two, auth_client):  # noqa: F811
    ca1, ca2 = two
    role = world.role(permissions=['write:cas'], scoped=['read:cas'], ca_ids=[ca1])
    user = world.user(custom_role=role)
    client, login = world.login(user)

    assert _ids(client.get('/api/v2/cas')) >= {ca1, ca2}
    assert client.get(f'/api/v2/cas/{ca2}').status_code == 200
    assert 'read:cas' in login['permissions'] and 'read:cas' not in login['ca_scopes']
    verified = client.get('/api/v2/auth/verify').get_json()['data']
    assert 'read:cas' in verified['permissions'] and 'read:cas' not in verified['ca_scopes']
    r = auth_client.get(f'/api/v2/rbac/effective-permissions/{user}')
    assert r.status_code == 200, r.data
    body = r.get_json()
    assert 'read:cas' in body['data'] and 'read:cas' not in body['meta']['ca_scopes']


def test_a_key_scoped_to_write_cas_reads_a_ca(app, world, two):  # noqa: F811
    ca1, ca2 = two
    user = world.user(custom_role=world.role(permissions=['write:cas'], scoped=['read:cas'], ca_ids=[ca1]))
    with app.app_context():
        key = AuthManager().create_api_key(user, 'writer', ['write:cas'])['key']
    client = app.test_client()
    assert client.get(f'/api/v2/cas/{ca2}', headers={'X-API-Key': key}).status_code == 200
    data = client.get('/api/v2/auth/verify', headers={'X-API-Key': key}).get_json()['data']
    assert 'read:cas' in data['permissions'] and data['ca_scopes'] == {}


def test_a_limited_reader_without_write_cas_keeps_its_scope(world, two):  # noqa: F811
    ca1, ca2 = two
    role = world.role(permissions=['write:certificates'], scoped=['read:cas'], ca_ids=[ca1])
    client, login = world.login(world.user(custom_role=role))
    assert _ids(client.get('/api/v2/cas')) & {ca1, ca2} == {ca1}
    assert client.get(f'/api/v2/cas/{ca2}').status_code == 404
    assert 'read:cas' not in login['permissions'] and login['ca_scopes'] == {'read:cas': [ca1]}


def test_another_write_permission_reads_no_ca(world, two):  # noqa: F811
    ca1, _ca2 = two
    client, login = world.login(world.user(custom_role=world.role(permissions=['write:certificates'])))
    assert client.get('/api/v2/cas').status_code == 403
    assert client.get(f'/api/v2/cas/{ca1}').status_code == 403
    assert 'read:cas' not in login['permissions']

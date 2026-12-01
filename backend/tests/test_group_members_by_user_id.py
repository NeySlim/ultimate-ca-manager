"""The members of a group are named by their user id, never by the id of their membership row.

GET /groups/<id> lists each membership with both ids; POST and DELETE on its members take the user
id. The interface once read the row id as the user's and ticked, added and removed the wrong
accounts: the answer it reads is kept in contracts/api/groups_detail.json.
"""
import json
import uuid

import pytest

from tests.api_contract import assert_contract
from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_users')


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type='application/json')


def _group(client, name):
    r = _post(client, '/api/v2/groups', {'name': f'{name}-{uuid.uuid4().hex[:8]}', 'description': 'Operations'})
    assert r.status_code == 201, r.data
    return get_json(r)['data']


def _add(client, group_id, user_id):
    return _post(client, f'/api/v2/groups/{group_id}/members', {'user_id': user_id})


@pytest.fixture
def two_groups(auth_client, create_user):
    """Group B holds alice through a membership row whose id is not alice's user id."""
    tag = uuid.uuid4().hex[:8]
    alice = create_user(username=f'alice_{tag}', email=f'alice_{tag}@example.test', full_name='Alice Martin')
    bob = create_user(username=f'bob_{tag}', email=f'bob_{tag}@example.test')
    decoy = _group(auth_client, 'decoy')
    group = _group(auth_client, 'pki-ops')
    _add(auth_client, decoy['id'], bob['id'])
    # Alice's membership row must not carry her user id: a row taken in the other group moves it on
    for extra in (None, alice):
        if extra:
            assert _add(auth_client, decoy['id'], extra['id']).status_code == 201
        assert _add(auth_client, group['id'], alice['id']).status_code == 201
        if _members(auth_client, group['id'])['members'][0]['id'] != alice['id']:
            break
        auth_client.delete(f"/api/v2/groups/{group['id']}/members/{alice['id']}")
    yield group, alice, bob
    auth_client.delete(f"/api/v2/groups/{group['id']}")
    auth_client.delete(f"/api/v2/groups/{decoy['id']}")


def _members(client, group_id):
    r = client.get(f'/api/v2/groups/{group_id}')
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def test_a_member_carries_its_user_id_apart_from_its_row_id(auth_client, two_groups):
    group, alice, _ = two_groups
    data = _members(auth_client, group['id'])
    assert_contract('groups_detail', data)
    [member] = data['members']
    assert member['user_id'] == alice['id']
    assert member['id'] != member['user_id']
    assert member['username'] == alice['username']


def test_members_are_added_and_removed_by_user_id(auth_client, two_groups):
    group, alice, bob = two_groups
    row_id = _members(auth_client, group['id'])['members'][0]['id']
    assert row_id != alice['id']
    # The membership row id names no member of the group
    assert auth_client.delete(f"/api/v2/groups/{group['id']}/members/{row_id}").status_code == 404
    assert _add(auth_client, group['id'], alice['id']).status_code == 409

    assert _add(auth_client, group['id'], bob['id']).status_code == 201
    assert auth_client.delete(f"/api/v2/groups/{group['id']}/members/{alice['id']}").status_code in (200, 204)
    assert [m['user_id'] for m in _members(auth_client, group['id'])['members']] == [bob['id']]

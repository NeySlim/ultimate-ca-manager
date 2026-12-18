"""A read:cas limited beside write:cas on every CA is stored as held on every CA (#504).

write:cas reads every CA, so the limit beside it has no effect: roles and groups move it from
``scoped_permissions`` to ``permissions`` on every write, full or partial, the CA rows staying.
A read:cas the holder does not limit is never added. Runs on PostgreSQL through UCM_TEST_APP_PG_URL.
"""
import pytest

from models import db
from models.ca_scope import CustomRoleCAScope, GroupCAScope
from models.group import Group, permission_list
from models.rbac import CustomRole
from services.rbac_scope import fold_read_cas
from tests.ca_scope_support import world  # noqa: F401 (fixture)


@pytest.mark.parametrize('permissions, scoped, expected', [
    (['write:cas'], ['read:cas', 'read:certificates'],
     (['write:cas', 'read:cas'], ['read:certificates'])),
    # A wildcard a role or a group stores is never applied: the limit stays
    (['write:*'], ['read:cas'], None),
    (['*'], ['read:cas'], None),
    (['write:cas', 'read:cas'], ['read:cas'], (['write:cas', 'read:cas'], [])),
    (['write:cas'], ['read:certificates'], None),
    (['write:certificates'], ['read:cas'], None),
    ([], ['read:cas'], None),
    (['write:cas'], [], None),
])
def test_the_rule(permissions, scoped, expected):
    assert fold_read_cas(permissions, scoped) == expected


def _made(world, kind, response):  # noqa: F811
    data = (response.get_json() or {}).get('data') or {}
    if data.get('id'):
        world.made[kind].append(data['id'])
    return data


def _stored(app, model, holder_id, scope_model, column):
    with app.app_context():
        row = db.session.get(model, holder_id)
        ca_ids = sorted(r.ca_id for r in scope_model.query.filter(getattr(scope_model, column) == holder_id))
        return permission_list(row.permissions), permission_list(row.scoped_permissions), ca_ids


def _role(app, role_id):
    return _stored(app, CustomRole, role_id, CustomRoleCAScope, 'role_id')


def _group(app, group_id):
    return _stored(app, Group, group_id, GroupCAScope, 'group_id')


def test_a_created_role_holds_the_read_on_every_ca(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    r = auth_client.post('/api/v2/rbac/roles', json={
        'name': f'Folded create {ca1}', 'permissions': ['write:cas'],
        'scoped_permissions': ['read:cas', 'read:certificates'], 'ca_ids': [ca1]})
    role = _made(world, 'roles', r)
    assert r.status_code == 200, r.data
    assert (role['permissions'], role['scoped_permissions']) == (['write:cas', 'read:cas'], ['read:certificates'])
    assert _role(app, role['id']) == (['write:cas', 'read:cas'], ['read:certificates'], [ca1])


def test_the_ca_rows_stay_when_nothing_is_left_limited(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    r = auth_client.post('/api/v2/rbac/roles', json={
        'name': f'Folded rows {ca1}', 'permissions': ['write:cas'], 'scoped_permissions': ['read:cas'],
        'ca_ids': [ca1]})
    role = _made(world, 'roles', r)
    assert r.status_code == 200, r.data
    assert _role(app, role['id']) == (['write:cas', 'read:cas'], [], [ca1])


def test_a_read_the_role_does_not_limit_is_not_added(app, auth_client, world):  # noqa: F811
    r = auth_client.post('/api/v2/rbac/roles', json={'name': f'Folded none {world.ca()}', 'permissions': ['write:cas']})
    role = _made(world, 'roles', r)
    assert r.status_code == 200, r.data
    assert _role(app, role['id'])[:2] == (['write:cas'], [])


def test_a_full_update_moves_the_read(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(permissions=['read:templates'])
    r = auth_client.put(f'/api/v2/rbac/roles/{role}', json={
        'permissions': ['read:templates', 'write:cas'], 'scoped_permissions': ['read:cas'], 'ca_ids': [ca1]})
    assert r.status_code == 200, r.data
    assert _role(app, role) == (['read:templates', 'write:cas', 'read:cas'], [], [ca1])


def test_a_partial_update_of_the_permissions_rewrites_the_stored_limit(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(permissions=['read:templates'], scoped=['read:cas', 'read:certificates'], ca_ids=[ca1])
    r = auth_client.put(f'/api/v2/rbac/roles/{role}', json={'permissions': ['read:templates', 'write:cas']})
    assert r.status_code == 200, r.data
    assert _role(app, role) == (['read:templates', 'write:cas', 'read:cas'], ['read:certificates'], [ca1])


def test_a_partial_update_of_the_limit_rewrites_the_stored_permissions(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(permissions=['write:cas'])
    r = auth_client.put(f'/api/v2/rbac/roles/{role}', json={'scoped_permissions': ['read:cas'], 'ca_ids': [ca1]})
    assert r.status_code == 200, r.data
    assert _role(app, role) == (['write:cas', 'read:cas'], [], [ca1])
    # Replayed on the role already stored so (a 3.9 script): the same state, no 400
    r = auth_client.put(f'/api/v2/rbac/roles/{role}', json={'scoped_permissions': ['read:cas']})
    assert r.status_code == 200, r.data
    assert _role(app, role) == (['write:cas', 'read:cas'], [], [ca1])


def test_both_lists_naming_the_read_in_one_request_stay_refused(auth_client, world):  # noqa: F811
    """The overlap is checked on the request before the read is moved."""
    r = auth_client.post('/api/v2/rbac/roles', json={
        'name': f'Folded overlap {world.ca()}', 'permissions': ['write:cas', 'read:cas'],
        'scoped_permissions': ['read:cas']})
    _made(world, 'roles', r)
    assert r.status_code == 400, r.data
    assert 'Permission both global and limited to CAs: read:cas' in r.get_data(as_text=True)
    group = world.group(permissions=['read:templates'])
    r = auth_client.put(f'/api/v2/groups/{group}', json={
        'permissions': ['write:cas', 'read:cas'], 'scoped_permissions': ['read:cas']})
    assert r.status_code == 400, r.data


def test_a_created_group_holds_the_read_on_every_ca(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    r = auth_client.post('/api/v2/groups', json={
        'name': f'folded-group-{ca1}', 'permissions': ['write:cas'], 'scoped_permissions': ['read:cas'],
        'ca_ids': [ca1]})
    group = _made(world, 'groups', r)
    assert r.status_code == 201, r.data
    assert (group['permissions'], group['scoped_permissions']) == (['write:cas', 'read:cas'], [])
    assert _group(app, group['id']) == (['write:cas', 'read:cas'], [], [ca1])


def test_a_group_partial_update_moves_the_read_both_ways(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    group = world.group(permissions=['read:templates'], scoped=['read:cas'], ca_ids=[ca1])
    r = auth_client.put(f'/api/v2/groups/{group}', json={'permissions': ['read:templates', 'write:cas']})
    assert r.status_code == 200, r.data
    assert _group(app, group) == (['read:templates', 'write:cas', 'read:cas'], [], [ca1])

    other = world.group(permissions=['write:cas'])
    r = auth_client.put(f'/api/v2/groups/{other}', json={'scoped_permissions': ['read:cas'], 'ca_ids': [ca1]})
    assert r.status_code == 200, r.data
    assert _group(app, other) == (['write:cas', 'read:cas'], [], [ca1])
    r = auth_client.put(f'/api/v2/groups/{other}', json={'scoped_permissions': ['read:cas']})
    assert r.status_code == 200, r.data


def test_a_role_under_a_writer_inherits_the_read_on_every_ca(auth_client, world):  # noqa: F811
    ca1 = world.ca()
    top = world.role(scoped=['read:cas'], ca_ids=[ca1])
    mid = world.role(permissions=['write:cas'], parent=top)
    child = world.role(permissions=['read:templates'], parent=mid)
    shown = auth_client.get(f'/api/v2/rbac/roles/{child}').get_json()['data']
    assert sorted(shown['inherited_permissions']) == ['read:cas', 'write:cas']
    assert shown['inherited_scopes'] == {}
    listed = {r['id']: r for r in auth_client.get('/api/v2/rbac/roles').get_json()['data']}
    assert listed[child]['inherited_scopes'] == {}
    # Without a writer above, the limit is inherited as it is
    assert auth_client.get(f'/api/v2/rbac/roles/{mid}').get_json()['data']['inherited_scopes'] == {
        'read:cas': [ca1]}


def test_a_writer_counts_the_read_among_all_its_permissions(auth_client, world):  # noqa: F811
    role = world.role(permissions=['write:cas'])
    shown = auth_client.get(f'/api/v2/rbac/roles/{role}').get_json()['data']
    assert sorted(shown['all_permissions']) == ['read:cas', 'write:cas']
    assert shown['permissions'] == ['write:cas']


def test_an_archive_is_folded_in_every_stored_form():
    import json
    from services.backup.restore_rbac import fold_archived_read_cas
    data = {
        'custom_roles': [
            {'name': 'list', 'permissions': ['write:cas'], 'scoped_permissions': ['read:cas', 'read:csrs']},
            {'name': 'text', 'permissions': json.dumps(['write:cas']), 'scoped_permissions': json.dumps(['read:cas'])},
            {'name': 'twice', 'permissions': json.dumps(json.dumps(['write:cas'])),
             'scoped_permissions': json.dumps(json.dumps(['read:cas']))},
            {'name': 'kept', 'permissions': ['read:templates'], 'scoped_permissions': ['read:cas']},
            {'name': 'none', 'permissions': ['write:cas'], 'scoped_permissions': None},
        ],
        'groups': [{'name': 'group', 'permissions': ['write:cas'], 'scoped_permissions': ['read:cas']}],
    }
    assert fold_archived_read_cas(data) == 4
    rows = {row['name']: row for row in data['custom_roles'] + data['groups']}
    assert rows['list']['permissions'] == ['write:cas', 'read:cas']
    assert rows['list']['scoped_permissions'] == ['read:csrs']
    for name in ('text', 'twice'):
        assert json.loads(rows[name]['permissions']) == ['write:cas', 'read:cas']
        assert json.loads(rows[name]['scoped_permissions']) == []
    assert rows['kept'] == {'name': 'kept', 'permissions': ['read:templates'], 'scoped_permissions': ['read:cas']}
    assert rows['none']['permissions'] == ['write:cas']
    assert (rows['group']['permissions'], rows['group']['scoped_permissions']) == (['write:cas', 'read:cas'], [])
    assert fold_archived_read_cas(data) == 0

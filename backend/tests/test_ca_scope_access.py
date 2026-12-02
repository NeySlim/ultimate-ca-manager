"""What an account holds on which CA (#464): a monotone union, global wins, never wider.

Each source (built-in role, each link of the custom role, each group) gives its `permissions`
on every CA and its `scoped_permissions` on its own CAs only. A permission held on every CA by
any source is global. A deleted CA narrows a scope; a scope with no CA left grants nothing,
it never turns global.
"""
import pytest

from auth.permissions import CA_SCOPABLE_PERMISSIONS, get_access, get_effective_permissions
from models import CA, User, db
from tests.ca_scope_support import world  # noqa: F401 (fixture)


def _access(app, user_id):
    with app.app_context():
        return get_access(db.session.get(User, user_id))


def test_the_scopable_permissions_are_those_of_the_issue():
    assert CA_SCOPABLE_PERMISSIONS == {
        'read:certificates', 'write:certificates', 'delete:certificates', 'read:private_keys',
        'read:csrs', 'write:csrs', 'delete:csrs', 'read:cas',
        'read:approvals', 'write:approvals', 'read:key_recovery', 'write:key_recovery'}


def test_a_role_limited_to_one_ca_gives_its_permissions_there_only(app, world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    role = world.role(permissions=['read:templates'], scoped=['read:certificates', 'write:certificates'],
                      ca_ids=[ca1])
    access = _access(app, world.user(custom_role=role))
    assert access.global_perms == ['read:templates']
    assert access.scoped == {'read:certificates': {ca1}, 'write:certificates': {ca1}}
    assert ca2 not in access.scoped['read:certificates']


def test_two_groups_on_two_cas_give_the_union(app, world):  # noqa: F811
    ca1, ca2, ca3 = world.ca(), world.ca(), world.ca()
    user = world.user()
    world.group(scoped=['read:certificates'], ca_ids=[ca1], members=[user])
    world.group(scoped=['read:certificates', 'read:cas'], ca_ids=[ca2], members=[user])
    access = _access(app, user)
    assert access.scoped == {'read:certificates': {ca1, ca2}, 'read:cas': {ca2}}
    assert ca3 not in access.scoped['read:certificates']


def test_a_global_grant_from_any_source_wins(app, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(scoped=['read:certificates', 'write:certificates'], ca_ids=[ca1])
    user = world.user(custom_role=role)
    world.group(permissions=['read:certificates'], members=[user])
    access = _access(app, user)
    assert 'read:certificates' in access.global_perms
    assert access.scoped == {'write:certificates': {ca1}}


def test_viewer_reads_every_ca_whatever_the_scope(app, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(scoped=['read:certificates'], ca_ids=[ca1])
    access = _access(app, world.user(role='viewer', custom_role=role))
    assert 'read:certificates' in access.global_perms and 'read:certificates' not in access.scoped


def test_an_inherited_link_keeps_its_own_scope(app, world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    parent = world.role(scoped=['read:certificates'], ca_ids=[ca1])
    child = world.role(scoped=['write:certificates'], ca_ids=[ca2], parent=parent)
    access = _access(app, world.user(custom_role=child))
    assert access.scoped == {'read:certificates': {ca1}, 'write:certificates': {ca2}}


def test_an_administrator_has_no_scope(app, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(scoped=['read:certificates'], ca_ids=[ca1])
    access = _access(app, world.user(role='admin', custom_role=role))
    assert access.global_perms == ['*'] and access.scoped == {}


def test_a_permission_that_cannot_be_limited_grants_nothing_from_the_scoped_list(app, world):  # noqa: F811
    """A list that reached the database by a restore or by hand is filtered on read."""
    ca1 = world.ca()
    role = world.role(scoped=['write:cas', 'admin:system', '*', 'read:certificates'], ca_ids=[ca1])
    user = world.user(custom_role=role)
    world.group(scoped=['delete:certificates', 'read:private_keys', 'read:csrs'], ca_ids=[ca1], members=[user])
    access = _access(app, user)
    # A group may only limit what a group may grant: delete:certificates and read:private_keys are not
    assert access.scoped == {'read:certificates': {ca1}, 'read:csrs': {ca1}}
    assert access.global_perms == []


def test_a_permission_in_both_lists_of_a_holder_is_read_as_global(app, world):  # noqa: F811
    ca1 = world.ca()
    role = world.role(permissions=['read:certificates'], scoped=['read:certificates'], ca_ids=[ca1])
    access = _access(app, world.user(custom_role=role))
    assert access.global_perms == ['read:certificates'] and access.scoped == {}


def test_a_deleted_ca_narrows_the_scope_and_never_widens_it(app, world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    role = world.role(scoped=['read:certificates'], ca_ids=[ca1, ca2])
    user = world.user(custom_role=role)
    with app.app_context():
        # Behind the service, as SQLite leaves a row whose CA is gone (no foreign key enforced)
        CA.query.filter_by(id=ca2).delete()
        db.session.commit()
    assert _access(app, user).scoped == {'read:certificates': {ca1}}
    with app.app_context():
        CA.query.filter_by(id=ca1).delete()
        db.session.commit()
    access = _access(app, user)
    assert access.scoped == {} and access.global_perms == []
    with app.app_context():
        from models.rbac import CustomRole
        assert db.session.get(CustomRole, role).scoped_permissions == ['read:certificates']
        assert get_effective_permissions(db.session.get(User, user)) == []


def test_a_new_approval_request_records_the_ca_its_data_names(app, world):  # noqa: F811
    from models.policy import ApprovalRequest, CertificatePolicy
    from services.policy_service import PolicyEvaluationService
    ca1 = world.ca()
    with app.app_context():
        refid = db.session.get(CA, ca1).refid
        policy = CertificatePolicy(name=f'scope-policy-{ca1}', policy_type='approval', is_active=False)
        db.session.add(policy)
        db.session.commit()
        try:
            request = PolicyEvaluationService.create_approval_request(
                policy, {'cn': 'x', 'ca_refid': refid}, None)
            assert request.ca_id == ca1
            other = PolicyEvaluationService.create_approval_request(policy, {'cn': 'y'}, None)
            assert other.ca_id is None
        finally:
            ApprovalRequest.query.filter_by(policy_id=policy.id).delete()
            db.session.delete(policy)
            db.session.commit()


# ---------------------------------------------------------------- the API of roles and groups

from tests.api_contract import assert_contract  # noqa: E402


def _made(world, kind, response):  # noqa: F811
    data = (response.get_json() or {}).get('data') or {}
    if data.get('id'):
        world.made[kind].append(data['id'])
    return data


def test_a_role_stores_its_limited_permissions_and_cas(app, auth_client, world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    r = auth_client.post('/api/v2/rbac/roles', json={
        'name': f'Scoped desk {ca1}', 'permissions': ['read:templates'],
        'scoped_permissions': ['read:certs', 'write:certificates'], 'ca_ids': [ca2, ca1, ca1]})
    role = _made(world, 'roles', r)
    assert r.status_code == 200, r.data
    assert role['scoped_permissions'] == ['read:certificates', 'write:certificates']
    assert role['ca_ids'] == sorted([ca1, ca2])
    shown = auth_client.get(f"/api/v2/rbac/roles/{role['id']}").get_json()['data']
    assert_contract('rbac_roles_detail', shown)

    r = auth_client.put(f"/api/v2/rbac/roles/{role['id']}", json={'ca_ids': [ca2]})
    assert r.status_code == 200 and r.get_json()['data']['ca_ids'] == [ca2]
    from models import AuditLog
    with app.app_context():
        entry = (AuditLog.query.filter_by(resource_type='rbac_role', resource_id=str(role['id']), action='update')
                 .order_by(AuditLog.id.desc()).first())
        assert f'limited to CA(s) {ca2}' in entry.details

    assert auth_client.delete(f"/api/v2/rbac/roles/{role['id']}").status_code == 200
    with app.app_context():
        from models.ca_scope import CustomRoleCAScope
        assert CustomRoleCAScope.query.filter_by(role_id=role['id']).count() == 0


@pytest.mark.parametrize('body, message', [
    ({'scoped_permissions': ['write:cas'], 'ca_ids': []}, 'Permission cannot be limited to CAs: write:cas'),
    ({'scoped_permissions': ['*']}, 'Permission cannot be limited to CAs: *'),
    ({'permissions': ['read:certificates'], 'scoped_permissions': ['read:certificates']},
     'Permission both global and limited to CAs: read:certificates'),
    ({'scoped_permissions': 'read:certificates'}, 'scoped_permissions must be a list'),
    ({'ca_ids': [True]}, 'ca_ids must be integers'),
    ({'ca_ids': [2 ** 31 - 2]}, f'CA not found: {2 ** 31 - 2}'),
])
def test_a_role_scope_the_api_refuses(auth_client, world, body, message):  # noqa: F811
    r = auth_client.post('/api/v2/rbac/roles', json={'name': f'Refused {abs(hash(message)) % 10**8}', **body})
    _made(world, 'roles', r)
    assert r.status_code == 400, r.data
    assert message in r.get_data(as_text=True)


def test_an_update_cannot_make_a_permission_both_global_and_limited(auth_client, world):  # noqa: F811
    role = world.role(permissions=['read:certificates'])
    r = auth_client.put(f'/api/v2/rbac/roles/{role}', json={'scoped_permissions': ['read:certificates']})
    assert r.status_code == 400
    group = world.group(scoped=['read:cas'], ca_ids=[world.ca()])
    r = auth_client.put(f'/api/v2/groups/{group}', json={'permissions': ['read:cas']})
    assert r.status_code == 400


def test_a_group_stores_its_limited_permissions_and_cas(app, auth_client, world):  # noqa: F811
    ca1 = world.ca()
    r = auth_client.post('/api/v2/groups', json={'name': f'scope-group-api-{ca1}', 'permissions': ['read:templates'],
                                                 'scoped_permissions': ['read:certificates'], 'ca_ids': [ca1]})
    group = _made(world, 'groups', r)
    assert r.status_code == 201, r.data
    assert (group['scoped_permissions'], group['ca_ids']) == (['read:certificates'], [ca1])
    assert_contract('groups_detail_scoped', auth_client.get(f"/api/v2/groups/{group['id']}").get_json()['data'])
    # A group never grants read:private_keys nor delete:certificates, limited or not
    r = auth_client.put(f"/api/v2/groups/{group['id']}", json={'scoped_permissions': ['read:private_keys']})
    assert r.status_code == 400 and 'read:private_keys' in r.get_data(as_text=True)
    assert auth_client.delete(f"/api/v2/groups/{group['id']}").status_code == 204
    with app.app_context():
        from models.ca_scope import GroupCAScope
        assert GroupCAScope.query.filter_by(group_id=group['id']).count() == 0


def test_the_permission_lists_name_what_can_be_limited(auth_client):
    from auth.permissions import GROUP_SCOPABLE_PERMISSIONS, ROLE_SCOPABLE_PERMISSIONS
    assert auth_client.get('/api/v2/rbac/permissions').get_json()['meta']['scopable'] == ROLE_SCOPABLE_PERMISSIONS
    groups = auth_client.get('/api/v2/groups/available-permissions').get_json()
    assert groups['meta']['scopable'] == GROUP_SCOPABLE_PERMISSIONS
    assert 'read:private_keys' in ROLE_SCOPABLE_PERMISSIONS and 'read:private_keys' not in GROUP_SCOPABLE_PERMISSIONS


def test_effective_permissions_name_the_limited_ones_and_their_cas(auth_client, world):  # noqa: F811
    ca1, ca2 = world.ca(), world.ca()
    role = world.role(permissions=['read:templates'], scoped=['read:certificates'], ca_ids=[ca2, ca1])
    user = world.user(custom_role=role)
    body = auth_client.get(f'/api/v2/rbac/effective-permissions/{user}').get_json()
    assert_contract('rbac_effective_permissions', body)
    assert body['data'] == ['read:templates']
    assert body['meta']['ca_scopes'] == {'read:certificates': sorted([ca1, ca2])}
    with auth_client.application.app_context():
        admin_id = User.query.filter_by(username='admin').one().id
    admin = auth_client.get(f'/api/v2/rbac/effective-permissions/{admin_id}').get_json()
    assert admin['meta']['ca_scopes'] == {}


def test_deleting_a_ca_takes_it_out_of_every_scope_with_an_audit_entry(app, auth_client, world, create_ca):  # noqa: F811
    ca = create_ca(cn=f'Scope gone {world.ca()}')
    kept = world.ca()
    role = world.role(scoped=['read:certificates'], ca_ids=[ca['id'], kept])
    group = world.group(scoped=['read:certificates'], ca_ids=[ca['id']])
    assert auth_client.delete(f"/api/v2/cas/{ca['id']}").status_code in (200, 204)
    from models import AuditLog
    from models.ca_scope import CustomRoleCAScope, GroupCAScope
    from models.rbac import CustomRole
    with app.app_context():
        assert [r.ca_id for r in CustomRoleCAScope.query.filter_by(role_id=role)] == [kept]
        assert GroupCAScope.query.filter_by(group_id=group).count() == 0
        assert db.session.get(CustomRole, role).scoped_permissions == ['read:certificates']
        for resource_type, holder in (('rbac_role', role), ('group', group)):
            entry = AuditLog.query.filter_by(resource_type=resource_type, resource_id=str(holder)).filter(
                AuditLog.details.like(f"%(#{ca['id']}) removed from the CA scope%")).first()
            assert entry is not None


def test_a_role_says_what_its_parents_give(app, auth_client, world):  # noqa: F811
    """inherited_permissions and inherited_scopes: what the chain above the role grants, as authorization reads it."""
    ca1, ca2 = world.ca(), world.ca()
    # write:certificates limited by the grandparent, granted on every CA by the parent: global
    top = world.role(permissions=['read:templates'], scoped=['read:certificates', 'write:certificates'], ca_ids=[ca1])
    mid = world.role(permissions=['write:certificates'], scoped=['read:csrs', 'read:certificates'], ca_ids=[ca2],
                     parent=top)
    child = world.role(permissions=['read:audit', 'read:templates'], parent=mid)
    listed = {r['id']: r for r in auth_client.get('/api/v2/rbac/roles').get_json()['data']}
    for shown in (listed[child], auth_client.get(f'/api/v2/rbac/roles/{child}').get_json()['data']):
        # read:templates is the child's own and its grandparent's: inherited all the same
        assert sorted(shown['inherited_permissions']) == ['read:templates', 'write:certificates']
        assert shown['inherited_scopes'] == {'read:certificates': sorted([ca1, ca2]), 'read:csrs': [ca2]}
    assert listed[top]['inherited_permissions'] == [] and listed[top]['inherited_scopes'] == {}


def test_a_role_under_a_built_in_role_inherits_its_stored_row(app, auth_client, world):  # noqa: F811
    from auth.permissions import custom_role_permissions
    from models.rbac import CustomRole
    with app.app_context():
        auditor = CustomRole.query.filter_by(name='Auditor', is_system=True).first()
        stored = custom_role_permissions(auditor)
        parent_id = auditor.id
    assert stored, 'the seeded Auditor row grants something'
    child = world.role(permissions=[stored[0]], parent=parent_id)
    shown = auth_client.get(f'/api/v2/rbac/roles/{child}').get_json()['data']
    assert shown['inherited_permissions'] == stored and shown['inherited_scopes'] == {}


def test_the_list_and_the_detail_read_the_inherited_scope_alike(app, auth_client, world):  # noqa: F811
    """A parent's scope row naming a CA gone (SQLite without its foreign key check): the list,
    as the detail, inherits none of it."""
    with app.app_context():
        if db.engine.dialect.name != 'sqlite':
            pytest.skip('PostgreSQL removes the row with its CA')
    kept, gone = world.ca(), world.ca()
    parent = world.role(scoped=['read:certificates'], ca_ids=[kept, gone])
    child = world.role(parent=parent)
    with app.app_context():
        with db.engine.connect() as conn:
            # The pooled connection goes back to later tests: put its foreign key setting back as found
            was = conn.exec_driver_sql('PRAGMA foreign_keys').scalar()
            conn.exec_driver_sql('PRAGMA foreign_keys=OFF')
            conn.exec_driver_sql('DELETE FROM certificate_authorities WHERE id = ?', (gone,))
            conn.commit()
            conn.exec_driver_sql(f'PRAGMA foreign_keys={"ON" if was else "OFF"}')
    listed = {r['id']: r for r in auth_client.get('/api/v2/rbac/roles').get_json()['data']}
    shown = auth_client.get(f'/api/v2/rbac/roles/{child}').get_json()['data']
    assert shown['inherited_scopes'] == {'read:certificates': [kept]}
    assert listed[child]['inherited_scopes'] == shown['inherited_scopes']

"""A custom role under Operator, Auditor or Viewer holds what that built-in role gives (#516).

Read when used from ROLE_PERMISSIONS, never from the stored row of the built-in role, which is
narrower. Administrator, No access and an unknown system row are refused and give nothing more.
"""
import pytest

from auth import permissions as P
from auth.unified import with_implied
from models import AuditLog, User, db
from models.rbac import CustomRole
from tests.ca_scope_support import tag, world  # noqa: F401 (fixture)
from tests.fresh_app import fresh_app_fixtures

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()

ROLES = '/api/v2/rbac/roles'
PARENTS = {'Operator': 'operator', 'Auditor': 'auditor', 'Viewer': 'viewer'}


@pytest.fixture
def system(app):
    """{name: id} of the seeded system rows."""
    with app.app_context():
        return {r.name: r.id for r in CustomRole.query.filter_by(is_system=True)}


def _access(app, user_id):
    with app.app_context():
        return P.get_access(db.session.get(User, user_id))


def _create(auth_client, world, **fields):  # noqa: F811
    r = auth_client.post(ROLES, json={'name': f'under {tag()}', 'permissions': [], **fields})
    if r.status_code == 200:
        world.made['roles'].append(r.get_json()['data']['id'])
    return r


@pytest.mark.parametrize('name', PARENTS)
def test_the_child_holds_what_the_built_in_role_gives(app, auth_client, world, system, name):  # noqa: F811
    r = _create(auth_client, world, permissions=['delete:cas'], inherits_from=system[name])
    assert r.status_code == 200, r.data
    role, gives = r.get_json()['data'], P.ROLE_PERMISSIONS[PARENTS[name]]
    assert (role['inherits_from'], role['parent_name']) == (system[name], name)
    assert sorted(role['inherited_permissions']) == sorted(gives)
    assert sorted(role['all_permissions']) == sorted(gives + ['delete:cas'])
    access = _access(app, world.user(custom_role=role['id']))
    assert sorted(access.global_perms) == sorted(gives + ['delete:cas']) and access.scoped == {}
    with app.app_context():
        # Another list than the stored row, or this file would prove nothing
        assert set(db.session.get(CustomRole, system[name]).permissions) < set(gives)


def test_a_grandchild_holds_it_too(app, auth_client, world, system):  # noqa: F811
    child = _create(auth_client, world, permissions=['read:users'], inherits_from=system['Operator'])
    grandchild = _create(auth_client, world, inherits_from=child.get_json()['data']['id'])
    role = grandchild.get_json()['data']
    expected = sorted(P.ROLE_PERMISSIONS['operator'] + ['read:users'])
    assert sorted(role['inherited_permissions']) == expected
    assert sorted(_access(app, world.user(custom_role=role['id'])).global_perms) == expected


def test_it_follows_the_built_in_role(app, world, system, monkeypatch):  # noqa: F811
    user = world.user(custom_role=world.role(parent=system['Viewer']))
    monkeypatch.setitem(P.ROLE_PERMISSIONS, 'viewer', ['read:hsm', 'write:users', 'read:cas'])
    # write:users stays an administrator's, wherever it comes from
    assert _access(app, user).global_perms == ['read:hsm', 'read:cas']


def test_every_reader_says_the_same(app, world, system):  # noqa: F811
    child = world.role(permissions=['delete:cas'], parent=system['Operator'])
    user = world.user(custom_role=child)
    with app.app_context():
        role, account = db.session.get(CustomRole, child), db.session.get(User, user)
        held = set(P.get_access(account).global_perms)
        assert held == set(P.get_effective_permissions(account)) == set(with_implied(role.get_all_permissions()))
        assert held == set(P.get_access(account, P.access_prefetch()).global_perms)
        assert held == set(P.inherited_role_grants(role)[0]) | {'delete:cas'}


@pytest.mark.parametrize('name', ['Administrator', 'No access'])
def test_the_other_built_in_roles_are_refused_and_give_nothing(app, auth_client, world, system, name):  # noqa: F811
    r = _create(auth_client, world, inherits_from=system[name])
    assert r.status_code == 400 and name in r.get_json()['message']
    assert 'Operator, Auditor and Viewer' in r.get_json()['message']
    own = _create(auth_client, world, permissions=['read:templates']).get_json()['data']['id']
    r = auth_client.put(f'{ROLES}/{own}', json={'inherits_from': system[name]})
    assert r.status_code == 400, r.data
    # Written outside the API, over a stored row someone widened
    with app.app_context():
        row = db.session.get(CustomRole, system[name])
        stored, row.permissions = row.permissions, ['*', 'write:settings']
        db.session.commit()
    try:
        child = world.role(permissions=['read:templates'], parent=system[name])
        assert _access(app, world.user(custom_role=child)) == P.Access(['read:templates'], {})
        shown = auth_client.get(f'{ROLES}/{child}').get_json()['data']
        assert shown['inherited_permissions'] == [] and shown['all_permissions'] == ['read:templates']
    finally:
        with app.app_context():
            db.session.get(CustomRole, system[name]).permissions = stored
            db.session.commit()


def test_an_unknown_system_row_is_refused_and_gives_its_row_as_before(app, auth_client, world):  # noqa: F811
    unknown = world.role(permissions=['read:crl', '*'])
    with app.app_context():
        db.session.get(CustomRole, unknown).is_system = True
        db.session.commit()
    assert _create(auth_client, world, inherits_from=unknown).status_code == 400
    child = world.role(parent=unknown)
    assert _access(app, world.user(custom_role=child)).global_perms == ['read:crl']


def test_a_custom_role_named_as_a_built_in_one_is_not_one(app, world, system):  # noqa: F811
    """A role that took the name before it was reserved: is_system decides, never the name alone."""
    with app.app_context():
        row = db.session.get(CustomRole, system['Auditor'])
        row.is_system, stored = False, list(row.permissions)
        db.session.commit()
    try:
        child = world.role(parent=system['Auditor'])
        assert _access(app, world.user(custom_role=child)).global_perms == stored
    finally:
        with app.app_context():
            db.session.get(CustomRole, system['Auditor']).is_system = True
            db.session.commit()


def test_an_account_assigned_a_system_row_itself_keeps_that_row(app, world, system):  # noqa: F811
    with app.app_context():
        stored = list(db.session.get(CustomRole, system['Operator']).permissions)
    assert sorted(_access(app, world.user(custom_role=system['Operator'])).global_perms) == sorted(stored)


def test_the_audit_names_the_parent_and_its_change(app, auth_client, world, system):  # noqa: F811
    role = _create(auth_client, world, inherits_from=system['Operator']).get_json()['data']
    for parent in (system['Viewer'], None):
        assert auth_client.put(f"{ROLES}/{role['id']}", json={'inherits_from': parent}).status_code == 200
    with app.app_context():
        details = [e.details for e in AuditLog.query.filter_by(
            resource_type='rbac_role', resource_name=role['name']).order_by(AuditLog.id)]
    assert [d.split('inherits from: ')[1] for d in details] == [
        'Operator', 'Operator -> Viewer', 'Viewer -> none']

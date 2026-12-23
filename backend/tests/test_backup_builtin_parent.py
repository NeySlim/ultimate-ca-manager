"""An archive written while a built-in parent gave its stored row restores with the same rights (#516).

Below permissions revision 2, a role under a built-in one comes back holding what the archive's row
of that parent gave it, with no parent; from revision 2 the link comes back as it is.
"""
import pytest

from auth.permissions import PERMISSIONS_REVISION, ROLE_PERMISSIONS, get_access
from models import User, db
from models.rbac import CustomRole
from tests.ca_scope_support import tag, world  # noqa: F401 (fixture)
from tests.fresh_app import fresh_app_fixtures
from tests.test_backup_export_manifest import PASSWORD, _only, _reseal

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()


@pytest.fixture
def archive(app, world):  # noqa: F811
    """(service, blob, payload, child id, user id): a role under Operator, and an account holding it."""
    from services.backup_service import BackupService
    with app.app_context():
        row = CustomRole.query.filter_by(name='Operator', is_system=True).one()
        operator, stored = row.id, list(row.permissions)
    child = world.role(permissions=['read:users'], parent=operator)
    user = world.user(custom_role=child)
    with app.app_context():
        svc = BackupService()
        blob = svc.create_backup(PASSWORD, include=_only('custom_roles', 'users'))
        _key, data = svc._decrypt_framed(blob, PASSWORD)
        data.pop('checksum', None)
    yield svc, blob, data, child, user
    with app.app_context():  # a restore writes the archive's row over it
        db.session.get(CustomRole, operator).permissions = stored
        db.session.commit()


def _archived(data, name):
    return next(r for r in data['custom_roles'] if r['name'] == name)


def _name(app, role_id):
    with app.app_context():
        return db.session.get(CustomRole, role_id).name


def _restored(app, archive, data):
    svc, blob, _, child, user = archive
    data['metadata']['sections']['custom_roles'] = len(data['custom_roles'])
    data['metadata']['section_digests'] = svc._section_digests(data)
    with app.app_context():
        svc.restore_backup(_reseal(svc, blob, data), PASSWORD, mode='merge')
        db.session.expire_all()
        row = db.session.get(CustomRole, child)
        return (row.permissions, row.scoped_permissions, row.parent.name if row.parent else None,
                set(get_access(db.session.get(User, user)).global_perms))


@pytest.mark.parametrize('revision, given', [
    (None, ['read:crl', 'read:ssh', 'read:ssh_cas']),  # and the SSH scopes of revision 0
    (1, ['read:crl', 'read:ssh']),
])
def test_an_older_archive_restores_the_rights_its_row_gave(app, archive, revision, given):
    data = archive[2]
    data['metadata'].pop('permissions_revision')
    if revision is not None:
        data['metadata']['permissions_revision'] = revision
    _archived(data, 'Operator')['permissions'] = ['read:crl', '*', 'read:ssh']
    permissions, scoped, parent, held = _restored(app, archive, data)
    assert permissions == ['read:users'] + given and scoped is None and parent is None
    assert held == {'read:users', *given}


def test_a_current_archive_keeps_the_link(app, archive):
    data = archive[2]
    assert data['metadata']['permissions_revision'] == PERMISSIONS_REVISION == 2
    permissions, _, parent, held = _restored(app, archive, data)
    assert permissions == ['read:users'] and parent == 'Operator'
    assert held == {'read:users', *ROLE_PERMISSIONS['operator']}


def test_without_the_parent_in_the_archive_the_row_here_is_read(app, archive):
    data = archive[2]
    data['metadata']['permissions_revision'] = 1
    data['custom_roles'].remove(_archived(data, 'Operator'))
    with app.app_context():
        stored = list(CustomRole.query.filter_by(name='Operator').one().permissions)
    permissions, _, parent, held = _restored(app, archive, data)
    assert permissions == ['read:users'] + stored and parent is None and held == {'read:users', *stored}


def test_a_limit_the_parent_gave_everywhere_goes(app, archive):
    data, child = archive[2], _name(app, archive[3])
    data['metadata']['permissions_revision'] = 1
    _archived(data, 'Operator')['permissions'] = ['write:cas', 'read:csrs']
    _archived(data, child)['scoped_permissions'] = ['read:cas', 'read:csrs', 'write:csrs']
    permissions, scoped, parent, held = _restored(app, archive, data)
    assert permissions == ['read:users', 'write:cas', 'read:csrs', 'read:cas'] and scoped == ['write:csrs']
    assert parent is None and held == {'read:users', 'write:cas', 'read:csrs', 'read:cas'}


def test_a_role_under_a_custom_one_keeps_its_parent(app, archive, world):  # noqa: F811
    data, child = archive[2], _name(app, archive[3])
    data['metadata']['permissions_revision'] = 1
    name = f'grandchild {tag()}'
    data['custom_roles'].append({'name': name, 'permissions': [], 'is_system': False, 'inherits_from': 1,
                                 'inherits_from_ref': {'name': child}})
    _restored(app, archive, data)
    with app.app_context():
        row = CustomRole.query.filter_by(name=name).one()
        world.made['roles'].append(row.id)
        assert row.permissions == [] and row.parent.name == child

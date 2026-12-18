"""The CA scope in a backup (#464): the CA number follows its refid, never wider on the way back.

A scope row names a CA by its number on the source; the archive writes the CA's refid beside it
and the restore finds the CA this installation numbers under that refid. A row whose CA the
target does not have is left out and named: the permission covers fewer CAs, never more. An
archive written before 3.5 carries no scope: its roles and groups come back global as they were,
and a replacing restore takes the target's scope rows away with the roles it removes.
"""
import json

from models import CA, db
from models.ca_scope import CustomRoleCAScope, GroupCAScope
from models.group import Group
from models.policy import ApprovalRequest
from models.rbac import CustomRole
from tests.test_backup_acme_orders_and_requests import _edited
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _restore, _snapshot, _user, target,
)

SCOPE_SECTIONS = ('custom_role_ca_scopes', 'group_ca_scopes')


def _holders(ca_ids, group_ca_ids):
    role = CustomRole(name='scope-backup-role', permissions=['read:templates'],
                      scoped_permissions=['read:certificates'])
    group = Group(name='scope-backup-group', permissions=[], scoped_permissions=['read:cas'])
    db.session.add_all([role, group])
    db.session.flush()
    db.session.add_all([CustomRoleCAScope(role_id=role.id, ca_id=c) for c in ca_ids]
                       + [GroupCAScope(group_id=group.id, ca_id=c) for c in group_ca_ids])
    db.session.flush()
    return role, group


def _scope():
    role = CustomRole.query.filter_by(name='scope-backup-role').one()
    group = Group.query.filter_by(name='scope-backup-group').one()
    refs = {ca.id: ca.refid for ca in CA.query}
    return (role.scoped_permissions, {refs[r.ca_id] for r in CustomRoleCAScope.query.filter_by(role_id=role.id)},
            group.scoped_permissions, {refs[r.ca_id] for r in GroupCAScope.query.filter_by(group_id=group.id)})


def _forget(*refids):
    """The holders and their rows gone, and these CAs with them."""
    CustomRoleCAScope.query.delete()
    GroupCAScope.query.delete()
    CustomRole.query.filter_by(name='scope-backup-role').delete()
    Group.query.filter_by(name='scope-backup-group').delete()
    CA.query.filter(CA.refid.in_(refids)).delete(synchronize_session=False)
    db.session.commit()


def test_the_ca_number_follows_its_refid(target):
    _user('scope-backup-admin')
    ca1, _k, _c = _authority_row('scope-backup-ca1')
    ca2, _k, _c = _authority_row('scope-backup-ca2')
    _holders([ca1.id, ca2.id], [ca2.id])
    archived_ca2 = ca2.id

    def numbered_elsewhere(data):
        # Without the CA's id in the archive (before 3.10), it is numbered here anew (#503)
        for row in data['certificate_authorities']:
            if row['refid'] == 'scope-backup-ca2':
                row.pop('id', None)
    blob = _edited(_snapshot(), numbered_elsewhere)
    _forget('scope-backup-ca2')
    # Another installation's numbering: a CA of its own takes the next number first
    _authority_row('scope-backup-other')
    db.session.commit()

    _restore(blob)

    assert CA.query.filter_by(refid='scope-backup-ca2').one().id != archived_ca2
    assert _scope() == (['read:certificates'], {'scope-backup-ca1', 'scope-backup-ca2'},
                        ['read:cas'], {'scope-backup-ca2'})


def test_a_ca_the_target_lacks_leaves_its_row_out_and_names_it(target):
    _user('scope-backup-admin')
    _authority_row('scope-backup-ca1')
    ca2, _k, _c = _authority_row('scope-backup-ca2')
    ca1 = CA.query.filter_by(refid='scope-backup-ca1').one()
    _holders([ca1.id, ca2.id], [ca2.id])

    def without_ca2(data):
        data['certificate_authorities'] = [row for row in data['certificate_authorities']
                                           if row['refid'] != 'scope-backup-ca2']
    blob = _edited(_snapshot(), without_ca2)
    _forget('scope-backup-ca2')

    results = _restore(blob, mode='merge')

    assert _scope() == (['read:certificates'], {'scope-backup-ca1'}, ['read:cas'], set())
    named = [line for line in results.get('left_out') or [] if 'is not on this installation' in line]
    assert sorted(line.split(' ', 1)[0] for line in named) == sorted(SCOPE_SECTIONS), results.get('left_out')


def test_an_archive_before_the_scope_restores_global_roles(target):
    _user('scope-backup-admin')
    ca1, _k, _c = _authority_row('scope-backup-ca1')
    _holders([ca1.id], [ca1.id])
    db.session.add(ApprovalRequest(request_type='certificate', ca_id=ca1.id,
                                   request_data=json.dumps({'cn': 'x', 'ca_refid': ca1.refid})))
    db.session.flush()

    def as_3_4(data):
        for name in SCOPE_SECTIONS:
            data.pop(name, None)
        for name in ('custom_roles', 'groups'):
            for row in data[name]:
                row.pop('scoped_permissions', None)
        for row in data['approval_requests']:
            row.pop('ca_id', None)
            row.pop('ca_id_ref', None)
    blob = _edited(_snapshot(), as_3_4)
    _forget()
    # Here only: a role the archive does not hold, limited to a CA; the replacement removes both
    stray = CustomRole(name='scope-backup-stray', permissions=[], scoped_permissions=['read:cas'])
    db.session.add(stray)
    db.session.flush()
    db.session.add(CustomRoleCAScope(role_id=stray.id, ca_id=ca1.id))
    ApprovalRequest.query.update({'ca_id': None})
    db.session.commit()

    _restore(blob)

    assert _scope() == (None, set(), None, set())
    assert CustomRole.query.filter_by(name='scope-backup-role').one().permissions == ['read:templates']
    assert CustomRole.query.filter_by(name='scope-backup-stray').first() is None
    assert CustomRoleCAScope.query.count() == 0
    assert [r.ca_id for r in ApprovalRequest.query] == [CA.query.filter_by(refid='scope-backup-ca1').one().id]


def test_a_restored_ca_revocation_names_no_ca(target):
    """An archive before #464: revoking a CA is for approvers of every CA, whatever its data names."""
    _user('scope-backup-admin')
    ca1, _k, _c = _authority_row('scope-backup-ca1')
    for kind in ('ca_revocation', 'cross_revocation', 'certificate'):
        db.session.add(ApprovalRequest(request_type=kind, request_data=json.dumps(
            {'cn': 'x', 'ca_id': ca1.id, 'target_ca_id': ca1.id, 'cross_certificate_id': 1})))
    db.session.flush()

    def as_3_4(data):
        for row in data['approval_requests']:
            row.pop('ca_id', None)
            row.pop('ca_id_ref', None)
    blob = _edited(_snapshot(), as_3_4)
    ApprovalRequest.query.delete()
    db.session.commit()
    _restore(blob)
    kept = CA.query.filter_by(refid='scope-backup-ca1').one().id
    assert sorted((r.request_type, r.ca_id) for r in ApprovalRequest.query) == [
        ('ca_revocation', None), ('certificate', kept), ('cross_revocation', None)]


def test_a_merge_puts_back_the_archived_scope_never_a_union(target):
    """A role or group of the archive gets the archive's scope, column and CAs together: never
    delete:certificates on CA1, which neither the archive nor the target gave."""
    _user('scope-backup-admin')
    ca1, _k, _c = _authority_row('scope-backup-ca1')
    ca2, _k, _c = _authority_row('scope-backup-ca2')
    role, group = _holders([ca2.id], [ca2.id])
    role.scoped_permissions = ['read:certificates', 'delete:certificates']
    group.scoped_permissions = ['read:cas', 'write:approvals']
    blob = _snapshot()

    role.scoped_permissions, group.scoped_permissions = ['read:certificates'], ['read:cas']
    CustomRoleCAScope.query.update({'ca_id': ca1.id})
    GroupCAScope.query.update({'ca_id': ca1.id})
    db.session.commit()

    _restore(blob, mode='merge')

    assert _scope() == (['read:certificates', 'delete:certificates'], {'scope-backup-ca2'},
                        ['read:cas', 'write:approvals'], {'scope-backup-ca2'})


def test_a_read_limited_beside_write_cas_comes_back_on_every_ca(target):
    """An archive of 3.9 (#504): the restored role and group hold read:cas on every CA, CA rows kept."""
    _user('scope-backup-admin')
    ca1, _k, _c = _authority_row('scope-backup-ca1')
    _holders([ca1.id], [ca1.id])
    blob = _snapshot()

    def as_3_9(data):
        for name in ('custom_roles', 'groups'):
            for row in data[name]:
                if row['name'] in ('scope-backup-role', 'scope-backup-group'):
                    row['permissions'], row['scoped_permissions'] = ['write:cas'], ['read:cas']
    blob = _edited(blob, as_3_9)
    _restore(blob, mode='merge')

    role = CustomRole.query.filter_by(name='scope-backup-role').one()
    group = Group.query.filter_by(name='scope-backup-group').one()
    assert (role.permissions, role.scoped_permissions or []) == (['write:cas', 'read:cas'], [])
    assert (group.permissions, group.scoped_permissions or []) == (['write:cas', 'read:cas'], [])
    assert _scope()[1] == {'scope-backup-ca1'} and _scope()[3] == {'scope-backup-ca1'}

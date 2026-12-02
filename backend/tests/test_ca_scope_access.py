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

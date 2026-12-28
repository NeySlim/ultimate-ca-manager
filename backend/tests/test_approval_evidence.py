"""A decided approval request is evidence: it survives the account, the policy and the certificate it
names, and every step of it is in the audit log."""
import json

import pytest

from models import AuditLog, Certificate, User, db
from models.group import Group, GroupMember
from models.policy import ApprovalRequest, CertificatePolicy
from tests.test_approval_on_sign_and_renew import _policy
from tests.test_certificate_one_name import _tag

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


def _login(app, user):
    client = app.test_client()
    r = client.post('/api/v2/auth/login', json={'username': user['username'], 'password': 'TestPass123!'})
    assert r.status_code == 200, r.data
    return client


@pytest.fixture
def held(app, create_ca, create_user):
    """A CA whose issuances wait for approval; ``ask`` makes a request, ``user`` an account signed in."""
    ca = create_ca(cn=f'Evidence {_tag()} CA')
    policy_id = _policy(app, ca['id'], f'evidence-{_tag()}')

    class Held:
        id, policy = ca['id'], policy_id

        @staticmethod
        def user(role='operator'):
            row = create_user(username=f'ev-{_tag()}', role=role, email=f'{_tag()}@evidence.test')
            return row, _login(app, row)

        @staticmethod
        def ask(client):
            r = client.post('/api/v2/certificates', json={
                'cn': f'{_tag()}.evidence.test', 'ca_id': ca['id'], 'validity_days': 30})
            assert r.status_code == 200, r.data
            return r.get_json()['data']['approval_id']

        @staticmethod
        def change(**fields):
            with app.app_context():
                CertificatePolicy.query.filter_by(id=policy_id).update(fields)
                db.session.commit()
    yield Held
    with app.app_context():
        ApprovalRequest.query.filter(ApprovalRequest.ca_id == ca['id']).delete()
        CertificatePolicy.query.filter_by(id=policy_id).delete()
        db.session.commit()


def _approve(client, approval_id):
    return client.post(f'/api/v2/approvals/{approval_id}/approve', json={})


def _read(client, approval_id):
    r = client.get(f'/api/v2/approvals/{approval_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _audit(app, action, resource_id=None, resource_type=None):
    with app.app_context():
        query = AuditLog.query.filter_by(action=action)
        if resource_id is not None:
            query = query.filter_by(resource_id=str(resource_id))
        if resource_type is not None:
            query = query.filter_by(resource_type=resource_type)
        return [(row.username, row.details, row.success) for row in query.order_by(AuditLog.id)]


# --- what a deletion leaves

def test_deleting_the_requester_keeps_the_decided_requests_and_their_votes(app, auth_client, held):
    alice, client = held.user()
    approval_id = held.ask(client)
    assert _approve(auth_client, approval_id).status_code == 200
    before = _read(auth_client, approval_id)
    assert auth_client.delete(f"/api/v2/users/{alice['id']}").status_code == 200
    after = _read(auth_client, approval_id)
    assert after['requester_id'] is None and after['requester_username'] == alice['username']
    assert after['approvals'] == before['approvals'] and after['status'] == 'approved'
    assert after['certificate_id'] == before['certificate_id']


@pytest.mark.parametrize('bulk', [False, True])
def test_deleting_the_requester_cancels_its_open_requests_with_the_reason(app, auth_client, held, bulk):
    alice, client = held.user()
    approval_id = held.ask(client)
    if bulk:
        r = auth_client.post('/api/v2/users/bulk/delete', json={'ids': [alice['id']]})
        assert r.status_code == 200 and r.get_json()['data']['success'] == [alice['id']], r.data
    else:
        assert auth_client.delete(f"/api/v2/users/{alice['id']}").status_code == 200
    row = _read(auth_client, approval_id)
    assert (row['status'], row['requester_username']) == ('cancelled', alice['username'])
    assert row['approvals'][-1]['action'] == 'cancel' and 'deleted' in row['approvals'][-1]['comment']
    (_user, details, _ok), = _audit(app, 'approval_cancelled', approval_id)
    assert 'deleted' in details and alice['username'] in details
    assert _approve(auth_client, approval_id).status_code == 400
    with app.app_context():
        assert Certificate.query.filter_by(created_by=alice['username']).count() == 0


def test_deleting_the_policy_keeps_the_decided_requests_under_its_name(app, auth_client, held):
    _alice, client = held.user()
    approval_id = held.ask(client)
    name = _read(auth_client, approval_id)['policy_name']
    r = auth_client.delete(f'/api/v2/policies/{held.policy}')
    assert r.status_code == 400  # still open: the rule stays
    assert _approve(auth_client, approval_id).status_code == 200
    assert auth_client.delete(f'/api/v2/policies/{held.policy}').status_code == 200
    row = _read(auth_client, approval_id)
    assert (row['policy_id'], row['policy_name'], row['status']) == (None, name, 'approved')
    listed = auth_client.get('/api/v2/approvals?status=all').get_json()['data']
    assert next(r for r in listed if r['id'] == approval_id)['policy_name'] == name


def test_deleting_the_certificate_keeps_the_request_that_issued_it(app, auth_client, held):
    _alice, client = held.user()
    approval_id = held.ask(client)
    issued = _approve(auth_client, approval_id).get_json()['data']['certificate']
    path = f"/api/v2/certificates/{issued['id']}"
    assert auth_client.post(f'{path}/revoke', json={'reason': 'superseded'}).status_code == 200
    r = auth_client.delete(path)
    assert r.status_code in (200, 204), r.data
    row = _read(auth_client, approval_id)
    assert (row['status'], row['certificate_id']) == ('approved', None)
    assert row['deleted_certificate']['serial_number'] == issued['serial_number']
    assert len(row['approvals']) == 1 and row['request_summary']['terms']


def test_a_request_follows_the_certificate_it_issued_through_a_renewal(app, auth_client, held):
    """Renewed, the record carries another certificate: the evidence names the one that was approved."""
    _alice, client = held.user()
    approval_id = held.ask(client)
    issued = _approve(auth_client, approval_id).get_json()['data']['certificate']
    r = auth_client.post(f"/api/v2/certificates/{issued['id']}/renew", json={'old_certificate': 'keep'})
    assert r.status_code == 200, r.data
    earlier = r.get_json()['data']['previous_version']
    assert earlier['serial_number'] == issued['serial_number']
    assert _read(auth_client, approval_id)['certificate_id'] == earlier['id']
    # Deleting the renewed certificate leaves it; deleting the earlier one keeps its own number
    for cert_id, named in ((issued['id'], earlier['id']), (earlier['id'], None)):
        path = f'/api/v2/certificates/{cert_id}'
        assert auth_client.post(f'{path}/revoke', json={'reason': 'superseded', 'revoke_previous': False}).status_code == 200
        assert auth_client.delete(path).status_code in (200, 204)
        assert _read(auth_client, approval_id)['certificate_id'] == named
    assert _read(auth_client, approval_id)['deleted_certificate']['serial_number'] == issued['serial_number']


def test_the_name_is_the_one_of_the_day(app, auth_client, held):
    alice, client = held.user()
    approval_id = held.ask(client)
    name = _read(auth_client, approval_id)['policy_name']
    assert auth_client.put(f'/api/v2/policies/{held.policy}', json={'name': f'renamed-{_tag()}'}).status_code == 200
    with app.app_context():
        User.query.filter_by(id=alice['id']).update({'username': f'renamed-{_tag()}'})
        db.session.commit()
    row = _read(auth_client, approval_id)
    assert (row['policy_name'], row['requester_username']) == (name, alice['username'])


def test_the_approval_group_of_a_policy_is_not_deleted(app, auth_client, held):
    """Deleted, the requests of the policy could be decided by anyone who may approve."""
    group = auth_client.post('/api/v2/groups', json={'name': f'ev-{_tag()}'}).get_json()['data']['id']
    held.change(approval_group_id=group)
    r = auth_client.delete(f'/api/v2/groups/{group}')
    assert r.status_code == 409 and 'evidence-' in r.get_data(as_text=True)
    held.change(approval_group_id=None)
    assert auth_client.delete(f'/api/v2/groups/{group}').status_code == 204


# --- the votes that count

def _two_approvers(held):
    held.change(min_approvers=2)
    _alice, client = held.user()
    bob, bob_client = held.user()
    approval_id = held.ask(client)
    r = _approve(bob_client, approval_id)
    assert r.status_code == 200 and r.get_json()['data']['status'] == 'pending', r.data
    return approval_id, bob, bob_client


def _state_by(route):
    def change(admin, user_id, active):
        r = (admin.put(f'/api/v2/users/{user_id}', json={'active': active}) if route == 'put'
             else admin.patch(f'/api/v2/users/{user_id}/toggle'))
        assert r.status_code == 200, r.data
    return change


@pytest.mark.parametrize('route', ['put', 'toggle'])
def test_the_vote_of_a_disabled_account_no_longer_counts_even_once_enabled(app, auth_client, held, route):
    approval_id, bob, _client = _two_approvers(held)
    change = _state_by(route)
    change(auth_client, bob['id'], False)
    assert _read(auth_client, approval_id)['approvals'][0]['void'] == 'account_disabled'
    change(auth_client, bob['id'], True)
    assert _read(auth_client, approval_id)['approvals'][0]['void'] == 'account_disabled'
    r = _approve(auth_client, approval_id).get_json()['data']
    assert r['status'] == 'pending' and not r.get('certificate_issued')
    # The account enabled again votes again, for what it reads now
    r = _approve(_login(app, bob), approval_id).get_json()['data']
    assert r['status'] == 'approved' and r['certificate_issued'] is True


def test_the_vote_of_a_deleted_account_no_longer_counts(app, auth_client, held):
    approval_id, bob, _client = _two_approvers(held)
    assert auth_client.delete(f"/api/v2/users/{bob['id']}").status_code == 200
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'pending'
    vote = _read(auth_client, approval_id)['approvals'][0]
    assert (vote['username'], vote['void']) == (bob['username'], 'account_deleted')


def test_the_vote_of_an_account_that_lost_the_right_no_longer_counts(app, auth_client, held):
    approval_id, bob, _client = _two_approvers(held)
    assert auth_client.put(f"/api/v2/users/{bob['id']}", json={'role': 'viewer'}).status_code == 200
    r = _approve(auth_client, approval_id).get_json()['data']
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'no_permission')


def test_the_vote_of_an_account_out_of_the_group_no_longer_counts(app, auth_client, held, create_user):
    approval_id, bob, _client = _two_approvers(held)
    with app.app_context():
        group = Group(name=f'ev-{_tag()}')
        db.session.add(group)
        db.session.flush()
        db.session.add(GroupMember(group_id=group.id, user_id=bob['id']))
        db.session.commit()
        group_id = group.id
    held.change(approval_group_id=group_id)
    assert 'void' not in _read(auth_client, approval_id)['approvals'][0]
    assert auth_client.delete(f"/api/v2/groups/{group_id}/members/{bob['id']}").status_code == 204
    r = _approve(auth_client, approval_id).get_json()['data']
    held.change(approval_group_id=None)
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'not_in_group')


def test_a_decided_request_keeps_its_votes_as_they_were(app, auth_client, held):
    _alice, client = held.user()
    bob, bob_client = held.user()
    approval_id = held.ask(client)
    assert _approve(bob_client, approval_id).status_code == 200
    assert auth_client.put(f"/api/v2/users/{bob['id']}", json={'active': False}).status_code == 200
    assert 'void' not in _read(auth_client, approval_id)['approvals'][0]


def test_the_request_of_a_disabled_account_waits(app, auth_client, held):
    alice, client = held.user()
    approval_id = held.ask(client)
    assert auth_client.put(f"/api/v2/users/{alice['id']}", json={'active': False}).status_code == 200
    assert _read(auth_client, approval_id)['decision_rights'] == {'approve': 'requester_disabled', 'reject': None}
    r = _approve(auth_client, approval_id)
    assert r.status_code == 409 and 'disabled' in r.get_json()['detail']
    row = _read(auth_client, approval_id)
    assert (row['status'], row['approvals'], row['certificate_id']) == ('pending', [], None)
    assert auth_client.put(f"/api/v2/users/{alice['id']}", json={'active': True}).status_code == 200
    assert _approve(auth_client, approval_id).get_json()['data']['certificate_issued'] is True


# --- the audit log

def test_an_approved_issuance_is_one_entry_that_names_everyone(app, auth_client, held):
    held.change(min_approvers=2)
    alice, client = held.user()
    bob, bob_client = held.user()
    approval_id = held.ask(client)
    (who, details, _ok), = _audit(app, 'approval_requested', approval_id)
    assert who == alice['username'] and 'evidence-' in details and '.evidence.test' in details
    assert _approve(bob_client, approval_id).status_code == 200
    issued = _approve(auth_client, approval_id).get_json()['data']['certificate']
    (who, details, ok), = _audit(app, 'certificate_created', issued['id'], 'certificate')
    assert (who, ok) == (alice['username'], True)
    assert f"serial: {issued['serial_number']}" in details and f'CA: {held.id} ' in details
    assert f'approval #{approval_id}, requested by {alice["username"]}, approved by {bob["username"]}, admin' in details


def test_an_approved_revocation_and_renewal_name_their_approval(app, auth_client, held):
    held.change(operations=json.dumps(['revocation', 'renewal']))
    alice, client = held.user()
    r = auth_client.post('/api/v2/certificates', json={
        'cn': f'{_tag()}.evidence.test', 'ca_id': held.id, 'validity_days': 30})
    assert r.status_code == 201, r.data
    cert_id = r.get_json()['data']['id']
    for path, action in (('renew', 'certificate_renewed'), ('revoke', 'cert_revoked')):
        r = client.post(f'/api/v2/certificates/{cert_id}/{path}', json={'reason': 'superseded'})
        assert r.status_code == 200, r.data
        approval_id = r.get_json()['data']['approval_id']
        assert _approve(auth_client, approval_id).status_code == 200
        (who, details, _ok), = _audit(app, action, cert_id)
        with app.app_context():
            serial = db.session.get(Certificate, cert_id).serial_number
        assert who == alice['username'] and serial in details and f'CA: {held.id}' in details
        assert f'approval #{approval_id}, requested by {alice["username"]}, approved by admin' in details


def test_a_direct_issuance_names_no_approval(app, auth_client, held):
    r = auth_client.post('/api/v2/certificates', json={
        'cn': f'{_tag()}.evidence.test', 'ca_id': held.id, 'validity_days': 30})
    (_who, details, _ok), = _audit(app, 'certificate_created', r.get_json()['data']['id'], 'certificate')
    assert 'approval' not in details and 'serial: ' in details


def test_a_refusal_a_rejection_and_an_expiry_have_one_entry_each(app, auth_client, held):
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    alice, client = held.user()
    approval_id = held.ask(client)
    assert _approve(client, approval_id).status_code == 403
    (who, details, ok), = _audit(app, 'approval_vote_refused', approval_id)
    assert (who, ok) == (alice['username'], False) and 'your own request' in details
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'not this name'})
    assert r.status_code == 200
    (who, details, _ok), = _audit(app, 'approval_rejected', approval_id)
    assert who == 'admin' and 'not this name' in details
    late = held.ask(client)
    with app.app_context():
        ApprovalRequest.query.filter_by(id=late).update({'expires_at': utc_now() - timedelta(minutes=1)})
        db.session.commit()
    for _ in range(2):
        auth_client.get('/api/v2/approvals?status=all')
    (who, details, _ok), = _audit(app, 'approval_expired', late)
    assert who == 'system' and alice['username'] in details


def _last(app, resource_type, resource_id):
    with app.app_context():
        row = AuditLog.query.filter_by(resource_type=resource_type, resource_id=str(resource_id)).order_by(
            AuditLog.id.desc()).first()
        return row.action, row.details


def test_a_policy_change_is_told_before_and_after(app, auth_client, held):
    r = auth_client.post('/api/v2/policies', json={'name': f'told-{_tag()}', 'ca_id': held.id,
                                                   'requires_approval': True, 'min_approvers': 1})
    policy_id = r.get_json()['data']['id']
    assert 'requires approval: yes' in _last(app, 'policy', policy_id)[1]
    assert auth_client.put(f'/api/v2/policies/{policy_id}', json={
        'requires_approval': False, 'rules': {'max_validity_days': 90}}).status_code == 200
    action, details = _last(app, 'policy', policy_id)
    assert 'requires approval: yes -> no' in details and 'rule max_validity_days: none -> 90' in details
    assert 'priority' not in details
    assert auth_client.post(f'/api/v2/policies/{policy_id}/toggle').status_code == 200
    assert 'active: yes -> no' in _last(app, 'policy', policy_id)[1]
    assert auth_client.delete(f'/api/v2/policies/{policy_id}').status_code == 200
    action, details = _last(app, 'policy', policy_id)
    assert action == 'delete' and 'rule max_validity_days: 90' in details


def test_a_role_and_a_state_changed_by_any_route_are_told(app, auth_client, held):
    bob, _client = held.user()
    path = f"/api/v2/users/{bob['id']}"
    assert auth_client.put(path, json={'role': 'auditor'}).status_code == 200
    assert _last(app, 'user', bob['id']) == ('role_change', f"Updated user: {bob['username']}; role: operator -> auditor")
    assert auth_client.put(path, json={'active': False, 'password': 'An0ther-Secret!'}).status_code == 200
    (_who, details, _ok), = _audit(app, 'user_deactivate', bob['id'])
    assert 'active: yes -> no' in details
    with app.app_context():
        told = ' '.join(row.details or '' for row in AuditLog.query.filter_by(resource_id=str(bob['id']),
                                                                              resource_type='user'))
    assert 'password changed' in told and 'An0ther-Secret!' not in told
    assert auth_client.patch(f'{path}/toggle').status_code == 200
    action, details = _last(app, 'user', bob['id'])
    assert action == 'user_activate' and 'active: no -> yes' in details


def test_the_rights_of_a_role_and_a_group_and_its_members_are_told(app, auth_client, held):
    bob, _client = held.user()
    role = auth_client.post('/api/v2/rbac/roles', json={
        'name': f'told-{_tag()}', 'permissions': ['read:cas', 'read:certificates']}).get_json()['data']['id']
    assert auth_client.put(f'/api/v2/rbac/roles/{role}', json={
        'permissions': ['read:cas', 'write:approvals']}).status_code == 200
    assert '+write:approvals, -read:certificates' in _last(app, 'rbac_role', role)[1]
    assert auth_client.delete(f'/api/v2/rbac/roles/{role}').status_code == 200
    group = auth_client.post('/api/v2/groups', json={
        'name': f'told-{_tag()}', 'permissions': ['read:cas']}).get_json()['data']['id']
    assert auth_client.put(f'/api/v2/groups/{group}', json={
        'permissions': ['read:cas', 'read:certificates']}).status_code == 200
    assert 'permissions: +read:certificates' in _last(app, 'group', group)[1]
    assert auth_client.post(f'/api/v2/groups/{group}/members', json={'user_id': bob['id']}).status_code == 201
    assert auth_client.delete(f"/api/v2/groups/{group}/members/{bob['id']}").status_code == 204
    assert _last(app, 'group', group) == ('group_member_remove',
                                          f"Removed user {bob['username']} from group {_name(app, group)}")
    assert auth_client.delete(f'/api/v2/groups/{group}').status_code == 204
    assert 'read:certificates' in _last(app, 'group', group)[1]


def _name(app, group_id):
    with app.app_context():
        return db.session.get(Group, group_id).name


def test_a_change_rolled_back_leaves_no_entry(app, auth_client, held):
    """The cancellation of a request is told once its transaction is committed, never before."""
    from services.approval_evidence import release_account
    from services.approval_gate import record_cancellations
    alice, client = held.user()
    approval_id = held.ask(client)
    with app.app_context():
        assert release_account(db.session.get(User, alice['id']), 'admin') == 1
        db.session.rollback()
        record_cancellations()
    assert _audit(app, 'approval_cancelled', approval_id) == []
    assert _read(auth_client, approval_id)['status'] == 'pending'

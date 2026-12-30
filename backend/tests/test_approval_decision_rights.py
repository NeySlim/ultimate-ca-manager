"""Each listed request tells the signed-in user which decision the server would take from them,
by the rules of approve and reject: the approver group, one's own request, one vote each."""
import json
import threading
from datetime import timedelta

import pytest
from sqlalchemy import event

from models import db
from models.group import Group, GroupMember
from models.policy import ApprovalRequest, CertificatePolicy
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users')


def _login(app, user):
    client = app.test_client()
    r = client.post('/api/v2/auth/login', data=json.dumps(
        {'username': user['username'], 'password': 'TestPass123!'}), content_type='application/json')
    assert r.status_code == 200, r.data
    return client


@pytest.fixture
def setting(app, create_user):
    alice, bob, carol = (create_user(role='operator') for _ in range(3))
    with app.app_context():
        group = Group(name=f'approvers-{alice["id"]}')
        db.session.add(group)
        db.session.flush()
        db.session.add(GroupMember(group_id=group.id, user_id=bob['id']))
        db.session.add(GroupMember(group_id=group.id, user_id=alice['id']))
        policy = CertificatePolicy(name=f'rights-{alice["id"]}', policy_type='issuance', requires_approval=True,
                                   min_approvers=2, is_active=True, priority=100, approval_group_id=group.id)
        db.session.add(policy)
        db.session.flush()
        req = ApprovalRequest(request_type='certificate', policy_id=policy.id, requester_id=alice['id'],
                              status='pending', required_approvals=2, expires_at=utc_now() + timedelta(days=1))
        db.session.add(req)
        db.session.commit()
        ids = {'req': req.id, 'policy': policy.id, 'group': group.id}
    yield {'alice': alice, 'bob': bob, 'carol': carol, **ids}
    with app.app_context():
        db.session.query(ApprovalRequest).filter_by(id=ids['req']).delete()
        db.session.query(CertificatePolicy).filter_by(id=ids['policy']).delete()
        db.session.query(GroupMember).filter_by(group_id=ids['group']).delete()
        db.session.query(Group).filter_by(id=ids['group']).delete()
        db.session.commit()


def _rights(client, req_id):
    r = client.get(f'/api/v2/approvals/{req_id}')
    assert r.status_code == 200, r.data
    one = r.get_json()['data']['decision_rights']
    r = client.get('/api/v2/approvals?status=pending')
    listed = next(x for x in r.get_json()['data'] if x['id'] == req_id)['decision_rights']
    assert listed == one
    return one


def test_the_rights_say_what_the_server_refuses(app, setting):
    req = setting['req']
    alice, bob, carol = (_login(app, setting[k]) for k in ('alice', 'bob', 'carol'))
    # The requester may withdraw (reject) but not approve
    assert _rights(alice, req) == {'approve': 'own_request', 'reject': None}
    assert alice.post(f'/api/v2/approvals/{req}/approve', json={}).status_code == 403
    # Outside the approver group, neither
    assert _rights(carol, req) == {'approve': 'not_in_group', 'reject': 'not_in_group'}
    assert carol.post(f'/api/v2/approvals/{req}/reject', json={'comment': 'no'}).status_code == 403
    # A member decides once
    assert _rights(bob, req) == {'approve': None, 'reject': None}
    assert bob.post(f'/api/v2/approvals/{req}/approve', json={}).status_code == 200
    assert _rights(bob, req) == {'approve': 'already_voted', 'reject': 'already_voted'}
    assert bob.post(f'/api/v2/approvals/{req}/reject', json={'comment': 'no'}).status_code == 409


def test_an_admin_passes_the_group_gate(app, auth_client, setting):
    assert _rights(auth_client, setting['req']) == {'approve': None, 'reject': None}


def _group_member_statements(app, client):
    seen = []
    mine = threading.get_ident()

    def hook(conn, cursor, statement, *rest):
        if threading.get_ident() == mine and 'group_members' in statement.lower():
            seen.append(statement)
    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', hook)
        try:
            r = client.get('/api/v2/approvals?status=pending')
        finally:
            event.remove(db.engine, 'before_cursor_execute', hook)
    assert r.status_code == 200, r.data
    return len(seen), r.get_json()['data']


def test_the_list_reads_the_group_membership_once(app, setting):
    """The approver-group check of a listed request costs no statement of its own."""
    bob = _login(app, setting['bob'])
    one, _ = _group_member_statements(app, bob)
    extra = []
    with app.app_context():
        for _ in range(6):
            req = ApprovalRequest(request_type='certificate', policy_id=setting['policy'],
                                  requester_id=setting['alice']['id'], status='pending', required_approvals=2,
                                  expires_at=utc_now() + timedelta(days=1))
            db.session.add(req)
            db.session.flush()
            extra.append(req.id)
        db.session.commit()
    try:
        seven, listed = _group_member_statements(app, bob)
        rights = {x['id']: x['decision_rights'] for x in listed if x['id'] in extra + [setting['req']]}
        assert len(rights) == 7
        assert all(r == {'approve': None, 'reject': None} for r in rights.values())
        assert seven == one
        carol = _login(app, setting['carol'])
        _, listed = _group_member_statements(app, carol)
        assert all(x['decision_rights'] == {'approve': 'not_in_group', 'reject': 'not_in_group'}
                   for x in listed if x['id'] in extra)
    finally:
        with app.app_context():
            db.session.query(ApprovalRequest).filter(ApprovalRequest.id.in_(extra)).delete(synchronize_session=False)
            db.session.commit()


def _decidable(client):
    r = client.get('/api/v2/approvals/stats')
    assert r.status_code == 200, r.data
    return r.get_json()['data']['decidable']


def test_the_stats_count_what_the_caller_may_decide_not_what_it_sees(app, create_user, setting):
    """The menu's counter: one's own request, another group's or a voted one is not work left."""
    alice, bob, carol = (_login(app, setting[k]) for k in ('alice', 'bob', 'carol'))
    viewer = _login(app, create_user(role='auditor'))

    def pending(client):
        listed = client.get('/api/v2/approvals?status=pending').get_json()['data']
        return sum(1 for x in listed if x['decision_rights']['approve'] is None)
    before = {k: _decidable(c) for k, c in (('alice', alice), ('bob', bob), ('carol', carol))}
    assert before == {'alice': pending(alice), 'bob': pending(bob), 'carol': pending(carol)}
    assert before['bob'] == before['alice'] + 1 == before['carol'] + 1
    # A reader sees the requests and has none to decide
    assert viewer.get('/api/v2/approvals/stats').get_json()['data']['pending'] >= 1
    assert _decidable(viewer) == 0
    # The vote is the work: the count follows it, the request still pending
    assert bob.post(f'/api/v2/approvals/{setting["req"]}/approve', json={}).status_code == 200
    assert _decidable(bob) == before['bob'] - 1


def test_a_request_that_does_not_read_is_not_work_left(app, setting):
    """Approve would refuse it: neither the menu nor the overview counts it."""
    bob = _login(app, setting['bob'])
    before = _decidable(bob)
    with app.app_context():
        db.session.get(ApprovalRequest, setting['req']).request_data = 'not JSON'
        db.session.commit()
    assert _rights(bob, setting['req']) == {'approve': 'unreadable', 'reject': None}
    assert _decidable(bob) == before - 1
    items = bob.get('/api/v2/dashboard/queue?kind=approval_pending').get_json()['data']['items']
    assert {i['id']: i['decidable'] for i in items}[setting['req']] is False


def test_the_queue_tells_the_approvals_the_caller_may_settle(app, setting):
    """The overview's count and the side menu's are one: a request the caller asked for is not its work."""
    for name, able in (('alice', False), ('bob', True), ('carol', False)):
        client = _login(app, setting[name])
        data = client.get('/api/v2/dashboard/queue?kind=approval_pending').get_json()['data']
        listed = {i['id']: i['decidable'] for i in data['items']}
        assert listed[setting['req']] is able, name
        assert data['decidable'] == _decidable(client), name
        assert data['counts']['approval_pending'] >= data['decidable']


@pytest.mark.parametrize('verb', ['approve', 'reject'])
def test_the_rights_are_those_held_once_the_request_is_locked(app, setting, monkeypatch, verb):
    """The vote waited for its turn on the request, and the role lost the right meanwhile."""
    from api.v2 import policies
    from models import User
    from models.rbac import CustomRole
    from sqlalchemy import update
    with app.app_context():
        role = CustomRole(name=f'decides-{setting["req"]}', permissions=['read:approvals', 'write:approvals'])
        db.session.add(role)
        db.session.flush()
        role_id, user = role.id, db.session.get(User, setting['bob']['id'])
        user.role, user.custom_role_id = 'viewer', role_id
        db.session.commit()
    client, lock, read = _login(app, setting['bob']), policies.lock_pending, []

    def waited(model, request_id):
        read.append(db.session.get(CustomRole, role_id))  # as the votes already given make it read
        assert 'write:approvals' in read[0].permissions
        db.session.execute(update(CustomRole).where(CustomRole.id == role_id).values(
            permissions=['read:approvals']).execution_options(synchronize_session=False))
        return lock(model, request_id)
    try:
        monkeypatch.setattr(policies, 'lock_pending', waited)
        r = client.post(f'/api/v2/approvals/{setting["req"]}/{verb}', json={'comment': 'c'})
        assert r.status_code == 403 and 'no longer has the right' in r.get_json()['message'], r.data
        with app.app_context():
            row = db.session.get(ApprovalRequest, setting['req'])
            assert (row.status, row.get_approvals()) == ('pending', [])
    finally:
        with app.app_context():
            db.session.get(User, setting['bob']['id']).custom_role_id = None
            db.session.flush()
            CustomRole.query.filter_by(id=role_id).delete()
            db.session.commit()

"""An approval policy is refused when its fields are malformed or when it can never be approved:
fewer users may vote on its requests than it needs. Who may vote follows the vote itself (an admin
always; else write:approvals on every CA or on the policy's CA, in the approval group if one is
named). A policy already stored in such a state is listed with its count and saved unchanged (R0)."""
import uuid

import pytest

from models import User, db
from models.policy import CertificatePolicy
from tests.ca_scope_support import world  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')


def _admins(app):
    with app.app_context():
        return sum(1 for u in User.query.filter_by(role='admin').all() if u.active)


@pytest.fixture
def made(app, world):  # noqa: F811
    """Policy ids to remove after the test, before the world's groups and CAs."""
    ids = []
    yield ids
    with app.app_context():
        found = CertificatePolicy.query.filter(CertificatePolicy.name.like('apv-%')).all()
        for policy in found:
            db.session.delete(policy)
        CertificatePolicy.query.filter(CertificatePolicy.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


@pytest.fixture
def team(app, world):  # noqa: F811
    """A group of one operator (write:approvals everywhere), a viewer and an inactive operator; an
    operator outside it."""
    world.user(role='operator')
    voter = world.user(role='operator')
    viewer = world.user(role='viewer')
    gone = world.user(role='operator')
    with app.app_context():
        db.session.get(User, gone).active = False
        db.session.commit()
    group = world.group(members=[voter, viewer, gone])
    return {'group': group, 'base': _admins(app)}


def _name():
    return f'apv-{uuid.uuid4().hex[:8]}'


def _create(client, **fields):
    body = {'name': _name(), 'operations': ['issuance'], **fields}
    return client.post('/api/v2/policies', json=body)


def _stored(app, policy_id):
    with app.app_context():
        return db.session.get(CertificatePolicy, policy_id)


def _direct(app, made, **fields):
    """A policy written straight to the database, as an older version could have left it."""
    with app.app_context():
        policy = CertificatePolicy(name=_name(), policy_type='issuance', is_active=True, priority=100, **fields)
        db.session.add(policy)
        db.session.commit()
        made.append(policy.id)
        return policy.id


@pytest.mark.parametrize('value', [0, -1, 11, '2', True, 1.5, None])
def test_min_approvers_outside_1_to_10_is_refused(auth_client, made, value):
    r = _create(auth_client, min_approvers=value)
    assert r.status_code == 400, r.data
    body = r.get_json()
    assert body['details'] == {'reason': 'min_approvers_invalid', 'field': 'min_approvers'}
    assert body['message'] == 'min_approvers must be a whole number between 1 and 10'


@pytest.mark.parametrize('value', [0, 11, '2', True])
def test_an_update_to_an_invalid_min_approvers_is_refused_and_nothing_is_written(app, auth_client, made, value):
    pid = _direct(app, made, requires_approval=False, min_approvers=1, description='before')
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'min_approvers': value, 'description': 'after'})
    assert r.status_code == 400, r.data
    assert r.get_json()['details']['reason'] == 'min_approvers_invalid'
    stored = _stored(app, pid)
    assert stored.min_approvers == 1 and stored.description == 'before'


@pytest.mark.parametrize('value', ['yes', 1, None])
def test_requires_approval_must_be_a_boolean(auth_client, made, value):
    r = _create(auth_client, requires_approval=value)
    assert r.status_code == 400, r.data
    assert r.get_json()['details'] == {'reason': 'requires_approval_invalid', 'field': 'requires_approval'}


@pytest.mark.parametrize('value', [987654321, '1', True])
def test_an_unknown_approval_group_is_refused(auth_client, made, value):
    r = _create(auth_client, approval_group_id=value)
    assert r.status_code == 400, r.data
    body = r.get_json()
    assert body['details'] == {'reason': 'approval_group_not_found', 'field': 'approval_group_id'}
    assert body['message'] == 'Approval group not found'


def test_a_policy_more_voters_need_than_can_vote_is_refused(auth_client, made, team):
    base, group = team['base'], team['group']
    if base + 2 > 10:
        pytest.skip('too many admins in this database for the bound of 10')
    # The admins and the one operator: the viewer and the inactive operator do not count
    r = _create(auth_client, requires_approval=True, approval_group_id=group, min_approvers=base + 2)
    assert r.status_code == 400, r.data
    body = r.get_json()
    assert body['details'] == {'reason': 'not_enough_approvers', 'field': 'min_approvers',
                               'eligible': base + 1, 'min_approvers': base + 2}
    assert body['message'] == (f'This policy needs {base + 2} approvals but only {base + 1} user(s) can '
                               'approve its requests: add approvers or lower the number.')


def test_as_many_voters_as_needed_is_saved_with_a_warning(auth_client, made, team):
    base, group = team['base'], team['group']
    r = _create(auth_client, requires_approval=True, approval_group_id=group, min_approvers=base + 1)
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    made.append(data['id'])
    assert data['warnings'] == ['approver_may_be_requester']
    assert data['eligible_approvers'] == base + 1
    r = _create(auth_client, requires_approval=True, approval_group_id=group, min_approvers=base)
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    made.append(data['id'])
    assert data['warnings'] == []
    assert auth_client.get(f"/api/v2/policies/{data['id']}").get_json()['data']['eligible_approvers'] == base + 1


def test_an_inactive_policy_is_not_checked_until_it_is_turned_on(app, auth_client, made, team):
    base, group = team['base'], team['group']
    r = _create(auth_client, requires_approval=True, approval_group_id=group, min_approvers=base + 2,
                is_active=False)
    assert r.status_code == 200, r.data
    pid = r.get_json()['data']['id']
    made.append(pid)
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'is_active': True})
    assert r.status_code == 400 and r.get_json()['details']['reason'] == 'not_enough_approvers'
    r = auth_client.post(f'/api/v2/policies/{pid}/toggle')
    assert r.status_code == 400 and r.get_json()['details']['reason'] == 'not_enough_approvers'
    assert _stored(app, pid).is_active is False


def test_an_approver_limited_to_a_ca_counts_for_the_policy_of_that_ca_only(app, auth_client, made, world):  # noqa: F811
    base = _admins(app)
    ca1, ca2 = world.ca(), world.ca()
    role = world.role(scoped=['write:approvals'], ca_ids=[ca1])
    limited = world.user(custom_role=role)
    group = world.group(members=[limited])
    ok = _create(auth_client, requires_approval=True, approval_group_id=group, min_approvers=base + 1, ca_id=ca1)
    assert ok.status_code == 200, ok.data
    pid = ok.get_json()['data']['id']
    made.append(pid)
    assert ok.get_json()['data']['eligible_approvers'] == base + 1
    for ca_id in (ca2, None):
        r = _create(auth_client, requires_approval=True, approval_group_id=group, min_approvers=base + 1, ca_id=ca_id)
        assert r.status_code == 400, (ca_id, r.data)
        assert r.get_json()['details']['eligible'] == base
    # Moving the policy to the other CA loses its approver
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'ca_id': ca2})
    assert r.status_code == 400 and r.get_json()['details']['reason'] == 'not_enough_approvers'
    assert _stored(app, pid).ca_id == ca1


def test_without_a_group_every_active_holder_of_the_permission_counts(app, auth_client, made, world):  # noqa: F811
    r = _create(auth_client, requires_approval=True, min_approvers=1)
    assert r.status_code == 200, r.data
    pid = r.get_json()['data']['id']
    made.append(pid)
    before = r.get_json()['data']['eligible_approvers']
    world.user(role='operator')
    world.user(role='viewer')
    gone = world.user(role='operator')
    with app.app_context():
        db.session.get(User, gone).active = False
        db.session.commit()
    assert auth_client.get(f'/api/v2/policies/{pid}').get_json()['data']['eligible_approvers'] == before + 1
    listed = {p['id']: p for p in auth_client.get('/api/v2/policies').get_json()['data']}
    assert listed[pid]['eligible_approvers'] == before + 1


def test_a_stored_policy_that_cannot_be_approved_is_shown_and_saved_unchanged(app, auth_client, made, team):
    base, group = team['base'], team['group']
    if base + 3 > 10:
        pytest.skip('too many admins in this database for the bound of 10')
    pid = _direct(app, made, requires_approval=True, approval_group_id=group, min_approvers=base + 3)
    listed = {p['id']: p for p in auth_client.get('/api/v2/policies').get_json()['data']}
    assert listed[pid]['eligible_approvers'] == base + 1 and listed[pid]['min_approvers'] == base + 3
    # Fields outside the approval, or the approval sent back as stored, still save
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'description': 'kept'})
    assert r.status_code == 200, r.data
    r = auth_client.put(f'/api/v2/policies/{pid}', json={
        'min_approvers': base + 3, 'approval_group_id': group, 'requires_approval': True, 'is_active': True,
        'ca_id': None, 'description': 'kept again'})
    assert r.status_code == 200, r.data
    # Another number that still cannot be reached is refused
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'min_approvers': base + 2})
    assert r.status_code == 400 and r.get_json()['details']['eligible'] == base + 1
    assert _stored(app, pid).min_approvers == base + 3
    # One that can be reached is saved
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'min_approvers': base + 1})
    assert r.status_code == 200 and r.get_json()['data']['warnings'] == ['approver_may_be_requester']


def test_a_stored_out_of_range_number_sent_back_unchanged_saves(app, auth_client, made):
    pid = _direct(app, made, requires_approval=False, min_approvers=0)
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'min_approvers': 0, 'description': 'other'})
    assert r.status_code == 200, r.data
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'min_approvers': -1})
    assert r.status_code == 400


def test_a_policy_without_approval_carries_no_count(auth_client, made):
    r = _create(auth_client, requires_approval=False)
    assert r.status_code == 200, r.data
    made.append(r.get_json()['data']['id'])
    assert 'eligible_approvers' not in r.get_json()['data']


def test_turning_a_policy_off_is_never_refused(app, auth_client, made, team):
    pid = _direct(app, made, requires_approval=True, approval_group_id=team['group'], min_approvers=10)
    r = auth_client.post(f'/api/v2/policies/{pid}/toggle')
    assert r.status_code == 200, r.data
    assert _stored(app, pid).is_active is False


def _list_queries(app, client):
    """SQL statements GET /policies runs, settings reads left out (their cache expires on a clock)."""
    from sqlalchemy import event
    count = [0]

    def seen(_conn, _cursor, statement, *_args):
        if 'system_config' not in statement:
            count[0] += 1
    with app.app_context():
        engine = db.engine
    event.listen(engine, 'before_cursor_execute', seen)
    try:
        r = client.get('/api/v2/policies')
    finally:
        event.remove(engine, 'before_cursor_execute', seen)
    assert r.status_code == 200, r.data
    return count[0]


def test_listing_reads_the_voters_in_a_bounded_number_of_queries(app, auth_client, made, world):  # noqa: F811
    """The approver count of a list costs the same whatever the number of accounts."""
    ca = world.ca()
    _direct(app, made, requires_approval=True, min_approvers=1, ca_id=ca)
    scoped_group = world.group(scoped=['write:approvals'], ca_ids=[ca])
    global_group = world.group(permissions=['write:approvals'])
    role = world.role(scoped=['write:approvals'], ca_ids=[ca])

    def add_accounts():
        world.user(role='operator')
        world.user(role='viewer', groups=[scoped_group])
        world.user(role='viewer', groups=[global_group])
        world.user(role='viewer', custom_role=role)
    add_accounts()
    _list_queries(app, auth_client)  # warm caches
    before = _list_queries(app, auth_client)
    for _ in range(5):
        add_accounts()
    assert _list_queries(app, auth_client) == before


def test_a_save_reads_the_voters_once(app, auth_client, made, team, monkeypatch):
    """The check and the answer's eligible_approvers share one read of the voters."""
    import services.policy_notifications as notifications
    real, calls = notifications.approver_pool, []

    def counted():
        calls.append(1)
        return real()
    monkeypatch.setattr(notifications, 'approver_pool', counted)
    r = _create(auth_client, requires_approval=True, min_approvers=1)
    assert r.status_code in (200, 201), r.data
    made.append(r.get_json()['data']['id'])
    assert 'eligible_approvers' in r.get_json()['data']
    assert len(calls) == 1
    calls.clear()
    r = auth_client.post(f"/api/v2/policies/{made[-1]}/toggle")
    assert r.status_code == 200, r.data
    calls.clear()
    r = auth_client.post(f"/api/v2/policies/{made[-1]}/toggle")
    assert r.status_code == 200, r.data
    assert len(calls) == 1

"""An approval counts for what its author may do when the request is decided, and nothing is issued for an
account that is disabled, whatever the request asks for."""
import json
import uuid

import pytest

from models import Certificate, User, db
from models.group import Group, GroupMember
from models.policy import ApprovalRequest, CertificatePolicy

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _tag():
    return uuid.uuid4().hex[:8]


class _Held:
    """A CA whose issuances, renewals and revocations wait for two approvals."""

    def __init__(self, app, admin, create_user, ca_id, policy_id):
        self.app, self.admin, self._create_user = app, admin, create_user
        self.ca_id, self.policy_id, self.users, self.groups = ca_id, policy_id, [], []

    def login(self, user):
        client = self.app.test_client()
        r = client.post('/api/v2/auth/login', json={'username': user['username'], 'password': 'TestPass123!'})
        assert r.status_code == 200, r.data
        return client

    def user(self, role='operator'):
        name = f'vote-{_tag()}'
        row = self._create_user(username=name, role=role, email=f'{name}@votes.test')
        self.users.append(row['id'])
        return row, self.login(row)

    def change(self, **fields):
        with self.app.app_context():
            CertificatePolicy.query.filter_by(id=self.policy_id).update(fields)
            db.session.commit()

    def group(self, *user_ids):
        with self.app.app_context():
            group = Group(name=f'vote-{_tag()}')
            db.session.add(group)
            db.session.flush()
            db.session.add_all(GroupMember(group_id=group.id, user_id=user_id) for user_id in user_ids)
            db.session.commit()
            self.groups.append(group.id)
            return group.id

    def ask(self, client, kind='certificate'):
        """The id of a request of *kind* made by *client*."""
        name = f'{_tag()}.votes.test'
        if kind == 'certificate':
            r = client.post('/api/v2/certificates', json={'cn': name, 'ca_id': self.ca_id, 'validity_days': 30})
        elif kind == 'csr':
            from services.cert_service import CertificateService
            with self.app.app_context():
                csr_id = CertificateService.generate_csr(descr=name, dn={'CN': name}, key_type='2048').id
            r = client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': self.ca_id, 'validity_days': 30})
        else:
            r = self.admin.post('/api/v2/certificates', json={'cn': name, 'ca_id': self.ca_id, 'validity_days': 30})
            assert r.status_code == 201, r.data
            path = {'renewal': 'renew', 'revocation': 'revoke'}[kind]
            r = client.post(f"/api/v2/certificates/{r.get_json()['data']['id']}/{path}", json={'reason': 'superseded'})
        assert r.status_code == 200, r.data
        return r.get_json()['data']['approval_id']

    def two_approvers(self, kind='certificate', role='operator'):
        """A request with the vote of a first approver, one short of the two it needs."""
        _alice, client = self.user()
        bob, bob_client = self.user(role)
        approval_id = self.ask(client, kind)
        r = _approve(bob_client, approval_id)
        assert r.status_code == 200 and r.get_json()['data']['status'] == 'pending', r.data
        return approval_id, bob

    def acted(self, approval_id):
        """Whether what the request asks for was carried out."""
        with self.app.app_context():
            row = db.session.get(ApprovalRequest, approval_id)
            data = json.loads(row.request_data)
            if row.request_type == 'certificate':
                return Certificate.query.filter(Certificate.subject.contains(data['cn'])).count() > 0
            cert = db.session.get(Certificate, data.get('csr_id') or data['certificate_id'])
            return {'csr': lambda: bool(cert.crt), 'revocation': lambda: bool(cert.revoked),
                    'renewal': lambda: bool(row.certificate_id)}[row.request_type]()

    def active(self, user_id, active):
        r = self.admin.put(f'/api/v2/users/{user_id}', json={'active': active})
        assert r.status_code == 200, r.data


@pytest.fixture
def held(app, auth_client, create_ca, create_user):
    ca = create_ca(cn=f'Votes {_tag()} CA')
    with app.app_context():
        policy = CertificatePolicy(name=f'votes-{_tag()}', ca_id=ca['id'], requires_approval=True, min_approvers=2,
                                   is_active=True, priority=1)
        policy.set_rules({})
        policy.set_operations(['issuance', 'renewal', 'revocation'])
        db.session.add(policy)
        db.session.commit()
        policy_id = policy.id
    world = _Held(app, auth_client, create_user, ca['id'], policy_id)
    yield world
    with app.app_context():
        ApprovalRequest.query.filter_by(policy_id=policy_id).delete()
        CertificatePolicy.query.filter_by(id=policy_id).delete()
        GroupMember.query.filter(GroupMember.group_id.in_(world.groups)).delete(synchronize_session=False)
        Group.query.filter(Group.id.in_(world.groups)).delete(synchronize_session=False)
        db.session.commit()
    for user_id in world.users:
        assert auth_client.delete(f'/api/v2/users/{user_id}').status_code in (200, 204, 404)


def _approve(client, approval_id):
    return client.post(f'/api/v2/approvals/{approval_id}/approve', json={})


def _read(client, approval_id):
    r = client.get(f'/api/v2/approvals/{approval_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


KINDS = ['certificate', 'csr', 'renewal', 'revocation']


# --- whose vote counts

@pytest.mark.parametrize('kind', KINDS)
def test_the_vote_of_a_disabled_account_does_not_count(auth_client, held, kind):
    approval_id, bob = held.two_approvers(kind)
    held.active(bob['id'], False)
    assert _read(auth_client, approval_id)['approvals'][0]['void'] == 'account_disabled'
    r = _approve(auth_client, approval_id).get_json()['data']
    assert r['status'] == 'pending' and not r.get('certificate_issued')
    assert not held.acted(approval_id)
    _carol, client = held.user()
    assert _approve(client, approval_id).get_json()['data']['status'] == 'approved'
    assert held.acted(approval_id)


@pytest.mark.parametrize('kind', KINDS)
def test_two_votes_that_count_still_decide(auth_client, held, kind):
    approval_id, _bob = held.two_approvers(kind)
    r = _approve(auth_client, approval_id).get_json()['data']
    assert r['status'] == 'approved' and held.acted(approval_id)
    assert [v.get('void') for v in r['approvals']] == [None, None]


@pytest.mark.parametrize('route', ['put', 'toggle'])
def test_enabling_the_account_again_does_not_bring_its_vote_back(auth_client, held, route):
    approval_id, bob = held.two_approvers()

    def turn(active):
        if route == 'put':
            held.active(bob['id'], active)
        else:
            assert auth_client.patch(f"/api/v2/users/{bob['id']}/toggle").status_code == 200
    turn(False)
    turn(True)
    assert _read(auth_client, approval_id)['approvals'][0]['void'] == 'account_disabled'
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'pending'
    # The account votes again, for what it reads now
    assert _approve(held.login(bob), approval_id).get_json()['data']['certificate_issued'] is True


def test_an_account_disabled_before_the_upgrade_has_no_vote_either(app, auth_client, held):
    """Nothing was noted on its vote then: it is judged now, and noted when the account is enabled."""
    approval_id, bob = held.two_approvers()
    with app.app_context():
        User.query.filter_by(id=bob['id']).update({'active': False})
        db.session.commit()
        assert 'void' not in json.loads(db.session.get(ApprovalRequest, approval_id).approvals)[0]
    assert _read(auth_client, approval_id)['approvals'][0]['void'] == 'account_disabled'
    held.active(bob['id'], True)
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'pending'


def test_saving_an_account_as_it_is_keeps_its_vote(auth_client, held):
    approval_id, bob = held.two_approvers()
    r = auth_client.put(f"/api/v2/users/{bob['id']}", json={'active': True, 'full_name': 'Bob'})
    assert r.status_code == 200, r.data
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'approved'


def test_the_vote_of_a_deleted_account_does_not_count(auth_client, held):
    approval_id, bob = held.two_approvers()
    assert auth_client.delete(f"/api/v2/users/{bob['id']}").status_code == 200
    r = _approve(auth_client, approval_id).get_json()['data']
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'account_deleted')
    assert not held.acted(approval_id)


def test_an_account_made_since_under_the_same_name_does_not_inherit_the_vote(auth_client, held):
    approval_id, bob = held.two_approvers()
    assert auth_client.delete(f"/api/v2/users/{bob['id']}").status_code == 200
    row = held._create_user(username=bob['username'], role='operator', email=f'{_tag()}@votes.test')
    held.users.append(row['id'])
    r = _approve(auth_client, approval_id).get_json()['data']
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'account_deleted')


def test_the_number_of_a_vote_names_nobody_else(app, auth_client, held):
    """Restored on another installation, a vote keeps the number its author had where it was given."""
    carol, _client = held.user()
    approval_id, bob = held.two_approvers()
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        row.approvals = row.approvals.replace(f'"user_id": {bob["id"]}', f'"user_id": {carol["id"]}')
        db.session.commit()
    assert 'void' not in _read(auth_client, approval_id)['approvals'][0]  # bob, by his name
    held.active(bob['id'], False)
    assert _read(auth_client, approval_id)['approvals'][0]['void'] == 'account_disabled'
    assert auth_client.delete(f"/api/v2/users/{bob['id']}").status_code == 200
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        row.approvals = json.dumps([{k: v for k, v in vote.items() if k != 'void'} for vote in row.get_approvals()])
        db.session.commit()
    r = _approve(auth_client, approval_id).get_json()['data']
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'account_deleted')


def test_the_vote_of_an_account_that_lost_the_right_does_not_count(auth_client, held):
    approval_id, bob = held.two_approvers()
    assert auth_client.put(f"/api/v2/users/{bob['id']}", json={'role': 'viewer'}).status_code == 200
    r = _approve(auth_client, approval_id).get_json()['data']
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'no_permission')
    assert not held.acted(approval_id)


def test_the_vote_of_an_account_out_of_the_group_does_not_count(auth_client, held):
    approval_id, bob = held.two_approvers()
    group_id = held.group(bob['id'])
    held.change(approval_group_id=group_id)
    assert 'void' not in _read(auth_client, approval_id)['approvals'][0]
    assert auth_client.delete(f"/api/v2/groups/{group_id}/members/{bob['id']}").status_code in (200, 204)
    r = _approve(auth_client, approval_id).get_json()['data']
    assert (r['status'], r['approvals'][0]['void']) == ('pending', 'not_in_group')
    assert not held.acted(approval_id)


def test_a_decided_request_keeps_its_votes_as_they_were(auth_client, held):
    approval_id, bob = held.two_approvers()
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'approved'
    before = _read(auth_client, approval_id)['approvals']
    for active in (False, True):
        held.active(bob['id'], active)
        assert _read(auth_client, approval_id)['approvals'] == before


def test_an_account_disabled_while_it_votes_does_not_vote(app, held, monkeypatch):
    """Signed in when the call came, disabled when the request is locked."""
    from api.v2 import policies
    _alice, client = held.user()
    bob, bob_client = held.user()
    held.change(min_approvers=1)
    approval_id = held.ask(client)
    lock = policies.lock_pending

    def disabled_meanwhile(model, request_id):
        User.query.filter_by(id=bob['id']).update({'active': False})
        db.session.commit()
        return lock(model, request_id)
    monkeypatch.setattr(policies, 'lock_pending', disabled_meanwhile)
    for path in ('approve', 'reject'):
        r = bob_client.post(f'/api/v2/approvals/{approval_id}/{path}', json={'comment': 'x'})
        assert r.status_code == 403 and 'disabled' in r.get_json()['message'], r.data
        with app.app_context():
            User.query.filter_by(id=bob['id']).update({'active': True})
            db.session.commit()
    assert not held.acted(approval_id)


def test_restoring_an_account_as_enabled_does_not_bring_its_vote_back(app, auth_client, held):
    from services.backup import manifest
    from services.backup_service import BackupService
    approval_id, bob = held.two_approvers()
    password = 'Correct-Horse-Battery-9'
    with app.app_context():
        archive = BackupService().create_backup(password, include={n: n == 'users' for n in manifest.SECTIONS})
        User.query.filter_by(id=bob['id']).update({'active': False})
        db.session.commit()
        BackupService().restore_backup(archive, password, mode='merge')
        assert db.session.get(User, bob['id']).active is True
        vote = json.loads(db.session.get(ApprovalRequest, approval_id).approvals)[0]
    assert vote['void'] == 'account_disabled'


@pytest.mark.parametrize('kind', ['certificate', 'renewal'])  # names no certificate, names one
@pytest.mark.parametrize('since', ['enabled again', 'disabled', 'disabled before the upgrade'])
@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_restoring_the_request_does_not_bring_a_void_vote_back(app, auth_client, held, mode, since, kind):
    """The archive was made before the account was disabled: its votes carry no mark, and it enables the account."""
    from services.backup import manifest
    from services.backup_service import BackupService
    approval_id, bob = held.two_approvers(kind)
    _carol, client = held.user()
    held.change(min_approvers=3)
    with app.app_context():
        ApprovalRequest.query.filter_by(id=approval_id).update({'required_approvals': 3})
        db.session.commit()
    assert _approve(client, approval_id).get_json()['data']['status'] == 'pending'
    password = 'Correct-Horse-Battery-9'
    wanted = {'users', 'approval_requests', 'certificate_policies', 'certificates', 'certificate_authorities'}
    with app.app_context():
        archive = BackupService().create_backup(password, include={n: n in wanted for n in manifest.SECTIONS})
    if since == 'disabled before the upgrade':  # no mark was made then
        with app.app_context():
            User.query.filter_by(id=bob['id']).update({'active': False})
            db.session.commit()
    else:
        held.active(bob['id'], False)
    if since == 'enabled again':
        held.active(bob['id'], True)
    with app.app_context():
        BackupService().restore_backup(archive, password, mode=mode)
        assert db.session.get(User, bob['id']).active is True
        row = ApprovalRequest.query.filter_by(policy_id=held.policy_id).one()
        assert [v.get('void') for v in json.loads(row.approvals)] == ['account_disabled', None]
        approval_id = row.id
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'pending'


# --- for whom something is issued

@pytest.mark.parametrize('kind', KINDS)
def test_the_request_of_a_disabled_account_waits(auth_client, held, kind):
    held.change(min_approvers=1)
    alice, client = held.user()
    approval_id = held.ask(client, kind)
    held.active(alice['id'], False)
    r = _approve(auth_client, approval_id)
    assert r.status_code == 409 and 'disabled' in r.get_json()['message'], r.data
    row = _read(auth_client, approval_id)
    assert (row['status'], row['approvals']) == ('pending', []) and not held.acted(approval_id)
    held.active(alice['id'], True)
    assert _approve(auth_client, approval_id).get_json()['data']['status'] == 'approved'
    assert held.acted(approval_id)


def test_the_request_of_a_disabled_account_can_be_rejected(auth_client, held):
    alice, client = held.user()
    approval_id = held.ask(client)
    held.active(alice['id'], False)
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'left'})
    assert r.status_code == 200 and r.get_json()['data']['status'] == 'rejected', r.data

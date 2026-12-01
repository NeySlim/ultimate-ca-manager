"""A pending approval request is issued by the CA it was made for, or by none.

Deleting a CA closes the requests waiting on it; a request whose stored number now names
another CA (a number SQLite gave again before migration 183) is not issued by that CA."""
import json
import uuid

import pytest

from models import CA, AuthCertificate, Certificate, db
from models.policy import ApprovalRequest, CertificatePolicy
from services.policy_service import PolicyEvaluationService
from tests.test_approval_fail_closed import _operator_client

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')


def _json(client, method, url, payload=None):
    return getattr(client, method)(url, data=json.dumps(payload or {}), content_type='application/json')


@pytest.fixture
def policy(app):
    """A global approval policy scoped by a name no other test issues, dropped with its requests."""
    domain = f'{uuid.uuid4().hex[:10]}.approval-ca.test'
    with app.app_context():
        row = CertificatePolicy(name=f'names-its-ca-{domain}', policy_type='issuance', ca_id=None,
                                requires_approval=True, min_approvers=1, is_active=True, priority=100)
        row.set_rules({'san_restrictions': {'dns_pattern': f'*.{domain}'}})
        db.session.add(row)
        db.session.commit()
        pid = row.id
    yield pid, domain
    with app.app_context():
        for approval in ApprovalRequest.query.filter_by(policy_id=pid).all():
            db.session.delete(approval)
        db.session.delete(db.session.get(CertificatePolicy, pid))
        db.session.commit()


def _queue(app, pid, request_type, data):
    with app.app_context():
        approval = PolicyEvaluationService.create_approval_request(
            policy=db.session.get(CertificatePolicy, pid), request_data=data, requester_id=None,
            request_type=request_type)
        return approval.id


def _status(app, approval_id):
    with app.app_context():
        db.session.expire_all()
        approval = db.session.get(ApprovalRequest, approval_id)
        return approval.status, [v.get('comment') for v in approval.get_approvals()]


@pytest.mark.parametrize('route', ['unit', 'bulk'])
def test_deleting_a_ca_closes_the_requests_waiting_on_it(app, auth_client, create_ca, policy, route):
    pid, domain = policy
    gone, kept = create_ca(cn='Approval CA deleted'), create_ca(cn='Approval CA kept')
    waiting = {
        'certificate': _queue(app, pid, 'certificate', {'ca_id': gone['id'], 'cn': f'a.{domain}'}),
        'csr': _queue(app, pid, 'csr', {'csr_id': 987654, 'ca_id': gone['id'], 'cn': f'b.{domain}'}),
        'est_enroll': _queue(app, pid, 'est_enroll', {'protocol': 'est', 'ca_id': gone['id'],
                                                      'ca_refid': gone['refid'], 'cn': f'c.{domain}'}),
        'ca_revocation': _queue(app, pid, 'ca_revocation', {'target_ca_id': gone['id'], 'cn': 'x'}),
    }
    other = _queue(app, pid, 'certificate', {'ca_id': kept['id'], 'cn': f'd.{domain}'})

    if route == 'unit':
        assert auth_client.delete(f"/api/v2/cas/{gone['id']}").status_code == 204
    else:
        r = _json(auth_client, 'post', '/api/v2/cas/bulk/delete', {'ids': [gone['id']]})
        assert r.get_json()['data']['success'] == [gone['id']], r.get_json()

    for request_type, approval_id in waiting.items():
        assert _status(app, approval_id) == ('rejected', ['CA deleted']), request_type
    assert _status(app, other) == ('pending', [])
    r = _json(auth_client, 'post', f"/api/v2/approvals/{waiting['certificate']}/approve")
    assert r.status_code == 400, r.get_json()


def test_a_deletion_closes_a_request_by_the_ca_its_refid_names(app, auth_client, create_ca, policy):
    """A request whose number and refid name two CAs (ids remapped by a merging restore) is the
    refid's: deleting the CA holding its number leaves it, deleting the one its refid names closes it."""
    pid, domain = policy
    numbered, named = create_ca(cn='Approval CA by number'), create_ca(cn='Approval CA by refid')
    waiting = _queue(app, pid, 'certificate', {'ca_id': numbered['id'], 'ca_refid': named['refid'], 'cn': f'e.{domain}'})
    assert auth_client.delete(f"/api/v2/cas/{numbered['id']}").status_code == 204
    assert _status(app, waiting) == ('pending', [])
    assert auth_client.delete(f"/api/v2/cas/{named['id']}").status_code == 204
    assert _status(app, waiting) == ('rejected', ['CA deleted'])


def test_a_request_is_never_issued_by_another_ca_holding_its_number(app, auth_client, create_ca, create_user,
                                                                    policy):
    _pid, domain = policy
    asked, other = create_ca(cn='Approval CA asked'), create_ca(cn='Approval CA under the number')
    operator = _operator_client(app, create_user)
    cn = f'www.{domain}'
    r = _json(operator, 'post', '/api/v2/certificates',
              {'cn': cn, 'ca_id': asked['id'], 'san_dns': [cn], 'validity_days': 30})
    assert r.status_code == 200 and r.get_json()['data']['approval_required'], r.get_json()
    approval_id = r.get_json()['data']['approval_id']
    with app.app_context():
        approval = db.session.get(ApprovalRequest, approval_id)
        data = json.loads(approval.request_data)
        data['ca_id'] = other['id']
        approval.request_data = json.dumps(data)
        db.session.commit()

    r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve')
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        issued = Certificate.query.filter(Certificate.subject.contains(f'CN={cn}')).one()
        assert issued.caref == asked['refid'] != other['refid']


def test_a_request_whose_ca_is_gone_is_closed_at_the_vote(app, auth_client, create_ca, policy):
    pid, domain = policy
    other = create_ca(cn='Approval CA reusing a number')
    approval_id = _queue(app, pid, 'certificate', {'ca_id': other['id'], 'ca_refid': str(uuid.uuid4()),
                                                   'cn': f'e.{domain}'})
    r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve')
    assert r.status_code == 200 and r.get_json()['data'].get('request_closed'), r.get_json()
    assert _status(app, approval_id)[0] == 'rejected'
    with app.app_context():
        assert Certificate.query.filter(Certificate.subject.contains(f'CN=e.{domain}')).count() == 0


def test_an_est_request_whose_ca_is_gone_is_not_given_to_the_ca_holding_its_number(app, create_ca, policy):
    from services import protocol_approval
    pid, domain = policy
    other = create_ca(cn='EST CA reusing a number')
    approval_id = _queue(app, pid, 'est_enroll', {'protocol': 'est', 'ca_id': other['id'],
                                                  'ca_refid': str(uuid.uuid4()), 'cn': f'f.{domain}'})
    with app.app_context():
        approval = db.session.get(ApprovalRequest, approval_id)
        assert protocol_approval.target_gone(approval) == 'The EST CA no longer exists'


@pytest.fixture
def mtls_ca(app, create_ca):
    from models import SystemConfig
    ca = create_ca(cn='Approval names its enrolment CA')
    with app.app_context():
        row = SystemConfig.query.filter_by(key='mtls_trusted_ca_id').first()
        previous = row.value if row else None
        if not row:
            row = SystemConfig(key='mtls_trusted_ca_id')
            db.session.add(row)
        row.value = ca['refid']
        db.session.commit()
    yield ca
    with app.app_context():
        row = SystemConfig.query.filter_by(key='mtls_trusted_ca_id').first()
        if previous is None:
            if row:
                db.session.delete(row)
        else:
            row.value = previous
        db.session.commit()


def test_an_approved_revocation_disables_only_the_enrolment_of_its_certificate(app, auth_client, create_user,
                                                                               mtls_ca):
    from tests.test_approval_revoke_renew import _drop_policy, _enrol, _login, _policy
    pid = _policy(app, mtls_ca['id'], 'names-enrolment', ['revocation'])
    try:
        _client, owner = _login(app, create_user)
        _client, stranger = _login(app, create_user)
        operator, _ = _login(app, create_user)
        asked = _enrol(auth_client, owner['id'], 'revoked on approval')
        untouched = _enrol(auth_client, stranger['id'], 'another account')
        r = _json(operator, 'post', f"/api/v2/user-certificates/{asked['id']}/revoke", {'reason': 'superseded'})
        approval_id = r.get_json()['data']['approval_id']
        with app.app_context():
            approval = db.session.get(ApprovalRequest, approval_id)
            data = json.loads(approval.request_data)
            data['auth_certificate_id'] = untouched['id']
            approval.request_data = json.dumps(data)
            db.session.commit()
        r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve')
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            db.session.expire_all()
            assert db.session.get(Certificate, db.session.get(ApprovalRequest, approval_id).certificate_id).revoked
            assert db.session.get(AuthCertificate, untouched['id']).enabled
    finally:
        _drop_policy(app, pid)


def test_ca_lookup_of_a_stored_request(app, create_ca):
    from services.approval_gate import stored_ca
    ca = create_ca(cn='Stored request lookup CA')
    with app.app_context():
        assert stored_ca({'ca_id': ca['id']}).refid == ca['refid']
        assert stored_ca({'ca_id': str(ca['id'])}).refid == ca['refid']
        assert stored_ca({'ca_id': ca['refid']}).refid == ca['refid']
        assert stored_ca({'ca_id': 999999, 'ca_refid': ca['refid']}).refid == ca['refid']
        assert stored_ca({'ca_id': ca['id'], 'ca_refid': 'gone'}) is None
        assert stored_ca({'ca_id': True}) is None and stored_ca({}) is None
        assert isinstance(db.session.get(CA, ca['id']), CA)

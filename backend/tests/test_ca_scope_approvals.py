"""Approvals and the CA scope (#464).

An approver limited to CA1 neither sees nor decides a request of CA2 (404, as if absent), and is
refused (403) a request of a CA it reads but may not decide. The e-mail of a request of CA2 is
not sent to it. A request approved after its requester lost the CA is refused when it would run,
and the approver is told why (Q8).
"""
import json
import uuid

import pytest

from models import db
from models.ca_scope import CustomRoleCAScope
from models.policy import ApprovalRequest, CertificatePolicy
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')

APPROVER = ('read:approvals', 'write:approvals')


@pytest.fixture
def requests_of(app, scoped):  # noqa: F811
    """``make(ca, requester=None)``: a pending certificate request on ``ca``; removed after the test."""
    made = []

    def make(ca, requester=None, request_type='certificate'):
        with app.app_context():
            row = ApprovalRequest(request_type=request_type, status='pending', ca_id=ca, requester_id=requester,
                                  request_data=json.dumps({'ca_id': ca, 'cn': f'appr-{uuid.uuid4().hex[:6]}'}))
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id
    yield make
    with app.app_context():
        ApprovalRequest.query.filter(ApprovalRequest.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def test_an_approver_sees_the_requests_of_its_cas_only(scoped, requests_of):  # noqa: F811
    mine, other = requests_of(scoped.ca1), requests_of(scoped.ca2)
    client = scoped.client(scoped=APPROVER)
    listed = {r['id'] for r in client.get('/api/v2/approvals?status=all').get_json()['data']}
    assert mine in listed and other not in listed
    assert client.get(f'/api/v2/approvals/{other}').status_code == 404
    assert client.get(f'/api/v2/approvals/{mine}').status_code == 200
    stats = client.get('/api/v2/approvals/stats').get_json()['data']
    assert stats['total'] == len(listed)


def test_an_approver_decides_the_requests_of_its_cas_only(scoped, requests_of):  # noqa: F811
    other = requests_of(scoped.ca2)
    client = scoped.client(scoped=APPROVER)
    assert client.post(f'/api/v2/approvals/{other}/approve', json={}).status_code == 404
    assert client.post(f'/api/v2/approvals/{other}/reject', json={'comment': 'no'}).status_code == 404
    with scoped.app.app_context():
        row = db.session.get(ApprovalRequest, other)
        assert row.status == 'pending' and row.get_approvals() == []


def test_a_request_read_but_not_decided_is_refused_with_403(scoped, requests_of):  # noqa: F811
    other = requests_of(scoped.ca2)
    # Reads the approvals of both CAs, decides those of CA1 only
    client = scoped.client(scoped=('write:approvals',), permissions=('read:approvals',))
    assert client.get(f'/api/v2/approvals/{other}').get_json()['data']['decision_rights']['approve'] == 'not_in_scope'
    assert client.post(f'/api/v2/approvals/{other}/reject', json={'comment': 'no'}).status_code == 403


def test_a_reader_without_write_on_approvals_is_told_so_not_out_of_scope(scoped, requests_of):  # noqa: F811
    pending = requests_of(scoped.ca1)
    client = scoped.client(permissions=('read:approvals',), scoped=())
    rights = client.get(f'/api/v2/approvals/{pending}').get_json()['data']['decision_rights']
    assert rights == {'approve': 'no_permission', 'reject': 'no_permission'}


def test_the_notification_of_another_ca_does_not_reach_a_limited_approver(app, scoped):  # noqa: F811
    from services import policy_notifications
    user, _role = scoped.account(scoped=APPROVER)
    with app.app_context():
        from models import User
        email = db.session.get(User, user).email
        policy = CertificatePolicy(name=f'scope-b2-{uuid.uuid4().hex[:6]}', policy_type='issuance',
                                   requires_approval=True)
        db.session.add(policy)
        db.session.commit()
        try:
            assert email in policy_notifications.recipients(policy, [scoped.ca1])
            assert email not in policy_notifications.recipients(policy, [scoped.ca2])
            assert email not in policy_notifications.recipients(policy)
        finally:
            db.session.delete(policy)
            db.session.commit()


def test_a_request_whose_requester_lost_the_ca_is_refused_when_approved(app, scoped, requests_of):  # noqa: F811
    from api.v2.policies import REQUESTER_OUT_OF_SCOPE
    requester, role = scoped.account(scoped=('write:certificates', 'read:certificates'))
    pending = requests_of(scoped.ca1, requester=requester)
    with app.app_context():
        CustomRoleCAScope.query.filter_by(role_id=role).update({'ca_id': scoped.ca2})
        db.session.commit()
    client = scoped.client(scoped=APPROVER)
    r = client.post(f'/api/v2/approvals/{pending}/approve', json={})
    assert r.status_code == 200, r.data
    body = r.get_json()['data']
    assert body['certificate_issued'] is False and body['issue_error'] == REQUESTER_OUT_OF_SCOPE
    with app.app_context():
        assert db.session.get(ApprovalRequest, pending).status == 'rejected'


@pytest.mark.parametrize('request_type', ['ca_revocation', 'cross_revocation'])
def test_revoking_a_ca_is_for_approvers_of_every_ca_only(app, scoped, request_type):  # noqa: F811
    """Revoking a CA or a cross-certificate is global (study 3.6, class G): an approver limited to
    the parent CA neither reads, decides nor is told of the request its data names."""
    from services import policy_notifications
    from services.policy_service import PolicyEvaluationService
    user, _role = scoped.account(scoped=APPROVER)
    client = scoped.client(scoped=APPROVER)
    with app.app_context():
        from models import User
        email = db.session.get(User, user).email
        policy = CertificatePolicy(name=f'scope-g-{uuid.uuid4().hex[:6]}', policy_type='issuance',
                                   requires_approval=True)
        db.session.add(policy)
        db.session.commit()
        policy_id = policy.id
        approval = PolicyEvaluationService.create_approval_request(
            policy, {'target_ca_id': scoped.ca2, 'cross_certificate_id': 1, 'ca_id': scoped.ca1,
                     'cn': 'sub', 'reason': 'unspecified'}, None, request_type=request_type)
        pending, stored = approval.id, approval.ca_id
        named = [stored] if stored is not None else []
        told = policy_notifications.recipients(policy, named)
    try:
        assert stored is None
        assert email not in told
        listed = {r['id'] for r in client.get('/api/v2/approvals?status=all').get_json()['data']}
        assert pending not in listed
        assert client.get(f'/api/v2/approvals/{pending}').status_code == 404
        assert client.post(f'/api/v2/approvals/{pending}/approve', json={}).status_code == 404
    finally:
        with app.app_context():
            ApprovalRequest.query.filter_by(id=pending).delete()
            CertificatePolicy.query.filter_by(id=policy_id).delete()
            db.session.commit()

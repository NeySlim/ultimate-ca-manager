"""The time of each vote on an approval request ends in 'Z', as the request's own times: the
log of the request sorts and prints them in the browser's zone. A vote stored before, without
zone, is a UTC time and is sent as one."""
import json
from datetime import timedelta

import pytest

from models import db
from models.policy import ApprovalRequest, CertificatePolicy
from tests.api_contract import assert_contract
from tests.iso_dates import naive_times
from utils.datetime_utils import utc_now


@pytest.fixture
def request_id(app):
    with app.app_context():
        policy = CertificatePolicy(name='vote-times', policy_type='issuance', requires_approval=True,
                                   min_approvers=2, is_active=True, priority=100)
        db.session.add(policy)
        db.session.flush()
        req = ApprovalRequest(request_type='certificate', policy_id=policy.id, requester_id=1,
                              requester_comment='vote times', status='pending', required_approvals=2,
                              expires_at=utc_now() + timedelta(days=1))
        db.session.add(req)
        db.session.commit()
        ids = (req.id, policy.id)
    yield ids[0]
    with app.app_context():
        db.session.query(ApprovalRequest).filter_by(id=ids[0]).delete()
        db.session.query(CertificatePolicy).filter_by(id=ids[1]).delete()
        db.session.commit()


def _read(auth_client, rid):
    r = auth_client.get(f'/api/v2/approvals/{rid}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_a_vote_is_sent_with_its_zone(app, auth_client, request_id):
    with app.app_context():
        req = db.session.get(ApprovalRequest, request_id)
        req.add_approval(user_id=2, username='bob', action='approve', comment='ok')
        db.session.commit()
        stored = json.loads(req.approvals)[0]['timestamp']
    assert stored.endswith('Z')
    data = _read(auth_client, request_id)
    assert data['approvals'][0]['timestamp'] == stored
    assert naive_times(data) == []
    assert_contract('approvals_detail', data)
    listed = [x for x in auth_client.get('/api/v2/approvals').get_json()['data'] if x['id'] == request_id]
    assert naive_times(listed) == []


def test_a_vote_stored_without_zone_is_sent_as_utc(app, auth_client, request_id):
    with app.app_context():
        req = db.session.get(ApprovalRequest, request_id)
        req.approvals = json.dumps([{'user_id': 2, 'username': 'bob', 'action': 'approve', 'comment': None,
                                     'timestamp': '2026-11-08T10:00:00.123456'}])
        db.session.commit()
    assert _read(auth_client, request_id)['approvals'][0]['timestamp'] == '2026-11-08T10:00:00.123456Z'

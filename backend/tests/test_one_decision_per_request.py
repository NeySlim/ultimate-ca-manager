"""One decision per request, whatever another connection decides at the same moment: the SCEP queue,
the approval queue, the requests a direct action makes moot, the delivery of an approved one.

SQLite (WAL, one connection per thread) and PostgreSQL (UCM_TEST_APP_PG_URL) alike.
"""
import base64
import json
import threading

import pytest
from sqlalchemy import update

from models import SCEPRequest, db
from models.policy import ApprovalRequest
from tests.test_approval_on_sign_and_renew import _operator, _policy
from tests.test_decided_during_signature import (  # noqa: F401 (fixture)
    _during, _elsewhere, _queued, _set_ca, two_connections)
from tests.test_revocation_record_rule import _on_postgresql
from tests.test_unique_subject import _csr, _state

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


# --- SCEP: the queue's own decision ---------------------------------------------------------------

def _scep_pending(app, ca):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    request = _csr('scep-held.test', rsa.generate_private_key(65537, 2048))
    with app.app_context():
        row = SCEPRequest(transaction_id=f'decided-{ca["id"]}', ca_refid=ca['refid'], status='pending',
                          subject='CN=scep-held.test',
                          csr=base64.b64encode(request.public_bytes(serialization.Encoding.DER)).decode())
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.mark.parametrize('what', ['rejected', 'offline'])
def test_a_scep_request_decided_or_a_ca_withdrawn_meanwhile_issues_nothing(
        app, auth_client, create_ca, monkeypatch, two_connections, what):
    from utils import ct_client
    ca = create_ca(cn=f'SCEP {what} CA')
    request_id = _scep_pending(app, ca)
    act = (_set_ca(ca['id'], offline=True) if what == 'offline' else lambda: _elsewhere(
        update(SCEPRequest).where(SCEPRequest.id == request_id).values(status='rejected')))
    with two_connections():
        before = _state(app, ca)
        calls = _during(monkeypatch, ct_client, 'apply_ct_policy', act, static=False)
        refused = auth_client.post(f'/api/v2/scep/{request_id}/approve', json={})
        assert calls
        assert refused.status_code == 409, refused.get_json()
        assert _state(app, ca) == before
        with app.app_context():
            assert db.session.get(SCEPRequest, request_id).status == (
                'pending' if what == 'offline' else 'rejected')


def test_a_scep_rejection_does_not_undo_an_approval_committed_meanwhile(
        app, auth_client, create_ca, monkeypatch, two_connections):
    from api.v2 import scep
    request_id = _scep_pending(app, create_ca(cn='SCEP reject race CA'))
    with two_connections():
        _during(monkeypatch, scep, '_held_by_policy', lambda: _elsewhere(
            update(SCEPRequest).where(SCEPRequest.id == request_id).values(status='approved')), static=False)
        refused = auth_client.post(f'/api/v2/scep/{request_id}/reject', json={'reason': 'no'})
        assert refused.status_code == 409, refused.get_json()
        with app.app_context():
            assert db.session.get(SCEPRequest, request_id).status == 'approved'


def test_two_scep_approvals_at_once_keep_one_certificate(app, auth_client, create_ca, monkeypatch, two_connections):
    """The second one goes through while the first signs: the first reads that it is decided, and keeps nothing."""
    from utils import ct_client
    ca = create_ca(cn='SCEP twice CA')
    request_id = _scep_pending(app, ca)
    real, answers, racer = ct_client.apply_ct_policy, [], []

    def approve():
        answers.append(auth_client.post(f'/api/v2/scep/{request_id}/approve', json={}).status_code)

    def signing(certificate, *args, **kwargs):
        if not racer:
            racer.append(threading.Thread(target=approve))
            racer[0].start()
            racer[0].join(60)
        return real(certificate, *args, **kwargs)
    monkeypatch.setattr(ct_client, 'apply_ct_policy', signing)
    with two_connections():
        before = _state(app, ca)[0]
        approve()
        assert _state(app, ca)[0] - before == 1 and answers == [200, 409], answers


def test_a_scep_request_decided_while_it_is_signed_reaches_no_ct_log(app, auth_client, create_ca, monkeypatch, two_connections):
    from services.scep import scep_service
    from utils import ct_client
    ca = create_ca(cn='SCEP CT CA')
    request_id = _scep_pending(app, ca)
    submitted, real = [], ct_client.apply_ct_policy
    monkeypatch.setattr(ct_client, 'apply_ct_policy', lambda *a, **k: submitted.append(1) or real(*a, **k))
    with two_connections():
        before = _state(app, ca)
        decided = _during(monkeypatch, scep_service, 'refuse_taken_subject', lambda: _elsewhere(
            update(SCEPRequest).where(SCEPRequest.id == request_id).values(status='rejected')), static=False)
        refused = auth_client.post(f'/api/v2/scep/{request_id}/approve', json={})
        assert decided and refused.status_code == 409, refused.get_json()
        assert submitted == [] and _state(app, ca) == before


# --- The approval queue: one decision per request -------------------------------------------------

@pytest.mark.parametrize('kind', ['certificate', 'csr'])
@pytest.mark.parametrize('first, second', [('approve', 'reject'), ('reject', 'approve')])
def test_two_opposite_decisions_at_once_leave_one(
        app, auth_client, create_ca, create_user, monkeypatch, two_connections, first, second, kind):
    """The second one is sent while the first has read the request and written nothing yet."""
    from api.v2 import policies
    ca = create_ca(cn=f'Race {first} {kind} CA')
    _policy(app, ca['id'], f'race-{first}-{kind}')
    approval_id = _queued(app, _operator(app, create_user), ca, kind)
    other, answers, racer = auth_client, {}, []

    def decide(name):
        answers[name] = other.post(f'/api/v2/approvals/{approval_id}/{name}',
                                   json={'comment': name}).status_code
    real = policies.lock_pending

    def race(model, request_id):
        row = real(model, request_id)
        if not racer:
            racer.append(threading.Thread(target=decide, args=(second,)))
            racer[0].start()
            racer[0].join(2)  # done before the first one writes, unless the first holds the request
        return row
    monkeypatch.setattr(policies, 'lock_pending', race)
    with two_connections():
        before = _state(app, ca)[0]
        decide(first)
        racer[0].join(60)
        with app.app_context():
            status = db.session.get(ApprovalRequest, approval_id).status
        assert answers == {first: 200, second: 400}
        assert status == {'approve': 'approved', 'reject': 'rejected'}[first]
        assert _state(app, ca)[0] - before == (1 if first == 'approve' else 0)


def test_a_rejection_committed_before_the_approval_holds_the_request_wins(
        app, auth_client, create_ca, create_user, monkeypatch, two_connections):
    """The directory is asked before the row is held: what was decided meanwhile is read under the lock."""
    from api.v2 import policies
    ca = create_ca(cn='Race before the lock CA')
    _policy(app, ca['id'], 'race-before-the-lock')
    approval_id = _queued(app, _operator(app, create_user), ca, 'certificate')
    real, answers = policies._issued_by_this_vote, []

    def asked(user, request_id):
        row = real(user, request_id)
        racer = threading.Thread(target=lambda: answers.append(auth_client.post(
            f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'no'}).status_code))
        racer.start()
        racer.join(60)
        return row
    monkeypatch.setattr(policies, '_issued_by_this_vote', asked)
    with two_connections():
        before = _state(app, ca)[0]
        refused = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'yes'})
        assert answers == [200] and refused.status_code == 400, refused.get_json()
        with app.app_context():
            assert db.session.get(ApprovalRequest, approval_id).status == 'rejected'
        assert _state(app, ca)[0] == before


def _approval(app, **values):
    with app.app_context():
        row = ApprovalRequest(request_type='csr', required_approvals=1, **values)
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.fixture
def approval_rows(app):
    """The requests a test adds by hand go with it."""
    made = []
    yield lambda **values: made.append(_approval(app, **values)) or made[-1]
    with app.app_context():
        db.session.rollback()
        ApprovalRequest.query.filter(ApprovalRequest.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def test_a_moot_request_decided_meanwhile_keeps_its_decision(app, approval_rows, monkeypatch, two_connections):
    if _on_postgresql(app):
        pytest.skip('PostgreSQL holds the pending rows locked: the decision waits')
    from services import approval_gate
    request_id = approval_rows(status='pending', request_data=json.dumps({'csr_id': 987654}))
    with two_connections(), app.app_context():
        _during(monkeypatch, approval_gate, '_named_target', lambda: _elsewhere(
            update(ApprovalRequest).where(ApprovalRequest.id == request_id).values(status='rejected')),
            static=False)
        assert approval_gate.resolve_moot_requests(
            'csr', 'csr_id', 987654, outcome='approved', username='direct', reason='Signed directly') == []
        db.session.expire_all()
        assert db.session.get(ApprovalRequest, request_id).status == 'rejected'


def test_two_retries_of_a_client_claim_one_delivery(app, approval_rows, monkeypatch, two_connections):
    from services import protocol_approval
    request_id = approval_rows(status='approved', request_data='{}')
    claims, racer = {}, []

    def claim(name):
        with app.app_context():
            claims[name] = protocol_approval.claim_delivery(db.session.get(ApprovalRequest, request_id))
    real = protocol_approval.mark_delivered

    def race(approval):
        if not racer:
            racer.append(threading.Thread(target=claim, args=('second',)))
            racer[0].start()
            racer[0].join(2)
        real(approval)
    monkeypatch.setattr(protocol_approval, 'mark_delivered', race)
    with two_connections():
        claim('first')
        racer[0].join(60)
    assert claims == {'first': True, 'second': False}


@pytest.mark.parametrize('where', ['protocol', 'read-route'])
def test_an_expiry_does_not_undo_an_approval_committed_meanwhile(
        app, auth_client, approval_rows, monkeypatch, two_connections, where):
    from datetime import timedelta
    from api.v2 import policies
    from services import approval_gate, protocol_approval
    from utils.datetime_utils import utc_now
    request_id = approval_rows(status='pending', request_data='{}', expires_at=utc_now() - timedelta(hours=1))

    def approved():
        _elsewhere(update(ApprovalRequest).where(ApprovalRequest.id == request_id).values(status='approved'))
    with two_connections():
        if where == 'protocol':
            calls = _during(monkeypatch, approval_gate, 'approval_is_expired', approved, static=False)
            with app.app_context():
                assert protocol_approval.expire_if_stale(db.session.get(ApprovalRequest, request_id)) is False
        else:
            calls = _during(monkeypatch, policies, '_approval_is_expired', approved, static=False)
            shown = auth_client.get(f'/api/v2/approvals/{request_id}')
            assert shown.get_json()['data']['status'] == 'approved'
        assert calls
        with app.app_context():
            assert db.session.get(ApprovalRequest, request_id).status == 'approved'

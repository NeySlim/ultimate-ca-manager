"""An approver is told which names of an ACME request no challenge proved, and only those."""
import uuid

import pytest

from models import db
from models.acme_models import AcmeLocalDomain
from models.policy import ApprovalRequest, CertificatePolicy
from tests.acme_proof_support import proven_authorization
from tests.protocol_approval_support import approval_policy
from tests.test_acme_auto_approval_withdrawn import _finalize, _new_order
from tests.test_acme_server_rfc_conformance import _new_account

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def ca(create_ca):
    return create_ca(cn=f'Unproven {uuid.uuid4().hex[:8]}')


@pytest.fixture
def account(app):
    return _new_account(app)


@pytest.fixture
def auto_approved(app, ca):
    name = f'auto-{uuid.uuid4().hex[:8]}.example.test'
    with app.app_context():
        db.session.add(AcmeLocalDomain(domain=name, issuing_ca_id=ca['id'], auto_approve=True))
        db.session.commit()
    yield name
    with app.app_context():
        AcmeLocalDomain.query.filter_by(domain=name).delete()
        db.session.commit()


def _held(app, client, auth_client, account, policy_id, *names):
    """``request_summary`` of the request holding an order for *names*, as an approver reads it."""
    order = _new_order(client, account, *names)
    assert _finalize(client, account, order, *names).get_json()['status'] == 'processing'
    with app.app_context():
        request_id = ApprovalRequest.query.filter_by(policy_id=policy_id).order_by(ApprovalRequest.id.desc()).first().id
    return auth_client.get(f'/api/v2/approvals/{request_id}').get_json()['data']['request_summary']


def _prove(app, account, name):
    with app.app_context():
        proven_authorization(account['account_id'], {'type': 'dns', 'value': name})
        db.session.commit()


def test_the_auto_approved_names_are_told(app, client, auth_client, account, ca, auto_approved):
    proven = f'proven-{uuid.uuid4().hex[:8]}.example.test'
    _prove(app, account, proven)
    with approval_policy(app, ca['id'], f'unproven {auto_approved}') as policy_id:
        summary = _held(app, client, auth_client, account, policy_id, auto_approved, f'*.{auto_approved}', proven)
    assert sorted(summary['unproven_names']) == sorted([f'DNS:{auto_approved}', f'DNS:*.{auto_approved}'])
    assert set(summary['unproven_names']) <= set(summary['names'])


def test_nothing_is_told_of_a_proven_name(app, client, auth_client, account, ca, auto_approved):
    """Its domain is auto-approved too: the challenge was answered all the same."""
    _prove(app, account, auto_approved)
    with approval_policy(app, ca['id'], f'proven {auto_approved}') as policy_id:
        assert _held(app, client, auth_client, account, policy_id, auto_approved)['unproven_names'] == []


@pytest.mark.parametrize('proven', [False, True])
def test_the_approvers_are_told_by_email(app, client, auth_client, account, ca, auto_approved, proven, monkeypatch):
    from services import policy_notifications
    sent = []
    monkeypatch.setattr(policy_notifications, '_dispatch', lambda policy_id, kind, _ref, details: sent.append(
        policy_notifications._render(db.session.get(CertificatePolicy, policy_id), kind, details)[1]))
    if proven:
        _prove(app, account, auto_approved)
    with approval_policy(app, ca['id'], f'mail {auto_approved}') as policy_id:
        with app.app_context():
            db.session.get(CertificatePolicy, policy_id).notify_on_violation = True
            db.session.commit()
        _held(app, client, auth_client, account, policy_id, auto_approved)
    (body,) = sent
    assert (f'not proven that it controls {auto_approved}' in body) is not proven

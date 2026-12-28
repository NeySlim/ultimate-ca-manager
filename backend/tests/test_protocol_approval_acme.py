"""ACME orders held by a policy requiring approval (RFC 8555 §7.1.6, §7.4).

Finalize leaves the order ``processing`` with a Retry-After; the approval
makes it ``valid`` with its certificate, a rejection or an expiry
``invalid`` with an ``unauthorized`` error (§6.7).
"""
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from models import CA, Certificate, db
from models.acme_models import AcmeAccount, AcmeLocalDomain, AcmeOrder
from models.crl import CRLMetadata
from models.policy import ApprovalRequest
from models.revoked_serial import RevokedSerial
from tests.protocol_approval_support import approval_policy, approve, expire, reject, requests_of
from tests.test_acme_server_rfc_conformance import _b64u, _csr_pem, _new_account, _ready_order, _signed


# Accounts _held made: their orders, and the certificates of the CA, go with the CA
_ACCOUNTS = []


@pytest.fixture
def acme_ca(app, create_ca, monkeypatch):
    """A CA serving one ACME domain, with CAA checks off; removed afterwards
    with the accounts, orders and certificates made on it."""
    import utils.caa_checker as caa
    monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (True, 'test'))
    ca = create_ca(cn=f'ACME approval CA {uuid.uuid4().hex[:6]}')
    domain = f'held-{uuid.uuid4().hex[:8]}.example'
    with app.app_context():
        db.session.add(AcmeLocalDomain(domain=domain, issuing_ca_id=ca['id']))
        db.session.commit()
    yield ca['id'], domain
    with app.app_context():
        db.session.rollback()
        AcmeLocalDomain.query.filter_by(domain=domain).delete()
        for account_id in _ACCOUNTS:
            account = AcmeAccount.query.filter_by(account_id=account_id).first()
            if account is not None:
                db.session.delete(account)
        _ACCOUNTS.clear()
        db.session.flush()
        refid = db.session.get(CA, ca['id']).refid
        # A decided request outlives its policy, deleted by a test: approval_policy no longer finds it
        issued = db.session.query(Certificate.id).filter_by(caref=refid)
        ApprovalRequest.query.filter(ApprovalRequest.certificate_id.in_(issued)).delete(synchronize_session=False)
        Certificate.query.filter_by(caref=refid).delete(synchronize_session=False)
        # What a revocation leaves, whose foreign keys PostgreSQL enforces
        CRLMetadata.query.filter_by(ca_id=ca['id']).delete(synchronize_session=False)
        RevokedSerial.query.filter_by(caref=refid).delete(synchronize_session=False)
        CA.query.filter_by(id=ca['id']).delete(synchronize_session=False)
        db.session.commit()


def _finalize(client, account, order_id, domain):
    key = rsa.generate_private_key(65537, 2048)
    csr_der = x509.load_pem_x509_csr(_csr_pem(key, cn=domain, dns=[domain]).encode()).public_bytes(
        serialization.Encoding.DER)
    return _signed(client, account, f'/acme/order/{order_id}/finalize', {'csr': _b64u(csr_der)})


def _read(client, account, order_id):
    return _signed(client, account, f'/acme/order/{order_id}', None)


def _held(app, client, acme_ca):
    ca_id, domain = acme_ca
    account = _new_account(app)
    _ACCOUNTS.append(account['account_id'])
    order_id = _ready_order(app, account, [{'type': 'dns', 'value': domain}])
    r = _finalize(client, account, order_id, domain)
    return account, order_id, r


def test_without_policy_finalize_issues_at_once(app, client, acme_ca):
    _account, order_id, r = _held(app, client, acme_ca)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['status'] == 'valid'
    assert 'certificate' in r.get_json()


def test_finalize_leaves_the_order_processing(app, client, acme_ca):
    with approval_policy(app, acme_ca[0], 'acme-held-processing') as pid:
        account, order_id, r = _held(app, client, acme_ca)
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['status'] == 'processing'
        assert 'certificate' not in r.get_json()
        assert int(r.headers['Retry-After']) > 0
        (approval_id, status, data, _cert), = requests_of(app, pid, 'acme_order')
        assert status == 'pending'
        assert data['order_id'] == order_id and data['protocol'] == 'acme'
        assert 'BEGIN CERTIFICATE REQUEST' in data['csr']

        read = _read(client, account, order_id)
        assert read.status_code == 200
        assert read.get_json()['status'] == 'processing'
        assert int(read.headers['Retry-After']) > 0

        # §7.4: an order that is not ready cannot be finalized again
        again = _finalize(client, account, order_id, acme_ca[1])
        assert again.status_code == 403
        assert again.get_json()['type'] == 'urn:ietf:params:acme:error:orderNotReady'
        assert len(requests_of(app, pid, 'acme_order')) == 1


def test_approval_makes_the_order_valid(app, client, auth_client, acme_ca):
    with approval_policy(app, acme_ca[0], 'acme-held-approve') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        body = approve(auth_client, approval_id)

        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'valid'
        assert read['certificate'].endswith(f'/acme/cert/{order_id}')
        download = _signed(client, account, f'/acme/cert/{order_id}', None)
        assert download.status_code == 200
        assert b'BEGIN CERTIFICATE' in download.data
        with app.app_context():
            order = AcmeOrder.query.filter_by(order_id=order_id).first()
            cert = db.session.get(Certificate, order.certificate_id)
            assert cert.source == 'acme'
            assert cert.caref == db.session.get(CA, acme_ca[0]).refid
            assert body['certificate']['id'] == cert.id
        (_id, status, _data, cert_id), = requests_of(app, pid, 'acme_order')
        assert status == 'approved' and cert_id == order.certificate_id


def test_rejection_makes_the_order_invalid(app, client, auth_client, acme_ca):
    with approval_policy(app, acme_ca[0], 'acme-held-reject') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        reject(auth_client, approval_id, 'unknown host')

        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:unauthorized'
        # The approver's comment stays on the server side
        assert read['error']['detail'] == 'Rejected by an approver'
        assert 'unknown host' not in str(read)


def test_expiry_makes_the_order_invalid(app, client, acme_ca):
    with approval_policy(app, acme_ca[0], 'acme-held-expire') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        expire(app, approval_id)

        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:unauthorized'
        assert read['error']['detail'] == 'Approval request expired'


def test_an_expiry_not_yet_swept_is_seen_by_the_client(app, client, acme_ca):
    from datetime import timedelta
    from models.policy import ApprovalRequest
    from utils.datetime_utils import utc_now
    with approval_policy(app, acme_ca[0], 'acme-held-lazy-expire') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        with app.app_context():
            db.session.get(ApprovalRequest, approval_id).expires_at = utc_now() - timedelta(minutes=1)
            db.session.commit()
        assert _read(client, account, order_id).get_json()['status'] == 'invalid'
        assert requests_of(app, pid, 'acme_order')[0][1] == 'expired'


def test_unreadable_policies_refuse_the_finalize(app, client, acme_ca, monkeypatch):
    from services.policy_service import PolicyEvaluationService

    def broken(*a, **k):
        raise RuntimeError('policy table unreadable')
    monkeypatch.setattr(PolicyEvaluationService, 'check_approval_required', broken)
    account, order_id, r = _held(app, client, acme_ca)
    assert r.status_code == 500
    assert r.get_json()['type'] == 'urn:ietf:params:acme:error:serverInternal'
    # RFC 8555 §7.1.6: an error once processing leaves the order invalid
    read = _read(client, account, order_id).get_json()
    assert read['status'] == 'invalid'
    assert read['error']['type'] == 'urn:ietf:params:acme:error:serverInternal'


def _order_certificate(app, order_id):
    import base64
    with app.app_context():
        order = AcmeOrder.query.filter_by(order_id=order_id).first()
        row = db.session.get(Certificate, order.certificate_id)
        return x509.load_pem_x509_certificate(base64.b64decode(row.crt))


def test_approved_order_matches_a_direct_issuance(app, client, auth_client, acme_ca):
    from tests.protocol_approval_support import profile_of
    _account, direct_id, r = _held(app, client, acme_ca)
    assert r.get_json()['status'] == 'valid'
    with approval_policy(app, acme_ca[0], 'acme-held-compare') as pid:
        _account, held_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        approve(auth_client, approval_id)
    assert profile_of(_order_certificate(app, held_id)) == profile_of(_order_certificate(app, direct_id))


def test_a_refusal_at_approval_closes_the_request(app, client, auth_client, acme_ca, monkeypatch):
    import utils.caa_checker as caa
    with approval_policy(app, acme_ca[0], 'acme-held-caa-refused') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (False, 'issuance forbidden'))
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['message'] == 'Request closed'
        assert r.get_json()['data']['certificate_issued'] is False

        (_id, status, _data, cert_id), = requests_of(app, pid, 'acme_order')
        assert status == 'rejected' and cert_id is None
        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:caa'
        assert 'issuance forbidden' in read['error']['detail']


def test_a_bad_csr_at_approval_closes_the_request(app, client, auth_client, acme_ca, monkeypatch):
    from services.acme.mixins.issuance import IssuanceMixin

    def refuse(self, order, csr_pem, ca_refid):
        self._last_signing_exception = ValueError('key too weak')
        return False, None, 'key too weak'
    with approval_policy(app, acme_ca[0], 'acme-held-badcsr') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        monkeypatch.setattr(IssuanceMixin, '_sign_certificate_with_ca', refuse)
        monkeypatch.setattr(IssuanceMixin, '_is_request_failure', lambda self, e: True)
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['message'] == 'Request closed'
        assert requests_of(app, pid, 'acme_order')[0][1] == 'rejected'
        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:badCSR'


def test_a_refused_signing_at_approval_closes_the_request_under_an_eab(
        app, client, auth_client, acme_ca, monkeypatch):
    """An EAB-bound account (no limit) keeps the approval's transaction whole: the refusal
    rolls the vote back with the quota reservation, the request closes, the order is invalid."""
    from models.acme_models import AcmeEabCredential, AcmeEabIssuance
    from services.acme.mixins.issuance import IssuanceMixin

    def refuse(self, order, csr_pem, ca_refid):
        self._last_signing_exception = ValueError('key too weak')
        return False, None, 'key too weak'
    kid = f'eab-held-{uuid.uuid4().hex}'
    try:
        with approval_policy(app, acme_ca[0], 'acme-held-eab') as pid:
            account, order_id, _r = _held(app, client, acme_ca)
            with app.app_context():
                db.session.add(AcmeEabCredential(kid=kid, hmac_key_b64='c2VjcmV0', status='used',
                                                 used_by_account_id=account['account_id']))
                db.session.commit()
            (approval_id, *_), = requests_of(app, pid, 'acme_order')
            monkeypatch.setattr(IssuanceMixin, '_sign_certificate_with_ca', refuse)
            monkeypatch.setattr(IssuanceMixin, '_is_request_failure', lambda self, e: True)
            r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
            assert r.status_code == 200, r.get_json()
            assert r.get_json()['message'] == 'Request closed'
            assert requests_of(app, pid, 'acme_order')[0][1] == 'rejected'
            assert _read(client, account, order_id).get_json()['status'] == 'invalid'
            with app.app_context():
                assert AcmeEabIssuance.query.filter_by(eab_kid=kid).count() == 0
    finally:
        with app.app_context():
            db.session.rollback()
            AcmeEabIssuance.query.filter_by(eab_kid=kid).delete()
            AcmeEabCredential.query.filter_by(kid=kid).delete()
            db.session.commit()


def test_a_caa_dns_error_at_approval_closes_the_request(app, client, auth_client, acme_ca, monkeypatch):
    import utils.caa_checker as caa
    with approval_policy(app, acme_ca[0], 'acme-held-caa-dns') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        # What check_caa_for_domains returns on a lookup failure under acme_caa_enforce
        monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (
            False, 'CAA check failed for x: CAA DNS lookup failed (DNS error) for x'))
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.get_json()['message'] == 'Request closed', r.get_json()
        assert requests_of(app, pid, 'acme_order')[0][1] == 'rejected'
        # A server-side failure, as on finalize: invalid, its cause kept from the client
        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:serverInternal'
        assert 'DNS' not in read['error']['detail']


def test_a_profile_withdrawn_while_held_closes_the_request(app, client, auth_client, acme_ca):
    with approval_policy(app, acme_ca[0], 'acme-held-profile-gone') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        with app.app_context():
            AcmeOrder.query.filter_by(order_id=order_id).first().profile = 'withdrawn-profile'
            db.session.commit()
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['message'] == 'Request closed'
        assert r.get_json()['data']['certificate_issued'] is False
        (_id, status, _data, cert_id), = requests_of(app, pid, 'acme_order')
        assert status == 'rejected' and cert_id is None
        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:invalidProfile'


def test_a_key_material_refusal_reaches_nobody_raw(app, client, auth_client, acme_ca, monkeypatch):
    from services.acme.mixins.issuance import IssuanceMixin
    from models.policy import ApprovalRequest
    generic = 'Certificate issuance failed. Check server logs.'

    def refuse(self, order, csr_pem, ca_refid):
        self._last_signing_exception = ValueError('KEY_ENCRYPTION_KEY rejected for /secret/path')
        return False, None, 'KEY_ENCRYPTION_KEY rejected for /secret/path'
    with approval_policy(app, acme_ca[0], 'acme-held-kek') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        monkeypatch.setattr(IssuanceMixin, '_sign_certificate_with_ca', refuse)
        monkeypatch.setattr(IssuanceMixin, '_is_request_failure', lambda self, e: True)
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['data']['issue_error'] == generic
        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['detail'] == generic
        with app.app_context():
            row = db.session.get(ApprovalRequest, approval_id)
            assert [v.get('comment') for v in row.get_approvals()] == [generic]
            assert 'KEY_ENCRYPTION_KEY' not in (row.request_data or '')


def test_finalize_and_approval_agree_on_a_transient_caa_failure(app, client, auth_client, acme_ca,
                                                                monkeypatch):
    """One judge of a transient CAA failure: a message it calls transient is
    a server failure, the order invalid, on both the direct finalize and the approval."""
    import utils.caa_checker as caa
    message = 'CAA check failed for x: resolver timed out'
    monkeypatch.setattr(caa, 'is_transient_caa_failure', lambda text: message in str(text or ''))
    with approval_policy(app, acme_ca[0], 'acme-held-caa-judge') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (False, message))
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.get_json()['message'] == 'Request closed', r.get_json()
        assert requests_of(app, pid, 'acme_order')[0][1] == 'rejected'
        held = _read(client, account, order_id).get_json()
    direct_account, direct_id, direct = _held(app, client, acme_ca)
    assert direct.status_code == 500
    assert direct.get_json()['type'] == 'urn:ietf:params:acme:error:serverInternal'
    read = _read(client, direct_account, direct_id).get_json()
    assert read['status'] == held['status'] == 'invalid'
    assert read['error'] == held['error']
    assert read['error']['type'] == 'urn:ietf:params:acme:error:serverInternal'


def test_an_approved_order_does_not_hold_its_policy(app, client, auth_client, acme_ca):
    """ACME issues when the request is approved and the order keeps its own
    state: nothing is owed through the approval row, so the policy can go."""
    with approval_policy(app, acme_ca[0], 'acme-held-delete') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        approve(auth_client, approval_id)
        assert _read(client, account, order_id).get_json()['status'] == 'valid'
        r = auth_client.delete(f'/api/v2/policies/{pid}')
        assert r.status_code == 200, r.get_json()


SERVER = 'urn:ietf:params:acme:error:serverInternal'


def test_a_taken_subject_naming_a_caa_label_at_approval_is_a_bad_csr(app, client, auth_client, acme_ca,
                                                                    monkeypatch):
    """Only the CAA check's own refusal is a caa error, never a message that names a `caa` label."""
    from services.acme.mixins.issuance import IssuanceMixin
    from services.cert.unique_subject import SubjectTaken

    def taken(self, order, csr_pem, ca_refid):
        self._last_signing_exception = SubjectTaken('CN=caa.taken.example', 7)
        return False, None, f'Certificate signing failed: {self._last_signing_exception}'
    with approval_policy(app, acme_ca[0], 'acme-held-caa-label') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        monkeypatch.setattr(IssuanceMixin, '_sign_certificate_with_ca', taken)
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.get_json()['message'] == 'Request closed', r.get_json()
        read = _read(client, account, order_id).get_json()
        assert read['status'] == 'invalid'
        assert read['error']['type'] == 'urn:ietf:params:acme:error:badCSR'


@pytest.mark.parametrize('state', ['offline', 'revoked'])
def test_a_held_order_whose_ca_can_no_longer_sign_is_a_server_error(app, client, auth_client, acme_ca, state):
    """The CA retained when the order was held went offline (keeping its key) or was revoked:
    the server's failure (RFC 8555 §7.1.6), the order invalid, never reopened as badCSR."""
    ca_id = acme_ca[0]
    with approval_policy(app, ca_id, f'acme-held-ca-{state}') as pid:
        account, order_id, _r = _held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        with app.app_context():
            ca = db.session.get(CA, ca_id)
            setattr(ca, state, True)
            db.session.commit()
            assert ca.has_private_key
        try:
            r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
            assert r.get_json()['message'] == 'Request closed', r.get_json()
            assert r.get_json()['data']['certificate_issued'] is False
            assert requests_of(app, pid, 'acme_order')[0][1] == 'rejected'
            read = _read(client, account, order_id).get_json()
            assert read['status'] == 'invalid'
            assert read['error'] == {'type': SERVER,
                                     'detail': 'Certificate signing failed on the server; retry later'}
        finally:
            with app.app_context():
                setattr(db.session.get(CA, ca_id), state, False)
                db.session.commit()

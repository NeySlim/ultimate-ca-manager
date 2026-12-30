"""A key revoked as compromised is certified again by nothing UCM signs or requests (RFC 5280 §5.3.1): web,
bulk, approval, renewal, CA, cross-certificate, EST, SCEP, ACME, WSTEP, Microsoft CA and ACME proxy."""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import asn1crypto.core
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import AttributeOID, NameOID
from sqlalchemy import event

from models import CA, Certificate, RevokedSerial, SCEPRequest, db
from models.ca_cross_certificate import CACrossCertificate
from models.compromised_key import CompromisedKeyRecord
from services.acme import compromised_keys
from services.acme.compromised_keys import COMPROMISED_CSR, COMPROMISED_KEY, COMPROMISED_RENEWAL, PROBLEM_TYPE, CompromisedKey
from tests.fixtures.cross_pki import make_cert, pem
from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
from tests.test_est_rfc7030 import _basic_auth, _post_csr, est_config  # noqa: F401
from tests.test_wstep_renew import RENEW_URL, _build_signed_rst, _issue_test_cert, wstep_renew_config  # noqa: F401
from utils.spki_digest import public_key_sha256

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _csr(key, cn, *names):
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names or (cn,)]), critical=False)
            .sign(key, hashes.SHA256()))


def _pem(csr):
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def _der(csr):
    return csr.public_bytes(serialization.Encoding.DER)


def _upload(auth_client, csr):
    r = auth_client.post('/api/v2/csrs/upload', json={'pem': _pem(csr)})
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()['data']['id']


def _sign(client, csr_id, ca_id, **fields):
    return client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'validity_days': 30, **fields})


def _issue(auth_client, ca_id, key, cn):
    csr_id = _upload(auth_client, _csr(key, cn))
    r = _sign(auth_client, csr_id, ca_id)
    assert r.status_code == 200, r.get_json()
    return csr_id


def _revoke(auth_client, cert_id, reason='keyCompromise'):
    r = auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': reason})
    assert r.status_code == 200, r.get_json()


def _name(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:8]}.example.test'


@pytest.fixture(scope='module')
def ca(create_ca):
    return create_ca(cn=f'Compromised key CA {uuid.uuid4().hex[:6]}')


@pytest.fixture(scope='module')
def burnt(auth_client, ca):
    """(key, certificate id, name) of a certificate revoked for keyCompromise."""
    key, cn = ec.generate_private_key(ec.SECP256R1()), _name('burnt')
    cert_id = _issue(auth_client, ca['id'], key, cn)
    _revoke(auth_client, cert_id)
    return key, cert_id, cn


# ---- the web ---------------------------------------------------------------------------------------

@pytest.mark.parametrize('fields', [{}, {'cert_type': 'intermediate_ca', 'validity_days': 30}])
def test_a_csr_is_refused(app, auth_client, ca, burnt, fields):
    key = burnt[0]
    csr_id = _upload(auth_client, _csr(key, _name('again')))
    r = _sign(auth_client, csr_id, ca['id'], **fields)
    body = r.get_json()
    assert r.status_code == 400 and body['type'] == PROBLEM_TYPE, body
    assert body['message'] == COMPROMISED_CSR
    with app.app_context():
        assert db.session.get(Certificate, csr_id).crt is None


def test_the_bulk_signature_refuses_that_request_only(auth_client, ca, burnt):
    key = burnt[0]
    bad = _upload(auth_client, _csr(key, _name('bulk')))
    good = _upload(auth_client, _csr(ec.generate_private_key(ec.SECP256R1()), _name('bulk-good')))
    r = auth_client.post('/api/v2/csrs/bulk/sign', json={'ids': [bad, good], 'ca_id': ca['id'], 'validity_days': 30})
    data = r.get_json()['data']
    assert data['success'] == [good], data
    assert [f['id'] for f in data['failed']] == [bad]
    assert data['failed'][0]['error'] == COMPROMISED_CSR


@pytest.mark.parametrize('reason, refused', [
    ('keyCompromise', True), ('cACompromise', False), ('superseded', False), ('certificateHold', False)])
def test_a_certificate_on_a_compromised_key_is_revoked_not_renewed(app, auth_client, create_cert, ca, reason, refused):
    """The twin of the revoked certificate is still valid: only the key they share is compromised."""
    from services.cert.renewal import RenewalError, renew_certificate_in_place
    held = create_cert(cn=_name('held'), ca_id=ca['id'], key_type='EC', key_size=256)['id']
    with app.app_context():
        from utils.key_codec import load_pem_bytes
        key = serialization.load_pem_private_key(load_pem_bytes(db.session.get(Certificate, held).prv), None)
        before = db.session.get(Certificate, held).serial_number
    _revoke(auth_client, _issue(auth_client, ca['id'], key, _name('twin')), reason)
    with app.app_context():
        if refused:
            with pytest.raises(RenewalError, match='compromised'):
                renew_certificate_in_place(db.session.get(Certificate, held), username='t', rekey=False, trigger='auto')
            db.session.rollback()
            assert db.session.get(Certificate, held).serial_number == before
            r = auth_client.post(f'/api/v2/certificates/{held}/renew', json={})  # a new key would leave it valid
            assert r.status_code == 409 and r.get_json()['type'] == PROBLEM_TYPE, r.get_json()
            r = auth_client.post('/api/v2/certificates/bulk/renew', json={'ids': [held]})
            assert COMPROMISED_RENEWAL in json.dumps(r.get_json()), r.get_json()
        else:
            renew_certificate_in_place(db.session.get(Certificate, held), username='t', rekey=False, trigger='auto')
        db.session.expire_all()
        assert (db.session.get(Certificate, held).serial_number == before) is refused


def test_the_scheduled_renewal_says_why(app, auth_client, create_cert, ca):
    from models import AuditLog
    from services.auto_renewal_service import AutoRenewalService
    held = create_cert(cn=_name('scheduled'), ca_id=ca['id'])['id']
    with app.app_context():
        row = db.session.get(Certificate, held)
        public = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_key()
        db.session.add(CompromisedKeyRecord(public_key_sha256=public_key_sha256(public), source='external'))
        db.session.commit()
        assert AutoRenewalService.renew_certificate(db.session.get(Certificate, held)) == (False, COMPROMISED_RENEWAL)
        entry = AuditLog.query.filter_by(action='certificate.auto_renewal_failed', resource_id=str(held)).one()
        assert COMPROMISED_RENEWAL in entry.details


def test_the_key_stays_refused_once_its_certificate_is_deleted(auth_client, ca):
    key, cn = ec.generate_private_key(ec.SECP256R1()), _name('deleted')
    cert_id = _issue(auth_client, ca['id'], key, cn)
    _revoke(auth_client, cert_id)
    assert auth_client.delete(f'/api/v2/certificates/{cert_id}').status_code == 204
    r = _sign(auth_client, _upload(auth_client, _csr(key, _name('after'))), ca['id'])
    assert r.status_code == 400 and r.get_json()['type'] == PROBLEM_TYPE, r.get_json()


def test_a_request_approved_after_the_compromise_is_refused(app, auth_client, create_user, ca):
    """Queued while the key was sound; a request made since is refused before anyone is asked."""
    from models.policy import ApprovalRequest
    key, cn = ec.generate_private_key(ec.SECP256R1()), _name('queued')
    first = _issue(auth_client, ca['id'], key, cn)
    csr_id = _upload(auth_client, _csr(key, cn))
    policy_id, client = _policy(app, ca['id'], 'burnt'), _operator(app, create_user)
    try:
        r = _sign(client, csr_id, ca['id'])
        assert r.status_code == 200 and r.get_json()['data']['approval_required'], r.get_json()
        approval_id = r.get_json()['data']['approval_id']
        _revoke(auth_client, first)
        r = _sign(client, _upload(client, _csr(key, cn)), ca['id'])
        assert r.status_code == 400 and r.get_json()['type'] == PROBLEM_TYPE, r.get_json()
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert 'revoked as compromised' in json.dumps(r.get_json()), r.get_json()
        with app.app_context():
            assert ApprovalRequest.query.filter_by(policy_id=policy_id).count() == 1
            assert db.session.get(Certificate, csr_id).crt is None
            assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
    finally:
        _drop_policy(app, policy_id)


# ---- CAs -------------------------------------------------------------------------------------------

@pytest.mark.parametrize('reason', ['keyCompromise', 'cACompromise'])
def test_a_compromised_ca_key_is_not_certified_and_its_crl_is_still_signed(app, auth_client, create_ca, ca, reason):
    root = create_ca(cn=f'Root {uuid.uuid4().hex[:6]}')
    sub = create_ca(cn=f'Sub {uuid.uuid4().hex[:6]}', type='intermediate', parentCAId=root['id'])
    r = auth_client.post(f"/api/v2/cas/{sub['id']}/revoke", json={'reason': reason})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        from services.crl_service import CRLService
        from services.hsm.ca_key_loader import get_ca_signing_key
        row = db.session.get(CA, sub['id'])
        held = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        kept = CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(held.public_key())).one()
        assert kept.cert_refid == row.refid and kept.source == 'local'
        # Whatever builds it: the key of the issuer refuses to sign a certificate for that key
        now = datetime.now(timezone.utc)
        builder = (x509.CertificateBuilder().subject_name(held.subject).issuer_name(held.subject)
                   .public_key(held.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now).not_valid_after(now + timedelta(days=1)))
        with pytest.raises(CompromisedKey, match=COMPROMISED_KEY):
            builder.sign(get_ca_signing_key(db.session.get(CA, ca['id'])), hashes.SHA256())
        assert CRLService.generate_crl(sub['id'], username='t') is not None


def test_a_ca_sharing_a_compromised_key_is_not_cross_signed(app, auth_client, create_ca, ca):
    subject = create_ca(cn=f'Twin key CA {uuid.uuid4().hex[:6]}')
    with app.app_context():
        held = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, subject['id']).crt))
        db.session.add(CompromisedKeyRecord(public_key_sha256=public_key_sha256(held.public_key()), source='external'))
        db.session.commit()
    r = auth_client.post(f"/api/v2/cas/{ca['id']}/cross-sign", json={'subject_ca_id': subject['id']})
    assert r.status_code == 400 and r.get_json()['type'] == PROBLEM_TYPE, r.get_json()


@pytest.mark.parametrize('reason', ['keyCompromise', 'cACompromise'])
def test_a_revoked_cross_certificate_leaves_the_key_of_its_ca(app, auth_client, create_ca, ca, reason):
    subject = create_ca(cn=f'Crossed CA {uuid.uuid4().hex[:6]}')
    r = auth_client.post(f"/api/v2/cas/{ca['id']}/cross-sign", json={'subject_ca_id': subject['id']})
    assert r.status_code == 201, r.get_json()
    cross_id = r.get_json()['data']['id']
    r = auth_client.post(f"/api/v2/cas/{subject['id']}/cross-certificates/{cross_id}/revoke",
                         json={'reason': reason})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        held = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, subject['id']).crt))
        assert compromised_keys.key_revoked_as_compromised(held.public_key())


# ---- the protocols ---------------------------------------------------------------------------------

def _nothing_told(answer, name, said=COMPROMISED_CSR):
    assert said.encode() in answer and name.encode() not in answer


def test_est_answers_400(client, est_config, burnt):  # noqa: F811
    r = _post_csr(client, 'simpleenroll', _csr(burnt[0], _name('est')), headers=_basic_auth())
    assert r.status_code == 400
    _nothing_told(r.data, burnt[2])


def test_est_is_refused_at_the_signature_too(client, est_config, burnt, monkeypatch):  # noqa: F811
    """The check of the request apart: the key of the CA refuses on its own."""
    monkeypatch.setattr('services.acme.compromised_keys.key_revoked_as_compromised', lambda _key: False)
    r = _post_csr(client, 'simpleenroll', _csr(burnt[0], _name('est')), headers=_basic_auth())
    assert r.status_code == 400
    _nothing_told(r.data, burnt[2], COMPROMISED_KEY)


@pytest.mark.parametrize('auto', [True, False])
def test_scep_answers_bad_request(app, create_ca, auth_client, auto):
    from services.scep.crypto_helpers import create_signed_pkcs7, encrypt_for_client
    from services.scep.scep_service import SCEPService
    from tests.test_scep_rfc8894_operations import (
        FAIL_INFO_OID, MESSAGE_TYPE_OID, PKI_STATUS_OID, SENDER_NONCE_OID, TRANSACTION_ID_OID, _client_identity,
        _load_ca_material, _response_attributes)
    ca = create_ca(cn=f'SCEP compromised CA {uuid.uuid4().hex[:6]}')
    key, cn = rsa.generate_private_key(65537, 2048), _name('scep')
    _revoke(auth_client, _issue(auth_client, ca['id'], key, cn))
    with app.app_context():
        row, ca_cert = _load_ca_material(ca['id'])[:2]
        signer, _ = _client_identity(cn, key=key)
        csr = (x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
               .add_attribute(AttributeOID.CHALLENGE_PASSWORD, b'sekret').sign(key, hashes.SHA256()))
        message = create_signed_pkcs7(encrypt_for_client(_der(csr), ca_cert), key, signer, signed_attributes=[
            {'type': TRANSACTION_ID_OID, 'values': [asn1crypto.core.PrintableString(uuid.uuid4().hex)]},
            {'type': MESSAGE_TYPE_OID, 'values': [asn1crypto.core.PrintableString('19')]},
            {'type': SENDER_NONCE_OID, 'values': [asn1crypto.core.OctetString(b'compromised-nonc')]}])
        response, _ = SCEPService(row.refid, challenge_password='sekret', auto_approve=auto).process_pkcs_req(
            message, '127.0.0.1')
        got = _response_attributes(response)
    assert (got[PKI_STATUS_OID], got[FAIL_INFO_OID]) == ('2', '2')  # failure, badRequest
    assert COMPROMISED_CSR in got['1.3.6.1.5.5.7.24.1']


def test_a_scep_request_waiting_when_the_key_is_compromised_is_refused(app, auth_client, ca):
    key, cn = ec.generate_private_key(ec.SECP256R1()), _name('scep-held')
    first = _issue(auth_client, ca['id'], key, cn)
    with app.app_context():
        row = SCEPRequest(transaction_id=uuid.uuid4().hex, ca_refid=db.session.get(CA, ca['id']).refid, status='pending',
                          subject=f'CN={cn}', csr=base64.b64encode(_der(_csr(key, cn))).decode())
        db.session.add(row)
        db.session.commit()
        request_id = row.id
    _revoke(auth_client, first)
    r = auth_client.post(f'/api/v2/scep/{request_id}/approve', json={})
    assert r.status_code == 409 and r.get_json()['type'] == PROBLEM_TYPE, r.get_json()
    with app.app_context():
        assert db.session.get(SCEPRequest, request_id).status == 'pending'


@pytest.mark.parametrize('checked_first', [True, False])
def test_acme_answers_bad_csr(app, client, ca, burnt, monkeypatch, checked_first):
    """RFC 8555 §7.4: badCSR, and the order stays ready for another key."""
    import utils.caa_checker as caa
    from models.acme_models import AcmeLocalDomain, AcmeOrder
    from tests.test_acme_server_rfc_conformance import _b64u, _new_account, _ready_order, _signed
    monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (True, 'test'))
    if not checked_first:
        monkeypatch.setattr('services.acme.compromised_keys.holds_compromised_key', lambda _csr: False)
    domain = _name('acme')
    with app.app_context():
        db.session.add(AcmeLocalDomain(domain=domain, issuing_ca_id=ca['id']))
        db.session.commit()
        domain_id = AcmeLocalDomain.query.filter_by(domain=domain).one().id
    account = _new_account(app)
    order_id = _ready_order(app, account, [{'type': 'dns', 'value': domain}])
    r = _signed(client, account, f'/acme/order/{order_id}/finalize', {'csr': _b64u(_der(_csr(burnt[0], domain)))})
    assert r.status_code == 400 and r.get_json()['type'] == 'urn:ietf:params:acme:error:badCSR', r.get_json()
    _nothing_told(r.data, burnt[2], COMPROMISED_CSR if checked_first else COMPROMISED_KEY)
    if checked_first:
        with app.app_context():
            assert AcmeOrder.query.filter_by(order_id=order_id).one().status == 'ready'
    with app.app_context():
        db.session.delete(db.session.get(AcmeLocalDomain, domain_id))
        db.session.commit()


def test_wstep_answers_a_fault(app, client, wstep_renew_config):  # noqa: F811
    cert, key = _issue_test_cert(app, wstep_renew_config, common_name='wstep.compromised.test')
    new_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with app.app_context():
        db.session.add(CompromisedKeyRecord(public_key_sha256=public_key_sha256(new_key.public_key()), source='external',
                                            subject='CN=never told'))
        db.session.commit()
    csr = x509.CertificateSigningRequestBuilder().subject_name(cert.subject).sign(new_key, hashes.SHA256())
    r = client.post(RENEW_URL, data=_build_signed_rst(cert, key, csr, message_id='urn:uuid:compromised'))
    assert r.status_code == 400
    _nothing_told(r.data, 'never told')


# ---- CAs this installation does not hold -----------------------------------------------------------

def test_the_acme_proxy_sends_no_compromised_key_upstream(app, burnt):
    from services.acme.acme_proxy_service import AcmeProxyService, ProxyBadCsrError
    domain = _name('proxy')
    order = SimpleNamespace(deactivated_authz_list=[], domains_list=[domain])
    with app.app_context():
        service = AcmeProxyService('http://localhost/acme/proxy')
        with patch.object(service, '_decode_proxy_id', return_value='https://ca.example/order/1'), \
                patch.object(service, '_order_by_upstream_url', return_value=order), \
                patch.object(service, '_require_owner'), patch.object(service, '_local_failure', return_value=None), \
                patch.object(service, '_post_with_account') as sent, pytest.raises(ProxyBadCsrError) as refused:
            service.finalize_order('order', _pem(_csr(burnt[0], domain)))
    assert str(refused.value) == COMPROMISED_CSR
    sent.assert_not_called()


def test_a_microsoft_ca_is_not_asked_for_a_compromised_key(app, auth_client, burnt):
    from models.msca import MicrosoftCA
    from services.msca.connection import MicrosoftCAConnectionMixin
    with app.app_context():
        msca = MicrosoftCA(name=f'burnt-{uuid.uuid4().hex[:6]}', server='adcs.example.test', enabled=True)
        db.session.add(msca)
        db.session.commit()
        msca_id = msca.id
    try:
        csr_id = _upload(auth_client, _csr(burnt[0], _name('msca')))
        with patch.object(MicrosoftCAConnectionMixin, '_get_client') as client:
            r = auth_client.post(f'/api/v2/microsoft-cas/{msca_id}/sign/{csr_id}', json={'template': 'WebServer'})
        assert r.status_code == 400 and r.get_json()['message'] == COMPROMISED_CSR, r.get_json()
        client.assert_not_called()
    finally:
        with app.app_context():
            db.session.delete(db.session.get(MicrosoftCA, msca_id))
            db.session.commit()


# ---- the register ----------------------------------------------------------------------------------

def test_the_check_reads_no_certificate(app, burnt):
    """One indexed lookup each, however many certificates are revoked."""
    statements = []

    def seen(_conn, _cursor, statement, *_rest):
        statements.append(statement)
    with app.app_context():
        db.session.rollback()
        event.listen(db.engine, 'before_cursor_execute', seen)
        try:
            assert compromised_keys.key_revoked_as_compromised(burnt[0].public_key())
            assert not compromised_keys.key_revoked_as_compromised(ec.generate_private_key(ec.SECP256R1()).public_key())
        finally:
            event.remove(db.engine, 'before_cursor_execute', seen)
    read = [s for s in statements if s.lstrip().upper().startswith('SELECT')]
    assert len(read) == 3 and not [s for s in read if 'FROM certificates' in s], read
    assert all('public_key_sha256 = ' in s for s in read)


@pytest.mark.parametrize('spelling', ['keyCompromise', 'key_compromise', '\tKEYCOMPROMISE '])
def test_a_row_flushed_as_compromised_leaves_its_key(app, auth_client, ca, spelling):
    """Whatever writes the revocation: an import, a restore, a CRL read elsewhere."""
    key = ec.generate_private_key(ec.SECP256R1())
    cert_id = _issue(auth_client, ca['id'], key, _name('flushed'))
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        row.revoked, row.revoke_reason, row.revoked_at = True, spelling, datetime(2026, 1, 2)
        db.session.flush()
        db.session.rollback()
        assert not compromised_keys.key_revoked_as_compromised(key.public_key())  # with its revocation or not at all
        row = db.session.get(Certificate, cert_id)
        row.revoked, row.revoke_reason, row.revoked_at = True, spelling, datetime(2026, 1, 2)
        db.session.commit()
        kept = CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).one()
        assert (kept.cert_refid, kept.revoked_at) == (row.refid, datetime(2026, 1, 2))


def test_an_end_certificate_revoked_with_its_ca_keeps_its_key_usable(app, auth_client, create_ca, ca):
    """cACompromise on it says the key of its issuer is out: the same key is certified by another CA."""
    lost = create_ca(cn=f'Lost CA {uuid.uuid4().hex[:6]}')
    key, cn = ec.generate_private_key(ec.SECP256R1()), _name('orphan')
    _revoke(auth_client, _issue(auth_client, lost['id'], key, cn), 'cACompromise')
    with app.app_context():
        assert CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).first() is None
    _issue(auth_client, ca['id'], key, cn)


@pytest.mark.parametrize('is_ca', [True, False])
def test_the_certificate_of_a_ca_stored_as_a_certificate_leaves_its_key(app, is_ca):
    """A sub-CA read in the inventory of a Microsoft CA is a row of ``certificates``: when it is revoked, and
    when an earlier release revoked it."""
    from models.compromised_key import remember_revoked_keys
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
    with app.app_context():
        rows = [Certificate(refid=str(uuid.uuid4()), descr='of a CA', source='msca', serial_number=str(uuid.uuid4().int),
                            crt=base64.b64encode(pem(make_cert(_name('sub'), key, 'Outside', ca=is_ca)).encode()).decode())
                for key in keys]
        db.session.add_all(rows)
        db.session.commit()
        ids = [row.id for row in rows]
        try:
            rows[0].revoked, rows[0].revoke_reason, rows[0].revoked_at = True, 'cACompromise', datetime(2026, 1, 2)
            db.session.commit()
            assert compromised_keys.key_revoked_as_compromised(keys[0].public_key()) is is_ca
            db.session.execute(Certificate.__table__.update().where(Certificate.id == ids[1]).values(
                revoked=True, revoked_at=datetime(2026, 1, 2), revoke_reason='cACompromise'))
            db.session.commit()
            remember_revoked_keys()
            assert compromised_keys.key_revoked_as_compromised(keys[1].public_key()) is is_ca
        finally:
            db.session.rollback()
            Certificate.query.filter(Certificate.id.in_(ids)).delete()
            CompromisedKeyRecord.query.filter(CompromisedKeyRecord.public_key_sha256.in_(
                [public_key_sha256(key.public_key()) for key in keys])).delete()
            db.session.commit()


def test_a_certificate_that_does_not_read_is_still_revoked(app):
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='unreadable', crt=base64.b64encode(b'no certificate').decode())
        db.session.add(row)
        db.session.commit()
        row.revoked, row.revoke_reason = True, 'cACompromise'
        db.session.commit()
        assert row.revoked is True
        db.session.delete(row)
        db.session.commit()


def test_a_row_marked_from_the_record_of_its_ca_leaves_its_key(app, auth_client, ca):
    """The hourly pass marks such rows by a statement, which no flush shows."""
    from services.cert.issued_lookup import apply_persisted_revocation
    key = ec.generate_private_key(ec.SECP256R1())
    cert_id = _issue(auth_client, ca['id'], key, _name('recorded'))
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        db.session.add(RevokedSerial(caref=row.caref, serial_number=row.serial_number,
                                     revoked_at=datetime(2026, 1, 2), revoke_reason='keyCompromise', valid_to=row.valid_to))
        db.session.commit()
        assert not compromised_keys.key_revoked_as_compromised(key.public_key())
        assert apply_persisted_revocation(row)
        db.session.commit()
        assert compromised_keys.key_revoked_as_compromised(key.public_key())


def test_a_key_encoded_otherwise_is_the_same_key(burnt):
    """A compressed point names the key as well (RFC 5480 §2.2)."""
    from utils.spki_digest import spki_sha256
    public = burnt[0].public_key()
    point = public.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint)
    head = bytes.fromhex('3039301306072a8648ce3d020106082a8648ce3d030107032200')
    assert spki_sha256(head + point) == public_key_sha256(public)


@pytest.mark.parametrize('reason, refused', [('keyCompromise', True), ('cACompromise', False)])
def test_a_record_of_the_ca_alone_refuses_the_key(app, ca, reason, refused):
    """A record holds the digest of an end certificate's key: cACompromise says its issuer's is out."""
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        refid = db.session.get(CA, ca['id']).refid
        db.session.execute(RevokedSerial.__table__.insert().values(
            caref=refid, serial_number=str(uuid.uuid4().int), revoked_at=datetime(2026, 1, 2),
            revoke_reason=reason, valid_to=datetime(2030, 1, 1),
            public_key_sha256=public_key_sha256(key.public_key())))
        db.session.commit()
        assert compromised_keys.key_revoked_as_compromised(key.public_key()) is refused


@pytest.mark.parametrize('ca_reason', ['keyCompromise', 'cACompromise', 'ca_compromise'])
def test_the_hourly_pass_keeps_the_keys_revoked_before(app, auth_client, create_ca, ca, ca_reason):
    """Rows an earlier release revoked on a path that recorded nothing: a restore, a CA, a cross-certificate."""
    from services.ski_aki_backfill import backfill_ski_aki
    key = ec.generate_private_key(ec.SECP256R1())
    cert_id = _issue(auth_client, ca['id'], key, _name('before'))
    sub, crossed = (create_ca(cn=f'Before {uuid.uuid4().hex[:6]}') for _ in range(2))
    r = auth_client.post(f"/api/v2/cas/{ca['id']}/cross-sign", json={'subject_ca_id': crossed['id']})
    assert r.status_code == 201, r.get_json()
    cross_id = r.get_json()['data']['id']
    with app.app_context():
        held, across = (x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, one['id']).crt)).public_key()
                        for one in (sub, crossed))
        for model, row_id, reason in ((Certificate, cert_id, 'keyCompromise'), (CA, sub['id'], ca_reason),
                                      (CACrossCertificate, cross_id, ca_reason)):
            db.session.execute(model.__table__.update().where(model.id == row_id).values(
                revoked=True, revoked_at=datetime(2026, 1, 2), revoke_reason=reason))
        db.session.commit()
        assert not compromised_keys.key_revoked_as_compromised(key.public_key())
        backfill_ski_aki()
        for public in (key.public_key(), held, across):
            assert CompromisedKeyRecord.query.filter_by(
                public_key_sha256=public_key_sha256(public)).one().revoked_at == datetime(2026, 1, 2)


def test_a_compromised_key_never_stops_a_revocation(app, auth_client, ca):
    """Its other certificates are still revoked, and the CRL that lists them signed."""
    from services.crl_service import CRLService
    key = ec.generate_private_key(ec.SECP256R1())
    ids = [_issue(auth_client, ca['id'], key, _name('several')) for _ in range(2)]
    for cert_id in ids:
        _revoke(auth_client, cert_id)
    with app.app_context():
        assert all(db.session.get(Certificate, i).revoked for i in ids)
        assert CRLService.generate_crl(ca['id'], username='t') is not None


def test_a_ca_whose_key_is_in_an_hsm_certifies_no_compromised_key(app, ca, burnt, monkeypatch):
    from services.hsm import ca_key_loader
    from utils.key_codec import load_pem_bytes
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        key = serialization.load_pem_private_key(load_pem_bytes(row.prv), None)
        issuer = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).subject
        db.session.expunge(row)
        row.hsm_key_id, row.prv = 4242, None
        monkeypatch.setattr(ca_key_loader, 'load_hsm_private_key', lambda _id: key)
        signer = ca_key_loader.get_ca_signing_key(row)
        now = datetime(2026, 1, 2)

        def certify(public_key):
            return (x509.CertificateBuilder().subject_name(issuer).issuer_name(issuer).public_key(public_key)
                    .serial_number(x509.random_serial_number()).not_valid_before(now)
                    .not_valid_after(now.replace(year=2027)).sign(signer, hashes.SHA256()))
        assert certify(ec.generate_private_key(ec.SECP256R1()).public_key())
        with pytest.raises(compromised_keys.CompromisedKey):
            certify(burnt[0].public_key())

"""When a CA key signs, its transaction has written nothing yet: a key held by a slow HSM then keeps no
connection to the database, whichever way the certificate was asked for. On SQLite and on PostgreSQL."""
import base64
import secrets
import types
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, HsmKey, HsmProvider, SCEPRequest, db
from models.ssh import SSHCertificateAuthority
from services import compromised_keys
from services.hsm import HsmService, key_binding, module_lane, provider_guard
from tests.test_approval_terms import operator  # noqa: F401 - fixture
from tests.test_cabf_generated_key_paths import _recorded
from tests.test_hsm_side_by_side import PEM, Service
from utils.db_transaction import release_connection

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def signatures(monkeypatch):
    """What each signature of a CA key could give back: True, no connection was kept."""
    seen, sign = [], compromised_keys._GuardedKey.sign

    def signing(self, data, *args, **kwargs):
        seen.append(release_connection())
        return sign(self, data, *args, **kwargs)
    monkeypatch.setattr(compromised_keys._GuardedKey, 'sign', signing)
    return seen


def _csr(cn):
    key = ec.generate_private_key(ec.SECP256R1())
    return x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])).add_extension(
        x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False).sign(key, hashes.SHA256())


def _pem(csr):
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def _created(ca):
    from services.cert_service import CertificateService
    row = CertificateService.create_certificate(descr='kept', caref=ca.refid, dn={'CN': 'made.kept.test'},
                                                san_dns=['made.kept.test'], validity_days=30)
    return row, True


def _trunk(ca):
    """EST, WSTEP and the API of a CA."""
    from services.ca_service import CAService
    CAService.sign_csr_from_crypto(ca, _csr('trunk.kept.test'), validity_days=30, source='test')
    return Certificate.query.filter_by(caref=ca.refid).one(), False


def _acme(ca):
    from services.acme import AcmeService
    order = types.SimpleNamespace(order_id=secrets.token_hex(6), profile=None, account_id=secrets.token_hex(6),
                                  device_identifier=None)
    ok, cert_id, error = AcmeService(base_url='http://localhost')._sign_certificate_with_ca(
        order, _pem(_csr('acme.kept.test')), ca.refid)
    assert ok, error
    return db.session.get(Certificate, cert_id), False


def _tsa(ca):
    from services import tsa_signer_cert
    return tsa_signer_cert.issue_tsa_signer_certificate(ca=ca, cn='tsa.kept.test'), True


def _est_delegate(ca):
    from services import est_key_generator
    cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    est_key_generator.key_generator(ca, cert)
    return Certificate.query.filter_by(caref=ca.refid).one(), True


@pytest.mark.parametrize('ask', [_created, _trunk, _acme, _tsa, _est_delegate])
def test_nothing_is_written_before_the_signature(app, create_ca, signatures, ask):
    ca_id = create_ca(cn=f'Kept {uuid.uuid4().hex[:6]}')['id']
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        count = ca.serial or 0
        signatures.clear()
        row, generated = ask(ca)
        db.session.commit()
        assert signatures and all(signatures)
        row_id = row.id
    with app.app_context():
        row = db.session.get(Certificate, row_id)
        assert row.crt and row.serial_number and (db.session.get(CA, ca_id).serial or 0) == count + 1
        key = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_key()
    assert _recorded(app, key) is generated


def test_nor_by_scep_which_stores_the_request_with_its_certificate(app, create_ca, signatures, monkeypatch):
    from services.scep.scep_service import SCEPService
    from tests.test_unique_subject_before_publication import _pkcs_req
    monkeypatch.setenv('UCM_SCEP_ALLOW_NO_CHALLENGE', '1')
    ca = create_ca(cn=f'Kept SCEP {uuid.uuid4().hex[:6]}')
    transaction = secrets.token_hex(8)
    request = _pkcs_req(app, ca['id'], 'scep.kept.test', transaction)
    signatures.clear()
    with app.app_context():
        assert SCEPService(ca['refid'], auto_approve=True).process_pkcs_req(request, '127.0.0.1')[1] == 200
    assert signatures[0] is True
    with app.app_context():
        stored = SCEPRequest.query.filter_by(transaction_id=transaction).one()
        assert (stored.status, stored.approved_by) == ('approved', 'auto')
        assert Certificate.query.filter_by(refid=stored.cert_refid).count() == 1


def test_the_same_scep_request_stored_meanwhile_leaves_no_second_certificate(app, create_ca, monkeypatch):
    from services.scep import scep_service
    from tests.test_unique_subject_before_publication import _pkcs_req
    monkeypatch.setenv('UCM_SCEP_ALLOW_NO_CHALLENGE', '1')
    ca = create_ca(cn=f'Kept twice {uuid.uuid4().hex[:6]}')
    transaction = secrets.token_hex(8)
    request = _pkcs_req(app, ca['id'], 'twice.kept.test', transaction)
    sign, published = compromised_keys._GuardedKey.sign, []

    def signing(self, data, *args, **kwargs):
        monkeypatch.setattr(compromised_keys._GuardedKey, 'sign', sign)
        release_connection()
        with app.app_context():
            assert scep_service.SCEPService(ca['refid'], auto_approve=True).process_pkcs_req(
                request, '127.0.0.1')[1] == 200
        published.clear()
        return sign(self, data, *args, **kwargs)
    import utils.ct_client
    logged = utils.ct_client.apply_ct_policy
    monkeypatch.setattr(utils.ct_client, 'apply_ct_policy', lambda *a, **kw: published.append(1) or logged(*a, **kw))
    monkeypatch.setattr(compromised_keys._GuardedKey, 'sign', signing)
    with app.app_context():
        scep_service.SCEPService(ca['refid'], auto_approve=True).process_pkcs_req(request, '127.0.0.1')
    assert published == []
    with app.app_context():
        assert Certificate.query.filter_by(caref=ca['refid']).count() == 1
        assert SCEPRequest.query.filter_by(transaction_id=transaction).count() == 1


@pytest.mark.parametrize('rekey', [False, True], ids=['same-key', 'new-key'])
def test_a_renewal_writes_after_its_signature_and_its_ct_logs(app, create_ca, signatures, monkeypatch, rekey):
    """SQLite: nobody else waits for it. PostgreSQL: the renewed row stays locked, with its connection."""
    import utils.ct_client
    from services.cert import renewal
    ca_id = create_ca(cn=f'Kept renewal {uuid.uuid4().hex[:6]}')['id']
    logged, in_logs = utils.ct_client.apply_ct_policy, []
    with app.app_context():
        row, _generated = _created(db.session.get(CA, ca_id))
        db.session.commit()
        monkeypatch.setattr(utils.ct_client, 'apply_ct_policy',
                            lambda *a: in_logs.append(release_connection()) or logged(*a))
        signatures.clear()
        renewal.renew_certificate_in_place(row, rekey=rekey)
        free = db.engine.dialect.name == 'sqlite'
        assert signatures and set(signatures) == {free} and in_logs == [free]
        key = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_key()
    assert _recorded(app, key)


# ---------------------------------------------------------------- the key of a new CA is in the module

@pytest.fixture
def hsm_key(app, monkeypatch):
    """A key row of a module, free; what the module is asked is recorded with what the caller kept."""
    monkeypatch.setitem(HsmService._provider_registry, 'openbao', Service)
    Service.reset()
    module_lane.forget()
    kept = []
    monkeypatch.setattr(provider_guard, 'release_connection', lambda: kept.append(not release_connection()) or not kept[-1])
    with app.app_context():
        provider = HsmProvider(name=f'kept-{uuid.uuid4().hex[:8]}', type='openbao')
        provider.set_config({'url': 'https://bao.example.test', 'token': 't'})
        db.session.add(provider)
        db.session.flush()
        key = HsmKey(provider_id=provider.id, key_identifier='k', label='k', algorithm='EC-P256',
                     key_type='asymmetric', purpose='signing', public_key_pem=PEM)
        db.session.add(key)
        db.session.commit()
        ids = provider.id, key.id
    yield types.SimpleNamespace(id=ids[1], kept=kept)
    module_lane.forget()
    with app.app_context():
        for ca in CA.query.filter_by(hsm_key_id=ids[1]):
            Certificate.query.filter_by(caref=ca.refid).delete()
            db.session.delete(ca)
        SSHCertificateAuthority.query.filter_by(hsm_key_id=ids[1]).delete()
        db.session.delete(db.session.get(HsmProvider, ids[0]))
        db.session.commit()


def _root(hsm_key, create_ca):
    from services.ca_service import CAService
    return CAService.create_internal_ca(descr='Kept root', dn={'CN': 'Kept root'}, hsm_key_id=hsm_key.id)


def _subordinate(hsm_key, create_ca):
    from services.ca_service import CAService
    parent = create_ca(cn=f'Kept parent {uuid.uuid4().hex[:6]}')
    return CAService.create_internal_ca(descr='Kept sub', dn={'CN': 'Kept sub'}, hsm_key_id=hsm_key.id,
                                        caref=parent['refid'])


def _external(hsm_key, create_ca):
    from services.ca_service import CAService
    return CAService.create_external_ca(descr='Kept external', dn={'CN': 'Kept external'}, hsm_key_id=hsm_key.id)


@pytest.mark.parametrize('make', [_root, _subordinate, _external])
def test_a_ca_on_a_module_keeps_nothing_while_it_signs(app, create_ca, hsm_key, signatures, make):
    with app.app_context():
        ca = make(hsm_key, create_ca)
        assert ca.hsm_key_id == hsm_key.id
        assert not any(hsm_key.kept) and all(signatures)
        assert hsm_key.kept or make is _subordinate


@pytest.mark.parametrize('make', [_root, _external])
def test_a_key_taken_during_the_signature_makes_no_second_authority(app, create_ca, hsm_key, monkeypatch, make):
    sign = Service.sign

    def signing(self, *args, **kwargs):
        monkeypatch.setattr(Service, 'sign', sign)
        answer = sign(self, *args, **kwargs)
        with app.app_context():
            db.session.add(SSHCertificateAuthority(
                refid=str(uuid.uuid4()), descr='first', ca_type='user', public_key='ssh', private_key='',
                key_source='hsm', hsm_key_id=hsm_key.id, key_type='ecdsa-p256',
                fingerprint=f'SHA256:{uuid.uuid4().hex}'))
            db.session.commit()
        return answer
    monkeypatch.setattr(Service, 'sign', signing)
    with app.app_context():
        with pytest.raises(key_binding.HsmKeyBound):
            make(hsm_key, create_ca)
        db.session.rollback()
        assert CA.query.filter_by(hsm_key_id=hsm_key.id).count() == 0


# ---------------------------------------------------------------- what an approver reads

def test_an_approver_reads_what_the_module_of_the_ca_answered(app, auth_client, operator, create_ca, hsm_key):  # noqa: F811
    from models.policy import ApprovalRequest
    from services.hsm.base_provider import HsmConnectionError, HsmCredentialsRefused
    from tests.protocol_approval_support import approval_policy, approve, requests_of
    with app.app_context():
        ca_id = _root(hsm_key, create_ca).id
        name = db.session.get(HsmKey, hsm_key.id).provider.name
    with approval_policy(app, ca_id, f'kept-{uuid.uuid4().hex[:6]}') as policy_id:
        r = operator.post('/api/v2/certificates', json={
            'cn': 'asked.kept.test', 'ca_id': ca_id, 'validity_days': 30, 'key_type': 'EC', 'curve': 'P-256'})
        assert r.get_json()['data'].get('approval_required') is True, r.data
        approval_id = requests_of(app, policy_id)[0][0]
        for refusal, said in ((HsmConnectionError('10.0.0.1 no route'), f"HSM '{name}' cannot be reached."),
                              (HsmCredentialsRefused('dead'), f"HSM '{name}' refused its PIN or credentials"),
                              (None, f"HSM '{name}' is suspended")):
            Service.refuse_login = refusal
            body = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
            assert body['certificate_issued'] is False and body['issue_error'].startswith(said), body
            assert '10.0.0.1' not in body['issue_error']
            with app.app_context():
                assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
        with app.app_context():
            provider_id = db.session.get(HsmKey, hsm_key.id).provider_id
        assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/retry').status_code == 200
        approve(auth_client, approval_id)


def test_the_words_of_a_library_never_reach_an_approver(app):
    from api.v2.policies import issue_error_text
    from services.hsm.base_provider import HsmTimeout
    said = "HSM 'm' did not answer in time. Try again shortly."
    with app.app_context():
        assert issue_error_text(provider_guard.noted(HsmTimeout('10.0.0.1:443'), 'm')) == said
    with app.test_request_context('/api/v2/approvals/1/approve'):
        generic = issue_error_text(RuntimeError('10.0.0.1:443'))
        provider_guard.noted(HsmTimeout('10.0.0.1:443'), 'm')
        assert issue_error_text(RuntimeError('wrapped by a service')) == said != generic

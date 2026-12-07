"""BR 6.1.1.3: every path where UCM generates a key pair records it in generated_keys,
at the place it is generated (#483). An imported or uploaded key is never recorded."""
import base64
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, db
from models.generated_key import key_generated_by_ucm
from tests.test_ca_service_hsm import hsm_provider_and_key  # noqa: F401 - fixture

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


def _recorded(app, public_key) -> bool:
    with app.app_context():
        db.session.expire_all()
        return key_generated_by_ucm(public_key)


def _crt_key(row):
    return x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_key()


def _ca_row(app, create_ca):
    ca = create_ca(cn=f'BR 6.1.1.3 path {uuid.uuid4().hex[:6]}')
    with app.app_context():
        return ca['id']


def test_an_external_ca_key_is_recorded(app):
    from services.ca.ca_service import CAService
    with app.app_context():
        ca = CAService.create_external_ca(descr=f'BR 6.1.1.3 ext {uuid.uuid4().hex[:6]}', dn={'CN': 'BR 6.1.1.3 ext'})
        key = x509.load_pem_x509_csr(base64.b64decode(ca.csr)).public_key()
    assert _recorded(app, key)


def test_a_certificate_the_service_creates_is_recorded(app, create_ca):
    from services.cert_service import CertificateService
    ca_id = _ca_row(app, create_ca)
    with app.app_context():
        row = CertificateService.create_certificate(
            descr='genkey-service', caref=db.session.get(CA, ca_id).refid, dn={'CN': 'svc.example.test'},
            san_dns=['svc.example.test'], validity_days=30)
        key = _crt_key(row)
    assert _recorded(app, key)


def test_a_renewal_with_a_new_key_records_it(app, auth_client, create_ca):
    from services.cert.renewal import renew_certificate_in_place
    from security.encryption import decrypt_private_key
    ca = create_ca(cn=f'BR 6.1.1.3 renew {uuid.uuid4().hex[:6]}')
    r = auth_client.post('/api/v2/certificates', json={
        'cn': 'renew.example.test', 'ca_id': ca['id'], 'validity_days': 30, 'key_type': 'EC', 'curve': 'P-256',
        'san_dns': ['renew.example.test']})
    assert r.status_code in (200, 201), r.get_json()
    cert_id = r.get_json()['data']['id']
    with app.app_context():
        renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=True, trigger='manual')
        pem = base64.b64decode(decrypt_private_key(db.session.get(Certificate, cert_id).prv))
    assert _recorded(app, serialization.load_pem_private_key(pem, None).public_key())


def test_the_est_key_generator_key_is_recorded(app, create_ca):
    from services.est_key_generator import key_generator
    ca_id = _ca_row(app, create_ca)
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        key, _cert = key_generator(ca, x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
        db.session.commit()
    assert _recorded(app, key.public_key())


def test_an_acme_client_certificate_key_is_recorded(app):
    from services.acme.acme_client_service import AcmeClientService
    with app.app_context():
        key, error = AcmeClientService._generate_cert_key(None, SimpleNamespace(key_type='EC-P256'))
        assert error is None
        db.session.commit()
    assert _recorded(app, key.public_key())


def test_an_acme_client_account_key_is_recorded(app):
    from services.acme.acme_client_service import AcmeClientService
    svc = AcmeClientService.__new__(AcmeClientService)
    svc.account_key = None
    svc.account = SimpleNamespace(account_key=None, account_key_algorithm='ES256', label='k7', id=None)
    with app.app_context():
        key = svc._get_account_key()
    assert _recorded(app, key.public_key())


def test_an_acme_account_key_ucm_creates_is_recorded(app, auth_client):
    from models import SystemConfig
    from security.encryption import decrypt_text
    r = auth_client.post('/api/v2/acme/accounts',
                         json={'email': f'genkey-{uuid.uuid4().hex[:6]}@example.com', 'agree_tos': True})
    assert r.status_code in (200, 201), r.get_json()
    account_id = r.get_json()['data']['account_id']
    with app.app_context():
        row = SystemConfig.query.filter_by(key=f'acme.account.{account_id}.private_key').first()
        key = serialization.load_pem_private_key(decrypt_text(row.value).encode(), None)
    assert _recorded(app, key.public_key())


def test_a_microsoft_ca_rekey_records_the_new_key(app):
    from tests.test_key_fallbacks_cas_renewal import TestMscaRekey
    from api.v2.msca import _generate_rekey_csr
    row = TestMscaRekey._row(ec.generate_private_key(ec.SECP384R1()))
    with app.app_context():
        csr_pem = _generate_rekey_csr(row)
        db.session.commit()
    assert _recorded(app, x509.load_pem_x509_csr(csr_pem.encode()).public_key())


def test_a_tsa_signer_key_is_recorded(app, create_ca):
    from services import tsa_signer_cert
    ca_id = _ca_row(app, create_ca)
    with app.app_context():
        row = tsa_signer_cert.issue_tsa_signer_certificate(ca=db.session.get(CA, ca_id), cn='genkey-tsa.example.test')
        key = _crt_key(row)
    assert _recorded(app, key)


def test_an_approved_request_key_is_recorded(app, create_ca):
    from api.v2.policies import _issue_approved_certificate
    from models.policy import ApprovalRequest
    from tests.test_approval_template_issuance import _mk_approval_id, _requester_id
    ca = create_ca(cn=f'BR 6.1.1.3 approval {uuid.uuid4().hex[:6]}')
    with app.app_context():
        approval = db.session.get(ApprovalRequest, _mk_approval_id(app, _requester_id(app), {
            'cn': 'approved.example.test', 'ca_id': ca['id'], 'cert_type': 'server', 'validity_days': 30}))
        result = _issue_approved_certificate(approval)
        db.session.commit()
        key = _crt_key(db.session.get(Certificate, result['id']))
        ApprovalRequest.query.filter_by(certificate_id=result['id']).update({'certificate_id': None})
        db.session.commit()
    assert _recorded(app, key)


def test_a_regenerated_https_key_is_recorded(app, auth_client, monkeypatch, tmp_path):
    monkeypatch.setenv('HTTPS_CERT_PATH', str(tmp_path / 'https_cert.pem'))
    monkeypatch.setenv('HTTPS_KEY_PATH', str(tmp_path / 'https_key.pem'))
    r = auth_client.post('/api/v2/system/https/regenerate', json={'common_name': 'k7.example.test'})
    assert r.status_code == 200, r.data
    key = serialization.load_pem_private_key((tmp_path / 'https_key.pem').read_bytes(), None)
    assert _recorded(app, key.public_key())


def test_a_boot_https_key_is_recorded_once_the_database_is_up(app, tmp_path):
    from config.https_manager import HTTPSManager
    HTTPSManager.generate_self_signed_cert(tmp_path / 'c.pem', tmp_path / 'k.pem')
    key = serialization.load_pem_private_key((tmp_path / 'k.pem').read_bytes(), None)
    with app.app_context():
        HTTPSManager.record_generated_keys()
    assert HTTPSManager._generated_public_keys == []
    assert _recorded(app, key.public_key())


@pytest.fixture
def step_192_applied_at(app):
    """Sets when step 192 ran on this database; the registry put back after."""
    from sqlalchemy import inspect, text
    from migrations._from_2_254 import recorded
    name = recorded('192_generated_keys')
    with app.app_context():
        created = '_migrations' not in inspect(db.engine).get_table_names()
        if created:
            serial = 'SERIAL' if db.engine.dialect.name == 'postgresql' else 'INTEGER'
            db.session.execute(text(f"CREATE TABLE _migrations (id {serial} PRIMARY KEY, name VARCHAR(255) "
                                    "NOT NULL UNIQUE, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        before = db.session.execute(text("SELECT applied_at FROM _migrations WHERE name = :n"),
                                    {'n': name}).fetchall()
        db.session.commit()

    def applied_at(when):
        with app.app_context():
            db.session.execute(text("DELETE FROM _migrations WHERE name = :n"), {'n': name})
            db.session.execute(text("INSERT INTO _migrations (name, applied_at) VALUES (:n, :a)"),
                               {'n': name, 'a': when})
            db.session.commit()
    yield applied_at
    with app.app_context():
        db.session.rollback()
        if created:
            db.session.execute(text("DROP TABLE _migrations"))
        else:
            db.session.execute(text("DELETE FROM _migrations WHERE name = :n"), {'n': name})
            for (when,) in before:
                db.session.execute(text("INSERT INTO _migrations (name, applied_at) VALUES (:n, :a)"),
                                   {'n': name, 'a': when})
        db.session.commit()


def _hsm_ca(app, fx, external):
    """A CA created on the existing HSM key of *fx*; its public key."""
    from services.ca_service import CAService
    from tests.test_ca_service_hsm import _patch_hsm
    patches = _patch_hsm(fx['real_key'], fx['pub_pem'])
    for p in patches:
        p.start()
    try:
        with app.app_context():
            name = f'BR 6.1.1.3 hsm {uuid.uuid4().hex[:6]}'
            if external:
                CAService.create_external_ca(descr=name, dn={'CN': name}, username='tester',
                                             hsm_key_id=fx['hsm_key_id'])
            else:
                CAService.create_internal_ca(descr=name, dn={'CN': name}, validity_days=365,
                                             username='tester', hsm_key_id=fx['hsm_key_id'])
    finally:
        for p in patches:
            p.stop()
    return fx['real_key'].public_key()


def _hsm_key_created_at(app, fx, when):
    from models.hsm import HsmKey
    with app.app_context():
        db.session.get(HsmKey, fx['hsm_key_id']).created_at = when
        db.session.commit()


def _origin(app, public_key):
    from models.generated_key import generated_key_origin
    with app.app_context():
        db.session.expire_all()
        return generated_key_origin(public_key)


@pytest.mark.parametrize('external', [False, True])
def test_an_hsm_key_held_before_37_is_presumed_on_the_ca_bound_to_it(app, hsm_provider_and_key,
                                                                    step_192_applied_at, external):
    step_192_applied_at(datetime(2026, 12, 1))
    _hsm_key_created_at(app, hsm_provider_and_key, datetime(2025, 6, 1))
    assert _origin(app, _hsm_ca(app, hsm_provider_and_key, external)) == 'presumed'


@pytest.mark.parametrize('external', [False, True])
def test_an_hsm_key_ucm_generated_stays_generated_on_the_ca_bound_to_it(app, hsm_provider_and_key,
                                                                       step_192_applied_at, external):
    from models.generated_key import remember_generated_key
    step_192_applied_at(datetime(2026, 12, 1))
    _hsm_key_created_at(app, hsm_provider_and_key, datetime(2025, 6, 1))
    with app.app_context():
        remember_generated_key(hsm_provider_and_key['real_key'].public_key())
        db.session.commit()
    assert _origin(app, _hsm_ca(app, hsm_provider_and_key, external)) == 'generated'


@pytest.mark.parametrize('external', [False, True])
def test_a_token_key_read_since_37_is_not_recorded_on_the_ca_bound_to_it(app, hsm_provider_and_key,
                                                                        step_192_applied_at, external):
    step_192_applied_at(datetime(2026, 12, 1))
    _hsm_key_created_at(app, hsm_provider_and_key, datetime(2026, 12, 2))
    assert _origin(app, _hsm_ca(app, hsm_provider_and_key, external)) is None


def test_a_failed_record_of_the_https_key_leaves_startup_going(app, monkeypatch, caplog):
    """The recording fails on its own: rolled back and named, the default data that follows still seeds."""
    import logging
    from app import init_database
    from config.https_manager import HTTPSManager
    from models import SystemConfig

    def failing_record():
        db.session.add(SystemConfig(key=None, value='x'))
        db.session.flush()
    monkeypatch.setattr(HTTPSManager, 'record_generated_keys', failing_record)
    with app.app_context(), caplog.at_level(logging.WARNING):
        init_database(app)
        db.session.rollback()
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith('Failed to record the generated HTTPS key') for m in messages), messages
    assert not any('Failed to generate HTTPS certificate' in m for m in messages), messages
    assert not any('Failed to initialize Pro default data' in m for m in messages), messages


def test_ssh_ca_and_certificate_keys_are_recorded(app):
    from services.ssh_ca_service import SSHCAService
    from services.ssh_cert import SSHCertificateService
    with app.app_context():
        ca = SSHCAService.create_ca(descr=f'BR 6.1.1.3 ssh {uuid.uuid4().hex[:6]}', ca_type='user', key_type='ed25519',
                                    username='t', allow_any_principal=True)
        ca_key = serialization.load_ssh_public_key(ca.public_key.encode())
        issued = SSHCertificateService.generate_and_sign(ca_id=ca.id, cert_type='user', principals=['k7'],
                                                         key_type='ed25519', username='t')
        user_key = serialization.load_ssh_private_key(issued['private_key'].encode(), None).public_key()
    assert _recorded(app, ca_key) and _recorded(app, user_key)


def test_a_deploy_target_key_is_recorded(app, auth_client):
    r = auth_client.post('/api/v2/deploy/targets', json={
        'name': f'genkey-{uuid.uuid4().hex[:6]}', 'host': 'h.example.test', 'username': 'u'})
    assert r.status_code in (200, 201), r.get_json()
    key = serialization.load_ssh_public_key(r.get_json()['data']['public_key'].encode())
    assert _recorded(app, key)


def test_an_hsm_key_ucm_generates_is_recorded(app, monkeypatch):
    from models.hsm import HsmKey, HsmProvider
    from services.hsm import HsmService
    from services.hsm.base_provider import HsmKeyInfo
    public_key = ec.generate_private_key(ec.SECP256R1()).public_key()
    pem = public_key.public_bytes(serialization.Encoding.PEM,
                                  serialization.PublicFormat.SubjectPublicKeyInfo).decode()

    class _Stub:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def generate_key(self, label, algorithm, purpose, extractable):
            return HsmKeyInfo(key_identifier=label, label=label, algorithm=algorithm, key_type='asymmetric',
                              purpose=purpose, public_key_pem=pem)

    monkeypatch.setattr(HsmService, '_get_provider_instance', classmethod(lambda cls, p: _Stub()))
    suffix = uuid.uuid4().hex[:6]
    with app.app_context():
        provider = HsmProvider(name=f'bao-{suffix}', type='openbao', config='{}')
        db.session.add(provider)
        db.session.commit()
        try:
            HsmService.generate_key(provider.id, f'genkey-{suffix}', 'EC-P256')
            assert key_generated_by_ucm(public_key)
        finally:
            HsmKey.query.filter_by(provider_id=provider.id).delete()
            db.session.delete(db.session.get(HsmProvider, provider.id))
            db.session.commit()


def test_est_serverkeygen_records_the_key_it_delivers(app, client, create_ca):
    from tests.test_est_rfc7030 import _basic_auth, _make_csr, _multipart_parts, _post_csr, _set_config
    from models import SystemConfig
    keys = ('est_enabled', 'est_ca_refid', 'est_username', 'est_password', 'est_validity_days')
    ca_id = _ca_row(app, create_ca)
    with app.app_context():
        previous = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in keys}
        from tests.test_est_rfc7030 import EST_PASSWORD, EST_USER
        for k, v in (('est_enabled', 'true'), ('est_ca_refid', db.session.get(CA, ca_id).refid),
                     ('est_username', EST_USER), ('est_password', EST_PASSWORD), ('est_validity_days', '30')):
            _set_config(k, v)
    try:
        csr, _ = _make_csr(common_name='genkey-keygen.example.test')
        r = _post_csr(client, 'serverkeygen', csr, headers=_basic_auth())
        assert r.status_code == 200, r.data
        key = serialization.load_der_private_key(_multipart_parts(r)[1].get_payload(decode=True), password=None)
        assert _recorded(app, key.public_key())
    finally:
        with app.app_context():
            for k, v in previous.items():
                row = SystemConfig.query.filter_by(key=k).first()
                if v is None and row is not None:
                    db.session.delete(row)
                elif v is not None:
                    row.value = v
            db.session.commit()


def test_an_imported_certificate_key_is_not_recorded(app, auth_client):
    """The subscriber's own key, brought with its certificate: BR 6.1.1.3 does not reach it."""
    from tests.fixtures.cross_pki import make_cert
    key = ec.generate_private_key(ec.SECP256R1())
    cert = make_cert('imported.example.test', key, 'Some issuer', ec.generate_private_key(ec.SECP256R1()), ca=False)
    pem = cert.public_bytes(serialization.Encoding.PEM).decode() + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    r = auth_client.post('/api/v2/certificates/import', data={'pem_content': pem, 'name': 'genkey-import'},
                         content_type='multipart/form-data')
    assert r.status_code in (200, 201), r.data
    assert not _recorded(app, key.public_key())

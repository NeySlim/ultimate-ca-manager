"""The private key of a SCEP RA certificate never leaves UCM (#481): every route that hands
out a certificate's key refuses it with 403, while the certificate alone stays exportable."""
import base64
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, Certificate, User, db
from models.scep import ScepProfile
from services.scep import ra_cert
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

JSON = 'application/json'
KEPT = 'never leaves UCM'


@pytest.fixture(scope='module')
def ra_id(app, create_ca):
    ca = create_ca(cn='SCEP RA key kept root')
    with app.app_context():
        tag = uuid.uuid4().hex[:8]
        profile = ScepProfile(name=f'kept-{tag}', url_slug=f'kept-{tag}',
                              ca_refid=db.session.get(CA, ca['id']).refid, ra_enabled=True)
        db.session.add(profile)
        db.session.commit()
        ra_cert.ra_for_profile(profile)
        row = Certificate.query.filter_by(source='scep_ra', caref=profile.ca_refid).one()
        rid = row.id
        db.session.remove()
    return rid


def _export(client, cert_id, **body):
    return client.post(f'/api/v2/certificates/{cert_id}/export', data=json.dumps(body),
                       content_type=JSON)


def _refused(r):
    assert r.status_code == 403, r.data
    assert KEPT in r.get_json()['message']


@pytest.mark.parametrize('body', [
    {'format': 'key'},
    {'format': 'pem', 'include_key': True},
    {'format': 'pkcs12', 'password': 'ra-export-pass-1'},
    {'format': 'pfx', 'password': 'ra-export-pass-1'},
    {'format': 'jks', 'password': 'ra-export-pass-1'},
])
def test_the_certificate_export_refuses_its_key(auth_client, ra_id, body):
    _refused(_export(auth_client, ra_id, **body))


@pytest.mark.parametrize('fmt', ['pem', 'der', 'p7b'])
def test_the_certificate_alone_is_still_exported(auth_client, ra_id, fmt):
    r = _export(auth_client, ra_id, format=fmt)
    assert r.status_code == 200, r.data
    assert b'PRIVATE KEY' not in r.data


def test_an_ordinary_certificate_keeps_its_key_export(auth_client, create_cert):
    cert = create_cert(cn=f'kept-control-{uuid.uuid4().hex[:6]}.example.test')
    r = _export(auth_client, cert['id'], format='key')
    assert r.status_code == 200 and b'PRIVATE KEY' in r.data


def test_no_key_recovery_request_opens_for_it(auth_client, ra_id):
    r = auth_client.post(f'/api/v2/certificates/{ra_id}/key-recovery',
                         data=json.dumps({'reason': 'need it'}), content_type=JSON)
    _refused(r)


def test_an_approved_recovery_still_hands_out_nothing(app, auth_client, ra_id):
    from models.key_recovery import KeyRecoveryRequest
    with app.app_context():
        row = db.session.get(Certificate, ra_id)
        req = KeyRecoveryRequest(cert_id=ra_id, cert_refid=row.refid, cert_cn='ra', requested_by='admin',
                                 reason='kept', status='approved', decided_at=utc_now())
        db.session.add(req)
        db.session.commit()
        rid = req.id
    try:
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'ra-recover-pass-1'}), content_type=JSON)
        _refused(r)
        with app.app_context():
            assert db.session.get(KeyRecoveryRequest, rid).status == 'approved'
    finally:
        with app.app_context():
            KeyRecoveryRequest.query.filter_by(id=rid).delete()
            db.session.commit()


def test_a_user_certificate_bound_to_it_exports_no_key(app, auth_client, ra_id):
    from models.auth_certificate import AuthCertificate
    with app.app_context():
        row = db.session.get(Certificate, ra_id)
        admin = User.query.filter_by(username='admin').first()
        enrolment = AuthCertificate(
            user_id=admin.id, cert_serial=row.serial_number, cert_pem=base64.b64decode(row.crt),
            cert_subject=row.subject, cert_issuer=row.issuer, cert_fingerprint='',
            name='kept-enrolment', enabled=True)
        db.session.add(enrolment)
        db.session.commit()
        eid = enrolment.id
    try:
        for body in ({'format': 'key'}, {'format': 'pkcs12', 'password': 'ra-export-pass-1'},
                     {'format': 'pem', 'include_key': True}):
            r = auth_client.post(f'/api/v2/user-certificates/{eid}/export', data=json.dumps(body),
                                 content_type=JSON)
            _refused(r)
    finally:
        with app.app_context():
            AuthCertificate.query.filter_by(id=eid).delete()
            db.session.commit()


def test_no_related_cert_request_is_signed_with_it(app, auth_client, ra_id):
    """RFC 9763: related_to signs the attribute with the stored key of the certificate it names."""
    before = _csr_count(app)
    r = auth_client.post('/api/v2/csrs', data=json.dumps({
        'cn': f'kept-related-{uuid.uuid4().hex[:6]}.example.test', 'related_to': ra_id}),
        content_type=JSON)
    _refused(r)
    assert 'relatedCertRequest' in r.get_json()['message']
    assert _csr_count(app) == before


def test_the_related_signer_never_hands_out_its_key(app, ra_id):
    """The service refuses too, whatever route calls it."""
    from services.cert.mixins.csr import RelatedSignerError, _related_signer
    with app.app_context():
        with pytest.raises(RelatedSignerError, match='relatedCertRequest'):
            _related_signer(ra_id)


def test_an_import_does_not_replace_it(app, auth_client, ra_id):
    """Same subject and issuer with update_existing: an outside key never lands under the RA."""
    import base64
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from datetime import datetime, timedelta, timezone
    with app.app_context():
        row = db.session.get(Certificate, ra_id)
        before = (row.crt, row.prv)
        ra = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(ra.subject).issuer_name(ra.issuer)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    pem = (cert.public_bytes(serialization.Encoding.PEM).decode()
           + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()).decode())
    r = auth_client.post('/api/v2/certificates/import', data={'pem_content': pem, 'update_existing': 'true'},
                         content_type='multipart/form-data')
    assert r.status_code == 409, r.data
    assert KEPT in r.get_json()['message']
    with app.app_context():
        row = db.session.get(Certificate, ra_id)
        assert (row.crt, row.prv) == before


def _csr_count(app):
    with app.app_context():
        return Certificate.query.filter(Certificate.csr.isnot(None)).count()


class TestDeploy:

    @pytest.fixture
    def target_id(self, auth_client):
        r = auth_client.post('/api/v2/deploy/targets', data=json.dumps({
            'name': f'kept-{uuid.uuid4().hex[:6]}', 'host': 'h.example.test', 'username': 'u'}),
            content_type=JSON)
        assert r.status_code in (200, 201), r.data
        return r.get_json()['data']['id']

    def test_a_binding_never_sends_its_key(self, auth_client, target_id, ra_id):
        r = auth_client.post('/api/v2/deploy/bindings', data=json.dumps({
            'target_id': target_id, 'certificate_id': ra_id,
            'cert_path': '/etc/ssl/ra.crt', 'key_path': '/etc/ssl/ra.key'}), content_type=JSON)
        _refused(r)

    def test_a_binding_cannot_start_sending_it(self, app, auth_client, target_id, ra_id, monkeypatch):
        from services.deploy.service import DeployService
        monkeypatch.setattr(DeployService, 'deploy_binding_update_now', staticmethod(lambda *a, **k: None))
        r = auth_client.post('/api/v2/deploy/bindings', data=json.dumps({
            'target_id': target_id, 'certificate_id': ra_id, 'cert_path': '/etc/ssl/ra.crt'}),
            content_type=JSON)
        assert r.status_code in (200, 201), r.data
        bid = r.get_json()['data']['id']
        r = auth_client.patch(f'/api/v2/deploy/bindings/{bid}', data=json.dumps({'key_path': '/etc/ssl/ra.key'}),
                              content_type=JSON)
        _refused(r)

    @pytest.fixture
    def http_target_id(self, auth_client):
        r = auth_client.post('/api/v2/deploy/targets', data=json.dumps({
            'name': f'kept-http-{uuid.uuid4().hex[:6]}', 'kind': 'http',
            'url': 'https://fw.example.test/api/cert', 'allow_private_key': True,
            'body_template': '{"cert": {{cert_pem|json}}, "key": {{key_pem|json}}}'}),
            content_type=JSON)
        assert r.status_code in (200, 201), r.data
        return r.get_json()['data']['id']

    def test_an_http_binding_whose_template_sends_the_key_is_a_403(self, auth_client, http_target_id,
                                                                   target_id, ra_id, monkeypatch):
        from services.deploy.service import DeployService
        monkeypatch.setattr(DeployService, 'deploy_binding_update_now', staticmethod(lambda *a, **k: None))
        _refused(auth_client.post('/api/v2/deploy/bindings', data=json.dumps({
            'target_id': http_target_id, 'certificate_id': ra_id}), content_type=JSON))
        # An update re-validates against the template too
        r = auth_client.post('/api/v2/deploy/bindings', data=json.dumps({
            'target_id': target_id, 'certificate_id': ra_id, 'cert_path': '/etc/ssl/ra.crt'}),
            content_type=JSON)
        assert r.status_code in (200, 201), r.data
        from models.deploy import DeployBinding
        bid = r.get_json()['data']['id']
        with auth_client.application.app_context():
            binding = db.session.get(DeployBinding, bid)
            binding.target_id, binding.cert_path = http_target_id, None
            db.session.commit()
        _refused(auth_client.patch(f'/api/v2/deploy/bindings/{bid}', data=json.dumps({'chain_variant': 'auto'}),
                                   content_type=JSON))

    def test_a_delivery_never_reads_it(self, app, ra_id):
        """A binding written before, or a target whose template changes later: the push itself refuses."""
        from types import SimpleNamespace
        from services.deploy.service import DeployService
        with app.app_context():
            row = db.session.get(Certificate, ra_id)
            binding = SimpleNamespace(cert_path='/etc/ssl/ra.crt', key_path='/etc/ssl/ra.key',
                                      fullchain_path=None, include_root=False, chain_variant='auto')
            with pytest.raises(ValueError, match=KEPT):
                DeployService.resolve_files(binding, row)
            # An HTTP push leaves key_pem absent: a template naming it fails loudly
            http = SimpleNamespace(include_root=False, chain_variant='auto',
                                   target=SimpleNamespace(allow_private_key=True))
            variables = DeployService.resolve_variables(http, row)
            assert 'key_pem' not in variables and variables['cert_pem']
            target = SimpleNamespace(url='https://h.example.test/cert', body_template='{{key_pem}}')
            with pytest.raises(ValueError, match=KEPT):
                DeployService.validate_http_binding(target, row, {})


class TestMtls:
    """The RA is no sign-in certificate: never assigned, never offered, its key never in a PKCS#12."""

    def test_assigning_it_is_a_403(self, app, auth_client, ra_id):
        from models.auth_certificate import AuthCertificate
        try:
            r = auth_client.post('/api/v2/mtls/assign', data=json.dumps({
                'cert_id': ra_id, 'password': 'changeme123'}), content_type=JSON)
            _refused(r)
        finally:
            with app.app_context():
                serial = db.session.get(Certificate, ra_id).serial_number
                AuthCertificate.query.filter_by(cert_serial=serial).delete()
                db.session.commit()

    def test_it_is_not_offered_for_assignment(self, auth_client, ra_id):
        r = auth_client.get('/api/v2/mtls/available-certificates')
        assert r.status_code == 200, r.data
        assert ra_id not in {c['id'] for c in r.get_json()['data']}

    def test_an_enrolment_of_it_downloads_no_pkcs12(self, app, auth_client, ra_id):
        from models.auth_certificate import AuthCertificate
        with app.app_context():
            row = db.session.get(Certificate, ra_id)
            admin = User.query.filter_by(username='admin').first()
            enrolment = AuthCertificate(
                user_id=admin.id, cert_serial=row.serial_number, cert_pem=base64.b64decode(row.crt),
                cert_subject=row.subject, cert_issuer=row.issuer, cert_fingerprint='',
                name='kept-mtls', enabled=True)
            db.session.add(enrolment)
            db.session.commit()
            eid = enrolment.id
        try:
            _refused(auth_client.post(f'/api/v2/mtls/certificates/{eid}/download', data=json.dumps({
                'format': 'pkcs12', 'password': 'ra-export-pass-1'}), content_type=JSON))
            r = auth_client.post(f'/api/v2/mtls/certificates/{eid}/download',
                                 data=json.dumps({'format': 'pem'}), content_type=JSON)
            assert r.status_code == 200 and b'PRIVATE KEY' not in r.data
        finally:
            with app.app_context():
                AuthCertificate.query.filter_by(id=eid).delete()
                db.session.commit()


class TestAcmeClientReuse:
    """key_source=reuse would copy the RA's key into a new, exportable certificate."""

    def test_an_order_reusing_its_key_is_a_403(self, auth_client, ra_id, monkeypatch):
        from services.acme.acme_client_service import AcmeClientService

        class Stub:
            def create_order(self, **_kw):
                return False, 'order stub reached', None
        monkeypatch.setattr(AcmeClientService, 'for_issuance', classmethod(lambda cls, **_kw: Stub()))
        _refused(auth_client.post('/api/v2/acme/client/request', json={
            'domains': ['reuse-ra.example.com'], 'email': 'ops@example.test', 'challenge_type': 'http-01',
            'environment': 'staging', 'key_source': 'reuse', 'source_certificate_id': ra_id}))

    def test_a_stored_order_never_finalizes_with_it(self, app, ra_id):
        from types import SimpleNamespace
        from services.acme.acme_client_service import AcmeClientService
        order = SimpleNamespace(id=0, key_source='reuse', source_certificate_id=ra_id, certificate_id=None,
                                pending_key=None, csr_pem=None, key_type=None)
        service = AcmeClientService.__new__(AcmeClientService)
        with app.app_context():
            key, csr, keep, error = service._finalize_key(order, ['reuse-ra.example.com'], 'reuse-ra.example.com')
            assert (key, csr, keep) == (None, None, False) and KEPT in error
            pem, error = service.held_finalize_key(order)
            assert pem is None and KEPT in error


class TestServedByUcm:
    """No TLS or SAML role takes the RA: its key would sign or decrypt outside SCEP."""

    def test_https_does_not_apply_it(self, auth_client, ra_id, monkeypatch):
        import services.https_binding as https_binding

        def never(*_a, **_k):
            raise AssertionError('the RA certificate was written as the HTTPS certificate')
        monkeypatch.setattr(https_binding, 'materialize_https_cert', never)
        _refused(auth_client.post('/api/v2/system/https/apply', data=json.dumps({'cert_id': ra_id}),
                                  content_type=JSON))

    def test_the_acme_public_vhost_does_not_take_it(self, app, auth_client, ra_id):
        from models import SystemConfig
        try:
            _refused(auth_client.patch('/api/v2/settings/general', data=json.dumps({
                'acme_public_tls_cert_id': ra_id}), content_type=JSON))
        finally:
            with app.app_context():
                SystemConfig.query.filter_by(key='acme_public_tls_cert_id').delete()
                db.session.commit()

    def test_a_saml_provider_does_not_take_it_as_sp_certificate(self, app, auth_client, ra_id):
        from models.sso import SSOProvider
        name = f'kept-saml-{uuid.uuid4().hex[:6]}'
        try:
            _refused(auth_client.post('/api/v2/sso/providers', data=json.dumps({
                'name': name, 'provider_type': 'saml', 'saml_sp_cert_source': str(ra_id)}),
                content_type=JSON))
        finally:
            with app.app_context():
                SSOProvider.query.filter_by(name=name).delete()
                db.session.commit()
        with app.app_context():
            row = SSOProvider(name=f'kept-saml-{uuid.uuid4().hex[:6]}', provider_type='ldap')
            db.session.add(row)
            db.session.commit()
            pid = row.id
        try:
            _refused(auth_client.put(f'/api/v2/sso/providers/{pid}', data=json.dumps({
                'saml_sp_cert_source': str(ra_id)}), content_type=JSON))
        finally:
            with app.app_context():
                SSOProvider.query.filter_by(id=pid).delete()
                db.session.commit()

    def test_a_provider_saved_with_it_signs_with_the_https_certificate(self, app, ra_id, tmp_path,
                                                                       monkeypatch):
        from types import SimpleNamespace
        from api.v2.sso import saml_sp
        from config.settings import Config
        https = tmp_path / 'https.pem'
        https.write_bytes(_self_signed().public_bytes(serialization.Encoding.PEM))
        monkeypatch.setattr(Config, 'HTTPS_CERT_PATH', str(https))
        with app.app_context():
            ra_pem = base64.b64decode(db.session.get(Certificate, ra_id).crt).decode()
            cert_pem, _ = saml_sp.load_sp_credentials(SimpleNamespace(saml_sp_cert_source=str(ra_id)))
        assert cert_pem == https.read_text() and cert_pem != ra_pem

    def test_it_is_no_saml_sp_candidate(self, auth_client, ra_id):
        r = auth_client.get('/api/v2/sso/saml/certificates')
        assert r.status_code == 200, r.data
        assert str(ra_id) not in {c['id'] for c in r.get_json()['data']}


def _self_signed():
    import datetime
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'https.example.test')])
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256()))


class TestCandidates:
    """A kept key is no candidate for a signing role, even under an EKU that would qualify it."""

    @staticmethod
    def _kept(app, cert_id):
        with app.app_context():
            db.session.get(Certificate, cert_id).source = 'scep_ra'
            db.session.commit()

    def test_not_an_ocsp_responder_candidate(self, app, auth_client, create_ca):
        ca = create_ca(cn='Kept OCSP CA')
        r = auth_client.post('/api/v2/certificates', data=json.dumps({
            'cn': 'kept-ocsp.example.test', 'ca_id': ca['id'], 'validity_days': 60, 'key_type': 'RSA 2048',
            'cert_type': 'server', 'extra_ekus': ['1.3.6.1.5.5.7.3.9']}), content_type=JSON)
        assert r.status_code in (200, 201), r.data
        cert_id = r.get_json()['data']['id']
        url = f"/api/v2/cas/{ca['id']}/eligible-ocsp-responders"
        assert cert_id in {c['id'] for c in auth_client.get(url).get_json()['data']}
        self._kept(app, cert_id)
        assert cert_id not in {c['id'] for c in auth_client.get(url).get_json()['data']}

    def test_not_a_tsa_signer_candidate(self, app, auth_client, create_cert):
        cert = create_cert(cn='kept-tsa-signer', extra_ekus=['1.3.6.1.5.5.7.3.8'])

        def listed():
            return {c['refid'] for c in auth_client.get('/api/v2/tsa/signer-candidates').get_json()['data']}
        assert cert['refid'] in listed()
        self._kept(app, cert['id'])
        assert cert['refid'] not in listed()


@pytest.mark.parametrize('source', ['scep_ra', 'est_key_generator'])
def test_an_internal_signer_is_not_renewed_in_place(app, auth_client, create_cert, source):
    """UCM replaces it itself (a new key, its pointer moved): an in-place renewal would bypass that."""
    cert_id = create_cert(cn=f'kept-renew-{uuid.uuid4().hex[:6]}.example.test')['id']
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        row.source = source
        serial = row.serial_number
        db.session.commit()
    r = auth_client.post(f'/api/v2/certificates/{cert_id}/renew', data=json.dumps({}), content_type=JSON)
    assert r.status_code == 409, r.data
    with app.app_context():
        assert db.session.get(Certificate, cert_id).serial_number == serial

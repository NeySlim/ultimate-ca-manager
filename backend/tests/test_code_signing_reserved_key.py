"""While a profile signs with a certificate its private key leaves UCM by no route (#537).

One test per way out; `utils/kept_keys.py` is the single rule they all ask."""
import base64
import json
import uuid
from types import SimpleNamespace

import pytest

from models import CA, Certificate, User, db
from tests.code_signing_support import BASE, Api, clear
from tests.test_code_signing import _row, pki  # noqa: F401  (fixture)
from tests.test_code_signing_profiles import tsa  # noqa: F401  (fixture)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

KEPT = 'code signing profile'
SECRET = 'key-export-pass-1'
KEY_BODIES = [{'format': 'key'}, {'format': 'pem', 'include_key': True}, {'format': 'pkcs12', 'password': SECRET},
              {'format': 'pfx', 'password': SECRET}, {'format': 'jks', 'password': SECRET}]


@pytest.fixture
def api(app, auth_client, tsa):  # noqa: F811
    clear(app)
    yield Api(app, auth_client)
    clear(app)


@pytest.fixture
def held(app, api, create_cert, pki):  # noqa: F811
    """A certificate UCM made from its own request, bound to a profile: (id, refid, profile)."""
    with app.app_context():
        issuing = CA.query.filter_by(refid=pki['cas']['issuing']).one().id
    cert = create_cert(cn=f'Code held {uuid.uuid4().hex[:6]}', ca_id=issuing, cert_type='code_signing',
                       key_type='RSA', key_size=2048)
    made = api.profile(cert['refid'], f"held {cert['id']}")
    return SimpleNamespace(id=cert['id'], refid=cert['refid'], profile=made, issuing=issuing)


def _refused(r, status=403):
    assert r.status_code == status, r.data
    assert KEPT in r.get_json()['message'], r.data
    assert b'PRIVATE KEY' not in r.data


def _export(api, cert_id, **body):
    return api.call('POST', f'/api/v2/certificates/{cert_id}/export', body)


@pytest.mark.parametrize('body', KEY_BODIES)
def test_the_export(api, held, body):
    _refused(_export(api, held.id, **body))


@pytest.mark.parametrize('fmt', ['pem', 'der', 'p7b'])
def test_the_certificate_alone_still_leaves(api, held, fmt):
    r = _export(api, held.id, format=fmt)
    assert r.status_code == 200 and b'PRIVATE KEY' not in r.data


def test_the_key_is_free_again_without_a_profile(api, held):
    api.update(held.profile, enabled=False)
    _refused(_export(api, held.id, format='key'))  # a disabled profile still holds it
    assert api.call('DELETE', f"{BASE}/profiles/{held.profile['id']}").status_code == 200
    assert b'PRIVATE KEY' in _export(api, held.id, format='key').data


def test_another_certificate_keeps_its_export(app, api, held, tsa):  # noqa: F811
    with app.app_context():
        other = Certificate.query.filter_by(refid=tsa['rsa2048']).one().id
    assert b'PRIVATE KEY' in _export(api, other, format='key').data


def test_the_bundle_of_its_related_certificate(app, api, held, tsa, monkeypatch):  # noqa: F811
    """The pair is exported from the other member, whose own key is free."""
    from utils import related_cert
    monkeypatch.setattr(related_cert, 'references', lambda *_a: True)
    with app.app_context():
        other = Certificate.query.filter_by(refid=tsa['rsa4096']).one()
        other.related_certificate_id = held.id
        db.session.commit()
        other_id = other.id
    try:
        _refused(_export(api, other_id, format='hybrid-bundle', include_key=True, password=SECRET))
        assert _export(api, other_id, format='hybrid-bundle').status_code == 200
    finally:
        with app.app_context():
            db.session.get(Certificate, other_id).related_certificate_id = None
            db.session.commit()


def _signed_request(app, api, held):
    """A request UCM holds the key of, signed into a certificate, then bound to a profile."""
    r = api.call('POST', '/api/v2/csrs', {'cn': f'Code csr {uuid.uuid4().hex[:6]}', 'key_type': 'RSA 2048'})
    assert r.status_code in (200, 201), r.data
    csr_id = r.get_json()['data']['id']
    r = api.call('POST', f'/api/v2/csrs/{csr_id}/sign', {
        'ca_id': held.issuing, 'cert_type': 'code_signing', 'validity_days': 30})
    assert r.status_code == 200, r.data
    with app.app_context():
        return csr_id, db.session.get(Certificate, csr_id).refid


def test_the_key_of_its_request_and_the_copy_of_it(app, api, held):
    csr_id, refid = _signed_request(app, api, held)
    again = api.call('POST', f'/api/v2/csrs/{csr_id}/resubmit', {})
    assert again.status_code in (200, 201), again.data
    copy_id = again.get_json()['data']['id']
    made = api.profile(refid, 'from a request')
    # The signed row, then the pending copy made before the profile
    for row_id in (csr_id, copy_id):
        _refused(api.call('POST', f'/api/v2/csrs/{row_id}/export', {'format': 'key'}))
        _refused(api.call('GET', f'/api/v2/csrs/{row_id}/export?format=key'))
    with app.app_context():
        db.session.delete(db.session.get(Certificate, copy_id))
        db.session.commit()
    _refused(api.call('POST', f'/api/v2/csrs/{csr_id}/resubmit', {}))
    with app.app_context():
        request = db.session.get(Certificate, csr_id).csr
        assert Certificate.query.filter(Certificate.csr == request).count() == 1
    api.call('DELETE', f"{BASE}/profiles/{made['id']}")


def test_an_exported_request_key_is_a_warning(app, api, held):
    csr_id, refid = _signed_request(app, api, held)
    assert api.call('POST', f'/api/v2/csrs/{csr_id}/export', {'format': 'key'}).status_code == 200
    assert 'key_exported' in {w['code'] for w in api.profile(refid, 'request exported')['warnings']}


def _twin(app, held, **columns):
    """Another row holding the same certificate key, as a renewal that keeps the key leaves."""
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        twin = Certificate(refid=str(uuid.uuid4()), descr='twin', crt=row.crt, prv=row.prv,
                           valid_to=row.valid_to, **columns)
        db.session.add(twin)
        db.session.commit()
        return twin.id


def test_another_row_with_the_same_key(app, api, held):
    _refused(_export(api, _twin(app, held), format='key'))


def test_the_previous_version_of_a_renewed_certificate(app, api, held):
    r = api.call('POST', f'/api/v2/certificates/{held.id}/renew', {'old_certificate': 'keep'})
    assert r.status_code == 200, r.data
    with app.app_context():
        version = Certificate.query.filter_by(version_of_id=held.id).one()
        assert version.prv
        version_id = version.id
    _refused(_export(api, version_id, format='key'))
    _refused(_export(api, held.id, format='key'))


def test_a_copy_of_a_previous_version(app, api, held):
    """Its key is no longer the one of the profile's certificate, yet it signed under the profile."""
    copy_id = _twin(app, held)
    r = api.call('POST', f'/api/v2/certificates/{held.id}/renew', {'old_certificate': 'keep'})
    assert r.status_code == 200, r.data
    with app.app_context():
        version = Certificate.query.filter_by(version_of_id=held.id).one()
        assert version.crt != db.session.get(Certificate, held.id).crt
    _refused(_export(api, copy_id, format='key'))


def test_a_ca_with_the_same_key(app, api, held):
    ca_id = _ca_of(app, held)
    for body in ({'format': 'key'}, {'format': 'pem', 'include_key': True}, {'format': 'pkcs12', 'password': SECRET}):
        _refused(api.call('POST', f'/api/v2/cas/{ca_id}/export', body))


def _ca_of(app, held):
    """A CA holding the key of the profile's certificate; its id."""
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        ca = CA(refid=str(uuid.uuid4()), descr='same key', crt=row.crt, prv=row.prv)
        db.session.add(ca)
        db.session.commit()
        return ca.id


def test_a_ca_with_the_same_key_taken_offline_to_a_file(app, api, held):
    ca_id = _ca_of(app, held)
    body = {'password': 'Offline-Pass-2027!', 'mode': 'file_exported'}
    _refused(api.call('POST', f'/api/v2/cas/{ca_id}/offline', body))
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        assert ca.prv and not ca.offline
    # Sealed under a password it stays in UCM, and its export stays refused
    assert api.call('POST', f'/api/v2/cas/{ca_id}/offline', {**body, 'mode': 'password_protected'}).status_code == 200
    _refused(api.call('POST', f'/api/v2/cas/{ca_id}/export', {'format': 'key'}))
    assert api.call('POST', f'/api/v2/cas/{ca_id}/restore', {'password': body['password']}).status_code == 200
    api.call('DELETE', f"{BASE}/profiles/{held.profile['id']}")
    assert b'PRIVATE KEY' in api.call('POST', f'/api/v2/cas/{ca_id}/offline', body).data


def test_the_sql_dump_of_the_database(app, api, held, tsa, tmp_path, monkeypatch):  # noqa: F811
    """No row of the dump holds the reserved key: certificate, copy, earlier version, pending request, CA."""
    import sqlite3
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from utils.key_codec import load_pem_bytes
    twin, ca_id = _twin(app, held), _ca_of(app, held)
    with app.app_context():
        key = serialization.load_pem_private_key(load_pem_bytes(db.session.get(Certificate, held.id).prv), None)
    request = (x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256())
               .public_bytes(serialization.Encoding.PEM))
    assert api.call('POST', f'/api/v2/certificates/{held.id}/renew', {'old_certificate': 'keep'}).status_code == 200
    with app.app_context():
        version = Certificate.query.filter_by(version_of_id=held.id).one().id
        pending = Certificate(refid=str(uuid.uuid4()), descr='pending', prv='pending-key',
                              csr=base64.b64encode(request).decode())
        db.session.add(pending)
        db.session.commit()
        pending, other = pending.id, Certificate.query.filter_by(refid=tsa['rsa2048']).one().id
        path = str(tmp_path / 'live.db')
        live = sqlite3.connect(path)
        for model in (Certificate, CA):
            table = model.__table__.name
            live.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, prv TEXT)')
            live.executemany(f'INSERT INTO {table} VALUES (?, ?)', [(r.id, f'key-of-{r.id}' if r.prv else None) for r in model.query])
        live.commit()
        live.close()
    monkeypatch.setitem(app.config, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{path}')
    r = api.call('GET', '/api/v2/system/database/export')
    assert r.status_code == 200, r.data
    dumped = sqlite3.connect(':memory:')
    dumped.executescript(r.get_data(as_text=True))
    keys = dict(dumped.execute('SELECT id, prv FROM certificates'))
    assert [keys[i] for i in (held.id, twin, version, pending)] == [None] * 4
    assert dumped.execute('SELECT prv FROM certificate_authorities WHERE id = ?', (ca_id,)).fetchone() == (None,)
    assert keys[other] == f'key-of-{other}'
    assert sqlite3.connect(path).execute('SELECT prv FROM certificates WHERE id = ?', (held.id,)).fetchone()[0]


def test_the_export_of_the_certificate_service(app, held):
    """No route calls it today: the next one that does finds it closed."""
    from services.cert_service import CertificateService
    from utils.kept_keys import KeyKeptError
    with app.app_context():
        for call in (lambda: CertificateService.export_certificate(held.id, 'pkcs12', SECRET),
                     lambda: CertificateService.export_certificate_with_options(held.id, 'pkcs12', password=SECRET),
                     lambda: CertificateService.export_certificate_with_options(held.id, include_key=True)):
            with pytest.raises(KeyKeptError, match=KEPT):
                call()
        assert b'PRIVATE KEY' not in CertificateService.export_certificate_with_options(held.id)


def test_key_recovery_asked_and_already_approved(app, api, held):
    from models.key_recovery import KeyRecoveryRequest
    _refused(api.call('POST', f'/api/v2/certificates/{held.id}/key-recovery', {'reason': 'need it'}))
    with app.app_context():
        request = KeyRecoveryRequest(cert_id=held.id, cert_refid=held.refid, cert_cn='held', requested_by='admin',
                                     reason='before the profile', status='approved', decided_at=utc_now())
        db.session.add(request)
        db.session.commit()
        rid = request.id
    try:
        _refused(api.call('POST', f'/api/v2/key-recovery/{rid}/recover', {'password': SECRET}))
    finally:
        with app.app_context():
            KeyRecoveryRequest.query.filter_by(id=rid).delete()
            db.session.commit()


@pytest.fixture
def enrolment(app, held):
    from models.auth_certificate import AuthCertificate
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        enrolled = AuthCertificate(
            user_id=User.query.filter_by(username='admin').one().id, cert_serial=row.serial_number,
            cert_pem=base64.b64decode(row.crt), cert_subject=row.subject, cert_issuer=row.issuer,
            cert_fingerprint='', name='held', enabled=True)
        db.session.add(enrolled)
        db.session.commit()
        eid = enrolled.id
    yield eid
    with app.app_context():
        AuthCertificate.query.filter_by(id=eid).delete()
        db.session.commit()


def test_the_user_certificate_routes(api, enrolment):
    for body in KEY_BODIES:
        _refused(api.call('POST', f'/api/v2/user-certificates/{enrolment}/export', body))


def test_the_mtls_download_and_assignment(app, api, held, enrolment):
    _refused(api.call('POST', f'/api/v2/mtls/certificates/{enrolment}/download',
                      {'format': 'pkcs12', 'password': SECRET}))
    with app.app_context():
        db.session.get(Certificate, held.id).cert_type = 'usr_cert'
        db.session.commit()
    _refused(api.call('POST', '/api/v2/mtls/assign', {'cert_id': held.id, 'password': 'changeme123'}))


def test_a_deployment_asked_changed_or_already_there(app, api, held, monkeypatch):
    from services.deploy.service import DeployService
    monkeypatch.setattr(DeployService, 'push_now', staticmethod(lambda *a, **k: None))
    targets = [api.call('POST', '/api/v2/deploy/targets', body).get_json()['data']['id'] for body in (
        {'name': f'cs-{uuid.uuid4().hex[:6]}', 'host': 'h.example.test', 'username': 'u'},
        {'name': f'cs-{uuid.uuid4().hex[:6]}', 'kind': 'http', 'url': 'https://fw.example.test/api/cert',
         'allow_private_key': True, 'body_template': '{"key": {{key_pem|json}}}'})]
    ssh, http = targets
    try:
        named = {'certificate_id': held.id, 'target_id': ssh, 'cert_path': '/etc/cs.crt'}
        _refused(api.call('POST', '/api/v2/deploy/bindings', {**named, 'key_path': '/etc/cs.key'}))
        _refused(api.call('POST', '/api/v2/deploy/bindings', {'certificate_id': held.id, 'target_id': http}))
        r = api.call('POST', '/api/v2/deploy/bindings', named)
        assert r.status_code in (200, 201), r.data
        _refused(api.call('PATCH', f"/api/v2/deploy/bindings/{r.get_json()['data']['id']}",
                          {'key_path': '/etc/cs.key'}))
        # The binding of before the profile: its next delivery carries no key
        with app.app_context():
            row = db.session.get(Certificate, held.id)
            with pytest.raises(ValueError, match=KEPT):
                DeployService.resolve_files(SimpleNamespace(
                    cert_path='/etc/cs.crt', key_path='/etc/cs.key', fullchain_path=None, include_root=False,
                    chain_variant='auto'), row)
            assert 'key_pem' not in DeployService.resolve_variables(SimpleNamespace(
                include_root=False, chain_variant='auto', target=SimpleNamespace(allow_private_key=True)), row)
    finally:
        for target in targets:
            api.call('DELETE', f'/api/v2/deploy/targets/{target}')


def test_an_acme_order_reusing_the_key(app, api, held, monkeypatch):
    from services.acme.acme_client_service import AcmeClientService

    class Stub:
        def create_order(self, **_kw):
            return False, 'order stub reached', None
    monkeypatch.setattr(AcmeClientService, 'for_issuance', classmethod(lambda cls, **_kw: Stub()))
    _refused(api.call('POST', '/api/v2/acme/client/request', {
        'domains': ['reuse-cs.example.com'], 'email': 'ops@example.test', 'challenge_type': 'http-01',
        'environment': 'staging', 'key_source': 'reuse', 'source_certificate_id': held.id}))
    order = SimpleNamespace(id=0, key_source='reuse', source_certificate_id=held.id, certificate_id=None,
                            pending_key=None, csr_pem=None, key_type=None)
    service = AcmeClientService.__new__(AcmeClientService)
    with app.app_context():
        key, csr, keep, error = service._finalize_key(order, ['reuse-cs.example.com'], 'reuse-cs.example.com')
        assert (key, csr, keep) == (None, None, False) and KEPT in error
        assert service.held_finalize_key(order)[0] is None


def test_ucm_s_own_servers(app, api, held, monkeypatch):
    import services.https_binding as https_binding

    def never(*_a, **_k):
        raise AssertionError('the key was written to the HTTPS files')
    monkeypatch.setattr(https_binding, 'materialize_https_cert', never)
    _refused(api.call('POST', '/api/v2/system/https/apply', {'cert_id': held.id}))
    _refused(api.call('PATCH', '/api/v2/settings/general', {'acme_public_tls_cert_id': held.id}))
    _refused(api.call('POST', '/api/v2/sso/providers', {
        'name': 'cs-saml', 'provider_type': 'saml', 'saml_sp_cert_source': str(held.id)}))


def test_a_related_cert_request(api, held):
    _refused(api.call('POST', '/api/v2/csrs', {'cn': 'cs-related.example.test', 'related_to': held.id}))


def test_an_import_never_replaces_it(app, api, held, tsa):  # noqa: F811
    """A key from outside would sign under the profile."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from datetime import datetime, timedelta, timezone
    from tests.test_code_signing import _ca_key
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        before, stored = (row.crt, row.prv), x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        ca_cert, ca_key = _ca_key(tsa['cas']['issuing'])
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(stored.subject).issuer_name(ca_cert.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now).not_valid_after(now + timedelta(days=900)).sign(ca_key, hashes.SHA256()))
    pem = (cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())).decode()
    r = api.admin.post('/api/v2/certificates/import', data={'pem_content': pem, 'update_existing': 'true'},
                       content_type='multipart/form-data')
    _refused(r, 409)
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        assert (row.crt, row.prv) == before


def test_no_list_offers_it_for_another_role(api, held):
    for path in ('/api/v2/mtls/available-certificates', '/api/v2/sso/saml/certificates',
                 '/api/v2/tsa/signer-candidates', f'/api/v2/cas/{held.issuing}/eligible-ocsp-responders'):
        r = api.call('GET', path)
        assert r.status_code == 200, r.data
        assert held.refid not in json.dumps(r.get_json()) and str(held.id) not in {
            str(row.get('id')) for row in r.get_json()['data']}


def test_an_account_limited_to_its_ca_gets_no_key_either(app, api, held, drop_new_users):
    """#464: read:private_keys on the issuing CA opens the ordinary keys, not this one."""
    from models.ca_scope import CustomRoleCAScope
    from models.rbac import CustomRole
    with app.app_context():
        role = CustomRole(name='cs-scoped', permissions=[],
                          scoped_permissions=['read:certificates', 'read:private_keys'])
        db.session.add(role)
        db.session.flush()
        db.session.add(CustomRoleCAScope(role_id=role.id, ca_id=held.issuing))
        user = User(username='cs-scoped', email='cs-scoped@test.local', role='none', active=True,
                    custom_role_id=role.id)
        user.set_password('TestPass123!')
        db.session.add(user)
        db.session.commit()
        role_id = role.id
    client = app.test_client()
    assert client.post('/api/v2/auth/login', json={'username': 'cs-scoped',
                                                   'password': 'TestPass123!'}).status_code == 200
    try:
        r = client.post(f'/api/v2/certificates/{held.id}/export', json={'format': 'key'})
        _refused(r)
        assert client.get(f'{BASE}/profiles').status_code == 403
    finally:
        with app.app_context():
            CustomRoleCAScope.query.filter_by(role_id=role_id).delete()
            User.query.filter_by(username='cs-scoped').delete()
            CustomRole.query.filter_by(id=role_id).delete()
            db.session.commit()


def test_an_encrypted_backup_still_carries_it(app, held):
    from services.backup_service import BackupService
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        assert 'PRIVATE KEY' in str(BackupService()._certificate_row(row))


# ---- Deletion ---------------------------------------------------------------------

def test_nor_by_a_purge_or_an_enrolment_removed(app, held):
    from services.cert_service import CertificateService
    with app.app_context():
        assert CertificateService.delete_certificate(held.id) is False
        assert db.session.get(Certificate, held.id) is not None


def test_its_certificate_is_not_deleted(app, api, held):
    with app.app_context():
        row = db.session.get(Certificate, held.id)
        row.revoked, row.valid_to = True, utc_now()
        db.session.commit()
    r = api.call('DELETE', f'/api/v2/certificates/{held.id}')
    _refused(r, 409)
    r = api.call('POST', '/api/v2/certificates/bulk/delete', {'ids': [held.id]})
    assert KEPT in json.dumps(r.get_json()), r.data
    with app.app_context():
        assert db.session.get(Certificate, held.id) is not None


def test_nor_with_the_tree_of_its_ca(app, api, held):
    from services.ca import tree_deletion
    with app.app_context():
        from flask import g
        with app.test_request_context():
            g.permissions, g.ca_scope = ['*'], {}
            found = tree_deletion.tree_blockers([db.session.get(CA, held.issuing)])
    assert any(KEPT in blocker['message'] for blocker in found), found

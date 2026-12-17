"""A TLS subordinate CA made under a CA in the CA/Browser Forum mode by another path than
POST /cas (a CSR signed as an intermediate CA, an import with its key) is in the mode too (BR 1.1,
#483), and is refused as a creation would be when it could not publish its CRL."""
import base64
import datetime
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, Certificate, db
from services.cabf import is_gated
from tests.test_cabf_mode import (  # noqa: F401 (fixtures)
    BASE_URL, JSON, _mode_ca, _problem, no_caa, protocol_base_url, signatures)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Test Org'),
                      x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ca_csr_row(app, key, eku=ExtendedKeyUsageOID.SERVER_AUTH):
    """A CA request whose key UCM holds (uploaded with it, not generated)."""
    from security.encryption import encrypt_private_key
    csr = (x509.CertificateSigningRequestBuilder().subject_name(_name(f'CABF CSR sub {uuid.uuid4().hex[:6]}'))
           .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
           .add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
           .sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='CABF CSR sub', source='manual', imported_from='csr',
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode(),
                          prv=encrypt_private_key(base64.b64encode(pem).decode()))
        db.session.add(row)
        db.session.commit()
        return row.id


def _sign_as_ca(auth_client, cert_id, parent_id, eku='serverAuth'):
    return auth_client.post(f'/api/v2/csrs/{cert_id}/sign', content_type=JSON, data=json.dumps(
        {'ca_id': parent_id, 'cert_type': 'intermediate_ca', 'validity_days': 1825, 'extra_ekus': [eku]}))


def _root(app, create_ca):
    root = _mode_ca(app, create_ca)
    with app.app_context():
        row = db.session.get(CA, root['id'])
        row.cps_enabled, row.cps_uri = True, 'http://pki.example.com/cps'
        db.session.commit()
    return root


def _cas(app):
    with app.app_context():
        return {c.id for c in CA.query.all()}


def _assert_in_mode(app, ca_id):
    from services.hsm.ca_key_loader import get_ca_signing_key
    with app.app_context():
        row = db.session.get(CA, ca_id)
        assert row.cabf_mode is True and row.cabf_enabled_at and row.cabf_validation_type == 'dv'
        assert row.cdp_enabled and row.get_cdp_urls() == [f'{BASE_URL}/cdp/{row.url_ref}.crl']
        assert is_gated(get_ca_signing_key(row))


def test_a_csr_signed_as_a_tls_subordinate_is_in_the_mode(app, auth_client, create_ca):
    root = _root(app, create_ca)
    cert_id = _ca_csr_row(app, ec.generate_private_key(ec.SECP256R1()))
    before = _cas(app)
    r = _sign_as_ca(auth_client, cert_id, root['id'])
    assert r.status_code in (200, 201), r.get_json()
    (new,) = _cas(app) - before
    _assert_in_mode(app, new)


def test_a_csr_signed_as_a_non_tls_subordinate_stays_out_of_scope(app, auth_client, create_ca):
    """BR 7.1.2.3: a CA whose certificate excludes serverAuth is out of the requirements."""
    root = _root(app, create_ca)
    cert_id = _ca_csr_row(app, ec.generate_private_key(ec.SECP256R1()), eku=ExtendedKeyUsageOID.CLIENT_AUTH)
    before = _cas(app)
    r = _sign_as_ca(auth_client, cert_id, root['id'], eku='clientAuth')
    assert r.status_code in (200, 201), r.get_json()
    (new,) = _cas(app) - before
    with app.app_context():
        assert db.session.get(CA, new).cabf_mode is False


def test_a_csr_signed_as_a_tls_subordinate_that_cannot_publish_is_refused(app, auth_client, create_ca,
                                                                          signatures, monkeypatch):
    import utils.protocol_url as protocol_url
    root = _root(app, create_ca)
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: None)
    cert_id = _ca_csr_row(app, ec.generate_private_key(ec.SECP256R1()))
    before = _cas(app)
    signatures.clear()
    r = _sign_as_ca(auth_client, cert_id, root['id'])
    assert 'cabf.protocol_base_url_missing' in _problem(r)
    assert signatures == []  # refused before the parent signs
    assert _cas(app) == before
    with app.app_context():
        assert db.session.get(Certificate, cert_id).crt in (None, '')


def _signed_by(app, root_id, key, eku=ExtendedKeyUsageOID.SERVER_AUTH):
    """A subordinate CA certificate the root's own key signs outside UCM."""
    from security.encryption import decrypt_private_key
    with app.app_context():
        row = db.session.get(CA, root_id)
        root_cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        root_key = serialization.load_pem_private_key(base64.b64decode(decrypt_private_key(row.prv)), None)
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(_name(f'CABF imported sub {uuid.uuid4().hex[:6]}'))
            .issuer_name(root_cert.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=1825))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
                           critical=False)
            .add_extension(x509.CRLDistributionPoints([x509.DistributionPoint(
                [x509.UniformResourceIdentifier('http://pki.example.com/root.crl')], None, None, None)]),
                critical=False)
            .add_extension(x509.CertificatePolicies([x509.PolicyInformation(
                x509.ObjectIdentifier('2.5.29.32.0'), None)]), critical=False)
            .sign(root_key, hashes.SHA256()))


def _import(auth_client, certificate, key):
    pem = (certificate.public_bytes(serialization.Encoding.PEM)
           + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()))
    return auth_client.post('/api/v2/cas/import', data={'pem_content': pem.decode()},
                            content_type='multipart/form-data')


def test_a_tls_subordinate_imported_with_its_key_is_in_the_mode(app, auth_client, create_ca):
    root = _root(app, create_ca)
    key = ec.generate_private_key(ec.SECP256R1())
    r = _import(auth_client, _signed_by(app, root['id'], key), key)
    assert r.status_code == 201, r.get_json()
    _assert_in_mode(app, r.get_json()['data']['id'])


def test_a_tls_subordinate_imported_unpublished_is_refused(app, auth_client, create_ca, monkeypatch):
    import utils.protocol_url as protocol_url
    root = _root(app, create_ca)
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com')
    key = ec.generate_private_key(ec.SECP256R1())
    before = _cas(app)
    r = _import(auth_client, _signed_by(app, root['id'], key), key)
    assert 'cabf.cdp_not_http' in _problem(r)
    assert _cas(app) == before


# Every other import that makes a CA under one in the mode (BR 1.1): one path each, a chain whose
# subordinate is listed before its parent, so the mode flows down past the end of batch relink.

def _root_material(app, root_id):
    from security.encryption import decrypt_private_key
    with app.app_context():
        row = db.session.get(CA, root_id)
        return (x509.load_pem_x509_certificate(base64.b64decode(row.crt)),
                serialization.load_pem_private_key(base64.b64decode(decrypt_private_key(row.prv)), None))


def _sub_under(issuer_cert, issuer_key, key, path_length=None, subject=None, public_key=None, minutes_ago=5):
    now = datetime.datetime.now(datetime.timezone.utc)
    public_key = public_key or key.public_key()
    return (x509.CertificateBuilder().subject_name(subject or _name(f'CABF chain sub {uuid.uuid4().hex[:6]}'))
            .issuer_name(issuer_cert.subject).public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=minutes_ago)).not_valid_after(now + datetime.timedelta(days=1500))
            .add_extension(x509.BasicConstraints(ca=True, path_length=path_length), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                           critical=False)
            .add_extension(x509.CRLDistributionPoints([x509.DistributionPoint(
                [x509.UniformResourceIdentifier('http://pki.example.com/up.crl')], None, None, None)]),
                critical=False)
            .add_extension(x509.CertificatePolicies([x509.PolicyInformation(
                x509.ObjectIdentifier('2.5.29.32.0'), None)]), critical=False)
            .sign(issuer_key, hashes.SHA256()))


def _chain(app, create_ca):
    """(root id, [(certificate, key) of the grandchild, of the child]): the grandchild comes first."""
    root = _root(app, create_ca)
    root_cert, root_key = _root_material(app, root['id'])
    child_key, grand_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    child = _sub_under(root_cert, root_key, child_key, path_length=1)
    grand = _sub_under(child, child_key, grand_key, path_length=0)
    return root['id'], [(grand, grand_key), (child, child_key)]


def _pem(certificate, key=None):
    out = certificate.public_bytes(serialization.Encoding.PEM)
    if key is not None:
        out += key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
    return out


def _ids_of(app, pairs):
    """The CA records holding these certificates (an importer may store neither serial nor subject)."""
    from services.cabf.preflight import _certificate
    with app.app_context():
        stored = [(_certificate(ca), ca.id) for ca in CA.query.all() if ca.crt]
    held = {cert.serial_number: ca_id for cert, ca_id in stored if cert is not None}
    return [held[c.serial_number] for c, _ in pairs]


def test_a_tls_subordinate_imported_as_a_certificate_is_in_the_mode(app, auth_client, create_ca):
    """POST /api/v2/certificates/import stores a CA certificate in the CA table."""
    root = _root(app, create_ca)
    key = ec.generate_private_key(ec.SECP256R1())
    r = auth_client.post('/api/v2/certificates/import', data={
        'pem_content': _pem(_signed_by(app, root['id'], key), key).decode()}, content_type='multipart/form-data')
    assert r.status_code == 201, r.get_json()
    _assert_in_mode(app, r.get_json()['data']['id'])


def test_a_chain_smart_imported_under_a_ca_in_the_mode_is_in_it(app, auth_client, create_ca):
    _root_id, pairs = _chain(app, create_ca)
    content = b''.join(_pem(c, k) for c, k in pairs).decode()
    r = auth_client.post('/api/v2/import/execute', content_type=JSON, data=json.dumps({'content': content}))
    assert r.status_code == 200 and r.get_json()['data']['cas_imported'] == 2, r.get_json()
    for ca_id in _ids_of(app, pairs):
        _assert_in_mode(app, ca_id)


def test_a_smart_import_the_mode_refuses_stores_nothing(app, auth_client, create_ca, monkeypatch):
    import utils.protocol_url as protocol_url
    _root_id, pairs = _chain(app, create_ca)
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com')
    before = _cas(app)
    content = b''.join(_pem(c, k) for c, k in pairs).decode()
    r = auth_client.post('/api/v2/import/execute', content_type=JSON, data=json.dumps({'content': content}))
    assert 'cabf.cdp_not_http' in _problem(r)
    assert _cas(app) == before


def _opnsense_rows(pairs):
    return [{'uuid': str(uuid.uuid4()), 'refid': uuid.uuid4().hex[:13], 'descr': f'OPN {c.serial_number}',
             'crt': base64.b64encode(_pem(c)).decode(), 'prv': base64.b64encode(_pem(c, k)[len(_pem(c)):]).decode()}
            for c, k in pairs]


def _opnsense(auth_client, monkeypatch, rows):
    from api.v2 import import_opnsense
    from tests.test_opnsense_import import _Session
    monkeypatch.setattr(import_opnsense, 'create_session', lambda verify_ssl=True: _Session(rows, []))
    return auth_client.post('/api/v2/import/opnsense/import', json={
        'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'verify_ssl': False, 'items': []})


def test_a_chain_imported_from_opnsense_under_a_ca_in_the_mode_is_in_it(app, auth_client, create_ca, monkeypatch):
    _root_id, pairs = _chain(app, create_ca)
    r = _opnsense(auth_client, monkeypatch, _opnsense_rows(pairs))
    assert r.status_code == 200 and r.get_json()['data']['imported']['cas'] == 2, r.get_json()
    for ca_id in _ids_of(app, pairs):
        _assert_in_mode(app, ca_id)


def test_an_opnsense_import_the_mode_refuses_stores_nothing(app, auth_client, create_ca, monkeypatch):
    import utils.protocol_url as protocol_url
    _root_id, pairs = _chain(app, create_ca)
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com')
    before = _cas(app)
    r = _opnsense(auth_client, monkeypatch, _opnsense_rows(pairs))
    assert 'cabf.cdp_not_http' in _problem(r)
    assert _cas(app) == before


def test_a_chain_the_opnsense_service_imports_under_a_ca_in_the_mode_is_in_it(app, create_ca):
    from services.opnsense import importer
    _root_id, pairs = _chain(app, create_ca)
    with app.app_context():
        rows = [dict(row, is_root=False, subject=c.subject.rfc4514_string(), issuer=c.issuer.rfc4514_string())
                for row, (c, _k) in zip(_opnsense_rows(pairs), pairs)]  # as parse_trust_data reads them
        stats = importer.ImportMixin().import_cas(rows)
    assert stats['imported'] == 2, stats
    for ca_id in _ids_of(app, pairs):
        _assert_in_mode(app, ca_id)


def _install_on_pending(app, auth_client, create_ca, before_install=lambda: None, route=None):
    """(pending CA id, response): a CA waiting for its certificate gets the one the root signed outside UCM."""
    root = _root(app, create_ca)
    root_cert, root_key = _root_material(app, root['id'])
    r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'external', 'commonName': f'CABF pending {uuid.uuid4().hex[:6]}', 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'RSA', 'keySize': 2048}))
    assert r.status_code == 201, r.get_json()
    pending = r.get_json()['data']
    csr = x509.load_pem_x509_csr(pending['csr_pem'].encode())
    cert = _sub_under(root_cert, root_key, None, path_length=0, subject=csr.subject, public_key=csr.public_key())
    before_install()
    return pending['id'], auth_client.post(route or f'/api/v2/cas/{pending["id"]}/certificate',
                                           data={'pem_content': _pem(cert).decode()},
                                           content_type='multipart/form-data')


def test_a_pending_ca_installed_under_a_ca_in_the_mode_is_in_it(app, auth_client, create_ca):
    ca_id, r = _install_on_pending(app, auth_client, create_ca)
    assert r.status_code == 200, r.get_json()
    _assert_in_mode(app, ca_id)


@pytest.mark.parametrize('route', [None, '/api/v2/certificates/import'], ids=['ca-upload', 'certificate-import'])
def test_a_pending_ca_the_mode_refuses_stays_pending(app, auth_client, create_ca, monkeypatch, route):
    """Refused with the violations (problem type cabf-refused), by either import route."""
    import utils.protocol_url as protocol_url
    ca_id, r = _install_on_pending(app, auth_client, create_ca, lambda: monkeypatch.setattr(
        protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com'), route)
    assert 'cabf.cdp_not_http' in _problem(r)
    with app.app_context():
        row = db.session.get(CA, ca_id)
        assert row.is_pending and not row.cabf_mode


# A CA in the mode imported without its key publishes its CRL once the key arrives (enter_published),
# by whichever path it arrives, or the key is refused with the reason.

def _keyless_sub(app, auth_client, create_ca):
    """(id, certificate, key, root id) of a TLS subordinate imported in the mode without its key."""
    root = _root(app, create_ca)
    key = ec.generate_private_key(ec.SECP256R1())
    certificate = _signed_by(app, root['id'], key)
    r = auth_client.post('/api/v2/cas/import', data={'pem_content': _pem(certificate).decode()},
                         content_type='multipart/form-data')
    assert r.status_code == 201, r.get_json()
    ca_id = r.get_json()['data']['id']
    with app.app_context():
        row = db.session.get(CA, ca_id)
        assert row.cabf_mode is True and not row.has_private_key and not row.cdp_enabled
    return ca_id, certificate, key, root['id']


def _https_base(monkeypatch):
    import utils.protocol_url as protocol_url
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com')


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _post_key(auth_client, ca_id, key):
    return auth_client.post(f'/api/v2/cas/{ca_id}/key', content_type=JSON, data=json.dumps({'key': _key_pem(key)}))


def test_a_key_imported_on_a_keyless_ca_in_the_mode_publishes_its_crl(app, auth_client, create_ca):
    ca_id, _cert, key, _root_id = _keyless_sub(app, auth_client, create_ca)
    r = _post_key(auth_client, ca_id, key)
    assert r.status_code == 200, r.get_json()
    _assert_in_mode(app, ca_id)


def test_a_key_on_a_keyless_ca_keeps_the_http_cdp_the_operator_set(app, auth_client, create_ca, monkeypatch):
    """The operator's http CRL distribution point stays, whatever the protocol base URL."""
    ca_id, _cert, key, _root_id = _keyless_sub(app, auth_client, create_ca)
    with app.app_context():
        row = db.session.get(CA, ca_id)
        row.set_cdp_urls(['http://crl.example.com/operator.crl'])
        db.session.commit()
    _https_base(monkeypatch)
    r = _post_key(auth_client, ca_id, key)
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        row = db.session.get(CA, ca_id)
        assert row.cdp_enabled and row.get_cdp_urls() == ['http://crl.example.com/operator.crl']


def test_a_key_the_mode_refuses_is_not_stored(app, auth_client, create_ca, monkeypatch):
    ca_id, _cert, key, _root_id = _keyless_sub(app, auth_client, create_ca)
    _https_base(monkeypatch)
    assert 'cabf.cdp_not_http' in _problem(_post_key(auth_client, ca_id, key))
    with app.app_context():
        assert not db.session.get(CA, ca_id).has_private_key


def test_a_certificate_imported_again_with_its_key_publishes_the_crl(app, auth_client, create_ca):
    ca_id, cert, key, _root_id = _keyless_sub(app, auth_client, create_ca)
    r = _import(auth_client, cert, key)
    assert r.status_code in (200, 201), r.get_json()
    _assert_in_mode(app, ca_id)


def test_a_certificate_imported_again_with_a_key_the_mode_refuses_is_refused(app, auth_client, create_ca,
                                                                            monkeypatch):
    ca_id, cert, key, _root_id = _keyless_sub(app, auth_client, create_ca)
    _https_base(monkeypatch)
    assert 'cabf.cdp_not_http' in _problem(_import(auth_client, cert, key))
    with app.app_context():
        assert not db.session.get(CA, ca_id).has_private_key


def test_a_renewal_installed_with_its_key_publishes_the_crl(app, auth_client, create_ca):
    """A keyless CA holding a renewal request gets its key with the renewed certificate."""
    ca_id, cert, key, root_id = _keyless_sub(app, auth_client, create_ca)
    csr = (x509.CertificateSigningRequestBuilder().subject_name(cert.subject).sign(key, hashes.SHA256()))
    with app.app_context():
        row = db.session.get(CA, ca_id)
        row.csr = base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode()
        db.session.commit()
    root_cert, root_key = _root_material(app, root_id)
    renewed = _sub_under(root_cert, root_key, key, path_length=0, subject=cert.subject, minutes_ago=0)
    r = _import(auth_client, renewed, key)
    assert r.status_code in (200, 201), r.get_json()
    _assert_in_mode(app, ca_id)


def test_an_hsm_key_attached_to_a_keyless_ca_in_the_mode_publishes_its_crl(app, auth_client, create_ca):
    from tests.test_ca_hsm_key_attach import _Token, _attach, _token, provider  # noqa: F401
    from models.hsm import HsmKey, HsmProvider
    ca_id, _cert, key, _root_id = _keyless_sub(app, auth_client, create_ca)
    with app.app_context():
        row = HsmProvider(name=f'cabf-{uuid.uuid4().hex[:8]}', type='pkcs11', config='{}')
        db.session.add(row)
        db.session.commit()
        provider_id = row.id
    try:
        with _token(_Token({'k1': key})):
            r = _attach(auth_client, ca_id, provider_id, 'k1')
        assert r.status_code == 200, r.get_json()
        _assert_in_mode(app, ca_id)
    finally:
        with app.app_context():
            CA.query.filter_by(id=ca_id).update({'hsm_key_id': None})
            HsmKey.query.filter_by(provider_id=provider_id).delete()
            HsmProvider.query.filter_by(id=provider_id).delete()
            db.session.commit()


def test_a_template_bound_to_a_sub_ca_signature_changes_neither_its_ekus_nor_its_mode(app, create_ca):
    """The mode a CSR signed as a sub-CA gets is forecast from the EKUs it will carry: a bound
    template's KU/EKU apply to leaves only, so a clientAuth template leaves a serverAuth sub-CA TLS."""
    from models import CertificateTemplate
    from services.cert_service import CertificateService
    from tests.test_acme_profile_template import _drop_template
    root = _root(app, create_ca)
    cert_id = _ca_csr_row(app, ec.generate_private_key(ec.SECP256R1()))
    with app.app_context():
        tpl = CertificateTemplate(name=f'cabf-client-{uuid.uuid4().hex[:8]}', template_type='custom',
                                  key_type='EC-P256', validity_days=90, digest='sha256',
                                  extensions_template=json.dumps({'extended_key_usage': ['clientAuth']}))
        db.session.add(tpl)
        db.session.commit()
        tpl_id = tpl.id
    try:
        before = _cas(app)
        from flask import g
        with app.test_request_context():
            g.auth_method = 'session'  # an operator's command, as a root signs only (BR 4.3.1.1)
            signed = CertificateService.sign_csr(cert_id, db.session.get(CA, root['id']).refid,
                                                 cert_type='intermediate_ca', validity_days=1825,
                                                 template_id=tpl_id, allow_sensitive_ekus=True)
            issued = x509.load_pem_x509_certificate(base64.b64decode(signed.crt))
        ekus = list(issued.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
        assert ekus == [ExtendedKeyUsageOID.SERVER_AUTH]
        (new,) = _cas(app) - before
        _assert_in_mode(app, new)
    finally:
        _drop_template(app, tpl_id)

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

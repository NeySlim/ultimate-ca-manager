"""A client certificate whose issuer is only on hold is refused as a hold, not as a revocation (#494).

EST, the mTLS enrolment routes, the mTLS sign-in and the TSA signer: same refusal, the hold named.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from tests.test_revocation_external_crl_ca import (  # noqa: F401 (hierarchy is a fixture)
    _crl, _seconds_ago, _upload, hierarchy)

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')

PASSWORD = 'changeme123'


@pytest.fixture
def enrolments(app):
    """Removes the mTLS enrolments a test made."""
    from models import db
    from models.auth_certificate import AuthCertificate
    with app.app_context():
        last = db.session.query(db.func.max(AuthCertificate.id)).scalar() or 0
    yield
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.id > last).delete()
        db.session.commit()


@pytest.fixture(params=['hold', 'revoked'])
def blocking(request, auth_client, hierarchy):
    """(state, hierarchy, block): block() puts the child CA on hold, or revokes it, in its root's CRL."""
    h = hierarchy
    reason = (x509.ReasonFlags.certificate_hold if request.param == 'hold'
              else x509.ReasonFlags.key_compromise)

    def block():
        r = _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), reason, None)]))
        assert r.status_code == 200, r.data[:300]
    return request.param, h, block


def _leaf(h):
    """A client certificate the child CA signed."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(
                NameOID.COMMON_NAME, f'client-{uuid.uuid4().hex[:8]}@example.test')]))
            .issuer_name(h['child_cert'].subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=30))
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                h['child_key'].public_key()), critical=False)
            .sign(h['child_key'], hashes.SHA256()))


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def _expect(state, text):
    if state == 'hold':
        assert 'issuer or a CA above it is on hold' in text and 'revoked' not in text, text
    else:
        assert 'issuer has been revoked' in text and 'on hold' not in text, text


def test_est_presented_certificate(app, monkeypatch, blocking):
    state, h, block = blocking
    leaf = _leaf(h)
    block()
    import api.est_protocol as est
    from models import CA, db
    monkeypatch.setattr(est, '_trusted_client_cert', lambda: _pem(leaf))
    with app.test_request_context('/.well-known/est/simpleenroll'):
        # The EST CA is another CA of this server: the leaf's own issuer answers for it
        refused = est._presented_certificate_refusal(db.session.get(CA, h['root']['id']))
    assert refused is not None and refused.status_code == 403
    _expect(state, refused.get_data(as_text=True))
    assert refused.get_data(as_text=True).startswith('Client certificate issuer')


def test_mtls_enroll_presented(auth_client, enrolments, blocking):
    state, h, block = blocking
    leaf = _leaf(h)
    block()
    r = auth_client.post('/api/v2/mtls/enroll', json={'password': PASSWORD},
                         environ_overrides={'peercert': _der(leaf)})
    assert r.status_code == 400, r.get_json()
    _expect(state, r.get_json()['message'])


def test_mtls_enroll_import(auth_client, enrolments, blocking):
    state, h, block = blocking
    leaf = _leaf(h)
    block()
    r = auth_client.post('/api/v2/mtls/enroll-import',
                         json={'password': PASSWORD, 'pem': _pem(leaf), 'name': 'held'})
    assert r.status_code == 400, r.get_json()
    _expect(state, r.get_json()['message'])


def test_mtls_sign_in(app, auth_client, enrolments, blocking):
    state, h, block = blocking
    leaf = _leaf(h)
    r = auth_client.post('/api/v2/mtls/enroll-import',
                         json={'password': PASSWORD, 'pem': _pem(leaf), 'name': 'held'})
    assert r.status_code == 201, r.get_json()
    block()
    from services.certificate_parser import CertificateParser
    from services.mtls_auth_service import MTLSAuthService
    with app.test_request_context('/api/v2/auth/login/mtls'):
        user, auth_cert, error = MTLSAuthService.authenticate_certificate(
            CertificateParser.extract_from_flask_native(_der(leaf)))
    assert user is None and auth_cert is None
    _expect(state, error)


def test_tsa_signer_issued_by_a_blocked_ca(app, blocking):
    state, h, block = blocking
    from models import CA, db
    from services import tsa_signer_cert
    from services.tsa_service import TSAConfigurationError, _load_signer_certificate
    with app.app_context():
        issued = tsa_signer_cert.issue_tsa_signer_certificate(
            ca=db.session.get(CA, h['child']['id']), cn=f'tsa-{uuid.uuid4().hex[:6]}.example.test')
        refid = issued.refid
    block()
    with app.app_context():
        with pytest.raises(TSAConfigurationError) as refused:
            _load_signer_certificate(refid)
    text = str(refused.value)
    if state == 'hold':
        assert 'or sits under, a CA on hold' in text and 'revoked' not in text, text
    else:
        assert 'was issued by a revoked CA' in text and 'on hold' not in text, text

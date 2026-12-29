"""A certificate whose key was revoked as compromised authenticates nothing over EST, SCEP or WSTEP, a request
for a new key included: whoever holds the key could ask (RFC 5280 §5.3.1, BR 4.9.1.1). Each protocol answers in
its own form, from one rule (``issued_lookup.protocol_renewal_status``)."""
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import AuditLog, Certificate, SCEPRequest, db
from models.compromised_key import CompromisedKeyRecord
from services.cert import issued_lookup
from services.cert.issued_lookup import OK, REVOKED, protocol_renewal_status
from services.scep.scep_service import SCEPService
from tests.test_est_presented_certificate_names import _device
from tests.test_est_rfc7030 import _basic_auth, _post_csr, _set_config, est_config  # noqa: F401
from tests.test_protocol_renewal_own_usages import _csr, _held, _key, _send
from tests.test_scep_renewal_challenge import scep_ca  # noqa: F401
from tests.test_scep_rfc8894_operations import FAIL_INFO_OID, PKI_STATUS_OID
from tests.test_wstep_renew import wstep_renew_config  # noqa: F401
from tests.test_wstep_renew_tls import _issue, _renew, _renewal_csr
from utils.spki_digest import public_key_sha256

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

BAD_MESSAGE_CHECK = str(SCEPService.FAIL_BAD_MESSAGE_CHECK)
STATUS_TEXT_OID = '1.3.6.1.5.5.7.24.1'


@pytest.fixture(autouse=True)
def register(app):
    """The keys a test records are forgotten with it."""
    with app.app_context():
        last = db.session.query(db.func.max(CompromisedKeyRecord.id)).scalar() or 0
        _set_config('est_enabled', 'true')
    yield
    with app.app_context():
        db.session.rollback()
        CompromisedKeyRecord.query.filter(CompromisedKeyRecord.id > last).delete()
        db.session.commit()


def _burn(cert):
    """Another certificate of its key was revoked for keyCompromise; this one is not revoked."""
    db.session.add(CompromisedKeyRecord(public_key_sha256=public_key_sha256(cert.public_key()), source='external',
                                        subject='CN=never told'))
    db.session.commit()


def _count(app):
    with app.app_context():
        return Certificate.query.count(), SCEPRequest.query.count()


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


# ---- the rule ---------------------------------------------------------------------------------------

def test_a_revocation_is_said_before_the_key(app, scep_ca):  # noqa: F811
    ca, _ = scep_ca
    cert, _key_, _cn = _held(ca, (x509.ExtendedKeyUsageOID.CLIENT_AUTH,))
    row, status = protocol_renewal_status(ca, cert)
    assert status == OK
    _burn(cert)
    assert protocol_renewal_status(ca, cert) == (row, issued_lookup.COMPROMISED_KEY)
    row.revoked = True
    db.session.commit()
    assert protocol_renewal_status(ca, cert)[1] == REVOKED


# ---- EST --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('password', [False, True], ids=['certificate', 'and-password'])
@pytest.mark.parametrize('operation', ['simplereenroll', 'simpleenroll', 'serverkeygen'])
def test_est_refuses_a_compromised_client_certificate(app, client, est_config, operation, password):  # noqa: F811
    cert = _device(app, est_config['id'], cn=f'burnt-{uuid.uuid4().hex[:8]}.est.test', sans=())
    with app.app_context():
        _burn(cert)
    before = _count(app)
    cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
    r = _post_csr(client, operation, _csr(cn), headers=_basic_auth() if password else None, client_cert_pem=_pem(cert))
    assert r.status_code == 403, r.data
    assert r.get_data(as_text=True) == 'The key of the client certificate was revoked as compromised'
    assert _count(app) == before
    with app.app_context():
        entry = AuditLog.query.order_by(AuditLog.id.desc()).first()
        assert entry.action == ('est_serverkeygen_denied' if operation == 'serverkeygen' else 'est_enroll_denied')
        assert not entry.success and 'compromised' in entry.details


def test_est_refuses_a_compromised_certificate_of_an_authority_unknown_here(app, client, est_config):  # noqa: F811
    """A manufacturer's certificate (IDevID): no row says anything of it, the register does."""
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'idevid.test')])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(utc_now() - timedelta(days=1))
            .not_valid_after(utc_now() + timedelta(days=30)).sign(key, hashes.SHA256()))
    ask = lambda: _post_csr(client, 'simpleenroll', _csr('idevid.test'), client_cert_pem=_pem(cert))  # noqa: E731
    assert ask().status_code == 200
    with app.app_context():
        _burn(cert)
    assert ask().status_code == 403


# ---- SCEP -------------------------------------------------------------------------------------------

@pytest.mark.parametrize('auto', [True, False], ids=['auto', 'manual'])
@pytest.mark.parametrize('message_type', [17], ids=['RenewalReq'])
def test_scep_refuses_a_compromised_signer(app, scep_ca, message_type, auto):  # noqa: F811
    from cryptography.x509.oid import AttributeOID
    from tests.test_scep_renewal_challenge import ORIGINAL
    ca, ca_cert = scep_ca
    cert, key, cn = _held(ca, (x509.ExtendedKeyUsageOID.CLIENT_AUTH,))
    _burn(cert)
    before = _count(app)
    csr = (x509.CertificateSigningRequestBuilder().subject_name(cert.subject)
           .add_attribute(AttributeOID.CHALLENGE_PASSWORD, ORIGINAL.encode()).sign(_key(), hashes.SHA256()))
    attrs, renewed = _send(ca, ca_cert, cert, key, csr, message_type=message_type, auto_approve=auto)
    assert (renewed, attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (None, '2', BAD_MESSAGE_CHECK)
    assert attrs[STATUS_TEXT_OID] == 'Renewal: the key of the signer certificate was revoked as compromised'
    assert _count(app) == before


def test_a_held_scep_renewal_is_refused_once_its_signer_is_compromised(app, scep_ca):  # noqa: F811
    ca, ca_cert = scep_ca
    cert, key, cn = _held(ca, (x509.ExtendedKeyUsageOID.CLIENT_AUTH,))
    _send(ca, ca_cert, cert, key, _csr(cn), auto_approve=False)
    held = SCEPRequest.query.filter_by(ca_refid=ca.refid, status='pending').one()
    _burn(cert)
    before = Certificate.query.count()
    with pytest.raises(ValueError, match='compromised'):
        SCEPService(ca.refid).approve_request(held.transaction_id, 'admin')
    db.session.rollback()
    assert Certificate.query.count() == before


# ---- WSTEP ------------------------------------------------------------------------------------------

@pytest.mark.parametrize('path', ['tls', 'xml'])
def test_wstep_refuses_a_compromised_client_certificate(app, wstep_renew_config, path):  # noqa: F811
    old, key = _issue(app, wstep_renew_config['id'], f'burnt-{path}-{uuid.uuid4().hex[:8]}.wstep.test')
    with app.app_context():
        _burn(old)
    before = _count(app)
    cert, err = _renew(app, wstep_renew_config['id'], path, old, key, _renewal_csr(old, _key() if path == 'xml' else key))
    assert (cert, err) == (None, 'The key of the signing certificate was revoked as compromised')
    assert _count(app) == before

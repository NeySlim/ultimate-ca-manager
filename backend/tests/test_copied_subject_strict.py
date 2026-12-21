"""A subject copied from a stored certificate is refused, never reproduced, when strict
readers refuse it: the SCEP RA and EST key generator subjects (the CA's), the CA's renewed
CSR, the reissue of its serial number, the OCSP responder renewal."""
import pytest
from cryptography import x509
from cryptography.x509.name import _ASN1Type
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from services.est_key_generator import delegate_subject
from tests.test_approval_on_sign_and_renew import _cert_row, _drop_rows
from tests.test_renewal_strict_readers import _respoil
from tests.test_strict_reader_inventory import _spoil_ca
from utils.request_names import RequestRejected

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

NEEDLE = 'domainComponent must be ASCII'


def _name(*attributes):
    return x509.Name([x509.NameAttribute(oid, value, **kw) for oid, value, kw in attributes])


class TestDelegateSubject:
    def test_a_non_ascii_domain_component_is_refused(self):
        with pytest.raises(RequestRejected, match=f'The CA subject cannot be copied: .*{NEEDLE}'):
            delegate_subject(_name((NameOID.DOMAIN_COMPONENT, 'exämple', {}),
                                   (NameOID.COMMON_NAME, 'Delegate CA', {})))

    def test_a_readable_utf8_serial_number_is_kept(self):
        subject = delegate_subject(_name((NameOID.SERIAL_NUMBER, 'AB_12', {'_type': _ASN1Type.UTF8String}),
                                         (NameOID.COMMON_NAME, 'Delegate CA', {})))
        assert subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER)[0].value == 'AB_12'


@pytest.fixture
def spoiled_ca(app, create_ca):
    ca = create_ca(cn='Copied subject CA')
    _spoil_ca(app, ca['id'])
    return ca['id']


def test_the_renewed_csr_of_the_ca_is_refused(app, spoiled_ca):
    from services.ca_service import CAService
    with app.app_context():
        ca = db.session.get(CA, spoiled_ca)
        with pytest.raises(RequestRejected, match=NEEDLE):
            CAService.regenerate_ca_csr(ca)
        db.session.rollback()
        assert db.session.get(CA, spoiled_ca).csr is None


def test_the_serial_reissue_is_refused_with_400(app):
    """A root under a negative serial (RFC 5280 §4.1.2.2) whose subject holds a non-ASCII DC."""
    from datetime import datetime, timedelta, timezone
    from cryptography.hazmat.primitives import hashes
    from services.ca import serial_reissue
    from tests.fixtures.cross_pki import new_key
    from tests.test_ca_non_positive_serial import _store, with_serial
    key = new_key()
    name = _name((NameOID.DOMAIN_COMPONENT, 'exämple', {}), (NameOID.COMMON_NAME, 'Copied subject root', {}))
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    ca_id, _refid = _store(app, 'Copied subject root', with_serial(cert, key, b'\x80\x01'), key)
    with app.app_context():
        with pytest.raises(serial_reissue.ReissueRefused) as exc:
            serial_reissue.reissue(db.session.get(CA, ca_id), 'admin')
        assert exc.value.status == 400 and NEEDLE in exc.value.message


def test_the_ocsp_responder_renewal_is_refused(app, create_ca):
    from services.ocsp_responder_renewal import _renew_responder_cert
    ca = create_ca(cn='Copied subject responder CA')
    cid = _cert_row(app, ca['id'], 'responder.copied.test')
    try:
        _respoil(app, cid, subject=_name((NameOID.DOMAIN_COMPONENT, 'exämple', {}),
                                         (NameOID.COMMON_NAME, 'responder.copied.test', {})))
        with app.app_context():
            with pytest.raises(RequestRejected, match=f'The OCSP responder subject cannot be copied: .*{NEEDLE}'):
                _renew_responder_cert(db.session.get(CA, ca['id']), db.session.get(Certificate, cid))
    finally:
        _drop_rows(app, cid)

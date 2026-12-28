"""A SCEP or WSTEP renewal holds no usage and no name its certificate lacks, as over EST
(RFC 8894 §2.3, RFC 5280 §4.2.1.12): only a template or a profile that sets the usages decides otherwise."""
import json
import uuid

import pytest
from asn1crypto.core import UTF8String
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, AuditLog, Certificate, SCEPRequest, db
from models.certificate_template import CertificateTemplate
from services.ca_service import CAService
from services.scep.scep_service import SCEPService
from tests.fixtures.templates import delete_templates
from tests.test_scep_renewal_challenge import ORIGINAL, _message, scep_ca  # noqa: F401
from tests.test_scep_rfc8894_operations import (
    FAIL_INFO_OID, PKI_STATUS_OID, _decrypt_response, _response_attributes,
)
from tests.test_wstep_kerberos_no_template import (  # noqa: F401
    MACHINE, _renew as _kerberos_renew, _template_less_certificate, realm_a,
)
from tests.test_wstep_kerberos_issue import _issued_cert_from_rstr
from tests.test_windows_profile_routing import world  # noqa: F401
from tests.test_wstep_renew import wstep_renew_config  # noqa: F401
from tests.test_wstep_renew_tls import _renew, _template_oid, _wstep_issued, templated_ca  # noqa: F401
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401
from utils.upn_san import build_upn_other_name

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

SERVER, CLIENT = ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH
MAIL, CODE = ExtendedKeyUsageOID.EMAIL_PROTECTION, ExtendedKeyUsageOID.CODE_SIGNING
OCSP, ANY = ExtendedKeyUsageOID.OCSP_SIGNING, ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE
CUSTOM = x509.ObjectIdentifier('1.3.6.1.4.1.99999.7')
BAD_REQUEST = str(SCEPService.FAIL_BAD_REQUEST)
STATUS_TEXT_OID = '1.3.6.1.5.5.7.24.1'


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _csr(cn, ekus=None, sans=(), key=None):
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
    if ekus is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage(list(ekus)), critical=False)
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName(list(sans)), critical=False)
    return builder.sign(key or _key(), hashes.SHA256())


def _ekus(cert):
    return set(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)


def _enrolled(ca, cert):
    """*cert* as issued to a SCEP request of the global endpoint: its holder renews without the challenge."""
    row = Certificate.query.filter_by(serial_number=str(cert.serial_number)).one()
    db.session.add(SCEPRequest(transaction_id=uuid.uuid4().hex, ca_refid=ca.refid, csr='', status='approved',
                               subject=row.subject, cert_refid=row.refid))
    db.session.commit()


def _held(ca, ekus, sans=()):
    """``(certificate, key, name)`` of a SCEP certificate that carries exactly these usages and names."""
    key, cn = _key(), f'usage-{uuid.uuid4().hex[:8]}.example.test'
    pem, _ = CAService.sign_csr_from_crypto(
        ca=ca, csr=_csr(cn, key=key), validity_days=30, source='scep', cert_type='custom',
        override_san=list(sans) or None, template_ekus=[e.dotted_string for e in ekus])
    cert = x509.load_pem_x509_certificate(pem.encode())
    if ekus and ANY not in ekus:
        assert _ekus(cert) == set(ekus)
    _enrolled(ca, cert)
    return cert, key, cn


def _bare(ca, ekus):
    """The same signed outside UCM's rules: usages no protocol gives, or no usage at all."""
    import base64
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    from utils.key_codec import load_pem_bytes
    key, cn, now = _key(), f'bare-{uuid.uuid4().hex[:8]}.example.test', utc_now()
    issuer = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    ca_key = serialization.load_pem_private_key(load_pem_bytes(ca.prv, context='test'), password=None)
    builder = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
               .issuer_name(issuer.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=30)))
    if ekus:
        builder = builder.add_extension(x509.ExtendedKeyUsage(list(ekus)), critical=False)
    cert = builder.sign(ca_key, hashes.SHA256())
    db.session.add(Certificate(
        refid=uuid.uuid4().hex, descr=cn, caref=ca.refid, cert_type='custom', source='scep',
        crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(),
        subject=cert.subject.rfc4514_string(), subject_cn=cn, issuer=cert.issuer.rfc4514_string(),
        serial_number=str(cert.serial_number), valid_from=now - timedelta(hours=1), valid_to=now + timedelta(days=30)))
    db.session.commit()
    _enrolled(ca, cert)
    return cert, key, cn


def _send(ca, ca_cert, cert, key, csr, message_type=17, **service):
    """The attributes of the CertRep and the certificate it carries, or None."""
    service.setdefault('auto_approve', True)
    response, _ = SCEPService(ca.refid, challenge_password=ORIGINAL, **service).process_pkcs_req(
        _message(ca_cert, cert, key, message_type, csr), '127.0.0.1')
    attrs = _response_attributes(response)
    issued = (pkcs7.load_der_pkcs7_certificates(_decrypt_response(response, key, cert))[0]
              if attrs[PKI_STATUS_OID] == '0' else None)
    return attrs, issued


# ---- SCEP -------------------------------------------------------------------------------------------

@pytest.mark.parametrize('held, asked, given', [
    ((CLIENT,), None, {CLIENT}),
    ((CLIENT,), (SERVER, CLIENT), {CLIENT}),
    ((CLIENT,), (CLIENT, CODE, MAIL), {CLIENT}),
    ((SERVER, CLIENT), (SERVER,), {SERVER}),
    ((SERVER, CLIENT), None, {SERVER, CLIENT}),
    ((CODE,), None, {CODE}),
    ((CLIENT, CUSTOM), None, {CLIENT, CUSTOM}),
    ((CLIENT, CUSTOM), (CUSTOM,), {CUSTOM}),
])
def test_a_scep_renewal_holds_no_usage_its_certificate_lacks(app, scep_ca, held, asked, given):  # noqa: F811
    ca, ca_cert = scep_ca
    cert, key, cn = _held(ca, held)
    attrs, renewed = _send(ca, ca_cert, cert, key, _csr(cn, asked))
    assert renewed is not None, attrs
    assert _ekus(renewed) == given


@pytest.mark.parametrize('held, asked, named', [
    ((CLIENT,), (SERVER, CODE), 'serverAuth, codeSigning'), ((OCSP,), None, 'serverAuth, clientAuth'),
    ((OCSP,), (OCSP,), 'OCSPSigning')])
def test_a_scep_renewal_of_none_of_its_usages_is_refused_and_told(app, scep_ca, held, asked, named):  # noqa: F811
    """Before anything is stored: no request waits for an approval that could only fail."""
    ca, ca_cert = scep_ca
    cert, key, cn = _bare(ca, held)
    before = Certificate.query.count(), SCEPRequest.query.count()
    for auto in (True, False):
        attrs, renewed = _send(ca, ca_cert, cert, key, _csr(cn, asked), auto_approve=auto)
        assert (renewed, attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (None, '2', BAD_REQUEST)
        assert named in attrs[STATUS_TEXT_OID]
    assert (Certificate.query.count(), SCEPRequest.query.count()) == before
    refused = AuditLog.query.filter_by(action='certificate.renewed', success=False).order_by(AuditLog.id.desc()).first()
    assert named in refused.details


@pytest.mark.parametrize('held', [(), (ANY,), (ANY, CLIENT)], ids=['none', 'any', 'any-and-client'])
def test_a_certificate_restricted_to_nothing_bounds_nothing(app, scep_ca, held):  # noqa: F811
    """RFC 5280 §4.2.1.12: without the extension, or with anyExtendedKeyUsage, every usage is held."""
    ca, ca_cert = scep_ca
    cert, key, cn = _bare(ca, held)
    _attrs, renewed = _send(ca, ca_cert, cert, key, _csr(cn, (SERVER, CODE)))
    assert _ekus(renewed) == {SERVER, CODE}


def test_an_enrolment_by_challenge_still_asks_for_what_it_wants(app, scep_ca):  # noqa: F811
    """A first request, self-signed: the challenge authenticates it, no certificate bounds it."""
    from tests.test_scep_rfc8894_operations import _client_identity
    ca, ca_cert = scep_ca
    key, cn = _key(), f'first-{uuid.uuid4().hex[:8]}.example.test'
    signer, _ = _client_identity(cn, key=key)
    from cryptography.x509.oid import AttributeOID
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
           .add_extension(x509.ExtendedKeyUsage([SERVER, CODE]), critical=False)
           .add_attribute(AttributeOID.CHALLENGE_PASSWORD, ORIGINAL.encode()).sign(key, hashes.SHA256()))
    _attrs, issued = _send(ca, ca_cert, signer, key, csr, message_type=19)
    assert _ekus(issued) == {SERVER, CODE}


@pytest.fixture
def scep_template(app):
    made = []

    def make(ekus):
        template = CertificateTemplate(
            name=f'usage-{uuid.uuid4().hex[:8]}', template_type='custom', key_type='RSA-2048', validity_days=30,
            digest='sha256', is_active=True, extensions_template=json.dumps({'extended_key_usage': ekus}))
        db.session.add(template)
        db.session.commit()
        made.append(template.id)
        return template
    yield make
    db.session.rollback()
    Certificate.query.filter(Certificate.template_id.in_(made)).update({'template_id': None})
    delete_templates(made)
    db.session.commit()


@pytest.mark.parametrize('configured, given', [
    (['serverAuth', 'emailProtection'], {SERVER, MAIL}),   # the template sets them: it wins
    ([], {CLIENT}),                                        # it sets none
    (['OCSPSigning'], {CLIENT}),                           # it sets only what no enrollee gets
])
def test_a_template_that_sets_the_usages_wins(app, scep_ca, scep_template, configured, given):  # noqa: F811
    ca, ca_cert = scep_ca
    cert, key, cn = _held(ca, (CLIENT,))
    _attrs, renewed = _send(ca, ca_cert, cert, key, _csr(cn, (CLIENT, CODE)), template=scep_template(configured))
    assert _ekus(renewed) == given


def test_a_held_scep_renewal_is_bounded_when_approved(app, scep_ca):  # noqa: F811
    ca, ca_cert = scep_ca
    cert, key, cn = _held(ca, (CLIENT,))
    attrs, _ = _send(ca, ca_cert, cert, key, _csr(cn, (CLIENT, CODE)), auto_approve=False)
    assert attrs[PKI_STATUS_OID] == '3'
    held = SCEPRequest.query.filter_by(ca_refid=ca.refid, status='pending').one()
    refid = SCEPService(ca.refid, challenge_password=ORIGINAL).approve_request(held.transaction_id, 'admin')
    import base64
    row = Certificate.query.filter_by(refid=refid).one()
    assert _ekus(x509.load_pem_x509_certificate(base64.b64decode(row.crt))) == {CLIENT}


# ---- otherName: the type is part of the name (RFC 5280 §4.2.1.6) ------------------------------------

UPN = build_upn_other_name('admin@corp.test')
SAME_TEXT = x509.OtherName(CUSTOM, UPN.value)


@pytest.mark.parametrize('asked, ok', [(SAME_TEXT, True), (UPN, False)], ids=['same-type', 'upn'])
def test_a_scep_renewal_keeps_the_type_of_an_other_name(app, scep_ca, asked, ok):  # noqa: F811
    ca, ca_cert = scep_ca
    cert, key, cn = _held(ca, (CLIENT,), sans=(SAME_TEXT,))
    attrs, renewed = _send(ca, ca_cert, cert, key, _csr(cn, (CLIENT,), sans=(asked,)))
    assert (renewed is not None) is ok, attrs
    if not ok:
        assert 'SubjectAltName must match' in attrs[STATUS_TEXT_OID]


@pytest.mark.parametrize('path', ['tls', 'xml'])
@pytest.mark.parametrize('asked, ok', [(SAME_TEXT, True), (UPN, False)], ids=['same-type', 'upn'])
def test_a_wstep_renewal_keeps_the_type_of_an_other_name(app, wstep_renew_config, path, asked, ok):  # noqa: F811
    key, cn = _key(), f'other-name-{uuid.uuid4().hex[:8]}.example.test'
    with app.app_context():
        pem, _ = CAService.sign_csr_from_crypto(
            ca=db.session.get(CA, wstep_renew_config['id']), csr=_csr(cn, key=key), validity_days=30, source='wstep',
            override_san=[SAME_TEXT])
    old = x509.load_pem_x509_certificate(pem.encode())
    cert, err = _renew(app, wstep_renew_config['id'], path, old, key, _csr(cn, sans=(asked,), key=key))
    assert (cert is not None) is ok, err
    if not ok:
        assert err == 'CSR SubjectAltName does not match signing certificate'


# ---- WSTEP ------------------------------------------------------------------------------------------

def _bare_template_certificate(app, ca_id, ekus):
    """One issued under a template that sets no usage, carrying *ekus*."""
    cert, key = _wstep_issued(app, ca_id, f'bare-template-{uuid.uuid4().hex[:8]}.example.test')
    assert _template_oid(cert) is not None and _ekus(cert) == set(ekus)
    return cert, key


def _asking(cert, key, ekus):
    return _csr(cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value, ekus, key=key)


@pytest.mark.parametrize('path', ['tls', 'xml'])
def test_a_wstep_template_without_usages_gives_none_the_certificate_lacks(app, templated_ca, path):  # noqa: F811
    ca_id = templated_ca(f'WSTEP own usages {path} CA', {'Bare': ([], None)})
    old, key = _bare_template_certificate(app, ca_id, (CLIENT,))
    cert, err = _renew(app, ca_id, path, old, key, _asking(old, key, None))
    assert err is None, err
    assert _ekus(cert) == {CLIENT}


@pytest.mark.parametrize('path', ['tls', 'xml'])
def test_a_wstep_certificate_of_capped_usages_only_does_not_renew_into_others(app, templated_ca, path):  # noqa: F811
    """Without a template, its usages are none an enrollee gets: the server profile is no stand-in."""
    ca_id = templated_ca(f'WSTEP capped usages {path} CA', {'Broad': (['clientAuth', 'emailProtection'], None)})
    with app.app_context():
        old, key, _cn = _bare(db.session.get(CA, ca_id), (OCSP,))
        Certificate.query.filter_by(serial_number=str(old.serial_number)).update({'source': 'wstep'})
        db.session.commit()
        before = Certificate.query.count()
    cert, err = _renew(app, ca_id, path, old, key, _asking(old, key, None))
    assert cert is None and 'does not carry the requested key usage' in err, err
    with app.app_context():
        assert Certificate.query.count() == before


@pytest.mark.parametrize('held', [SERVER, CLIENT], ids=['server', 'client'])
@pytest.mark.parametrize('wider', [False, True], ids=['silent', 'wider'])
def test_a_kerberos_renewal_without_template_keeps_its_usages(app, client, world, realm_a, held, wider):  # noqa: F811
    key, new_key = _key(), _key()
    asked = (held, CODE) if wider else None
    old = _template_less_certificate(app, world, key, ekus=(held,))
    csr = _csr('c15-old', asked, key=new_key)
    r = _kerberos_renew(client, world, MACHINE, old, key, new_key=new_key, csr=csr)
    assert r.status_code == 200, r.data
    assert _ekus(_issued_cert_from_rstr(r.data)) == {held}

"""What a CSR asks for that strict readers refuse: an empty subjectAltName
(RFC 5280 §4.2.1.6: at least one entry), a non-ASCII rfc822Name or URI
(IA5String) and an extension that cannot be read; each protocol answers
with its own refusal (ACME badCSR, EST 400, SCEP badRequest, WSTEP fault)."""
import uuid

import asn1crypto.core
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import AttributeOID, ExtensionOID, NameOID
from lxml import etree

from models import Certificate, db
from tests.test_est_rfc7030 import _basic_auth, _post_csr, est_config  # noqa: F401
from tests.test_wstep_renew import (RENEW_URL, _build_signed_rst, _issue_test_cert,  # noqa: F401
                                    wstep_renew_config)
from utils.csr_extensions import requested_extensions
from utils.request_names import RequestRejected, refuse_malformed_request

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')

EMPTY_SAN = 'The CSR asks for an empty subjectAltName, which RFC 5280 section 4.2.1.6 forbids'
EMPTY_SAN_RAW = x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x00')
EMPTY_EKU_RAW = x509.UnrecognizedExtension(ExtensionOID.EXTENDED_KEY_USAGE, b'\x30\x00')


def _raw_san(tag, text):
    value = text.encode()
    return x509.UnrecognizedExtension(
        ExtensionOID.SUBJECT_ALTERNATIVE_NAME, bytes([0x30, len(value) + 2, tag, len(value)]) + value)


NON_ASCII_EMAIL_SAN = _raw_san(0x81, 'rené@example.com')
NON_ASCII_URI_SAN = _raw_san(0x86, 'https://bücher.example/é')


def _csr(cn='strict.example.test', *exts, key=None):
    key = key or ec.generate_private_key(ec.SECP256R1())
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
    for ext in exts:
        builder = builder.add_extension(ext, critical=False)
    return builder.sign(key, hashes.SHA256())


class TestRequestedExtensions:
    @pytest.mark.parametrize('ext', [EMPTY_SAN_RAW, x509.SubjectAlternativeName([])])
    def test_an_empty_san_is_refused(self, ext):
        with pytest.raises(RequestRejected) as exc:
            requested_extensions(_csr('x.example.test', ext))
        assert str(exc.value) == EMPTY_SAN

    def test_an_unreadable_extension_is_named(self):
        with pytest.raises(RequestRejected, match='extendedKeyUsage extension cannot be read'):
            requested_extensions(_csr('x.example.test', EMPTY_EKU_RAW))

    @pytest.mark.parametrize('ext,name', [
        (x509.UnrecognizedExtension(ExtensionOID.EXTENDED_KEY_USAGE,
                                    b'\x30\x0a\x06\x08\x2b\x06\x01\x05\x05\x07\x03\x01\x00\x00'),
         'extendedKeyUsage'),
        (x509.UnrecognizedExtension(ExtensionOID.KEY_USAGE, b'\x03\x02\x05\xa0\x00'), 'keyUsage'),
        (x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x03\x82\x01a\x00'),
         'subjectAltName'),
    ])
    def test_trailing_bytes_name_their_extension(self, ext, name):
        """A re-encoding would drop the bytes pyca refuses: the extension is named all the same."""
        with pytest.raises(RequestRejected, match=f"The CSR's {name} extension cannot be read"):
            requested_extensions(_csr('x.example.test', ext))

    def test_readable_extensions_pass(self):
        exts = requested_extensions(_csr('x.example.test', x509.SubjectAlternativeName(
            [x509.DNSName('x.example.test')])))
        assert exts.get_extension_for_class(x509.SubjectAlternativeName)


class TestTrunk:
    """The signing trunk refuses on its own, whatever the caller checked."""

    @pytest.mark.parametrize('ext,needle', [(EMPTY_SAN_RAW, EMPTY_SAN),
                                            (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read')])
    def test_sign_csr_and_certificate_names(self, app, ext, needle):
        from datetime import datetime, timedelta, timezone
        from services.trust_store import TrustStoreService
        from services.trust_store.csr_operations_mixin import certificate_names
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Strict trunk CA')])
        now = datetime.now(timezone.utc)
        ca_cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=365))
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                   .sign(key, hashes.SHA256()))
        csr = _csr('trunk.strict.test', ext)
        with pytest.raises(RequestRejected, match=needle):
            certificate_names(csr)
        with app.app_context(), pytest.raises(RequestRejected, match=needle):
            TrustStoreService.sign_csr(csr_pem=csr.public_bytes(serialization.Encoding.PEM),
                                       ca_cert=ca_cert, ca_private_key=key, validity_days=30)


class TestSanAlphabet:
    def _renewed(self, sans):
        class Renewed:
            subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'x')])
            extensions = x509.Extensions([x509.Extension(
                ExtensionOID.SUBJECT_ALTERNATIVE_NAME, False, x509.SubjectAlternativeName(sans))])
        return Renewed()

    @pytest.mark.parametrize('name,needle', [
        (x509.RFC822Name._init_without_validation('rené@example.com'), 'e-mail address'),
        (x509.UniformResourceIdentifier._init_without_validation('https://bücher.example/é'), 'URI'),
        (x509.DNSName._init_without_validation('bücher.example'), 'DNS name'),
    ])
    def test_a_non_ascii_name_is_refused_even_on_renewal(self, name, needle):
        with pytest.raises(RequestRejected, match=needle):
            refuse_malformed_request(None, [name])
        with pytest.raises(RequestRejected, match=r'IA5String'):
            refuse_malformed_request(None, [name], self._renewed([name]))

    def test_the_a_label_hint_for_a_non_ascii_domain(self):
        with pytest.raises(RequestRejected, match=r'A-label form \(xn--\)'):
            refuse_malformed_request(None, [x509.RFC822Name._init_without_validation('rene@bücher.example')])

    def test_validate_uri_san_refuses_non_ascii(self):
        from utils.san_parse import validate_uri_san
        assert 'ASCII' in (validate_uri_san('https://bücher.example/é') or '')
        assert validate_uri_san('https://xn--bcher-kva.example/%C3%A9') is None

    def test_the_issue_form_refuses_a_non_ascii_uri_with_400(self, auth_client, create_ca):
        ca = create_ca(cn='Strict URI form CA')
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'uri.strict.test', 'ca_id': ca['id'], 'san_uri': ['https://bücher.example/é']})
        assert r.status_code == 400, r.get_json()
        assert 'ASCII' in r.get_json()['message']


def _upload(auth_client, csr):
    pem = csr.public_bytes(serialization.Encoding.PEM).decode()
    return auth_client.post('/api/v2/csrs/upload', json={'pem': pem})


class TestSignCsr:
    @pytest.mark.parametrize('ext,needle', [
        (EMPTY_SAN_RAW, EMPTY_SAN),
        (NON_ASCII_EMAIL_SAN, 'IA5String'),
        (NON_ASCII_URI_SAN, 'IA5String'),
        (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read'),
    ])
    def test_refused_with_400_and_nothing_issued(self, app, auth_client, create_ca, ext, needle):
        ca = create_ca(cn=f'Strict sign CA {uuid.uuid4().hex[:6]}')
        r = _upload(auth_client, _csr('sign.strict.test', ext))
        if r.status_code == 400:
            assert needle in r.get_json()['message'], r.get_json()
            return
        assert r.status_code in (200, 201), r.get_json()
        csr_id = r.get_json()['data']['id']
        r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca['id'], 'validity_days': 30})
        assert r.status_code == 400, r.get_json()
        assert needle in r.get_json()['message']
        with app.app_context():
            assert db.session.get(Certificate, csr_id).crt is None


class TestProtocols:
    def test_est_answers_400(self, client, est_config):
        r = _post_csr(client, 'simpleenroll', _csr('est.strict.test', EMPTY_SAN_RAW),
                      headers=_basic_auth())
        assert r.status_code == 400, r.data
        assert EMPTY_SAN.encode() in r.data

    @pytest.mark.parametrize('ext,needle', [(EMPTY_SAN_RAW, EMPTY_SAN),
                                            (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read')])
    def test_est_reenroll_and_serverkeygen_answer_400(self, client, est_config, ext, needle):
        from tests.test_est_rfc7030 import _make_client_certificate
        _, _, client_pem = _make_client_certificate(common_name='est.strict.test',
                                                    san_names=('est.strict.test',))
        r = _post_csr(client, 'simplereenroll', _csr('est.strict.test', ext), client_cert_pem=client_pem)
        assert r.status_code == 400, r.data
        assert needle.encode() in r.data
        r = _post_csr(client, 'serverkeygen', _csr('est.strict.test', ext), headers=_basic_auth())
        assert r.status_code == 400, r.data
        assert needle.encode() in r.data

    @pytest.mark.parametrize('ext,needle', [(EMPTY_SAN_RAW, EMPTY_SAN),
                                            (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read')])
    def test_scep_answers_bad_request(self, app, create_ca, ext, needle):
        import asn1crypto.cms  # noqa: F401
        from services.scep.crypto_helpers import create_signed_pkcs7, encrypt_for_client
        from services.scep.scep_service import SCEPService
        from tests.test_scep_rfc8894_operations import (
            FAIL_INFO_OID, MESSAGE_TYPE_OID, PKI_STATUS_OID, SENDER_NONCE_OID,
            TRANSACTION_ID_OID, _client_identity, _load_ca_material, _response_attributes)
        ca_data = create_ca(cn=f'Strict SCEP CA {uuid.uuid4().hex[:6]}')
        with app.app_context():
            ca, ca_cert = _load_ca_material(ca_data['id'])[:2]
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            signer, _ = _client_identity('scep.strict.test', key=key)
            csr = (x509.CertificateSigningRequestBuilder()
                   .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'scep.strict.test')]))
                   .add_extension(ext, critical=False)
                   .add_attribute(AttributeOID.CHALLENGE_PASSWORD, b'sekret')
                   .sign(key, hashes.SHA256()))
            envelope = encrypt_for_client(csr.public_bytes(serialization.Encoding.DER), ca_cert)
            attrs = [
                {'type': TRANSACTION_ID_OID, 'values': [asn1crypto.core.PrintableString(uuid.uuid4().hex)]},
                {'type': MESSAGE_TYPE_OID, 'values': [asn1crypto.core.PrintableString('19')]},
                {'type': SENDER_NONCE_OID, 'values': [asn1crypto.core.OctetString(b'strict-csr-nonce')]},
            ]
            message = create_signed_pkcs7(envelope, key, signer, signed_attributes=attrs)
            for auto in (True, False):
                response, _ = SCEPService(ca.refid, challenge_password='sekret', auto_approve=auto) \
                    .process_pkcs_req(message, '127.0.0.1')
                got = _response_attributes(response)
                assert got[PKI_STATUS_OID] == '2', auto
                assert got[FAIL_INFO_OID] == '2', auto      # badRequest
                assert needle in got['1.3.6.1.5.5.7.24.1'], auto

    def test_acme_answers_bad_csr(self, app, client, create_ca, monkeypatch):
        import utils.caa_checker as caa
        from models.acme_models import AcmeLocalDomain
        from tests.test_acme_finalize_outcome import _read
        from tests.test_acme_server_rfc_conformance import _b64u, _new_account, _ready_order, _signed
        monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (True, 'test'))
        ca = create_ca(cn=f'Strict ACME CA {uuid.uuid4().hex[:6]}')
        domain = f'strict-{uuid.uuid4().hex[:8]}.example'
        with app.app_context():
            db.session.add(AcmeLocalDomain(domain=domain, issuing_ca_id=ca['id']))
            db.session.commit()
        account = _new_account(app)
        order_id = _ready_order(app, account, [{'type': 'dns', 'value': domain}])
        for ext, needle in ((EMPTY_SAN_RAW, EMPTY_SAN),
                            (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read')):
            der = _csr(domain, ext).public_bytes(serialization.Encoding.DER)
            r = _signed(client, account, f'/acme/order/{order_id}/finalize', {'csr': _b64u(der)})
            assert r.status_code == 400, r.get_json()
            assert r.get_json()['type'] == 'urn:ietf:params:acme:error:badCSR'
            assert needle in r.get_json()['detail']
            assert _read(client, account, order_id)['status'] == 'ready'

    @pytest.mark.parametrize('ext,needle', [(EMPTY_SAN_RAW, EMPTY_SAN),
                                            (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read')])
    def test_wstep_answers_a_fault(self, app, client, wstep_renew_config, ext, needle):
        cert, key = _issue_test_cert(app, wstep_renew_config, common_name='wstep.strict.test')
        csr = (x509.CertificateSigningRequestBuilder().subject_name(cert.subject)
               .add_extension(ext, critical=False).sign(key, hashes.SHA256()))
        r = client.post(RENEW_URL, data=_build_signed_rst(cert, key, csr, message_id='urn:uuid:strict-san'))
        assert r.status_code == 400, r.data
        assert etree.fromstring(r.data).find('.//{http://www.w3.org/2003/05/soap-envelope}Fault') is not None
        assert needle.encode() in r.data


@pytest.mark.parametrize('ext,needle', [(EMPTY_SAN_RAW, EMPTY_SAN),
                                        (EMPTY_EKU_RAW, 'extendedKeyUsage extension cannot be read')])
def test_upload_and_import_refuse_a_request_no_ca_could_sign(auth_client, ext, needle):
    pem = _csr('stored.strict.test', ext).public_bytes(serialization.Encoding.PEM).decode()
    r = auth_client.post('/api/v2/csrs/upload', json={'pem': pem})
    assert r.status_code == 400 and needle in r.get_json()['message'], r.get_json()
    r = auth_client.post('/api/v2/csrs/import', data={'pem_content': pem})
    assert r.status_code == 400 and needle in r.get_json()['message'], r.get_json()


def _tlv(tag, body):
    n = len(body)
    length = bytes([n]) if n < 128 else (bytes([0x81, n]) if n < 256 else bytes([0x82, n >> 8, n & 255]))
    return bytes([tag]) + length + body


def _signed(key, template, attributes):
    """A CSR of *template*'s subject and key whose attributes are the DER *attributes*, signed again."""
    import asn1crypto.csr
    from cryptography.hazmat.primitives.asymmetric import ec as _ec
    request = asn1crypto.csr.CertificationRequest.load(template.public_bytes(serialization.Encoding.DER))
    info = request['certification_request_info']
    tbs = _tlv(0x30, info['version'].dump() + info['subject'].dump() + info['subject_pk_info'].dump()
               + _tlv(0xa0, attributes))
    signature = asn1crypto.core.OctetBitString(key.sign(tbs, _ec.ECDSA(hashes.SHA256()))).dump()
    return x509.load_der_x509_csr(_tlv(0x30, tbs + request['signature_algorithm'].dump() + signature))


def _extension_request(values_der):
    oid = asn1crypto.core.ObjectIdentifier('1.2.840.113549.1.9.14').dump()
    return _tlv(0x30, oid + _tlv(0x31, values_der))


def _malformed(kind):
    key = ec.generate_private_key(ec.SECP256R1())
    template = _csr('malformed.strict.test', key=key)
    if kind == 'duplicate san':
        oid = asn1crypto.core.ObjectIdentifier('2.5.29.17').dump()
        names = _tlv(0x30, _tlv(0x82, b'malformed.strict.test'))
        one = _tlv(0x30, oid + _tlv(0x04, names))
        return _signed(key, template, _extension_request(_tlv(0x30, one + one)))
    if kind == 'x400Address':
        return _csr('malformed.strict.test', x509.UnrecognizedExtension(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x04\xa3\x02\x30\x00'), key=key)
    return _signed(key, template, _extension_request(b'\x02\x01\x05'))


MALFORMED = [('duplicate san', 'subjectAltName extension twice'),
             ('x400Address', 'x400Address or ediPartyName'),
             ('integer', 'extensionRequest attribute cannot be read')]


class TestMalformedRequests:
    """A duplicated extension, a GeneralName pyca cannot read, an extensionRequest that is not
    Extensions: refused with the reason, never a 500 or a bare failure."""

    @pytest.mark.parametrize('kind,needle', MALFORMED)
    def test_requested_extensions_refuses(self, kind, needle):
        with pytest.raises(RequestRejected, match=needle):
            requested_extensions(_malformed(kind))

    @pytest.mark.parametrize('kind,needle', MALFORMED)
    def test_upload_answers_400(self, auth_client, kind, needle):
        r = _upload(auth_client, _malformed(kind))
        assert r.status_code == 400 and needle in r.get_json()['message'], r.get_json()

    @pytest.mark.parametrize('kind,needle', MALFORMED)
    def test_est_answers_400_with_the_reason(self, client, est_config, kind, needle):
        r = _post_csr(client, 'simpleenroll', _malformed(kind), headers=_basic_auth())
        assert r.status_code == 400, r.data
        assert needle.encode() in r.data


class TestSerialNumberOnRenewal:
    """A content deviation in a readable encoding is kept on renewal: a serialNumber the
    renewed certificate holds as a UTF8String keeps its value; a PrintableString one does not."""

    @staticmethod
    def _subject(value, string_type):
        from cryptography.x509.name import _ASN1Type
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'serial.strict.test'),
                          x509.NameAttribute(NameOID.SERIAL_NUMBER, value, _type=getattr(_ASN1Type, string_type))])

    def _renewed(self, subject):
        class Renewed:
            extensions = x509.Extensions([])
        Renewed.subject = subject
        return Renewed()

    def test_a_utf8string_serial_number_is_renewed(self):
        subject = self._subject('AB_12', 'UTF8String')
        refuse_malformed_request(subject, [], self._renewed(subject))
        with pytest.raises(RequestRejected, match='PrintableString alphabet'):
            refuse_malformed_request(subject, [])

    def test_a_printablestring_serial_number_off_its_alphabet_is_not(self):
        subject = self._subject('AB_12', 'PrintableString')
        with pytest.raises(RequestRejected, match='PrintableString alphabet'):
            refuse_malformed_request(subject, [], self._renewed(subject))

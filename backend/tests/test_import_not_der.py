"""A certificate that is not DER (RFC 5280 4.1, X.690 11.6) is refused with its reason on every import (#482):
a multi-valued RDN whose SET OF is not sorted is named, other ASN.1 defects by kind and field."""
import base64
import datetime as dt
import io
import ssl
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.truststore import TrustedCertificate
from services.smart_import.parser import SmartParser
from tests.conftest import get_json
from utils.certificate_readability import not_der_reason


def _not_der(field):
    return (f'not DER: the attributes of a multi-valued RDN in its {field} are not in DER order (X.690 11.6); '
            'the tool that made it must be fixed or the certificate regenerated')


def _tlv(data, i=0):
    """(start, end) of the value of the DER element at *i*."""
    n, start = data[i + 1], i + 2
    if n & 0x80:
        n, start = int.from_bytes(data[start:start + (n & 0x7f)], 'big'), start + (n & 0x7f)
    return start, start + n


def _children(data):
    out, i = [], 0
    while i < len(data):
        end = _tlv(data, i)[1]
        out.append(data[i:end])
        i = end
    return out


def _der(tag, body):
    n = len(body)
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([tag]) + (bytes([n]) if n < 0x80 else bytes([0x80 | len(raw)]) + raw) + body


def _multi_rdn_root(cn, unsorted=('issuer', 'subject')):
    """A self-signed root whose subject and issuer are ONE RDN of C, ST, L, O and CN, as DER sorts them;
    the names in *unsorted* get the attributes in reverse order and the TBS is re-signed with its key."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.RelativeDistinguishedName([
        x509.NameAttribute(NameOID.COUNTRY_NAME, 'FR'),
        x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, 'Ile de France'),
        x509.NameAttribute(NameOID.LOCALITY_NAME, 'Paris'),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example'),
        x509.NameAttribute(NameOID.COMMON_NAME, cn)])])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(dt.datetime(2026, 1, 1)).not_valid_after(dt.datetime(2036, 1, 1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    der = cert.public_bytes(serialization.Encoding.DER)
    if not unsorted:
        return der
    tbs, alg, _sig = _children(der[slice(*_tlv(der))])
    sorted_name = name.public_bytes()
    rdn = sorted_name[slice(*_tlv(sorted_name))]
    atvs = _children(rdn[slice(*_tlv(rdn))])
    assert atvs == sorted(atvs) and len(set(atvs)) == 5
    reversed_name = _der(0x30, _der(0x31, b''.join(reversed(atvs))))
    issuer_at = tbs.index(sorted_name)
    subject_at = tbs.index(sorted_name, issuer_at + 1)
    for at in sorted(at for field, at in (('issuer', issuer_at), ('subject', subject_at)) if field in unsorted):
        tbs = tbs[:at] + reversed_name + tbs[at + len(sorted_name):]
    signature = key.sign(tbs, ec.ECDSA(hashes.SHA256()))
    return _der(0x30, tbs + alg + _der(0x03, b'\x00' + signature))


def _pem(der):
    return ssl.DER_cert_to_PEM_cert(der)


def test_the_vector_is_refused_by_the_der_rule_only():
    sorted_der = _multi_rdn_root('Vector', ())
    assert x509.load_der_x509_certificate(sorted_der).subject.rfc4514_string().startswith('C=FR+')
    with pytest.raises(ValueError, match='InvalidSetOrdering'):
        x509.load_der_x509_certificate(_multi_rdn_root('Vector bad'))


@pytest.mark.parametrize('unsorted, field', [(('issuer', 'subject'), 'issuer'), (('subject',), 'subject')])
def test_the_reason_names_the_name_whose_rdn_is_unsorted(unsorted, field):
    with pytest.raises(ValueError) as e:
        x509.load_der_x509_certificate(_multi_rdn_root('Which', unsorted))
    assert not_der_reason(e.value) == _not_der(field)


def test_other_asn1_defects_are_named_by_kind_and_field():
    der = _multi_rdn_root('Other', ())
    found = []
    for data in (der + b'\x00', der[:4] + b'\x31' + der[5:], der[:-5]):
        with pytest.raises(ValueError) as e:
            x509.load_der_x509_certificate(data)
        found.append(not_der_reason(e.value))
    assert found == ['not DER: extra data', 'not a certificate: unexpected tag at tbsCertificate',
                     'not a certificate: short data']
    assert not_der_reason(ValueError('Unable to load PEM file')) is None


def test_bytes_no_label_calls_a_certificate_are_one_only_past_its_outer_structure():
    """A whole Certificate then more bytes, or a failure inside its TbsCertificate: anything else is not one."""
    reasons = []
    for data in (_multi_rdn_root('Unlabelled', ()) + b'\x00', _multi_rdn_root('Unlabelled bad'),
                 b'not-a-valid-pem', b'\x30\x03\x02\x01\x01'):
        with pytest.raises(ValueError) as e:
            x509.load_der_x509_certificate(data)
        reasons.append(not_der_reason(e.value, labelled=False))
    assert reasons == ['not DER: extra data', _not_der('issuer'), None, None]


def _other_der_objects():
    """Valid DER that is not a certificate: a CRL, a SubjectPublicKeyInfo and a CSR."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'Other {uuid.uuid4().hex[:8]}')])
    crl = (x509.CertificateRevocationListBuilder().issuer_name(name).last_update(dt.datetime(2026, 1, 1))
           .next_update(dt.datetime(2027, 1, 1)).sign(key, hashes.SHA256()))
    csr = x509.CertificateSigningRequestBuilder().subject_name(name).sign(key, hashes.SHA256())
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return {'crl': crl.public_bytes(serialization.Encoding.DER), 'spki': spki,
            'csr': csr.public_bytes(serialization.Encoding.DER)}


def test_valid_der_that_is_not_a_certificate_is_not_called_not_der():
    for data in _other_der_objects().values():
        with pytest.raises(ValueError) as e:
            x509.load_der_x509_certificate(data)
        assert not_der_reason(e.value, labelled=False) is None


def test_a_certificate_block_holding_a_key_is_not_a_certificate():
    key = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    pem = f'-----BEGIN CERTIFICATE-----\n{base64.b64encode(key).decode()}\n-----END CERTIFICATE-----\n'
    with pytest.raises(ValueError) as e:
        x509.load_pem_x509_certificate(pem.encode())
    assert not_der_reason(e.value) == 'not a certificate: unexpected tag at tbsCertificate'
    data = _analyze_parser(pem)
    assert data == ['root.pem, block 1 (CERTIFICATE) could not be read: '
                    'not a certificate: unexpected tag at tbsCertificate']


def _analyze_parser(content):
    parser = SmartParser()
    assert parser.parse_parts([('root.pem', content)]) == []
    return [message for _level, message in parser.problems]


def _analyze(auth_client, **body):
    r = auth_client.post('/api/v2/import/analyze', json=body)
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def test_smart_import_says_why_the_block_could_not_be_read(auth_client):
    data = _analyze(auth_client, content=_pem(_multi_rdn_root(f'Smart {uuid.uuid4().hex[:8]}')))
    assert data['objects'] == []
    assert data['validation']['errors'] == [f'Block 1 (CERTIFICATE) could not be read: {_not_der("issuer")}']


@pytest.mark.parametrize('label', ['BINARY DATA', 'DER CERTIFICATE'])
def test_smart_import_says_why_a_binary_certificate_could_not_be_read(auth_client, label):
    der = _multi_rdn_root(f'Smart der {uuid.uuid4().hex[:8]}', ('subject',))
    wrapped = f'-----BEGIN {label}-----\n{base64.b64encode(der).decode()}\n-----END {label}-----'
    data = _analyze(auth_client, parts=[{'name': 'root.der', 'content': wrapped}])
    assert data['validation']['errors'] == [f'root.der could not be read: {_not_der("subject")}']


@pytest.mark.parametrize('kind', ['crl', 'spki', 'csr'])
def test_smart_import_does_not_call_other_der_not_der(auth_client, kind):
    der = _other_der_objects()[kind]
    wrapped = f'-----BEGIN BINARY DATA-----\n{base64.b64encode(der).decode()}\n-----END BINARY DATA-----'
    data = _analyze(auth_client, parts=[{'name': f'other.{kind}', 'content': wrapped}])
    assert not any('not DER' in error for error in data['validation']['errors']), data['validation']


def test_smart_import_reads_a_sorted_multi_valued_rdn(auth_client):
    data = _analyze(auth_client, content=_pem(_multi_rdn_root(f'Smart ok {uuid.uuid4().hex[:8]}', ())))
    assert [o['type'] for o in data['objects']] == ['certificate']
    assert data['validation']['errors'] == []


def _counts(app, cn):
    with app.app_context():
        return (CA.query.filter(CA.subject.contains(cn)).count(),
                Certificate.query.filter(Certificate.subject.contains(cn)).count(),
                TrustedCertificate.query.filter(TrustedCertificate.subject.contains(cn)).count())


def _post(auth_client, route, der, form):
    if form == 'pem_content':
        return auth_client.post(route, data={'pem_content': _pem(der)}, content_type='multipart/form-data')
    if form == 'json':
        return auth_client.post(route, json={'name': 'not der', 'certificate_pem': _pem(der)})
    body = _pem(der).encode() if form == 'pem_file' else der
    return auth_client.post(route, data={'file': (io.BytesIO(body), f'root.{form[:3]}')},
                            content_type='multipart/form-data')


_ROUTES = [(route, form) for route in ('/api/v2/certificates/import', '/api/v2/cas/import', '/api/v2/truststore/import')
           for form in ('pem_file', 'der_file')] + [
    ('/api/v2/certificates/import', 'pem_content'), ('/api/v2/cas/import', 'pem_content'),
    ('/api/v2/truststore', 'json')]


@pytest.mark.parametrize('route, form', _ROUTES)
def test_an_import_refuses_the_certificate_and_says_why(app, auth_client, route, form):
    cn = f'Not DER {uuid.uuid4().hex[:8]}'
    r = _post(auth_client, route, _multi_rdn_root(cn), form)
    assert r.status_code == 400, r.data
    assert get_json(r)['message'] == f'The certificate cannot be imported: {_not_der("issuer")}'
    assert _counts(app, cn) == (0, 0, 0)


@pytest.mark.parametrize('kind', ['crl', 'spki', 'csr'])
@pytest.mark.parametrize('route', ['/api/v2/certificates/import', '/api/v2/cas/import', '/api/v2/truststore/import'])
def test_an_import_does_not_call_other_der_not_der(auth_client, route, kind):
    r = _post(auth_client, route, _other_der_objects()[kind], 'der_file')
    assert r.status_code == 400, r.data
    assert get_json(r)['message'] == _GENERAL_REASON[route], r.data


_GENERAL_REASON = {'/api/v2/certificates/import': 'Invalid input', '/api/v2/cas/import': 'Invalid CA data',
                   '/api/v2/truststore/import': 'Invalid certificate data'}


def test_a_constructed_string_is_not_der():
    """X.690 10.2: DER encodes a string primitive; a constructed BIT STRING is BER only."""
    from utils.certificate_readability import UnreadableCertificate, load_certificate
    der = bytearray(_plain_der())
    der[_signature_value_offset(bytes(der))] = 0x23
    with pytest.raises(UnreadableCertificate, match='not DER: constructed string at signatureValue'):
        load_certificate(bytes(der), der=True)


@pytest.mark.parametrize('route, form', _ROUTES)
def test_an_import_accepts_a_sorted_multi_valued_rdn(app, auth_client, route, form):
    cn = f'DER ok {uuid.uuid4().hex[:8]}'
    r = _post(auth_client, route, _multi_rdn_root(cn, ()), form)
    assert r.status_code == 201, r.data
    assert sum(_counts(app, cn)) == 1


def test_the_parser_names_the_defect_for_each_part():
    parser = SmartParser()
    assert parser.parse_parts([('root.pem', _pem(_multi_rdn_root('Parts')))]) == []
    assert parser.problems == [('error', f'root.pem, block 1 (CERTIFICATE) could not be read: {_not_der("issuer")}')]


def test_a_trusted_certificate_that_is_not_der_says_why():
    block = _pem(_multi_rdn_root('Trusted')).replace('BEGIN CERTIFICATE', 'BEGIN TRUSTED CERTIFICATE').replace(
        'END CERTIFICATE', 'END TRUSTED CERTIFICATE')
    parser = SmartParser()
    assert parser.parse_parts([('root.pem', block)]) == []
    assert parser.problems == [('error', 'root.pem, block 1 (TRUSTED CERTIFICATE) could not be read: an OpenSSL '
                                         'TRUSTED CERTIFICATE whose certificate does not decode before its trust '
                                         f'settings ({_not_der("issuer")})')]


@pytest.mark.parametrize('form', ['pem_content', 'der_file'])
def test_installing_a_ca_certificate_that_is_not_der_says_why(app, auth_client, form):
    with app.app_context():
        ca = CA(refid=uuid.uuid4().hex, descr='External not DER', crt='', prv=None, serial=0)
        db.session.add(ca)
        db.session.commit()
        ca_id = ca.id
    try:
        r = _post(auth_client, f'/api/v2/cas/{ca_id}/certificate', _multi_rdn_root('External bad'), form)
        assert r.status_code == 400, r.data
        assert get_json(r)['message'] == f'The certificate cannot be imported: {_not_der("issuer")}'
    finally:
        with app.app_context():
            CA.query.filter_by(id=ca_id).delete()
            db.session.commit()


def _plain_der() -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Constructed')])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(7).not_valid_before(now).not_valid_after(now + dt.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER)


def _signature_value_offset(der: bytes) -> int:
    """Offset of the signatureValue tag: the third element of the outer SEQUENCE."""
    def header(at):
        length = der[at + 1]
        if length < 0x80:
            return at + 2, length
        size = length & 0x7f
        return at + 2 + size, int.from_bytes(der[at + 2:at + 2 + size], 'big')
    at, _ = header(0)
    for _ in range(2):
        start, length = header(at)
        at = start + length
    return at

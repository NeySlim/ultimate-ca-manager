"""Smart Import names what it could not read (#482): a block or a file that gives no object is an
error of the analysis, with the file name the form sends (`parts`) or the block position, never
skipped in silence. A PEM with text around it, as OpenSSL writes it, is read."""
import base64
import datetime as dt
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import PrivateFormat, pkcs12
from cryptography.x509.oid import NameOID

from models import CA, db
from services.smart_import import parser as parser_mod
from services.smart_import.parser import MAX_PASSWORD_ATTEMPTS, SmartParser
from tests.conftest import get_json

ANALYZE = '/api/v2/import/analyze'
EXECUTE = '/api/v2/import/execute'
GARBAGE_CERT = '-----BEGIN CERTIFICATE-----\nTUlJQm5vdCBhIGNlcnRpZmljYXRl\n-----END CERTIFICATE-----\n'


def _p521_root(cn):
    """A P-521 root signed with ecdsa-with-SHA512, without SKI nor AKI (the reported one)."""
    key = ec.generate_private_key(ec.SECP521R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(dt.datetime(2026, 1, 1)).not_valid_after(dt.datetime(2046, 1, 1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                           critical=True)
            .sign(key, hashes.SHA512()))
    assert cert.signature_algorithm_oid == x509.oid.SignatureAlgorithmOID.ECDSA_WITH_SHA512
    return key, cert


def _key_pem(key, form):
    fmt = PrivateFormat.PKCS8 if form == 'pkcs8' else PrivateFormat.TraditionalOpenSSL
    return key.private_bytes(serialization.Encoding.PEM, fmt, serialization.NoEncryption()).decode()


def _cert_pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _analyze(auth_client, **body):
    r = auth_client.post(ANALYZE, json=body)
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def _wrapped(label, data: bytes):
    return f'-----BEGIN {label}-----\n{base64.b64encode(data).decode()}\n-----END {label}-----'


# What `openssl x509 -text`, `openssl pkcs12 -nokeys` and `openssl x509 -subject` put around the PEM
TEXT_BEFORE = ('Bag Attributes\n    localKeyID: 01 02 03\nsubject=CN=Shown root\n'
               'issuer=CN=Shown root\nCertificate:\n    Data:\n        Version: 3 (0x2)\n\n')


@pytest.mark.parametrize('form', ['pkcs8', 'sec1'])
@pytest.mark.parametrize('layout', ['plain', 'text-around', 'parts'])
def test_a_p521_root_without_key_identifiers_is_found_with_its_key(auth_client, form, layout):
    key, cert = _p521_root(f'P521 Root {uuid.uuid4().hex[:8]}')
    cert_pem, key_pem = _cert_pem(cert), _key_pem(key, form)
    if layout == 'plain':
        data = _analyze(auth_client, content=cert_pem + key_pem)
    elif layout == 'text-around':
        data = _analyze(auth_client, content='﻿' + TEXT_BEFORE + cert_pem + '\nsome trailing note\n' + key_pem)
    else:
        data = _analyze(auth_client, parts=[{'name': 'root.crt', 'content': TEXT_BEFORE + cert_pem},
                                            {'name': 'root.key', 'content': key_pem}])
    root, found_key = data['objects']
    assert (root['type'], root['is_ca'], found_key['type']) == ('certificate', True, 'private_key')
    assert found_key['key_algorithm'] == 'EC secp521r1'
    assert root['matched_key_index'] == 1 and found_key['matched_cert_index'] == 0
    assert data['validation']['errors'] == [] and data['validation']['warnings'] == []


def test_an_unreadable_certificate_block_is_an_analysis_error(auth_client):
    key, _ = _p521_root('unused')
    data = _analyze(auth_client, content=GARBAGE_CERT + _key_pem(key, 'pkcs8'))
    assert [o['type'] for o in data['objects']] == ['private_key']
    assert data['validation']['errors'] == ['Block 1 (CERTIFICATE) could not be read: not a certificate: short data']
    assert data['summary']['error_count'] == 1 and data['summary']['is_valid'] is False


def test_the_file_that_gave_nothing_is_named(auth_client):
    key, cert = _p521_root(f'Named {uuid.uuid4().hex[:8]}')
    data = _analyze(auth_client, parts=[
        {'name': None, 'content': _cert_pem(cert)},
        {'name': 'notes.pem', 'content': 'subject=CN=only text, no PEM block here'},
        {'name': 'broken.cer', 'content': _wrapped('BINARY DATA', b'\x30\x03\x02\x01\x01')},
        {'name': 'chain.pem', 'content': _cert_pem(cert) + GARBAGE_CERT},
    ])
    assert len(data['objects']) == 2
    assert data['validation']['errors'] == [
        'notes.pem: no certificate, private key, CSR, PKCS#7 or PKCS#12 found',
        'broken.cer could not be read: not a certificate, private key, CSR, PKCS#7 or PKCS#12',
        'chain.pem, block 2 (CERTIFICATE) could not be read: not a certificate: short data',
    ]


def test_content_with_no_object_is_an_error(auth_client):
    data = _analyze(auth_client, content='hello, this is not a certificate')
    assert data['objects'] == []
    assert data['validation']['errors'] == ['No certificate, private key, CSR, PKCS#7 or PKCS#12 found']


def test_a_der_file_sent_as_binary_data_is_read(auth_client):
    key, cert = _p521_root(f'Der {uuid.uuid4().hex[:8]}')
    der_key = key.private_bytes(serialization.Encoding.DER, PrivateFormat.PKCS8, serialization.NoEncryption())
    data = _analyze(auth_client, parts=[
        {'name': 'root.cer', 'content': _wrapped('BINARY DATA', cert.public_bytes(serialization.Encoding.DER))},
        {'name': 'root.der', 'content': _wrapped('BINARY DATA', der_key)}])
    assert [o['type'] for o in data['objects']] == ['certificate', 'private_key']
    assert data['objects'][0]['matched_key_index'] == 1
    assert data['validation']['errors'] == []


def test_a_block_of_a_type_not_imported_is_a_warning(auth_client):
    key = ec.generate_private_key(ec.SECP521R1())
    params = '-----BEGIN EC PARAMETERS-----\nBgUrgQQAIw==\n-----END EC PARAMETERS-----\n'
    data = _analyze(auth_client, parts=[{'name': 'ecparam.pem', 'content': params + _key_pem(key, 'sec1')}])
    assert [o['type'] for o in data['objects']] == ['private_key']
    assert data['validation']['errors'] == []
    assert data['validation']['warnings'] == [
        'ecparam.pem, block 1 (EC PARAMETERS) is not imported: Smart Import reads certificates, '
        'private keys, CSRs, PKCS#7 and PKCS#12']


def test_a_file_with_only_a_type_not_imported_is_also_an_error(auth_client):
    public = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    data = _analyze(auth_client, parts=[{'name': 'pub.pem', 'content': public}])
    assert data['validation']['warnings'] == [
        'pub.pem, block 1 (PUBLIC KEY) is not imported: Smart Import reads certificates, '
        'private keys, CSRs, PKCS#7 and PKCS#12']
    assert data['validation']['errors'] == ['pub.pem: no certificate, private key, CSR, PKCS#7 or PKCS#12 found']


def test_a_pkcs12_the_password_does_not_open_says_so(auth_client):
    key, cert = _p521_root(f'P12 {uuid.uuid4().hex[:8]}')
    p12 = pkcs12.serialize_key_and_certificates(b'x', key, cert, None,
                                                serialization.BestAvailableEncryption(b'right'))
    data = _analyze(auth_client, password='wrong', parts=[{'name': 'root.p12', 'content': _wrapped('PKCS12', p12)}])
    assert data['objects'] == []
    assert data['validation']['errors'] == [
        'root.p12 could not be read: the PKCS#12 could not be opened with the password given']


@pytest.mark.parametrize('label', ['PKCS12', 'BINARY DATA'])
def test_a_pkcs12_sent_without_its_password_asks_for_it(auth_client, label):
    key, cert = _p521_root(f'P12 {uuid.uuid4().hex[:8]}')
    p12 = pkcs12.serialize_key_and_certificates(b'x', key, cert, None,
                                                serialization.BestAvailableEncryption(b'right'))
    data = _analyze(auth_client, parts=[{'name': 'root.p12', 'content': _wrapped(label, p12)}])
    assert data['objects'] == []
    assert data['validation']['errors'] == ['root.p12 could not be read: the PKCS#12 needs its password']


# OpenSSL's trust settings (X509_CERT_AUX) after the certificate: trusted for serverAuth
_TRUST_AUX = bytes.fromhex('300c300a06082b06010505070301')


@pytest.mark.parametrize('label', ['X509 CERTIFICATE', 'X.509 CERTIFICATE'])
def test_legacy_certificate_labels_are_read_with_a_warning(auth_client, label):
    """RFC 7468 section 5.1: parsers SHOULD NOT treat these labels as CERTIFICATE, with a valid
    exception for backwards compatibility, potentially together with a warning."""
    _key, cert = _p521_root(f'Legacy {uuid.uuid4().hex[:8]}')
    der = cert.public_bytes(serialization.Encoding.DER)
    data = _analyze(auth_client, include_pem=True,
                    parts=[{'name': 'root.pem', 'content': _wrapped(label, der)}])
    assert [o['type'] for o in data['objects']] == ['certificate']
    assert data['objects'][0]['pem'].startswith('-----BEGIN CERTIFICATE-----')
    assert data['validation']['errors'] == []
    assert data['validation']['warnings'] == [
        f'root.pem, block 1 ({label}) read as CERTIFICATE for backwards compatibility']
    unnamed = _analyze(auth_client, content=_wrapped(label, der))
    assert unnamed['validation']['warnings'] == [
        f'Block 1 ({label}) read as CERTIFICATE for backwards compatibility']


@pytest.mark.parametrize('begin, end', [('X509 CERTIFICATE', 'CERTIFICATE'),
                                        ('CERTIFICATE', 'X509 CERTIFICATE'),
                                        ('TRUSTED CERTIFICATE', 'X.509 CERTIFICATE'),
                                        ('X509  CERTIFICATE', 'X509 CERTIFICATE')])
def test_a_block_whose_begin_and_end_labels_differ_is_an_error(auth_client, begin, end):
    _key, cert = _p521_root(f'Mismatch {uuid.uuid4().hex[:8]}')
    body = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
    data = _analyze(auth_client, parts=[{'name': 'root.pem',
                                         'content': f'-----BEGIN {begin}-----\n{body}\n-----END {end}-----\n'}])
    assert data['objects'] == []
    assert data['validation']['errors'] == [
        f"root.pem, block 1 ({' '.join(begin.split())}) could not be read: its BEGIN and END labels "
        f'differ (END {end})']
    assert data['validation']['warnings'] == []


def _tlv(tag, body: bytes) -> bytes:
    n = len(body)
    return bytes([tag]) + (bytes([n]) if n < 128 else bytes([0x81, n])) + body


_SERVER_AUTH = bytes.fromhex('06082b06010505070301')
_CLIENT_AUTH = bytes.fromhex('06082b06010505070302')
_EMAIL = bytes.fromhex('06082b06010505070304')
_ALIAS = 'secret-alias-7f3c'


def _trusted(cn, aux: bytes):
    _key, cert = _p521_root(cn)
    return cert, _wrapped('TRUSTED CERTIFICATE', cert.public_bytes(serialization.Encoding.DER) + aux)


@pytest.mark.parametrize('aux', [b'', b'\x30\x00'])
def test_a_trusted_certificate_without_trust_settings_is_read_silently(auth_client, aux):
    """OpenSSL's TRUSTED CERTIFICATE is the certificate followed by its trust settings."""
    _cert, block = _trusted(f'Trusted {uuid.uuid4().hex[:8]}', aux)
    data = _analyze(auth_client, include_pem=True, parts=[{'name': 'root.pem', 'content': block}])
    assert [o['type'] for o in data['objects']] == ['certificate']
    assert data['objects'][0]['pem'].startswith('-----BEGIN CERTIFICATE-----')
    assert data['validation']['errors'] == [] and data['validation']['warnings'] == []


def test_trust_settings_without_rejection_give_one_warning_for_all_blocks(auth_client):
    """A system bundle carries trust settings on every block: one line, not one per block."""
    blocks = [_trusted(f'Bundle {i} {uuid.uuid4().hex[:8]}', aux)[1] for i, aux in enumerate([
        _TRUST_AUX, _tlv(0x30, _tlv(0x0c, _ALIAS.encode())), _tlv(0x30, _tlv(0x30, _SERVER_AUTH + _CLIENT_AUTH))])]
    data = _analyze(auth_client, parts=[{'name': 'bundle.pem', 'content': '\n'.join(blocks[:2])},
                                        {'name': 'other.pem', 'content': blocks[2]}])
    assert [o['type'] for o in data['objects']] == ['certificate'] * 3
    assert data['validation']['errors'] == []
    assert data['validation']['warnings'] == [
        'The trust settings of 3 TRUSTED CERTIFICATE blocks are not imported: UCM keeps no per-usage trust settings']
    assert _ALIAS not in str(data)


def test_rejecting_or_unreadable_trust_settings_are_named_block_by_block(auth_client):
    tag = uuid.uuid4().hex[:8]
    rejecting = _tlv(0x30, _tlv(0x30, _SERVER_AUTH) + _tlv(0xa0, _EMAIL + _CLIENT_AUTH) + _tlv(0x0c, _ALIAS.encode()))
    _c1, plain = _trusted(f'Plain {tag}', _TRUST_AUX)
    c2, refused = _trusted(f'Refused {tag}', rejecting)
    c3, broken = _trusted(f'Broken {tag}', b'\x30\x05\x06\x03')
    data = _analyze(auth_client, parts=[{'name': 'bundle.pem', 'content': '\n'.join([plain, refused, broken])}])
    assert [o['type'] for o in data['objects']] == ['certificate'] * 3
    assert data['validation']['errors'] == []
    assert data['validation']['warnings'] == [
        f'The trust settings of bundle.pem, block 2 ({c2.subject.rfc4514_string()}) reject emailProtection, '
        'clientAuth and are not imported: UCM keeps no per-usage trust settings',
        f'The trust settings of bundle.pem, block 3 ({c3.subject.rfc4514_string()}) could not be decoded '
        'and are not imported: UCM keeps no per-usage trust settings',
        'The trust settings of 1 TRUSTED CERTIFICATE block are not imported: UCM keeps no per-usage trust settings']
    assert _ALIAS not in str(data)
    unnamed = _analyze(auth_client, content=refused)
    assert unnamed['validation']['warnings'] == [
        f'The trust settings of block 1 ({c2.subject.rfc4514_string()}) reject emailProtection, '
        'clientAuth and are not imported: UCM keeps no per-usage trust settings']


def test_a_trusted_certificate_refused_after_decoding_is_not_called_undecodable(monkeypatch):
    def refused(self, cert):
        raise ValueError('refused')
    monkeypatch.setattr(SmartParser, '_parse_x509_cert', refused)
    _cert, block = _trusted(f'Refused {uuid.uuid4().hex[:8]}', _TRUST_AUX)
    parser = SmartParser()
    assert parser.parse_parts([('root.pem', block)]) == []
    assert parser.problems == [('error', 'root.pem, block 1 (TRUSTED CERTIFICATE) could not be read')]


def test_a_trusted_certificate_that_does_not_decode_says_why(auth_client):
    data = _analyze(auth_client, parts=[{'name': 'root.pem', 'content': _wrapped('TRUSTED CERTIFICATE', b'0' * 40)}])
    assert data['objects'] == []
    assert data['validation']['errors'] == [
        'root.pem, block 1 (TRUSTED CERTIFICATE) could not be read: an OpenSSL TRUSTED CERTIFICATE '
        'whose certificate does not decode before its trust settings (not a certificate: short data)']


@pytest.mark.parametrize('make', [lambda: rsa.generate_private_key(65537, 2048), lambda: ec.generate_private_key(ec.SECP256R1())])
def test_a_key_encrypted_with_pem_headers_is_read_with_its_password(auth_client, make):
    """RFC 1421 encryption, Proc-Type and DEK-Info headers inside the block, as `openssl rsa -aes256` writes it."""
    key = make()
    pem = key.private_bytes(serialization.Encoding.PEM, PrivateFormat.TraditionalOpenSSL,
                            serialization.BestAvailableEncryption(b'right')).decode()
    assert 'Proc-Type: 4,ENCRYPTED' in pem
    part = [{'name': 'legacy.key', 'content': pem}]
    opened = _analyze(auth_client, password='right', parts=part)
    assert [(o['type'], o['is_encrypted'], o['error']) for o in opened['objects']] == [('private_key', True, None)]
    assert opened['validation']['errors'] == []
    wrong = _analyze(auth_client, password='wrong', parts=part)
    assert [o['error'] for o in wrong['objects']] == [parser_mod.WRONG_PASSWORD]


@pytest.mark.parametrize('wrap', [lambda der: _wrapped('BINARY DATA', der), lambda der: base64.b64encode(der).decode()])
def test_a_der_csr_is_read(auth_client, wrap):
    """A CSR file in DER, as the form sends it or as bare base64, is read as the PEM one is."""
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'der-csr.example')]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName('der-csr.example')]), critical=False)
           .sign(key, hashes.SHA256()))
    data = _analyze(auth_client, parts=[{'name': 'req.csr', 'content': wrap(csr.public_bytes(serialization.Encoding.DER))}])
    assert [(o['type'], o['san_dns']) for o in data['objects']] == [('csr', ['der-csr.example'])]
    assert data['validation']['errors'] == []


@pytest.mark.parametrize('body, status', [
    ({'parts': 'x'}, 400),
    ({'parts': []}, 400),
    ({'parts': [{'name': 'a.pem'}]}, 400),
    ({'parts': [{'name': 3, 'content': 'x'}]}, 400),
    ({'parts': [{'name': 'n' * 256, 'content': 'x'}]}, 400),
    ({'parts': [{'name': 'a.pem', 'content': 'x'}], 'content': 'x'}, 400),
    ({'parts': [{'name': None, 'content': 'x'}] * 1001}, 400),
    ({'parts': [{'name': f'{i}.pem', 'content': 'A' * (2 * 1024 * 1024)} for i in range(3)]}, 413),
    # content is one text: a list would pass the checks of parts by
    ({'content': ['a']}, 400),
    ({'content': [['a.pem', 'x']] * 2000}, 400),
    ({'content': {'a': 'b'}}, 400),
    ({'content': 3}, 400),
])
@pytest.mark.parametrize('route', [ANALYZE, EXECUTE])
def test_parts_are_checked(auth_client, route, body, status):
    assert auth_client.post(route, json=body).status_code == status


def test_a_thousand_files_are_analysed(auth_client):
    """The import form sent any number of files in one content before parts: 1000 still pass."""
    data = _analyze(auth_client, parts=[{'name': f'{i}.pem', 'content': 'x'} for i in range(1000)])
    assert len(data['validation']['errors']) == 1000


def test_execute_reads_the_parts_and_reports_the_unread_block(app, auth_client):
    cn = f'Exec P521 {uuid.uuid4().hex[:8]}'
    key, cert = _p521_root(cn)
    parts = [{'name': 'root.key', 'content': _key_pem(key, 'sec1')},
             {'name': 'root.pem', 'content': TEXT_BEFORE + _cert_pem(cert) + GARBAGE_CERT}]
    analysed = _analyze(auth_client, parts=parts)
    assert [o['type'] for o in analysed['objects']] == ['private_key', 'certificate']
    r = auth_client.post(EXECUTE, json={'parts': parts, 'options': {'selected_indices': [0, 1]}})
    assert r.status_code == 200, r.data
    result = get_json(r)['data']
    assert result['cas_imported'] == 1, result
    assert 'root.pem, block 2 (CERTIFICATE) could not be read: not a certificate: short data' in result['warnings']
    with app.app_context():
        ca = CA.query.filter(CA.subject.contains(cn)).one()
        assert ca.prv
        db.session.delete(ca)
        db.session.commit()


def test_the_password_budget_spans_the_parts(monkeypatch):
    """Each part is parsed apart, under one budget: more parts do not buy more key derivations."""
    tries = []

    def refused(data, password=None, **_budget):
        if password is not None:
            tries.append(password)
            raise ValueError('Bad decrypt. Incorrect password?')
        raise TypeError('Password was not given but private key is encrypted')
    monkeypatch.setattr(parser_mod, 'load_private_key_any', refused)
    sealed = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, PrivateFormat.PKCS8, serialization.BestAvailableEncryption(b'right')).decode()
    passwords = [f'wrong-{i}' for i in range(32)]
    objects = SmartParser().parse_parts([(f'{i}.key', sealed) for i in range(3)], passwords)
    assert len(objects) == 3
    assert len(tries) == MAX_PASSWORD_ATTEMPTS

"""What a request carries is priced from its encoding: a number, a tag, a container out of proportion is refused
before the library, or asn1crypto, is given it. One test for each route that loads a private key it received."""
import base64
import hashlib
import io
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from asn1crypto import cms, core
from asn1crypto import parser as asn1_parser
from asn1crypto import pkcs12 as asn1_pkcs12
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed448, ed25519, padding, rsa, x448, x25519
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12

from models import CA, Certificate, db
from services.smart_import import parser, validator
from tests.test_acme_account_requests import _post
from tests.test_requests_stay_short import (
    ANALYZE, CONVERT, DECODE, EXECUTE, KEY, MATCH, PASSWORD, _armour, _integer, _tlv, key_pem, new_key, pem, sign)
from utils import key_cost, pkcs12_layers
from utils.key_codec import MalformedKey, load_private_key_any
from utils.key_cost import RequestTooCostly

LARGER = 'larger than its key size allows'
NO_DH = 'Diffie-Hellman private keys are not supported'


# ---- Building blocks ------------------------------------------------------------------

def _oid(dotted):
    return core.ObjectIdentifier(dotted).dump()


def _seq(*parts):
    return _tlv(0x30, b''.join(parts))


def _number(bits):
    return secrets.randbits(bits) | 1 << (bits - 1) | 1


def _ints(*sizes):
    return b''.join(_integer(_number(bits)) for bits in sizes)


def _pkcs8(algorithm, key):
    return _seq(_integer(0), algorithm, _tlv(0x04, key))


NULL = b'\x05\x00'
RSA, PSS = '1.2.840.113549.1.1.1', '1.2.840.113549.1.1.10'
DSA, EC = '1.2.840.10040.4.1', '1.2.840.10045.2.1'
DH, DHX = '1.2.840.113549.1.3.1', '1.2.840.10046.2.1'


def _dsa(p=1024, q=160, g=1023, x=160):
    return _pkcs8(_seq(_oid(DSA), _seq(_ints(p, q, g))), _ints(x))


def _old_dsa(p=1024, q=160, g=1023, y=1023, x=160):
    return _seq(_integer(0), _ints(p, q, g, y, x))


def _dh(p=1024, x=256):
    return _pkcs8(_seq(_oid(DH), _seq(_ints(p), _integer(2))), _ints(x))


def _dhx(p=1024, x=256):
    return _pkcs8(_seq(_oid(DHX), _seq(_ints(p, p - 1, 256))), _ints(x))


def _rsa(n=2048, e=17, d=2047, p=1024, q=1024, dp=1023, dq=1023, qinv=1023):
    return _seq(_integer(0), _ints(n, e, d, p, q, dp, dq, qinv))


def _ec(size=32, curve=None):
    return _pkcs8(_seq(_oid(EC), curve or _oid('1.2.840.10045.3.1.7')),
                  _seq(_integer(1), _tlv(0x04, secrets.token_bytes(size))))


def _explicit_curve(size):
    return _seq(_integer(1), _seq(_oid('1.2.840.10045.1.1'), _ints(size)), _seq(_tlv(0x04, b'a' * 32) * 2),
                _tlv(0x04, b'\x04' + b'g' * 64), _ints(256), _integer(1))


def _numbers_of_a_large_exponent(size=2048):
    """An RSA key whose private exponent is the usual public one: its public exponent is as long as the modulus."""
    numbers = rsa.generate_private_key(65537, size).private_numbers()
    p, q, d = numbers.p, numbers.q, 65537
    e = pow(d, -1, (p - 1) * (q - 1))
    return rsa.RSAPrivateNumbers(p, q, d, d % (p - 1), d % (q - 1), pow(q, -1, p), rsa.RSAPublicNumbers(e, p * q))


@pytest.fixture(scope='module')
def large_exponent():
    return _numbers_of_a_large_exponent().private_key()


@pytest.fixture
def given(monkeypatch):
    """Every encoding the library was given as a private key, or as a PKCS#12."""
    seen = []
    for module, name in ((serialization, 'load_pem_private_key'), (serialization, 'load_der_private_key'),
                         (serialization, 'load_ssh_private_key'), (parser, 'load_key_and_certificates')):
        def spy(data, *args, _real=getattr(module, name), **kwargs):
            seen.append(data.encode() if isinstance(data, str) else bytes(data))
            return _real(data, *args, **kwargs)
        monkeypatch.setattr(module, name, spy)
    return seen


def _was_given(seen, der):
    for data in seen:
        blocks = [base64.b64decode(b''.join(body.split())) for body in
                  re.findall(rb'-----BEGIN [A-Z ]+-----(.*?)-----END', data, re.DOTALL)]
        if any(der in block for block in blocks or [data]):
            return True
    return False


# ---- Each route that loads a private key it received -----------------------------------

def _file(client, path, content, name='bundle.pem'):
    content = content.encode() if isinstance(content, str) else content
    return client.post(path, data={'file': (io.BytesIO(content), name), 'name': 'hostile'},
                       content_type='multipart/form-data')


def _without_key(app, model, **fields):
    with app.app_context():
        row = model(refid=secrets.token_hex(8), descr='hostile key', **fields)
        db.session.add(row)
        db.session.commit()
        return row.id


def _b64(text):
    return base64.b64encode(text.encode()).decode()


def _key_of_a_certificate(app, client, text, _der, _mp):
    cert = sign('hostile.example.test', KEY)
    row = _without_key(app, Certificate, crt=_b64(pem(cert)), serial_number=str(cert.serial_number))
    return client.post(f'/api/v2/certificates/{row}/key', json={'key': text})


def _key_of_a_csr(app, client, text, _der, _mp):
    csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(KEY, hashes.SHA256())
    row = _without_key(app, Certificate, csr=_b64(csr.public_bytes(serialization.Encoding.PEM).decode()))
    return client.post(f'/api/v2/csrs/{row}/key', json={'key': text})


def _key_of_a_ca(app, client, text, _der, _mp):
    row = _without_key(app, CA, crt=_b64(pem(sign('Hostile CA', KEY, ca=True))))
    return client.post(f'/api/v2/cas/{row}/key', json={'key': text})


def _restored_ca(app, client, text, _der, _mp):
    row = _without_key(app, CA, crt=_b64(pem(sign('Hostile CA', KEY, ca=True))), offline=True,
                       offline_mode='file_exported')
    return client.post(f'/api/v2/cas/{row}/restore', content_type='multipart/form-data',
                       data={'password': PASSWORD, 'key_file': (io.BytesIO(text.encode()), 'ca.key')})


def _acme_account(_app, client, text, _der, _mp):
    return client.post('/api/v2/acme/client/accounts', json={
        'label': 'hostile', 'email': 'a@example.test', 'directory_url': 'https://acme.example.test/directory',
        'environment': 'staging', 'account_key': text, 'account_key_pem': text, 'key': text})


def _opnsense(rows, client, monkeypatch, kind='cert'):
    from api.v2 import import_opnsense
    monkeypatch.setattr(import_opnsense, '_appliance_base_url',
                        lambda *a, **k: (('https://fw.example.test', None), None))
    monkeypatch.setattr(import_opnsense, '_fetch_rows', lambda *a, **k: rows if a[4] == kind else [])
    return client.post('/api/v2/import/opnsense/import', json={
        'host': 'fw.example.test', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'items': []})


def _row(key_text, cn='appliance.example.test', ca=False):
    name = secrets.token_hex(6)
    return {'uuid': name, 'refid': name, 'descr': name, 'crt': _b64(pem(sign(cn, KEY, ca=ca))), 'prv': _b64(key_text)}


def _gcloud(_app, _client, text, _der, _mp):
    """The service account of a DNS provider, used when a challenge is published."""
    from services.acme.dns_providers.gcloud import GoogleCloudDnsProvider
    provider = GoogleCloudDnsProvider({'project_id': 'p', 'service_account_json': json.dumps(
        {'client_email': 'a@example.test', 'private_key': text})})
    with pytest.raises(ValueError) as refused:
        provider._get_access_token()
    return refused


def _pkcs12_of(der):
    bag = _seq(_oid('1.2.840.113549.1.12.10.1.1'), _tlv(0xa0, der))
    data = lambda content: _seq(_oid('1.2.840.113549.1.7.1'), _tlv(0xa0, _tlv(0x04, content)))  # noqa: E731
    return _seq(_integer(3), data(_seq(data(_seq(bag)))))


ROUTES = {
    'import/analyze': lambda app, c, text, der, mp: c.post(ANALYZE, json={'content': text}),
    'import/execute': lambda app, c, text, der, mp: c.post(EXECUTE, json={'content': text}),
    'import/analyze, PKCS#12': lambda app, c, text, der, mp: c.post(
        ANALYZE, json={'content': _armour('PKCS12', _pkcs12_of(der))}),
    'certificates/import': lambda app, c, text, der, mp: _file(
        c, '/api/v2/certificates/import', pem(sign('hostile.example.test', KEY)) + text),
    'cas/import': lambda app, c, text, der, mp: _file(
        c, '/api/v2/cas/import', pem(sign('Hostile CA', KEY, ca=True)) + text),
    'certificates/import, PKCS#12': lambda app, c, text, der, mp: _file(
        c, '/api/v2/certificates/import', _pkcs12_of(der), 'bundle.p12'),
    'certificates/{id}/key': _key_of_a_certificate,
    'csrs/{id}/key': _key_of_a_csr,
    'cas/{id}/key': _key_of_a_ca,
    'cas/{id}/restore': _restored_ca,
    'acme/client/accounts': _acme_account,
    'import/opnsense, certificate': lambda app, c, text, der, mp: _opnsense([_row(text)], c, mp),
    'import/opnsense, CA': lambda app, c, text, der, mp: _opnsense([_row(text, 'Appliance CA', True)], c, mp, 'ca'),
    'DNS provider gcloud': _gcloud,
    'tools/convert': lambda app, c, text, der, mp: c.post(CONVERT, json={'pem': text, 'output_format': 'pem'}),
    'tools/match-keys': lambda app, c, text, der, mp: c.post(
        MATCH, json={'certificate': pem(sign('m.example.test', KEY)), 'private_key': text}),
    'tools/decode-cert, PKCS#12': lambda app, c, text, der, mp: c.post(
        DECODE, json={'pem': 'BASE64:' + base64.b64encode(_pkcs12_of(der)).decode()}),
}


@pytest.mark.parametrize('build,said', [(lambda: _dsa(x=4000), LARGER), (_dh, NO_DH)], ids=['DSA', 'DH'])
@pytest.mark.parametrize('route', ROUTES)
def test_no_route_gives_the_library_a_key_out_of_proportion(
        app, auth_client, monkeypatch, given, drop_new_cas_and_certificates, route, build, said):
    der = build()
    answer = ROUTES[route](app, auth_client, _armour('PRIVATE KEY', der), der, monkeypatch)
    assert not _was_given(given, der)
    if route in ('tools/decode-cert, PKCS#12', 'certificates/import, PKCS#12'):  # say only that they read none
        assert answer.status_code == 400
    else:
        assert said in (str(answer.value) if hasattr(answer, 'value') else answer.get_data(as_text=True))


@pytest.mark.parametrize('route', ['import/execute', 'certificates/{id}/key', 'cas/{id}/restore',
                                   'import/opnsense, certificate', 'tools/convert'])
def test_an_ordinary_key_still_reaches_it(app, auth_client, monkeypatch, drop_new_cas_and_certificates, route):
    """The refusals of the test above are those of the key, not of the request."""
    text = key_pem(KEY)
    if route == 'cas/{id}/restore':
        text = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.BestAvailableEncryption(PASSWORD.encode())).decode()
    answer = ROUTES[route](app, auth_client, text, b'', monkeypatch)
    assert answer.status_code in (200, 201), answer.get_data(as_text=True)
    assert 'not imported' not in answer.get_data(as_text=True)


# ---- Keys, family by family -------------------------------------------------------------

@pytest.mark.parametrize('der', [
    _dsa(x=2000), _dsa(q=300, x=160), _dsa(g=3000), _old_dsa(x=2000), _old_dsa(y=3000), _old_dsa(g=3000),
    _dh(), _dh(x=4000), _dhx(), _rsa(e=300), _rsa(d=5000), _rsa(p=5000), _rsa(q=5000), _rsa(dp=5000), _rsa(dq=5000),
    _rsa(qinv=5000), _pkcs8(_seq(_oid(RSA), NULL), _rsa(d=5000)), _pkcs8(_seq(_oid(PSS)), _rsa(d=5000)),
    _ec(300), _ec(curve=_explicit_curve(8192)), _seq(_integer(1), _tlv(0x04, b'k' * 300)),
    _pkcs8(_seq(_oid('1.3.101.112')), _tlv(0x04, b'k' * 17_000)),
], ids=['DSA x', 'DSA q', 'DSA g', 'old DSA x', 'old DSA y', 'old DSA g', 'DH', 'DH x', 'X9.42 DH', 'RSA e', 'RSA d',
        'RSA p', 'RSA q', 'RSA dP', 'RSA dQ', 'RSA qInv', 'PKCS#8 RSA d', 'PSS d', 'EC', 'explicit curve', 'SEC 1',
        'Ed25519'])
@pytest.mark.parametrize('sealed', [False, True], ids=['plain', 'sealed'])
def test_a_number_larger_than_its_key_allows_is_refused(given, der, sealed):
    if sealed and der[4:7] == b'\x02\x01\x00' and len(der) < 16_000:
        der = _sealed_der(der)
    with pytest.raises(MalformedKey):
        load_private_key_any(der, PASSWORD.encode() if sealed else None)
    with pytest.raises(MalformedKey):
        load_private_key_any(_armour('ENCRYPTED PRIVATE KEY' if sealed and b'PBES2' in _names(der) else 'PRIVATE KEY',
                                     der), PASSWORD.encode() if sealed else None)
    assert given == []


def _names(der):
    return b'PBES2' if bytes.fromhex('06092a864886f70d01050d') in der[:40] else b''


def _sealed_der(der, iterations=1000):
    """*der* as an EncryptedPrivateKeyInfo, whatever it holds: the library seals only the keys it loads."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    salt, iv = b's' * 16, b'i' * 16
    key = PBKDF2HMAC(hashes.SHA256(), 32, salt, iterations).derive(PASSWORD.encode())
    fill = 16 - len(der) % 16
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    kdf = _seq(_oid('1.2.840.113549.1.5.12'),
               _seq(_tlv(0x04, salt), _integer(iterations), _seq(_oid('1.2.840.113549.2.9'), NULL)))
    scheme = _seq(_oid('1.2.840.113549.1.5.13'),
                  _seq(kdf, _seq(_oid('2.16.840.1.101.3.4.1.42'), _tlv(0x04, iv))))
    return _seq(scheme, _tlv(0x04, encryptor.update(der + bytes([fill]) * fill) + encryptor.finalize()))


@pytest.mark.parametrize('der', [_rsa(n=16_400, p=8200, q=8200), _dsa(p=10_008)], ids=['RSA', 'DSA'])
def test_a_modulus_larger_than_the_library_computes_with_is_refused(given, der):
    with pytest.raises(RequestTooCostly):
        load_private_key_any(der)
    assert given == []


def test_a_family_without_a_price_never_reaches_the_library(given):
    with pytest.raises(UnsupportedAlgorithm, match='1.2.3.4'):
        load_private_key_any(_pkcs8(_seq(_oid('1.2.3.4')), b'k' * 32))
    assert given == []


def test_a_sealed_key_larger_than_any_key_is_not_decrypted():
    from asn1crypto import keys
    sealed = [keys.EncryptedPrivateKeyInfo.load(_sealed_der(_tlv(0x30, b'k' * size))) for size in (1000, 17_000)]
    assert len(pkcs12_layers.open_key(sealed[0], PASSWORD.encode())) > 1000
    with pytest.raises(pkcs12_layers.LayerUnsupported, match='16 KB'):
        pkcs12_layers.open_key(sealed[1], PASSWORD.encode())


def test_rc2_deciphered_in_python_is_priced_by_its_size():
    """RC2 at 40 bits, which older PKCS#12 files use, is not in the library."""
    rc2, triple_des = (_seq(_oid(f'1.2.840.113549.1.12.1.{n}'), _seq(_tlv(0x04, b's' * 8), _integer(2048))) for n in (6, 3))
    small, large = (pkcs12_layers.opening_cost(rc2, size)[0] for size in (1000, 1_000_000))
    assert small < 20_000 and large > parser.MAX_DERIVATION_COST
    assert pkcs12_layers.opening_cost(triple_des, 1_000_000)[0] < 20_000


def test_dsa_keys_are_counted_by_what_their_public_value_costs():
    der = dsa.generate_private_key(1024).private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    budget = key_cost.KeyBudget()
    load_private_key_any(der, budget=budget)
    budget.left = (key_cost.MAX_KEY_COST - budget.left) * 1.5
    load_private_key_any(der, budget=budget)
    with pytest.raises(RequestTooCostly):
        load_private_key_any(der, budget=budget)


def _keys():
    yield from (rsa.generate_private_key(65537, size) for size in (1024, 2048, 3072))
    yield rsa.generate_private_key(3, 2048)
    yield dsa.generate_private_key(1024)
    yield dsa.generate_private_key(2048)
    yield from (ec.generate_private_key(curve()) for curve in (
        ec.SECP256R1, ec.SECP384R1, ec.SECP521R1, ec.SECP256K1, ec.BrainpoolP512R1))
    yield from (kind.generate() for kind in (ed25519.Ed25519PrivateKey, ed448.Ed448PrivateKey,
                                             x25519.X25519PrivateKey, x448.X448PrivateKey))


def test_every_family_the_library_writes_is_still_read():
    plain, sealed = serialization.NoEncryption(), serialization.BestAvailableEncryption(PASSWORD.encode())
    for key in _keys():
        formats = [serialization.PrivateFormat.PKCS8]
        if isinstance(key, (rsa.RSAPrivateKey, dsa.DSAPrivateKey, ec.EllipticCurvePrivateKey)):
            formats.append(serialization.PrivateFormat.TraditionalOpenSSL)
        for form in formats:
            for encoding in (serialization.Encoding.PEM, serialization.Encoding.DER):
                for seal in (plain, sealed):
                    if (seal is sealed and encoding is serialization.Encoding.DER
                            and form is serialization.PrivateFormat.TraditionalOpenSSL):
                        continue  # RFC 1421 has no DER
                    data = key.private_bytes(encoding, form, seal)
                    read = load_private_key_any(data, PASSWORD.encode() if seal is sealed else None)
                    assert read.public_key() == key.public_key(), (type(key), form, encoding)


# ---- RSA public exponents ------------------------------------------------------------

def _certificate(key, signer=None, signer_name=None, **fields):
    """A certificate of *key*, which the library signs with *signer* whatever its exponent."""
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, fields.get('cn', 'Large exponent'))])
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(signer_name or name)
               .public_key(key.public_key()).serial_number(fields.get('serial') or x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
               .add_extension(x509.BasicConstraints(ca=fields.get('ca', False), path_length=None), critical=True))
    if fields.get('names'):
        builder = builder.add_extension(x509.SubjectAlternativeName(
            [x509.DNSName(name) for name in fields['names']]), critical=False)
    return builder.sign(signer or key, hashes.SHA256())


def _request(key, names=()):
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'large.example.test')]))
    if names:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
    return builder.sign(key, hashes.SHA256())


def test_a_key_with_a_large_exponent_verifies_nothing(large_exponent):
    from utils.cert_issuer import UnsupportedIssuerKey, verify_certificate_signature
    from utils.signature_check import crl_signature_valid, csr_signature_valid, verify_directly_issued_by
    ca = _certificate(large_exponent, ca=True)
    leaf = _certificate(KEY, large_exponent, ca.subject, cn='leaf')
    now = datetime.now(timezone.utc)
    crl = (x509.CertificateRevocationListBuilder().issuer_name(ca.subject).last_update(now)
           .next_update(now + timedelta(days=1)).sign(large_exponent, hashes.SHA256()))
    csr = _request(large_exponent)
    leaf.verify_directly_issued_by(ca)  # the library finds each of these signatures good
    assert csr.is_signature_valid and crl.is_signature_valid(ca.public_key())
    with pytest.raises(InvalidSignature, match='exponent'):
        verify_directly_issued_by(leaf, ca)
    with pytest.raises(UnsupportedIssuerKey, match='exponent'):
        verify_certificate_signature(leaf, ca.public_key())
    assert csr_signature_valid(csr) is False and crl_signature_valid(crl, ca.public_key()) is False


def _leaf_and_ca(key):
    ca = _certificate(key, ca=True, cn='Exponent CA')
    return _certificate(KEY, key, ca.subject, cn='leaf'), ca


def _crl(ca, key):
    now = datetime.now(timezone.utc)
    return (x509.CertificateRevocationListBuilder().issuer_name(ca.subject).last_update(now)
            .next_update(now + timedelta(days=1)).sign(key, hashes.SHA256()))


def _est(key):
    from api.est_protocol import _validate_est_csr
    return _validate_est_csr(_request(key))[0]


def _wstep(key):
    from services.wstep.wstep_service import _validate_csr
    return _validate_csr(_request(key)) is None


def _wstep_renewal(key):
    from services.wstep.wstep_service import _new_key_proof
    return _new_key_proof(_request(key), _certificate(KEY), None) is None


def _signed_csr(key):
    from services.trust_store import TrustStoreService
    try:
        return TrustStoreService.sign_csr(_request(key).public_bytes(serialization.Encoding.PEM),
                                          _certificate(KEY, ca=True), KEY)
    except ValueError:
        return False


def _decoded_csr(key):
    from api.v2.tools import csr_to_dict
    return csr_to_dict(_request(key))['is_signature_valid']


def _external_crl(key):
    from services.crl import CRLService
    ca = _certificate(key, ca=True)
    row = CA(refid=secrets.token_hex(8), descr='Exponent CA', crt=_b64(pem(ca)), subject=ca.subject.rfc4514_string())
    db.session.add(row)
    db.session.commit()
    try:
        return CRLService.install_external_crl(row.id, _crl(ca, key).public_bytes(serialization.Encoding.DER))
    except ValueError as refused:
        assert 'signature' in str(refused)
        return False


def _adcs_crl(key):
    from services.msca import connection, crl_sync
    ca = _certificate(key, ca=True)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(connection.MicrosoftCAConnectionMixin, '_get_client',
                      lambda _msca: SimpleNamespace(get_ca_cert=lambda encoding: pem(ca)))
        patch.setattr(connection.MicrosoftCAConnectionMixin, '_cleanup_client', lambda _client: None)
        try:
            crl_sync.MicrosoftCACRLSyncMixin._verify_crl(None, _crl(ca, key))
        except ValueError:
            return False
    return True


def _related(key):
    from utils.related_cert import verify_with
    return verify_with(key.public_key(), key.sign(b'signed', padding.PKCS1v15(), hashes.SHA256()), b'signed')


def _cms(key):
    """A SignedData as SCEP and WSTEP read them."""
    from services.scep.message_parser import verify_cms_signature
    content = pkcs7.PKCS7SignatureBuilder().set_data(b'content').add_signer(
        _certificate(key), key, hashes.SHA256()).sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    signed = cms.ContentInfo.load(content)['content']
    try:
        verify_cms_signature(signed, _certificate(key), signed['signer_infos'][0])
    except InvalidSignature:
        return False
    return True


def _attestation_link(key):
    from services.acme.devices.attestation import _is_issued_by
    return _is_issued_by(*_leaf_and_ca(key))


def _client_order(key):
    from services.acme.order_key import OrderKeyRefused, checked_external_csr
    try:
        text = _request(key, ['large.example.test']).public_bytes(serialization.Encoding.PEM).decode()
        return checked_external_csr(text, ['large.example.test'])
    except OrderKeyRefused:
        return False


def _ssh_signature(key):
    from utils import sshsig
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    fields = sshsig._pack(b'file', b'', b'sha512', hashlib.sha512(b'message').digest())
    signature = sshsig._pack(b'rsa-sha2-512', key.sign(sshsig.MAGIC + fields, padding.PKCS1v15(), hashes.SHA512()))
    blob = sshsig.MAGIC + b'\0\0\0\1' + sshsig._pack(sshsig.key_blob(public), b'file', b'', b'sha512', signature)
    try:
        sshsig.verify(_armour('SSH SIGNATURE', blob), b'message', 'file', public)
    except (sshsig.SignatureError, InvalidSignature):
        return False
    return True


def _scep_renewal(key):
    from services.scep.scep_service import SCEPService
    leaf, ca = _leaf_and_ca(key)
    service = SCEPService.__new__(SCEPService)
    service.ca_cert, service.ca_refid = ca, 'ca'
    refused = service._validate_renewal(leaf, _request(KEY))
    return refused is None or 'not issued by this CA' not in refused[1]


def _device_order(key):
    from services.acme.devices.attestation import public_key_sha256
    from services.acme.devices.issuance import csr_refusal
    order = SimpleNamespace(order_id='o', device_identifier='none', authorizations=[
        SimpleNamespace(attested_key_sha256=public_key_sha256(key.public_key()))])
    return 'signature is invalid' not in (csr_refusal(order, _request(key)) or '')


def _key_attached_to_a_ca(key):
    """The proof a token key gives that it is the one of a CA certificate."""
    from services.hsm import ca_key_attach, ca_key_loader, hsm_private_key
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(hsm_private_key, 'load_hsm_private_key', lambda _id: key)
        patch.setattr(ca_key_loader, 'bind_signature_scheme', lambda loaded, _scheme: loaded)
        try:
            ca_key_attach._prove(SimpleNamespace(signature_scheme=None), _certificate(key, ca=True),
                                 SimpleNamespace(id=1, label='k'))
        except ca_key_attach.AttachRefused:
            return False
    return True


READERS = {
    'EST': _est, 'WSTEP': _wstep, 'WSTEP renewal': _wstep_renewal, 'issued CSR': _signed_csr,
    'decoded CSR': _decoded_csr, 'uploaded CRL': _external_crl, 'AD CS CRL': _adcs_crl,
    'related certificate': _related, 'SCEP message': _cms, 'SCEP renewal': _scep_renewal,
    'device order': _device_order, 'HSM key of a CA': _key_attached_to_a_ca, 'device attestation': _attestation_link, 'ACME client order': _client_order,
    'SSH signature': _ssh_signature,
}


@pytest.mark.parametrize('reader', READERS)
def test_each_reader_of_a_signature_refuses_a_large_exponent(
        app, large_exponent, drop_new_cas_and_certificates, reader):
    """All are signed by the library with the key they name: only the exponent tells them apart."""
    with app.app_context():
        assert READERS[reader](rsa.generate_private_key(65537, 2048))
        assert not READERS[reader](large_exponent)


@pytest.mark.parametrize('large', [False, True])
def test_a_request_sent_to_ad_cs_has_an_ordinary_exponent(
        app, auth_client, monkeypatch, large_exponent, drop_new_cas_and_certificates, large):
    from models.msca import MicrosoftCA
    from services.msca import MicrosoftCAService
    monkeypatch.setattr(MicrosoftCAService, 'submit_csr', staticmethod(lambda *a, **k: pytest.fail('sent') if large else {}))
    csr = _request(large_exponent if large else KEY).public_bytes(serialization.Encoding.PEM).decode()
    row = _without_key(app, Certificate, csr=_b64(csr))
    with app.app_context():
        msca = MicrosoftCA(name=secrets.token_hex(6), server='adcs.example.test', auth_method='basic', enabled=True,
                           default_template='WebServer')
        db.session.add(msca)
        db.session.commit()
        ident = msca.id
    try:
        answer = auth_client.post(f'/api/v2/microsoft-cas/{ident}/sign/{row}', json={'template': 'WebServer'})
        said = answer.get_data(as_text=True)
        assert ('CSR signature is invalid' in said or 'exponent' in said) is large, said
    finally:
        with app.app_context():
            db.session.delete(db.session.get(MicrosoftCA, ident))
            db.session.commit()


@pytest.mark.parametrize('exponent', [3, 65537, (1 << 255) + 95])
def test_the_exponents_of_fips_186_5_still_verify(exponent):
    """Section 5.1 takes those below 2^256."""
    from utils.signature_check import csr_signature_valid, verify_directly_issued_by
    while True:
        try:
            n = rsa.generate_private_key(65537, 2048).private_numbers()
            d = pow(exponent, -1, (n.p - 1) * (n.q - 1))
            break
        except ValueError:
            continue
    key = rsa.RSAPrivateNumbers(n.p, n.q, d, d % (n.p - 1), d % (n.q - 1), n.iqmp,
                                rsa.RSAPublicNumbers(exponent, n.p * n.q)).private_key()
    cert = _certificate(key)
    verify_directly_issued_by(cert, cert)
    assert csr_signature_valid(_request(key))
    assert load_private_key_any(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption())).public_key() == key.public_key()


@pytest.mark.parametrize('path', ['/api/v2/csrs/import', '/api/v2/csrs/upload', ANALYZE])
def test_a_request_with_a_large_exponent_is_refused(auth_client, large_exponent, path):
    text = _request(large_exponent).public_bytes(serialization.Encoding.PEM).decode()
    if path == ANALYZE:
        answer = auth_client.post(path, json={'content': text}).get_json()['data']['validation']
        assert answer['is_valid'] is False and len(answer['errors']) == 1
    else:
        r = _file(auth_client, path, text) if path.endswith('import') else auth_client.post(
            path, json={'pem': text, 'name': 'large'})
        assert r.status_code == 400


def test_an_enrollment_refusal_names_the_exponent(app, large_exponent):
    from api.est_protocol import _validate_est_csr
    from services.wstep.wstep_service import _validate_csr
    with app.app_context():
        assert b'exponent' in _validate_est_csr(_request(large_exponent))[1].data
        assert 'exponent' in _validate_csr(_request(large_exponent))


def test_an_acme_account_key_with_a_large_exponent_is_refused(client, large_exponent):
    numbers = large_exponent.public_key().public_numbers()
    number = lambda n: base64.urlsafe_b64encode(n.to_bytes(256, 'big').lstrip(b'\0')).rstrip(b'=').decode()  # noqa: E731
    r = _post(client, '/acme/new-account', {'termsOfServiceAgreed': True}, large_exponent,
              jwk={'kty': 'RSA', 'n': number(numbers.n), 'e': number(numbers.e)})
    assert r.status_code == 400 and 'exponent' in r.get_json()['detail']


def test_an_identity_provider_key_with_a_large_exponent_is_refused(large_exponent):
    from services.oidc_id_token import OIDCValidationError, _verify_signature
    numbers = large_exponent.public_key().public_numbers()
    number = lambda n: base64.urlsafe_b64encode(n.to_bytes(256, 'big').lstrip(b'\0')).rstrip(b'=').decode()  # noqa: E731
    signature = large_exponent.sign(b'signed', padding.PKCS1v15(), hashes.SHA256())
    with pytest.raises(OIDCValidationError, match='exponent'):
        _verify_signature({'kty': 'RSA', 'n': number(numbers.n), 'e': number(numbers.e)}, 'RS256', b'signed', signature)


def _openssh(numbers):
    string = lambda data: len(data).to_bytes(4, 'big') + data  # noqa: E731
    number = lambda n: string(n.to_bytes(n.bit_length() // 8 + 1, 'big'))  # noqa: E731
    public, name = numbers.public_numbers, string(b'ssh-rsa')
    secret = b'samesame' + name + b''.join(map(number, (
        public.n, public.e, numbers.d, numbers.iqmp, numbers.p, numbers.q))) + string(b'')
    secret += bytes(range(1, 9))[:-len(secret) % 8]
    return _armour('OPENSSH PRIVATE KEY', b'openssh-key-v1\0' + string(b'none') * 2 + string(b'') + b'\0\0\0\1'
                   + string(name + number(public.e) + number(public.n)) + string(secret))


def test_an_ssh_ca_key_is_priced_and_its_exponent_read(auth_client, large_exponent, monkeypatch):
    def send(text):
        return auth_client.post('/api/v2/ssh/cas/import', json={
            'descr': secrets.token_hex(6), 'ca_type': 'user', 'private_key': text})
    refused = send(_openssh(large_exponent.private_numbers()))
    assert refused.status_code == 400 and 'exponent' in refused.get_json()['message']
    ordinary = _openssh(rsa.generate_private_key(65537, 2048).private_numbers())
    monkeypatch.setattr(key_cost, 'MAX_KEY_COST', 1)
    refused = send(ordinary)
    assert refused.status_code == 400 and refused.get_json()['message'] == key_cost.TOO_COSTLY
    monkeypatch.undo()
    made = send(ordinary)
    assert made.status_code == 201
    auth_client.delete(f"/api/v2/ssh/cas/{made.get_json()['data']['id']}")


def test_an_ssh_certificate_of_a_large_exponent_is_not_valid(large_exponent):
    from services.ssh_cert_service import SSHCertificateService
    ordinary = rsa.generate_private_key(65537, 2048)
    verdicts = []
    for ca in (ordinary, large_exponent):
        cert = (serialization.SSHCertificateBuilder().public_key(KEY.public_key()).serial(1)
                .type(serialization.SSHCertificateType.USER).key_id(b'id').valid_principals([b'root'])
                .valid_after(0).valid_before(4_000_000_000).sign(ca))
        cert.verify_cert_signature()
        verdicts.append(SSHCertificateService.decode_certificate(cert.public_bytes())['signature_valid'])
    assert verdicts == [True, False]


def test_an_ssh_certificate_to_verify_is_bounded_as_an_imported_one(auth_client):
    text = 'ssh-ed25519-cert-v01@openssh.com ' + 'A' * 32768
    answers = [auth_client.post(f'/api/v2/ssh/certificates/{route}', json={'certificate': text})
               for route in ('verify', 'import')]
    assert [(r.status_code, r.get_json()['message']) for r in answers] == [(400, 'Certificate data too large')] * 2


def test_the_public_keys_of_an_import_are_counted_by_what_they_cost(auth_client, monkeypatch):
    text = ''.join(pem(_certificate(rsa.generate_private_key(65537, 2048), cn=f'c{i}')) for i in range(3))
    monkeypatch.setattr(parser, 'MAX_VERIFICATION_COST', 2)
    r = auth_client.post(ANALYZE, json={'content': text})
    assert r.status_code == 413 and r.get_json()['message'] == parser.TOO_LARGE_PUBLIC_KEYS
    monkeypatch.setattr(parser, 'MAX_VERIFICATION_COST', 3)
    assert auth_client.post(ANALYZE, json={'content': text}).status_code == 200


# ---- Containers and bags of a PKCS#12 -----------------------------------------------------

def _data(content):
    return _seq(_oid('1.2.840.113549.1.7.1'), _tlv(0xa0, _tlv(0x04, content)))


def _pfx(*containers):
    return _seq(_integer(3), _data(_seq(*containers)))


SECRET = _seq(_oid('1.2.840.113549.1.12.10.1.5'), _tlv(0xa0, _seq(_oid('1.2.3'), _tlv(0xa0, NULL))))


def _nested(count):
    return _seq(_oid('1.2.840.113549.1.12.10.1.6'), _tlv(0xa0, _seq(SECRET * count)))


@pytest.mark.parametrize('build', [
    lambda n: _pfx(*[_data(_seq())] * n), lambda n: _pfx(_data(_seq(SECRET * (n - 1)))),
    lambda n: _pfx(_data(_seq(_nested(n - 2)))), lambda n: _pfx(*[_data(_seq(SECRET))] * (n // 2 + n % 2)),
], ids=['containers', 'bags', 'nested bags', 'both'])
def test_the_containers_and_bags_of_a_pkcs12_are_counted_before_it_is_read(auth_client, monkeypatch, build):
    monkeypatch.setattr(pkcs12_layers, 'MAX_PARTS', 10)
    read, real = [], pkcs12_layers.encrypted_layers
    monkeypatch.setattr(pkcs12_layers, 'encrypted_layers', lambda pfx: read.append(1) or real(pfx))
    assert auth_client.post(ANALYZE, json={'content': _armour('PKCS12', build(10))}).status_code != 413 and read
    read.clear()
    r = auth_client.post(ANALYZE, json={'content': _armour('PKCS12', build(11))})
    assert r.status_code == 413 and r.get_json()['message'] == pkcs12_layers.TOO_MANY_PARTS and not read


def _p12(key=KEY, cert=None, rounds=2048, old=False, mac=None):
    """A PKCS#12 of AES-256 under SHA-256, or of 3DES under SHA-1, with *mac* iterations of its MAC."""
    import hmac
    digest = hashes.SHA1() if old else hashes.SHA256()
    scheme = pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC if old else pkcs12.PBES.PBESv2SHA256AndAES256CBC
    der = pkcs12.serialize_key_and_certificates(
        b'n', key, cert or sign('p12.example.test', KEY), None, serialization.PrivateFormat.PKCS12.encryption_builder()
        .kdf_rounds(rounds).hmac_hash(digest).key_cert_algorithm(scheme).build(PASSWORD.encode()))
    pfx = asn1_pkcs12.Pfx.load(der)
    if mac:
        mac_data = pfx['mac_data']
        mac_data['iterations'] = mac
        derived = pkcs12_layers.pkcs12_kdf(pkcs12_layers._bmp(PASSWORD.encode()), mac_data['mac_salt'].native, mac, 3,
                                           digest.digest_size, digest.name)
        mac_data['mac']['digest'] = hmac.digest(derived, pfx['auth_safe']['content'].native, digest.name)
    return pfx.dump(force=True)


def test_the_bags_of_a_sealed_layer_count_too(auth_client, monkeypatch):
    content, chain = _p12(), [sign(f'chain{i}', KEY) for i in range(4)]
    many = pkcs12.serialize_key_and_certificates(b'n', KEY, sign('p12.example.test', KEY), chain,
                                                 serialization.BestAvailableEncryption(PASSWORD.encode()))
    monkeypatch.setattr(pkcs12_layers, 'MAX_PARTS', 6)
    monkeypatch.setattr(parser, 'MAX_REQUEST_PARTS', 100)
    answers = [auth_client.post(ANALYZE, json={'content': _armour('PKCS12', der), 'password': PASSWORD})
               for der in (content, many)]
    assert [r.status_code for r in answers] == [200, 413]
    assert answers[1].get_json()['message'] == pkcs12_layers.TOO_MANY_PARTS
    monkeypatch.setattr(pkcs12_layers, 'MAX_PARTS', 1000)
    monkeypatch.setattr(parser, 'MAX_REQUEST_PARTS', 7)
    r = auth_client.post(ANALYZE, json={'content': _armour('PKCS12', content) * 2, 'password': PASSWORD})
    assert r.status_code == 413 and 'in the PKCS#12 files' in r.get_json()['message']


# ---- ASN.1 read in Python ------------------------------------------------------------------

LONG = 200_000


@pytest.mark.parametrize('der', [
    b'\xbf' + b'\xff' * LONG + b'\x01\x00', b'\x06' + _tlv(0x06, b'\x2a' + b'\xff' * LONG + b'\x01')[1:],
    b'\x24\x80' + b'\x04\x01a' * 30_000 + b'\0\0',
], ids=['tag', 'object identifier', 'indefinite length'])
def test_an_asn1_header_out_of_proportion_is_refused(der):
    with pytest.raises(ValueError, match='ASN.1|asn1'):
        value = core.load(der)
        value.native


def test_ordinary_asn1_is_still_read():
    assert core.load(b'\x24\x80' + b'\x04\x01a' * 5000 + b'\0\0').native == b'a' * 5000
    assert core.load(_oid('1.3.6.1.4.1.311.21.8.16777215.4294967295.1')).native.endswith('4294967295.1')
    assert asn1_parser.parse(b'\x5f\x81\x80\x01\x00')[2] == 16385


def test_a_scep_envelope_names_a_bounded_number_of_recipients():
    from services.scep.message_parser import MAX_RECIPIENTS, decrypt_scep_envelope
    key = rsa.generate_private_key(65537, 2048)
    cert = _certificate(key)
    recipient = _seq(_integer(0), _seq(cert.issuer.public_bytes(), _integer(5)), _seq(_oid(RSA), NULL),
                     _tlv(0x04, b'k' * 256))

    def envelope(count):
        return _seq(_oid('1.2.840.113549.1.7.3'), _tlv(0xa0, _seq(
            _integer(0), _tlv(0x31, recipient * count),
            _seq(_oid('1.2.840.113549.1.7.1'), _seq(_oid('2.16.840.1.101.3.4.1.2'), _tlv(0x04, b'i' * 16)),
                 _tlv(0x80, b'x' * 16)))))
    assert cms.ContentInfo.load(envelope(2))['content']['recipient_infos'][1].name == 'ktri'
    with pytest.raises(ValueError, match='Too many recipients'):
        decrypt_scep_envelope(envelope(MAX_RECIPIENTS + 1), key, cert)
    with pytest.raises(ValueError) as refused:
        decrypt_scep_envelope(envelope(MAX_RECIPIENTS), key, cert)
    assert 'Too many recipients' not in str(refused.value)


# ---- Key derivations ------------------------------------------------------------------------

def test_a_pkcs12_of_twice_a_million_iterations_is_read(auth_client):
    """Each is derived here, then in the library: what is bounded is the time of both."""
    for der in (_p12(rounds=1_000_000, mac=2_000_000), _p12(rounds=1_000_000, old=True, mac=200_000)):
        r = auth_client.post(ANALYZE, json={'content': _armour('PKCS12', der), 'password': PASSWORD})
        assert [o['error'] for o in r.get_json()['data']['objects']] == [None, None]


def test_derivations_too_long_for_one_request_are_refused_before_they_run(auth_client, monkeypatch):
    der = _p12(old=True, rounds=1_000_000)
    pfx = asn1_pkcs12.Pfx.load(der)
    pfx['mac_data']['iterations'] = 1_500_000
    monkeypatch.setattr(pkcs12_layers, 'pkcs12_kdf', lambda *a: pytest.fail('derived'))
    r = auth_client.post(ANALYZE, json={'content': _armour('PKCS12', pfx.dump(force=True)), 'password': PASSWORD})
    [obj] = r.get_json()['data']['objects']
    assert obj['error'] == parser.TOO_LONG and '2 seconds' in parser.TOO_LONG


# ---- What the database already holds ----------------------------------------------------------

@pytest.mark.parametrize('path', [ANALYZE, EXECUTE])
def test_the_certificates_of_one_serial_are_each_hashed_once(
        app, auth_client, monkeypatch, drop_new_cas_and_certificates, path):
    issuer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'One issuer')])

    def same(tag):
        return [_certificate(KEY, None, issuer, serial=987_654_321, cn=f'{tag}{i}.example.test') for i in range(12)]
    for cert in same('stored'):
        with app.app_context():
            issued_by = db.session.get(CA, _without_key(app, CA, crt='')).refid
        _without_key(app, Certificate, crt=_b64(pem(cert)), serial_number=str(cert.serial_number),
                     caref=issued_by, issuer='CN=One issuer')
    hashed, real = [], validator._compute_cert_fingerprint
    monkeypatch.setattr(validator, '_compute_cert_fingerprint', lambda value: hashed.append(1) or real(value))
    r = auth_client.post(path, json={'content': ''.join(map(pem, same('sent')))})
    assert r.status_code == 200 and 12 < len(hashed) <= 3 * (12 + 12)  # not the 12 stored for each of the 12


def test_a_certificate_or_request_too_large_to_be_listed_is_refused(auth_client, drop_new_cas_and_certificates):
    names = [f'{i:05d}.{"n" * 50}.example.test' for i in range(2100)]
    cert = pem(_certificate(KEY, names=names))
    csr = _request(KEY, names).public_bytes(serialization.Encoding.PEM).decode()
    for path, text, status in (('/api/v2/certificates/import', cert, 400), ('/api/v2/truststore/import', cert, 400),
                               ('/api/v2/csrs/import', csr, 413)):
        r = _file(auth_client, path, text)
        assert r.status_code == status and '128 KB' in r.get_json()['message'], r.get_json()
    for text in (cert, csr):
        r = auth_client.post(EXECUTE, json={'content': text})
        assert r.status_code in (400, 413) and '128 KB' in r.get_json()['message'], r.get_json()
    for text in (pem(_certificate(KEY, names=names[:1500])),
                 _request(KEY, names[:1500]).public_bytes(serialization.Encoding.PEM).decode()):
        r = auth_client.post(EXECUTE, json={'content': text})
        assert r.status_code == 200 and r.get_json()['data']['imported_ids'], r.get_json()


def test_an_appliance_import_takes_a_bounded_number_of_items(auth_client, monkeypatch):
    from api.v2 import import_opnsense
    monkeypatch.setattr(import_opnsense, 'MAX_ITEMS', 2, raising=False)
    monkeypatch.setattr(import_opnsense, '_encoded_cert', lambda row: pytest.fail('read'))
    r = _opnsense([{'uuid': str(i), 'refid': str(i)} for i in range(3)], auth_client, monkeypatch)
    assert r.status_code == 413 and 'at most 2' in r.get_json()['message']

# ---- What is stored already ---------------------------------------------------------------------

def _stored_ca(app, key, cert, **fields):
    return _without_key(app, CA, crt=_b64(pem(cert)), subject=cert.subject.rfc4514_string(),
                        issuer=cert.issuer.rfc4514_string(), serial_number=str(cert.serial_number),
                        prv=_b64(key_pem(key)), **fields)


def _sealed_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.BestAvailableEncryption(PASSWORD.encode())).decode()


@pytest.fixture(scope='module')
def dsa_4096():
    return dsa.generate_private_key(4096)


@pytest.mark.parametrize('kind', ['exponent', 'DSA'])
def test_a_certificate_of_a_stored_ca_whose_key_verifies_nothing_is_known(
        app, large_exponent, dsa_4096, drop_new_cas_and_certificates, kind):
    """What it replaced or revoked is refused as such, never taken for an unknown certificate; a forged one is unknown."""
    from services.cert.issued_lookup import find_issued_rows
    key = large_exponent if kind == 'exponent' else dsa_4096
    root = _certificate(key, ca=True, cn=f'Known root {kind}')
    ca_id = _stored_ca(app, key, root)
    for signer, known in ((key, True), (KEY, False)):
        leaf = _certificate(KEY, signer, root.subject, cn=f'known-{kind}-{known}.example.test')
        with app.app_context():
            ca = db.session.get(CA, ca_id)
            db.session.add(Certificate(refid=secrets.token_hex(8), descr='known leaf', caref=ca.refid, crt=_b64(pem(leaf)),
                                       serial_number=str(leaf.serial_number), subject=leaf.subject.rfc4514_string(),
                                       issuer=leaf.issuer.rfc4514_string()))
            db.session.commit()
            assert bool(find_issued_rows(ca, leaf)) is known


@pytest.mark.parametrize('kind', ['exponent', 'DSA'])
def test_a_stored_ca_whose_key_verifies_nothing_is_still_read_and_exported(
        app, auth_client, large_exponent, dsa_4096, drop_new_cas_and_certificates, kind):
    """A limit on what arrives takes nothing away from what UCM already holds: the chain of its CA stays whole."""
    from services.mtls_enrollment import issuing_ca_for
    key = large_exponent if kind == 'exponent' else dsa_4096
    root = _certificate(key, ca=True, cn=f'Stored root {kind}')
    below = _certificate(KEY, key, root.subject, ca=True, cn=f'Stored CA {kind}')
    leaf = _certificate(KEY, KEY, below.subject, cn=f'stored-{kind}.example.test')
    root_id, ca_id = _stored_ca(app, key, root), _stored_ca(app, KEY, below)
    with app.app_context():
        rows = {i: db.session.get(CA, i) for i in (root_id, ca_id)}
        rows[ca_id].caref = rows[root_id].refid
        cert = Certificate(refid=secrets.token_hex(8), descr='stored leaf', caref=rows[ca_id].refid,
                           crt=_b64(pem(leaf)), prv=_b64(key_pem(KEY)), serial_number=str(leaf.serial_number),
                           subject=leaf.subject.rfc4514_string(), issuer=leaf.issuer.rfc4514_string())
        db.session.add(cert)
        db.session.commit()
        cert_id = cert.id
        assert rows[ca_id].issuing_ca() is rows[root_id]
        # A client certificate it revoked is still recognised as its own
        assert issuing_ca_for(below) is rows[root_id]
    assert auth_client.get(f'/api/v2/cas/{root_id}').status_code == 200
    listed = auth_client.get('/api/v2/cas?per_page=100').get_json()['data']
    assert {root_id, ca_id} <= {row['id'] for row in listed}
    whole = auth_client.get(f'/api/v2/certificates/{cert_id}/export?format=pem&include_chain=true&include_root=true&require_chain=true')
    assert whole.status_code == 200 and whole.data.count(b'BEGIN CERTIFICATE') == 3, whole.data
    for path in (f'/api/v2/cas/{root_id}', f'/api/v2/certificates/{cert_id}'):
        r = auth_client.post(f'{path}/export', json={'format': 'pkcs12', 'password': PASSWORD, 'include_chain': True,
                                                      **({} if 'cas' in path else {'include_root': True})})
        assert r.status_code == 200, r.data
        held, _, others = pkcs12.load_key_and_certificates(r.data, PASSWORD.encode())
        assert held is not None and len(others) == (0 if 'cas' in path else 2)


@pytest.mark.parametrize('mode', ['password_protected', 'file_exported'])
@pytest.mark.parametrize('kind', ['exponent', 'over the budget of an import'])
def test_an_offline_ca_comes_back_whatever_its_key(
        app, auth_client, monkeypatch, large_exponent, drop_new_cas_and_certificates, mode, kind):
    key = large_exponent if kind == 'exponent' else rsa.generate_private_key(65537, 2048)
    if kind != 'exponent':
        monkeypatch.setattr(key_cost, 'MAX_KEY_COST', 1)  # an RSA-2048 key costs 8, as RSA-16384 passes the real one
    row = _stored_ca(app, key, _certificate(key, ca=True, cn=f'Offline {kind}'), offline=True, offline_mode=mode)
    with app.app_context():
        db.session.get(CA, row).prv = _b64(_sealed_pem(key)) if mode == 'password_protected' else None
        db.session.commit()

    def bring_back(sealed):
        if mode == 'password_protected':
            return auth_client.post(f'/api/v2/cas/{row}/restore', json={'password': PASSWORD})
        return auth_client.post(f'/api/v2/cas/{row}/restore', content_type='multipart/form-data', data={
            'password': PASSWORD, 'key_file': (io.BytesIO(sealed.encode()), 'ca.key')})
    if mode == 'file_exported':
        assert bring_back(_sealed_pem(KEY)).status_code == 400  # still the key of the certificate
    r = bring_back(_sealed_pem(key))
    assert r.status_code == 200, r.data
    with app.app_context():
        ca = db.session.get(CA, row)
        assert not ca.offline and ca.prv


def test_an_offline_key_whose_numbers_disagree_does_not_come_back(app, auth_client, drop_new_cas_and_certificates):
    n = rsa.generate_private_key(65537, 2048).private_numbers()
    wrong = rsa.RSAPrivateNumbers(n.p, n.q, n.d, n.dmp1 - 2, n.dmq1, n.iqmp, n.public_numbers).private_key(
        unsafe_skip_rsa_key_validation=True)
    good = n.private_key()
    row = _stored_ca(app, good, _certificate(good, ca=True, cn='Offline, altered'), offline=True,
                     offline_mode='file_exported')
    r = auth_client.post(f'/api/v2/cas/{row}/restore', content_type='multipart/form-data', data={
        'password': PASSWORD, 'key_file': (io.BytesIO(_sealed_pem(wrong).encode()), 'ca.key')})
    assert r.status_code == 401, r.data
    with app.app_context():
        assert db.session.get(CA, row).offline


def test_the_uploaded_crl_of_a_backup_comes_back_whatever_the_key_of_its_ca(large_exponent, dsa_4096):
    from services.backup.restore.uploaded_crls import _signed_by
    for key in (large_exponent, dsa_4096):
        ca = _certificate(key, ca=True)
        assert _signed_by(_crl(ca, key), ca) and not _signed_by(_crl(ca, KEY), ca)


# ---- Text before a PEM --------------------------------------------------------------------------

BAG = ('Bag Attributes\n    friendlyName: appliance\n    localKeyID: 54 69 6D 65\n'
       'Key Attributes: <No Attributes>\n')


@pytest.mark.parametrize('before', [BAG, '# key of the appliance\n', '0 key of the appliance\n', '\ufeff'])
@pytest.mark.parametrize('sealed', [False, True], ids=['plain', 'sealed'])
def test_text_before_the_pem_of_a_key_is_skipped(before, sealed):
    key = rsa.generate_private_key(65537, 2048)
    text = before + (_sealed_pem(key) if sealed else key_pem(key))
    read = load_private_key_any(text, PASSWORD.encode() if sealed else None)
    assert read.private_numbers() == key.private_numbers()
    with pytest.raises(ValueError):
        load_private_key_any(before.encode() + b'no key here')


def test_a_der_that_holds_the_text_of_a_pem_is_read_as_der():
    """An attribute of a PKCS#8 may hold any text (RFC 5208): the key is the DER's own."""
    inner = KEY.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())
    [(_, start, end)] = key_cost._children(inner)
    name = _seq(_oid('1.2.840.113549.1.9.20'), _tlv(0x31, _tlv(0x0c, key_pem(new_key()).encode())))
    der = _seq(inner[start:end], _tlv(0xa0, name))
    assert load_private_key_any(der).private_numbers() == KEY.private_numbers()


@pytest.mark.parametrize('route', ['cas/{id}/restore', 'tools/match-keys', 'acme/client/accounts'])
def test_a_key_as_openssl_pkcs12_writes_it_is_taken(
        app, auth_client, monkeypatch, drop_new_cas_and_certificates, route):
    text = _sealed_pem(KEY) if route == 'cas/{id}/restore' else key_pem(KEY)
    r = ROUTES[route](app, auth_client, BAG + text, None, monkeypatch)
    assert r.status_code in (200, 201), r.data
    if route == 'acme/client/accounts':  # left here, it would be the default account of the next module
        account = r.get_json()['data']
        assert auth_client.delete(f"/api/v2/acme/client/accounts/{account['id']}").status_code in (200, 204)


# ---- Keys that verify signatures, family by family ------------------------------------------------

def test_a_dsa_key_above_fips_186_4_verifies_nothing(dsa_4096):
    from utils.cert_issuer import UnsupportedIssuerKey, certificate_signed_by
    from utils.signature_check import LARGE_DSA, RefusedKey, crl_signature_valid, csr_signature_valid
    from utils.signature_check import verify_directly_issued_by
    for key, refused in ((dsa.generate_private_key(3072), False), (dsa_4096, True)):
        leaf, ca = _leaf_and_ca(key)
        leaf.verify_directly_issued_by(ca)  # the library finds both good
        assert csr_signature_valid(_request(key)) is not refused
        assert crl_signature_valid(_crl(ca, key), ca.public_key()) is not refused
        if refused:
            with pytest.raises(RefusedKey, match=LARGE_DSA):
                verify_directly_issued_by(leaf, ca)
            with pytest.raises(UnsupportedIssuerKey, match=LARGE_DSA):
                certificate_signed_by(leaf, ca)
        else:
            verify_directly_issued_by(leaf, ca)
            assert certificate_signed_by(leaf, ca)


@pytest.mark.parametrize('order,refused', [(256, False), (264, True)])
def test_a_dsa_subgroup_above_fips_186_4_verifies_nothing(order, refused):
    """The library loads a public key with any subgroup; its size is the length of the exponents."""
    from utils.signature_check import key_refusal
    key = serialization.load_der_public_key(_seq(
        _seq(_oid('1.2.840.10040.4.1'), _seq(*(_integer(1 << (bits - 1) | 1) for bits in (2048, order, 2047)))),
        _tlv(0x03, b'\0' + _integer(5))))
    assert bool(key_refusal(key)) is refused


def test_every_public_key_costs_something():
    from utils.signature_check import verification_cost

    def cost(key):
        return verification_cost(SimpleNamespace(public_key=lambda: key))

    def unloadable():
        raise UnsupportedAlgorithm('SLH-DSA')
    assert min(cost(key.public_key()) for key in _keys()) > 0.1  # an RSA-1024 key with the exponent 3 is the least
    small = dsa.generate_private_key(1024).public_key()
    assert cost(small) < cost(dsa.generate_private_key(2048).public_key())
    assert cost(ec.generate_private_key(ec.BrainpoolP512R1()).public_key()) == 15
    # A family nobody priced is counted as the dearest key there is
    assert cost(x25519.X25519PrivateKey.generate().public_key()) == cost(object()) == 64
    assert verification_cost(SimpleNamespace(public_key=unloadable)) == 1


def test_five_thousand_certificates_of_the_usual_families_fit_in_one_import():
    from utils.signature_check import verification_cost
    for key in (rsa.generate_private_key(65537, 4096), ec.generate_private_key(ec.SECP521R1()),
                ed448.Ed448PrivateKey.generate()):
        assert parser.MAX_OBJECTS * verification_cost(SimpleNamespace(public_key=key.public_key)) \
            <= parser.MAX_VERIFICATION_COST


# ---- This line only -----------------------------------------------------------------------------

def test_the_stored_cas_are_read_once_for_every_ca_without_a_parent(
        auth_client, monkeypatch, drop_new_cas_and_certificates):
    from services.ca import parent_confirmation
    unknown, name = new_key(), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Kept elsewhere')])
    text = ''.join(pem(_certificate(new_key(), unknown, name, cn=f'Orphan {i}', ca=True)) for i in range(4))
    reads, real = [], parent_confirmation._read_by_name
    monkeypatch.setattr(parent_confirmation, '_read_by_name', lambda: reads.append(1) or real())
    r = auth_client.post(EXECUTE, json={'content': text})
    assert r.get_json()['data']['cas_imported'] == 4
    assert 0 < len(reads) <= 2  # the notices, then the work after the commit: not one for each CA
    reads.clear()
    assert auth_client.get('/api/v2/cas?per_page=100').status_code == 200 and len(reads) <= 1


def test_the_primes_of_a_new_appliance_ca_are_checked_once(auth_client, monkeypatch, drop_new_cas_and_certificates):
    checked, real = [], key_cost._check_primes
    monkeypatch.setattr(key_cost, '_check_primes', lambda key: (checked.append(key), real(key)))
    key = rsa.generate_private_key(65537, 2048)
    row = dict(_row(key_pem(key)), crt=_b64(pem(_certificate(key, ca=True, cn='Appliance RSA CA'))))
    for imported in (1, 0):
        r = _opnsense([row], auth_client, monkeypatch, 'ca')
        assert r.status_code == 200 and r.get_json()['data']['imported']['cas'] == imported and len(checked) == 1

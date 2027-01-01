"""No file, key or list a request carries holds the single web worker for long: what would cost
is counted and refused first, and nothing is loaded, derived, verified or searched twice."""
import base64
import datetime
import time

import pytest
from asn1crypto import algos
from asn1crypto import core as asn1_core
from asn1crypto import keys as asn1_keys
from asn1crypto import parser as asn1_parser
from asn1crypto import pkcs12 as asn1_pkcs12
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12
from sqlalchemy import event

from models import CA, db
from models.truststore import TrustedCertificate
from services import import_service
from services.import_service import KeyPasswordError, load_import_private_key
from services.smart_import import chain_builder, importer, parser, validator
from services.smart_import.chain_builder import ChainBuilder
from services.smart_import.matcher import KeyMatcher
from services.smart_import.parser import ObjectType, ParsedObject, SmartParser
from tests.test_acme_account_requests import _key, _path, _post, _proxy_account
from tests.test_pem_reading_is_linear import key_pem, new_key, pem
from utils import key_cost, pkcs12_layers
from utils.key_codec import MalformedKey, load_private_key_any
from utils.key_cost import READ, KeyBudget, RequestTooCostly

ANALYZE, EXECUTE = '/api/v2/import/analyze', '/api/v2/import/execute'
CONVERT, MATCH, DECODE = (f'/api/v2/tools/{name}' for name in ('convert', 'match-keys', 'decode-cert'))


def sign(cn, key, issuer=None, issuer_key=None, ca=False):
    """*key*'s certificate, signed by *issuer* (a certificate) or by itself."""
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    signer = issuer_key or key
    return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject if issuer else name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
            .sign(signer, hashes.SHA256()))


KEY = new_key()
CERT = sign('short.example.test', KEY)
PASSWORD = 'a-password'


@pytest.fixture(scope='module')
def rsa_key():
    return rsa.generate_private_key(65537, 2048)


@pytest.fixture
def primes(monkeypatch):
    """The RSA keys whose primes were checked."""
    checked, real = [], key_cost._check_primes
    monkeypatch.setattr(key_cost, '_check_primes', lambda key: (checked.append(key), real(key)))
    return checked


def _tlv(tag, body):
    size = len(body)
    if size < 128:
        return bytes([tag, size]) + body
    length = size.to_bytes((size.bit_length() + 7) // 8, 'big')
    return bytes([tag, 0x80 | len(length)]) + length + body


def _integer(value):
    return _tlv(0x02, value.to_bytes(value.bit_length() // 8 + 1, 'big'))


def _armour(label, der):
    return f'-----BEGIN {label}-----\n{base64.encodebytes(der).decode()}-----END {label}-----\n'


# ---- what a private key costs ----------------------------------------------------

def test_a_stored_key_is_checked_once_and_one_that_is_not_never(auth_client, primes, rsa_key):
    text = key_pem(rsa_key)
    for path, body in ((ANALYZE, {'content': text}), (CONVERT, {'pem': text}), (MATCH, {'private_key': text})):
        assert auth_client.post(path, json=body).status_code == 200
        assert primes == [], path
    assert auth_client.post(EXECUTE, json={'content': text}).status_code == 200
    assert len(primes) == 1


def test_the_keys_of_an_import_are_priced_together(auth_client, primes, rsa_key, monkeypatch):
    one = key_cost.rsa_cost(rsa_key)
    monkeypatch.setattr(key_cost, 'MAX_KEY_COST', 2 * one)
    for path in (ANALYZE, EXECUTE):
        assert auth_client.post(path, json={'content': key_pem(rsa_key) * 2}).status_code == 200
        primes.clear()
        r = auth_client.post(path, json={'content': key_pem(rsa_key) * 3})
        assert r.status_code == 413 and key_cost.TOO_COSTLY in r.get_json()['message']
        assert len(primes) <= 2
    # Nothing of it is stored: a conversion has no such limit
    r = auth_client.post(CONVERT, json={'pem': key_pem(rsa_key) * 3})
    assert r.get_json()['data']['contents']['private_keys'] == 3


def test_a_key_is_matched_without_being_loaded_again(rsa_key, monkeypatch):
    objects = SmartParser().parse(key_pem(rsa_key) + pem(sign('matched.example.test', rsa_key)))
    for name in ('load_pem_private_key', 'load_der_private_key'):
        monkeypatch.setattr(serialization, name, lambda *a, **k: pytest.fail('loaded again'))
    assert KeyMatcher().match_all(objects)['matched_pairs'] == [(0, 1)]


def test_the_limit_takes_the_keys_it_announces():
    def cost(bits):
        return 2 * key_cost._prime_cost(bits // 2)
    for bits, count in ((8192, 1), (4096, 16), (2048, 128)):
        assert count * cost(bits) <= key_cost.MAX_KEY_COST
    assert 2 * cost(8192) > key_cost.MAX_KEY_COST and cost(16384) > key_cost.MAX_KEY_COST
    # Priced on its primes, not on its modulus
    assert key_cost._prime_cost(8001) + key_cost._prime_cost(91) > key_cost.MAX_KEY_COST


def test_the_other_imports_refuse_a_key_too_costly(primes, rsa_key, monkeypatch):
    monkeypatch.setattr(key_cost, 'MAX_KEY_COST', 1.5 * key_cost.rsa_cost(rsa_key))
    assert load_import_private_key(key_pem(rsa_key)).key_size == 2048
    assert len(primes) == 1
    monkeypatch.setattr(key_cost, 'MAX_KEY_COST', 1)
    sealed = rsa_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.BestAvailableEncryption(PASSWORD.encode()))
    for text, password in ((key_pem(rsa_key), None), (sealed, PASSWORD)):
        with pytest.raises(KeyPasswordError, match='too large or too many'):
            load_import_private_key(text, password)
    assert len(primes) == 1


@pytest.mark.parametrize('algorithm', [serialization.NoEncryption(),
                                       serialization.BestAvailableEncryption(PASSWORD.encode())],
                         ids=['bare', 'sealed'])
def test_the_key_of_a_pkcs12_is_priced_before_the_library_loads_it(auth_client, rsa_key, monkeypatch, algorithm):
    data = pkcs12.serialize_key_and_certificates(b'n', rsa_key, sign('p12.example.test', rsa_key), None, algorithm)
    body = {'content': _armour('PKCS12', data), 'password': PASSWORD}
    if isinstance(algorithm, serialization.NoEncryption):
        body.pop('password')
    r = auth_client.post(ANALYZE, json=body)
    assert r.get_json()['data']['summary']['private_keys'] == 1
    loaded = []
    monkeypatch.setattr(parser, 'load_key_and_certificates', lambda *a: loaded.append(a))
    monkeypatch.setattr(key_cost, 'MAX_KEY_COST', 1)
    assert auth_client.post(ANALYZE, json=body).status_code == 413 and loaded == []
    if 'password' not in body:  # decode-cert takes none
        r = auth_client.post(DECODE, json={'pem': 'BASE64:' + base64.b64encode(data).decode()})
        assert r.status_code == 413 and loaded == []


def _rsa_der(p, q):
    e, phi = 65537, (p - 1) * (q - 1)
    d = pow(e, -1, phi)
    return asn1_keys.RSAPrivateKey({
        'version': 'two-prime', 'modulus': p * q, 'public_exponent': e, 'private_exponent': d, 'prime1': p,
        'prime2': q, 'exponent1': d % (p - 1), 'exponent2': d % (q - 1), 'coefficient': pow(q, -1, p)}).dump()


def test_a_key_that_is_stored_keeps_all_its_checks(rsa_key):
    n = rsa_key.private_numbers()
    good = _rsa_der(n.p, n.q)
    for use in (key_cost.STORED, key_cost.PREVIEWED, READ):
        assert load_private_key_any(good, None, KeyBudget(use)).key_size == 2048
    # p is not a prime but every number of the key agrees
    composite = _rsa_der(n.p * 3, n.q)
    with pytest.raises(ValueError):
        load_private_key_any(composite)
    # The library itself is told not to check it: a key only read costs nothing
    read = load_private_key_any(composite, None, KeyBudget(READ))
    assert key_cost.rsa_cost(read) == key_cost._prime_cost((n.p * 3).bit_length()) + key_cost._prime_cost(1024)
    fields = asn1_keys.RSAPrivateKey.load(good)
    fields['coefficient'] = fields['coefficient'].native + 2
    for use in (key_cost.STORED, READ):
        with pytest.raises(ValueError):
            load_private_key_any(fields.dump(), None, KeyBudget(use))


@pytest.mark.parametrize('oid', ['06072a8648ce380401', '06092a864886f70d010301'], ids=['DSA', 'DH'])
@pytest.mark.parametrize('wrap', [lambda der: der, lambda der: _armour('PRIVATE KEY', der)], ids=['DER', 'PEM'])
def test_the_prime_of_a_dsa_or_dh_key_is_priced_before_it_is_loaded(oid, wrap):
    prime = (1 << 40_000) - 1
    params = _tlv(0x30, _integer(prime) + _integer((1 << 256) - 1) + _integer(3))
    der = _tlv(0x30, _integer(0) + _tlv(0x30, bytes.fromhex(oid) + params) + _tlv(0x04, _integer((1 << 255) - 1)))
    with pytest.raises((RequestTooCostly, MalformedKey)):
        load_private_key_any(wrap(der))


def test_a_key_whose_encryption_cannot_be_inspected_is_refused():
    der = _tlv(0x30, _tlv(0x30, bytes.fromhex('06032a0304') + b'\x05\x00') + _tlv(0x04, b'x' * 16))
    with pytest.raises(MalformedKey, match='inspect'):
        load_private_key_any(der, PASSWORD.encode())


# ---- key derivations ---------------------------------------------------------------

def _sealed(iterations):
    der = KEY.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                            serialization.BestAvailableEncryption(PASSWORD.encode()))
    info = asn1_keys.EncryptedPrivateKeyInfo.load(der)
    info['encryption_algorithm']['parameters']['key_derivation_func']['parameters']['iteration_count'] = iterations
    return _armour('ENCRYPTED PRIVATE KEY', info.dump(force=True))


def test_the_iterations_of_a_request_are_bounded_over_all_its_keys(monkeypatch):
    ran = []
    monkeypatch.setattr(pkcs12_layers, '_pbkdf2',
                        lambda digest, size, salt, rounds, secret: ran.append(rounds) or b'k' * size)
    objects = SmartParser().parse(_sealed(2_000_000) * 10, PASSWORD)
    assert ran == [2_000_000] * 7 and .15 * sum(ran) <= parser.MAX_DERIVATION_COST
    assert [o.error for o in objects].count(parser.TOO_LONG) == 3


def _sealed_der(iterations, salt=b's' * 16):
    info = asn1_keys.EncryptedPrivateKeyInfo.load(base64.b64decode(''.join(_sealed(iterations).split('\n')[1:-2])))
    kdf = info['encryption_algorithm']['parameters']['key_derivation_func']['parameters']
    kdf['salt'] = algos.Pbkdf2Salt(name='specified', value=asn1_core.OctetString(salt))
    return info.dump(force=True)


@pytest.mark.parametrize('data', [
    (_sealed(20_000_000).replace('KEY-----\n', 'KEY-----\nNote: x\n', 1) + _sealed(1024)).encode(),
    _sealed_der(20_000_000, _sealed(1024).encode()),
    _sealed_der(20_000_000, b'-----BEGIN X-----'),
], ids=['two keys, a header line', 'a key in the salt', 'a header in the salt'])
@pytest.mark.parametrize('read', [
    lambda data: parser._load_key(data, PASSWORD, parser.Attempts()),
    lambda data: load_import_private_key(data, PASSWORD),
    lambda data: load_private_key_any(data, PASSWORD.encode()),
], ids=['import', 'key', 'any'])
def test_the_key_that_is_opened_is_the_one_counted(monkeypatch, data, read):
    """Whatever else the data holds: a cheaper key beside it, or inside it, does not pay for it."""
    monkeypatch.setattr(pkcs12_layers, '_pbkdf2', lambda digest, size, salt, rounds, secret:
                        pytest.fail('derived') if rounds > 2_000_000 else b'k' * size)
    with pytest.raises((RequestTooCostly, parser.PasswordNotTried, KeyPasswordError, ValueError, TypeError)):
        read(data)


def test_the_keys_opened_for_one_request_are_counted_together(monkeypatch):
    ran, budget = [], KeyBudget()
    monkeypatch.setattr(pkcs12_layers, '_pbkdf2', lambda digest, size, salt, rounds, secret: ran.append(1) or b'k' * size)
    for _ in range(7):
        with pytest.raises(ValueError, match='password'):
            load_private_key_any(_sealed(2_000_000), PASSWORD.encode(), budget)
    with pytest.raises(RequestTooCostly):
        load_private_key_any(_sealed(2_000_000), PASSWORD.encode(), budget)
    assert len(ran) == 7


def test_the_iterations_of_a_pkcs12_are_bounded_with_the_rest(monkeypatch):
    data = pkcs12.serialize_key_and_certificates(b'n', KEY, CERT, None,
                                                 serialization.BestAvailableEncryption(PASSWORD.encode()))
    pfx = asn1_pkcs12.Pfx.load(data)
    pfx['mac_data']['iterations'] = 2_000_000
    ran = []
    monkeypatch.setattr(pkcs12_layers, 'pkcs12_kdf', lambda *a: ran.append(a[2]) or b'k' * a[4])
    objects = SmartParser().parse(_armour('PKCS12', pfx.dump(force=True)) * 10, PASSWORD)
    assert ran == [2_000_000] * 2
    assert [o.error for o in objects] == [parser.TOO_LONG] * 8


def test_the_layers_and_keys_of_a_pkcs12_spend_iterations_too(monkeypatch):
    data = pkcs12.serialize_key_and_certificates(b'n', KEY, CERT, None,
                                                 serialization.BestAvailableEncryption(PASSWORD.encode()))
    monkeypatch.setattr(parser, 'MAX_DERIVATION_COST', 15_000)  # 20 000 iterations at .15 here, then in the library
    loaded, real = [], parser.load_key_and_certificates
    monkeypatch.setattr(parser, 'load_key_and_certificates', lambda *a: loaded.append(1) or real(*a))
    objects = SmartParser().parse(_armour('PKCS12', data) * 3, PASSWORD)
    assert loaded == [1] and [o.error for o in objects].count(parser.TOO_LONG) == 2


def test_the_sealed_keys_of_pkcs12_files_are_counted_before_they_are_priced(monkeypatch):
    sealed = asn1_keys.EncryptedPrivateKeyInfo.load(KEY.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(PASSWORD.encode()))).dump()
    bag = _tlv(0x30, bytes.fromhex('060b2a864886f70d010c0a0102') + _tlv(0xa0, sealed))

    def data(content):
        return _tlv(0x30, bytes.fromhex('06092a864886f70d010701') + _tlv(0xa0, _tlv(0x04, content)))
    pfx = _tlv(0x30, _integer(3) + data(_tlv(0x30, data(_tlv(0x30, bag * 600)))))
    costed, real = [], parser.kdf_refusal
    monkeypatch.setattr(parser, 'kdf_refusal', lambda der: costed.append(der) or real(der))
    costs = []
    for copies in (1, 2):
        costed.clear()
        objects = SmartParser().parse(_armour('PKCS12', pfx) * copies, PASSWORD)
        costs.append(len(costed))
    assert objects[-1].error == parser.NOT_TRIED and costs[0] == costs[1] == 600


# ---- DER full of small elements -------------------------------------------------------

FULL = _tlv(0x30, b'\x05\x00' * 1_500_000)


ATTRIBUTES = _tlv(0xa0, bytes.fromhex('300506012a3100') * 400_000)


@pytest.mark.parametrize('label,der', [
    ('PRIVATE KEY', _tlv(0x30, _integer(0) + _tlv(0x30, bytes.fromhex('0609608648016503040312')) + _tlv(0x04, FULL))),
    ('PRIVATE KEY', _tlv(0x30, _integer(0) + _tlv(0x30, bytes.fromhex('0609608648016503040312')) + _tlv(0x04, b'\x30\x00') + ATTRIBUTES)),
    ('ENCRYPTED PRIVATE KEY', _tlv(0x30, _tlv(0x30, bytes.fromhex('06092a864886f70d010503') + FULL) + _tlv(0x04, b'x' * 16))),
    ('ENCRYPTED PRIVATE KEY', _tlv(0x30, _tlv(0x30, bytes.fromhex('06092a864886f70d01050d') + FULL) + _tlv(0x04, b'x' * 16))),
], ids=['ML-DSA', 'ML-DSA attributes', 'PBES1', 'PBES2'])
def test_a_key_full_of_small_elements_is_not_decoded_whole(elements_read, label, der):
    """A million and a half elements, and seconds, when it is."""
    SmartParser().parse(_armour(label, der), PASSWORD)
    assert len(elements_read) < 1000


@pytest.fixture
def elements_read(monkeypatch):
    """One entry for each ASN.1 element asn1crypto reads."""
    seen = []
    for module in (asn1_core, asn1_parser):
        def spy(*args, _real=module._parse, **kwargs):
            seen.append(1)
            return _real(*args, **kwargs)
        monkeypatch.setattr(module, '_parse', spy)
    return seen


SHA1, PBMAC1 = bytes.fromhex('06052b0e03021a'), bytes.fromhex('06092a864886f70d01050e')


@pytest.mark.parametrize('certificate', [CERT, None], ids=['encrypted layer', 'key alone'])
@pytest.mark.parametrize('algorithm', [PBMAC1 + FULL, SHA1 + _tlv(0x04, b'x' * 5000), PBMAC1 + _tlv(0x04, b'x')],
                         ids=['small elements', 'large', 'unreadable'])
def test_a_mac_that_cannot_be_priced_is_refused(elements_read, monkeypatch, algorithm, certificate):
    """Of a file without an encrypted layer too, whose MAC only the library verifies."""
    pfx = asn1_pkcs12.Pfx.load(pkcs12.serialize_key_and_certificates(
        b'k', KEY, certificate, None, serialization.BestAvailableEncryption(PASSWORD.encode())))
    assert bool(pkcs12_layers.encrypted_layers(pfx)) is bool(certificate)
    pfx['mac_data']['mac']['digest_algorithm'] = algos.DigestAlgorithm.load(_tlv(0x30, algorithm))
    with pytest.raises(pkcs12_layers.LayerUnsupported):
        pkcs12_layers.mac_cost(pfx)
    with pytest.raises(pkcs12_layers.LayerUnsupported):
        pkcs12_layers._mac(pfx)
    monkeypatch.setattr(parser, 'load_key_and_certificates', lambda *_: pytest.fail('given to the library'))
    with pytest.raises(parser.PasswordNotTried):
        parser.open_pkcs12(pfx.dump(), PASSWORD)
    assert len(elements_read) < 2000


# ---- objects, sizes ---------------------------------------------------------------------

def test_the_certificates_inside_a_pkcs7_count_as_objects(auth_client, monkeypatch):
    certs = [sign(f'n{i}.example.test', KEY) for i in range(4)]
    text = pkcs7.serialize_certificates(certs, serialization.Encoding.PEM).decode()
    monkeypatch.setattr(parser, 'MAX_OBJECTS', 4)
    assert auth_client.post(ANALYZE, json={'content': text}).get_json()['data']['summary']['certificates'] == 4
    monkeypatch.setattr(parser, 'MAX_OBJECTS', 3)
    for path in (ANALYZE, EXECUTE):
        assert auth_client.post(path, json={'content': text}).status_code == 413


def test_the_blocks_of_a_file_are_counted_before_any_is_read(auth_client, monkeypatch):
    monkeypatch.setattr(parser, 'MAX_OBJECTS', 3)
    monkeypatch.setattr(parser.x509, 'load_pem_x509_certificate', lambda *_: pytest.fail('read'))
    r = auth_client.post(ANALYZE, json={'content': pem(CERT) * 4})
    assert r.status_code == 413 and parser.TOO_MANY_OBJECTS in r.get_json()['message']


@pytest.mark.parametrize('path,field', [(CONVERT, 'pem'), (CONVERT, 'chain'), (CONVERT, 'private_key'),
                                        (MATCH, 'certificate'), (MATCH, 'private_key'), (MATCH, 'csr')])
def test_the_tools_read_one_megabyte(auth_client, path, field):
    body = {'pem' if path == CONVERT else 'certificate': pem(CERT)}
    assert auth_client.post(path, json=body).status_code == 200
    body[field] = body.get(field, '') + '\n' + 'x' * 1024 * 1024
    r = auth_client.post(path, json=body)
    assert r.status_code == 413 and '1024 KB' in r.get_json()['message']


# ---- chains, issuers, duplicates ------------------------------------------------------------

class _Counted(ParsedObject):
    """A certificate that counts how often its serial number is read."""
    reads = 0

    def __getattribute__(self, name):
        if name == 'serial_number':
            _Counted.reads += 1
        return super().__getattribute__(name)


def _parsed(serial, subject, issuer, **fields):
    return _Counted(type=ObjectType.CERTIFICATE, serial_number=serial, subject=subject, issuer=issuer, **fields)


@pytest.mark.parametrize('same_serial', [False, True])
def test_the_certificates_of_one_name_are_not_all_read_for_each_chain(same_serial):
    cas = [_parsed('ca' if same_serial else f'ca{i}', 'CN=same', 'CN=same', is_ca=True) for i in range(300)]
    leaves = [_parsed('ca' if same_serial else f'l{i}', f'CN=l{i}', 'CN=same') for i in range(300)]
    _Counted.reads = 0
    assert len(ChainBuilder().build_chains(cas + leaves)) == 300
    assert _Counted.reads < 200 * 600  # each pair of the 300 x 300, over ten steps, would be 900 000


def test_the_issuer_kept_among_certificates_of_one_name_is_the_self_signed_ca():
    many = [_parsed(f'x{i}', 'CN=same', 'CN=up', is_ca=True) for i in range(50)]
    root = _parsed('root', 'CN=same', 'CN=same', is_ca=True, is_self_signed=True)
    [chain] = ChainBuilder().build_chains([*many, root, _parsed('leaf', 'CN=leaf', 'CN=same')])
    assert chain.root is root and chain.is_complete


def test_a_link_shared_by_several_chains_is_verified_once(monkeypatch):
    root_key, sub_key = new_key(), new_key()
    root = sign('root', root_key, ca=True)
    sub = sign('sub', sub_key, root, root_key, ca=True)
    leaves = [sign(f'l{i}', new_key(), sub, sub_key) for i in range(10)]
    verified, real = [], chain_builder.verify_certificate_signature
    monkeypatch.setattr(chain_builder, 'verify_certificate_signature',
                        lambda cert, key: (verified.append(cert), real(cert, key)))
    chains = ChainBuilder().build_chains(SmartParser().parse(''.join(map(pem, [root, sub, *leaves]))))
    assert len(verified) == 11
    assert all(c.is_valid and c.is_complete and not c.errors for c in chains) and len(chains) == 10


def test_a_bad_link_shared_by_several_chains_is_said_in_each():
    root_key, sub_key = new_key(), new_key()
    root, sub = sign('root', root_key, ca=True), sign('sub', sub_key, sign('root', root_key, ca=True), new_key(), ca=True)
    leaves = [sign(f'l{i}', new_key(), sub, sub_key) for i in range(3)]
    chains = ChainBuilder().build_chains(SmartParser().parse(''.join(map(pem, [root, sub, *leaves]))))
    assert [len(c.errors) for c in chains] == [1, 1, 1] and not any(c.is_valid for c in chains)


def test_chains_too_large_to_answer_are_refused(auth_client, monkeypatch):
    root_key = new_key()
    root = sign('root', root_key, ca=True)
    text = ''.join(map(pem, [root, *(sign(f'l{i}', new_key(), root, root_key) for i in range(5))]))
    objects = SmartParser().parse(text)
    size = sum(len(o.raw_pem) for o in objects) + 4 * len(objects[0].raw_pem)  # the root, in each of the five chains
    monkeypatch.setattr(chain_builder, 'MAX_CHAINS_SIZE', size)
    assert auth_client.post(ANALYZE, json={'content': text}).status_code == 200
    monkeypatch.setattr(chain_builder, 'MAX_CHAINS_SIZE', size - 1)
    assert auth_client.post(ANALYZE, json={'content': text}).status_code == 413


@pytest.fixture
def statements(app):
    seen = []

    def saw(_conn, _cursor, statement, *_):
        if 'FROM trusted_certificates' in statement or 'certificate_authorities.subject = ' in statement:
            seen.append(statement)
    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', saw)
        yield seen
        event.remove(db.engine, 'before_cursor_execute', saw)


def test_one_issuer_is_searched_once_whatever_the_certificates(auth_client, statements):
    absent, counts = new_key(), []
    issuer = sign('absent issuer', absent, ca=True)
    for size in (2, 40):
        text = ''.join(pem(sign(f'l{i}', KEY, issuer, absent)) for i in range(size))
        statements.clear()
        r = auth_client.post(ANALYZE, json={'content': text})
        assert sum('issuing CA not found' in w for w in r.get_json()['data']['validation']['warnings']) == size
        counts.append(len(statements))
    assert counts[0] == counts[1] > 0


@pytest.mark.parametrize('subject', ['CN=Short Root', None], ids=['named', 'not recorded'])
def test_only_a_trusted_certificate_of_the_issuer_name_is_verified(app, monkeypatch, subject):
    signer, verified = new_key(), []
    real = validator.verify_certificate_signature
    monkeypatch.setattr(validator, 'verify_certificate_signature',
                        lambda cert, key: (verified.append(cert), real(cert, key)))
    issuer = sign('Short Root', signer, ca=True)
    trusted = [sign(f'Short Root {i}', new_key(), ca=True) for i in range(5)] + [issuer]
    text = ''.join(pem(sign(f'l{i}', KEY, issuer, signer)) for i in range(3))
    with app.app_context():
        rows = [TrustedCertificate(name=f'zz short {i}', certificate_pem=pem(c), purpose='root_ca',
                                   subject=c.subject.rfc4514_string(), fingerprint_sha256=c.fingerprint(hashes.SHA256()).hex())
                for i, c in enumerate(trusted)]
        rows[-1].subject = subject
        db.session.add_all(rows)
        db.session.commit()
        try:
            objects = SmartParser().parse(text)
            chains = ChainBuilder().build_chains(objects)
            validator.ImportValidator().validate_all(objects, chains)
            assert [c.trust_anchor for c in chains] == ['zz short 5'] * 3 and len(verified) == 3
        finally:
            for row in rows:
                db.session.delete(row)
            db.session.commit()


def test_the_cas_of_one_name_an_import_verifies_are_bounded(app, auth_client, monkeypatch, drop_new_cas_and_certificates):
    keys = [new_key() for _ in range(4)]
    roots = [sign('Namesake CA', key, ca=True) for key in keys]
    cas = ''.join(map(pem, roots))
    text = ''.join(pem(sign(f'namesake{i}.example.test', KEY, roots[0], keys[0])) for i in range(3))
    monkeypatch.setattr(importer, 'MAX_NAMESAKES', 4 * 3 * importer.CA_WEIGHT - 1)
    assert auth_client.post(EXECUTE, json={'content': cas}).status_code == 413
    monkeypatch.setattr(importer, 'MAX_NAMESAKES', 4 * 3 * importer.CA_WEIGHT)
    assert auth_client.post(EXECUTE, json={'content': cas}).status_code == 200
    with app.app_context():
        assert CA.query.filter_by(subject='CN=Namesake CA').count() == 4
    # Stored CAs count as those of the file, the first of the name does not
    monkeypatch.setattr(importer, 'MAX_NAMESAKES', 3 * 3 - 1)
    assert auth_client.post(EXECUTE, json={'content': text}).status_code == 413
    monkeypatch.setattr(importer, 'MAX_NAMESAKES', 3 * 3)
    assert auth_client.post(EXECUTE, json={'content': text}).get_json()['data']['certificates_imported'] == 3


def test_the_number_of_new_cas_of_one_name_is_the_documented_one(auth_client, drop_new_cas_and_certificates):
    cas = [pem(sign('Documented CA', new_key(), ca=True)) for _ in range(12)]
    assert auth_client.post(EXECUTE, json={'content': ''.join(cas)}).status_code == 413
    r = auth_client.post(EXECUTE, json={'content': ''.join(cas[:11])})
    assert r.status_code == 200 and r.get_json()['data']['cas_imported'] == 11


def test_the_pending_requests_are_read_once_and_each_is_completed_once(app, auth_client, monkeypatch, drop_new_cas_and_certificates):
    """Two requests of one key: each certificate completes the newest one left."""
    csr = x509.CertificateSigningRequestBuilder().subject_name(CERT.subject).sign(KEY, hashes.SHA256())
    text = csr.public_bytes(serialization.Encoding.PEM).decode()
    other = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(KEY, hashes.SHA256())
    ids = auth_client.post(EXECUTE, json={'content': text + other.public_bytes(serialization.Encoding.PEM).decode()}
                           ).get_json()['data']['imported_ids']['csrs']
    reads, real = [], import_service.pending_csrs_by_key
    monkeypatch.setattr(import_service, 'pending_csrs_by_key', lambda: reads.append(1) or real())
    issuer = new_key()
    root = sign('outside', issuer, ca=True)
    certs = ''.join(pem(sign(f'pending{i}.example.test', KEY, root, issuer)) for i in range(3))
    done = auth_client.post(EXECUTE, json={'content': certs}).get_json()['data']['imported_ids']['certificates']
    assert len(ids) == 2 and done[:2] == sorted(ids, reverse=True) and len(set(done)) == 3 and reads == [1]


# ---- ACME orders ---------------------------------------------------------------------------------

@pytest.mark.parametrize('proxy', [False, True])
def test_an_acme_order_takes_a_bounded_number_of_names(client, monkeypatch, proxy):
    from api.acme import acme_api, acme_proxy_api
    if proxy:
        key, _jwk, kid = _proxy_account(client)
        path, module = '/acme/proxy/new-order', acme_proxy_api
    else:
        key, jwk = _key()
        kid = _post(client, '/acme/new-account', {'termsOfServiceAgreed': True}, key, jwk=jwk).headers['Location']
        path, module = '/acme/new-order', acme_api
    judged = []
    monkeypatch.setattr(module, 'validate_acme_identifier',
                        lambda i: judged.append(i) or (False, 'rejectedIdentifier', 'judged'))
    names = [{'type': 'dns', 'value': f'n{i}.example.com'} for i in range(251)]
    r = _post(client, path, {'identifiers': names}, key, kid=kid)
    assert r.status_code == 400 and 'at most 250' in r.get_json()['detail'] and judged == []
    _post(client, path, {'identifiers': names[:250]}, key, kid=kid)
    assert judged

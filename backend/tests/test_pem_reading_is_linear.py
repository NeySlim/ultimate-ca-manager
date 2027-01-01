"""A file of BEGIN lines nothing closes, or of blank lines after one, is read in one pass, and what is
read is what the expressions used until 2.254.13 read."""
import contextlib
import datetime
import io
import random
import re
import signal

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from services import import_service
from services.certificate_parser import decode_forwarded_pem
from services.import_service import ImportTooLarge, load_import_private_key, parse_certificate_file
from services.msca.inventory import MicrosoftCAInventoryMixin
from services.smart_import import parser
from services.smart_import.importer import SmartImporter
from services.smart_import.matcher import KeyMatcher
from services.smart_import.parser import SmartParser
from utils.key_codec import eddsa_key_name
from utils.pem_blocks import certificate_blocks, labelled_blocks, private_key_span

SIZE = 1_000_000


def new_key():
    return ec.generate_private_key(ec.SECP256R1())


def sign(name, key):
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    return x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key()).serial_number(
        x509.random_serial_number()).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30)).sign(
        key, hashes.SHA256())


def pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


KEY = new_key()
CERT = sign('linear.example.test', KEY)
OTHER = sign('other.example.test', new_key())
LABELS = ('CERTIFICATE', 'PRIVATE KEY', 'RSA PRIVATE KEY', 'EC PRIVATE KEY', 'ENCRYPTED PRIVATE KEY',
          'CERTIFICATE REQUEST', 'NEW CERTIFICATE REQUEST', 'PKCS7', 'PKCS12', 'DER CERTIFICATE', 'DER KEY')


class NotLinear(BaseException):
    """Past the readers that turn any Exception into an answer."""


@contextlib.contextmanager
def at_most(seconds=30):
    """Far above one pass (a second or so), far below a quadratic one (minutes)."""
    def late(*_):
        raise NotLinear
    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


@pytest.fixture
def no_limit(monkeypatch):
    """The expressions alone: a file of so many BEGIN lines is refused before them."""
    monkeypatch.setattr(parser, 'MAX_OBJECTS', SIZE)


def unclosed(label):
    line = f'-----BEGIN {label}-----\n'
    return line * (SIZE // len(line))


# ---------------------------------------------------------------- time

@pytest.mark.parametrize('label', ['CERTIFICATE', 'PRIVATE KEY', 'A B C PRIVATE KEY'])
def test_the_import_of_a_certificate(label):
    text = (pem(CERT) + unclosed(label)).encode()
    with at_most():
        assert parse_certificate_file(text, 'a.pem')[0] == CERT


@pytest.mark.parametrize('text', [
    unclosed('CERTIFICATE'), unclosed('PRIVATE KEY'), '-----BEGIN ' * (SIZE // 11),
    ''.join(f'-----BEGIN A{i}-----\n' for i in range(SIZE // 20)),
], ids=['certificates', 'keys', 'openings', 'as many labels'])
def test_the_readers_of_a_block(text, monkeypatch):
    from services.msca.admin_channel import MicrosoftCAAdminChannelMixin as channel
    monkeypatch.setattr(channel, '_config_arg', staticmethod(lambda msca: ''))
    monkeypatch.setattr(channel, '_run_ps', staticmethod(lambda msca, script: text))
    with at_most():
        assert eddsa_key_name(text) is None
        assert list(certificate_blocks(text)) == labelled_blocks(text.encode()) == []
        assert private_key_span(text.encode()) is None
        assert MicrosoftCAInventoryMixin._fetch_cert_pem(None, 1) is None
        decode_forwarded_pem(text)
        with pytest.raises(ValueError):
            load_import_private_key(text)


@pytest.mark.parametrize('text', [
    *(pytest.param(unclosed(label), id=f'unclosed {label}') for label in LABELS),
    *(pytest.param(f'-----BEGIN {label}-----' + '\n' * SIZE, id=f'blank lines {label}') for label in LABELS),
    *(pytest.param(f'-----BEGIN {label}-----' + ' \n' * (SIZE // 2), id=f'blanks {label}') for label in LABELS[:2]),
    pytest.param('-----BEGIN' + ' ' * SIZE, id='spaces after BEGIN'),
    pytest.param(pem(CERT).split('-----END')[0] + '-----END' + ' ' * SIZE, id='spaces after END')])
def test_the_smart_import(app, no_limit, text):
    with app.app_context(), at_most():
        assert SmartImporter().analyze(text).objects == []


def _certs_and_foreign_keys(count):
    objects = SmartParser().parse((pem(CERT) + key_pem(new_key())) * count)
    assert len(objects) == 2 * count
    return objects


def test_the_keys_of_a_file_are_matched_in_one_pass(no_limit):
    objects = _certs_and_foreign_keys(4000)
    with at_most():
        assert KeyMatcher().match_all(objects)['matched_pairs'] == []


def test_a_key_goes_to_the_first_certificate_then_request_of_its_own():
    csr = x509.CertificateSigningRequestBuilder().subject_name(CERT.subject).sign(KEY, hashes.SHA256())
    text = ''.join((pem(OTHER), key_pem(KEY), pem(CERT), pem(csr), pem(CERT), key_pem(KEY), key_pem(KEY), key_pem(KEY),
                    key_pem(new_key())))
    objects = SmartParser().parse(text)
    assert KeyMatcher().match_all(objects) == {
        'matched_pairs': [(1, 2), (5, 4)], 'csr_key_pairs': [(3, 6)], 'orphan_keys': [7, 8], 'certs_without_key': [0]}
    assert [(o.matched_cert_index, o.matched_key_index) for o in objects] == [
        (None, None), (2, None), (None, 1), (None, 6), (None, 5), (4, None), (3, None), (None, None), (None, None)]


@pytest.mark.parametrize('path, body', [
    ('/api/v2/tools/convert', lambda text: {'pem': text}),
    ('/api/v2/tools/match-keys', lambda text: {'private_key': text}),
    ('/api/v2/import/analyze', lambda text: {'content': text})])
def test_what_any_account_may_send(viewer_client, path, body):
    text = '-----BEGIN PRIVATE KEY-----' + '\n' * SIZE + unclosed('PRIVATE KEY')
    with at_most():
        assert viewer_client.post(path, json=body(text)).status_code in (200, 400, 413)


# ---------------------------------------------------------------- nothing read before is refused now

def _texts(parts, count=6000, most=9):
    rng = random.Random(254)
    return [''.join(rng.choices(parts, k=rng.randint(1, most))) for _ in range(count)]


PARTS = ('-----BEGIN CERTIFICATE-----', '-----END CERTIFICATE-----', '-----BEGIN PRIVATE KEY-----',
         '-----END PRIVATE KEY-----', '-----BEGIN EC PRIVATE KEY-----', '-----END EC PRIVATE KEY-----',
         '-----BEGIN ', '-----END ', 'PRIVATE KEY-----', 'CERTIFICATE', '-----', '-', '\n', '\r\n', ' ', 'QQ==', 'text')


def test_the_blocks_found_are_those_the_expressions_found():
    certificate = re.compile('-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----', re.S)
    key = re.compile(b'-----BEGIN.*?PRIVATE KEY-----.+?-----END.*?PRIVATE KEY-----', re.S)
    labelled = re.compile(rb'-----BEGIN ([A-Z0-9 ]+)-----(.*?)-----END \1-----', re.S)
    found = [0, 0, 0]
    for text in _texts(PARTS):
        data = text.encode()
        certificates, span = certificate.findall(text), key.search(data)
        assert list(certificate_blocks(text)) == certificates, text
        assert [block.decode() for block in certificate_blocks(data)] == certificates, text
        assert private_key_span(data) == (span.group(0) if span else None), text
        assert labelled_blocks(data) == labelled.findall(data), text
        for i, hit in enumerate((certificates, span, labelled.findall(data))):
            found[i] += bool(hit)
    assert min(found) > 100, found


def test_the_smart_import_finds_the_blocks_it_found():
    patterns = [SmartParser.PEM_CERT_PATTERN, *SmartParser.PEM_KEY_PATTERNS, *SmartParser.PEM_CSR_PATTERNS,
                SmartParser.PEM_PKCS7_PATTERN]
    for pattern in patterns:
        former = re.compile(pattern.pattern.replace(r'-----[^\S\n]*\n', r'-----\s*\n'), re.M)
        assert former.pattern != pattern.pattern
        label = re.sub(r'\(\?:.*?\)\?|\\s\+', ' ', pattern.pattern.split('-----')[1]).split(' ', 1)[1].strip()
        parts = (*[f'-----BEGIN {label}-----', f'-----END {label}-----', '\n'] * 4, '\r\n', ' ', '\t', '\x0b', '\u2028',
                 'QQ==', '-', 'text')
        found = 0
        for text in _texts(parts, 3000):
            blocks = [m.group(0) for m in former.finditer(text)]
            assert [m.group(0) for m in pattern.finditer(text)] == blocks, (label, text)
            found += bool(blocks)
        assert found > 50, label


SEALED = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                           serialization.BestAvailableEncryption(b'secret')).decode()
TRADITIONAL = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption()).decode()


@pytest.mark.parametrize('private', [key_pem(KEY), TRADITIONAL, SEALED], ids=['pkcs8', 'traditional', 'encrypted'])
@pytest.mark.parametrize('text', [
    '{cert}{key}', '{key}{cert}', '{key}{cert}{other}', 'Bag Attributes\n  name: x\n{cert}\nKey Attributes\n{key}\nend',
    '-----BEGIN EC PARAMETERS-----\nBggqhkjOPQMBBw==\n-----END EC PARAMETERS-----\n{key}{cert}',
    '\n\n {cert}\n\n{key}-----BEGIN CERTIFICATE-----\ncut'])
@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_the_files_an_import_reads(text, private, newline):
    data = text.format(cert=pem(CERT), key=private, other=pem(OTHER)).replace('\n', newline).encode()
    cert, key, form = parse_certificate_file(data, 'a.pem', 'secret')
    assert cert == CERT and form == 'pem' and key.public_key() == KEY.public_key()


# ---------------------------------------------------------------- size

@pytest.mark.parametrize('path', ['/api/v2/certificates/import', '/api/v2/cas/import'])
def test_a_file_past_the_size_of_the_smart_import_is_refused(auth_client, path):
    from api.v2.smart_import import MAX_IMPORT_CONTENT_BYTES as most
    assert import_service.MAX_IMPORT_BYTES == most
    data = pem(CERT).encode()
    padded = data + b'\n' * (most - len(data))
    assert parse_certificate_file(padded, 'a.pem')[0] == CERT
    with pytest.raises(ImportTooLarge):
        parse_certificate_file(padded + b'\n', 'a.pem')
    r = auth_client.post(path, data={'file': (io.BytesIO(padded + b'\n'), 'a.pem')}, content_type='multipart/form-data')
    assert r.status_code == 400 and 'at most 5 MB' in r.get_json()['message']

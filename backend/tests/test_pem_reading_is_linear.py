"""A file of BEGIN lines nothing closes, or of blank lines after one, is read in one pass (it used to hold
the process for minutes), and an import stops at what one file may hold."""
import contextlib
import signal

import pytest

from services import import_bundle
from services.certificate_parser import decode_forwarded_pem
from services.import_bundle import SeveralCertificates, read_bundle
from services.import_service import parse_certificate_file
from services.smart_import import parser
from utils.certificate_readability import UnreadableCertificate
from utils.key_codec import eddsa_key_name
from utils.pem_blocks import is_certificate, is_private_key, pem_blocks
from tests.chain_pki_support import key_pem, new_key, pem, sign

SIZE = 1_000_000


@contextlib.contextmanager
def at_most(seconds=20):
    """Far above one pass (well under a second), far below a quadratic one (minutes)."""
    def late(*_):
        raise AssertionError('the reading is not linear')
    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _unclosed(label):
    line = f'-----BEGIN {label}-----\n'
    return line * (SIZE // len(line))


LABELS = ('CERTIFICATE', 'PRIVATE KEY', 'RSA PRIVATE KEY', 'EC PRIVATE KEY', 'ENCRYPTED PRIVATE KEY',
          'CERTIFICATE REQUEST', 'NEW CERTIFICATE REQUEST', 'PKCS7', 'PKCS12', 'DER KEY')
KEY = new_key()
CERT = sign('linear.example.test', KEY)


@pytest.mark.parametrize('label', ['CERTIFICATE', 'PRIVATE KEY', 'A B C PRIVATE KEY'])
def test_the_import_of_a_certificate(label):
    text = (pem(CERT) + _unclosed(label)).encode()
    with at_most():
        assert read_bundle(text, 'a.pem').cert == CERT
        assert parse_certificate_file(text, 'a.pem')[0] == CERT


@pytest.mark.parametrize('text', [_unclosed('CERTIFICATE'), '-----BEGIN ' * (SIZE // 11)],
                         ids=['unclosed blocks', 'nested openings'])
def test_the_readers_of_a_block(text):
    with at_most():
        assert eddsa_key_name(text) is None
        assert list(pem_blocks(text.encode())) == []
        decode_forwarded_pem(text)


@pytest.mark.parametrize('text', [
    *(pytest.param(_unclosed(label), id=f'unclosed {label}') for label in LABELS),
    *(pytest.param(f'-----BEGIN {label}-----' + '\n' * SIZE, id=f'blank lines {label}') for label in LABELS),
    *(pytest.param(f'-----BEGIN {label}-----' + ' \n' * (SIZE // 2), id=f'blanks {label}') for label in LABELS[:2]),
    pytest.param('-----BEGIN' + ' ' * SIZE, id='spaces after BEGIN'),
    pytest.param(pem(CERT).split('-----END')[0] + '-----END' + ' ' * SIZE, id='spaces after END')])
def test_the_smart_import(text):
    with at_most():
        parser.too_many_objects([text])
        assert parser.SmartParser().parse(text) == []


def test_blank_lines_before_the_content_are_still_read():
    cert = pem(CERT).replace('CERTIFICATE-----\n', 'CERTIFICATE----- \n \n\n', 1)
    key = key_pem(KEY).replace('KEY-----\n', 'KEY-----\r\n\r\n', 1)
    found = parser.SmartParser().parse(cert + key)
    assert [o.type.value for o in found] == ['certificate', 'private_key'] and not any(o.error for o in found)


def _junk(label, count):
    return ''.join(f'-----BEGIN {label}-----\nbm90{i:08d}\n-----END {label}-----\n' for i in range(count)).encode()


@pytest.mark.parametrize('label, most, reader', [
    ('CERTIFICATE', import_bundle.MAX_CERTIFICATES, 'load_certificate'),
    ('PRIVATE KEY', import_bundle.MAX_KEYS, None)])
def test_an_import_stops_reading_past_what_a_file_may_hold(monkeypatch, label, most, reader):
    read = []
    if reader:
        load = import_bundle.load_certificate
        monkeypatch.setattr(import_bundle, reader, lambda block: read.append(block) or load(block))
    with pytest.raises(SeveralCertificates, match=f'more than {most}'):
        read_bundle(pem(CERT).encode() + _junk(label, 3000), 'a.pem')
    assert len(read) <= most + 1


def test_a_ca_import_reads_the_first_certificate_only(monkeypatch):
    read, load = [], import_bundle.load_certificate
    monkeypatch.setattr(import_bundle, 'load_certificate', lambda block: read.append(block) or load(block))
    assert parse_certificate_file(pem(CERT).encode() + _junk('CERTIFICATE', 3000), 'a.pem')[0] == CERT
    assert len(read) == 1


@pytest.mark.parametrize('read', [read_bundle, parse_certificate_file])
def test_a_file_past_the_size_of_the_smart_import_is_refused(read):
    from api.v2.smart_import import MAX_IMPORT_CONTENT_BYTES
    assert MAX_IMPORT_CONTENT_BYTES == import_bundle.MAX_BYTES
    with pytest.raises(UnreadableCertificate, match='at most 5 MB'):
        read(pem(CERT).encode() + b'\n' * MAX_IMPORT_CONTENT_BYTES, 'a.pem')


def test_the_blocks_of_a_text():
    text = (f'junk\n{pem(CERT)}-----BEGIN CERTIFICATE-----\ncut\n{key_pem(KEY)}'
            '-----BEGIN ML-DSA-65 PRIVATE KEY-----\nQQ==\n-----END ML-DSA-65 PRIVATE KEY-----\n'
            '-----BEGIN CERTIFICATE-----\nopen').encode()
    certs = list(pem_blocks(text, is_certificate))
    assert certs[0].text == pem(CERT).strip().encode() and certs[0].closed
    assert len(certs) == 2 and not certs[1].closed
    assert [b.label for b in pem_blocks(text, is_private_key)] == [b'PRIVATE KEY', b'ML-DSA-65 PRIVATE KEY']

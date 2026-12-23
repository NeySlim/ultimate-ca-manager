"""The ``apple`` attestation statement (draft-ietf-acme-device-attest §5): what is verified before a
device is believed, and what a hostile client gets instead of a 500."""
import hashlib

import cbor2
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from services.acme.devices import attestation
from services.acme.devices.attestation import AttestationRefused, verify_attestation
from services.acme.devices.identifier import (
    identifier_of, loggable, order_problem, permanent_identifier_name,
)
from tests.acme_device_support import DAY, Authority, att_obj, b64u, certificate, trusted
from utils.spki_digest import public_key_sha256

TOKEN = 'evaGxfADs6pSRb2LAv9IZf17Dt3juxGJ-PCt92wr-oA'
SERIAL, UDID = 'C02DEVICE01', '00008110-000A1B2C3D4E801E'


@pytest.fixture(scope='module')
def authority():
    with trusted(Authority()) as made:
        yield made


@pytest.fixture(scope='module')
def key():
    return ec.generate_private_key(ec.SECP384R1())


def _refused(statement, match, identifier=SERIAL, token=TOKEN):
    with pytest.raises(AttestationRefused, match=match) as refused:
        verify_attestation(statement, token=token, identifier=identifier)
    return str(refused.value)


def test_the_embedded_root_is_apples():
    root = attestation.trust_anchor()
    assert root.fingerprint(hashes.SHA256()).hex(':').upper() == (
        'CC:F5:9E:F8:FC:B3:01:7D:97:F8:B5:FA:6F:A9:0E:7A:3F:92:83:F7:6B:55:AC:6C:F6:ED:A8:B8:B9:49:F0:5B')
    assert root.subject.rfc4514_string() == 'C=US,O=Apple Inc.,CN=Apple Enterprise Attestation Root CA'


@pytest.mark.parametrize('identifier', [SERIAL, UDID])
def test_the_attested_key_is_returned_for_the_serial_number_or_the_udid(authority, key, identifier):
    found = verify_attestation(authority.statement(key, TOKEN), token=TOKEN, identifier=identifier)
    assert (found.spki_sha256, found.format) == (public_key_sha256(key.public_key()), 'apple')


def test_unknown_fields_are_ignored(authority, key):
    x5c = authority.x5c(authority.leaf(key, TOKEN))
    assert verify_attestation(att_obj(x5c, authData=b'x', other=[1]), token=TOKEN, identifier=SERIAL)


def test_a_chain_to_another_root_is_refused(authority, key):
    _refused(Authority().statement(key, TOKEN), 'does not chain to the Apple')


def test_apples_own_root_is_the_only_anchor(key):
    """Without the injection, the test authority is a stranger, its root sent along or not."""
    stranger = Authority()
    x5c = stranger.x5c(stranger.leaf(key, TOKEN))
    _refused(att_obj([*x5c, stranger.root.public_bytes(serialization.Encoding.DER)]), 'does not chain to the Apple')


def test_a_chain_without_its_intermediate_is_refused(authority, key):
    _refused(att_obj(authority.x5c(authority.leaf(key, TOKEN))[:1]), 'does not chain')


@pytest.mark.parametrize('dates', [{'start': -3 * DAY, 'end': -DAY}, {'start': DAY, 'end': 2 * DAY}])
def test_a_leaf_outside_its_validity_is_refused(authority, key, dates):
    _refused(authority.statement(key, TOKEN, **dates), 'expired or not yet valid')


@pytest.mark.parametrize('intermediate, match', [
    ({'start': -3 * DAY, 'end': -DAY}, 'expired or not yet valid'),
    ({'ca': False, 'path_length': None}, 'may not issue'),
    ({'ca': None}, 'may not issue'),
    ({'key_cert_sign': False}, 'may not issue'),
])
def test_an_intermediate_that_may_not_issue_is_refused(key, intermediate, match):
    with trusted(Authority(**intermediate)) as made:
        _refused(made.statement(key, TOKEN), match)


def test_a_path_longer_than_an_issuer_allows_is_refused(authority, key):
    """An intermediate with pathLen 0 cannot sign another CA."""
    rogue = ec.generate_private_key(ec.SECP384R1())
    second = certificate('Rogue', rogue, 'Test Attestation Sub CA', authority.sub_key, ca=True)
    leaf = certificate('leaf', key, 'Rogue', rogue)
    _refused(att_obj([c.public_bytes(serialization.Encoding.DER) for c in (leaf, second, authority.sub)]),
             'may not issue')


def test_a_ca_certificate_is_not_an_attestation(authority):
    x5c = [authority.sub.public_bytes(serialization.Encoding.DER)]
    _refused(att_obj(x5c), 'is a CA certificate')


def test_an_unknown_critical_extension_is_refused(authority, key):
    odd = x509.UnrecognizedExtension(x509.ObjectIdentifier('1.3.6.1.4.1.99999.1'), b'\x05\x00')
    _refused(authority.statement(key, TOKEN, extra=[(odd, True)]), 'unknown critical extension')
    assert verify_attestation(authority.statement(key, TOKEN, extra=[(odd, False)]), token=TOKEN, identifier=SERIAL)


def test_the_token_of_another_challenge_is_refused(authority, key):
    _refused(authority.statement(key, 'another-token'), 'not the one of this challenge')


@pytest.mark.parametrize('freshness', [False, b''])
def test_an_attestation_without_freshness_code_is_refused(authority, key, freshness):
    _refused(authority.statement(key, TOKEN, freshness=freshness), 'no freshness code')


def test_the_freshness_code_is_the_raw_digest(authority, key):
    der = b'\x04\x20' + hashlib.sha256(TOKEN.encode()).digest()
    _refused(authority.statement(key, TOKEN, freshness=der), 'not the one of this challenge')


@pytest.mark.parametrize('identifier', ['C02OTHER999', 'c02device01', SERIAL + ' ', '18.2'])
def test_another_device_is_refused_without_naming_the_attested_one(authority, key, identifier):
    text = _refused(authority.statement(key, TOKEN), 'not for the device this order names', identifier=identifier)
    assert SERIAL not in text and UDID not in text


@pytest.mark.parametrize('blank', [None, b''])
def test_an_attestation_without_any_identifier_is_refused(authority, key, blank):
    _refused(authority.statement(key, TOKEN, serial=blank, udid=blank), 'neither serial number nor UDID')
    # A blank value never equals an order's identifier
    _refused(authority.statement(key, TOKEN, serial=blank), 'not for the device')


@pytest.mark.parametrize('value, match', [
    (None, 'sent no attestation'), ('', 'sent no attestation'), (5, 'must be a base64url string'),
    ('a+/=', 'not base64url'), (b64u(cbor2.dumps({'fmt': 'none', 'attStmt': {}})), 'sent no attestation'),
    (b64u(cbor2.dumps({'fmt': 'tpm', 'attStmt': {}})), 'only apple is'), (b64u(cbor2.dumps({})), 'only apple is'),
    (b64u(cbor2.dumps([1])), 'not a CBOR map'), (b64u(b'\xff'), 'not a CBOR map'),
    (b64u(cbor2.dumps({'fmt': 'apple'})), 'no certificate chain'),
    (b64u(cbor2.dumps({'fmt': 'apple', 'attStmt': []})), 'no certificate chain'),
    (att_obj([]), 'no certificate chain'), (att_obj('x'), 'no certificate chain'),
    (att_obj([b'junk']), 'malformed'), (att_obj(['text']), 'malformed'), (att_obj([b'x'] * 7), 'too long'),
])
def test_a_malformed_statement_is_refused(authority, value, match):
    _refused(value, match)


@pytest.mark.parametrize('raw', [
    b'\x81' * 5000, b'\x5b\x7f' + b'\xff' * 7, b'\x9b\x7f' + b'\xff' * 7, b'\xa1', b'\xa2\x01\x01\x01\x01',
    b'\xd8\x23\x63(a)', b'\xc4\x82\x1a\x7f\xff\xff\xff\x01', b'\xd8\x1c\x81\xd8\x1d\x00', b'\xa1\x61\xff\x01',
])
def test_hostile_cbor_is_refused(raw):
    _refused(b64u(raw), 'not valid CBOR')


def test_the_size_is_bounded_before_decoding(monkeypatch):
    def never(*_a, **_k):
        raise AssertionError('decoded')
    monkeypatch.setattr(attestation.cbor2, 'loads', never)
    _refused('A' * (attestation.MAX_ATTESTATION_B64_CHARS + 1), 'too large')


# --- the identifier of an order (draft §3.1) ---------------------------------------------------

def _one(value, kind='permanent-identifier'):
    return [{'type': kind, 'value': value}]


@pytest.mark.parametrize('value', [SERIAL, UDID, 'a b', 'é', '\x01'])
def test_an_identifier_the_abnf_allows(value):
    assert order_problem(_one(value)) is None


@pytest.mark.parametrize('identifiers, kind', [
    (_one(''), 'malformed'), (_one('/1.2.3'), 'malformed'), (_one('A/'), 'malformed'), (_one('A/3.1'), 'malformed'),
    (_one('A/1.40'), 'malformed'), (_one('A/1.2.03'), 'malformed'), (_one('A/1.2/1.2'), 'malformed'),
    (_one('A/1.2.3\n'), 'malformed'), (_one('\ud800'), 'malformed'), (_one(5), 'malformed'), (_one(None), 'malformed'),
    (_one('A') + _one('B'), 'malformed'), ([], 'malformed'), ({}, 'malformed'), (['A'], 'malformed'),
    (_one('A/1.2.3.4'), 'rejectedIdentifier'), (_one('A/2.999.0'), 'rejectedIdentifier'),
    (_one('A' * 256), 'rejectedIdentifier'),
    (_one('example.com', 'dns'), 'unsupportedIdentifier'), (_one('192.0.2.1', 'ip'), 'unsupportedIdentifier'),
    (_one('A/1.2.3.4', 'hardware-module'), 'unsupportedIdentifier'),
])
def test_an_identifier_that_is_refused(identifiers, kind):
    assert order_problem(identifiers)[0] == kind


def test_the_san_form_is_rfc_4043():
    name = permanent_identifier_name('AB')
    assert name.type_id.dotted_string == '1.3.6.1.5.5.7.8.3'
    assert name.value == b'\x30\x04\x0c\x02AB'
    assert identifier_of(name) == 'AB'
    oid = x509.ObjectIdentifier('1.3.6.1.5.5.7.8.3')
    with_assigner = b'\x30\x09\x0c\x02AB\x06\x03\x2a\x03\x04'
    assert identifier_of(x509.OtherName(oid, with_assigner)) is None
    assert identifier_of(x509.OtherName(oid, b'\x30\x04\x0c\x02AB\x00')) is None
    assert identifier_of(x509.OtherName(x509.ObjectIdentifier('1.2.3'), b'\x30\x04\x0c\x02AB')) is None


def test_a_refused_value_is_escaped_and_cut_in_the_logs():
    assert loggable('a\r\nb\u202e') == '"a\\r\\nb\\u202e"'
    assert len(loggable('x' * 5000)) < 80

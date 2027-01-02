"""The Authenticode engine: the octets Windows accepted, what it refuses to sign, and when it refuses.

`fixtures/code_signing_windows.json` holds signatures of this engine that `signtool verify /pa` and
`Get-AuthenticodeSignature` accepted on Windows 11, over real EXE, DLL and MSI files.
"""
import base64
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from asn1crypto import cms, core, tsp, x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.serialization import Encoding, load_pem_private_key
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, Certificate, SystemConfig, db
from services.code_signing import (
    CertificateRefused, ContentRefused, TimestampFailed, authenticode, sign_code,
)
from services.code_signing import timestamp as timestamping
from utils import key_algorithms
from utils.key_codec import load_pem_bytes, store_pem_bytes

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

VECTORS = json.loads((Path(__file__).parent / 'fixtures' / 'code_signing_windows.json').read_text('utf-8'))
HASHES = {'sha256': hashes.SHA256(), 'sha384': hashes.SHA384(), 'sha512': hashes.SHA512()}
FORMS = [(kind, name) for kind in ('pe', 'msi') for name in authenticode.DIGESTS]
TSA_KEYS = ('tsa_enabled', 'tsa_ca_refid', 'tsa_signer_cert_refid', 'tsa_policy_oid', 'tsa_require_dedicated_cert')
TIME_STAMPING = ExtendedKeyUsageOID.TIME_STAMPING


def _request(kind='pe', name='sha256', value=None):
    size = authenticode.DIGESTS[name][1]
    return authenticode.signing_request(authenticode.FileDigest(kind, name, value or b'\x11' * size))


# ---- Reading a signature back, without an external tool ---------------------------

def _verify(certificate, signature, signed, algorithm):
    key = certificate.public_key()
    if isinstance(key, rsa.RSAPublicKey):
        key.verify(signature, signed, padding.PKCS1v15(), HASHES[algorithm])
    else:
        key.verify(signature, signed, ec.ECDSA(HASHES[algorithm]))


def _attributes(items):
    return {a['type'].dotted: a['values'] for a in items}


def _certificates(signed_data):
    return [x509.load_der_x509_certificate(c.chosen.dump()) for c in signed_data['certificates']]


def _by_serial(certificates, signer_info):
    return next(c for c in certificates if c.serial_number == signer_info['sid'].chosen['serial_number'].native)


def _check_token(token, signature, algorithm):
    """RFC 3161 token over *signature* (appendix A): imprint, messageDigest, signature."""
    signed = token['content']
    info = signed['signer_infos'][0]
    content = signed['encap_content_info']['content']
    imprint = content.parsed['message_imprint']
    assert imprint['hash_algorithm']['algorithm'].native == algorithm
    assert imprint['hashed_message'].native == hashlib.new(algorithm, signature).digest()
    token_hash = info['digest_algorithm']['algorithm'].native
    digest = _attributes(info['signed_attrs'])['1.2.840.113549.1.9.4'][0].native
    assert digest == hashlib.new(token_hash, content.contents).digest()
    signer = _by_serial(_certificates(signed), info)
    assert TIME_STAMPING in signer.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    _verify(signer, info['signature'].native, info['signed_attrs'].untag().dump(), token_hash)
    return content.parsed


def _check_signature(der, digest):
    """Everything a verifier recomputes from the file digest; returns (signer, certificates, token)."""
    outer = cms.ContentInfo.load(der, strict=True)
    signed = outer['content']
    info = signed['signer_infos'][0]
    assert (signed['version'].native, info['version'].native) == ('v1', 'v1')
    content = authenticode.indirect_data(digest)
    header = 2 if content[1] < 0x80 else 3
    encapsulated = signed['encap_content_info']
    assert encapsulated['content_type'].dotted == authenticode.OID_INDIRECT_DATA
    # PKCS#7: the SEQUENCE itself under [0], not an OCTET STRING
    assert encapsulated.contents.endswith(authenticode._tlv(0xA0, content)) and content.endswith(digest.value)
    names = {signed['digest_algorithms'][0]['algorithm'].native, info['digest_algorithm']['algorithm'].native}
    assert names == {digest.algorithm}
    attributes = _attributes(info['signed_attrs'])
    assert attributes['1.2.840.113549.1.9.3'][0].dotted == authenticode.OID_INDIRECT_DATA
    assert attributes['1.2.840.113549.1.9.4'][0].native == hashlib.new(digest.algorithm, content[header:]).digest()
    assert {authenticode.OID_OPUS_INFO, authenticode.OID_STATEMENT_TYPE} < set(attributes)
    certificates = _certificates(signed)
    signer = _by_serial(certificates, info)
    signature = info['signature'].native
    _verify(signer, signature, info['signed_attrs'].untag().dump(), digest.algorithm)
    token = None
    if not isinstance(info['unsigned_attrs'], core.Void):
        values = _attributes(info['unsigned_attrs'])
        assert list(values) == [authenticode.OID_RFC3161_TOKEN]
        raw = info['unsigned_attrs'][0]['values']
        token = _check_token(cms.ContentInfo.load(raw.contents), signature, digest.algorithm)
    return signer, certificates, token


# ---- The PKI ----------------------------------------------------------------------

@pytest.fixture(scope='module')
def pki(app, create_ca, create_cert, drop_new_cas_and_certificates):
    root = create_ca(cn='Code Root')
    policy = create_ca(cn='Code Policy', type='intermediate', parentCAId=root['id'])
    issuing = create_ca(cn='Code Issuing', type='intermediate', parentCAId=policy['id'])
    keys = {'rsa2048': dict(key_type='RSA', key_size=2048), 'rsa4096': dict(key_type='RSA', key_size=4096),
            'p256': dict(key_type='EC', curve='P-256'), 'p384': dict(key_type='EC', curve='P-384'),
            'p521': dict(key_type='EC', curve='P-521')}
    out = {name: create_cert(cn=f'Code {name}', ca_id=issuing['id'], cert_type='code_signing', **options)['refid']
           for name, options in keys.items()}
    out['tsa'] = create_cert(cn='Code TSA', ca_id=issuing['id'], cert_type='custom', key_type='RSA',
                             key_size=2048, extra_ekus=[TIME_STAMPING.dotted_string])['refid']
    with app.app_context():
        out['cas'] = {n: db.session.get(CA, ca['id']).refid
                      for n, ca in (('root', root), ('policy', policy), ('issuing', issuing))}
    return out


def _configure(**values):
    for key, value in values.items():
        row = SystemConfig.query.filter_by(key=key).first()
        if value is None:
            if row is not None:
                db.session.delete(row)
            continue
        if row is None:
            row = SystemConfig(key=key)
            db.session.add(row)
        row.value = value
    db.session.commit()


@pytest.fixture
def ready(app, pki):
    """An application context with the TSA on; its settings and every CA flag are put back."""
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in TSA_KEYS}
        _configure(tsa_enabled='true', tsa_signer_cert_refid=pki['tsa'], tsa_ca_refid=None)
        yield pki
        db.session.rollback()
        for refid in pki['cas'].values():
            CA.query.filter_by(refid=refid).one().revoked = False
        _configure(**before)


def _ca_key(refid):
    row = CA.query.filter_by(refid=refid).one()
    return (x509.load_pem_x509_certificate(base64.b64decode(row.crt)),
            load_pem_private_key(load_pem_bytes(row.prv), None))


def _row(pki, key=None, *, stored_key='same', caref='issuing', eku=(ExtendedKeyUsageOID.CODE_SIGNING,),
         key_usage='digital_signature', start=-1, end=30, mutate=None, **columns):
    """A certificate of the issuing CA with what the API would not issue, stored as a row."""
    key = key or ec.generate_private_key(ec.SECP256R1())
    ca_cert, ca_key = _ca_key(pki['cas']['issuing'])
    now = datetime.now(timezone.utc)
    serial = x509.random_serial_number()
    builder = (x509.CertificateBuilder().issuer_name(ca_cert.subject).serial_number(serial)
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'row {serial}')]))
               .public_key(key.public_key())
               .not_valid_before(now + timedelta(days=start)).not_valid_after(now + timedelta(days=end)))
    if eku:
        builder = builder.add_extension(x509.ExtendedKeyUsage(eku), critical=False)
    if key_usage:
        usages = dict.fromkeys(('digital_signature', 'content_commitment', 'key_encipherment', 'data_encipherment',
                                'key_agreement', 'key_cert_sign', 'crl_sign', 'encipher_only', 'decipher_only'), False)
        builder = builder.add_extension(x509.KeyUsage(**{**usages, key_usage: True}), critical=True)
    der = builder.sign(ca_key, hashes.SHA256()).public_bytes(Encoding.DER)
    if mutate:
        der = mutate(der)
    pem = b'-----BEGIN CERTIFICATE-----\n' + base64.encodebytes(der) + b'-----END CERTIFICATE-----\n'
    stored = key if stored_key == 'same' else stored_key
    if stored is not None and not isinstance(stored, str):
        stored = store_pem_bytes(stored.private_bytes(
            Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    values = dict(refid=str(uuid.uuid4()), descr='code signing row', serial_number=f'{serial:x}',
                  crt=base64.b64encode(pem).decode(), prv=stored,
                  caref=pki['cas'][caref] if caref else None)
    row = Certificate(**{**values, **columns})
    db.session.add(row)
    db.session.commit()
    return row.refid


def _refused(error, reason, refid, **options):
    with pytest.raises(error) as caught:
        sign_code(options.pop('request', _request()), refid, **options)
    assert caught.value.reason == reason, caught.value
    return str(caught.value)


# ---- What Windows accepted --------------------------------------------------------

class _Replay:
    """Stands for the key of a vector: gives the recorded signature, keeps what it was asked to sign."""

    def __init__(self, public_key, signature):
        self._public_key, self._signature, self.asked = public_key, signature, []

    def public_key(self):
        return self._public_key

    def sign(self, data, *_algorithms):
        self.asked.append(data)
        return self._signature


class _ReplayRSA(_Replay):
    key_size = property(lambda self: self._public_key.key_size)


class _ReplayEC(_Replay):
    curve = property(lambda self: self._public_key.curve)


rsa.RSAPrivateKey.register(_ReplayRSA)
ec.EllipticCurvePrivateKey.register(_ReplayEC)


def test_the_vectors_cover_the_six_forms():
    digests = [authenticode.read_signing_request(base64.b64decode(v['request'])) for v in VECTORS.values()]
    assert {(d.kind, d.algorithm) for d in digests} == set(FORMS)


@pytest.mark.parametrize('name', VECTORS)
def test_the_signature_is_the_one_windows_accepted(name):
    vector = VECTORS[name]
    accepted = base64.b64decode(vector['cms'])
    digest = authenticode.read_signing_request(base64.b64decode(vector['request']))
    signer, certificates, token = _check_signature(accepted, digest)
    info = cms.ContentInfo.load(accepted)['content']['signer_infos'][0]
    signature = info['signature'].native
    replay = (_ReplayRSA if isinstance(signer.public_key(), rsa.RSAPublicKey) else _ReplayEC)(
        signer.public_key(), signature)

    def stamp(value, algorithm):
        assert (value, algorithm) == (signature, digest.algorithm)
        return info['unsigned_attrs'][0]['values'].contents

    rebuilt = authenticode.sign(
        digest, replay, signer, [c for c in certificates if c != signer], timestamp=stamp if token else None,
        program_name=vector.get('program_name'), program_url=vector.get('program_url'))
    assert replay.asked == [info['signed_attrs'].untag().dump()]
    assert rebuilt == accepted
    assert (token is not None) == ('-ts.' in name)


# ---- What is read -----------------------------------------------------------------

@pytest.mark.parametrize('kind, name', FORMS)
def test_the_six_forms_are_read(kind, name):
    value = os.urandom(authenticode.DIGESTS[name][1])
    assert authenticode.read_signing_request(_request(kind, name, value)) == (kind, name, value)


def _diverted():
    good, msi = _request(), _request('msi')
    content = authenticode.indirect_data(authenticode.FileDigest('pe', 'sha256', b'\x11' * 32))
    sha256 = bytes.fromhex('0609608648016503040201')

    def wrapped(octets):
        return authenticode._seq(authenticode._oid(authenticode.OID_SIGNED_DATA), authenticode._tlv(
            0xA0, authenticode._seq(b'\x02\x01\x01', b'\x31\x00', authenticode._seq(
                authenticode._oid(authenticode.OID_INDIRECT_DATA), authenticode._tlv(0xA0, octets)), b'\x31\x00')))
    assert wrapped(content) == good
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'forged')])
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    tbs = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
           .serial_number(1).not_valid_before(now).not_valid_after(now + timedelta(days=1))
           .sign(key, hashes.SHA256()).tbs_certificate_bytes)
    attributes = cms.CMSAttributes([{'type': 'content_type', 'values': ['data']},
                                    {'type': 'message_digest', 'values': [b'\x22' * 32]}]).dump()
    tst = tsp.TSTInfo({'version': 'v1', 'policy': '1.2.3.4.1', 'serial_number': 1, 'gen_time': now,
                       'message_imprint': {'hash_algorithm': {'algorithm': 'sha256'},
                                           'hashed_message': b'\x11' * 32}}).dump()
    return {
        'empty': b'', 'random octets': os.urandom(150), 'bare digest': b'\x11' * 32,
        'TBSCertificate': tbs, 'CMS signed attributes': attributes, 'TSTInfo': tst,
        'wrapped attributes': wrapped(attributes), 'wrapped TSTInfo': wrapped(tst),
        'content without its wrapping': content, 'one octet more': good + b'\0', 'one octet less': good[:-1],
        'two requests': good + good,
        'another content type': wrapped(content.replace(
            authenticode._oid(authenticode.OID_PE_IMAGE_DATA), authenticode._oid(authenticode.OID_SIP_INFO))),
        'GUID of PowerShell scripts': msi.replace(bytes.fromhex('f1100c0000000000c000000000000046'),
                                                  bytes.fromhex('1fcc3b603fe8bd4c9fbcd8b7b0c5f9ad')),
        'SHA-1': good.replace(sha256, bytes.fromhex('06052b0e03021a')),
        'SHA-256 over 48 octets': wrapped(authenticode.indirect_data(
            authenticode.FileDigest('pe', 'sha256', b'\x11' * 48))),
        'absent parameters': good.replace(sha256 + b'\x05\x00', sha256),
        'length not in DER': b'\x30\x82\x00' + good[2:],
        'another file link': good.replace('<<<Obsolete>>>'.encode('utf-16-be'), ('A' * 14).encode('utf-16-be')),
        'too large': good + b'\0' * 10000,
    }


def test_diverted_content_is_refused():
    diverted = _diverted()
    assert len(diverted) == 20 and _request() not in diverted.values()
    accepted = []
    for label, blob in diverted.items():
        try:
            authenticode.read_signing_request(blob)
            accepted.append(label)
        except ContentRefused as refusal:
            assert refusal.reason == 'content'
    assert accepted == []


@pytest.mark.parametrize('blob', [None, '', bytearray(_request()), memoryview(_request())],
                         ids=lambda b: type(b).__name__)
def test_only_bytes_are_read(blob):
    with pytest.raises(ContentRefused):
        authenticode.read_signing_request(blob)


@pytest.mark.parametrize('kind, name', FORMS)
def test_every_bit_outside_the_digest_counts(kind, name):
    good = _request(kind, name)
    size = authenticode.DIGESTS[name][1]
    outside = [i for i in range(len(good)) if not len(good) - 2 - size <= i < len(good) - 2]
    accepted = []
    for i in outside:
        for bit in range(8):
            forged = bytearray(good)
            forged[i] ^= 1 << bit
            try:
                authenticode.read_signing_request(bytes(forged))
                accepted.append((i, bit))
            except ContentRefused:
                pass
    assert accepted == []


# ---- What is signed ---------------------------------------------------------------

@pytest.mark.parametrize('key_name', ['rsa2048', 'rsa4096', 'p256', 'p384', 'p521'])
@pytest.mark.parametrize('kind, name', FORMS)
def test_a_signature_verifies_with_its_timestamp(ready, key_name, kind, name):
    value = os.urandom(authenticode.DIGESTS[name][1])
    before = datetime.now(timezone.utc).replace(microsecond=0)
    signed = sign_code(_request(kind, name, value), ready[key_name], program_name='UCM test')
    signer, certificates, token = _check_signature(signed.cms, authenticode.FileDigest(kind, name, value))
    assert signer == signed.certificate and signed.digest == (kind, name, value)
    assert (token['serial_number'].native, token['gen_time'].native) == (
        signed.timestamp_serial, signed.timestamp_time)
    assert before <= signed.timestamp_time <= datetime.now(timezone.utc)
    # The issuers, nearest to furthest, without the root
    subjects = {c.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value for c in certificates}
    assert subjects == {f'Code {key_name}', 'Code Issuing', 'Code Policy'}


def test_an_untimestamped_signature_only_on_demand(ready):
    signed = sign_code(_request(), ready['p256'], timestamp=False)
    _signer, _certificates_, token = _check_signature(signed.cms, signed.digest)
    assert token is None and signed.timestamp_serial is None and signed.timestamp_time is None


def test_the_key_never_signs_the_octets_received(ready, monkeypatch):
    from services.code_signing import signer as signers
    asked = []
    load = signers._load_key

    class Spy(_ReplayRSA):
        def sign(self, data, *algorithms):
            asked.append(data)
            return self._signature.sign(data, *algorithms)

    rsa.RSAPrivateKey.register(Spy)
    monkeypatch.setattr(signers, '_load_key', lambda *a: Spy(a[1], load(*a)))
    chosen = hashlib.sha256(b'chosen by the caller').digest()
    sign_code(_request(value=chosen), ready['rsa2048'])
    assert len(asked) == 1 and asked[0][0] == 0x31 and chosen not in asked[0]
    assert authenticode._oid(authenticode.OID_INDIRECT_DATA) in asked[0]


@pytest.mark.parametrize('options, reason', [
    ({'program_name': ''}, 'program_name'), ({'program_name': 'a\x00b'}, 'program_name'),
    ({'program_name': '\U0001F511'}, 'program_name'), ({'program_name': '\ud800'}, 'program_name'),
    ({'program_name': 'a' * 257}, 'program_name'), ({'program_url': 'javascript:alert(1)'}, 'program_url'),
    ({'program_url': 'https://exámple.test'}, 'program_url'), ({'program_url': 'https://a b'}, 'program_url'),
    ({'program_url': 'https://' + 'a' * 256}, 'program_url'),
], ids=repr)
def test_a_program_description_that_cannot_be_written(ready, options, reason):
    _refused(ContentRefused, reason, ready['p256'], **options)


def test_a_key_bound_to_another_digest_is_refused():
    class Bound(_ReplayEC):
        def signing_hash(self, _requested):
            return hashes.SHA384()

    ec.EllipticCurvePrivateKey.register(Bound)
    key = Bound(ec.generate_private_key(ec.SECP384R1()).public_key(), b'')
    with pytest.raises(ContentRefused) as caught:
        authenticode.sign(authenticode.FileDigest('pe', 'sha256', b'\x11' * 32), key, None)
    assert caught.value.reason == 'digest_algorithm' and key.asked == []


# ---- The certificate --------------------------------------------------------------

def test_a_row_of_these_tests_signs(ready):
    """The witness of every refusal below: the same row, without its fault, signs."""
    signed = sign_code(_request(), _row(ready))
    _check_signature(signed.cms, signed.digest)


@pytest.mark.parametrize('refid', ['no-such-refid', '', None])
def test_an_unknown_certificate(ready, refid):
    _refused(CertificateRefused, 'not_found', refid)


@pytest.mark.parametrize('fault, reason', [
    (dict(revoked=True, revoke_reason='keyCompromise'), 'revoked'),
    (dict(revoked=True, revoke_reason='certificateHold'), 'revoked'),
    (dict(crt=None, csr='pending'), 'unreadable'),
    (dict(crt=base64.b64encode(b'not a certificate').decode()), 'unreadable'),
    (dict(stored_key=None), 'key'),
    (dict(stored_key=base64.b64encode(b'not a key').decode()), 'key'),
    (dict(start=-30, end=-1), 'validity'),
    (dict(start=1, end=30), 'validity'),
    (dict(eku=(ExtendedKeyUsageOID.SERVER_AUTH,)), 'usage'),
    (dict(eku=(ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE,)), 'usage'),
    (dict(eku=()), 'usage'),
    (dict(key_usage='key_encipherment'), 'usage'),
    (dict(key_usage=None), 'usage'),
    (dict(caref=None), 'issuer'),
], ids=lambda v: v if isinstance(v, str) else ','.join(f'{k}={str(x)[:24]}' for k, x in v.items()))
def test_a_certificate_that_cannot_sign_now(ready, fault, reason):
    _refused(CertificateRefused, reason, _row(ready, **fault))


def test_the_key_of_another_certificate(ready):
    _refused(CertificateRefused, 'key', _row(ready, stored_key=ec.generate_private_key(ec.SECP256R1())))


@pytest.mark.parametrize('make', [
    lambda: rsa.generate_private_key(65537, 1024), lambda: rsa.generate_private_key(65537, 4104),
    lambda: ec.generate_private_key(ec.SECP256K1()), lambda: ec.generate_private_key(ec.BrainpoolP256R1()),
    ed25519.Ed25519PrivateKey.generate,
], ids=['RSA-1024', 'RSA-4104', 'secp256k1', 'brainpool', 'Ed25519'])
def test_a_key_authenticode_does_not_take(ready, make):
    _refused(CertificateRefused, 'key_algorithm', _row(ready, make()))


def test_a_key_restricted_to_pss(ready):
    def pss(der):
        cert = asn1_x509.Certificate.load(der)
        spki = cert['tbs_certificate']['subject_public_key_info']
        cert['tbs_certificate']['subject_public_key_info'] = asn1_x509.PublicKeyInfo.load(
            authenticode._seq(authenticode._seq(authenticode._oid('1.2.840.113549.1.1.10')),
                              spki['public_key'].dump()))
        return cert.dump(force=True)
    _refused(CertificateRefused, 'key_algorithm', _row(ready, rsa.generate_private_key(65537, 2048), mutate=pss))


@pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')
def test_mldsa_is_refused_in_words(ready):
    message = _refused(CertificateRefused, 'key_algorithm', _row(ready, key_algorithms.generate('ML-DSA-65')))
    assert 'ML-DSA' in message and 'RSA or ECDSA' in message


@pytest.mark.parametrize('name', ['issuing', 'policy', 'root'])
def test_a_revoked_issuer_or_ancestor(ready, name):
    refid = _row(ready)
    CA.query.filter_by(refid=ready['cas'][name]).one().revoked = True
    db.session.commit()
    assert 'revoked' in _refused(CertificateRefused, 'issuer_revoked', refid)


def test_an_issuer_on_hold(ready, monkeypatch):
    monkeypatch.setattr(CA, 'chain_block', lambda self: 'hold')
    assert 'on hold' in _refused(CertificateRefused, 'issuer_revoked', _row(ready))


def test_the_certificate_is_read_again_at_every_signature(ready):
    refid = _row(ready)
    sign_code(_request(), refid)
    Certificate.query.filter_by(refid=refid).one().revoked = True
    db.session.commit()
    _refused(CertificateRefused, 'revoked', refid)


def test_fips_mode_refuses_what_the_tsa_refuses(ready, monkeypatch):
    import fips_mode
    from services.tsa_service import tsa_signer_key_problem
    # FIPS 186-5: an even modulus. The library generates none of 2049 bits, so its primes are picked here
    p, q = (rsa.generate_private_key(65537, bits).private_numbers().p for bits in (2050, 2048))
    d = pow(65537, -1, (p - 1) * (q - 1))
    odd = rsa.RSAPrivateNumbers(p, q, d, d % (p - 1), d % (q - 1), pow(q, -1, p),
                                rsa.RSAPublicNumbers(65537, p * q)).private_key()
    assert odd.key_size == 2049
    refid = _row(ready, odd)
    sign_code(_request(), refid)
    monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
    assert tsa_signer_key_problem(odd.public_key())
    _refused(CertificateRefused, 'fips', refid)
    for name in ('rsa2048', 'p256', 'p521'):
        sign_code(_request(), ready[name])


# ---- The timestamp ----------------------------------------------------------------

@pytest.fixture
def key_used(monkeypatch):
    """What a signature was made of, to tell a refusal before the key from one after it."""
    made = []
    attributes = authenticode.signed_attributes
    monkeypatch.setattr(authenticode, 'signed_attributes', lambda *a: made.append(a) or attributes(*a))
    return made


def test_a_disabled_tsa(ready, key_used):
    _configure(tsa_enabled='false')
    _refused(TimestampFailed, 'disabled', ready['p256'])
    assert key_used == []


def test_a_tsa_without_a_dedicated_signer(ready, key_used):
    """Even where the operator lets /tsa sign with the key of a CA."""
    _configure(tsa_signer_cert_refid=None, tsa_ca_refid=ready['cas']['root'], tsa_require_dedicated_cert='false')
    _refused(TimestampFailed, 'not_configured', ready['p256'])
    assert key_used == []


@pytest.mark.parametrize('fault, reason', [
    (dict(revoked=True), 'revoked'), (dict(start=-30, end=-1), 'expired'), (dict(stored_key=None), 'key_unavailable'),
    (dict(eku=(ExtendedKeyUsageOID.CODE_SIGNING,)), 'invalid'),
], ids=['revoked', 'expired', 'no key', 'wrong usage'])
def test_a_tsa_signer_that_cannot_sign(ready, key_used, fault, reason):
    _configure(tsa_signer_cert_refid=_row(ready, **{'eku': (TIME_STAMPING,), **fault}))
    _refused(TimestampFailed, reason, ready['p256'])
    assert key_used == []


def test_a_tsa_that_fails_discards_the_signature(ready, key_used, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError('token lost')
    monkeypatch.setattr(timestamping.TSAService, '_build_signed_response', fail)
    _refused(TimestampFailed, 'failed', ready['p256'])
    assert len(key_used) == 1


def test_a_token_replayed_is_refused(ready, monkeypatch):
    """RSA signs the same request twice alike: the imprint is the same and only the nonce differs."""
    process, seen = timestamping.TSAService.process_request, []

    def replay(self, request):
        seen.append(process(self, request))
        return seen[0]
    monkeypatch.setattr(timestamping.TSAService, 'process_request', replay)
    sign_code(_request(), ready['rsa2048'])
    _refused(TimestampFailed, 'failed', ready['rsa2048'])
    assert len(seen) == 2


def test_a_token_over_something_else_is_refused(ready, monkeypatch):
    process = timestamping.TSAService.process_request

    def swap(self, request):
        other = tsp.TimeStampReq.load(request)
        other['message_imprint'] = {'hash_algorithm': {'algorithm': 'sha256'}, 'hashed_message': b'\x22' * 32}
        return process(self, other.dump(force=True))
    monkeypatch.setattr(timestamping.TSAService, 'process_request', swap)
    _refused(TimestampFailed, 'failed', ready['p256'])


def test_the_token_carries_the_configured_policy(ready):
    _configure(tsa_policy_oid='1.3.6.1.4.1.99999.1')
    signed = sign_code(_request(), ready['p256'])
    assert _check_signature(signed.cms, signed.digest)[2]['policy'].native == '1.3.6.1.4.1.99999.1'


# ---- The logs ---------------------------------------------------------------------

def test_neither_key_nor_digest_is_logged(ready, monkeypatch, caplog):
    value = hashlib.sha256(b'confidential build').digest()
    request = _request(value=value)
    broken = _row(ready, stored_key=base64.b64encode(b'SECRET-KEY-MATERIAL').decode())
    with caplog.at_level(logging.DEBUG):
        sign_code(request, ready['p256'])
        _refused(CertificateRefused, 'key', broken, request=request)
        monkeypatch.setattr(timestamping.TSAService, 'process_request', lambda *_a: (b'', 200))
        _refused(TimestampFailed, 'failed', ready['p256'], request=request)
    logged = caplog.text
    assert 'cannot be loaded' in logged and 'no timestamp' in logged
    for secret in (value.hex(), base64.b64encode(request).decode(), 'SECRET-KEY-MATERIAL', 'PRIVATE KEY', repr(value)):
        assert secret not in logged

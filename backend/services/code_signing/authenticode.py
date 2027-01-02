"""Authenticode signature of a file digest (Windows Authenticode PE Signature Format, v1.0).

Written as DER by hand: Authenticode is PKCS#7 v1.5, not the CMS v3 of ``utils.cms_signed``
(version 1, content without OCTET STRING, messageDigest over the content octets of the SEQUENCE).
"""
import hashlib
from typing import NamedTuple

from asn1crypto import cms, core, x509 as asn1_x509
from cryptography.hazmat.primitives import serialization

from services.code_signing.errors import ContentRefused
from utils.cms_signed import signature_suite

DIGESTS = {
    'sha256': ('2.16.840.1.101.3.4.2.1', 32),
    'sha384': ('2.16.840.1.101.3.4.2.2', 48),
    'sha512': ('2.16.840.1.101.3.4.2.3', 64),
}
MAX_REQUEST_BYTES = 512  # the largest accepted form is under 200
MAX_TEXT_CHARS = 256

OID_SIGNED_DATA = '1.2.840.113549.1.7.2'
OID_CONTENT_TYPE = '1.2.840.113549.1.9.3'
OID_MESSAGE_DIGEST = '1.2.840.113549.1.9.4'
OID_INDIRECT_DATA = '1.3.6.1.4.1.311.2.1.4'
OID_STATEMENT_TYPE = '1.3.6.1.4.1.311.2.1.11'
OID_OPUS_INFO = '1.3.6.1.4.1.311.2.1.12'
OID_PE_IMAGE_DATA = '1.3.6.1.4.1.311.2.1.15'
OID_INDIVIDUAL_CODE_SIGNING = '1.3.6.1.4.1.311.2.1.21'
OID_SIP_INFO = '1.3.6.1.4.1.311.2.1.30'
OID_RFC3161_TOKEN = '1.3.6.1.4.1.311.3.3.1'


class FileDigest(NamedTuple):
    kind: str         # 'pe' (EXE, DLL) or 'msi'
    algorithm: str    # a key of DIGESTS
    value: bytes


def _tlv(tag, *parts):
    body = b''.join(parts)
    size = len(body)
    if size < 128:
        return bytes([tag, size]) + body
    raw = size.to_bytes((size.bit_length() + 7) // 8, 'big')
    return bytes([tag, 0x80 | len(raw)]) + raw + body


def _seq(*parts):
    return _tlv(0x30, *parts)


def _set(*parts):
    return _tlv(0x31, *sorted(parts))  # DER orders a SET OF


def _oid(dotted):
    return core.ObjectIdentifier(dotted).dump()


_NULL = b'\x05\x00'
_VERSION_1 = b'\x02\x01\x01'

_KINDS = {
    # SpcPeImageData: includeResources, and the file link the specification fixes to "<<<Obsolete>>>"
    'pe': _seq(_oid(OID_PE_IMAGE_DATA), _seq(
        b'\x03\x02\x07\x80', _tlv(0xA0, _tlv(0xA2, _tlv(0x80, '<<<Obsolete>>>'.encode('utf-16-be')))))),
    # SpcSipInfo of the Windows Installer provider, {000C10F1-0000-0000-C000-000000000046}
    'msi': _seq(_oid(OID_SIP_INFO), _seq(
        b'\x02\x01\x01', _tlv(0x04, bytes.fromhex('f1100c0000000000c000000000000046')),
        *([b'\x02\x01\x00'] * 5))),
}


KINDS = tuple(_KINDS)


def _digest_algorithm(name):
    return _seq(_oid(DIGESTS[name][0]), _NULL)


def indirect_data(digest: FileDigest) -> bytes:
    """The SpcIndirectDataContent of *digest*, whose value alone comes from the caller."""
    return _seq(_KINDS[digest.kind], _seq(_digest_algorithm(digest.algorithm), _tlv(0x04, digest.value)))


def signing_request(digest: FileDigest) -> bytes:
    """The unsigned SignedData a signing tool extracts from a file (`osslsigncode extract-data`)."""
    return _seq(_oid(OID_SIGNED_DATA), _tlv(0xA0, _seq(
        _VERSION_1, _set(), _seq(_oid(OID_INDIRECT_DATA), _tlv(0xA0, indirect_data(digest))), _set())))


def read_signing_request(data: bytes) -> FileDigest:
    """The digest *data* carries. Nothing is parsed: each of the six accepted forms is rebuilt
    around the octets where its digest would stand, and *data* must equal one of them."""
    if not isinstance(data, bytes) or len(data) > MAX_REQUEST_BYTES:
        raise ContentRefused('content', 'Not the Authenticode digest of a PE or MSI file')
    for kind in _KINDS:
        for name, (_dotted, size) in DIGESTS.items():
            value = data[-2 - size:-2]  # only the empty SET of signers follows the digest
            if len(value) == size and signing_request(FileDigest(kind, name, value)) == data:
                return FileDigest(kind, name, value)
    raise ContentRefused('content', 'Not the Authenticode digest of a PE or MSI file')


def check_program_name(text) -> bytes:
    # BMPString: two octets per character, nothing above U+FFFF and no surrogate
    if not 0 < len(text) <= MAX_TEXT_CHARS or any(
            ord(c) < 0x20 or ord(c) > 0xFFFF or 0xD800 <= ord(c) <= 0xDFFF for c in text):
        raise ContentRefused('program_name', 'The program name cannot be written in an Authenticode signature')
    return _tlv(0xA0, _tlv(0x80, text.encode('utf-16-be')))


def check_program_url(text) -> bytes:
    if len(text) > MAX_TEXT_CHARS or not text.startswith(('https://', 'http://')) or any(
            not 0x21 <= ord(c) <= 0x7E for c in text):
        raise ContentRefused('program_url', 'The program URL must be an ASCII http or https URL')
    return _tlv(0xA1, _tlv(0x80, text.encode('ascii')))


def signed_attributes(digest: FileDigest, program_name=None, program_url=None) -> bytes:
    """DER of the signed attributes as a SET OF: the only octets the key signs."""
    content = indirect_data(digest)
    header = 2 if content[1] < 0x80 else 2 + (content[1] & 0x7F)
    opus = []
    if program_name is not None:
        opus.append(check_program_name(program_name))
    if program_url is not None:
        opus.append(check_program_url(program_url))
    return _set(
        _seq(_oid(OID_CONTENT_TYPE), _set(_oid(OID_INDIRECT_DATA))),
        _seq(_oid(OID_MESSAGE_DIGEST), _set(_tlv(0x04, hashlib.new(digest.algorithm, content[header:]).digest()))),
        _seq(_oid(OID_OPUS_INFO), _set(_seq(*opus))),
        _seq(_oid(OID_STATEMENT_TYPE), _set(_seq(_oid(OID_INDIVIDUAL_CODE_SIGNING)))),
    )


def sign(digest: FileDigest, key, certificate, chain=(), *, timestamp=None,
         program_name=None, program_url=None) -> bytes:
    """ContentInfo DER of the signature of *digest*. *timestamp(signature, algorithm)* returns the
    RFC 3161 token placed in the unsigned attributes; what it raises discards the signature."""
    suite = signature_suite(key, digest.algorithm, pss=False, null_digest_params=True,
                            rsa_encryption=True, accept=('rsa', 'ec'))
    if suite.digest != digest.algorithm:
        # Same algorithm in SignedData, SignerInfo and DigestInfo (specification, "SignedData")
        raise ContentRefused('digest_algorithm', f'This key signs with {suite.digest}, not {digest.algorithm}')
    attributes = signed_attributes(digest, program_name, program_url)
    signature = suite.sign(attributes)
    signature_algorithm = cms.SignedDigestAlgorithm(suite.signature_algorithm).dump()
    unsigned = b''
    if timestamp is not None:
        unsigned = _tlv(0xA1, _seq(_oid(OID_RFC3161_TOKEN), _set(timestamp(signature, digest.algorithm))))
    signer = asn1_x509.Certificate.load(certificate.public_bytes(serialization.Encoding.DER))
    signer_info = _seq(
        _VERSION_1, _seq(signer.issuer.dump(), core.Integer(signer.serial_number).dump()),
        _digest_algorithm(digest.algorithm), b'\xA0' + attributes[1:], signature_algorithm,
        _tlv(0x04, signature), unsigned)
    certificates = sorted(c.public_bytes(serialization.Encoding.DER) for c in (certificate, *chain))
    return _seq(_oid(OID_SIGNED_DATA), _tlv(0xA0, _seq(
        _VERSION_1, _set(_digest_algorithm(digest.algorithm)),
        _seq(_oid(OID_INDIRECT_DATA), _tlv(0xA0, indirect_data(digest))),
        _tlv(0xA0, *certificates), _set(signer_info))))

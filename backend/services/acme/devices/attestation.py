"""Verification of an ``apple`` attestation statement (draft-ietf-acme-device-attest §5).

Everything here comes from an unauthenticated client: any input that is not a valid attestation
of the ordered device raises :class:`AttestationRefused`, whose text names no other device.
"""
import base64
import hashlib
import hmac
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import cbor2
from cryptography import x509

from services.acme.devices.apple_root import APPLE_ENTERPRISE_ATTESTATION_ROOT
from utils.spki_digest import public_key_sha256
from utils.signature_check import verify_directly_issued_by

logger = logging.getLogger(__name__)

APPLE_FORMAT = 'apple'
MAX_ATTESTATION_B64_CHARS = 64 * 1024  # an Apple statement is about 3 KB
MAX_CHAIN = 6
_MAX_CBOR_DEPTH = 8

SERIAL_NUMBER = x509.ObjectIdentifier('1.2.840.113635.100.8.9.1')
UDID = x509.ObjectIdentifier('1.2.840.113635.100.8.9.2')
FRESHNESS_CODE = x509.ObjectIdentifier('1.2.840.113635.100.8.11.1')
_APPLE_ARC = '1.2.840.113635.100.8.'

_BASE64URL = re.compile(r'[A-Za-z0-9_-]+')
_NO_ATTESTATION = ('The device sent no attestation: its profile must ask for a hardware-bound key and an '
                   'attestation (HardwareBound and Attest true)')
_MALFORMED_CHAIN = 'The x5c certificate chain of the attestation is malformed'


class AttestationRefused(Exception):
    """The statement proves nothing about the ordered device; ``str()`` is for the client."""


@dataclass(frozen=True)
class AttestedKey:
    spki_sha256: str
    format: str


class _NoTags(dict):
    """No CBOR tag belongs in an attestation object: none is decoded (regular expressions,
    decimals, shared references)."""

    def __getitem__(self, tag):
        raise ValueError('tags are not accepted')


def trust_anchor() -> x509.Certificate:
    return x509.load_pem_x509_certificate(APPLE_ENTERPRISE_ATTESTATION_ROOT)


def decode_attestation_object(value) -> dict:
    """The attestation object of an ``attObj`` field, its size bounded before any decoding."""
    if value is None or value == '':
        raise AttestationRefused(_NO_ATTESTATION)
    if not isinstance(value, str):
        raise AttestationRefused('attObj must be a base64url string')
    if len(value) > MAX_ATTESTATION_B64_CHARS:
        raise AttestationRefused('The attestation object is too large')
    if not _BASE64URL.fullmatch(value):
        raise AttestationRefused('attObj is not base64url without padding')
    try:
        decoded = cbor2.loads(base64.urlsafe_b64decode(value + '=' * (-len(value) % 4)),
                              max_depth=_MAX_CBOR_DEPTH, allow_duplicate_keys=False,
                              semantic_decoders=_NoTags())
    except Exception as exc:  # noqa: BLE001 - whatever hostile CBOR raises is a refusal
        logger.info("ACME device attestation: unreadable CBOR (%s)", type(exc).__name__)
        raise AttestationRefused('The attestation object is not valid CBOR') from exc
    if not isinstance(decoded, dict):
        raise AttestationRefused('The attestation object is not a CBOR map')
    return decoded


def _chain(statement) -> list:
    x5c = statement.get('x5c') if isinstance(statement, dict) else None
    if not isinstance(x5c, (list, tuple)) or not x5c:
        raise AttestationRefused('The attestation carries no certificate chain (x5c)')
    if len(x5c) > MAX_CHAIN:
        raise AttestationRefused('The x5c certificate chain of the attestation is too long')
    if not all(isinstance(der, bytes) for der in x5c):
        raise AttestationRefused(_MALFORMED_CHAIN)
    try:
        return [x509.load_der_x509_certificate(der) for der in x5c]
    except Exception as exc:  # noqa: BLE001
        raise AttestationRefused(_MALFORMED_CHAIN) from exc


def _extensions(cert) -> dict:
    """The extensions of *cert* by OID; a critical one nobody here reads refuses it (RFC 5280 §4.2)."""
    try:
        found = {e.oid: e for e in cert.extensions}
    except Exception as exc:  # noqa: BLE001 - duplicate or unreadable extensions
        raise AttestationRefused(_MALFORMED_CHAIN) from exc
    read = (x509.BasicConstraints.oid, x509.KeyUsage.oid)
    for oid, extension in found.items():
        if extension.critical and oid not in read and not oid.dotted_string.startswith(_APPLE_ARC):
            raise AttestationRefused('A certificate of the attestation carries an unknown critical extension')
    return found


def _is_issued_by(cert, issuer) -> bool:
    try:
        verify_directly_issued_by(cert, issuer)
        return True
    except Exception:  # noqa: BLE001 - another name, another key, an unsupported algorithm
        return False


def _check_validity(cert, now):
    if not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc:
        raise AttestationRefused('A certificate of the attestation is expired or not yet valid')


def _check_issuer(cert, below: int):
    """*cert* may issue: a CA, allowed to sign certificates, with *below* CAs under it (RFC 5280 §6.1.4)."""
    found = _extensions(cert)
    constraints = found.get(x509.BasicConstraints.oid)
    if constraints is None or not constraints.value.ca or (
            constraints.value.path_length is not None and constraints.value.path_length < below):
        raise AttestationRefused('An issuer of the attestation certificate may not issue it')
    usage = found.get(x509.KeyUsage.oid)
    if usage is not None and not usage.value.key_cert_sign:
        raise AttestationRefused('An issuer of the attestation certificate may not issue it')


def _verified_leaf(chain, now) -> x509.Certificate:
    """The leaf (first of x5c) once a path from it to the embedded Apple root holds at *now*."""
    root = trust_anchor()
    leaf, others = chain[0], list(chain[1:])
    _check_validity(leaf, now)
    constraints = _extensions(leaf).get(x509.BasicConstraints.oid)
    if constraints is not None and constraints.value.ca:
        raise AttestationRefused('The attestation certificate is a CA certificate')
    current, depth = leaf, 0
    while not _is_issued_by(current, root):
        issuer = next((c for c in others if _is_issued_by(current, c)), None)
        if issuer is None:
            raise AttestationRefused('The attestation certificate does not chain to the Apple Enterprise '
                                     'Attestation Root CA')
        others.remove(issuer)
        _check_validity(issuer, now)
        _check_issuer(issuer, depth)
        current, depth = issuer, depth + 1
    _check_validity(root, now)
    _check_issuer(root, depth)
    return leaf


def _raw(extensions, oid):
    """The octets of an Apple extension: raw values, no DER inside; None when absent or blank."""
    extension = extensions.get(oid)
    value = getattr(getattr(extension, 'value', None), 'value', None)
    return value if isinstance(value, bytes) and value else None


def verify_attestation(att_obj, *, token: str, identifier: str, now=None) -> AttestedKey:
    """The key attested for the device *identifier* over the challenge *token*, or AttestationRefused.
    The freshness code is SHA-256 of the token (Apple, ACMECertificate)."""
    statement = decode_attestation_object(att_obj)
    fmt = statement.get('fmt')
    if fmt == 'none':
        raise AttestationRefused(_NO_ATTESTATION)
    if fmt != APPLE_FORMAT:
        raise AttestationRefused('This attestation format is not supported: only apple is')
    now = now or datetime.now(timezone.utc)
    leaf = _verified_leaf(_chain(statement.get('attStmt')), now)
    extensions = _extensions(leaf)
    freshness = _raw(extensions, FRESHNESS_CODE)
    if freshness is None:
        raise AttestationRefused('The attestation carries no freshness code')
    if not hmac.compare_digest(freshness, hashlib.sha256(token.encode('ascii')).digest()):
        raise AttestationRefused('The freshness code of the attestation is not the one of this challenge')
    attested = [v for v in (_raw(extensions, SERIAL_NUMBER), _raw(extensions, UDID)) if v is not None]
    if not attested:
        raise AttestationRefused('The attestation carries neither serial number nor UDID, as under User '
                                 'Enrollment: the device cannot be identified')
    if identifier.encode('utf-8') not in attested:
        raise AttestationRefused('The attestation is not for the device this order names')
    try:
        return AttestedKey(public_key_sha256(leaf.public_key()), APPLE_FORMAT)
    except Exception as exc:  # noqa: BLE001 - a key type this build cannot load
        raise AttestationRefused('The attested key cannot be read') from exc

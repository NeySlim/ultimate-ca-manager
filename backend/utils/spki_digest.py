"""SHA-256 of a SubjectPublicKeyInfo: names a key whatever certificate holds it."""
import base64
import hashlib
import logging
from typing import Optional

from asn1crypto import x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import serialization

logger = logging.getLogger(__name__)


def public_key_sha256(public_key) -> str:
    der = public_key.public_bytes(serialization.Encoding.DER,
                                  serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def spki_sha256(der) -> str:
    """``public_key_sha256`` of an encoded SubjectPublicKeyInfo: one digest per key however it is
    encoded (compressed point, absent parameters); of the bytes when the key cannot be loaded here."""
    try:
        return public_key_sha256(serialization.load_der_public_key(der))
    except Exception:  # noqa: BLE001 - an algorithm or a FIPS provider that refuses it
        return hashlib.sha256(der).hexdigest()


def certificate_key_sha256(crt_b64) -> Optional[str]:
    """Digest of the key of a stored certificate (``Certificate.crt``), None when there is no
    certificate to read."""
    if not crt_b64:
        return None
    try:
        raw = base64.b64decode(crt_b64)
        if raw.lstrip().startswith(b'-----BEGIN'):
            cert = x509.load_pem_x509_certificate(raw)
        else:
            cert = x509.load_der_x509_certificate(raw)
        spki = asn1_x509.TbsCertificate.load(cert.tbs_certificate_bytes)['subject_public_key_info']
        return spki_sha256(spki.dump())
    except Exception as exc:
        logger.debug("Key digest of a certificate not computed: %s", exc)
        return None


def ssh_key_sha256(public_key) -> Optional[str]:
    """The same digest for an OpenSSH public key (text): a key keeps one digest in SSH and in X.509.
    None when it has no SubjectPublicKeyInfo here (a security key)."""
    if not public_key:
        return None
    try:
        return public_key_sha256(serialization.load_ssh_public_key(public_key.strip().encode()))
    except Exception as exc:
        logger.debug("Key digest of an SSH key not computed: %s", exc)
        return None

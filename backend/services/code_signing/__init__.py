"""Remote Authenticode signing by digest: the file never reaches UCM.

UCM signs attributes it builds itself around a file digest, never octets it received.
"""
from datetime import datetime
from typing import NamedTuple, Optional

from cryptography import x509

from services.code_signing import authenticode
from services.code_signing.errors import (
    CertificateRefused, CodeSigningError, ContentRefused, TimestampFailed,
)
from services.code_signing.signer import load_signer
from services.code_signing.timestamp import timestamp_authority, timestamp_signature

__all__ = ['CertificateRefused', 'CodeSignature', 'CodeSigningError', 'ContentRefused',
           'TimestampFailed', 'load_signer', 'sign_code', 'timestamp_authority']


class CodeSignature(NamedTuple):
    cms: bytes                       # PKCS#7 DER, ready to attach to the file
    digest: authenticode.FileDigest
    certificate: x509.Certificate
    timestamp_serial: Optional[int]
    timestamp_time: Optional[datetime]


def sign_code(request: bytes, certificate_refid: str, *, timestamp: bool = True,
              program_name: Optional[str] = None, program_url: Optional[str] = None) -> CodeSignature:
    """Sign the file digest *request* carries with certificate *certificate_refid*.

    Raises a CodeSigningError and returns nothing otherwise: an untimestamped signature
    only comes out when the caller asked for one with ``timestamp=False``."""
    digest = authenticode.read_signing_request(request)
    signer = load_signer(certificate_refid)
    # Before the key is used: a TSA known to be down costs no signature
    authority = timestamp_authority() if timestamp else None
    stamps = []

    def stamp(signature, algorithm):
        stamps.append(timestamp_signature(authority, signature, algorithm))
        return stamps[0].token

    cms = authenticode.sign(digest, signer.key, signer.certificate, signer.chain,
                            timestamp=stamp if timestamp else None,
                            program_name=program_name, program_url=program_url)
    issued = stamps[0] if stamps else None
    return CodeSignature(cms, digest, signer.certificate,
                         issued.serial if issued else None, issued.time if issued else None)

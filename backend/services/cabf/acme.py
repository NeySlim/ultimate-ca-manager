"""RFC 8555 errors of the CA/Browser Forum mode (#483), from the requirements a request breaks."""
from __future__ import annotations

from .errors import CabfRefused

# K1, K2, K4, K5, K6: the key of the request (RFC 8555 6.7 badPublicKey)
_KEY_CODES = frozenset({'cabf.key_rsa_size', 'cabf.key_curve', 'cabf.key_algorithm', 'cabf.spki_rsa_encoding',
                        'cabf.compromised_key'})
_KEY_SECTIONS = frozenset({'6.1.5', '6.1.6', '7.1.3.1', '7.1.3.1.1', '7.1.3.1.2'})
_NAME_SECTIONS = frozenset({'4.2.2', '7.1.2.7.12'})
# What the CA or the server got wrong, not the request
_SERVER_CODES = frozenset({'cabf.lint_unavailable', 'cabf.lint_failed', 'cabf.ca_key_rsa_size', 'cabf.ca_key_curve',
                           'cabf.ca_key_algorithm', 'cabf.root_without_operator', 'cabf.root_signs_subscriber',
                           'cabf.authority_key_identifier', 'cabf.issuer_name_bytes'})


def error_type(refusal: CabfRefused) -> str:
    """The ACME error type of *refusal*: the first that applies of serverInternal, badPublicKey,
    caa, rejectedIdentifier, else badCSR."""
    codes = {v.code for v in refusal.violations}
    sections = {v.section for v in refusal.violations}
    if codes & _SERVER_CODES:
        return 'serverInternal'
    if codes & _KEY_CODES or (sections & _KEY_SECTIONS and 'cabf.ca_generated_key' not in codes):
        return 'badPublicKey'
    if 'cabf.caa' in codes:
        return 'caa'
    if sections & _NAME_SECTIONS:
        return 'rejectedIdentifier'
    return 'badCSR'

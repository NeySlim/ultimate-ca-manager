"""RFC 8555 errors of the CA/Browser Forum mode (#483), from the requirements a request breaks."""
from __future__ import annotations

from .errors import CabfRefused

_NAME_SECTIONS = frozenset({'4.2.2', '7.1.2.7.12'})
# What the CA or the server got wrong, not the request
_SERVER_CODES = frozenset({'cabf.lint_unavailable', 'cabf.lint_failed', 'cabf.ca_key_rsa_size', 'cabf.ca_key_curve',
                           'cabf.ca_key_algorithm', 'cabf.root_without_operator', 'cabf.root_signs_subscriber',
                           'cabf.authority_key_identifier', 'cabf.issuer_name_bytes',
                           'cabf.weak_key_list_unavailable', 'cabf.cluster_node_version'})


def error_type(refusal: CabfRefused) -> str:
    """The ACME error type of *refusal*: the first that applies of serverInternal, caa,
    rejectedIdentifier, else badCSR; a CSR refused for its key is badCSR (RFC 8555 6.7, 7.4),
    badPublicKey being the JWS key's."""
    codes = {v.code for v in refusal.violations}
    sections = {v.section for v in refusal.violations}
    if codes & _SERVER_CODES:
        return 'serverInternal'
    if 'cabf.caa' in codes:
        return 'caa'
    if sections & _NAME_SECTIONS:
        return 'rejectedIdentifier'
    return 'badCSR'

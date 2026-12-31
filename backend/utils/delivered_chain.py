"""The chain an export or a deployment delivers, and what it says when that chain is incomplete.

A chain is complete when it goes from the certificate to a self-signed root UCM holds, whether the
root itself is delivered or not: a server MAY leave it out (RFC 5246 7.4.2, RFC 8446 4.4.2).
"""
from typing import NamedTuple
from urllib.parse import quote

from cryptography.hazmat.primitives import hashes

from utils.cert_issuer import issued_by, is_self_signed

INCOMPLETE_HEADER = 'X-Chain-Incomplete'
MISSING_ISSUER_HEADER = 'X-Chain-Missing-Issuer'
CHAIN_HEADERS = (INCOMPLETE_HEADER, MISSING_ISSUER_HEADER)

# DIRECT: the issuer of the certificate itself is not found. UPPER: that of a CA above it, often a
# root the file does without, but UCM cannot tell. NOT_INCLUDED: a format or route without a chain.
# NOT_BUILT: building it failed, which never reads as a complete chain
DIRECT, UPPER, NOT_INCLUDED, NOT_BUILT = 'direct', 'upper', 'not-included', 'not-built'
CHAIN_INCOMPLETE = 'chain_incomplete'
_NAME_SENT = 256
_PLAIN = ''.join(chr(c) for c in range(32, 127) if chr(c) != '%')


class ChainGap(NamedTuple):
    """Where a chain stops: the DN of the issuer that is not found, and whose issuer it is."""
    missing_issuer: str
    position: str

    def as_data(self):
        return {'missing_issuer': self.missing_issuer, 'position': self.position}

    def headers(self):
        # A DN is any Unicode text: percent-encoded past ASCII, and bounded, to be a header value
        return {INCOMPLETE_HEADER: self.position,
                MISSING_ISSUER_HEADER: quote(self.missing_issuer[:_NAME_SENT], safe=_PLAIN)}

    def sentence(self):
        if self.position == NOT_BUILT:
            return 'The chain of this certificate could not be built, the log of UCM says why'
        if self.position == DIRECT:
            return (f'UCM does not have the CA that issued this certificate, "{self.missing_issuer}": '
                    'the chain cannot be built')
        return (f'The chain stops below "{self.missing_issuer}", a CA UCM does not have; '
                'a TLS server does not need it when it is the root')


def chain_gap(certificate, chain, issuer=None, is_ca=False):
    """The ChainGap of *certificate* followed by *chain* (its root included when known), None when complete.

    The path is followed by the signatures, so a hole inside the chain is found as its missing end is.
    *certificate* is None when unreadable: *issuer* names its issuer then. *is_ca*: a CA is exported."""
    left, at, depth = list(chain), certificate, 0
    while at is not None and not is_self_signed(at):
        above = next((c for c in left if issued_by(at, c)), None)
        if above is None:
            break
        left.remove(above)
        at, depth = above, depth + 1
    if at is not None and is_self_signed(at):
        return None
    name = at.issuer.rfc4514_string() if at is not None else (issuer or 'unknown')
    return ChainGap(name, UPPER if depth or is_ca else DIRECT)


def not_built(issuer, exc, logger):
    """The ChainGap of a chain whose construction raised *exc*, logged."""
    logger.error('Chain of a certificate issued by "%s" not built: %s: %s', issuer, type(exc).__name__, exc)
    return ChainGap(issuer or 'unknown', NOT_BUILT)


class DeliveredChain(NamedTuple):
    """The CA certificates to put in a file, and the headers that tell what they lack."""
    certs: list
    headers: dict

    def tell(self, response):
        response.headers.update(self.headers)
        return response


def deliver_chain(build, wanted, required=False, carried=True):
    """``(DeliveredChain, None)``, or ``(None, error response)`` when *required* cannot be honoured.

    *build* returns ``(certs, gap)``. *carried*: False for a format or a route without room for a chain."""
    from utils.response import error_response
    if required and not (wanted and carried):
        return None, error_response(
            'require_chain needs include_chain, in a format that holds the chain (PEM, PKCS#7, PKCS#12, JKS)', 400)
    if not wanted:
        return DeliveredChain([], {}), None
    if not carried:
        return DeliveredChain([], {INCOMPLETE_HEADER: NOT_INCLUDED}), None
    certs, gap = build()
    if gap is None:
        return DeliveredChain(certs, {}), None
    if required:
        return None, error_response(
            f'{gap.sentence()}. Nothing was exported: import that CA, or export without require_chain', 409,
            {'code': CHAIN_INCOMPLETE, **gap.as_data()})
    return DeliveredChain(certs, gap.headers()), None


def without_chain(source):
    """``(headers, None)`` or ``(None, 400 response)`` for an export of several objects, whose
    ``include_chain`` and ``require_chain`` in *source* it cannot honour. Raises ValueError on another type."""
    from utils.export_options import json_boolean, query_boolean
    read = json_boolean if isinstance(source, dict) and not hasattr(source, 'getlist') else query_boolean
    if read(source, 'require_chain', False):
        from utils.response import error_response
        return None, error_response(
            'require_chain is not available for an export of several objects: it carries no chain. '
            'Export them one at a time', 400)
    return ({INCOMPLETE_HEADER: NOT_INCLUDED} if read(source, 'include_chain', False) else {}), None


def complete_chain(chain, subject, resolve, limit=10):
    """*chain* above *subject* extended by *resolve* (certificate -> issuer or None) up to a root."""
    seen = {c.fingerprint(hashes.SHA256()) for c in chain}
    top = chain[-1] if chain else subject
    for _ in range(limit):
        if top is None or is_self_signed(top):
            break
        top = resolve(top)
        if top is None or top.fingerprint(hashes.SHA256()) in seen:
            break
        seen.add(top.fingerprint(hashes.SHA256()))
        chain.append(top)
    return chain

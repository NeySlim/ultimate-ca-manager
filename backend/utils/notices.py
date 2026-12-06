"""What the server decided differently from what was asked, said out loud.

A request that is neither refused nor honoured as written is the one case a
caller cannot see: the answer is a 200 or a 201, and the difference only shows
up later, in the expiry date of a certificate somebody is relying on. These
notices travel in the response ``meta.notices`` so the interface can show them
next to the result, and read the same way in a log.

They are not errors. A refusal goes through ``error_response``; a notice says
the thing was done, and on what terms.
"""
from __future__ import annotations

from typing import List, Optional


def validity_shortened(requested_days: int, granted_days: int,
                       reason: str) -> str:
    """The certificate was issued for less than the caller asked for."""
    return (f'Issued for {granted_days} day(s) instead of the '
            f'{requested_days} requested: {reason}.')


def policy_validity_reason(policy_name: str, max_days: int) -> str:
    """Why a policy shortened it."""
    return f'policy "{policy_name}" caps validity at {max_days} day(s)'


def duration_shortened(requested_seconds: int, granted_seconds: int, reason: str) -> str:
    """validity_shortened for durations in seconds; whole days keep its wording, in whole days."""
    from utils.validity import SECONDS_PER_DAY, format_duration
    if requested_seconds % SECONDS_PER_DAY == 0 and granted_seconds % SECONDS_PER_DAY == 0 \
            and granted_seconds >= SECONDS_PER_DAY:
        return validity_shortened(requested_seconds // SECONDS_PER_DAY,
                                  granted_seconds // SECONDS_PER_DAY, reason)
    return (f'Issued for {format_duration(granted_seconds)} instead of the '
            f'{format_duration(requested_seconds)} requested: {reason}.')


def policy_duration_reason(policy_name: str, max_seconds: int) -> str:
    """policy_validity_reason for a cap in seconds; a cap in whole days keeps its wording."""
    from utils.validity import SECONDS_PER_DAY, format_duration
    if max_seconds % SECONDS_PER_DAY == 0:
        return policy_validity_reason(policy_name, max_seconds // SECONDS_PER_DAY)
    return f'policy "{policy_name}" caps validity at {format_duration(max_seconds)}'


def issuer_expiry_reason(not_after) -> str:
    """Why the issuing CA shortened it."""
    return (f'the issuing CA certificate expires on '
            f'{not_after.strftime("%Y-%m-%d")} and no certificate may outlive it')


def digest_ignored(requested: str, key_label: str) -> str:
    """A digest was asked for a key whose signature scheme fixes its own hash."""
    return (f'Digest {requested} ignored: {key_label} signs without a '
            f'separate digest.')


def digest_replaced(requested: str, granted: str, policy_name: str) -> str:
    """A policy moved the signature off the template's digest."""
    return (f'Signature digest {requested.upper()} replaced by {granted.upper()} '
            f'by policy "{policy_name}".')


def key_usage_dropped(bits, key_label: str, family=None, signature_added=False) -> str:
    """KeyUsage bits that were asked for and that the certified key cannot honour."""
    reason = {'EC': 'encrypt only through keyAgreement',
              'RSA': 'transport keys and do not agree on them (RFC 3279 §2.3.1)'}.get(family, 'only sign')
    text = f'{", ".join(bits)} removed from the key usage: {key_label} keys {reason}.'
    if signature_added:
        text += ' digitalSignature is set instead, since a key usage cannot be empty.'
    return text


def related_certificate_dropped(cert_id, why: str) -> str:
    """A renewal left out the RelatedCertificate extension the original carried."""
    return (f'Certificate {cert_id} was renewed without its RelatedCertificate extension '
            f'(RFC 9763): the certificate it named {why}, and a CA names only a certificate '
            f'the request lists.')


def validation_type_dropped(cert_id, oids) -> str:
    """A renewal left out the CA/B Forum validation type the original carried."""
    return (f'Certificate {cert_id} was renewed without its CA/Browser Forum validation type '
            f'{", ".join(oids)}: it is no longer listed by its template or its CA.')


def collect(*notices) -> List[str]:
    """The notices that are actually there, in order, without blanks; a list
    among them (policy advisories) is spread."""
    out = []
    for n in notices:
        out += [x for x in n if x] if isinstance(n, (list, tuple)) else [n] if n else []
    return out


def meta_with_notices(notices, meta: Optional[dict] = None) -> Optional[dict]:
    """``meta`` carrying *notices*, or the meta unchanged when there are none."""
    kept = [n for n in (notices or []) if n]
    if not kept:
        return meta
    out = dict(meta or {})
    out['notices'] = kept
    return out


__all__ = [
    'validity_shortened',
    'policy_validity_reason',
    'issuer_expiry_reason',
    'duration_shortened',
    'policy_duration_reason',
    'digest_ignored',
    'digest_replaced',
    'key_usage_dropped',
    'related_certificate_dropped',
    'collect',
    'meta_with_notices',
]

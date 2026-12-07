"""The names a CA in the CA/Browser Forum mode refuses, judged before a key or an order exists (#483):
ACME refuses them at newOrder with rejectedIdentifier (RFC 8555 7.4), as the gate would at signing."""
from __future__ import annotations

import datetime
import functools
import ipaddress
from typing import List

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID

from . import lint
from .errors import Requirement

# The findings about a name: internal names and addresses, reverse zones, syntax (N1 to N5)
NAME_SECTIONS = frozenset({'4.2.2', '7.1.2.7.12'})


@functools.lru_cache(maxsize=1)
def _probe_key():
    return ec.generate_private_key(ec.SECP256R1())


def _probe(general_name) -> bytes:
    """A DV certificate naming *general_name* alone, conform otherwise, for the linter to judge the name."""
    key = _probe_key()
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    issuer = x509.Name([x509.NameAttribute(x509.oid.NameOID.COUNTRY_NAME, 'US'),
                        x509.NameAttribute(x509.oid.NameOID.ORGANIZATION_NAME, 'Name probe'),
                        x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, 'Name probe')])
    builder = (
        x509.CertificateBuilder().subject_name(x509.Name([])).issuer_name(issuer).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName([general_name]), critical=True)
        .add_extension(x509.AuthorityKeyIdentifier(ski.digest, None, None), critical=False)
        .add_extension(x509.CertificatePolicies([x509.PolicyInformation(
            x509.ObjectIdentifier('2.23.140.1.2.1'), None)]), critical=False)
    )
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def onion_violations(name: str) -> List[Requirement]:
    """UCM has no validation of BR Appendix B, so no onion name."""
    bare = name.lower().rstrip('.')
    if bare.endswith('.onion') or bare == 'onion':
        return [Requirement('7.1.2.7.12', 'cabf.onion_name',
                            f'{name}: an onion name needs the validation of Appendix B, which UCM does not run',
                            {'name': name})]
    return []


def is_single_label(name: str) -> bool:
    """True when *name*, without its leading wildcard labels, has one label: no registered TLD."""
    labels = name.rstrip('.').split('.')
    while labels and labels[0] in ('*', ''):
        labels.pop(0)
    return len(labels) < 2


def dns_name_violations(name: str) -> List[Requirement]:
    """N1 to N5 on one dNSName (a wildcard included)."""
    onion = onion_violations(name)
    if onion:
        return onion
    out = []
    if is_single_label(name):
        out.append(Requirement('4.2.2', 'cabf.internal_domain_name',
                               f'{name} is an Internal Name: it does not end with a registered TLD', {'name': name}))
    try:
        general_name = x509.DNSName(name)
        errors, _notices = lint.lint(_probe(general_name))
    except ValueError as exc:
        return out + [Requirement('7.1.2.7.12', 'cabf.invalid_dns_name', f'{name}: {exc}',
                                  {'name': name, 'reason': str(exc)})]
    return out + [e for e in errors if e.section in NAME_SECTIONS]


def ip_address_violations(value: str) -> List[Requirement]:
    """N2 on one iPAddress."""
    try:
        general_name = x509.IPAddress(ipaddress.ip_address(value))
    except ValueError as exc:
        return [Requirement('7.1.2.7.12', 'cabf.invalid_ip_address', f'{value}: {exc}', {'value': value})]
    errors, _notices = lint.lint(_probe(general_name))
    return [e for e in errors if e.section in NAME_SECTIONS]


def identifier_violations(identifier: dict) -> List[Requirement]:
    """What the mode refuses in one ACME identifier ({type, value})."""
    kind, value = identifier.get('type'), str(identifier.get('value') or '')
    if kind == 'dns':
        return dns_name_violations(value)
    if kind == 'ip':
        return ip_address_violations(value)
    return []

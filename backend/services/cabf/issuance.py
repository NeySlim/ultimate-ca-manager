"""Checks of the CA/Browser Forum mode that need more than the bytes to sign (#483): the clock,
who commands a root, the compromised keys in the database, the CAA records in the DNS."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import List

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID

from . import context
from .errors import Requirement

logger = logging.getLogger(__name__)

SUBSCRIBER_NOT_BEFORE_WINDOW = timedelta(hours=48)  # BR 7.1.2.7
CA_NOT_BEFORE_BACKDATE = timedelta(days=1)  # BR 7.1.2.8.1, 7.1.2.10.1

SCT_LIST = x509.ObjectIdentifier('1.3.6.1.4.1.11129.2.4.2')
PRECERT_POISON = x509.ObjectIdentifier('1.3.6.1.4.1.11129.2.4.3')
QC_STATEMENTS = x509.ObjectIdentifier('1.3.6.1.5.5.7.1.3')
# The extensions a subscriber certificate may carry; any other is refused (BR 7.1.2.11.5)
SUBSCRIBER_EXTENSIONS = frozenset({
    ExtensionOID.SUBJECT_ALTERNATIVE_NAME, ExtensionOID.KEY_USAGE, ExtensionOID.EXTENDED_KEY_USAGE,
    ExtensionOID.BASIC_CONSTRAINTS, ExtensionOID.AUTHORITY_KEY_IDENTIFIER, ExtensionOID.SUBJECT_KEY_IDENTIFIER,
    ExtensionOID.CERTIFICATE_POLICIES, ExtensionOID.AUTHORITY_INFORMATION_ACCESS,
    ExtensionOID.CRL_DISTRIBUTION_POINTS, ExtensionOID.TLS_FEATURE, SCT_LIST, PRECERT_POISON, QC_STATEMENTS,
})


def kind_of(certificate: x509.Certificate) -> str:
    """'ca', 'ocsp' (a delegated responder, BR 7.1.2.8) or 'subscriber'."""
    try:
        if certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            return 'ca'
    except x509.ExtensionNotFound:
        pass
    try:
        ekus = set(certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        ekus = set()
    return 'ocsp' if ekus == {ExtendedKeyUsageOID.OCSP_SIGNING} else 'subscriber'


def _is_tls(certificate) -> bool:
    try:
        return ExtendedKeyUsageOID.SERVER_AUTH in certificate.extensions.get_extension_for_class(
            x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return False


def _dns_names(certificate) -> List[str]:
    try:
        return certificate.extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        return []


def operator_command() -> bool:
    """An operator's session is behind this signature: not an API key, a protocol or the scheduler (BR 4.3.1.1).
    Read for an approver, whoever reads: the command is the approval."""
    from utils.signature_watch import rehearsing
    if rehearsing():
        return True
    try:
        from flask import g, has_request_context
    except Exception:  # noqa: BLE001
        return False
    return has_request_context() and getattr(g, 'auth_method', None) == 'session'


def _has_database() -> bool:
    # The gated key comes from the database (get_ca_signing_key), so a signature in production always
    # has an application context; a unit test of the bytes alone has none
    try:
        from flask import has_app_context
    except Exception:  # noqa: BLE001
        return False
    return has_app_context()


def _not_before_violations(certificate, kind: str, now: datetime) -> List[Requirement]:
    not_before = certificate.not_valid_before_utc.replace(tzinfo=None)
    if kind == 'subscriber':
        if abs(not_before - now) > SUBSCRIBER_NOT_BEFORE_WINDOW:
            return [Requirement('7.1.2.7', 'cabf.not_before_window',
                                'the notBefore of a subscriber certificate is within 48 hours of its signature')]
        return []
    if not_before > now:
        return [Requirement('7.1.2.10.1' if kind == 'ca' else '7.1.2.8.1', 'cabf.not_before_after_signing',
                            'the notBefore of a CA or OCSP responder certificate is not after its signature')]
    if kind == 'ocsp' and not_before < now - CA_NOT_BEFORE_BACKDATE:
        return [Requirement('7.1.2.8.1', 'cabf.not_before_backdated',
                            'the notBefore of an OCSP responder certificate is one day before its signature '
                            'at the earliest')]
    return []


def _extension_violations(certificate) -> List[Requirement]:
    return [Requirement('7.1.2.11.5', 'cabf.extension_not_allowed',
                        f'extension {ext.oid.dotted_string} is outside the subscriber profile of the mode',
                        {'oid': ext.oid.dotted_string})
            for ext in certificate.extensions if ext.oid not in SUBSCRIBER_EXTENSIONS]


def _onion_violations(certificate) -> List[Requirement]:
    from .names import onion_violations
    return [v for name in _dns_names(certificate) for v in onion_violations(name)]


def compromised_key_violations(public_key) -> List[Requirement]:
    from services.acme.compromised_keys import key_revoked_as_compromised
    if key_revoked_as_compromised(public_key):
        return [Requirement('6.1.1.3', 'cabf.compromised_key',
                            'the key was revoked as compromised: the subscriber sends a new key')]
    return []


def generated_key_violations(public_key) -> List[Requirement]:
    """BR 6.1.1.3: no request for a key pair the CA generated, whatever row held it since."""
    from models.generated_key import generated_key_origin
    if context.is_ucm_generated(context.spki_der(public_key)):
        return []  # already named by the check of the bytes (checks.certificate_violations)
    origin = generated_key_origin(public_key)
    if origin is None:
        return []
    said = ('held by UCM before 3.7, presumed generated' if origin == 'presumed' else 'generated by UCM')
    return [Requirement('6.1.1.3', 'cabf.ca_generated_key',
                        f'a TLS server certificate never certifies a key pair the CA generated, and this key was '
                        f'{said}: the subscriber generates a new key and sends a CSR',
                        {'variant': 'presumed'} if origin == 'presumed' else None)]


CAA_IDENTITY_MISSING = Requirement(
    '4.2.2.1', 'cabf.caa_identity_missing',
    'no CAA issuer domain name is configured (acme_caa_identifiers or acme_public_vhost): the CA cannot '
    'tell whether CAA records name it, and never takes the host a request names for its own')


def caa_identity_violations() -> List[Requirement]:
    """[CAA_IDENTITY_MISSING] while the CA has no CAA issuer domain name of its own, else []."""
    from services.acme.caa_identities import configured_caa_identities
    return [] if configured_caa_identities() else [CAA_IDENTITY_MISSING]


def caa_violations(names) -> List[Requirement]:
    """E1 for each name (RFC 8659), a lookup failure included: in the mode it never permits."""
    from services.acme.caa_identities import configured_caa_identities
    from utils.caa_checker import check_caa
    from utils.signature_watch import rehearsing
    names = [n for n in names if not context.is_caa_checked(n)]
    if not names:
        return []
    # BR 4.2.2.1, RFC 8659 §4.2: the CA's own issuer domain names, never the request's Host
    issuers = configured_caa_identities()
    if not issuers:
        return [CAA_IDENTITY_MISSING]
    if rehearsing():
        return []  # read for an approver: the records are looked up when the certificate is signed
    out = []
    for name in names:
        try:
            allowed, reason = check_caa(name, issuers, fail_hard=True)
        except Exception as exc:  # noqa: BLE001 - resolver missing or broken: no permission
            allowed, reason = False, f'CAA lookup failed: {exc}'
        if not allowed:
            out.append(Requirement('4.2.2.1', 'cabf.caa', f'{name}: {reason}', {'name': name, 'reason': str(reason)}))
    return out


def violations(certificate: x509.Certificate, issuer, now: datetime, self_signed: bool) -> List[Requirement]:
    kind = kind_of(certificate)
    out = _not_before_violations(certificate, kind, now)
    root = self_signed or issuer.subject_der is None or issuer.root
    if root and not operator_command():
        out.append(Requirement('4.3.1.1', 'cabf.root_without_operator',
                               'a root CA signs on the direct command of an operator only: not through an API '
                               'key, a protocol or the scheduler'))
    if root and not self_signed and kind == 'subscriber':
        out.append(Requirement('6.1.7', 'cabf.root_signs_subscriber',
                               'a root CA key signs CA and OCSP responder certificates only: subscriber '
                               'certificates come from a subordinate CA'))
    if kind == 'subscriber':
        out += _extension_violations(certificate) + _onion_violations(certificate)
    if not _has_database():
        return out
    out += compromised_key_violations(certificate.public_key())
    precertificate = any(ext.oid == PRECERT_POISON for ext in certificate.extensions)
    if kind == 'subscriber' and _is_tls(certificate):
        out += generated_key_violations(certificate.public_key())
    # The pre-certificate repeats the names of the certificate signed just before it (utils.ct_client)
    if kind == 'subscriber' and _is_tls(certificate) and not precertificate:
        out += caa_violations([n for n in _dns_names(certificate) if not n.lower().endswith('.onion')])
    return out

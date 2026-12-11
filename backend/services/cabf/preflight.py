"""What turning the CA/Browser Forum mode on for a CA would break (#483); blockers refuse it."""
from __future__ import annotations

import base64
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID

from services.preflight_core import BLOCKER, INFO, WARNING

from . import checks, lint, weak_key_lists
from .errors import Requirement
from .mode import MIN_NODE_VERSION


UNAVAILABLE = 'cabf.weak_key_list_unavailable'
OPERATOR_DUTIES = (
    'The mode makes what this CA signs conform to the certificate profiles of the Baseline Requirements. '
    'Domain validation outside ACME, identity validation (OV, IV, EV), multi-perspective corroboration, '
    'CAA resolution through a validating resolver, the CP and CPS, audits and the protection of the CA key '
    'remain the operator\'s duties: a CA in this mode is not publicly trusted by being in it.')


def _finding(severity, section, code, message, params=None):
    return Requirement(section, code, message, params).as_finding(severity)


def _from(requirements, severity):
    return [r.as_finding(severity) for r in requirements]


def _certificate(ca):
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    except Exception:  # noqa: BLE001
        return None


def _is_non_tls_ca(certificate) -> bool:
    try:
        ekus = set(certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        return False
    return not ekus & {ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE}


def is_tls_ca(ca) -> bool:
    """A CA whose certificate allows TLS server certificates (BR 7.1.2.5, 7.1.2.6): no EKU, or serverAuth."""
    certificate = _certificate(ca) if ca.crt else None
    return certificate is not None and not _is_non_tls_ca(certificate)


def _url_findings(urls, allowed, section, code, what):
    out = []
    for url in urls:
        scheme = urlsplit(str(url)).scheme.lower()
        if scheme not in allowed:
            out.append(_finding(BLOCKER, section, code,
                                f'{what} {url} is not {" or ".join(allowed)}', {'url': str(url)}))
    return out


def parent_of(ca):
    if not ca.caref:
        return None
    from models import CA
    return CA.query.filter_by(refid=ca.caref).first()


def _weak_key_lists_finding():
    """A blocker when the Debian weak key lists are not in place and cannot be put there (BR 6.1.1.3)."""
    try:
        weak_key_lists.ensure_lists()
    except weak_key_lists.ListsUnavailable as exc:
        return _finding(BLOCKER, '6.1.1.3', UNAVAILABLE, str(exc), {'variant': 'detail', 'detail': str(exc)})
    return None


def activation_findings(ca) -> list:
    """Findings of turning the mode on for *ca*, blockers first; the Debian weak key lists are
    fetched if missing."""
    lists = _weak_key_lists_finding()
    out = [lists] if lists else []
    certificate = _certificate(ca) if ca.crt else None
    if certificate is None:
        out.append(_finding(BLOCKER, '7.1.2', 'cabf.ca_certificate_missing',
                            'the CA has no readable certificate'))
    if not ca.has_private_key:
        out.append(_finding(BLOCKER, '6.1.5', 'cabf.ca_key_missing', 'the CA holds no signing key'))
    if certificate is not None:
        # Missing lists are named once, with what to do
        out += _from([r for r in checks.ca_key_violations(certificate.public_key())
                      if not (lists and r.code == UNAVAILABLE)], BLOCKER)
        try:
            certificate.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
        except x509.ExtensionNotFound:
            out.append(_finding(BLOCKER, '7.1.2.11.1', 'cabf.ca_ski_missing',
                                'the CA certificate has no subjectKeyIdentifier for its certificates to name'))
        # Refused at activation as at creation: BR 7.1.2.1.1 caps a root at 9132 days; a subordinate's
        # notAfter is unspecified (BR 7.1.2.10.1), so its blocker is the mode's own, without a section
        from utils.validity import is_no_expiry
        if is_no_expiry(certificate.not_valid_after_utc):
            out.append(_finding(BLOCKER, '7.1.2.1.1' if ca.is_root else '-', 'cabf.ca_without_expiry',
                                'the CA certificate has no expiry (notAfter 99991231235959Z)'))
        if _is_non_tls_ca(certificate):
            out.append(_finding(BLOCKER, '7.1.2.3', 'cabf.non_tls_ca',
                                'the CA certificate excludes serverAuth: what it issues is out of scope of '
                                'the Baseline Requirements'))
        else:
            errors, notices = lint.lint(certificate.public_bytes(serialization.Encoding.DER))
            out += _from(errors, BLOCKER) + _from(notices, WARNING)
    if ca.cdp_enabled:
        out += _url_findings(ca.get_cdp_urls(), ('http',), '7.1.2.11.2', 'cabf.cdp_not_http',
                             'CRL distribution point')
    if ca.ocsp_enabled:
        out += _url_findings(ca.get_ocsp_urls(), ('http',), '7.1.2.7.7', 'cabf.ocsp_not_http', 'OCSP URL')
    if ca.aia_ca_issuers_enabled:
        out += _url_findings(ca.get_aia_urls(), ('http',), '7.1.2.7.7', 'cabf.aia_not_http', 'caIssuers URL')
    if ca.cps_enabled and ca.cps_uri:
        out += _url_findings([ca.cps_uri], ('http', 'https'), '7.1.2.7.9', 'cabf.cps_not_http', 'CPS URI')
    from .issuance import caa_identity_violations
    out += _from(caa_identity_violations(), BLOCKER)
    from . import revocation
    out += revocation.activation_findings(ca)
    from services.scheduler_leader import cluster_nodes_below
    older = cluster_nodes_below(MIN_NODE_VERSION)
    if older:
        out.append(_finding(BLOCKER, '-', 'cabf.cluster_node_version',
                            f'node(s) {", ".join(older)} run a version older than {MIN_NODE_VERSION} and '
                            'would ignore the mode: update every node first',
                            {'nodes': ', '.join(older), 'version': MIN_NODE_VERSION}))
    parent = parent_of(ca)
    if parent is not None and not parent.cabf_mode:
        out.append(_finding(WARNING, '1.1', 'cabf.parent_not_in_mode',
                            f'the parent CA {parent.descr} is not in the mode: the chain does not conform '
                            'from its root', {'ca': parent.descr}))
    from models import CA
    children = [c.descr for c in CA.query.filter_by(caref=ca.refid).all() if not c.cabf_mode]
    if children:
        out.append(_finding(INFO, '1.1', 'cabf.subordinates_not_in_mode',
                            f'subordinate CA(s) not in the mode, not switched by this one: {", ".join(children)}',
                            {'cas': ', '.join(children)}))
    from .bindings import binding_findings
    out += binding_findings(ca)
    out.append(_finding(WARNING, '1.1', 'cabf.operator_duties', OPERATOR_DUTIES))
    order = {BLOCKER: 0, WARNING: 1, INFO: 2}
    return sorted(out, key=lambda f: order[f['severity']])


def blockers(findings) -> list:
    return [f for f in findings if f['severity'] == BLOCKER]


def deactivation_refusal(ca):
    """Why the mode cannot be turned off on *ca*, else None: a TLS subordinate of a CA in the mode
    issues under the Baseline Requirements (BR 1.1, flowed down)."""
    parent = parent_of(ca)
    if parent is not None and parent.cabf_mode and is_tls_ca(ca):
        return (f'BR 1.1: {ca.descr} is a TLS subordinate of {parent.descr}, which is in CA/Browser Forum '
                'mode: the mode stays on while its parent has it')
    return None

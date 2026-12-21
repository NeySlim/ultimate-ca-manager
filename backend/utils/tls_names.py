"""Whether a server certificate covers a host name, as RFC 9525 §6 has a client check it.

Rules, each one a client's: the subject CN is never read (§2), names compare without
case and without a final dot, internationalized names in A-labels, a wildcard is the
whole left-most label and stands for exactly one label (§6.3), and an address host
only meets an equal iPAddress entry, never a dNSName (§6.2).
"""
from __future__ import annotations

import ipaddress

from cryptography import x509


def presented_names(cert: x509.Certificate) -> tuple[list[str], list]:
    """(dNSName values, iPAddress values) of the leaf's subjectAltName; empty without one."""
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return [], []
    return san.get_values_for_type(x509.DNSName), san.get_values_for_type(x509.IPAddress)


def reference_host(raw: str | None) -> str | None:
    """The host of a Host header or URL authority, its port and IPv6 brackets dropped."""
    raw = (raw or '').strip()
    if not raw:
        return None
    if raw.startswith('['):
        end = raw.find(']')
        return raw[1:end] if end > 0 else None
    if raw.count(':') == 1:
        raw = raw.split(':', 1)[0]
    return raw or None


def _address(host: str):
    try:
        return ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        return None


def _a_labels(name: str) -> str | None:
    """The name lower-cased, without a final dot, internationalized labels as A-labels."""
    name = (name or '').strip().rstrip('.').lower()
    if not name:
        return None
    if name.isascii():
        return name
    import idna
    try:
        return idna.encode(name, uts46=True).decode('ascii')
    except (idna.IDNAError, UnicodeError, ValueError):
        return None


def _dns_matches(host: str, presented: str) -> bool:
    if '*' not in presented:
        return host == presented
    labels = presented.split('.')
    # The whole left-most label, only one, and something under it
    if labels[0] != '*' or len(labels) < 2 or any('*' in label for label in labels[1:]):
        return False
    host_labels = host.split('.')
    return len(host_labels) == len(labels) and bool(host_labels[0]) and host_labels[1:] == labels[1:]


def host_matches(host: str, dns_names, ip_addresses) -> bool:
    """Whether *host* is covered by these dNSName and iPAddress entries."""
    address = _address(host or '')
    if address is not None:
        return any(address == ipaddress.ip_address(ip) for ip in ip_addresses)
    wanted = _a_labels(host or '')
    if wanted is None:
        return False
    for name in dns_names:
        presented = name[:2] + (_a_labels(name[2:]) or '') if name.startswith('*.') else _a_labels(name)
        if presented and _dns_matches(wanted, presented):
            return True
    return False

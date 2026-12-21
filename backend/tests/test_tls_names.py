"""Server name against a certificate's presented identifiers (RFC 9525 §6)."""
import ipaddress
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from utils.tls_names import host_matches, presented_names, reference_host


def _ips(*values):
    return [ipaddress.ip_address(v) for v in values]


@pytest.mark.parametrize('host, dns, ips, expected', [
    # Exact, case and trailing dot
    ('pki.example.com', ['pki.example.com'], [], True),
    ('PKI.Example.COM', ['pki.example.com'], [], True),
    ('pki.example.com.', ['pki.example.com'], [], True),
    ('pki.example.com', ['PKI.EXAMPLE.COM.'], [], True),
    ('other.example.com', ['pki.example.com'], [], False),
    # Wildcard: left-most label whole, exactly one label
    ('pki.example.com', ['*.example.com'], [], True),
    ('a.pki.example.com', ['*.example.com'], [], False),
    ('example.com', ['*.example.com'], [], False),
    ('pki.example.com', ['p*.example.com'], [], False),
    ('pki.example.com', ['f*o.example.com'], [], False),
    ('pki.example.com', ['*.*.com'], [], False),
    ('pki.example.com', ['pki.*.com'], [], False),
    ('pki.example.com', ['*'], [], False),
    # An address only meets an equal iPAddress entry, never a dNSName
    ('192.0.2.10', ['192.0.2.10'], [], False),
    ('192.0.2.10', ['*.0.2.10'], [], False),
    ('192.0.2.10', [], _ips('192.0.2.10'), True),
    ('192.0.2.11', [], _ips('192.0.2.10'), False),
    ('2001:db8::1', [], _ips('2001:db8:0:0:0:0:0:1'), True),
    ('2001:DB8:0000:0000:0000:0000:0000:0001', [], _ips('2001:db8::1'), True),
    ('[2001:db8::1]', [], _ips('2001:db8::1'), True),
    ('2001:db8::2', [], _ips('2001:db8::1'), False),
    # A name never meets an iPAddress entry
    ('pki.example.com', [], _ips('192.0.2.10'), False),
    # IDN compared in A-labels
    ('bücher.example', ['xn--bcher-kva.example'], [], True),
    ('xn--bcher-kva.example', ['bücher.example'], [], True),
    ('xn--bcher-kva.example', ['*.example'], [], True),
    ('bucher.example', ['xn--bcher-kva.example'], [], False),
])
def test_host_matches(host, dns, ips, expected):
    assert host_matches(host, dns, ips) is expected


@pytest.mark.parametrize('raw, host', [
    ('pki.example.com', 'pki.example.com'),
    ('pki.example.com:8443', 'pki.example.com'),
    ('192.0.2.10:8443', '192.0.2.10'),
    ('[2001:db8::1]:8443', '2001:db8::1'),
    ('[2001:db8::1]', '2001:db8::1'),
    ('2001:db8::1', '2001:db8::1'),
    ('', None),
])
def test_reference_host_drops_the_port(raw, host):
    assert reference_host(raw) == host


def _cert(san=None, cn='cn.example.com'):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30)))
    if san is not None:
        builder = builder.add_extension(x509.SubjectAlternativeName(san), critical=False)
    return builder.sign(key, hashes.SHA256())


def test_presented_names_read_the_san_never_the_cn():
    cert = _cert([x509.DNSName('a.example.com'), x509.IPAddress(ipaddress.ip_address('192.0.2.1')),
                  x509.RFC822Name('ops@example.com')])
    dns, ips = presented_names(cert)
    assert dns == ['a.example.com']
    assert ips == _ips('192.0.2.1')
    assert presented_names(_cert(None)) == ([], [])
    assert not host_matches('cn.example.com', *presented_names(_cert(None)))

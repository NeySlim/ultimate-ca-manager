"""The profile option "resolve reverse DNS" during a scan (#461).

Only a host that answered with a certificate is looked up, with the lookup's deadline (the PTR
fallback for SNI too); a scan with the option replaces a stored name, clears it when the DNS says
there is none, keeps it when the DNS does not answer; manual and scheduled scans pass the option.
"""
import json
import socket
import ssl
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import dns.resolver
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import db, DiscoveredCertificate, ScanProfile, ScanRun
from services.discovery import DiscoveryService, reverse_dns
from services.discovery import tls_probe
from services.discovery_scheduler_task import DiscoverySchedulerTask


def _der():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'probe.example.test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30)).sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER)


class _Conn:
    def __init__(self, der=None):
        self.der = der

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def getpeercert(self, binary_form=False):
        return self.der

    def version(self):
        return 'TLSv1.3'

    def cipher(self):
        return 'TLS_AES_256_GCM_SHA384', 'TLSv1.3', 256


@pytest.fixture
def tls_server(monkeypatch):
    """Every connection succeeds and presents one certificate; `needs_sni` refuses a handshake
    without a server name as a virtual host does (TLSV1_UNRECOGNIZED_NAME)."""
    der = _der()
    state = {'needs_sni': False}

    class Ctx:
        check_hostname = True
        verify_mode = None

        def wrap_socket(self, sock, server_hostname=None):
            if state['needs_sni']:
                raise ssl.SSLError(1, '[SSL: TLSV1_UNRECOGNIZED_NAME] tlsv1 unrecognized name')
            return _Conn(der)
    monkeypatch.setattr(tls_probe.ssl, 'create_default_context', lambda: Ctx())
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **k: _Conn())
    return state


@pytest.fixture
def hanging_resolver(monkeypatch):
    release = threading.Event()
    asked = []

    def hang(address):
        asked.append(address)
        release.wait(15)
        raise socket.herror(2, 'Host name lookup failure')
    monkeypatch.setattr(socket, 'gethostbyaddr', hang)
    monkeypatch.setattr(reverse_dns, 'DEFAULT_TIMEOUT', 0.3)
    yield asked
    release.set()


def test_a_probe_with_the_option_names_the_host(tls_server, monkeypatch):
    monkeypatch.setattr(socket, 'gethostbyaddr', lambda a: ('web.example.test', [], [a]))
    r = DiscoveryService().probe_tls('192.0.2.40', 443, timeout=1, resolve_dns=True)
    assert r['fingerprint_sha256'] and r['dns_hostname'] == 'web.example.test'
    assert r['dns_lookup'] == reverse_dns.FOUND


@pytest.mark.parametrize('ptr_error, outcome', [
    (dns.resolver.NXDOMAIN, reverse_dns.ABSENT), (dns.resolver.NoAnswer, reverse_dns.ABSENT),
    (dns.resolver.LifetimeTimeout, reverse_dns.UNKNOWN), (dns.resolver.NoNameservers, reverse_dns.UNKNOWN),
])
def test_a_probe_says_there_is_no_name_only_when_the_dns_confirms_it(tls_server, monkeypatch,
                                                                     ptr_error, outcome):
    """herror 1 also comes of a DNS time-out behind another NSS module: the PTR query decides."""
    asked = []

    def no_name(address):
        raise socket.herror(1, 'Unknown host')

    def ptr(address, lifetime=None, **kwargs):
        asked.append((address, lifetime))
        raise ptr_error()
    monkeypatch.setattr(socket, 'gethostbyaddr', no_name)
    monkeypatch.setattr(dns.resolver, 'resolve_address', ptr)
    r = DiscoveryService().probe_tls('192.0.2.41', 443, timeout=1, resolve_dns=True)
    assert 'dns_hostname' not in r and r['dns_lookup'] == outcome
    assert [a for a, _ in asked] == ['192.0.2.41']
    assert 0 < asked[0][1] <= reverse_dns.DEFAULT_TIMEOUT


def test_a_slow_resolver_does_not_hold_the_probe(tls_server, hanging_resolver):
    started = time.monotonic()
    r = DiscoveryService().probe_tls('192.0.2.42', 443, timeout=1, resolve_dns=True)
    assert time.monotonic() - started < 3
    assert r['fingerprint_sha256'] and 'dns_hostname' not in r
    assert r['dns_lookup'] == reverse_dns.UNKNOWN
    assert hanging_resolver == ['192.0.2.42']


def test_the_ptr_fallback_for_sni_is_bounded_too(tls_server, hanging_resolver):
    tls_server['needs_sni'] = True
    started = time.monotonic()
    r = DiscoveryService().probe_tls('192.0.2.43', 443, timeout=1)
    assert time.monotonic() - started < 3
    assert r['error_type'] == 'sni_rejected'
    assert hanging_resolver == ['192.0.2.43']


def test_a_dead_target_is_never_resolved_even_with_the_option(monkeypatch):
    def refuse(*a, **k):
        raise ConnectionRefusedError()

    # Recorded, not raised: a lookup runs in a thread of its own, where a raise is swallowed
    asked = []
    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'gethostbyaddr', lambda a: asked.append(a) or ('x', [], [a]))
    r = DiscoveryService().probe_tls('192.0.2.44', 443, timeout=1, resolve_dns=True)
    time.sleep(0.2)
    assert r['error_type'] == 'refused' and 'dns_lookup' not in r
    assert asked == [], 'a dead host must not be looked up'


@pytest.fixture
def quiet(monkeypatch):
    for name in ('on_discovery_scan_started', 'on_discovery_scan_progress',
                 'on_discovery_scan_complete', 'on_discovery_new_cert',
                 'on_discovery_cert_changed'):
        monkeypatch.setattr(f'websocket.emitters.{name}', lambda *a, **k: None)
    monkeypatch.setattr(DiscoveryService, '_send_notifications', lambda self, *a, **k: None)


@pytest.fixture
def stored(app):
    net = f'198.19.{uuid.uuid4().int % 250}'
    with app.app_context():
        rows = [DiscoveredCertificate(target=f'{net}.{i}', port=443, sni_hostname='', status='unmanaged',
                                      dns_hostname=f'old{i}.example.test', fingerprint_sha256='CD' * 32)
                for i in (1, 2, 3)]
        db.session.add_all(rows)
        db.session.commit()
    yield net
    with app.app_context():
        DiscoveredCertificate.query.filter(DiscoveredCertificate.target.like(f'{net}.%')).delete(
            synchronize_session=False)
        db.session.commit()


def _scan(app, net, monkeypatch, resolve_dns):
    seen = []
    outcomes = {f'{net}.1': (reverse_dns.FOUND, 'new1.example.test'),
                f'{net}.2': (reverse_dns.ABSENT, None), f'{net}.3': (reverse_dns.UNKNOWN, None)}

    def probe(self, host, port, timeout=None, resolve_dns=False, sni_hostname=None, protocol='auto'):
        seen.append((host, resolve_dns))
        r = {'target': host, 'port': port, 'subject': 'CN=x', 'issuer': 'CN=x', 'serial_number': '1',
             'not_before': '2026-01-01T00:00:00+00:00', 'not_after': '2027-01-01T00:00:00+00:00',
             'fingerprint_sha256': 'CD' * 32, 'pem_certificate': None, 'san_dns_names': [],
             'san_ip_addresses': [], 'san_emails': [], 'san_uris': []}
        if resolve_dns:
            outcome, name = outcomes[host]
            r['dns_lookup'] = outcome
            if name:
                r['dns_hostname'] = name
        return r
    monkeypatch.setattr(DiscoveryService, 'probe_tls', probe)
    with app.app_context():
        run = ScanRun(total_targets=3, triggered_by='manual')
        db.session.add(run)
        db.session.commit()
        DiscoveryService()._do_scan(run.id, [(f'{net}.{i}', 443) for i in (1, 2, 3)], None,
                                    timeout=1, max_workers=2, resolve_dns=resolve_dns)
        names = {d.target: d.dns_hostname for d in DiscoveredCertificate.query.filter(
            DiscoveredCertificate.target.like(f'{net}.%'))}
        db.session.rollback()
    return names, seen


def test_a_scan_with_the_option_replaces_clears_or_keeps_the_names(app, stored, monkeypatch, quiet):
    names, seen = _scan(app, stored, monkeypatch, True)
    assert all(flag for _, flag in seen)
    assert names == {f'{stored}.1': 'new1.example.test', f'{stored}.2': None,
                     f'{stored}.3': 'old3.example.test'}


def test_a_scan_without_the_option_keeps_the_names(app, stored, monkeypatch, quiet):
    names, seen = _scan(app, stored, monkeypatch, False)
    assert not any(flag for _, flag in seen)
    assert names == {f'{stored}.{i}': f'old{i}.example.test' for i in (1, 2, 3)}


@pytest.fixture
def profile(app):
    with app.app_context():
        p = ScanProfile(name=f'rdns-{uuid.uuid4().hex[:6]}', targets=json.dumps(['192.0.2.60']),
                        ports=json.dumps([443]), resolve_dns=True, schedule_enabled=True,
                        schedule_interval_minutes=60,
                        next_scan_at=datetime.now(timezone.utc) - timedelta(minutes=5))
        db.session.add(p)
        db.session.commit()
        pid = p.id
    yield pid
    with app.app_context():
        ScanProfile.query.filter_by(id=pid).delete()
        db.session.commit()


def test_a_manual_scan_of_a_profile_passes_the_option(app, auth_client, profile, monkeypatch):
    calls = []
    monkeypatch.setattr(DiscoveryService, 'start_scan', lambda self, **kw: calls.append(kw) or 1)
    r = auth_client.post(f'/api/v2/discovery/profiles/{profile}/scan')
    assert r.status_code == 200, r.data
    assert [c['resolve_dns'] for c in calls] == [True]


def test_a_scheduled_scan_of_a_profile_passes_the_option(app, profile, monkeypatch):
    calls = []
    monkeypatch.setattr(DiscoveryService, 'start_scan', lambda self, **kw: calls.append(kw) or 1)
    with app.app_context():
        DiscoverySchedulerTask.execute()
    assert [c['resolve_dns'] for c in calls if c['profile_id'] == profile] == [True]


def test_an_ad_hoc_scan_passes_the_option(app, auth_client, monkeypatch):
    calls = []
    monkeypatch.setattr(DiscoveryService, 'start_scan', lambda self, **kw: calls.append(kw) or 1)
    monkeypatch.setattr(DiscoveryService, 'start_subnet_scan', lambda self, **kw: calls.append(kw) or 1)
    for body in ({'targets': ['192.0.2.61']}, {'subnet': '192.0.2.64/30'}):
        r = auth_client.post('/api/v2/discovery/scan', json={**body, 'resolve_dns': True})
        assert r.status_code == 200, r.data
    assert [c['resolve_dns'] for c in calls] == [True, True]

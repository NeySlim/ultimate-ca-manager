"""STARTTLS before the certificate is read (#496): the shared negotiation against local fake
servers, the discovery probe and the SSL checker that use it, the `auto` choice by port,
the bounds on what a server may send in cleartext and the shared deadline."""
import json
import socket
import time

import pytest
from cryptography.hazmat.primitives import serialization

from services import tls_starttls
from services.tls_starttls import StartTLSError, negotiate, resolve_protocol
from tests import starttls_servers as fake

URL = '/api/v2/tools/check-ssl'


@pytest.fixture
def serve(tmp_path):
    servers = []

    def _start(dialog):
        server = fake.FakeServer(tmp_path, dialog)
        servers.append(server)
        return server
    yield _start
    for server in servers:
        server.close()
        assert server.violations == [], f'authentication sent: {server.violations}'


def _negotiate(server, protocol, seconds=3):
    """Negotiate on a fresh connection, then hand back the TLS socket's leaf in DER."""
    import ssl
    sock = socket.create_connection(('127.0.0.1', server.port), timeout=seconds)
    try:
        negotiate(sock, protocol, time.monotonic() + seconds)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with ctx.wrap_socket(sock) as tls:
            return tls.getpeercert(binary_form=True)
    finally:
        sock.close()


def _der(server):
    return server.cert.public_bytes(serialization.Encoding.DER)


# -- the negotiation, one fake server per protocol ----------------------------------------

@pytest.mark.parametrize('protocol,dialog,expected', [
    ('smtp', fake.smtp(), [b'EHLO', b'STARTTLS']),
    ('imap', fake.imap(), [b'a1 CAPABILITY', b'a2 STARTTLS']),
    ('pop3', fake.pop3(), [b'CAPA', b'STLS']),
    ('ftp', fake.ftp(), [b'AUTH TLS']),
])
def test_each_text_protocol_gets_the_certificate_after_starttls(serve, protocol, dialog, expected):
    server = serve(dialog)
    assert _negotiate(server, protocol) == _der(server)
    assert [line.split(b' ')[0] if protocol == 'smtp' else line for line in server.received] == expected


def test_smtp_ehlo_names_a_host_and_nothing_else(serve):
    server = serve(fake.smtp())
    _negotiate(server, 'smtp')
    ehlo = server.received[0].split(b' ')
    assert len(ehlo) == 2 and b'.' in ehlo[1] and b'\r' not in ehlo[1]


def test_ldap_gets_the_certificate_after_the_extended_operation(serve):
    server = serve(fake.ldap())
    assert _negotiate(server, 'ldap') == _der(server)
    assert server.received == [fake.LDAP_STARTTLS]


def test_ldap_reads_four_byte_ber_lengths(serve):
    server = serve(fake.ldap(long_lengths=True))
    assert _negotiate(server, 'ldap') == _der(server)


def test_pop3_without_capa_still_tries_stls(serve):
    server = serve(fake.pop3(capa=(b'-ERR unknown command',)))
    assert _negotiate(server, 'pop3') == _der(server)
    assert server.received == [b'CAPA', b'STLS']


def test_smtp_multi_line_ehlo_with_starttls_last(serve):
    server = serve(fake.smtp(ehlo_lines=(b'250-mail.test', b'250-SIZE 1', b'250-ENHANCEDSTATUSCODES',
                                         b'250-8BITMIME', b'250 STARTTLS')))
    assert _negotiate(server, 'smtp') == _der(server)


@pytest.mark.parametrize('protocol,dialog', [
    ('smtp', fake.smtp(ehlo_lines=(b'250-mail.test', b'250-AUTH PLAIN LOGIN', b'250 8BITMIME'))),
    ('imap', fake.imap(capability=b'* CAPABILITY IMAP4rev1 AUTH=PLAIN')),
    ('pop3', fake.pop3(capa=(b'+OK', b'USER', b'SASL PLAIN', b'.'))),
    ('ftp', fake.ftp(answer=b'502 Command not implemented')),
    ('ldap', fake.ldap(code=2)),
])
def test_a_server_that_does_not_offer_starttls_is_a_clear_typed_error(serve, protocol, dialog):
    server = serve(dialog)
    with pytest.raises(StartTLSError) as err:
        _negotiate(server, protocol)
    assert err.value.reason == 'not_offered'
    assert str(err.value) == f'the server does not offer STARTTLS on {tls_starttls.LABELS[protocol]}'


@pytest.mark.parametrize('protocol,dialog,code', [
    ('smtp', fake.smtp(go_ahead=b'454 4.7.0 TLS not available due to local problem'), '454'),
    ('smtp', fake.smtp(greeting=b'554 5.3.2 no service'), '554'),
    ('imap', fake.imap(answer=b'NO STARTTLS disabled'), 'NO'),
    ('imap', fake.imap(answer=b'\x1b[31mevil OK'), 'unexpected reply'),
    ('pop3', fake.pop3(answer=b'-ERR not now'), '-ERR'),
    ('ldap', fake.ldap(code=52), 'resultCode 52'),
    ('ldap', fake.ldap(message_id=0), 'disconnected'),
    ('ftp', fake.ftp(answer=b'534 Request denied for policy reasons'), '534'),
])
def test_a_refusal_is_a_typed_error_naming_only_the_code(serve, protocol, dialog, code):
    server = serve(dialog)
    with pytest.raises(StartTLSError) as err:
        _negotiate(server, protocol)
    assert err.value.reason == 'refused'
    assert str(err.value) == f'the server refused STARTTLS on {tls_starttls.LABELS[protocol]} ({code})'


def test_cleartext_after_the_go_ahead_is_refused(serve):
    server = serve(fake.smtp(after=b'250 injected\r\n'))
    with pytest.raises(StartTLSError) as err:
        _negotiate(server, 'smtp')
    assert err.value.reason == 'malformed'


# -- bounds and deadline ------------------------------------------------------------------

def test_a_line_without_end_is_cut_by_the_line_bound(serve):
    server = serve(fake.endless_line())
    started = time.monotonic()
    with pytest.raises(StartTLSError) as err:
        _negotiate(server, 'smtp', seconds=3)
    assert str(err.value) == 'SMTP STARTTLS: a reply line is too long'
    assert time.monotonic() - started < 1


def test_lines_without_end_are_cut_by_the_line_count(serve):
    server = serve(fake.endless_lines())
    with pytest.raises(StartTLSError) as err:
        _negotiate(server, 'smtp', seconds=3)
    assert str(err.value) == 'SMTP STARTTLS: the server sent too many reply lines'


def test_bytes_without_limit_are_cut_by_the_byte_bound(monkeypatch, serve):
    monkeypatch.setattr(tls_starttls, 'MAX_LINE', 10 ** 6)
    server = serve(fake.endless_line())
    with pytest.raises(StartTLSError) as err:
        _negotiate(server, 'smtp', seconds=3)
    assert str(err.value) == 'SMTP STARTTLS: the server sent too much data before TLS'


def test_a_server_that_dribbles_ends_at_the_deadline(serve):
    server = serve(fake.dribble())
    started = time.monotonic()
    with pytest.raises(socket.timeout):
        _negotiate(server, 'smtp', seconds=0.5)
    assert time.monotonic() - started < 1.5


def test_a_silent_server_ends_at_the_deadline(serve):
    server = serve(fake.silent(hold=2))
    started = time.monotonic()
    with pytest.raises(socket.timeout):
        _negotiate(server, 'imap', seconds=0.4)
    assert time.monotonic() - started < 1.2


# -- the choice -----------------------------------------------------------------------------

@pytest.mark.parametrize('protocol,port,used', [
    ('auto', 587, 'smtp'), ('auto', 25, 'smtp'), ('auto', 143, 'imap'), ('auto', 110, 'pop3'),
    ('auto', 389, 'ldap'), ('auto', 21, 'ftp'), ('auto', 443, 'tls'), ('auto', 993, 'tls'),
    (None, 587, 'smtp'), ('', 443, 'tls'), ('smtp', 2525, 'smtp'), ('tls', 587, 'tls'), ('LDAP', 1389, 'ldap'),
])
def test_auto_reads_the_port_and_a_manual_choice_wins(protocol, port, used):
    assert resolve_protocol(protocol, port) == used


def test_an_unknown_protocol_is_refused():
    with pytest.raises(ValueError):
        resolve_protocol('smtps', 465)


# -- the discovery probe --------------------------------------------------------------------

@pytest.fixture
def redirect(monkeypatch):
    """Connections to any port of 127.0.0.1 land on the given fake server."""
    real = socket.create_connection

    def _to(server):
        def _connect(address, *a, **kw):
            return real(('127.0.0.1', server.port), *a, **kw)
        monkeypatch.setattr(socket, 'create_connection', _connect)
    return _to


def test_the_probe_reads_a_certificate_behind_starttls_on_auto_587(serve, redirect):
    from services.discovery import DiscoveryService
    server = serve(fake.smtp())
    redirect(server)
    result = DiscoveryService().probe_tls('127.0.0.1', 587, timeout=3)
    assert 'error' not in result, result
    assert result['protocol'] == 'smtp'
    assert result['subject'] == 'CN=starttls.test'


def test_the_probe_stays_direct_on_auto_443(serve, redirect):
    from services.discovery import DiscoveryService
    server = serve(fake.tls_direct())
    redirect(server)
    result = DiscoveryService().probe_tls('127.0.0.1', 443, timeout=3)
    assert 'error' not in result, result
    assert result['protocol'] == 'tls'
    assert server.received == []


@pytest.mark.parametrize('protocol,dialog', [
    ('smtp', fake.smtp()), ('imap', fake.imap()), ('pop3', fake.pop3()), ('ldap', fake.ldap()), ('ftp', fake.ftp()),
])
def test_the_probe_with_a_manual_choice_on_a_custom_port(serve, protocol, dialog):
    from services.discovery import DiscoveryService
    server = serve(dialog)
    result = DiscoveryService().probe_tls('127.0.0.1', server.port, timeout=3, protocol=protocol)
    assert 'error' not in result, result
    assert result['protocol'] == protocol
    assert result['fingerprint_sha256']


def test_the_probe_reports_a_missing_starttls_as_its_own_error(serve):
    from services.discovery import DiscoveryService
    server = serve(fake.smtp(ehlo_lines=(b'250-mail.test', b'250 8BITMIME')))
    result = DiscoveryService().probe_tls('127.0.0.1', server.port, timeout=3, protocol='smtp')
    assert result['error'] == 'the server does not offer STARTTLS on SMTP'
    assert result['error_type'] == 'starttls'
    assert result['protocol'] == 'smtp'


def test_the_probe_negotiation_ends_at_its_timeout(serve):
    from services.discovery import DiscoveryService
    server = serve(fake.dribble())
    started = time.monotonic()
    result = DiscoveryService().probe_tls('127.0.0.1', server.port, timeout=1, protocol='smtp')
    assert result['error_type'] == 'timeout'
    assert time.monotonic() - started < 2.5


# -- the SSL checker ------------------------------------------------------------------------

@pytest.fixture
def loopback_allowed(monkeypatch):
    monkeypatch.setenv('SSRF_ALLOWED_DOMAINS', '127.0.0.1')


def _check(client, port, protocol=None):
    body = {'hostname': '127.0.0.1', 'port': port}
    if protocol is not None:
        body['protocol'] = protocol
    return client.post(URL, data=json.dumps(body), content_type='application/json')


@pytest.mark.parametrize('protocol,dialog', [
    ('smtp', fake.smtp()), ('imap', fake.imap()), ('pop3', fake.pop3()), ('ldap', fake.ldap()), ('ftp', fake.ftp()),
])
def test_the_checker_reads_a_certificate_behind_starttls(auth_client, serve, loopback_allowed, protocol, dialog):
    server = serve(dialog)
    r = _check(auth_client, server.port, protocol)
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data['protocol'] == protocol
    assert data['pem'] == server.cert.public_bytes(serialization.Encoding.PEM).decode()


def test_the_checker_auto_on_587_speaks_smtp(auth_client, serve, loopback_allowed, redirect):
    server = serve(fake.smtp())
    redirect(server)
    r = _check(auth_client, 587)
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['protocol'] == 'smtp'


def test_the_checker_auto_on_443_stays_direct(auth_client, serve, loopback_allowed, redirect):
    server = serve(fake.tls_direct())
    redirect(server)
    r = _check(auth_client, 443)
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['protocol'] == 'tls'


def test_the_checker_says_starttls_is_not_offered(auth_client, serve, loopback_allowed):
    server = serve(fake.smtp(ehlo_lines=(b'250-mail.test', b'250 8BITMIME')))
    r = _check(auth_client, server.port, 'smtp')
    assert r.status_code == 400
    assert r.get_json()['message'] == 'the server does not offer STARTTLS on SMTP'


def test_the_checker_refuses_an_unknown_protocol(auth_client):
    r = _check(auth_client, 443, 'gopher')
    assert r.status_code == 400
    assert 'protocol' in r.get_json()['message']


def test_the_checker_negotiation_counts_in_the_deadline(auth_client, serve, loopback_allowed, monkeypatch):
    import api.v2.tools.ssl_checker as checker
    monkeypatch.setattr(checker, 'CHECK_DEADLINE', 0.6)
    server = serve(fake.dribble())
    started = time.monotonic()
    r = _check(auth_client, server.port, 'smtp')
    assert time.monotonic() - started < 2
    assert r.status_code == 400 and 'timeout' in r.get_json()['message'].lower(), r.data

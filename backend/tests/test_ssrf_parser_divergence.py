"""The host the SSRF guard judges is the host the request joins.

`urlparse` and requests/urllib3 read some authorities differently: with a
backslash before `@`, `urlparse` saw the host after it and urllib3 the one
before it, so the guard vetted one host and the connection went to another.
Three layers close it, each tested on its own: the host is read by the
parser the request goes through, an authority two parsers read differently
is refused, and a connection under a pin goes only to a host that was pinned.
"""
import ipaddress
import socket
import threading

import pytest
import requests

from utils import ssrf_protection
from utils.ssrf_protection import (
    METADATA_REASON, ForbiddenTarget, pin_host, safe_request_get,
    validate_url_not_cloud_metadata,
)

PROXY_VARS = ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
              'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY')


@pytest.fixture(autouse=True)
def no_environment_proxy(monkeypatch):
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def local_server():
    """A TCP server on 127.0.0.1 that counts the connections it accepts and
    answers each with a small HTTP 200."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('127.0.0.1', 0))
    listener.listen(8)
    listener.settimeout(0.2)
    state = {'port': listener.getsockname()[1], 'accepted': 0, 'requests': []}
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except (socket.timeout, OSError):
                continue
            state['accepted'] += 1
            with conn:
                conn.settimeout(1)
                try:
                    state['requests'].append(conn.recv(4096))
                    conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n'
                                 b'Connection: close\r\n\r\nok')
                except OSError:
                    pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield state
    stop.set()
    thread.join(timeout=2)
    listener.close()


# Each form: the host `urlparse` reads is harmless, the host joined is not.
DIVERGENT = [
    'https://169.254.169.254\\@203.0.113.10/dir',
    'https://127.0.0.1:8443\\@203.0.113.10/dir',
    'https://[::1]\\@203.0.113.10/dir',
    'https://2130706433\\@203.0.113.10/dir',
    'https://169.254.169.254\t@203.0.113.10/dir',
]


@pytest.mark.parametrize('url', DIVERGENT)
def test_the_guard_refuses_an_authority_read_two_ways(url):
    with pytest.raises(ValueError):
        validate_url_not_cloud_metadata(url)
    with pytest.raises(ValueError):
        validate_url_not_cloud_metadata(url, allow_loopback=True)


@pytest.mark.parametrize('url', DIVERGENT)
def test_validated_addresses_refuses_it_too(url):
    with pytest.raises(ValueError):
        ssrf_protection.validated_addresses(url, allow_loopback=True)


def test_an_encoded_backslash_is_judged_on_the_host_it_reaches():
    # %5C stays in the userinfo for both parsers: the host joined is the one after `@`
    url = 'https://169.254.169.254%5C@203.0.113.10/dir'
    assert ssrf_protection.request_host_port(url) == ('203.0.113.10', None)
    validate_url_not_cloud_metadata(url)
    with pytest.raises(ForbiddenTarget):
        validate_url_not_cloud_metadata('https://203.0.113.10%5C@169.254.169.254/dir')


@pytest.mark.parametrize('url', [
    'https://2130706433/', 'https://0x7f000001/', 'https://127.1/', 'https://[::1]/',
    'https://[::ffff:169.254.169.254]/',
])
def test_the_other_spellings_of_a_forbidden_address_stay_refused(url):
    with pytest.raises(ValueError):
        validate_url_not_cloud_metadata(url)


# ---------------------------------------------------------------- layer 1

def test_the_host_is_read_by_the_parser_the_request_goes_through(monkeypatch):
    """With the refusal of ambiguous authorities switched off, the guard still
    judges the host urllib3 connects to."""
    monkeypatch.setattr(ssrf_protection, '_refuse_ambiguous', lambda url: None)
    url = 'https://169.254.169.254\\@203.0.113.10/dir'
    assert ssrf_protection.request_host_port(url) == ('169.254.169.254', None)
    with pytest.raises(ForbiddenTarget) as refused:
        validate_url_not_cloud_metadata(url, allow_loopback=True)
    assert refused.value.reason == METADATA_REASON
    with pytest.raises(ForbiddenTarget):
        ssrf_protection.validated_addresses('https://127.0.0.1:8443\\@203.0.113.10/dir')


def test_an_origin_is_compared_on_the_host_joined(monkeypatch):
    # A hop that only looks like the same origin to `urlparse` loses its credentials
    monkeypatch.setattr(ssrf_protection, '_refuse_ambiguous', lambda url: None)
    assert not ssrf_protection._same_origin(
        'https://b.example.test/x', 'https://a.example.test\\@b.example.test/y')
    assert ssrf_protection._same_origin('https://b.example.test/x', 'https://b.example.test/y')


def test_a_percent_encoded_host_is_read_decoded():
    assert ssrf_protection.request_host_port('https://ex%41mple.com:8443/x') == ('example.com', 8443)
    assert ssrf_protection.request_host_port('https://[fd00:ec2::254]/')[0] == 'fd00:ec2::254'


# ---------------------------------------------------------------- layer 2

@pytest.mark.parametrize('url', [
    'https://203.0.113.20\\@203.0.113.10/dir',
    'https://203.0.113.20\t@203.0.113.10/dir',
    'https://203.0.113.20 @203.0.113.10/dir',
    'https://203.0.113.10/a\nb',
])
def test_an_ambiguous_authority_is_refused_even_between_two_harmless_hosts(url):
    with pytest.raises(ValueError) as refused:
        validate_url_not_cloud_metadata(url)
    assert not isinstance(refused.value, ForbiddenTarget)


def test_a_backslash_or_a_space_in_the_path_is_not_an_authority():
    validate_url_not_cloud_metadata('https://203.0.113.10/a\\b c')


# ---------------------------------------------------------------- layer 3

def test_no_connection_leaves_a_pin_for_a_host_that_was_not_pinned(local_server):
    with pin_host('203.0.113.10', ['203.0.113.10']):
        with pytest.raises(ValueError):
            requests.get(f"http://127.0.0.1:{local_server['port']}/", timeout=3)
    assert local_server['accepted'] == 0


def test_the_operator_proxy_is_still_reached_under_a_pin(local_server, monkeypatch):
    monkeypatch.setenv('HTTP_PROXY', f"http://127.0.0.1:{local_server['port']}")
    with pin_host('upstream.example.test', ['203.0.113.10']):
        response = requests.get('http://upstream.example.test/dir', timeout=3)
    assert response.text == 'ok'
    assert local_server['requests'][0].startswith(b'GET http://upstream.example.test/dir')


def test_no_proxy_hosts_are_not_proxies_and_stay_refused_under_a_pin(local_server, monkeypatch):
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    with pin_host('203.0.113.10', ['203.0.113.10']):
        with pytest.raises(ValueError):
            requests.get(f"http://127.0.0.1:{local_server['port']}/", timeout=3)
    assert local_server['accepted'] == 0


def test_an_ipv6_zone_does_not_hide_a_metadata_address():
    import ipaddress
    assert ssrf_protection._forbidden_ip_reason(ipaddress.ip_address('fd00:ec2::254%eth0')) == METADATA_REASON


def test_without_a_pin_connections_are_untouched(local_server):
    assert requests.get(f"http://127.0.0.1:{local_server['port']}/", timeout=3).text == 'ok'


# ---------------------------------------------------------- end to end

@pytest.mark.parametrize('form', [
    'http://127.0.0.1:{port}\\@203.0.113.10/dir',
    'http://127.0.0.1:{port}\t@203.0.113.10/dir',
])
def test_safe_request_get_never_connects_to_the_hidden_host(local_server, form):
    url = form.format(port=local_server['port'])
    with pytest.raises(ValueError):
        safe_request_get(url, timeout=3)
    assert local_server['accepted'] == 0


def test_a_redirect_to_such_a_url_is_not_followed(local_server, monkeypatch):
    first = 'https://93.184.216.34/start'
    real_get = requests.get

    class _Redirect:
        status_code = 302
        headers = {'Location': f"http://127.0.0.1:{local_server['port']}\\@203.0.113.10/dir"}

        def close(self):
            pass

    def get(url, **kwargs):
        if url == first:
            return _Redirect()
        return real_get(url, **kwargs)

    monkeypatch.setattr(requests, 'get', get)
    with pytest.raises(ValueError):
        safe_request_get(first, timeout=3)
    assert local_server['accepted'] == 0


# ------------------------------------------------- metadata before loopback

def test_metadata_wins_over_loopback_inside_one_encoding():
    # Teredo: server 127.0.0.1, client 169.254.169.254 (stored as its complement)
    ip = ipaddress.ip_address('2001:0:7f00:1:0:0:5601:5601')
    assert ip.teredo == (ipaddress.ip_address('127.0.0.1'), ipaddress.ip_address('169.254.169.254'))
    assert ssrf_protection._forbidden_ip_reason(ip) == METADATA_REASON


def test_every_resolved_address_is_judged_and_metadata_wins(monkeypatch):
    def answer(host, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('169.254.169.254', 0))]
    monkeypatch.setattr(ssrf_protection.socket, 'getaddrinfo', answer)
    for check in (validate_url_not_cloud_metadata, ssrf_protection.validated_addresses):
        with pytest.raises(ForbiddenTarget) as refused:
            check('https://mixed.example.test/')
        assert refused.value.reason == METADATA_REASON


# ------------------------------------------------------ https stays https

class _Answer:
    def __init__(self, status_code=200, location=None):
        self.status_code = status_code
        self.headers = {'Location': location} if location else {}

    def close(self):
        pass


def test_keep_https_refuses_a_redirect_to_http(monkeypatch):
    hops = []

    def get(url, **kwargs):
        hops.append(url)
        if url == 'https://93.184.216.34/dir':
            return _Answer(302, 'http://93.184.216.34/dir')
        return _Answer()

    monkeypatch.setattr(requests, 'get', get)
    with pytest.raises(ssrf_protection.InsecureRedirect):
        safe_request_get('https://93.184.216.34/dir', keep_https=True)
    assert hops == ['https://93.184.216.34/dir']
    # Without it, the hop is followed as before
    safe_request_get('https://93.184.216.34/dir')
    assert hops[-1] == 'http://93.184.216.34/dir'

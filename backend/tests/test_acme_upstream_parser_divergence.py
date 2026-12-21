"""The ACME doors judge the host the request joins, not the one `urlparse` reads.

`https://127.0.0.1:8443\\@203.0.113.10/dir` read as 203.0.113.10 for the guard and
reached 127.0.0.1 for the request. ACME also stays on https across redirects
(RFC 8555 §6.1).
"""
import base64
import json
import socket
import threading
import uuid

import pytest
import requests

SETTING = 'acme.client.allow_loopback_upstream'
KEYS = (SETTING, 'acme.client.directory_url', 'acme.proxy.upstream_url')
LABEL = 'parser-divergence-'
PROXY_VARS = ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
              'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY')

HIDDEN = [
    'https://127.0.0.1:8443\\@203.0.113.10/dir',
    'https://169.254.169.254\\@203.0.113.10/dir',
    'https://169.254.169.254\t@203.0.113.10/dir',
    'https://169.254.169.254 @203.0.113.10/dir',
    'https://169.254.169.254\n@203.0.113.10/dir',
]


@pytest.fixture(autouse=True)
def resolver(monkeypatch):
    """Any name resolves to a public test address; no proxy from the environment."""
    import utils.ssrf_protection as ssrf

    def answer(host, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('203.0.113.10', 0))]
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', answer)
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def settings_restored(app):
    from models import db, SystemConfig, AcmeClientAccount
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in KEYS}
    yield
    with app.app_context():
        for k, v in before.items():
            row = SystemConfig.query.filter_by(key=k).first()
            if v is None and row is not None:
                db.session.delete(row)
            elif v is not None:
                if row is None:
                    db.session.add(SystemConfig(key=k, value=v))
                else:
                    row.value = v
        AcmeClientAccount.query.filter(AcmeClientAccount.label.like(f'{LABEL}%')).delete(
            synchronize_session=False)
        db.session.commit()


@pytest.fixture
def local_server():
    """Counts the connections it accepts on 127.0.0.1, answers nothing."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(('127.0.0.1', 0))
    listener.listen(8)
    listener.settimeout(0.2)
    state = {'port': listener.getsockname()[1], 'accepted': 0}
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except (socket.timeout, OSError):
                continue
            state['accepted'] += 1
            conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield state
    stop.set()
    thread.join(timeout=2)
    listener.close()


def _set(app, key, value):
    from models import db, SystemConfig
    with app.app_context():
        row = SystemConfig.query.filter_by(key=key).first()
        if value is None:
            if row is not None:
                db.session.delete(row)
        elif row is None:
            db.session.add(SystemConfig(key=key, value=value))
        else:
            row.value = value
        db.session.commit()


def _post(client, path, body, method='post'):
    return getattr(client, method)(path, data=json.dumps(body), content_type='application/json')


def _create(client, url):
    return _post(client, '/api/v2/acme/client/accounts',
                 {'directory_url': url, 'label': f'{LABEL}{uuid.uuid4().hex[:8]}', 'email': 'ops@example.com'})


def _test_connection(client, url):
    return _post(client, '/api/v2/acme/client/proxy/test-connection', {'url': url})


def _directory_setting(client, url):
    return _post(client, '/api/v2/acme/client/settings', {'directory_url': url}, method='patch')


DOORS = {'create': _create, 'test-connection': _test_connection, 'directory_url': _directory_setting}


@pytest.mark.parametrize('door', sorted(DOORS))
@pytest.mark.parametrize('url', HIDDEN)
@pytest.mark.parametrize('loopback', [False, True])
def test_a_door_refuses_an_authority_read_two_ways(app, auth_client, door, url, loopback, monkeypatch):
    from models import AcmeClientAccount
    fetched = []
    for verb in ('get', 'post', 'head', 'request'):
        monkeypatch.setattr(requests, verb, lambda *a, **kw: fetched.append(a))
    _set(app, SETTING, 'true' if loopback else 'false')
    r = DOORS[door](auth_client, url)
    assert r.status_code == 400, r.data
    assert fetched == []
    with app.app_context():
        assert AcmeClientAccount.query.filter(AcmeClientAccount.label.like(f'{LABEL}%')).count() == 0


def test_account_creation_never_reaches_the_hidden_host(app, auth_client, local_server):
    _set(app, SETTING, 'true')
    r = _create(auth_client, f"https://127.0.0.1:{local_server['port']}\\@203.0.113.10/dir")
    assert r.status_code == 400, r.data
    assert local_server['accepted'] == 0


def test_the_connection_test_never_reaches_the_hidden_host(app, auth_client, local_server):
    _set(app, SETTING, 'false')
    url = f"https://127.0.0.1:{local_server['port']}\\@203.0.113.10/dir"
    r = _test_connection(auth_client, url)
    assert r.status_code == 400, r.data
    assert local_server['accepted'] == 0


class _Answer:
    def __init__(self, status_code=200, location=None, body=None):
        self.status_code = status_code
        self.headers = {'Location': location, 'Replay-Nonce': 'n'} if location else {'Replay-Nonce': 'n'}
        self._body = body or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        pass

    def close(self):
        pass


def test_the_connection_test_does_not_follow_https_to_http(app, auth_client, monkeypatch):
    hops = []

    def get(url, **kw):
        hops.append(url)
        if url.startswith('https://'):
            return _Answer(302, 'http://ca.example.test/dir')
        return _Answer(body={'newNonce': 'x'})
    monkeypatch.setattr(requests, 'get', get)
    r = _test_connection(auth_client, 'https://ca.example.test/dir')
    assert r.status_code != 200, r.data
    assert hops == ['https://ca.example.test/dir']


def test_the_nonce_is_not_fetched_over_http_after_a_redirect(app, monkeypatch):
    from services.acme import outbound
    hops = []

    def head(url, **kw):
        hops.append(url)
        return _Answer(302, 'http://ca.example.test/nonce')
    monkeypatch.setattr(requests, 'head', head)
    with app.app_context():
        with pytest.raises(ValueError, match='https'):
            outbound.fetch_nonce('https://ca.example.test/nonce', timeout=5, verify=True, attempts=1)
    assert hops == ['https://ca.example.test/nonce']


def test_the_client_directory_is_not_fetched_over_http_after_a_redirect(app, monkeypatch):
    from models import db, AcmeClientAccount
    from services.acme.acme_client_service import AcmeClientService
    hops = []

    def get(url, **kw):
        hops.append(url)
        return _Answer(302, 'http://ca.example.test/dir')
    monkeypatch.setattr(requests, 'get', get)
    with app.app_context():
        acct = AcmeClientAccount(directory_url='https://ca.example.test/dir',
                                 label=f'{LABEL}{uuid.uuid4().hex[:8]}', email='ops@example.com')
        db.session.add(acct)
        db.session.commit()
        with pytest.raises(ValueError, match='https'):
            AcmeClientService(account=acct)._fetch_directory()
    assert hops == ['https://ca.example.test/dir']


def test_the_proxy_directory_is_not_fetched_over_http_after_a_redirect(app, monkeypatch):
    from services.acme.acme_proxy_service import AcmeProxyService
    hops = []

    def get(url, **kw):
        hops.append(url)
        return _Answer(302, 'http://ca-proxy.example.test/dir')
    monkeypatch.setattr(requests, 'get', get)
    with app.app_context():
        svc = AcmeProxyService('https://ucm.example/acme/proxy')
        svc.upstream_directory_url = f'https://ca-proxy-{uuid.uuid4().hex[:8]}.example.test/dir'
        with pytest.raises(ValueError, match='https'):
            svc._ensure_directory()
    assert hops == [svc.upstream_directory_url]


def test_a_proxy_id_is_matched_on_the_host_it_reaches(app):
    from services.acme.acme_proxy_service import AcmeProxyService
    with app.app_context():
        svc = AcmeProxyService('https://ucm.example/acme/proxy')
    svc.upstream_directory_url = 'https://ca.example.test/dir'

    def encode(url):
        return base64.urlsafe_b64encode(url.encode()).rstrip(b'=').decode()

    assert svc._decode_proxy_id(encode('https://ca.example.test/order/1')) == 'https://ca.example.test/order/1'
    # Percent-encoded, the same host for the request: it stays the upstream
    assert svc._decode_proxy_id(encode('https://ca.ex%61mple.test/order/1'))
    # urlparse reads ca.example.test, the request would join evil.example.test
    with pytest.raises(ValueError):
        svc._decode_proxy_id(encode('https://evil.example.test\\@ca.example.test/order/1'))


def test_an_http01_redirect_never_reaches_the_hidden_host(local_server, monkeypatch):
    """The ACME server's own fetch: the client names the redirect, the port check
    and the pin read the host the request joins."""
    from services.acme import http01
    real_get = requests.get
    calls = []

    class _Redirect:
        status_code = 302
        headers = {'Location': f"http://127.0.0.1:{local_server['port']}\\@93.184.216.34/x"}

        def close(self):
            pass

    def get(url, **kw):
        calls.append(url)
        return _Redirect() if len(calls) == 1 else real_get(url, **kw)
    monkeypatch.setattr(requests, 'get', get)
    with pytest.raises(ValueError):
        http01.fetch_following_redirects(
            'http://first.example.test/.well-known/acme-challenge/t',
            ('first.example.test', ['93.184.216.34']), allow_private=False, timeout=3)
    assert local_server['accepted'] == 0


def test_an_http01_redirect_port_is_read_as_the_request_reads_it(local_server, monkeypatch):
    """With the ambiguity refusal off, the port check alone refuses the hop to
    127.0.0.1:<port> before any second request is attempted."""
    from services.acme import http01
    from utils import ssrf_protection
    monkeypatch.setattr(ssrf_protection, '_refuse_ambiguous', lambda url: None)
    calls = []

    class _Redirect:
        status_code = 302
        headers = {'Location': f"http://127.0.0.1:{local_server['port']}\\@93.184.216.34/x"}

        def close(self):
            pass

    def get(url, **kw):
        calls.append(url)
        return _Redirect()
    monkeypatch.setattr(requests, 'get', get)
    with pytest.raises(ValueError):
        http01.fetch_following_redirects(
            'http://first.example.test/.well-known/acme-challenge/t',
            ('first.example.test', ['93.184.216.34']), allow_private=True, timeout=3)
    assert len(calls) == 1
    assert local_server['accepted'] == 0

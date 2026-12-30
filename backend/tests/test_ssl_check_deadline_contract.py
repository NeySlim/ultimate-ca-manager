"""The SSL Checker's wait on one silent host is the bound the page's longest time for a list
rests on (#480): `contracts/ssl_check_deadline.json` holds it, this holds the server to it and
`frontend/src/lib/__tests__/sslCheckDeadline.test.js` holds the page to the same number."""
import json
import os
import socket
import types

import pytest

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(_REPO, 'contracts', 'ssl_check_deadline.json')) as _fh:
    SECONDS = json.load(_fh)['seconds_per_host']

URL = '/api/v2/tools/check-ssl'


@pytest.fixture
def silent(monkeypatch):
    """Eight addresses for the name, a clock the waits advance, connections the test answers."""
    import api.v2.tools.ssl_checker as checker
    import utils.ssrf_protection as ssrf
    state = {'now': 1000.0, 'waits': [], 'handshake': [], 'connect': None}

    def _getaddrinfo(host, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (f'203.0.113.{n}', 0)) for n in range(1, 9)]

    def _connect(address, timeout=None, *a, **kw):
        state['waits'].append(timeout)
        return state['connect'](timeout)
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', _getaddrinfo)
    monkeypatch.setattr(checker, 'socket', types.SimpleNamespace(
        create_connection=_connect, timeout=socket.timeout, gaierror=socket.gaierror))
    monkeypatch.setattr(checker, 'monotonic', lambda: state['now'])
    return state


def _check(client):
    return client.post(URL, data=json.dumps({'hostname': 'tls.example.com', 'port': 443}),
                       content_type='application/json')


def test_addresses_that_never_answer_cost_the_contract_seconds(auth_client, silent):
    def _never(timeout):
        silent['now'] += timeout
        raise socket.timeout('timed out')
    silent['connect'] = _never
    r = _check(auth_client)
    assert r.status_code == 400 and 'timeout' in r.get_json()['message'].lower(), r.data
    assert sum(silent['waits']) == pytest.approx(SECONDS)


def test_a_handshake_that_never_comes_gets_what_is_left_of_the_contract_seconds(auth_client, silent):
    class _Socket:
        def settimeout(self, value):
            silent['handshake'].append(value)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _answers_after_three_seconds(timeout):
        silent['now'] += 3
        return _Socket()
    silent['connect'] = _answers_after_three_seconds
    _check(auth_client)
    assert silent['handshake'] == [pytest.approx(SECONDS - 3)]


def test_name_resolution_spends_the_same_contract_seconds(auth_client, silent, monkeypatch):
    import utils.ssrf_protection as ssrf

    def _slow_dns(host, *a, **kw):
        silent['now'] += 4
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (f'203.0.113.{n}', 0)) for n in range(1, 9)]

    def _never(timeout):
        silent['now'] += timeout
        raise socket.timeout('timed out')
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', _slow_dns)
    silent['connect'] = _never
    r = _check(auth_client)
    assert r.status_code == 400, r.data
    assert sum(silent['waits']) == pytest.approx(SECONDS - 4)


def test_a_name_that_never_resolves_ends_at_the_deadline(auth_client, monkeypatch):
    """A resolver that hangs does not hold the request past the deadline (real clock here)."""
    import threading
    import time
    import api.v2.tools.ssl_checker as checker
    import utils.ssrf_protection as ssrf
    released = threading.Event()

    def _hanging_dns(host, *a, **kw):
        released.wait(10)
        raise socket.gaierror('gave up')
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', _hanging_dns)
    monkeypatch.setattr(checker, 'CHECK_DEADLINE', 0.5)
    started = time.monotonic()
    try:
        r = _check(auth_client)
    finally:
        released.set()
    assert time.monotonic() - started < 3
    assert r.status_code == 400 and 'timeout' in r.get_json()['message'].lower(), r.data


def test_lookups_left_running_are_bounded(auth_client, monkeypatch):
    """A lookup that outlived its deadline keeps its slot until it ends: past the bound, the next
    host fails at once with a clear message, and a slot freed serves again."""
    import threading
    import time
    import api.v2.tools.ssl_checker as checker
    import utils.ssrf_protection as ssrf
    released = threading.Event()

    def _hanging_dns(host, *a, **kw):
        released.wait(10)
        raise socket.gaierror('gave up')
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', _hanging_dns)
    monkeypatch.setattr(checker, 'CHECK_DEADLINE', 0.3)
    monkeypatch.setattr(checker, '_PENDING_LOOKUPS', threading.BoundedSemaphore(1))
    try:
        assert 'timeout' in _check(auth_client).get_json()['message'].lower()
        started = time.monotonic()
        r = _check(auth_client)
        assert time.monotonic() - started < 0.2
        assert r.status_code == 503, r.data
        assert 'name resolutions' in r.get_json()['message']
    finally:
        released.set()
    for _ in range(50):
        if checker._PENDING_LOOKUPS.acquire(blocking=False):
            checker._PENDING_LOOKUPS.release()
            break
        time.sleep(0.05)
    r = _check(auth_client)
    assert r.status_code == 400 and 'resolve' in r.get_json()['message'].lower(), r.data

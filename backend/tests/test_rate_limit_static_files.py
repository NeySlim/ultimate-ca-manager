"""The interface's files spend no rate limit; the API, index.html, the guide and the protocols do.

Opening the interface from an address outside the local network fetches a hundred files
or more at once: counted with the API, they left its calls answered 429. Both layers are
checked: the tiered limiter (security.rate_limiter) and Flask-Limiter's default limits.
"""
import copy
import json
import os
import random
import sys
import time
import types

import pytest

from tests.fresh_app import fresh_app

FILES = 150
# More than Flask-Limiter's 200 per minute, the tiered limiter set aside by its whitelist
ROUTE_FILES = 250
INDEX = '<!doctype html>\n<html lang="en"><body><div id="root"></div></body></html>\n'
SWAGGER_FILE = '/flasgger_static/swagger-ui.css'
_STATE = ('_enabled', '_limits_loaded', '_default_limits', '_custom_limits', '_whitelist')


def _public_addr():
    return f'2001:4860:{random.randint(1, 0xfffe):x}::{random.randint(1, 0xfffe):x}'


def _asset_paths():
    paths = [f'/assets/page-{n}-AbC{n}.js' for n in range(ROUTE_FILES)]
    return paths + ['/favicon.ico', '/fonts/inter-latin-400.woff2', SWAGGER_FILE]


@pytest.fixture(scope='module')
def build(tmp_path_factory):
    root = tmp_path_factory.mktemp('rl-static') / 'dist'
    for sub in ('assets', 'fonts', 'guide', 'acme'):
        (root / sub).mkdir(parents=True)
    (root / 'index.html').write_text(INDEX)
    for n in range(ROUTE_FILES):
        (root / 'assets' / f'page-{n}-AbC{n}.js').write_text('export default 1;')
    (root / 'favicon.ico').write_bytes(b'\x00\x00\x01\x00')
    (root / 'fonts' / 'inter-latin-400.woff2').write_bytes(b'wOF2')
    # On disk, yet not files the interface serves: the guide's rule and the ACME protocol answer
    (root / 'guide' / 'cas.html').write_text(INDEX)
    (root / 'acme' / 'directory.json').write_text('{}')
    return root


@pytest.fixture(scope='module')
def limited_app(build):
    """An app as a server starts it, both limiters on, RATE_LIMIT_TRUST_LAN at its default."""
    from app import limiter
    from security.rate_limiter import RateLimitConfig
    import api.ui_routes as ui
    saved = {name: copy.copy(getattr(RateLimitConfig, name)) for name in _STATE}, limiter.initialized
    patch = pytest.MonkeyPatch()
    for name in [key for key in os.environ if key.startswith('RATE_LIMIT_')]:
        patch.delenv(name)
    patch.setattr(ui, 'FRONTEND_DIR', build)
    RateLimitConfig._enabled, RateLimitConfig._limits_loaded, limiter.initialized = None, False, False
    try:
        with fresh_app() as application:
            yield application
    finally:
        patch.undo()
        for name, kept in saved[0].items():
            setattr(RateLimitConfig, name, kept)
        limiter.initialized = saved[1]


@pytest.fixture
def client(limited_app, monkeypatch):
    """A signed-in client at a public address, the tiered limiter's clock stopped (no refill)."""
    rate_limiter = sys.modules['security.rate_limiter']  # the module the app runs, reloaded or not
    now = time.time()
    monkeypatch.setattr(rate_limiter, 'time', types.SimpleNamespace(time=lambda: now))
    addr = _public_addr()
    c = limited_app.test_client()
    c.environ_base['REMOTE_ADDR'] = addr
    r = c.post('/api/v2/auth/login', data=json.dumps({'username': 'admin', 'password': 'changeme123'}),
               content_type='application/json')
    assert r.status_code == 200, r.data
    assert c.get('/api/v2/dashboard/stats').status_code == 200
    c.addr = addr
    return c


def _codes(client, paths):
    return [client.get(path).status_code for path in paths]


def test_the_address_is_not_local():
    from security.rate_limiter import _is_lan_ip
    assert not _is_lan_ip(_public_addr())


def test_files_leave_the_api_its_quota(client):
    paths = _asset_paths()[:FILES - 3] + _asset_paths()[ROUTE_FILES:]
    assert len(paths) == FILES
    assert set(_codes(client, paths)) == {200}
    assert _codes(client, ['/api/v2/dashboard/stats'] * 5) == [200] * 5


def test_files_spend_no_route_limit(client):
    from security.rate_limiter import RateLimitConfig
    RateLimitConfig.add_whitelist(client.addr)  # only Flask-Limiter can refuse
    try:
        assert set(_codes(client, _asset_paths())) == {200}
        assert client.get('/api/v2/dashboard/stats').status_code == 200
    finally:
        RateLimitConfig.remove_whitelist(client.addr)


def test_the_api_stays_limited(client):
    codes = _codes(client, ['/api/v2/dashboard/stats'] * FILES)
    assert 429 in codes and codes[0] == 200


def test_the_api_stays_route_limited(client):
    from security.rate_limiter import RateLimitConfig
    RateLimitConfig.add_whitelist(client.addr)
    try:
        codes = _codes(client, ['/api/v2/dashboard/stats'] * ROUTE_FILES)
    finally:
        RateLimitConfig.remove_whitelist(client.addr)
    assert codes[:150] == [200] * 150 and 429 in codes


NOT_FILES = ['/', '/index.html', '/acme', '/certificates', '/guide/cas.html', '/acme/directory.json',
             '/assets/missing-AbC.js']


@pytest.mark.parametrize('path', NOT_FILES)
def test_what_is_no_interface_file_stays_limited(client, path):
    assert 429 in _codes(client, [path] * FILES), path


@pytest.mark.parametrize('path', NOT_FILES + ['/cgi-bin/pkiclient.exe', '/cdp/missing.crl'])
def test_what_is_no_interface_file_stays_route_limited(client, path):
    from security.rate_limiter import RateLimitConfig
    RateLimitConfig.add_whitelist(client.addr)  # only Flask-Limiter can refuse
    try:
        assert 429 in _codes(client, [path] * ROUTE_FILES), path
    finally:
        RateLimitConfig.remove_whitelist(client.addr)

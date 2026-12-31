"""The session an SSO sign-in opens before anyone is signed in lasts 30 minutes in each store; the session
of an account, or of a sign-in awaiting its second factor, keeps the configured lifetime."""
import pickle
import struct
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from models import db
from models.sso import SSOProvider
from tests.test_static_file_session import _login, frontend, store_app  # noqa: F401 (fixtures)
from utils.session_store import ANONYMOUS_LIFETIME

DAY, ANONYMOUS = 24 * 3600, ANONYMOUS_LIFETIME.total_seconds()


def _lifetimes(application):
    """Seconds each stored session has left, by identifier."""
    iface, now = application.session_interface, time.time()
    kind = application.config['SESSION_TYPE']
    if kind == 'redis':
        return {k.decode().removeprefix(iface.key_prefix): iface.client.ttl(k) for k in iface.client.keys('*')}
    if kind == 'filesystem':
        found = {}
        for path in Path(iface.cache._path).iterdir():
            raw = path.read_bytes()
            if isinstance(value := pickle.loads(raw[4:]), dict):
                found[value.get('sso_state') or value.get('username') or path.name] = struct.unpack('I', raw[:4])[0] - now
        return found
    with application.app_context():
        rows = db.session.execute(db.text('SELECT session_id, expiry FROM flask_sessions')).all()
    return {sid.removeprefix(iface.key_prefix):
            (datetime.fromisoformat(str(expiry)) - datetime.utcnow()).total_seconds() for sid, expiry in rows}


def _left(application, client):
    """What the store leaves to the session of ``client``."""
    sid = client.get_cookie('session').value
    lifetimes = _lifetimes(application)
    if application.config['SESSION_TYPE'] != 'filesystem':
        return lifetimes[sid]
    iface = application.session_interface
    data = iface._retrieve_session_data(iface._get_store_id(sid))
    return lifetimes[data.get('sso_state') or data.get('username')]


@pytest.fixture
def provider(store_app):  # noqa: F811
    with store_app.app_context():
        SSOProvider.query.delete()
        db.session.add(SSOProvider(
            name=f'life-{uuid.uuid4().hex[:6]}', provider_type='oauth2', enabled=True, oauth2_client_id='ucm',
            oauth2_client_secret='secret', oauth2_auth_url='https://idp.example/authorize',
            oauth2_token_url='https://idp.example/token', oauth2_userinfo_url='https://idp.example/userinfo',
            oauth2_issuer='https://idp.example', id_token_verify=True, auto_create_users=True, default_role='viewer'))
        db.session.commit()
    return store_app


def _start(client):
    r = client.get('/api/v2/sso/login/oauth2')
    assert r.status_code == 302, r.data
    return parse_qs(urlsplit(r.headers['Location']).query)['state'][0]


def _back(client, state):
    return client.get('/api/v2/sso/callback/oauth2', query_string={'state': state, 'code': 'c'}).headers['Location']


def test_a_sign_in_begun_at_the_idp_is_kept_half_an_hour(provider):
    client = provider.test_client()
    _start(client)
    assert ANONYMOUS == 1800 and ANONYMOUS - 60 < _left(provider, client) <= ANONYMOUS + 1
    # The return that fails leaves nothing longer behind
    _back(client, 'another')
    assert _left(provider, client) <= ANONYMOUS + 1


def test_a_signed_in_session_keeps_its_day_even_when_it_starts_a_sign_in(provider):
    client = _login(provider)
    assert DAY - 60 < _left(provider, client) <= DAY + 1
    _start(client)
    assert DAY - 60 < _left(provider, client) <= DAY + 1
    assert client.get('/api/v2/account/profile').status_code == 200


def test_the_sign_in_that_follows_gives_the_day_back(provider, monkeypatch):
    from api.v2.sso import login_routes
    sub = f'life-{uuid.uuid4().hex[:8]}'

    class Resp:
        ok, text = True, ''

        def __init__(self, body):
            self.json = lambda: body
    monkeypatch.setattr(login_routes, 'safe_request_post', lambda *a, **k: Resp({'access_token': 'at', 'id_token': 'x.y.z'}))
    monkeypatch.setattr(login_routes, 'safe_request_get', lambda *a, **k: Resp({'sub': sub, 'preferred_username': sub}))
    monkeypatch.setattr(login_routes, 'verify_id_token', lambda *a, **k: {'sub': sub})
    client = provider.test_client()
    assert '/login/sso-complete' in _back(client, _start(client))
    assert DAY - 60 < _left(provider, client) <= DAY + 1


def test_a_sign_in_begun_again_after_its_session_expired_works(provider, monkeypatch):
    """The browser still holds the cookie of the expired session."""
    from datetime import timedelta
    from utils import session_store
    monkeypatch.setattr(session_store, 'ANONYMOUS_LIFETIME', timedelta(seconds=1))
    client = provider.test_client()
    late = _start(client)
    time.sleep(2.1)
    assert 'invalid_state' in _back(client, late)
    monkeypatch.setattr(session_store, 'ANONYMOUS_LIFETIME', ANONYMOUS_LIFETIME)
    assert 'invalid_state' not in _back(client, _start(client))


@pytest.mark.parametrize('data', [{'user_id': 1}, {'pending_2fa_user_id': 1}, {'session_lock': {'at': 'x', 'reason': 'idle'}}])
def test_only_a_session_of_nobody_is_shortened(data):
    from datetime import timedelta
    from auth.session_lock import LOCK_KEY
    from utils.session_store import lifetime_of
    if 'session_lock' in data:
        data = {LOCK_KEY: data['session_lock']}
    day, short = timedelta(days=1), timedelta(minutes=5)
    assert lifetime_of(data, day) == day
    assert lifetime_of({'sso_state': 's'}, day) == ANONYMOUS_LIFETIME
    assert lifetime_of({'sso_state': 's'}, short) == short


def test_every_trace_of_a_sign_in_at_the_idp_lives_as_long(app):
    """The state and nonce of OIDC, the request of SAML with its cookie, and a sign-in test."""
    from flask import Flask
    from api.v2.sso import saml_sp, sign_in_tests
    assert saml_sp.REQUEST_TTL == sign_in_tests.TRANSACTION_TTL == ANONYMOUS_LIFETIME
    response = Flask('cookie').response_class()
    saml_sp.set_request_cookie(response, 'x', 'https://ucm.example.test')
    assert f'Max-Age={int(ANONYMOUS)}' in response.headers['Set-Cookie']

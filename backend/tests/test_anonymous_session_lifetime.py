"""The session an SSO sign-in opens before anyone is signed in lasts 30 minutes in each store; so does
a sign-in awaiting its second factor. The session of an account keeps the configured lifetime."""
import struct
import time
import uuid
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pyotp
import pytest

from models import db
from models.sso import SSOProvider
from tests.test_factor_change_sessions import PG_URL, _drop_session_table_from_metadata, pg_nodes  # noqa: F401 (fixture)
from tests.test_session_lock_and_info import _password_session, _post
from tests.test_session_lock_unlock import PASSWORD, _lock, _next_code, _profile
from tests.test_static_file_session import _login, frontend, store_app  # noqa: F401 (fixtures)
from utils.session_store import SIGN_IN_LIFETIME

pytestmark = pytest.mark.usefixtures('outside_unreachable')

DAY, ANONYMOUS = 24 * 3600, SIGN_IN_LIFETIME.total_seconds()


def _left(application, client):
    """Seconds the store leaves to the session of ``client``."""
    iface, kind = application.session_interface, application.config['SESSION_TYPE']
    store_id = iface._get_store_id(client.get_cookie('session').value)
    if kind == 'redis':
        return iface.client.ttl(store_id)
    if kind == 'filesystem':
        with open(iface.cache._get_filename(store_id), 'rb') as handle:
            return struct.unpack('I', handle.read(4))[0] - time.time()
    with application.app_context():
        expiry = db.session.execute(
            db.text('SELECT expiry FROM flask_sessions WHERE session_id = :sid'), {'sid': store_id}).scalar_one()
    return (datetime.fromisoformat(str(expiry)) - datetime.utcnow()).total_seconds()


def _with_provider(application):
    with application.app_context():
        SSOProvider.query.delete()
        db.session.add(SSOProvider(
            name=f'life-{uuid.uuid4().hex[:6]}', provider_type='oauth2', enabled=True, oauth2_client_id='ucm',
            oauth2_client_secret='secret', oauth2_auth_url='https://idp.example/authorize',
            oauth2_token_url='https://idp.example/token', oauth2_userinfo_url='https://idp.example/userinfo',
            oauth2_issuer='https://idp.example', id_token_verify=True, auto_create_users=True, default_role='viewer'))
        db.session.commit()
    return application


@pytest.fixture
def provider(store_app):  # noqa: F811
    return _with_provider(store_app)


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
    monkeypatch.setattr(session_store, 'SIGN_IN_LIFETIME', timedelta(seconds=1))
    client = provider.test_client()
    late = _start(client)
    time.sleep(2.1)
    assert 'invalid_state' in _back(client, late)
    monkeypatch.setattr(session_store, 'SIGN_IN_LIFETIME', SIGN_IN_LIFETIME)
    assert 'invalid_state' not in _back(client, _start(client))


@pytest.mark.parametrize('data', [{'user_id': 1}, {'user_id': 1, 'must_enroll_2fa': True}, {'session_lock': {'at': 'x', 'reason': 'idle'}}])
def test_only_a_session_not_signed_in_is_shortened(data):
    from datetime import timedelta
    from auth.session_lock import LOCK_KEY
    from utils.session_store import lifetime_of
    if 'session_lock' in data:
        data = {LOCK_KEY: data['session_lock']}
    day, short = timedelta(days=1), timedelta(minutes=5)
    assert lifetime_of(data, day) == day
    assert lifetime_of({'sso_state': 's'}, day) == SIGN_IN_LIFETIME
    assert lifetime_of({'sso_state': 's'}, short) == short
    assert lifetime_of({'pending_2fa_user_id': 1}, day) == SIGN_IN_LIFETIME


def test_every_trace_of_a_sign_in_at_the_idp_lives_as_long(app):
    """The state and nonce of OIDC, the request of SAML with its cookie, and a sign-in test."""
    from flask import Flask
    from api.v2.sso import saml_sp, sign_in_tests
    assert saml_sp.REQUEST_TTL == sign_in_tests.TRANSACTION_TTL == SIGN_IN_LIFETIME
    response = Flask('cookie').response_class()
    saml_sp.set_request_cookie(response, 'x', 'https://ucm.example.test')
    assert f'Max-Age={int(ANONYMOUS)}' in response.headers['Set-Cookie']


def _account(application, factor=None):
    """An account with a password, and a TOTP or a security key when asked."""
    from models import User
    from models.webauthn import WebAuthnCredential
    with application.app_context():
        user = User(username=f'life-{uuid.uuid4().hex[:8]}', email=f'{uuid.uuid4().hex[:8]}@example.test',
                    role='operator', full_name='Lifetime')
        user.set_password(PASSWORD)
        if factor == 'totp':
            user.totp_secret, user.totp_confirmed = pyotp.random_base32(), True
        user.webauthn_2fa = factor == 'webauthn'
        db.session.add(user)
        db.session.flush()
        if factor == 'webauthn':
            db.session.add(WebAuthnCredential(user_id=user.id, credential_id=uuid.uuid4().bytes,
                                              public_key=b'probe', sign_count=0, name='probe'))
        db.session.commit()
        return {'id': user.id, 'username': user.username, 'secret': user.totp_secret}


def _password(application, user):
    client = application.test_client()
    r = _post(client, '/api/v2/auth/login/password', {'username': user['username'], 'password': PASSWORD})
    assert r.status_code == 200, r.data
    return client, r.get_json()['data']


def _whole_day(application, client):
    return DAY - 60 < _left(application, client) <= DAY + 1


def _half_an_hour(application, client):
    return ANONYMOUS - 60 < _left(application, client) <= ANONYMOUS + 1


def test_a_sign_in_awaiting_a_code_is_kept_half_an_hour_then_its_session_a_day(store_app):  # noqa: F811
    user = _account(store_app, 'totp')
    client, data = _password(store_app, user)
    assert data['requires_2fa'] and _half_an_hour(store_app, client)
    assert _post(client, '/api/v2/auth/login/2fa', {'code': '000000'}).status_code == 401
    assert _half_an_hour(store_app, client)
    assert _post(client, '/api/v2/auth/login/2fa', {'code': pyotp.TOTP(user['secret']).now()}).status_code == 200
    assert _whole_day(store_app, client) and _profile(client).status_code == 200


def test_a_sign_in_awaiting_a_security_key_too(store_app, monkeypatch):  # noqa: F811
    from models import User
    from services.webauthn_service import WebAuthnService
    monkeypatch.setattr(WebAuthnService, 'verify_authentication', staticmethod(
        lambda user_id, *a, **k: (True, '', db.session.get(User, user_id))))
    client, data = _password(store_app, _account(store_app, 'webauthn'))
    assert data['methods'] == ['webauthn'] and _half_an_hour(store_app, client)
    assert _post(client, '/api/v2/auth/login/2fa/webauthn/options').status_code == 200
    assert _half_an_hour(store_app, client)
    assert _post(client, '/api/v2/auth/login/2fa/webauthn/verify', {'response': {'id': 'x'}}).status_code == 200
    assert _whole_day(store_app, client) and _profile(client).status_code == 200


def test_a_locked_session_keeps_its_day_while_it_awaits_the_second_factor(store_app):  # noqa: F811
    user = _account(store_app, 'totp')
    client = _password_session(store_app, user)
    _lock(client)
    assert _whole_day(store_app, client)
    r = _post(client, '/api/v2/auth/unlock/password', {'password': PASSWORD})
    assert r.get_json()['data']['requires_2fa'] and _whole_day(store_app, client)
    assert _post(client, '/api/v2/auth/unlock/2fa', {'code': _next_code(user)}).status_code == 200
    assert _whole_day(store_app, client) and _profile(client).status_code == 200


def _awaiting(application, monkeypatch, factor):
    """A locked session whose password is accepted, and the requests of its second factor."""
    from models import User
    from services.webauthn_service import WebAuthnService
    monkeypatch.setattr(WebAuthnService, 'verify_authentication', staticmethod(
        lambda user_id, *a, **k: (True, '', db.session.get(User, user_id))))
    user = _account(application, factor)
    client, _data = _password(application, user)
    if factor == 'totp':
        sent = [('/api/v2/auth/unlock/2fa', {'code': _next_code(user)})]
        first = _post(client, '/api/v2/auth/login/2fa', {'code': pyotp.TOTP(user['secret']).now()})
    else:
        sent = [('/api/v2/auth/unlock/2fa/webauthn/options', {}),
                ('/api/v2/auth/unlock/2fa/webauthn/verify', {'response': {'id': 'x'}})]
        _post(client, '/api/v2/auth/login/2fa/webauthn/options')
        first = _post(client, '/api/v2/auth/login/2fa/webauthn/verify', {'response': {'id': 'x'}})
    assert first.status_code == 200, first.data
    _lock(client)
    _give_password(client)
    return client, sent


def _give_password(client):
    r = _post(client, '/api/v2/auth/unlock/password', {'password': PASSWORD})
    assert r.status_code == 200 and r.get_json()['data']['requires_2fa'], r.data


def _answers(client, sent):
    return [_post(client, url, body) for url, body in sent]


@pytest.mark.parametrize('factor', ['totp', 'webauthn'])
def test_the_password_of_an_unlock_waits_half_an_hour(store_app, monkeypatch, factor):  # noqa: F811
    from datetime import timedelta
    from auth import session_lock
    from utils.datetime_utils import utc_now
    client, sent = _awaiting(store_app, monkeypatch, factor)
    with monkeypatch.context() as patch:
        patch.setattr(session_lock, 'utc_now', lambda: utc_now() + SIGN_IN_LIFETIME + timedelta(seconds=1))
        for r in _answers(client, sent) + _answers(client, sent):
            assert r.status_code == 409 and 'password' in r.get_json()['message'], r.data
        assert _profile(client).status_code == 401 and _whole_day(store_app, client)
        _give_password(client)
        assert {r.status_code for r in _answers(client, sent)} == {200}
    assert _profile(client).status_code == 200


@pytest.mark.parametrize('factor', ['totp', 'webauthn'])
def test_a_little_before_it_still_opens(store_app, monkeypatch, factor):  # noqa: F811
    from datetime import timedelta
    from auth import session_lock
    from utils.datetime_utils import utc_now
    client, sent = _awaiting(store_app, monkeypatch, factor)
    monkeypatch.setattr(session_lock, 'utc_now', lambda: utc_now() + SIGN_IN_LIFETIME - timedelta(minutes=1))
    assert {r.status_code for r in _answers(client, sent)} == {200}


@pytest.mark.parametrize('at', [None, 'never', 5])
def test_a_password_accepted_at_no_known_time_is_asked_again(store_app, monkeypatch, at):  # noqa: F811
    """A session of before the update dates nothing."""
    from auth.session_lock import UNLOCK_2FA_KEY
    client, sent = _awaiting(store_app, monkeypatch, 'totp')
    with client.session_transaction() as data:
        owed = dict(data[UNLOCK_2FA_KEY], at=at)
        data[UNLOCK_2FA_KEY] = {k: v for k, v in owed.items() if v is not None}
    assert [r.status_code for r in _answers(client, sent)] == [409]
    _give_password(client)
    assert [r.status_code for r in _answers(client, sent)] == [200]


@pytest.mark.parametrize('factor', ['totp', 'webauthn'])
def test_locking_again_asks_for_the_password_again(store_app, monkeypatch, factor):  # noqa: F811
    client, sent = _awaiting(store_app, monkeypatch, factor)
    _lock(client)
    assert {r.status_code for r in _answers(client, sent)} == {401}
    assert _profile(client).status_code == 401
    _give_password(client)
    assert {r.status_code for r in _answers(client, sent)} == {200}


def test_a_session_that_must_enroll_a_second_factor_keeps_its_day(store_app):  # noqa: F811
    from models import SystemConfig
    with store_app.app_context():
        SystemConfig.query.filter_by(key='enforce_2fa').delete()
        db.session.add(SystemConfig(key='enforce_2fa', value='true'))
        db.session.commit()
    client, data = _password(store_app, _account(store_app))
    assert data['requires_2fa_enrollment'] and _whole_day(store_app, client)
    secret = _post(client, '/api/v2/account/2fa/enable').get_json()['data']['secret']
    assert _post(client, '/api/v2/account/2fa/confirm', {'code': pyotp.TOTP(secret).now()}).status_code == 200
    assert _whole_day(store_app, client) and _profile(client).status_code == 200


def test_a_second_factor_that_comes_too_late_asks_to_sign_in_again(store_app, monkeypatch):  # noqa: F811
    from datetime import timedelta
    from utils import session_store
    user = _account(store_app, 'totp')
    monkeypatch.setattr(session_store, 'SIGN_IN_LIFETIME', timedelta(seconds=1))
    client, _data = _password(store_app, user)
    time.sleep(2.1)
    r = _post(client, '/api/v2/auth/login/2fa', {'code': pyotp.TOTP(user['secret']).now()})
    assert r.status_code == 401, r.data
    monkeypatch.setattr(session_store, 'SIGN_IN_LIFETIME', SIGN_IN_LIFETIME)
    assert _post(client, '/api/v2/auth/login/password',
                 {'username': user['username'], 'password': PASSWORD}).status_code == 200
    assert _post(client, '/api/v2/auth/login/2fa', {'code': _next_code(user)}).status_code == 200
    assert _whole_day(store_app, client)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL for the two-node test')
def test_the_two_nodes_of_a_cluster_keep_the_same_lifetimes(app, monkeypatch):
    with pg_nodes(monkeypatch) as (first, second, _schema):
        client = _with_provider(first).test_client()
        _start(client)
        assert _half_an_hour(second, client)
        user = _account(first, 'totp')
        client, _data = _password(first, user)
        assert _half_an_hour(second, client)
        other = second.test_client()
        other.set_cookie('session', client.get_cookie('session').value)
        code = pyotp.TOTP(user['secret']).now()
        assert _post(other, '/api/v2/auth/login/2fa', {'code': code}).status_code == 200
        assert _whole_day(first, other) and _profile(other).status_code == 200

"""One read of the fixed settings and one identity check per request, kept on g (I1 to I11).

Nothing outlives the request: the memo is dropped at its teardown, after a write of a setting,
and whenever the credential it was taken for changes.
"""
import hashlib
import json

import pytest
from flask import request, session
from sqlalchemy import event

from auth.unified import AuthManager
from models import SystemConfig, User, db
from models.api_key import APIKey
from tests.own_thread import on_this_thread
from tests.test_session_lifecycle import _cert_login, _login, _sid, make_user  # noqa: F401 (fixture)

HSTS = 'Strict-Transport-Security'


@pytest.fixture(autouse=True)
def _hsts_from_the_database(monkeypatch, app):
    for var in ('UCM_HSTS_ENABLED', 'UCM_HSTS_INCLUDE_SUBDOMAINS', 'UCM_HSTS_MAX_AGE', 'ucm_hsts_enabled',
                'ucm_hsts_include_subdomains', 'ucm_hsts_max_age'):
        monkeypatch.delenv(var, raising=False)
    yield
    with app.app_context():
        SystemConfig.query.filter(SystemConfig.key.in_(
            ['hsts_enabled', 'hsts_include_subdomains', 'hsts_max_age'])).delete(synchronize_session=False)
        db.session.commit()


def _set(app, key, value):
    with app.app_context():
        row = SystemConfig.query.filter_by(key=key).first()
        if row is None:
            db.session.add(SystemConfig(key=key, value=value))
        else:
            row.value = value
        db.session.commit()


class _Statements:
    """Every statement the application's engine runs inside the block."""

    def __init__(self, app):
        with app.app_context():
            self.engine = db.engine
        self.seen = []

    def _listen(self, conn, cursor, statement, parameters, context, executemany):
        self.seen.append((statement, parameters))

    def __enter__(self):
        self._spy = on_this_thread(self._listen)
        event.listen(self.engine, 'before_cursor_execute', self._spy)
        return self

    def __exit__(self, *exc):
        event.remove(self.engine, 'before_cursor_execute', self._spy)

    def on(self, table):
        return [(s, p) for s, p in self.seen if f'FROM {table}' in s or f'UPDATE {table}' in s]


def _signed_in(app, make_user, role='operator'):
    uid, username, _ = make_user(role=role)
    client = app.test_client()
    assert _login(client, username).status_code == 200
    return uid, client


def _api_key(auth_client, permissions=('read:certificates',)):
    r = auth_client.post('/api/v2/account/apikeys', data=json.dumps({
        'name': 'request-memo', 'permissions': list(permissions), 'password': 'changeme123',
    }), content_type='application/json')
    assert r.status_code == 201, r.data
    return r.get_json()['data']['key']


def _key_row(key):
    return APIKey.query.filter_by(key_hash=hashlib.sha256(key.encode()).hexdigest()).one()


def _set_key_active(app, key, active):
    with app.app_context():
        _key_row(key).is_active = active
        db.session.commit()


# I1: one IN read of the fixed settings in a request; the epoch apart (I4)
def test_a_request_reads_the_fixed_settings_in_one_query(app, make_user):
    _uid, client = _signed_in(app, make_user)
    client.get('/api/v2/account/profile')
    with _Statements(app) as spy:
        assert client.get('/api/v2/account/profile').status_code == 200
    from utils.request_settings import FIXED_KEYS
    reads = spy.on('system_config')
    grouped = [s for s, _p in reads if ' IN (' in s]
    one_by_one = [p for s, p in reads if ' IN (' not in s and any(k in repr(p) for k in FIXED_KEYS)]
    epoch = [s for s, p in reads if 'session.restore_epoch' in repr(p)]
    assert len(grouped) == 1, reads
    assert one_by_one == [], reads
    assert len(epoch) == 1, reads


# I1: outside a request, every read goes to the database
def test_outside_a_request_each_read_is_direct(app):
    from utils.request_settings import setting_value
    with app.app_context():
        _set(app, 'hsts_max_age', '600')
        assert setting_value('hsts_max_age') == '600'
        _set(app, 'hsts_max_age', '700')
        assert setting_value('hsts_max_age') == '700'


# I2: a request that writes a setting answers from the value it wrote
def test_patching_hsts_off_answers_without_hsts(app, auth_client):
    assert HSTS in auth_client.get('/api/v2/account/profile').headers
    r = auth_client.patch('/api/v2/settings/general', data=json.dumps({'hsts_enabled': False}),
                          content_type='application/json')
    assert r.status_code == 200, r.data
    assert HSTS not in r.headers
    assert HSTS not in auth_client.get('/api/v2/account/profile').headers


# I3: dropped at the teardown, even when the requests share an outer application context
def test_the_settings_do_not_outlive_their_request(app):
    with app.app_context():
        client = app.test_client()
        assert HSTS in client.get('/api/v2/health').headers
        row = SystemConfig.query.filter_by(key='hsts_enabled').first()
        if row is None:
            db.session.add(SystemConfig(key='hsts_enabled', value='false'))
        else:
            row.value = 'false'
        db.session.commit()
        assert HSTS not in client.get('/api/v2/health').headers


def test_a_stale_session_then_a_valid_certificate_signs_in_by_certificate(app, make_user, monkeypatch):
    """The identity a request proved is gone at its teardown: in one outer application
    context, the next request with the same cookie, now stale, is signed in by its certificate."""
    import middleware.mtls_middleware as mtls_middleware
    from services.mtls_auth_service import MTLSAuthService
    uid, client = _signed_in(app, make_user)
    before = _sid(client)
    with app.app_context():
        assert client.get('/api/v2/account/profile').status_code == 200
        db.session.get(User, uid).end_sessions()
        db.session.commit()
        monkeypatch.setattr(MTLSAuthService, 'is_mtls_enabled', staticmethod(lambda: True))
        monkeypatch.setattr(mtls_middleware, '_extract_certificate', lambda: {'serial': '0a'})
        _cert_login(monkeypatch, app, uid)
        r = client.get('/api/v2/auth/verify')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['auth_method'] == 'certificate'
    assert _sid(client) != before


# I4: a memo taken before the maintenance gate (mTLS middleware) is never served once a
# restore or maintenance window is open: require_auth checks against the database again
@pytest.mark.parametrize('change', [
    'UPDATE users SET active = :off WHERE id = :uid',
    'UPDATE users SET session_version = session_version + 1 WHERE id = :uid',
], ids=['deactivated', 'session_version'])
def test_a_kept_identity_is_not_served_through_a_gate(app, make_user, monkeypatch, change):
    import utils.sqlite_wait as sqlite_wait
    from sqlalchemy import text
    from auth import restore_hold
    from auth.unified import require_auth
    uid, client = _signed_in(app, make_user)
    remembered = []
    monkeypatch.setattr(restore_hold, 'remember', lambda result: remembered.append(result))
    with _session_request(app, client):
        assert AuthManager().authenticate_request(request) is not None
        db.session.execute(text(change), {'uid': uid, 'off': False})
        db.session.commit()
        monkeypatch.setattr(sqlite_wait, 'window', lambda: 'gate')
        answer = require_auth()(lambda: 'served')()
    assert answer != 'served'
    assert remembered == []


def test_a_memo_taken_in_a_gate_is_not_served_after_it(app, make_user, monkeypatch):
    import utils.sqlite_wait as sqlite_wait
    from sqlalchemy import text
    from auth import restore_hold
    from auth.unified import require_auth
    uid, client = _signed_in(app, make_user)
    monkeypatch.setattr(restore_hold, 'remember', lambda result: None)
    with _session_request(app, client):
        monkeypatch.setattr(sqlite_wait, 'window', lambda: 'gate')
        assert AuthManager().authenticate_request(request) is not None
        db.session.execute(text('UPDATE users SET active = :off WHERE id = :uid'),
                           {'uid': uid, 'off': False})
        db.session.commit()
        monkeypatch.setattr(sqlite_wait, 'window', lambda: None)
        assert require_auth()(lambda: 'served')() != 'served'


def test_a_kept_identity_is_not_served_through_a_cluster_maintenance(app, make_user, monkeypatch):
    from sqlalchemy import text
    from auth import restore_hold
    from auth.unified import require_auth
    from services import cluster_maintenance

    class Draining:
        row = {'reason': 'restore', 'phase': 'draining', 'token': 't'}

        def active(self):
            return True
    uid, client = _signed_in(app, make_user)
    monkeypatch.setattr(restore_hold, 'remember', lambda result: None)
    with _session_request(app, client):
        assert AuthManager().authenticate_request(request) is not None
        db.session.execute(text('UPDATE users SET active = :off WHERE id = :uid'),
                           {'uid': uid, 'off': False})
        db.session.commit()
        monkeypatch.setattr(cluster_maintenance, 'current', lambda refresh=True: Draining())
        assert require_auth()(lambda: 'served')() != 'served'


# I5: a grouped read that fails falls back key by key, as each reader did
def test_an_unreadable_grouped_read_falls_back_per_key(app, monkeypatch):
    class Broken:
        def __get__(self, obj, owner):
            raise RuntimeError('database is locked')
    from utils.hsts import build_hsts_header
    from utils.public_endpoints import get_admin_base_url
    with app.test_request_context('/api/v2/health'), monkeypatch.context() as patched:
        patched.setattr(SystemConfig, 'query', Broken())
        assert build_hsts_header() is None
        assert AuthManager.session_limits() == (86400, 28800)
        assert get_admin_base_url() is None


def _session_request(app, client, path='/api/v2/account/profile', **kw):
    return app.test_request_context(path, headers={'Cookie': f'session={_sid(client)}'}, **kw)


# I6 and I11: one check per credential, last_activity written once
def test_a_session_is_checked_once_per_request(app, make_user, monkeypatch):
    _uid, client = _signed_in(app, make_user)
    calls = []
    real = AuthManager.verify_session

    def counted(self):
        calls.append(1)
        return real(self)
    monkeypatch.setattr(AuthManager, 'verify_session', counted)
    assert client.get('/api/v2/account/profile').status_code == 200
    assert len(calls) == 1


def test_a_key_with_a_cookie_is_checked_and_recorded_once(app, auth_client):
    key = _api_key(auth_client)
    auth_client.get('/api/v2/certificates/stats', headers={'X-API-Key': key})
    with _Statements(app) as spy:
        r = auth_client.get('/api/v2/certificates/stats', headers={'X-API-Key': key})
    assert r.status_code == 200, r.data
    looked_up = [s for s, _p in spy.seen if 'FROM api_keys' in s and 'api_keys.key_hash =' in s]
    recorded = [s for s, _p in spy.seen if s.lstrip().startswith('UPDATE api_keys')]
    assert len(looked_up) == 1, looked_up
    assert len(recorded) == 1, recorded


# I7: only a success is kept
def test_a_refused_key_is_checked_again(app, auth_client):
    key = _api_key(auth_client)
    _set_key_active(app, key, False)
    try:
        with app.test_request_context('/api/v2/certificates/stats', headers={'X-API-Key': key}):
            assert AuthManager().authenticate_request(request) is None
            _key_row(key).is_active = True
            db.session.commit()
            assert AuthManager().authenticate_request(request) is not None
    finally:
        _set_key_active(app, key, True)


# I8: the gate of a restore checks against the database, whatever the request kept
def test_the_restore_recheck_goes_to_the_database(app, auth_client, monkeypatch):
    import utils.sqlite_wait as sqlite_wait
    from auth import restore_hold
    key = _api_key(auth_client)
    outcome = []
    monkeypatch.setattr(restore_hold, 'remember', lambda result: outcome.append('remembered'))
    monkeypatch.setattr(restore_hold, 'forget', lambda: outcome.append('forgotten'))
    try:
        with app.test_request_context('/api/v2/system/jobs/1', headers={'X-API-Key': key}):
            assert AuthManager().authenticate_request(request) is not None
            _key_row(key).is_active = False
            db.session.commit()
            monkeypatch.setattr(sqlite_wait, 'window', lambda: 'gate')
            assert restore_hold.recheck() is True
    finally:
        _set_key_active(app, key, True)
    assert outcome == ['forgotten']


# I8 and I9: a cleared or locked session never matches what the request kept
def test_a_cleared_session_is_checked_again(app, make_user):
    uid, client = _signed_in(app, make_user)
    with _session_request(app, client):
        assert AuthManager().authenticate_request(request) is not None
        session.clear()
        session['user_id'] = uid
        assert AuthManager().authenticate_request(request) is None


def test_a_locked_session_opens_nothing_even_after_a_check(app, make_user):
    from auth.session_lock import LOCK_KEY
    _uid, client = _signed_in(app, make_user)
    with _session_request(app, client):
        assert AuthManager().authenticate_request(request) is not None
        session[LOCK_KEY] = {'at': '2026-01-01T00:00:00', 'reason': 'manual'}
        assert AuthManager().authenticate_request(request) is None


# I9: what require_auth checks after the identity still runs on a kept one
def test_permissions_are_checked_on_a_kept_identity(app, make_user, monkeypatch):
    _uid, client = _signed_in(app, make_user, role='viewer')
    calls = []
    real = AuthManager.verify_session

    def counted(self):
        result = real(self)
        calls.append(result['permissions'] if result else None)
        return result
    monkeypatch.setattr(AuthManager, 'verify_session', counted)
    assert client.get('/api/v2/webhooks').status_code == 403
    # One database check (the middleware's); require_auth judged the identity it kept
    assert len(calls) == 1 and 'read:settings' not in calls[0], calls


# I10: a refused key never falls back on the session
def test_a_refused_key_never_falls_back_on_the_cookie(app, make_user):
    _uid, client = _signed_in(app, make_user)
    assert client.get('/api/v2/account/profile').status_code == 200
    r = client.get('/api/v2/account/profile', headers={'X-API-Key': 'ucm_ak_not-a-key'})
    assert r.status_code == 401


# B2: an authentication loads no SSO identity; a listing of accounts loads them in one query
def test_an_authenticated_request_loads_no_sso_identity(app, make_user):
    _uid, client = _signed_in(app, make_user)
    client.get('/api/v2/certificates/stats')
    with _Statements(app) as spy:
        assert client.get('/api/v2/certificates/stats').status_code == 200
    assert spy.on('user_sso_identities') == []


def test_writing_an_account_loads_no_sso_identity(app, make_user):
    """A login's write of last_login: the flush leaves an unloaded collection unloaded."""
    from utils.datetime_utils import utc_now
    uid, _username, _ = make_user()
    with app.app_context():
        user = db.session.get(User, uid)
        with _Statements(app) as spy:
            user.last_login = utc_now()
            db.session.commit()
    assert any(s.lstrip().startswith('UPDATE users') for s, _p in spy.seen), spy.seen
    assert spy.on('user_sso_identities') == []


def test_a_change_of_identities_through_the_account_sets_its_flag(app, make_user):
    from models import UserSSOIdentity
    uid, _username, _ = make_user()
    with app.app_context():
        user = db.session.get(User, uid)
        user.sso_identities.append(
            UserSSOIdentity(orphan_of='oauth2:https://idp.flag.example', external_id=f'sub-{uid}'))
        db.session.commit()
        db.session.expire_all()
        user = db.session.get(User, uid)
        assert user.has_sso_identity is True
        user.sso_identities.clear()
        db.session.commit()
        db.session.expire_all()
        assert db.session.get(User, uid).has_sso_identity is False


def test_the_account_list_loads_identities_in_one_query(app, auth_client, make_user):
    for _ in range(3):
        make_user()
    auth_client.get('/api/v2/users')
    with _Statements(app) as spy:
        r = auth_client.get('/api/v2/users')
    assert r.status_code == 200, r.data
    assert len(r.get_json()['data']) >= 4
    assert all('sso_identities' in user for user in r.get_json()['data'])
    assert len(spy.on('user_sso_identities')) == 1, spy.on('user_sso_identities')


def test_deleting_an_account_removes_its_identities(app, make_user):
    """Not left to ON DELETE CASCADE, which SQLite without foreign keys does not run."""
    from models import UserSSOIdentity
    uid, _username, _ = make_user()
    with app.app_context():
        user = db.session.get(User, uid)
        user.sso_identities.append(
            UserSSOIdentity(orphan_of='oauth2:https://idp.memo.example', external_id=f'sub-{uid}'))
        db.session.commit()
        db.session.expire_all()
        db.session.delete(db.session.get(User, uid))
        db.session.commit()
        assert UserSSOIdentity.query.filter_by(user_id=uid).count() == 0

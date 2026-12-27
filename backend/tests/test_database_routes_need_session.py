"""Testing, switching and migrating the database need a signed-in session.

Switching and migrating copy the whole database to the URL given and point the
instance at it: the session proves its holder again (password, or authenticator
code for an account without one), after the cheap refusals and before the lock.
"""
import contextlib
import json

import pyotp
import pytest

from models import User, db

PASSWORD = 'TestPass123!'
TARGET = 'postgresql://ucm@db.example:5432/ucm'
ROUTES = ['/api/v2/database/test', '/api/v2/database/switch', '/api/v2/database/migrate']
WITH_PROOF = ROUTES[1:]


def _post(client, url, body=None, **kw):
    return client.post(url, data=json.dumps(body or {}), content_type='application/json', **kw)


def _signed_in(app, create_user, username, role='admin'):
    create_user(username=username, role=role)
    client = app.test_client()
    r = _post(client, '/api/v2/auth/login', {'username': username, 'password': PASSWORD})
    assert r.status_code == 200, r.data
    return client


def _reauth(r):
    return ((r.get_json() or {}).get('details') or {}).get('reauth')


@pytest.fixture(scope='module')
def admin(app, create_user):
    """An administrator of this file's own: failed password checks count per account."""
    return _signed_in(app, create_user, 'db_routes_admin')


@pytest.fixture(scope='module')
def keys(admin):
    made = {}
    for name, scopes in (('star', ['*']), ('settings', ['admin:settings'])):
        r = _post(admin, '/api/v2/account/apikeys',
                  {'password': PASSWORD, 'name': f'db-routes-{name}', 'permissions': scopes})
        assert r.status_code == 201, r.data
        made[name] = r.get_json()['data']
    yield {name: key['key'] for name, key in made.items()}
    for key in made.values():
        admin.delete(f"/api/v2/account/apikeys/{key['id']}")
        admin.delete(f"/api/v2/account/apikeys/{key['id']}")


@pytest.fixture
def calls(monkeypatch):
    """Every step that reaches the target, the configuration or the service, recorded and
    answered as a success, so a granted request runs the route to its end on nothing real."""
    import api.v2.database as routes
    seen = []

    def spy(name, result):
        def record(*args, **kwargs):
            seen.append(name)
            return result
        return record

    monkeypatch.setattr(routes, 'is_docker', lambda: False)
    monkeypatch.setattr(routes, 'pending_switch_refusal', lambda: None)
    monkeypatch.setattr(routes.svc, 'test_connection', spy('test_connection', (True, 'ok')))
    monkeypatch.setattr(routes.svc, 'bootstrap_auth_to_target', spy('bootstrap', (True, 'ok', {})))
    monkeypatch.setattr(routes.svc, 'migrate_data', spy('migrate_data', (True, 'ok', {'tables': 1})))
    monkeypatch.setattr(routes.svc, 'persist_database_url_with_backup', spy('persist', (True, 'ok', None)))
    monkeypatch.setattr(routes, 'restart_ucm_service', spy('restart', (True, 'restarting')))
    monkeypatch.setattr(routes, 'mark_switch_pending', spy('mark_pending', None))
    real_lock = routes.database_migration_lock

    @contextlib.contextmanager
    def lock(*args, **kwargs):
        seen.append('lock')
        with real_lock(*args, **kwargs):
            yield
    monkeypatch.setattr(routes, 'database_migration_lock', lock)
    return seen


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize('key', ['star', 'settings'])
def test_an_api_key_is_refused(app, keys, calls, key, route):
    """Even a `*` key, even with the password in the body."""
    r = _post(app.test_client(), route, {'database_url': TARGET, 'password': PASSWORD},
              headers={'X-API-Key': keys[key]})
    assert r.status_code == 403, r.data
    assert 'interactive session' in r.get_json()['message']
    assert calls == []


@pytest.mark.parametrize('route', WITH_PROOF)
def test_a_session_without_its_password_is_refused(admin, calls, route):
    r = _post(admin, route, {'database_url': TARGET})
    assert r.status_code == 403, r.data
    assert _reauth(r) == 'password'
    assert calls == []


@pytest.mark.parametrize('route', WITH_PROOF)
def test_a_wrong_password_is_refused(admin, calls, route):
    r = _post(admin, route, {'database_url': TARGET, 'password': 'not-the-password'})
    assert r.status_code == 403, r.data
    assert r.get_json()['message'] == 'Invalid password'
    assert calls == []


def test_the_password_lets_the_switch_go_on(admin, calls):
    r = _post(admin, '/api/v2/database/switch', {'database_url': TARGET, 'password': PASSWORD})
    assert r.status_code == 200, r.data
    assert calls == ['lock', 'test_connection', 'bootstrap', 'persist', 'restart', 'mark_pending']


def test_the_password_lets_the_migration_go_on(admin, calls):
    r = _post(admin, '/api/v2/database/migrate', {'database_url': TARGET, 'password': PASSWORD})
    assert r.status_code == 200, r.data
    assert calls == ['lock', 'migrate_data', 'persist', 'restart', 'mark_pending']


def test_the_connection_test_asks_no_password(admin, calls):
    r = _post(admin, '/api/v2/database/test', {'database_url': TARGET})
    assert r.status_code == 200, r.data
    assert calls == ['test_connection']


def test_failed_password_checks_lock_the_proof_not_the_login(app, create_user, calls, monkeypatch):
    # Another file on the same database may have changed the stored threshold
    monkeypatch.setattr('api.v2.auth_methods._get_2fa_lockout_settings', lambda: (5, 900))
    client = _signed_in(app, create_user, 'db_routes_bounded')
    for _ in range(5):
        r = _post(client, WITH_PROOF[0], {'database_url': TARGET, 'password': 'wrong'})
        assert r.status_code == 403, r.data
    r = _post(client, WITH_PROOF[0], {'database_url': TARGET, 'password': PASSWORD})
    assert r.status_code == 429, r.data
    assert calls == []
    r = _post(app.test_client(), '/api/v2/auth/login',
              {'username': 'db_routes_bounded', 'password': PASSWORD})
    assert r.status_code == 200, r.data


@pytest.fixture
def provider_only(app, create_user):
    """An administrator its provider alone opens: no local password."""
    from api.v2.sso.account_state import SSO_NO_PASSWORD

    def _make(username, totp=False):
        client = _signed_in(app, create_user, username)
        secret = pyotp.random_base32() if totp else None
        with app.app_context():
            user = User.query.filter_by(username=username).first()
            user.password_hash = SSO_NO_PASSWORD
            user.totp_secret, user.totp_confirmed = secret, bool(totp)
            user.totp_last_step = None
            db.session.commit()
        return client, secret
    return _make


def test_an_administrator_without_password_nor_code_cannot_switch(provider_only, calls):
    client, _ = provider_only('db_routes_sso_bare')
    for route in WITH_PROOF:
        r = _post(client, route, {'database_url': TARGET, 'password': PASSWORD, 'code': '123456'})
        assert r.status_code == 403, (route, r.data)
        assert _reauth(r) == 'none', (route, r.data)
    assert calls == []
    assert _post(client, ROUTES[0], {'database_url': TARGET}).status_code == 200


def test_a_cheap_refusal_spends_no_authenticator_code(provider_only, calls, monkeypatch):
    """The code is checked after the refusals that cost nothing and before the lock."""
    import api.v2.database as routes
    client, secret = provider_only('db_routes_sso_totp', totp=True)
    code = pyotp.TOTP(secret).now()

    r = _post(client, '/api/v2/database/migrate', {'code': code})
    assert r.status_code == 400, r.data  # no database_url
    monkeypatch.setattr(routes, 'pending_switch_refusal', lambda: 'A switch has not restarted yet')
    for route in WITH_PROOF:
        r = _post(client, route, {'database_url': TARGET, 'code': code})
        assert r.status_code == 409, (route, r.data)
    monkeypatch.setattr(routes, 'pending_switch_refusal', lambda: None)
    monkeypatch.setattr(routes, 'is_docker', lambda: True)
    r = _post(client, '/api/v2/database/switch', {'database_url': TARGET, 'code': code})
    assert r.status_code == 400, r.data  # not in a container
    monkeypatch.setattr(routes, 'is_docker', lambda: False)
    assert calls == []

    r = _post(client, '/api/v2/database/migrate', {'database_url': TARGET, 'code': code})
    assert r.status_code == 200, r.data
    # A code counts once
    r = _post(client, '/api/v2/database/switch', {'database_url': TARGET, 'code': code})
    assert r.status_code == 403 and _reauth(r) == 'code', r.data

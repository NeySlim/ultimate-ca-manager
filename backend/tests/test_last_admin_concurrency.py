"""Two administrators demoting each other at once never leave none.

Each guard counts the other administrators, then writes. Without a lock global to the
administrators, both counts run before either write commits and both demotions pass.
A barrier after the count forces that interleaving: under the lock the second count waits
for the first commit, so the barrier times out and the second request sees the first change.
Each backend gets a database of its own with real concurrent connections.
"""
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, event, text

from models import User, db
from models.sso import SSOProvider
from tests.test_backup_cross_installation import _bound_to

PG_URL = os.getenv('UCM_TEST_APP_PG_URL') or os.getenv('UCM_TEST_PG_URL')
PASSWORD = 'Last-Admin-Race-1!'
BARRIER_SECONDS = 2.0


@contextmanager
def _database(backend, tmp_path):
    if backend == 'sqlite':
        path = tmp_path / 'last-admin.db'
        conn = sqlite3.connect(path)
        conn.execute('PRAGMA journal_mode=WAL')  # as installed: readers never wait on the writer
        conn.close()
        yield f'sqlite:///{path}'
        return
    schema = f'last_admin_{uuid.uuid4().hex[:8]}'
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    sep = '&' if '?' in PG_URL else '?'
    try:
        yield f'{PG_URL}{sep}options=-csearch_path%3D{schema}'
    finally:
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture(params=[
    'sqlite',
    pytest.param('postgresql', marks=[
        pytest.mark.postgres,
        pytest.mark.skipif(not PG_URL, reason='UCM_TEST_APP_PG_URL not set')]),
])
def bound(app, request, tmp_path):
    """The application on a database of its own; yields its engine."""
    if request.param == 'sqlite' and app.config.get('DATABASE_TYPE') == 'postgresql':
        pytest.skip('the application runs on PostgreSQL in this step')
    with _database(request.param, tmp_path) as url, \
            _bound_to(app, url, is_postgresql=request.param == 'postgresql') as engine:
        yield engine


@contextmanager
def _counts_meet(engine):
    """Every count of the other administrators waits, after it ran, for the other request's."""
    barrier = threading.Barrier(2)

    def after(_conn, _cursor, statement, *_args):
        flat = ' '.join(statement.lower().split())
        if flat.startswith('select count(') and 'users.role' in flat and 'users.id !=' in flat:
            try:
                barrier.wait(BARRIER_SECONDS)
            except threading.BrokenBarrierError:
                pass

    event.listen(engine, 'after_cursor_execute', after)
    try:
        yield
    finally:
        event.remove(engine, 'after_cursor_execute', after)


def _together(*calls):
    results, errors = [None] * len(calls), []

    def run(i, call):
        try:
            results[i] = call()
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == [], errors
    return results


def _active_admins(app):
    with app.app_context():
        names = sorted(u.username for u in User.query.filter_by(role='admin', active=True))
        db.session.remove()
        return names


def _accounts(app, names, **extra):
    with app.app_context():
        ids = []
        for name in names:
            user = User(username=name, email=f'{name}@example.test', role='admin', active=True,
                        **extra)
            if 'password_hash' not in extra:
                user.set_password(PASSWORD)
            db.session.add(user)
            db.session.flush()
            ids.append(user.id)
        db.session.commit()
        db.session.remove()
        return ids


def _signed_in(app, name):
    client = app.test_client()
    r = client.post('/api/v2/auth/login', json={'username': name, 'password': PASSWORD})
    assert r.status_code == 200, r.data
    token = (r.get_json().get('data') or {}).get('csrf_token')
    client.environ_base['HTTP_X_CSRF_TOKEN'] = token or ''
    return client


def test_two_admins_demoting_each_other_keep_one(app, bound):
    a, b = _accounts(app, ['race-a', 'race-b'])
    ca, cb = _signed_in(app, 'race-a'), _signed_in(app, 'race-b')
    with _counts_meet(bound):
        ra, rb = _together(lambda: ca.put(f'/api/v2/users/{b}', json={'role': 'viewer'}),
                           lambda: cb.put(f'/api/v2/users/{a}', json={'role': 'viewer'}))
    assert sorted([ra.status_code, rb.status_code]) == [200, 409], (ra.data, rb.data)
    assert len(_active_admins(app)) == 1


def test_two_admins_disabling_each_other_keep_one(app, bound):
    a, b = _accounts(app, ['race-a', 'race-b'])
    ca, cb = _signed_in(app, 'race-a'), _signed_in(app, 'race-b')
    with _counts_meet(bound):
        ra, rb = _together(lambda: ca.patch(f'/api/v2/users/{b}/toggle'),
                           lambda: cb.put(f'/api/v2/users/{a}', json={'active': False}))
    assert sorted([ra.status_code, rb.status_code]) == [200, 409], (ra.data, rb.data)
    assert len(_active_admins(app)) == 1


def test_the_lock_comes_before_the_write_of_a_pending_change(app, bound):
    """A field changed before the guard is not flushed ahead of the lock: its row lock
    taken first would wait in reverse of a deletion, which locks the set then the row."""
    _a, b = _accounts(app, ['order-a', 'order-b'])
    client = _signed_in(app, 'order-a')
    seen = []

    def before(_conn, _cursor, statement, *_args):
        seen.append(' '.join(statement.split()))

    event.listen(bound, 'before_cursor_execute', before)
    try:
        r = client.put(f'/api/v2/users/{b}', json={'full_name': 'Renamed', 'role': 'viewer'})
    finally:
        event.remove(bound, 'before_cursor_execute', before)
    assert r.status_code == 200, r.data
    lock = next(i for i, s in enumerate(seen) if 'pg_advisory_xact_lock' in s or 'WHERE 1 = 0' in s)
    write = next(i for i, s in enumerate(seen) if s.startswith('UPDATE users SET') and 'full_name' in s)
    assert lock < write


def test_two_admins_deleting_each_other_keep_one(app, bound):
    a, b = _accounts(app, ['race-a', 'race-b'])
    ca, cb = _signed_in(app, 'race-a'), _signed_in(app, 'race-b')
    with _counts_meet(bound):
        ra, rb = _together(lambda: ca.delete(f'/api/v2/users/{b}'),
                           lambda: cb.post('/api/v2/users/bulk/delete', json={'ids': [a]}))
    assert len(_active_admins(app)) == 1, (ra.data, rb.data)
    refused = [r for r in (ra, rb) if r.status_code == 409
               or 'last active admin' in json.dumps((r.get_json() or {}).get('data'))]
    assert len(refused) == 1, (ra.data, rb.data)


def test_two_admins_demoted_by_the_sso_sync_at_once_keep_one(app, bound, monkeypatch):
    from api.v2.sso import ldap_routes
    with app.app_context():
        provider = SSOProvider(name='race-ldap', provider_type='ldap', enabled=True,
                               ldap_server='ldap.example.test', ldap_base_dn='dc=example',
                               auto_create_users=False, default_role='viewer',
                               role_mapping=json.dumps({'pki-users': 'viewer'}),
                               sync_role_on_login=True)
        db.session.add(provider)
        db.session.commit()
        pid = provider.id
        db.session.remove()
    _accounts(app, ['sso-a', 'sso-b'], password_hash='!SSO_NO_PASSWORD!')
    with app.app_context():
        from tests.sso_identity_support import attach
        for name in ('sso-a', 'sso-b'):
            attach(name, pid, f'uid-{name}')
        db.session.commit()
        db.session.remove()
    monkeypatch.setattr(ldap_routes, '_ldap_authenticate_user',
                        lambda _p, username, _pw, before_bind=None: (
                            {'username': username, 'uid': f'uid-{username}', 'groups': ['pki-users'],
                             'dn': f'uid={username},dc=example', 'email': f'{username}@example.test'},
                            None))

    def login(name):
        return lambda: app.test_client().post('/api/v2/sso/ldap/login', json={
            'username': name, 'password': 'pw', 'provider_id': pid})

    with _counts_meet(bound):
        ra, rb = _together(login('sso-a'), login('sso-b'))
    assert (ra.status_code, rb.status_code) == (200, 200), (ra.data, rb.data)
    assert len(_active_admins(app)) == 1


@pytest.mark.parametrize('change', [{}, {'role': 'operator'}, {'active': False}])
def test_an_update_beaten_to_an_email_gets_409_with_a_role_change_too(app, auth_client, monkeypatch, change):
    """The read under the administrators' lock must not flush the new e-mail ahead of the commit."""
    import uuid
    import api.v2.users.crud as crud
    email = f'race-{uuid.uuid4().hex[:8]}@corp.example'
    body = dict(password='Race-Condition-42!', role='viewer')
    holder = auth_client.post('/api/v2/users', json=dict(body, username=f'h-{uuid.uuid4().hex[:6]}', email=email))
    mover = auth_client.post('/api/v2/users', json=dict(body, username=f'm-{uuid.uuid4().hex[:6]}',
                                                        email=f'm-{uuid.uuid4().hex[:8]}@corp.example'))
    assert holder.status_code == 201 and mover.status_code == 201
    try:
        monkeypatch.setattr(crud, 'local_email_holder', lambda *a, **k: None)
        r = auth_client.put(f"/api/v2/users/{mover.get_json()['data']['id']}", json=dict(change, email=email))
        assert r.status_code == 409, r.get_json()
    finally:
        monkeypatch.undo()
        for created in (holder, mover):
            auth_client.delete(f"/api/v2/users/{created.get_json()['data']['id']}")

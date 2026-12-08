"""Which server-side session store is used, and that the SQL store is shared.

Redis wins, then the shared database on PostgreSQL, else files; the test
configuration keeps files unless a test forces the SQL store.
"""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from tests.header_guard import guarded
from tests.app_disposal import dispose_app

from config.settings import session_store

BACKEND = Path(__file__).resolve().parent.parent
PG_URL = os.getenv('UCM_TEST_APP_PG_URL') or os.getenv('UCM_TEST_PG_URL')


@pytest.mark.parametrize('redis, database, expected', [
    (None, 'sqlite', 'filesystem'),
    (None, 'postgresql', 'sqlalchemy'),
    ('redis://cache:6379/0', 'sqlite', 'redis'),
    ('redis://cache:6379/0', 'postgresql', 'redis'),
    (None, 'external', 'filesystem'),
])
def test_store_follows_redis_then_database(redis, database, expected):
    assert session_store(redis, database) == expected


def _settings_in_fresh_process(**env):
    """Config and TestingConfig as a process started with this environment sees them."""
    clean = {k: v for k, v in os.environ.items() if k not in ('REDIS_URL', 'DATABASE_URL')}
    clean.update(env, SECRET_KEY='x', UCM_ENV='test')
    code = ("import json; from config.settings import Config, TestingConfig; "
            "print(json.dumps([Config.SESSION_TYPE, TestingConfig.SESSION_TYPE, "
            "str(getattr(Config, 'SESSION_FILE_DIR', None))]))")
    out = subprocess.run([sys.executable, '-c', code], cwd=BACKEND, env=clean,
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


@pytest.mark.parametrize('env, production, testing', [
    ({}, 'filesystem', 'filesystem'),
    ({'DATABASE_URL': 'postgresql://u:p@db.invalid/ucm'}, 'sqlalchemy', 'filesystem'),
    ({'REDIS_URL': 'redis://cache.invalid:6379/0'}, 'redis', 'redis'),
    ({'REDIS_URL': 'redis://cache.invalid:6379/0',
      'DATABASE_URL': 'postgresql://u:p@db.invalid/ucm'}, 'redis', 'redis'),
])
def test_configuration_picks_the_store(env, production, testing):
    got_production, got_testing, directory = _settings_in_fresh_process(**env)
    assert (got_production, got_testing) == (production, testing)
    if production == 'sqlalchemy':
        assert directory == 'None', 'the SQL store has no session directory'


@pytest.fixture(autouse=True)
def _drop_session_table_from_metadata():
    """The SQL store registers flask_sessions on the shared metadata; never leak it."""
    yield
    from models import db
    t = db.metadata.tables.get('flask_sessions')
    if t is not None:
        db.metadata.remove(t)


@pytest.fixture
def two_nodes(monkeypatch):
    """Two applications on one PostgreSQL schema, both with the SQL session store."""
    import psycopg

    from config.settings import TestingConfig
    from tests import pg_app_harness
    from utils.db_url import sqlalchemy_url

    schema = f'ucm_sess_{uuid.uuid4().hex[:8]}'
    admin = psycopg.connect(PG_URL, autocommit=True)
    admin.execute(f'CREATE SCHEMA "{schema}"')
    sep = '&' if '?' in PG_URL else '?'
    url = f'{PG_URL}{sep}options=-csearch_path%3D{schema}'
    monkeypatch.setenv('DATABASE_URL', url)
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', sqlalchemy_url(url))
    monkeypatch.setattr(TestingConfig, 'DATABASE_TYPE', 'postgresql')
    monkeypatch.setattr(TestingConfig, 'SESSION_TYPE', 'sqlalchemy')
    monkeypatch.setattr(TestingConfig, 'SESSION_SQLALCHEMY_TABLE', 'flask_sessions', raising=False)
    # The shared-suite wrapper would give each application its own schema
    pg_app_harness._creating_session_app.append(True)
    created = []
    try:
        from app import create_app
        created.append(guarded(create_app('testing')))
        created.append(guarded(create_app('testing')))
        yield created[0], created[1]
    finally:
        pg_app_harness._creating_session_app.pop()
        for node in created:
            dispose_app(node)
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL for the two-node session test')
def test_a_session_opened_on_one_node_is_valid_on_the_other(two_nodes):
    from sqlalchemy import text

    from models import db
    from tests.conftest import clear_admin_password_flag

    node_a, node_b = two_nodes
    assert node_a.config['SESSION_TYPE'] == 'sqlalchemy'
    clear_admin_password_flag(node_a)
    client_a, client_b = node_a.test_client(), node_b.test_client()

    login = client_a.post('/api/v2/auth/login/password', content_type='application/json',
                          data=json.dumps({'username': 'admin', 'password': 'changeme123'}))
    assert login.status_code == 200, login.data
    cookie = client_a.get_cookie('session')
    client_b.set_cookie('session', cookie.value)
    assert client_b.get('/api/v2/account/profile').status_code == 200

    with node_b.app_context():
        assert db.session.execute(text('SELECT COUNT(*) FROM flask_sessions')).scalar() >= 1
        db.session.execute(text("UPDATE flask_sessions SET expiry = '2000-01-01'"))
        db.session.commit()
        from services.session_cleanup_task import SessionCleanupTask
        SessionCleanupTask.execute()
        assert db.session.execute(text('SELECT COUNT(*) FROM flask_sessions')).scalar() == 0
    assert client_b.get('/api/v2/account/profile').status_code == 401
    assert client_a.get('/api/v2/account/profile').status_code == 401


@pytest.fixture
def sql_store_app(monkeypatch, tmp_path):
    """One application with the SQL session store on a file database."""
    from config.settings import TestingConfig
    from tests import pg_app_harness

    if pg_app_harness.ENABLED:
        pytest.skip('file-database fixture, not meaningful in PostgreSQL mode')
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "s.db"}')
    monkeypatch.setattr(TestingConfig, 'SESSION_TYPE', 'sqlalchemy')
    monkeypatch.setattr(TestingConfig, 'SESSION_SQLALCHEMY_TABLE', 'flask_sessions', raising=False)
    from app import create_app
    application = guarded(create_app('testing'))
    application.config['PROPAGATE_EXCEPTIONS'] = False
    yield application
    dispose_app(application)


def test_a_failing_request_does_not_commit_its_pending_work_through_the_store(sql_store_app):
    from models import db
    from models.system_config import SystemConfig
    from tests.conftest import clear_admin_password_flag

    app = sql_store_app
    assert app.config['SESSION_TYPE'] == 'sqlalchemy'

    @app.route('/zz-boom', methods=['POST'])
    def zz_boom():
        db.session.add(SystemConfig(key='zz_probe', value='x'))
        db.session.flush()
        raise RuntimeError('boom')

    clear_admin_password_flag(app)
    client = app.test_client()
    login = client.post('/api/v2/auth/login/password', content_type='application/json',
                        data=json.dumps({'username': 'admin', 'password': 'changeme123'}))
    assert login.status_code == 200, login.data
    assert client.post('/zz-boom').status_code == 500

    with app.app_context():
        assert SystemConfig.query.filter_by(key='zz_probe').count() == 0


def test_the_store_never_waits_on_the_request_pool(monkeypatch, tmp_path):
    """A request holding its one pool connection can still save its session."""
    from config.settings import TestingConfig
    from tests import pg_app_harness
    from tests.conftest import clear_admin_password_flag

    if pg_app_harness.ENABLED:
        pytest.skip('file-database fixture, not meaningful in PostgreSQL mode')
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "p.db"}')
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_ENGINE_OPTIONS',
                        {'pool_size': 1, 'max_overflow': 0, 'pool_timeout': 2})
    monkeypatch.setattr(TestingConfig, 'SESSION_TYPE', 'sqlalchemy')
    monkeypatch.setattr(TestingConfig, 'SESSION_SQLALCHEMY_TABLE', 'flask_sessions', raising=False)
    from app import create_app
    app = guarded(create_app('testing'))
    app.config['PROPAGATE_EXCEPTIONS'] = False
    try:
        clear_admin_password_flag(app)
        client = app.test_client()
        login = client.post('/api/v2/auth/login/password', content_type='application/json',
                            data=json.dumps({'username': 'admin', 'password': 'changeme123'}))
        assert login.status_code == 200, login.data
        assert client.get('/api/v2/account/profile').status_code == 200
    finally:
        dispose_app(app)


def _expiry_indexed(app):
    from sqlalchemy import inspect

    from models import db
    with app.app_context():
        return 'ix_flask_sessions_expiry' in {
            ix['name'] for ix in inspect(db.engine).get_indexes('flask_sessions')}


def test_a_fresh_sqlite_store_has_the_expiry_index(sql_store_app):
    assert _expiry_indexed(sql_store_app)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL for the fresh-schema index test')
def test_a_fresh_postgresql_store_has_the_expiry_index(two_nodes):
    assert _expiry_indexed(two_nodes[0])


@pytest.mark.parametrize('method, args', [
    ('_delete_expired_sessions', ()),
    ('_retrieve_session_data', ('sid',)),
    ('_delete_session', ('sid',)),
    ('_upsert_session', (__import__('datetime').timedelta(hours=1), {'a': 1}, 'sid')),
])
def test_store_methods_retry_a_transient_database_error(sql_store_app, monkeypatch, method, args):
    from sqlalchemy.exc import OperationalError

    app = sql_store_app
    interface = app.session_interface
    real, calls = interface._store, []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError('SELECT 1', {}, Exception('connection lost'))
        return real()

    monkeypatch.setattr(interface, '_store', flaky)
    monkeypatch.setattr('time.sleep', lambda *_: None)
    with app.app_context():
        getattr(interface, method)(*args)
    assert len(calls) == 2


def test_a_purge_the_database_refuses_never_fails_the_request_it_rides(monkeypatch, tmp_path):
    """The purge of expired sessions rides one request in N: with the database away the
    request still answers 200, after one attempt and no retry delay."""
    from sqlalchemy.exc import OperationalError
    from config.settings import TestingConfig
    from tests import pg_app_harness

    if pg_app_harness.ENABLED:
        pytest.skip('file-database fixture, not meaningful in PostgreSQL mode')
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "s.db"}')
    monkeypatch.setattr(TestingConfig, 'SESSION_TYPE', 'sqlalchemy')
    monkeypatch.setattr(TestingConfig, 'SESSION_SQLALCHEMY_TABLE', 'flask_sessions', raising=False)
    monkeypatch.setattr(TestingConfig, 'SESSION_CLEANUP_N_REQUESTS', 1, raising=False)
    from app import create_app
    app = guarded(create_app('testing'))
    app.config['PROPAGATE_EXCEPTIONS'] = False
    interface, attempts, slept = app.session_interface, [], []

    def away():
        attempts.append(1)
        raise OperationalError('SELECT 1', {}, Exception('connection refused'))

    try:
        with monkeypatch.context() as m:
            m.setattr(interface, '_store', away)
            m.setattr('random.randint', lambda low, high: 0)
            m.setattr('time.sleep', slept.append)
            assert app.test_client().get('/health').status_code == 200
        assert attempts == [1] and slept == []
    finally:
        dispose_app(app)



@pytest.fixture
def purging_app(monkeypatch, tmp_path):
    """The SQL session store purging on every request (one in N, N = 1)."""
    from config.settings import TestingConfig
    from tests import pg_app_harness

    if pg_app_harness.ENABLED:
        pytest.skip('file-database fixture, not meaningful in PostgreSQL mode')
    monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "s.db"}')
    monkeypatch.setattr(TestingConfig, 'SESSION_TYPE', 'sqlalchemy')
    monkeypatch.setattr(TestingConfig, 'SESSION_SQLALCHEMY_TABLE', 'flask_sessions', raising=False)
    monkeypatch.setattr(TestingConfig, 'SESSION_CLEANUP_N_REQUESTS', 1, raising=False)
    from app import create_app
    application = guarded(create_app('testing'))
    application.config['PROPAGATE_EXCEPTIONS'] = False
    yield application
    dispose_app(application)


@pytest.mark.parametrize('path', ['/health/live', '/api/v2/health/live', '/health/ready'])
def test_the_purge_never_rides_a_probe(purging_app, monkeypatch, path):
    """A database that does not answer would hold that probe for the connect timeout (10 s):
    the purge waits for another request, or for the scheduled session cleanup."""
    interface, purges = purging_app.session_interface, []
    monkeypatch.setattr(interface, '_purge_expired', lambda: purges.append(1))
    monkeypatch.setattr('random.randint', lambda low, high: 0)
    client = purging_app.test_client()
    client.get(path)
    assert purges == []
    client.get('/health')
    assert purges == [1]


def _admin_sessions(app, count=2):
    from tests.conftest import clear_admin_password_flag
    clear_admin_password_flag(app)
    clients = []
    for _ in range(count):
        client = app.test_client()
        login = client.post('/api/v2/auth/login/password', content_type='application/json',
                            data=json.dumps({'username': 'admin', 'password': 'changeme123'}))
        assert login.status_code == 200, login.data
        clients.append(client)
    with clients[0].session_transaction() as stored:
        stored['cert_id'] = 424242
    return clients


def test_the_sql_store_removes_the_sessions_a_withdrawn_credential_opened(sql_store_app):
    from utils.session_census import remove_sessions
    marked, other = _admin_sessions(sql_store_app)
    with sql_store_app.test_request_context():
        assert remove_sessions(lambda data: data.get('cert_id') == 424242) == 1
    assert marked.get('/api/v2/account/profile').status_code == 401
    assert other.get('/api/v2/account/profile').status_code == 200


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL for the two-node session test')
def test_a_session_removed_on_one_node_is_refused_on_the_other(two_nodes):
    from utils.session_census import remove_sessions
    node_a, node_b = two_nodes
    marked, other = _admin_sessions(node_a)
    with node_b.test_request_context():
        assert remove_sessions(lambda data: data.get('cert_id') == 424242) == 1
    assert marked.get('/api/v2/account/profile').status_code == 401
    assert other.get('/api/v2/account/profile').status_code == 200


def test_a_session_moved_while_the_store_is_read_is_removed_where_it_went(sql_store_app, monkeypatch):
    """Listed under its old identifier, moved before its removal: the pointer leads to it."""
    from datetime import datetime, timedelta
    from utils.session_census import remove_sessions
    from utils.session_store import moved_pointer
    marked, other = _admin_sessions(sql_store_app)
    iface = sql_store_app.session_interface
    model = iface.sql_session_model
    original, moved = iface._remove_if_present, []

    def move_first(store_id):
        with iface._store() as s:
            row = s.query(model).filter_by(session_id=store_id).first()
            data = iface.serializer.decode(bytes(row.data)) if row is not None else {}
            if data.get('cert_id') == 424242 and not moved:
                new_sid = 'moved-target-' + uuid.uuid4().hex
                expiry = datetime.utcnow() + timedelta(hours=1)
                s.add(model(session_id=iface._get_store_id(new_sid), data=row.data, expiry=expiry))
                s.add(model(session_id=iface._pointer_id(store_id),
                            data=iface.serializer.encode(moved_pointer(new_sid)), expiry=expiry))
                s.delete(row)
                s.commit()
                moved.append(new_sid)
        return original(store_id)
    monkeypatch.setattr(iface, '_remove_if_present', move_first)
    with sql_store_app.test_request_context():
        assert remove_sessions(lambda data: data.get('cert_id') == 424242) == 1
    with iface._store() as s:
        assert s.query(model).filter_by(session_id=iface._get_store_id(moved[0])).first() is None
    assert other.get('/api/v2/account/profile').status_code == 200


def test_a_maintenance_pause_removes_and_counts_nothing(sql_store_app, monkeypatch):
    from utils.session_census import remove_sessions
    marked, other = _admin_sessions(sql_store_app)
    iface = sql_store_app.session_interface
    with monkeypatch.context() as paused:
        paused.setattr(type(iface), '_writes_paused', staticmethod(lambda: True))
        with sql_store_app.test_request_context():
            assert remove_sessions(lambda data: data.get('cert_id') == 424242) == 0
    assert marked.get('/api/v2/account/profile').status_code == 200

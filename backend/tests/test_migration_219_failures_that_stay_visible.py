"""Step 219: the table of the certificates auto-renewal could not renew, the date a deployment was given
up and the index of the last mail of an address. Idempotent on both backends, as a new install builds it."""
import importlib
import os
import sqlite3
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, inspect, text

from models import AutoRenewalFailure, DeployDelivery, NotificationLog
from utils.datetime_utils import utc_now

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '219_failures_that_stay_visible'
FAILURES, DELIVERIES, LOG = (m.__tablename__ for m in (AutoRenewalFailure, DeployDelivery, NotificationLog))


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _shape(bind, schema=None):
    """What the step brings, as the inspector reads it: columns with their nullability, indexes."""
    inspector = inspect(bind)
    return (
        {c['name']: c['nullable'] for c in inspector.get_columns(FAILURES, schema=schema) if c['name'] != 'id'},
        [(i['name'], i['column_names'], bool(i['unique'])) for i in inspector.get_indexes(FAILURES, schema=schema)],
        [i['column_names'] for i in inspector.get_indexes(LOG, schema=schema)
         if i['name'] == 'ix_notification_log_recipient'],
        'failed_at' in {c['name'] for c in inspector.get_columns(DELIVERIES, schema=schema)},
    )


@pytest.fixture
def fresh_shape(app):
    with app.app_context():
        from models import db
        shape = _shape(db.engine)
    assert shape[1] and shape[2] == [['recipient', 'id']] and shape[3]
    return shape


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


DELIVERY_COLUMNS = 'binding_id INTEGER, binding_type TEXT, status TEXT, created_at {timestamp}'


def _deliveries():
    """(binding, status, age in days, kept in sight): only the last word of a deployment, while the
    success that may have followed it cannot have been purged."""
    return [(1, 'failed', 3, False), (1, 'delivered', 2, False), (2, 'delivered', 9, False),
            (2, 'failed', 8, True), (3, 'failed', 45, False), (4, 'pending', 1, False)]


def _stamp(age):
    return (utc_now() - timedelta(days=age)).strftime('%Y-%m-%d %H:%M:%S')


def _insert(row):
    return (f"INSERT INTO {DELIVERIES} (binding_id, binding_type, status, created_at) "
            f"VALUES ({row[0]}, 'certificate', '{row[1]}', '{_stamp(row[2])}')")


def test_sqlite_ends_as_a_new_install_and_keeps_the_rows(fresh_shape, tmp_path):
    path = tmp_path / 'step.db'
    conn = sqlite3.connect(path)
    _step().upgrade(conn)  # none of the older tables yet: created whole from the models
    conn.execute(f"CREATE TABLE {DELIVERIES} (id INTEGER PRIMARY KEY, {DELIVERY_COLUMNS.format(timestamp='DATETIME')})")
    conn.execute(f'CREATE TABLE {LOG} (id INTEGER PRIMARY KEY, recipient TEXT)')
    for row in _deliveries():
        conn.execute(_insert(row))
    conn.commit()
    for _ in range(2):
        _step().upgrade(conn)
    assert conn.execute(f'SELECT failed_at IS NOT NULL, coalesce(failed_at, created_at) = created_at '
                        f'FROM {DELIVERIES} ORDER BY id').fetchall() == [(int(r[3]), 1) for r in _deliveries()]
    conn.close()
    engine = create_engine(f'sqlite:///{path}')
    assert _shape(engine) == fresh_shape
    engine.dispose()


@pytest.mark.parametrize('stored,kept', [('60', True), ('0', True), ('7', False), ('x', False)])
def test_the_retention_of_the_successes_bounds_it(stored, kept):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE system_config (key TEXT, value TEXT)')
    conn.execute("INSERT INTO system_config VALUES ('deliveries.retention.succeeded_days', ?)", (stored,))
    conn.execute(f"CREATE TABLE {DELIVERIES} (id INTEGER PRIMARY KEY, {DELIVERY_COLUMNS.format(timestamp='DATETIME')})")
    conn.execute(_insert((1, 'failed', 45)))
    _step().upgrade(conn)
    assert conn.execute(f'SELECT failed_at IS NOT NULL FROM {DELIVERIES}').fetchall() == [(int(kept),)]


def test_a_run_cut_after_the_column_dates_the_failures_at_the_next_start(tmp_path):
    """SQLite keeps the added column of a step cut before its update."""
    class Cut(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith('UPDATE'):
                raise RuntimeError('cut')
            return super().execute(sql, *args)
    path = tmp_path / 'cut.db'
    conn = sqlite3.connect(path, factory=Cut)
    conn.execute(f"CREATE TABLE {DELIVERIES} (id INTEGER PRIMARY KEY, {DELIVERY_COLUMNS.format(timestamp='DATETIME')})")
    for row in _deliveries():
        conn.execute(_insert(row))
    conn.commit()
    with pytest.raises(RuntimeError):
        _step().upgrade(conn)
    conn.close()  # the process stops: nothing more is committed
    conn = sqlite3.connect(path)
    assert 'failed_at' in {row[1] for row in conn.execute(f'PRAGMA table_info({DELIVERIES})')}
    _step().upgrade(conn)
    assert conn.execute(f'SELECT failed_at IS NOT NULL FROM {DELIVERIES} ORDER BY id').fetchall() == [
        (int(r[3]),) for r in _deliveries()]
    conn.close()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_ends_as_a_new_install_and_keeps_the_rows(fresh_shape):
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_219_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            # The column of a run cut before its update
            conn.execute(text(f"CREATE TABLE {DELIVERIES} (id SERIAL PRIMARY KEY, failed_at TIMESTAMP, "
                              f"{DELIVERY_COLUMNS.format(timestamp='TIMESTAMP')})"))
            conn.execute(text(f'CREATE TABLE {LOG} (id SERIAL PRIMARY KEY, recipient TEXT)'))
            for row in _deliveries():
                conn.execute(text(_insert(row)))
            for _ in range(2):
                _step().upgrade(conn)
            assert [tuple(r) for r in conn.execute(text(
                f'SELECT failed_at IS NOT NULL, coalesce(failed_at, created_at) = created_at '
                f'FROM {DELIVERIES} ORDER BY id'))] == [(r[3], True) for r in _deliveries()]
            assert _shape(conn, schema) == fresh_shape
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

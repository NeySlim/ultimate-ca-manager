"""Step 207 (#520): the deadline of an approved key recovery, NULL on every request already there, whose
approval then stands seven days from its decision. Idempotent on both backends; a node of the release
before inserts without the column."""
import importlib
import os
import sqlite3
from datetime import timedelta

import pytest
from sqlalchemy import DateTime, create_engine, inspect, text

from models.key_recovery import KeyRecoveryRequest
from utils.datetime_utils import utc_now

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '207_key_recovery_expiry'
TABLE = KeyRecoveryRequest.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('206_roles_under_built_in_roles') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_the_model_holds_the_column():
    column = KeyRecoveryRequest.__table__.columns['expires_at']
    assert column.nullable and isinstance(column.type, DateTime) and column.default is None


def _of_3_11(stamp):
    """The table as 3.11 left it: the model's columns but the new one."""
    skipped = {'expires_at'}
    columns = ', '.join(f"{c.name} {'INTEGER PRIMARY KEY' if c.primary_key else stamp if isinstance(c.type, DateTime) else 'INTEGER' if c.type.python_type is int else 'TEXT'}"
                        for c in KeyRecoveryRequest.__table__.columns if c.name not in skipped)
    return f'CREATE TABLE {TABLE} ({columns})'


def test_a_3_11_sqlite_database_reads_its_approvals_by_their_decision(tmp_path):
    path = tmp_path / 'of-3-11.db'
    now = utc_now()
    conn = sqlite3.connect(path)
    conn.execute(_of_3_11('DATETIME'))
    conn.executemany(
        f"INSERT INTO {TABLE} (id, cert_id, reason, status, requested_by, requested_at, decided_at) "
        "VALUES (?, 1, 'r', 'approved', 'alice', ?, ?)",
        [(n, str(now), at and str(at)) for n, at in enumerate(
            (now - timedelta(days=8), now - timedelta(days=6), None), start=1)])
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    conn.execute(f"INSERT INTO {TABLE} (id, cert_id, reason, status, requested_by, requested_at) "
                 "VALUES (4, 1, 'r', 'pending', 'older node', ?)", (str(now),))
    conn.commit()
    assert conn.execute(f'SELECT DISTINCT expires_at FROM {TABLE}').fetchall() == [(None,)]
    conn.close()
    from sqlalchemy.orm import Session
    engine = create_engine(f'sqlite:///{path}')
    with Session(engine) as session:
        assert [r.state(now) for r in session.query(KeyRecoveryRequest).order_by(KeyRecoveryRequest.id)] == [
            'expired', 'approved', 'expired', 'pending']
    engine.dispose()


def test_sqlite_keeps_the_deadlines_set_since_on_a_second_run():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    conn.execute(_of_3_11('DATETIME'))
    conn.execute(f"INSERT INTO {TABLE} (id) VALUES (1)")
    _step().upgrade(conn)
    conn.execute(f"UPDATE {TABLE} SET expires_at = '2026-12-31 10:00:00.000000'")
    _step().upgrade(conn)
    assert conn.execute(f'SELECT expires_at FROM {TABLE}').fetchall() == [('2026-12-31 10:00:00.000000',)]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_it_idempotently_null_on_existing_rows():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_207_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            conn.execute(text(_of_3_11('TIMESTAMP')))
            conn.execute(text(f"INSERT INTO {TABLE} (id, status) VALUES (1, 'approved')"))
            _step().upgrade(conn)
            assert conn.execute(text(f'SELECT expires_at FROM {TABLE}')).scalar() is None
            conn.execute(text(f"UPDATE {TABLE} SET expires_at = '2026-12-31 10:00:00'"))
            _step().upgrade(conn)
            conn.execute(text(f"INSERT INTO {TABLE} (id, status) VALUES (2, 'approved')"))
            got = conn.execute(text(f'SELECT id, expires_at FROM {TABLE} ORDER BY id')).fetchall()
            assert [(i, at and at.isoformat()) for i, at in got] == [(1, '2026-12-31T10:00:00'), (2, None)]
            column = {c['name']: c for c in inspect(conn).get_columns(TABLE, schema=schema)}['expires_at']
            assert column['nullable'] and isinstance(column['type'], DateTime) and not column['type'].timezone
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

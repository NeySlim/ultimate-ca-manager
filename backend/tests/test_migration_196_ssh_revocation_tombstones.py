"""Step 196 (#497): the KRL lines of deleted SSH certificates without expiry, one table on both
backends, created once; a second run keeps its rows, and the CA deleted takes them along."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import SSHRevocationTombstone

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '196_ssh_revocation_tombstones'
TABLE = SSHRevocationTombstone.__tablename__
ROW = (f"INSERT INTO {TABLE} (refid, ssh_ca_id, serial, line, deleted_at) "
       "VALUES ('r1', 1, 7, 'serial: 7', '2026-12-11 10:00:00')")


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_after_195():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('195_validity_bigint') + 1


def test_sqlite_creates_the_table_and_keeps_rows_on_a_second_run():
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE ssh_cas (id INTEGER PRIMARY KEY)')
    conn.execute('INSERT INTO ssh_cas VALUES (1)')
    _step().upgrade(conn)
    conn.execute(ROW)
    conn.commit()
    _step().upgrade(conn)
    assert conn.execute(f'SELECT ssh_ca_id, serial, line FROM {TABLE}').fetchall() == [(1, 7, 'serial: 7')]


def test_the_table_holds_the_model_columns():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE ssh_cas (id INTEGER PRIMARY KEY)'))
        _step().upgrade(conn)
        _step().upgrade(conn)
        columns = {c['name'] for c in inspect(conn).get_columns(TABLE)}
    engine.dispose()
    assert columns == {c.name for c in SSHRevocationTombstone.__table__.columns}


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_creates_the_table_once():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_196_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text('CREATE TABLE ssh_cas (id INTEGER PRIMARY KEY)'))
            conn.execute(text('INSERT INTO ssh_cas VALUES (1)'))
            _step().upgrade(conn)
            conn.execute(text(ROW))
            _step().upgrade(conn)
            assert conn.execute(text(f'SELECT line FROM {TABLE}')).scalar() == 'serial: 7'
            assert {c['name'] for c in inspect(conn).get_columns(TABLE, schema=schema)} == {
                c.name for c in SSHRevocationTombstone.__table__.columns}
            # The CA deleted, its tombstones go with it
            conn.execute(text('DELETE FROM ssh_cas'))
            assert conn.execute(text(f'SELECT count(*) FROM {TABLE}')).scalar() == 0
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

"""Step 200 (#503): audit_logs.foreign_resource, false on every existing entry, on both
backends; a second run changes nothing."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '200_audit_foreign_resource'


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_after_198():
    from migrations._from_2_254 import STEPS
    assert STEP in STEPS and STEPS.index(STEP) > STEPS.index('198_audit_resource_index')


def test_sqlite_adds_the_column_false_on_every_entry_once():
    conn = sqlite3.connect(':memory:')
    conn.execute("CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, action VARCHAR(100))")
    conn.execute("INSERT INTO audit_logs (action) VALUES ('before')")
    _step().upgrade(conn)
    _step().upgrade(conn)
    assert conn.execute("SELECT foreign_resource FROM audit_logs").fetchall() == [(0,)]
    conn.execute("INSERT INTO audit_logs (action) VALUES ('after')")
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE foreign_resource = 0").fetchone() == (2,)


def test_a_database_without_the_table_is_left_alone():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master").fetchall() == []


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_the_column_once():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_200_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text("CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, action VARCHAR(100))"))
            conn.execute(text("INSERT INTO audit_logs (action) VALUES ('before')"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            conn.execute(text("INSERT INTO audit_logs (action) VALUES ('after')"))
            assert conn.execute(text("SELECT foreign_resource FROM audit_logs ORDER BY id")).fetchall() == [
                (False,), (False,)]
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

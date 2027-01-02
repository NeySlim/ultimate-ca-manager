"""Step 228: when the CA first refused the next key of an ACME account, NULL on every existing row.
Idempotent on both backends; a node of the release before inserts without the column."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from models.acme_client_account import AcmeClientAccount

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '228_acme_client_account_key_refused'
TABLE = AcmeClientAccount.__tablename__
COLUMN = 'key_change_refused_at'


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) > STEPS.index('226_acme_client_account_key_change')
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_model_holds_the_column():
    column = AcmeClientAccount.__table__.columns[COLUMN]
    assert column.nullable and column.default is None


def test_sqlite_adds_it_idempotently_null_on_existing_rows():
    conn = sqlite3.connect(':memory:')
    conn.execute(f'CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, label TEXT)')
    conn.execute(f"INSERT INTO {TABLE} (label) VALUES ('before')")
    conn.commit()
    _step().upgrade(conn)
    conn.execute(f"UPDATE {TABLE} SET {COLUMN} = '2027-01-02 04:00:00'")
    _step().upgrade(conn)
    conn.execute(f"INSERT INTO {TABLE} (label) VALUES ('older node')")
    assert conn.execute(f'SELECT label, {COLUMN} FROM {TABLE} ORDER BY id').fetchall() == [
        ('before', '2027-01-02 04:00:00'), ('older node', None)]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_it_idempotently_null_on_existing_rows():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_228_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f'CREATE TABLE {TABLE} (id SERIAL PRIMARY KEY, label TEXT)'))
            conn.execute(text(f"INSERT INTO {TABLE} (label) VALUES ('before')"))
            _step().upgrade(conn)
            conn.execute(text(f"UPDATE {TABLE} SET {COLUMN} = '2027-01-02 04:00:00'"))
            _step().upgrade(conn)
            conn.execute(text(f"INSERT INTO {TABLE} (label) VALUES ('older node')"))
            got = conn.execute(text(f'SELECT label, {COLUMN} FROM {TABLE} ORDER BY id')).fetchall()
            assert [(label, at and str(at)) for label, at in got] == [('before', '2027-01-02 04:00:00'), ('older node', None)]
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

"""Step 218: why an HSM provider cannot be used and since when, NULL on every existing row. Idempotent on
both backends; a node of the release before inserts without the columns."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import HsmProvider

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '218_hsm_provider_failure'
TABLE = HsmProvider.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) > STEPS.index('212_ca_revocations_shifted_by_the_server_zone')
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_model_holds_the_columns():
    cause, since, accepted = (HsmProvider.__table__.columns[n] for n in (
        'failure_cause', 'failing_since', 'accepted_config'))
    assert cause.nullable and cause.type.length == 32 and cause.default is None
    assert since.nullable and since.default is None
    assert accepted.nullable and accepted.type.length == 64 and accepted.default is None


def test_sqlite_adds_it_idempotently_null_on_existing_rows():
    conn = sqlite3.connect(':memory:')
    conn.execute(f'CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, name TEXT)')
    conn.execute(f"INSERT INTO {TABLE} (name) VALUES ('before')")
    conn.commit()
    _step().upgrade(conn)
    conn.execute(f"UPDATE {TABLE} SET failure_cause = 'timeout'")
    _step().upgrade(conn)
    conn.execute(f"INSERT INTO {TABLE} (name) VALUES ('older node')")
    assert conn.execute(f'SELECT name, failure_cause, failing_since, accepted_config FROM {TABLE} '
                        'ORDER BY id').fetchall() == [
        ('before', 'timeout', None, None), ('older node', None, None, None)]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_it_idempotently_null_on_existing_rows():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_218_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f'CREATE TABLE {TABLE} (id SERIAL PRIMARY KEY, name TEXT)'))
            conn.execute(text(f"INSERT INTO {TABLE} (name) VALUES ('before')"))
            _step().upgrade(conn)
            conn.execute(text(f"UPDATE {TABLE} SET failure_cause = 'timeout'"))
            _step().upgrade(conn)
            conn.execute(text(f"INSERT INTO {TABLE} (name) VALUES ('older node')"))
            got = conn.execute(text(f'SELECT name, failure_cause, failing_since, accepted_config FROM {TABLE} '
                                    'ORDER BY id')).fetchall()
            assert [tuple(r) for r in got] == [('before', 'timeout', None, None), ('older node', None, None, None)]
            assert {c['name'] for c in inspect(conn).get_columns(TABLE, schema=schema)} == {
                'id', 'name', 'failure_cause', 'failing_since', 'accepted_config'}
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

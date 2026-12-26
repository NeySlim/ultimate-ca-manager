"""Step 209 (#526): the payload template of a webhook, NULL on every existing row. Idempotent on both
backends; a node of the release before inserts without the column."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import Text, create_engine, inspect, text

from services.webhook_service import WebhookEndpoint

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '209_webhook_payload_template'
TABLE = WebhookEndpoint.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('208_acme_client_account_ids') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_a_new_database_holds_the_column(app):
    with app.app_context():
        from models import db
        columns = {c['name']: c for c in inspect(db.engine).get_columns(TABLE)}
    assert columns['payload_template']['nullable'] and isinstance(columns['payload_template']['type'], Text)


def test_sqlite_adds_it_idempotently_null_on_existing_rows():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)  # no table yet: created whole from the models
    conn.execute(f'CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, name TEXT)')
    conn.execute(f"INSERT INTO {TABLE} (name) VALUES ('before')")
    conn.commit()
    _step().upgrade(conn)
    assert conn.execute(f'SELECT payload_template FROM {TABLE}').fetchall() == [(None,)]
    conn.execute(f"UPDATE {TABLE} SET payload_template = '{{}}'")
    _step().upgrade(conn)
    conn.execute(f"INSERT INTO {TABLE} (name) VALUES ('older node')")
    assert conn.execute(f'SELECT name, payload_template FROM {TABLE} ORDER BY id').fetchall() == [
        ('before', '{}'), ('older node', None)]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_it_idempotently_null_on_existing_rows():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_209_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            conn.execute(text(f'CREATE TABLE {TABLE} (id SERIAL PRIMARY KEY, name TEXT)'))
            conn.execute(text(f"INSERT INTO {TABLE} (name) VALUES ('before')"))
            _step().upgrade(conn)
            conn.execute(text(f"UPDATE {TABLE} SET payload_template = '{{}}'"))
            _step().upgrade(conn)
            conn.execute(text(f"INSERT INTO {TABLE} (name) VALUES ('older node')"))
            got = conn.execute(text(f'SELECT name, payload_template FROM {TABLE} ORDER BY id')).fetchall()
            assert [tuple(r) for r in got] == [('before', '{}'), ('older node', None)]
            column = {c['name']: c for c in inspect(conn).get_columns(TABLE, schema=schema)}['payload_template']
            assert column['nullable'] and isinstance(column['type'], Text)
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

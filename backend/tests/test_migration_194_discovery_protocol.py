"""Step 194 (#496): the STARTTLS protocol of a discovery profile and the protocol a discovered
certificate was read with, NULL on every existing row (auto, and direct TLS as before).
Idempotent on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models.discovered_certificate import DiscoveredCertificate, ScanProfile

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '194_discovery_protocol'
TABLES = (ScanProfile.__tablename__, DiscoveredCertificate.__tablename__)


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_after_193():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('193_eab_restrictions_quotas') + 1


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_models_hold_the_column():
    for model in (ScanProfile, DiscoveredCertificate):
        assert model.__table__.columns['protocol'].nullable


def test_sqlite_adds_null_columns_idempotently():
    conn = sqlite3.connect(':memory:')
    for table in TABLES:
        conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)')
        conn.execute(f"INSERT INTO {table} (name) VALUES ('before')")
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    for table in TABLES:
        assert 'protocol' in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        assert conn.execute(f'SELECT protocol FROM {table}').fetchone() == (None,)


def test_sqlite_without_the_tables_does_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_null_columns_idempotently():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_194_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table in TABLES:
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY, name TEXT)'))
                conn.execute(text(f"INSERT INTO {table} (name) VALUES ('before')"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            for table in TABLES:
                present = {c['name'] for c in inspect(conn).get_columns(table, schema=schema)}
                assert 'protocol' in present
                assert conn.execute(text(f'SELECT protocol FROM {table}')).scalar() is None
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

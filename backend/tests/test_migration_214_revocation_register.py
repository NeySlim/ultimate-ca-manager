"""Step 214: the columns of the revocation register, NULL on every existing row. Idempotent on both
backends; a node of the release before inserts without them."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import CA
from models.crl import CRLMetadata

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '214_revocation_register'
CAS, CRLS = CA.__tablename__, CRLMetadata.__tablename__
ADDED = {CAS: {'crl_failure', 'crl_failed_at'}, CRLS: {'entries_recorded'}}


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) > STEPS.index('212_ca_revocations_shifted_by_the_server_zone')
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_step_names_the_tables_and_columns_of_the_models():
    assert {(t, c) for t, c, _, _ in _step().COLUMNS} == {(t, c) for t, cs in ADDED.items() for c in cs}
    for model in (CA, CRLMetadata):
        for name in ADDED[model.__tablename__]:
            column = model.__table__.columns[name]
            assert column.nullable and column.default is None
    assert CA.__table__.columns['crl_failure'].type.length == 32


def test_sqlite_adds_them_idempotently_null_on_existing_rows():
    conn = sqlite3.connect(':memory:')
    for table in ADDED:
        conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY)')
        conn.execute(f'INSERT INTO {table} DEFAULT VALUES')
    conn.commit()
    _step().upgrade(conn)
    conn.execute(f"UPDATE {CRLS} SET entries_recorded = 1")
    _step().upgrade(conn)
    conn.execute(f'INSERT INTO {CRLS} DEFAULT VALUES')
    assert conn.execute(f'SELECT entries_recorded FROM {CRLS} ORDER BY id').fetchall() == [(1,), (None,)]
    assert conn.execute(f'SELECT crl_failure, crl_failed_at FROM {CAS}').fetchall() == [(None, None)]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_them_idempotently_null_on_existing_rows():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_214_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table in ADDED:
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY)'))
                conn.execute(text(f'INSERT INTO {table} DEFAULT VALUES'))
            _step().upgrade(conn)
            conn.execute(text(f'UPDATE {CRLS} SET entries_recorded = TRUE'))
            _step().upgrade(conn)
            conn.execute(text(f'INSERT INTO {CRLS} DEFAULT VALUES'))
            got = conn.execute(text(f'SELECT entries_recorded FROM {CRLS} ORDER BY id')).fetchall()
            assert [tuple(r) for r in got] == [(True,), (None,)]
            for table, names in ADDED.items():
                assert {c['name'] for c in inspect(conn).get_columns(table, schema=schema)} == {'id'} | names
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

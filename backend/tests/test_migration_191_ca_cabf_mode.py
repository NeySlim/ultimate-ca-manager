"""Step 191 (#483): the CA/Browser Forum mode columns of certificate_authorities, every CA out of
the mode. Idempotent on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from models import CA

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '191_ca_cabf_mode'
TABLE = CA.__tablename__
COLUMNS = ['cabf_mode', 'cabf_validation_type', 'cabf_enabled_at']


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_after_189():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) > STEPS.index('189_certificate_no_rev_avail')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_model_has_the_columns():
    assert set(COLUMNS) <= set(CA.__table__.columns.keys())


def test_sqlite_adds_the_columns_idempotently_every_ca_out_of_the_mode():
    conn = sqlite3.connect(':memory:')
    conn.execute(f'CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, refid TEXT)')
    conn.executemany(f'INSERT INTO {TABLE} (id, refid) VALUES (?, ?)', [(1, 'a'), (2, 'b')])
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    names = [row[1] for row in conn.execute(f'PRAGMA table_info({TABLE})')]
    assert [c for c in names if c.startswith('cabf_')] == COLUMNS
    assert conn.execute(f'SELECT id, cabf_mode, cabf_validation_type, cabf_enabled_at FROM {TABLE} '
                        'ORDER BY id').fetchall() == [(1, 0, None, None), (2, 0, None, None)]
    conn.execute(f'INSERT INTO {TABLE} (id, refid) VALUES (3, ?)', ('c',))
    assert conn.execute(f'SELECT cabf_mode FROM {TABLE} WHERE id = 3').fetchone() == (0,)


def test_sqlite_without_the_table_changes_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_the_columns_idempotently():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_191_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f'CREATE TABLE {TABLE} (id SERIAL PRIMARY KEY, refid TEXT)'))
            conn.execute(text(f"INSERT INTO {TABLE} (refid) VALUES ('a'), ('b')"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            got = conn.execute(text(f'SELECT cabf_mode, cabf_validation_type, cabf_enabled_at FROM {TABLE} '
                                    'ORDER BY id')).fetchall()
            assert [tuple(r) for r in got] == [(False, None, None), (False, None, None)]
            types = dict(conn.execute(text(
                "SELECT column_name, data_type FROM information_schema.columns "
                f"WHERE table_schema = '{schema}' AND table_name = '{TABLE}'")).fetchall())
            assert types['cabf_mode'] == 'boolean' and types['cabf_enabled_at'].startswith('timestamp')
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

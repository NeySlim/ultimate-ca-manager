"""Step 221: the revocations kept for the issuer of a deleted CA, one table on both backends, created
once; a second run keeps its rows, and no CA is named by a foreign key."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models.kept_revocation import KeptRevocation

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '221_kept_revocations'
TABLE = KeptRevocation.__tablename__
ROW = (f"INSERT INTO {TABLE} (issuer_key, serial_number, revoked_at, valid_to) "
       "VALUES ('k1', '7', '2026-12-11 10:00:00', '2027-12-11 10:00:00')")


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _shape(conn, **where):
    seen = inspect(conn)
    return ({(c['name'], c['nullable']) for c in seen.get_columns(TABLE, **where) if c['name'] != 'id'},
            [u['column_names'] for u in seen.get_unique_constraints(TABLE, **where)], seen.get_foreign_keys(TABLE, **where))


def _expected():
    return ({(c.name, c.nullable) for c in KeptRevocation.__table__.columns if c.name != 'id'},
            [['issuer_key', 'serial_number']], [])


def test_the_step_runs_after_220():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('220_keys_already_revoked_as_compromised') + 1


def test_sqlite_creates_the_table_and_keeps_rows_on_a_second_run():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    conn.execute(ROW)
    conn.commit()
    _step().upgrade(conn)
    assert conn.execute(f'SELECT id, issuer_key, serial_number FROM {TABLE}').fetchall() == [(1, 'k1', '7')]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(ROW)


def test_the_table_holds_the_model_columns():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        _step().upgrade(conn)
        _step().upgrade(conn)
        assert _shape(conn) == _expected()
    engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_creates_the_table_once():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_221_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            conn.execute(text(ROW))
            _step().upgrade(conn)
            assert conn.execute(text(f'SELECT id, serial_number FROM {TABLE}')).all() == [(1, '7')]
            assert _shape(conn, schema=schema) == _expected()
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

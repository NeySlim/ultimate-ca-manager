"""Step 203 (#514): the option of a policy for ACME renewals, false on every existing policy, and
the order each order's certificate renewed without approval, NULL on every existing order.
Idempotent on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from models.acme_models import AcmeOrder
from models.policy import CertificatePolicy

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '203_acme_renewal_without_approval'
POLICIES, ORDERS = CertificatePolicy.__tablename__, AcmeOrder.__tablename__
OPTION, CLAIM = 'acme_renewal_without_approval', 'renewal_exempted_order'


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_right_after_202():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('202_acme_proxy_order_environment') + 1


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_models_hold_the_columns():
    assert not CertificatePolicy.__table__.columns[OPTION].nullable
    assert AcmeOrder.__table__.columns[CLAIM].nullable


def test_sqlite_adds_the_columns_idempotently_option_off():
    conn = sqlite3.connect(':memory:')
    for table in (POLICIES, ORDERS):
        conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)')
        conn.execute(f"INSERT INTO {table} (name) VALUES ('before')")
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    # A node of the release before inserts without the column
    conn.execute(f"INSERT INTO {POLICIES} (name) VALUES ('older node')")
    assert conn.execute(f'SELECT {OPTION} FROM {POLICIES} ORDER BY id').fetchall() == [(0,), (0,)]
    assert conn.execute(f'SELECT {CLAIM} FROM {ORDERS}').fetchall() == [(None,)]


def test_sqlite_without_the_tables_does_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_the_columns_idempotently_option_off():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_203_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table in (POLICIES, ORDERS):
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY, name TEXT)'))
                conn.execute(text(f"INSERT INTO {table} (name) VALUES ('before')"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            conn.execute(text(f"INSERT INTO {POLICIES} (name) VALUES ('older node')"))
            got = conn.execute(text(f'SELECT {OPTION} FROM {POLICIES} ORDER BY id')).fetchall()
            assert [tuple(r) for r in got] == [(False,), (False,)]
            assert conn.execute(text(f'SELECT {CLAIM} FROM {ORDERS}')).fetchone() == (None,)
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

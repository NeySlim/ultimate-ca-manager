"""Step 204 (#515): the devices allowed to enroll, the mark of device accounts, false on every
existing account, and the attested key of an authorization. Idempotent on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import Certificate
from models.acme_device import AcmeDevice
from models.acme_models import AcmeAccount, AcmeAuthorization

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '204_acme_device_attestation'
ACCOUNTS, AUTHZ = AcmeAccount.__tablename__, AcmeAuthorization.__tablename__
CERTS, DEVICES = Certificate.__tablename__, AcmeDevice.__tablename__
KEY_COLUMNS = ('attested_key_sha256', 'attestation_format')
INDEX = 'ix_certificates_subject_holder'
COLUMNS = {c.name for c in AcmeDevice.__table__.columns}
INSERT = f"INSERT INTO {DEVICES} (identifier, name, enabled, created_at) VALUES ('A', 'x', {{}}, '2026-01-01')"


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) > STEPS.index('202_acme_proxy_order_environment')
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_models_hold_the_columns_and_the_index():
    assert not AcmeAccount.__table__.columns['device_attestation'].nullable
    assert all(AcmeAuthorization.__table__.columns[c].nullable for c in KEY_COLUMNS)
    assert INDEX in {i.name for i in Certificate.__table__.indexes}


def test_sqlite_adds_them_idempotently_no_account_marked():
    conn = sqlite3.connect(':memory:')
    for table in (ACCOUNTS, AUTHZ):
        conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)')
        conn.execute(f"INSERT INTO {table} (name) VALUES ('before')")
    conn.execute(f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, subject_holder TEXT)')
    conn.commit()
    _step().upgrade(conn)
    conn.execute(INSERT.format(1))
    _step().upgrade(conn)
    # A node of the release before inserts without the column
    conn.execute(f"INSERT INTO {ACCOUNTS} (name) VALUES ('older node')")
    assert conn.execute(f'SELECT device_attestation FROM {ACCOUNTS}').fetchall() == [(0,), (0,)]
    assert conn.execute(f"SELECT {', '.join(KEY_COLUMNS)} FROM {AUTHZ}").fetchall() == [(None, None)]
    assert {r[1] for r in conn.execute(f'PRAGMA table_info({DEVICES})')} == COLUMNS
    assert INDEX in {r[1] for r in conn.execute(f'PRAGMA index_list({CERTS})')}
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(INSERT.format(1))


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_them_idempotently_no_account_marked():
    from sqlalchemy.exc import IntegrityError
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_204_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table in (ACCOUNTS, AUTHZ):
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY, name TEXT)'))
                conn.execute(text(f"INSERT INTO {table} (name) VALUES ('before')"))
            conn.execute(text(f'CREATE TABLE {CERTS} (id SERIAL PRIMARY KEY, subject_holder TEXT)'))
            _step().upgrade(conn)
            conn.execute(text(INSERT.format('TRUE')))
            _step().upgrade(conn)
            conn.execute(text(f"INSERT INTO {ACCOUNTS} (name) VALUES ('older node')"))
            got = conn.execute(text(f'SELECT device_attestation FROM {ACCOUNTS}')).fetchall()
            assert [tuple(r) for r in got] == [(False,), (False,)]
            row = conn.execute(text(f"SELECT {', '.join(KEY_COLUMNS)} FROM {AUTHZ}")).fetchone()
            assert tuple(row) == (None, None)
            seen = inspect(conn)
            assert {c['name'] for c in seen.get_columns(DEVICES, schema=schema)} == COLUMNS
            assert INDEX in {i['name'] for i in seen.get_indexes(CERTS, schema=schema)}
            with pytest.raises(IntegrityError):
                conn.execute(text(INSERT.format('TRUE')))
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

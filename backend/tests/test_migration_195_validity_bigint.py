"""Step 195 (#497): durations in seconds become BIGINT (a PostgreSQL integer ends at 68 years),
and a template may be "without expiry". Idempotent on both backends, SQLite rows intact."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import BigInteger, create_engine, inspect, text

from models.certificate_template import CertificateTemplate
from models.ssh import SSHCertificateAuthority, SSHHost, SSHHostEnrollmentToken
from models.windows_profile import WindowsEnrollmentProfile

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '195_validity_bigint'
CENTURY = 3153600000  # 100 years in seconds, past the 2**31 - 1 of an integer
COLUMNS = (
    (SSHCertificateAuthority, 'default_ttl'), (SSHCertificateAuthority, 'max_ttl'),
    (SSHHostEnrollmentToken, 'validity_seconds'), (SSHHost, 'validity_seconds'),
    (CertificateTemplate, 'validity_seconds'), (WindowsEnrollmentProfile, 'validity_seconds'),
)
TEMPLATES = CertificateTemplate.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_after_194():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('194_discovery_protocol') + 1


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_models_hold_bigint_and_no_expiry():
    for model, column in COLUMNS:
        assert isinstance(model.__table__.columns[column].type, BigInteger), (model.__tablename__, column)
    assert not CertificateTemplate.__table__.columns['no_expiry'].nullable
    assert {(m.__tablename__, c) for m, c in COLUMNS} == set(_step().COLUMNS)


def test_sqlite_adds_no_expiry_idempotently_and_keeps_rows():
    conn = sqlite3.connect(':memory:')
    for table, column in _step().COLUMNS:
        conn.execute(f'CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, name TEXT)')
        if column not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} INTEGER')
    conn.execute(f"INSERT INTO {TEMPLATES} (name, validity_seconds) VALUES ('before', {CENTURY})")
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    assert conn.execute(f'SELECT name, validity_seconds, no_expiry FROM {TEMPLATES}').fetchone() == (
        'before', CENTURY, 0)


def test_sqlite_without_the_tables_does_nothing():
    _step().upgrade(sqlite3.connect(':memory:'))


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_widens_the_columns_idempotently():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_195_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table, column in _step().COLUMNS:
                conn.execute(text(f'CREATE TABLE IF NOT EXISTS {table} (id SERIAL PRIMARY KEY, name TEXT)'))
                conn.execute(text(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} INTEGER'))
            conn.execute(text(f"INSERT INTO {TEMPLATES} (name, validity_seconds) VALUES ('before', 3600)"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            for table, column in _step().COLUMNS:
                kind = next(c['type'] for c in inspect(conn).get_columns(table, schema=schema)
                            if c['name'] == column)
                assert isinstance(kind, BigInteger), (table, column, kind)
                conn.execute(text(f'UPDATE {table} SET {column} = :v'), {'v': CENTURY})
                conn.execute(text(f"INSERT INTO {table} (name, {column}) VALUES ('century', :v)"), {'v': CENTURY})
                assert conn.execute(text(f"SELECT {column} FROM {table} WHERE name = 'century'")).scalar() == CENTURY
            assert conn.execute(text(f"SELECT no_expiry FROM {TEMPLATES} WHERE name = 'before'")).scalar() is False
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

"""Step 193 (#491): the validation types, profiles and quotas of an EAB credential, NULL for every
existing credential, and the table of issuances the quotas count. Idempotent on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models.acme_models import AcmeEabCredential, AcmeEabIssuance

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '193_eab_restrictions_quotas'
CREDS = AcmeEabCredential.__tablename__
COLUMNS = {'allowed_validation_types', 'allowed_profiles', 'quotas'}


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_after_192():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('192_generated_keys') + 1


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_model_holds_the_columns_and_the_table():
    columns = {c.name for c in AcmeEabCredential.__table__.columns}
    assert COLUMNS <= columns
    assert AcmeEabIssuance.__tablename__ == 'acme_eab_issuances'
    assert {c.name for c in AcmeEabIssuance.__table__.columns} == {
        'id', 'eab_kid', 'order_id', 'validation_type', 'issued_at'}


def test_sqlite_adds_null_columns_and_the_table_idempotently():
    conn = sqlite3.connect(':memory:')
    conn.execute(f'CREATE TABLE {CREDS} (id INTEGER PRIMARY KEY, kid TEXT, allowed_domains TEXT)')
    conn.execute(f"INSERT INTO {CREDS} (kid, allowed_domains) VALUES ('k1', '[\"*\"]')")
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    present = {row[1] for row in conn.execute(f'PRAGMA table_info({CREDS})')}
    assert COLUMNS <= present
    row = conn.execute(f'SELECT allowed_validation_types, allowed_profiles, quotas FROM {CREDS}').fetchone()
    assert row == (None, None, None)
    conn.execute("INSERT INTO acme_eab_issuances (eab_kid, validation_type, issued_at) "
                 "VALUES ('k1', 'dv', '2026-12-10 00:00:00')")
    indexes = {r[1] for r in conn.execute("PRAGMA index_list('acme_eab_issuances')")}
    assert 'ix_acme_eab_issuances_kid_issued_at' in indexes


def test_sqlite_without_the_credentials_table_creates_the_ledger_alone():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute('SELECT COUNT(*) FROM acme_eab_issuances').fetchone() == (0,)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_null_columns_and_the_table_idempotently():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_193_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f'CREATE TABLE {CREDS} (id SERIAL PRIMARY KEY, kid TEXT, allowed_domains TEXT)'))
            conn.execute(text(f"INSERT INTO {CREDS} (kid) VALUES ('k1')"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            present = {c['name'] for c in inspect(conn).get_columns(CREDS, schema=schema)}
            assert COLUMNS <= present
            row = conn.execute(text(f'SELECT allowed_validation_types, allowed_profiles, quotas FROM {CREDS}')).one()
            assert tuple(row) == (None, None, None)
            conn.execute(text("INSERT INTO acme_eab_issuances (eab_kid, validation_type, issued_at) "
                              "VALUES ('k1', 'dv', '2026-12-10 00:00:00')"))
            assert conn.execute(text('SELECT COUNT(*) FROM acme_eab_issuances')).scalar() == 1
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

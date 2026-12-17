"""Step 198 (#503): the index that finds the audit entries of one resource, the model's own, on
both backends; a second run changes nothing, and an over-long bulk list stays out of it."""
import importlib
import os
import random
import sqlite3

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.schema import CreateIndex, CreateTable

from models import AuditLog

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '198_audit_resource_index'
INDEX = 'ix_audit_logs_resource'


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _index_sql(conn):
    return conn.execute("SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?", (INDEX,)).fetchone()


def test_the_step_runs_after_197():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('197_certificate_ids_never_reused') + 1


def test_sqlite_creates_the_index_of_the_model_once():
    dialect = sqlite_dialect.dialect()
    fresh = sqlite3.connect(':memory:')
    fresh.execute(str(CreateTable(AuditLog.__table__).compile(dialect=dialect)))
    for index in AuditLog.__table__.indexes:
        fresh.execute(str(CreateIndex(index).compile(dialect=dialect)))
    upgraded = sqlite3.connect(':memory:')
    upgraded.execute(str(CreateTable(AuditLog.__table__).compile(dialect=dialect)))
    upgraded.execute("INSERT INTO audit_logs (action, resource_type, resource_id) VALUES ('a', 'certificate', ?)",
                     (','.join(str(i) for i in range(1000)),))
    _step().upgrade(upgraded)
    _step().upgrade(upgraded)
    assert _index_sql(upgraded)[0].replace('IF NOT EXISTS ', '') == _index_sql(fresh)[0]
    assert upgraded.execute("SELECT COUNT(*) FROM audit_logs").fetchone() == (1,)


def test_a_database_without_the_table_is_left_alone():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert _index_sql(conn) is None


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_creates_the_index_once_whatever_an_old_entry_holds():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_198_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text("CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, resource_type VARCHAR(50), "
                              "resource_id TEXT)"))
            # A list written before the 1024 cap, too long for a btree row once compressed
            conn.execute(text("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('certificate', :v)"),
                         {'v': ','.join(str((i * 7919) % 1000003) for i in range(3000))})
            _step().upgrade(conn)
            _step().upgrade(conn)
            definition = conn.execute(text("SELECT indexdef FROM pg_indexes WHERE schemaname = :s "
                                           "AND indexname = :i"), {'s': schema, 'i': INDEX}).scalar()
            assert '(resource_type, resource_id)' in definition and 'octet_length(resource_id) <= 1024' in definition
            # 1024 random four-byte characters: too wide for an index row, so kept out of the index
            rng = random.Random(198)
            conn.execute(text("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('certificate', :v)"),
                         {'v': ''.join(chr(rng.randrange(0x20000, 0x2A6DF)) for _ in range(1024))})
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

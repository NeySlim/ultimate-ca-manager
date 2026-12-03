"""Step 186: users.totp_secret widened to VARCHAR(255), room for a Fernet token of the secret.

Widening only: the secrets stay as they are, a 3.4 node still serving during the upgrade reads
them. Idempotent on both backends; SQLite does not enforce a VARCHAR length and is left alone.
"""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from models import User

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '186_totp_secret_width'
USERS = User.__tablename__
TOKEN = 'gAAAAA' + 'x' * 134  # the length of a token of a 32-character secret


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_in_number_order():
    from migrations._from_2_254 import STEPS
    at = STEPS.index(STEP)
    assert all(int(s[:3]) < 186 for s in STEPS[:at])
    assert all(int(s[:3]) > 186 for s in STEPS[at + 1:])


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_sqlite_keeps_the_secrets_on_two_runs():
    conn = sqlite3.connect(':memory:')
    conn.execute(f"CREATE TABLE {USERS} (id INTEGER PRIMARY KEY, totp_secret VARCHAR(32))")
    conn.execute(f"INSERT INTO {USERS} VALUES (1, 'JBSWY3DPEHPK3PXP'), (2, NULL)")
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    assert conn.execute(f"SELECT totp_secret FROM {USERS} ORDER BY id").fetchall() == [
        ('JBSWY3DPEHPK3PXP',), (None,)]


def test_sqlite_without_the_table_changes_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []


def test_the_model_column_matches_the_step():
    column = User.__table__.c.totp_secret
    assert column.nullable and column.type.length == 255


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_widens_the_column_twice_and_keeps_the_secrets():
    schema = f"migtest_186_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    conn = engine.connect()
    try:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET search_path TO {schema}"))
        conn.execute(text(f"CREATE TABLE {USERS} (id INTEGER PRIMARY KEY, totp_secret VARCHAR(32))"))
        conn.execute(text(f"INSERT INTO {USERS} VALUES (1, 'JBSWY3DPEHPK3PXP'), (2, NULL)"))
        _step().upgrade(conn)
        _step().upgrade(conn)
        assert conn.execute(text(
            "SELECT character_maximum_length, is_nullable FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = :t AND column_name = 'totp_secret'"),
            {'s': schema, 't': USERS}).fetchone() == (255, 'YES')
        conn.execute(text(f"INSERT INTO {USERS} VALUES (3, :t)"), {'t': TOKEN})
        assert conn.execute(text(f"SELECT totp_secret FROM {USERS} ORDER BY id")).fetchall() == [
            ('JBSWY3DPEHPK3PXP',), (None,), (TOKEN,)]
    finally:
        conn.rollback()
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.commit()
        conn.close()
        engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_without_the_table_changes_nothing():
    schema = f"migtest_186e_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    conn = engine.connect()
    try:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET search_path TO {schema}"))
        _step().upgrade(conn)
        assert conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = :s"),
            {'s': schema}).scalar() == 0
    finally:
        conn.rollback()
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.commit()
        conn.close()
        engine.dispose()

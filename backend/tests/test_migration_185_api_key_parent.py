"""Migration 185: the key an API key descends from, a nullable column and its index added on both
backends, NULL (no parent) for the keys already there; a name longer than 100 characters, which
SQLite let through, is cut to 100. A second run keeps the values."""
import importlib
import os
import sqlite3
import uuid

import pytest
from sqlalchemy import create_engine, text

from models.api_key import APIKey

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
KEYS = APIKey.__tablename__
STEP = '185_api_key_parent'


def _migration():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_follows_every_lower_numbered_step():
    from migrations._from_2_254 import STEPS
    mine = STEPS.index(STEP)
    assert all(int(s.split('_')[0]) < 185 for s in STEPS[:mine])
    assert all(int(s.split('_')[0]) > 185 for s in STEPS[mine + 1:])


def _indexes_sqlite(conn):
    return {row[1] for row in conn.execute(f"PRAGMA index_list({KEYS})")}


def test_sqlite_adds_the_column_and_index_and_keeps_values_on_a_second_run():
    conn = sqlite3.connect(':memory:')
    conn.execute(f"CREATE TABLE {KEYS} (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL)")
    conn.execute(f"INSERT INTO {KEYS} VALUES (1, 'ci'), (2, ?)", ('n' * 130,))
    conn.commit()
    _migration().upgrade(conn)
    assert conn.execute(f"SELECT name, parent_key_hash FROM {KEYS} ORDER BY id").fetchall() == [
        ('ci', None), ('n' * 100, None)]
    assert 'ix_api_keys_parent_key_hash' in _indexes_sqlite(conn)
    conn.execute(f"UPDATE {KEYS} SET parent_key_hash = 'abc' WHERE id = 1")
    conn.commit()
    _migration().upgrade(conn)
    assert conn.execute(f"SELECT parent_key_hash FROM {KEYS} ORDER BY id").fetchall() == [('abc',), (None,)]


def test_sqlite_without_the_table_changes_nothing():
    conn = sqlite3.connect(':memory:')
    _migration().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []


def test_the_sqlalchemy_path_is_idempotent():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE {KEYS} (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL)"))
        conn.execute(text(f"INSERT INTO {KEYS} VALUES (1, 'ci')"))
        _migration().upgrade(conn)
        conn.execute(text(f"UPDATE {KEYS} SET parent_key_hash = 'abc'"))
        _migration().upgrade(conn)
        assert conn.execute(text(f"SELECT parent_key_hash FROM {KEYS}")).scalar() == 'abc'
    engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgres_adds_the_column_and_index_and_keeps_values_on_a_second_run():
    schema = f"migtest_185_{uuid.uuid4().hex[:10]}"
    engine = create_engine(PG_URL)
    conn = engine.connect()
    try:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET search_path TO {schema}"))
        conn.execute(text(f"CREATE TABLE {KEYS} (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL)"))
        conn.execute(text(f"INSERT INTO {KEYS} VALUES (1, 'ci'), (2, 'console')"))
        _migration().upgrade(conn)
        assert conn.execute(text(f"SELECT count(*) FROM {KEYS} WHERE parent_key_hash IS NULL")).scalar() == 2
        conn.execute(text(f"UPDATE {KEYS} SET parent_key_hash = 'abc' WHERE id = 2"))
        _migration().upgrade(conn)
        assert conn.execute(text(f"SELECT parent_key_hash FROM {KEYS} ORDER BY id")).fetchall() == [
            (None,), ('abc',)]
        assert conn.execute(text(
            "SELECT data_type, character_maximum_length, is_nullable FROM information_schema.columns "
            "WHERE table_schema = :s AND table_name = :t AND column_name = 'parent_key_hash'"),
            {'s': schema, 't': KEYS}).fetchone() == ('character varying', 255, 'YES')
        assert conn.execute(text(
            "SELECT count(*) FROM pg_indexes WHERE schemaname = :s AND indexname = 'ix_api_keys_parent_key_hash'"),
            {'s': schema}).scalar() == 1
    finally:
        conn.rollback()
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.commit()
        conn.close()
        engine.dispose()


def test_the_model_column_matches_the_step():
    column = APIKey.__table__.c.parent_key_hash
    assert column.nullable and str(column.type) == 'VARCHAR(255)'
    assert any(ix.name == 'ix_api_keys_parent_key_hash' for ix in APIKey.__table__.indexes)

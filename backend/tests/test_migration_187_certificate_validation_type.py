"""Step 187 (#477): certificates.validation_type, filled from each stored certificate in batches,
and its index; an unreadable certificate stays NULL. Idempotent on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import Certificate
from tests.test_certificates_validation_type import DV, EV, IV, OV, _pem

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '187_certificate_validation_type'
CERTS = Certificate.__tablename__
INDEX = 'ix_certificates_validation_type'
CREATE = f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, caref VARCHAR(36), crt TEXT)'


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _rows():
    return [(1, _pem('dv.test', [DV])), (2, _pem('ov.test', [OV])), (3, _pem('iv.test', [IV])),
            (4, _pem('ev.test', [EV])), (5, _pem('plain.test')), (6, _pem('ca.test', [OV], ca=True)),
            (7, _pem('both.test', [DV, OV])), (8, 'bm90IGEgY2VydGlmaWNhdGU='), (9, None), (10, ''),
            (11, '%%% not base64')]


EXPECTED = [(1, 'dv'), (2, 'ov'), (3, 'iv'), (4, 'ev'), (5, None), (6, None), (7, None), (8, None),
            (9, None), (10, None), (11, None)]


def test_the_step_runs_in_number_order():
    from migrations._from_2_254 import STEPS
    at = STEPS.index(STEP)
    assert all(int(s[:3]) < 187 for s in STEPS[:at])
    assert all(int(s[:3]) > 187 for s in STEPS[at + 1:])


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_model_carries_the_column_and_the_index():
    column = Certificate.__table__.c.validation_type
    assert column.nullable and column.type.length == 2
    assert {i.name: [c.name for c in i.columns] for i in Certificate.__table__.indexes}[INDEX] == ['validation_type']


def test_sqlite_backfills_in_batches_and_indexes_idempotently(monkeypatch):
    monkeypatch.setattr(_step(), '_BATCH', 3)  # several batches over the rows
    conn = sqlite3.connect(':memory:')
    conn.execute(CREATE)
    conn.executemany(f'INSERT INTO {CERTS} (id, crt) VALUES (?, ?)', _rows())
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    assert conn.execute(f'SELECT id, validation_type FROM {CERTS} ORDER BY id').fetchall() == EXPECTED
    assert [r[2] for r in conn.execute(f'PRAGMA index_info({INDEX})')] == ['validation_type']


def test_sqlite_a_second_run_keeps_what_was_written_since():
    conn = sqlite3.connect(':memory:')
    conn.execute(CREATE)
    conn.executemany(f'INSERT INTO {CERTS} (id, crt) VALUES (?, ?)', _rows()[:2])
    _step().upgrade(conn)
    conn.execute(f"UPDATE {CERTS} SET validation_type = 'ev' WHERE id = 2")
    _step().upgrade(conn)
    assert conn.execute(f'SELECT id, validation_type FROM {CERTS} ORDER BY id').fetchall() == [(1, 'dv'), (2, 'ev')]


def test_sqlite_notes_the_highest_id_it_read_for_the_catch_up():
    """The rows above it, inserted meanwhile by a node older than 3.7, are the catch-up task's."""
    from services.validation_type_catch_up import CURSOR_KEY
    conn = sqlite3.connect(':memory:')
    conn.execute(CREATE)
    conn.execute('CREATE TABLE system_config (id INTEGER PRIMARY KEY, key VARCHAR(100) UNIQUE, value TEXT)')
    conn.executemany(f'INSERT INTO {CERTS} (id, crt) VALUES (?, ?)', _rows())
    _step().upgrade(conn)
    _step().upgrade(conn)
    assert conn.execute('SELECT value FROM system_config WHERE key = ?', (CURSOR_KEY,)).fetchall() == [('11',)]


def test_sqlite_without_the_table_changes_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


def test_the_backfill_reads_the_table_in_batches(monkeypatch):
    """Never the whole table at once: each read is bounded by _BATCH."""
    monkeypatch.setattr(_step(), '_BATCH', 4)
    conn = sqlite3.connect(':memory:')
    conn.execute(CREATE)
    conn.executemany(f'INSERT INTO {CERTS} (id, crt) VALUES (?, ?)', _rows())
    reads = []
    original = _step()._values

    def spy(rows):
        reads.append(len(rows))
        return original(rows)
    monkeypatch.setattr(_step(), '_values', spy)
    _step().upgrade(conn)
    assert reads and max(reads) <= 4 and sum(reads) == 9  # the rows holding a crt


def test_the_app_schema_carries_the_column_and_the_index(app):
    from models import db
    with app.app_context():
        inspector = inspect(db.engine)
        assert 'validation_type' in {c['name'] for c in inspector.get_columns(CERTS)}
        assert INDEX in {i['name'] for i in inspector.get_indexes(CERTS)}


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_backfills_and_indexes_idempotently(monkeypatch):
    from services.validation_type_catch_up import CURSOR_KEY
    from tests.conftest import pg_bench_exclusive
    monkeypatch.setattr(_step(), '_BATCH', 3)
    schema = f"migtest_187_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f'CREATE TABLE {CERTS} (id SERIAL PRIMARY KEY, caref VARCHAR(36), crt TEXT)'))
            conn.execute(text('CREATE TABLE system_config (id SERIAL PRIMARY KEY, key VARCHAR(100) UNIQUE, value TEXT)'))
            conn.execute(text(f'INSERT INTO {CERTS} (id, crt) VALUES (:id, :crt)'),
                         [{'id': i, 'crt': c} for i, c in _rows()])
            _step().upgrade(conn)
            _step().upgrade(conn)
            assert conn.execute(text(f'SELECT id, validation_type FROM {CERTS} ORDER BY id')).fetchall() == EXPECTED
            indexes = {i['name']: i['column_names'] for i in inspect(conn).get_indexes(CERTS, schema=schema)}
            assert indexes[INDEX] == ['validation_type']
            column = next(c for c in inspect(conn).get_columns(CERTS, schema=schema) if c['name'] == 'validation_type')
            assert column['nullable'] and column['type'].length == 2
            assert conn.execute(text('SELECT value FROM system_config WHERE key = :k'),
                                {'k': CURSOR_KEY}).fetchall() == [('11',)]
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

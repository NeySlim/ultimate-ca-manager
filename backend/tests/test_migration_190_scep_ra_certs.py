"""Step 190 (#481): scep_profiles.ra_enabled, false on the profiles already there, and the
scep_ra_certs table of the model; a second run keeps what was written since, on both backends."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import CA, Certificate
from models.scep import ScepProfile
from models.scep_ra_cert import ScepRaCert

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '190_scep_ra_certs'
PROFILES = ScepProfile.__tablename__
CERTS = Certificate.__tablename__
TABLE = ScepRaCert.__table__
# The 3.6 shape of the two tables the step names, one row in each
TABLES = (f'CREATE TABLE {PROFILES} (id INTEGER PRIMARY KEY, name VARCHAR(100))',
          f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, refid VARCHAR(36))')
ROWS = (f"INSERT INTO {PROFILES} (id, name) VALUES (1, 'intune')",
        f"INSERT INTO {CERTS} (id, refid) VALUES (1, 'ra')")
POINTER = (f"INSERT INTO {TABLE.name} (profile_id, certificate_id, serial_number, issuer_fingerprint, role) "
           "VALUES (1, 1, '42', 'f', 'current')")
READ = (f'SELECT name, ra_enabled FROM {PROFILES}',
        f'SELECT profile_id, certificate_id, serial_number, role FROM {TABLE.name}')


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_in_number_order():
    from migrations._from_2_254 import STEPS
    at = STEPS.index(STEP)
    assert STEPS[at - 1] == '189_certificate_no_rev_avail' and all(int(s[:3]) > 190 for s in STEPS[at + 1:])


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_the_model_carries_the_column_and_the_table():
    column = ScepProfile.__table__.c.ra_enabled
    assert not column.nullable and column.default.arg is False
    assert {c.name for c in TABLE.constraints if c.name} >= {'uq_scep_ra_certs_profile_role'}


def test_sqlite_twice_on_a_36_database():
    conn = sqlite3.connect(':memory:')
    for sql in TABLES + ROWS:
        conn.execute(sql)
    conn.commit()
    _step().upgrade(conn)
    assert conn.execute(READ[0]).fetchall() == [('intune', 0)]
    conn.execute(f'UPDATE {PROFILES} SET ra_enabled = 1')
    conn.execute(POINTER)
    conn.commit()
    _step().upgrade(conn)
    assert [conn.execute(sql).fetchall() for sql in READ] == [[('intune', 1)], [(1, 1, '42', 'current')]]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(POINTER)  # one current per profile


def test_sqlite_without_the_tables_changes_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


def _as_36(conn, execute):
    """The whole schema of this version less the column and the table: a 3.6 database."""
    from models import db
    db.metadata.create_all(conn)
    execute(f'DROP TABLE {TABLE.name}')
    execute(f'ALTER TABLE {PROFILES} DROP COLUMN ra_enabled')


def _check_the_real_schema(conn, schema=None):
    columns = {c['name']: c for c in inspect(conn).get_columns(TABLE.name, schema=schema)}
    assert set(columns) == {c.name for c in TABLE.columns}
    assert {i['name'] for i in inspect(conn).get_indexes(TABLE.name, schema=schema)} >= {
        i.name for i in TABLE.indexes}
    uniques = inspect(conn).get_unique_constraints(TABLE.name, schema=schema)
    assert [sorted(u['column_names']) for u in uniques] == [['profile_id', 'role']]
    assert not {c['name']: c for c in inspect(conn).get_columns(PROFILES, schema=schema)}[
        'ra_enabled']['nullable']


def test_sqlite_twice_on_the_real_36_schema(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ucm36.db'}")
    with engine.begin() as conn:
        _as_36(conn, lambda sql: conn.execute(text(sql)))
        conn.execute(text(f"INSERT INTO {PROFILES} (id, name, url_slug, enabled, ca_refid, auto_approve, "
                          f"intune_enabled) VALUES (1, 'intune', 'intune', 1, 'ca', 0, 0)"))
    engine.dispose()
    conn = sqlite3.connect(tmp_path / 'ucm36.db')
    for _ in range(2):
        _step().upgrade(conn)
        assert conn.execute(READ[0]).fetchall() == [('intune', 0)]
    conn.close()
    engine = create_engine(f"sqlite:///{tmp_path / 'ucm36.db'}")
    with engine.connect() as conn:
        _check_the_real_schema(conn)
    engine.dispose()


def test_the_app_schema_carries_the_column_and_the_table(app):
    from models import db
    with app.app_context():
        inspector = inspect(db.engine)
        assert 'ra_enabled' in {c['name'] for c in inspector.get_columns(PROFILES)}
        assert TABLE.name in inspector.get_table_names()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_twice_on_the_real_36_schema():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_190_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _as_36(conn, lambda sql: conn.execute(text(sql)))
            conn.execute(text(f"INSERT INTO {CA.__tablename__} (id, refid, descr, crt) VALUES (1, 'ca', 'ca', 'x')"))
            conn.execute(text(f"INSERT INTO {PROFILES} (id, name, url_slug, enabled, ca_refid, auto_approve, "
                              f"intune_enabled) VALUES (1, 'intune', 'intune', TRUE, 'ca', FALSE, FALSE)"))
            conn.execute(text(f"INSERT INTO {CERTS} (id, refid, descr) VALUES (1, 'ra', 'ra')"))
            _step().upgrade(conn)
            assert conn.execute(text(READ[0])).fetchall() == [('intune', False)]
            conn.execute(text(f'UPDATE {PROFILES} SET ra_enabled = TRUE'))
            conn.execute(text(POINTER))
            _step().upgrade(conn)
            assert [conn.execute(text(sql)).fetchall() for sql in READ] == [
                [('intune', True)], [(1, 1, '42', 'current')]]
            _check_the_real_schema(conn, schema)
            # A deleted profile takes its pointers with it
            conn.execute(text(f'DELETE FROM {PROFILES}'))
            assert conn.execute(text(f'SELECT count(*) FROM {TABLE.name}')).scalar() == 0
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

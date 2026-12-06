"""Step 188 (#477): durations in seconds beside the days, the noRevAvail flag of a certificate and
the per-CA exemption, set on the CAs already there; a second run keeps what was written since."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import CA, Certificate
from models.certificate_template import CertificateTemplate
from models.windows_profile import WindowsEnrollmentProfile

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '188_validity_seconds'
TEMPLATES = CertificateTemplate.__tablename__
PROFILES = WindowsEnrollmentProfile.__tablename__
CERTS = Certificate.__tablename__
CAS = CA.__tablename__
# The 3.6 shape of the four tables, one row in each
TABLES = (f'CREATE TABLE {TEMPLATES} (id INTEGER PRIMARY KEY, validity_days INTEGER)',
          f'CREATE TABLE {PROFILES} (id INTEGER PRIMARY KEY, validity_days INTEGER NOT NULL DEFAULT 365)',
          f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, crt TEXT)',
          f'CREATE TABLE {CAS} (id INTEGER PRIMARY KEY, refid VARCHAR(36))')
ROWS = (f'INSERT INTO {TEMPLATES} (id, validity_days) VALUES (1, 397)',
        f'INSERT INTO {PROFILES} (id, validity_days) VALUES (1, 365)',
        f"INSERT INTO {CERTS} (id, crt) VALUES (1, 'x')",
        f"INSERT INTO {CAS} (id, refid) VALUES (1, 'existing')")
READ = (f'SELECT validity_days, validity_seconds FROM {TEMPLATES}',
        f'SELECT validity_days, validity_seconds FROM {PROFILES}',
        f'SELECT no_rev_avail FROM {CERTS}',
        f'SELECT refid, short_lived_revocation FROM {CAS} ORDER BY id')
WRITTEN_SINCE = (f'UPDATE {TEMPLATES} SET validity_days = 1, validity_seconds = 3600',
                 f'UPDATE {CAS} SET short_lived_revocation = FALSE')


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_in_number_order():
    from migrations._from_2_254 import STEPS
    at = STEPS.index(STEP)
    assert STEPS[at - 1] == '187_certificate_validation_type' and all(int(s[:3]) > 188 for s in STEPS[at + 1:])


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_the_models_carry_the_columns():
    assert CertificateTemplate.__table__.c.validity_seconds.nullable
    assert WindowsEnrollmentProfile.__table__.c.validity_seconds.nullable
    assert not Certificate.__table__.c.no_rev_avail.nullable
    assert not CA.__table__.c.short_lived_revocation.nullable


def test_a_ca_created_after_the_upgrade_has_no_exemption(app):
    """Only the CAs that existed before 3.7 keep publishing revocation for every leaf."""
    with app.app_context():
        assert CA(refid='new', descr='new').short_lived_revocation in (False, None)
        assert CA.__table__.c.short_lived_revocation.default.arg is False


def test_sqlite_twice_on_a_36_database():
    conn = sqlite3.connect(':memory:')
    for sql in TABLES + ROWS:
        conn.execute(sql)
    conn.commit()
    _step().upgrade(conn)
    assert [conn.execute(sql).fetchall() for sql in READ] == [[(397, None)], [(365, None)], [(0,)], [('existing', 1)]]
    for sql in WRITTEN_SINCE:
        conn.execute(sql.replace('FALSE', '0'))
    conn.commit()
    _step().upgrade(conn)
    assert [conn.execute(sql).fetchall() for sql in READ] == [[(1, 3600)], [(365, None)], [(0,)], [('existing', 0)]]


NEW = ((TEMPLATES, 'validity_seconds'), (PROFILES, 'validity_seconds'), (CERTS, 'no_rev_avail'),
       (CAS, 'short_lived_revocation'))
REAL_ROWS = (f"INSERT INTO {TEMPLATES} (id, name, template_type, extensions_template, validity_days) "
             f"VALUES (1, 'web', 'web_server', '{{}}', 397)",
             f"INSERT INTO {PROFILES} (id, name, is_default, enabled, policy_id, policy_oid_root, validity_days) "
             f"VALUES (1, 'p', FALSE, TRUE, 'pid', '1.2.3', 365)",
             f"INSERT INTO {CERTS} (id, refid, descr) VALUES (1, 'leaf', 'leaf')",
             f"INSERT INTO {CAS} (id, refid, descr, crt) VALUES (1, 'existing', 'existing', 'x')")


def _as_36(conn, execute):
    """The whole schema of this version less the four columns: a 3.6 database."""
    from models import db
    db.metadata.create_all(conn)
    for table, column in NEW:
        execute(f'ALTER TABLE {table} DROP COLUMN {column}')
    for sql in REAL_ROWS:
        execute(sql)


def test_sqlite_twice_on_the_real_36_schema(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ucm36.db'}")
    with engine.begin() as conn:
        _as_36(conn, lambda sql: conn.execute(text(sql)))
    engine.dispose()
    conn = sqlite3.connect(tmp_path / 'ucm36.db')
    _step().upgrade(conn)
    assert [conn.execute(sql).fetchall() for sql in READ] == [[(397, None)], [(365, None)], [(0,)], [('existing', 1)]]
    _step().upgrade(conn)
    assert [conn.execute(sql).fetchall() for sql in READ] == [[(397, None)], [(365, None)], [(0,)], [('existing', 1)]]
    conn.close()


def test_sqlite_without_the_tables_changes_nothing():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


def test_the_app_schema_carries_the_columns(app):
    from models import db
    with app.app_context():
        inspector = inspect(db.engine)
        for table, column in ((TEMPLATES, 'validity_seconds'), (PROFILES, 'validity_seconds'),
                              (CERTS, 'no_rev_avail'), (CAS, 'short_lived_revocation')):
            assert column in {c['name'] for c in inspector.get_columns(table)}, (table, column)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_twice_on_the_real_36_schema():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_188r_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _as_36(conn, lambda sql: conn.execute(text(sql)))
            for _ in range(2):
                _step().upgrade(conn)
                assert [conn.execute(text(sql)).fetchall() for sql in READ] == [
                    [(397, None)], [(365, None)], [(False,)], [('existing', True)]]
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_twice_on_a_36_database():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_188_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for sql in TABLES + ROWS:
                conn.execute(text(sql))
            _step().upgrade(conn)
            assert [conn.execute(text(sql)).fetchall() for sql in READ] == [
                [(397, None)], [(365, None)], [(False,)], [('existing', True)]]
            # A CA inserted afterwards without naming the column has no exemption
            conn.execute(text(f"INSERT INTO {CAS} (id, refid) VALUES (2, 'after')"))
            for sql in WRITTEN_SINCE:
                conn.execute(text(sql))
            _step().upgrade(conn)
            assert [conn.execute(text(sql)).fetchall() for sql in READ] == [
                [(1, 3600)], [(365, None)], [(False,)], [('existing', False), ('after', False)]]
            columns = {c['name']: c for c in inspect(conn).get_columns(CERTS, schema=schema)}
            assert not columns['no_rev_avail']['nullable']
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

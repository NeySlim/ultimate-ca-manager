"""Step 215: a replaced CA certificate says who issued it and whether it is revoked. Idempotent on both
backends, on a base upgraded from 2.254 (step 182 just ran) as on a 3.13 one (rows already there)."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import CA
from models.ca_previous_certificate import CAPreviousCertificate

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '215_ca_previous_certificate_issuer'
TABLE, CAS = CAPreviousCertificate.__tablename__, CA.__tablename__
ADDED = {'issuer', 'issuer_caref', 'revoked', 'revoked_at', 'revoke_reason'}
ROW = (f"INSERT INTO {TABLE} (ca_id, crt, fingerprint_sha256, serial_number, replaced_at) "
       "VALUES (1, 'crt', '{0}', '0', '2026-11-28 10:00:00')")


def _step(name=STEP):
    return importlib.import_module(f'migrations._from_2_254.{name}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) > STEPS.index('182_ca_previous_certificates')
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def _checked(run):
    """The 3.13 rows, the step twice, then a row an older node writes without the new columns."""
    run(f'CREATE TABLE {CAS} (id INTEGER PRIMARY KEY, subject TEXT)')
    run(f"INSERT INTO {CAS} VALUES (1, 'CN=Root')")


def test_sqlite_adds_the_columns_once_and_names_the_self_signed_issuer():
    conn = sqlite3.connect(':memory:')
    _checked(conn.execute)
    _step('182_ca_previous_certificates').upgrade(conn)
    conn.execute(ROW.format('f1'))
    conn.commit()
    _step().upgrade(conn)
    conn.execute(f"UPDATE {TABLE} SET revoked = 1, issuer = 'CN=Other'")
    _step().upgrade(conn)
    conn.execute(ROW.format('f2'))
    assert conn.execute(f'SELECT issuer, issuer_caref, revoked FROM {TABLE} ORDER BY id').fetchall() == [
        ('CN=Other', None, 1), (None, None, 0)]
    _step().upgrade(conn)
    assert conn.execute(f"SELECT issuer FROM {TABLE} WHERE fingerprint_sha256 = 'f2'").fetchone() == ('CN=Root',)


def test_sqlite_does_nothing_without_the_table():
    _step().upgrade(sqlite3.connect(':memory:'))


def test_the_columns_and_indexes_are_those_of_the_model():
    engine = create_engine('sqlite://')
    raw = engine.raw_connection()
    _checked(raw.driver_connection.execute)
    _step('182_ca_previous_certificates').upgrade(raw.driver_connection)
    _step().upgrade(raw.driver_connection)
    with engine.connect() as conn:
        found = {c['name']: c for c in inspect(conn).get_columns(TABLE)}
        assert set(found) == {c.name for c in CAPreviousCertificate.__table__.columns} and ADDED <= set(found)
        assert found['revoked']['nullable'] is False
        assert {i['name'] for i in inspect(conn).get_indexes(TABLE)} >= {
            i.name for i in CAPreviousCertificate.__table__.indexes}
    engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_the_columns_once_and_names_the_self_signed_issuer():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_215_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)  # without the table: nothing
            _checked(lambda sql: conn.execute(text(sql)))
            _step('182_ca_previous_certificates').upgrade(conn)
            conn.execute(text(ROW.format('f1').replace("'2026-11-28 10:00:00'", 'now()')))
            _step().upgrade(conn)
            conn.execute(text(f"UPDATE {TABLE} SET revoked = TRUE"))
            _step().upgrade(conn)
            conn.execute(text(ROW.format('f2').replace("'2026-11-28 10:00:00'", 'now()')))
            got = conn.execute(text(f'SELECT issuer, issuer_caref, revoked FROM {TABLE} ORDER BY id')).fetchall()
            assert [tuple(r) for r in got] == [('CN=Root', None, True), (None, None, False)]
            assert {c['name'] for c in inspect(conn).get_columns(TABLE, schema=schema)} == {
                c.name for c in CAPreviousCertificate.__table__.columns}
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

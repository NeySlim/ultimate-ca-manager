"""Migration 182: ca_previous_certificates, the certificates a CA carried before a same-key reissue,
created once on both backends with the columns of the model; a second run keeps the rows and a
deleted CA takes its rows with it."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models.ca_previous_certificate import CAPreviousCertificate

PG_URL = os.getenv('UCM_TEST_PG_URL')
TABLE = CAPreviousCertificate.__table__
# Added by step 215 (tests/test_migration_215_ca_previous_certificate_issuer.py)
LATER = {'issuer', 'issuer_caref', 'revoked', 'revoked_at', 'revoke_reason'}
CAS = "CREATE TABLE certificate_authorities (id INTEGER PRIMARY KEY)"
ROW = ("INSERT INTO ca_previous_certificates (ca_id, crt, fingerprint_sha256, serial_number, replaced_at) "
       "VALUES (1, 'crt', 'f', '0', '2026-11-28 10:00:00')")


def _migration():
    return importlib.import_module('migrations._from_2_254.182_ca_previous_certificates')


def test_the_step_runs_in_number_order():
    from migrations._from_2_254 import STEPS
    own = STEPS.index('182_ca_previous_certificates')
    assert all((int(s[:3]) < 182) == (i < own) for i, s in enumerate(STEPS) if i != own)


def test_sqlite_creates_the_table_and_keeps_rows_on_a_second_run():
    conn = sqlite3.connect(':memory:')
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(CAS)
    conn.execute("INSERT INTO certificate_authorities VALUES (1)")
    _migration().upgrade(conn)
    conn.execute(ROW)
    conn.commit()
    _migration().upgrade(conn)
    assert conn.execute("SELECT serial_number, reason FROM ca_previous_certificates").fetchall() == [
        ('0', 'serial_reissue')]
    conn.execute("DELETE FROM certificate_authorities")
    assert conn.execute("SELECT count(*) FROM ca_previous_certificates").fetchone() == (0,)


def test_the_columns_are_those_of_the_model():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        conn.execute(text(CAS))
        _migration().upgrade(conn)
        _migration().upgrade(conn)
        assert {c['name'] for c in inspect(conn).get_columns(TABLE.name)} == {c.name for c in TABLE.columns} - LATER
        assert 'ix_ca_previous_certificates_ca_id' in {i['name'] for i in inspect(conn).get_indexes(TABLE.name)}
    engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL not set')
def test_postgres_creates_the_table_once():
    schema = f"migtest_182_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    conn = engine.connect()
    try:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET search_path TO {schema}"))
        conn.execute(text(CAS))
        conn.execute(text("INSERT INTO certificate_authorities VALUES (1)"))
        _migration().upgrade(conn)
        conn.execute(text(ROW.replace("'2026-11-28 10:00:00'", 'now()')))
        _migration().upgrade(conn)
        assert conn.execute(text("SELECT reason FROM ca_previous_certificates")).scalar() == 'serial_reissue'
        columns = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = :s AND table_name = :t"),
            {'s': schema, 't': TABLE.name})}
        assert columns == {c.name for c in TABLE.columns} - LATER
        conn.execute(text("DELETE FROM certificate_authorities"))
        assert conn.execute(text("SELECT count(*) FROM ca_previous_certificates")).scalar() == 0
    finally:
        conn.rollback()
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        conn.commit()
        conn.close()
        engine.dispose()

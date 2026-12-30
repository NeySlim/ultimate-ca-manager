"""Steps 223 and 224 (#531): the hosts a scan handled, the outcome counts of a run and the handshake of
a certificate found. Both backends; a second run changes nothing; the rows of before hold NULL."""
import importlib
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models.discovered_certificate import DiscoveredCertificate, DiscoveryHostResult, ScanRun

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
NAMES = ('223_discovery_host_results', '224_discovered_certificate_handshake')
HOSTS, RUNS, FOUND = (m.__tablename__ for m in (DiscoveryHostResult, ScanRun, DiscoveredCertificate))
ADDED = ('handshake_fingerprint', 'tls_version', 'cipher', 'presented_chain')


def _upgrade(conn):
    for _twice in range(2):
        for name in NAMES:
            importlib.import_module(f'migrations._from_2_254.{name}').upgrade(conn)


def _check(conn, **where):
    seen = inspect(conn)
    columns = {c['name']: c['nullable'] for c in seen.get_columns(HOSTS, **where) if c['name'] != 'id'}
    assert columns == {c.name: c.nullable for c in DiscoveryHostResult.__table__.columns if c.name != 'id'}
    assert {(i['name'], tuple(i['column_names'])) for i in seen.get_indexes(HOSTS, **where)} == {
        (i.name, tuple(c.name for c in i.columns)) for i in DiscoveryHostResult.__table__.indexes}
    assert {(k['referred_table'], k['options'].get('ondelete')) for k in seen.get_foreign_keys(HOSTS, **where)} == {
        (RUNS, 'CASCADE'), (FOUND, 'SET NULL')}
    assert conn.execute(text(f'SELECT outcome_counts FROM {RUNS}')).all() == [(None,)]
    assert conn.execute(text(f"SELECT {', '.join(ADDED)} FROM {FOUND}")).all() == [(None,) * 4]


def test_the_steps_follow_222():
    from migrations._from_2_254 import STEPS
    at = STEPS.index('222_crl_number_bigint')
    assert STEPS[at + 1:at + 3] == NAMES


def test_sqlite():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        raw = conn.connection.driver_connection
        for table in (RUNS, FOUND):
            raw.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)')
            raw.execute(f"INSERT INTO {table} (name) VALUES ('before')")
        _upgrade(raw)
        _check(conn)
    engine.dispose()


def test_sqlite_without_the_tables_does_nothing():
    conn = sqlite3.connect(':memory:')
    _upgrade(conn)
    assert conn.execute('SELECT count(*) FROM sqlite_master').fetchone() == (0,)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_223_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table in (RUNS, FOUND):
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY, name TEXT, serial_number VARCHAR(100))'))
                conn.execute(text(f"INSERT INTO {table} (name) VALUES ('before')"))
            _upgrade(conn)
            _check(conn, schema=schema)
            kinds = {c['name']: str(c['type']) for c in inspect(conn).get_columns(FOUND, schema=schema)}
            assert {kinds[n] for n in ('serial_number', 'tls_version', 'cipher')} == {'TEXT'}
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

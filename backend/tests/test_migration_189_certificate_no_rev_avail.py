"""Step 189 (#477): certificates.no_rev_avail read from each stored certificate, in batches, so a
certificate imported before 3.7 that carries noRevAvail (RFC 9608) says so. Idempotent on both backends."""
import base64
import datetime
import importlib
import os
import sqlite3

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, text

from models import Certificate
from utils.ca_pointer_extensions import NO_REV_AVAIL_OID

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '189_certificate_no_rev_avail'
CERTS = Certificate.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _pem(cn, no_rev_avail=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=3)))
    if no_rev_avail:
        builder = builder.add_extension(x509.UnrecognizedExtension(NO_REV_AVAIL_OID, b'\x05\x00'), critical=False)
    return base64.b64encode(builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)).decode()


def _rows():
    return [(1, _pem('a.test', True)), (2, _pem('b.test')), (3, 'bm90IGEgY2VydGlmaWNhdGU='), (4, None),
            (5, ''), (6, _pem('c.test', True)), (7, '%%% not base64')]


EXPECTED = [(1, 1), (2, 0), (3, 0), (4, 0), (5, 0), (6, 1), (7, 0)]
CREATE = f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, crt TEXT, no_rev_avail BOOLEAN NOT NULL DEFAULT 0)'


def test_the_step_runs_after_188():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('188_validity_seconds') + 1


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_sqlite_reads_every_certificate_in_batches_idempotently(monkeypatch):
    monkeypatch.setattr(_step(), '_BATCH', 2)
    conn = sqlite3.connect(':memory:')
    conn.execute(CREATE)
    conn.executemany(f'INSERT INTO {CERTS} (id, crt) VALUES (?, ?)', _rows())
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    assert conn.execute(f'SELECT id, no_rev_avail FROM {CERTS} ORDER BY id').fetchall() == EXPECTED


def test_sqlite_without_the_column_changes_nothing():
    conn = sqlite3.connect(':memory:')
    conn.execute(f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, crt TEXT)')
    _step().upgrade(conn)
    _step().upgrade(sqlite3.connect(':memory:'))


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_reads_every_certificate_idempotently(monkeypatch):
    from tests.conftest import pg_bench_exclusive
    monkeypatch.setattr(_step(), '_BATCH', 2)
    schema = f"migtest_189_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f'CREATE TABLE {CERTS} (id SERIAL PRIMARY KEY, crt TEXT, '
                              'no_rev_avail BOOLEAN NOT NULL DEFAULT FALSE)'))
            conn.execute(text(f'INSERT INTO {CERTS} (id, crt) VALUES (:id, :crt)'),
                         [{'id': i, 'crt': c} for i, c in _rows()])
            _step().upgrade(conn)
            _step().upgrade(conn)
            got = conn.execute(text(f'SELECT id, no_rev_avail FROM {CERTS} ORDER BY id')).fetchall()
            assert [(i, int(v)) for i, v in got] == EXPECTED
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

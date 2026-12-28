"""Step 213: the link of an earlier certificate to the record that replaced it, NULL on every row already
there, and the digest of the certificate an open key recovery names. No revocation is lifted. Idempotent
on both backends; a node of the release before inserts without the columns."""
import base64
import hashlib
import importlib
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from sqlalchemy import DateTime, create_engine, inspect, text

from models import Certificate, RevokedSerial
from models.key_recovery import KeyRecoveryRequest

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '213_previous_certificate_versions'
CERTS, REQUESTS = Certificate.__tablename__, KeyRecoveryRequest.__tablename__
SERIALS = RevokedSerial.__tablename__
NEW = {CERTS: ('version_of_id', 'replaced_at', 'old_certificate_policy', 'planned_revocation_at',
               'replacement_deployed_at'),
       REQUESTS: ('cert_sha256',)}
ASKED = datetime(2026, 12, 1, 10)


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _stored():
    """(column value, SHA-256 of the DER) of a throwaway certificate."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'step213.test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(7).not_valid_before(now).not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    return (base64.b64encode(cert.public_bytes(Encoding.PEM)).decode(),
            hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest())


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('212_ca_revocations_shifted_by_the_server_zone') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_the_models_hold_the_columns():
    for model, names in ((Certificate, NEW[CERTS]), (KeyRecoveryRequest, NEW[REQUESTS])):
        for name in names:
            column = model.__table__.columns[name]
            assert column.nullable and column.default is None


def _of_3_13(run, stamp):
    """The three tables as 3.13 left them, a renewed certificate and requests asked before and after it."""
    run(f'CREATE TABLE {CERTS} (id INTEGER PRIMARY KEY, refid TEXT, crt TEXT, archived BOOLEAN, renewed_at {stamp})')
    run(f'CREATE TABLE {REQUESTS} (id INTEGER PRIMARY KEY, cert_id INTEGER, cert_refid TEXT, status TEXT, '
        f'requested_at {stamp})')
    run(f'CREATE TABLE {SERIALS} (serial_number TEXT, revoke_reason TEXT)')
    crt, digest = _stored()
    run(f"INSERT INTO {CERTS} VALUES (1, 'kept', '{crt}', FALSE, NULL), "
        f"(2, 'renewed', '{crt}', FALSE, '{ASKED + timedelta(days=1)}'), (3, 'broken', 'bm90', FALSE, NULL)")
    run(f"INSERT INTO {REQUESTS} VALUES (1, 1, 'kept', 'approved', '{ASKED}'), (2, 2, 'renewed', 'pending', '{ASKED}'), "
        f"(3, 1, 'kept', 'completed', '{ASKED}'), (4, 1, 'other', 'pending', '{ASKED}'), (5, 3, 'broken', 'pending', '{ASKED}')")
    run(f"INSERT INTO {SERIALS} VALUES ('42', 'superseded')")
    return digest


def _check(fetch, digest):
    names = ', '.join(NEW[CERTS])
    assert fetch(f'SELECT DISTINCT {names} FROM {CERTS}') == [(None,) * 5]
    # Only an open request whose certificate is still the one asked for gets a digest
    assert fetch(f'SELECT id, cert_sha256 FROM {REQUESTS} ORDER BY id') == [
        (1, digest), (2, None), (3, None), (4, None), (5, None)]
    assert fetch(f'SELECT serial_number, revoke_reason FROM {SERIALS}') == [('42', 'superseded')]


def test_sqlite_adds_them_idempotently_and_lifts_no_revocation():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    digest = _of_3_13(conn.execute, 'DATETIME')
    conn.commit()
    for _ in range(2):
        _step().upgrade(conn)
        _check(lambda sql: conn.execute(sql).fetchall(), digest)
    conn.execute(f'UPDATE {CERTS} SET version_of_id = 1 WHERE id = 2')
    conn.execute(f"INSERT INTO {CERTS} (id, refid) VALUES (9, 'older node')")
    _step().upgrade(conn)
    assert conn.execute(f'SELECT id, version_of_id FROM {CERTS} ORDER BY id').fetchall() == [
        (1, None), (2, 1), (3, None), (9, None)]
    assert ('ix_certificates_version_of_id', 1) in {(r[1], r[4]) for r in conn.execute(f'PRAGMA index_list({CERTS})')}  # partial


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_adds_them_idempotently_and_lifts_no_revocation():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_213_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            digest = _of_3_13(lambda sql: conn.execute(text(sql)), 'TIMESTAMP')
            for _ in range(2):
                _step().upgrade(conn)
                _check(lambda sql: [tuple(r) for r in conn.execute(text(sql))], digest)
            inspector = inspect(conn)
            columns = {c['name']: c for c in inspector.get_columns(CERTS, schema=schema)}
            for name in ('replaced_at', 'planned_revocation_at', 'replacement_deployed_at'):
                assert isinstance(columns[name]['type'], DateTime) and not columns[name]['type'].timezone
            assert 'ix_certificates_version_of_id' in {i['name'] for i in inspector.get_indexes(CERTS, schema=schema)}
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

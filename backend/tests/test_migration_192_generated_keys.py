"""Step 192 (#483): generated_keys, filled from the certificates, CAs, HSM keys, SSH CAs and deployment
targets whose key UCM generated ('generated') or held at the upgrade, its origin unrecorded before 3.7
('presumed').
Idempotent on both backends."""
import base64
import hashlib
import importlib
import os
import sqlite3
from datetime import datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, text

from models import CA, Certificate
from models.generated_key import GeneratedKeyRecord

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '192_generated_keys'
NAME = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'step 192')])


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _digest(key):
    return hashlib.sha256(key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()


def _crt(key):
    now = datetime(2026, 1, 1)
    cert = (x509.CertificateBuilder().subject_name(NAME).issuer_name(NAME).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    return base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()


def _csr(key):
    csr = x509.CertificateSigningRequestBuilder().subject_name(NAME).sign(key, hashes.SHA256())
    return base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode()


def _rows():
    """(table, imported_from, crt, csr, prv) and {digest: origin} the step keeps from them."""
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(19)]
    rows = [
        (Certificate.__tablename__, 'generated', _crt(keys[0]), None, None),
        (Certificate.__tablename__, 'csr_generated', None, _csr(keys[1]), None),
        (Certificate.__tablename__, 'manual', _crt(keys[2]), None, None),  # the subscriber's own key
        (CA.__tablename__, 'generated', _crt(keys[3]), None, None),
        (CA.__tablename__, 'external_csr', '', _csr(keys[4]), None),
        (CA.__tablename__, 'imported', _crt(keys[5]), None, None),
        (Certificate.__tablename__, 'generated', 'not base64', None, None),
        # Held with no recorded origin: a re-key, EST serverkeygen, a CSR UCM generated and signed
        (Certificate.__tablename__, None, _crt(keys[6]), None, 'key'),
        (Certificate.__tablename__, 'csr_signed', _crt(keys[7]), None, 'key'),
        (Certificate.__tablename__, 'acme_client', _crt(keys[8]), None, 'key'),
        (CA.__tablename__, None, _crt(keys[9]), None, 'key'),
        # Imported with its key: held all the same, the origin of a re-keyed one unknown
        (Certificate.__tablename__, 'manual', _crt(keys[10]), None, 'key'),
        (Certificate.__tablename__, 'msca:forest', _crt(keys[11]), None, 'key'),
        (CA.__tablename__, 'opnsense', _crt(keys[13]), None, 'key'),
        (CA.__tablename__, 'smart_import', _crt(keys[14]), None, 'key'),
        # Held by nobody here
        (Certificate.__tablename__, 'csr_signed', _crt(keys[12]), None, ''),
        # Generated, and held: generated wins
        (Certificate.__tablename__, 'generated', _crt(keys[15]), None, 'key'),
    ]
    wanted = {_digest(keys[i]): 'generated' for i in (0, 1, 3, 4, 15)}
    wanted.update({_digest(keys[i]): 'presumed' for i in (6, 7, 8, 9, 10, 11, 13, 14, 16)})
    return rows, wanted, keys


def _hsm_rows(keys):
    """public_key_pem of hsm_keys rows: a key held, one bound to a CA UCM made (generated wins),
    one without a cached public key, one unreadable."""
    def pem(key):
        return key.public_key().public_bytes(serialization.Encoding.PEM,
                                             serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return [pem(keys[16]), pem(keys[3]), None, 'not a key']


def _ssh_rows(keys):
    """public_key of ssh_cas and deploy_targets rows (OpenSSH text): two keys held, one blank, one unreadable."""
    def openssh(key):
        return key.public_key().public_bytes(serialization.Encoding.OpenSSH,
                                             serialization.PublicFormat.OpenSSH).decode()
    return [openssh(keys[17]), ''], [openssh(keys[18]), 'not a key']


def _with_ssh(wanted, keys):
    return {**wanted, _digest(keys[17]): 'presumed', _digest(keys[18]): 'presumed'}


def test_the_step_runs_after_191():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) > STEPS.index('191_ca_cabf_mode')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]


def test_the_model_is_the_table():
    assert GeneratedKeyRecord.__tablename__ == 'generated_keys'


def test_sqlite_keeps_the_keys_ucm_generated_idempotently():
    rows, wanted, keys = _rows()
    conn = sqlite3.connect(':memory:')
    for table in (Certificate.__tablename__, CA.__tablename__):
        conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, imported_from TEXT, crt TEXT, csr TEXT, '
                     'prv TEXT)')
    for row in rows:
        conn.execute(f'INSERT INTO {row[0]} (imported_from, crt, csr, prv) VALUES (?, ?, ?, ?)', row[1:])
    conn.execute('CREATE TABLE hsm_keys (id INTEGER PRIMARY KEY, public_key_pem TEXT)')
    conn.executemany('INSERT INTO hsm_keys (public_key_pem) VALUES (?)', [(p,) for p in _hsm_rows(keys)])
    for table, values in zip(('ssh_cas', 'deploy_targets'), _ssh_rows(keys)):
        conn.execute(f'CREATE TABLE {table} (id INTEGER PRIMARY KEY, public_key TEXT)')
        conn.executemany(f'INSERT INTO {table} (public_key) VALUES (?)', [(v,) for v in values])
    conn.commit()
    _step().upgrade(conn)
    _step().upgrade(conn)
    got = dict(conn.execute('SELECT public_key_sha256, origin FROM generated_keys').fetchall())
    assert got == _with_ssh(wanted, keys)


def test_sqlite_without_the_source_tables_creates_the_table_alone():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute('SELECT COUNT(*) FROM generated_keys').fetchone() == (0,)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_keeps_the_keys_ucm_generated_idempotently():
    from tests.conftest import pg_bench_exclusive
    rows, wanted, keys = _rows()
    schema = f"migtest_192_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            for table in (Certificate.__tablename__, CA.__tablename__):
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY, imported_from TEXT, crt TEXT, '
                                  'csr TEXT, prv TEXT)'))
            for table, imported_from, crt, csr, prv in rows:
                conn.execute(text(f'INSERT INTO {table} (imported_from, crt, csr, prv) VALUES (:i, :c, :s, :p)'),
                             {'i': imported_from, 'c': crt, 's': csr, 'p': prv})
            conn.execute(text('CREATE TABLE hsm_keys (id SERIAL PRIMARY KEY, public_key_pem TEXT)'))
            for pem in _hsm_rows(keys):
                conn.execute(text('INSERT INTO hsm_keys (public_key_pem) VALUES (:p)'), {'p': pem})
            for table, values in zip(('ssh_cas', 'deploy_targets'), _ssh_rows(keys)):
                conn.execute(text(f'CREATE TABLE {table} (id SERIAL PRIMARY KEY, public_key TEXT)'))
                for value in values:
                    conn.execute(text(f'INSERT INTO {table} (public_key) VALUES (:k)'), {'k': value})
            # created_at is naive UTC, whatever the server's time zone
            conn.execute(text("SET TIME ZONE 'Pacific/Kiritimati'"))
            _step().upgrade(conn)
            _step().upgrade(conn)
            got = dict(conn.execute(text('SELECT public_key_sha256, origin FROM generated_keys')).fetchall())
            assert got == _with_ssh(wanted, keys)
            from utils.datetime_utils import utc_now
            stamps = [r[0] for r in conn.execute(text('SELECT created_at FROM generated_keys')).fetchall()]
            assert all(abs(stamp - utc_now()) < timedelta(minutes=5) for stamp in stamps), stamps
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

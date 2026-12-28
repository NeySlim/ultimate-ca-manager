"""Step 220: the keys of what was already revoked for a compromise join compromised_keys, once each,
on SQLite and PostgreSQL; a restore of an archive older than the register does the same."""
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
from sqlalchemy import create_engine, text

from models import db
from models.compromised_key import CompromisedKeyRecord
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _restore, _snapshot, target,
)

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '220_keys_already_revoked_as_compromised'
NAME = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'step 220')])
WHEN = datetime(2026, 1, 2, 3, 4, 5)
TABLES = """
CREATE TABLE certificates (id INTEGER PRIMARY KEY, refid TEXT, caref TEXT, serial_number TEXT, crt TEXT, subject TEXT,
  source TEXT, revoked BOOLEAN, revoked_at TIMESTAMP, revoke_reason TEXT);
CREATE TABLE certificate_authorities (id INTEGER PRIMARY KEY, refid TEXT, crt TEXT, subject TEXT, revoked BOOLEAN,
  revoked_at TIMESTAMP, revoke_reason TEXT);
CREATE TABLE ca_cross_certificates (id INTEGER PRIMARY KEY, ca_id INTEGER, crt TEXT, subject TEXT, issuer_caref TEXT,
  revoked BOOLEAN, revoked_at TIMESTAMP, revoke_reason TEXT);
CREATE TABLE ssh_certificates (id INTEGER PRIMARY KEY, refid TEXT, public_key TEXT, revoked BOOLEAN,
  revoked_at TIMESTAMP, revoke_reason TEXT);
CREATE TABLE revoked_serials (id INTEGER PRIMARY KEY, caref TEXT, serial_number TEXT, public_key_sha256 TEXT,
  revoked_at TIMESTAMP, revoke_reason TEXT);
CREATE TABLE compromised_keys (id {serial} PRIMARY KEY, public_key_sha256 VARCHAR(64) NOT NULL UNIQUE,
  revoked_at TIMESTAMP NOT NULL, source VARCHAR(20) NOT NULL, cert_refid VARCHAR(36), subject TEXT, created_at TIMESTAMP)
"""


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _digest(key):
    return hashlib.sha256(key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()


def _crt(key, ca=False):
    cert = (x509.CertificateBuilder().subject_name(NAME).issuer_name(NAME).public_key(key.public_key())
            .serial_number(1).not_valid_before(WHEN).not_valid_after(WHEN + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca, None), critical=True).sign(key, hashes.SHA256()))
    return base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()


def _fill(run):
    """Rows of every table; {digest: (source, refid)} the step keeps."""
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(14)]
    when = str(WHEN)

    def cert(number, key, reason, revoked=True, caref='ca', source='manual', ca=False):
        run('INSERT INTO certificates VALUES (:i, :r, :c, :n, :x, :s, :o, :v, :w, :e)', {
            'i': number, 'r': f'cert-{number}', 'c': caref, 'n': str(number), 'x': _crt(key, ca) if key else 'not base64',
            's': f'CN={number}', 'o': source, 'v': revoked, 'w': when, 'e': reason})

    cert(1, keys[0], 'keyCompromise')
    cert(2, keys[1], ' key_compromise\n', caref=None, source='acme_client')
    cert(3, keys[2], 'cACompromise', caref=None, ca=True)  # a sub-CA of a Microsoft CA's inventory
    cert(10, keys[13], 'cACompromise')                   # an end certificate: its CA's key is out, not its own
    cert(4, keys[3], 'superseded')
    cert(5, keys[4], 'keyCompromise', revoked=False)     # its hold lifted, or never revoked
    cert(6, keys[0], 'keyCompromise')                    # the same key, revoked twice
    cert(7, None, 'keyCompromise')                       # unreadable
    cert(8, keys[5], None, revoked=False)                # its CA alone records the revocation
    cert(9, keys[6], 'aACompromise')
    for number, key, reason in ((1, keys[7], 'cACompromise'), (2, keys[8], 'cessationOfOperation')):
        run('INSERT INTO certificate_authorities VALUES (:i, :r, :x, :s, :v, :w, :e)', {
            'i': number, 'r': f'ca-{number}', 'x': _crt(key), 's': 'CN=ca', 'v': True, 'w': when, 'e': reason})
    run('INSERT INTO ca_cross_certificates VALUES (1, 2, :x, :s, NULL, :v, :w, :e)', {
        'x': _crt(keys[9]), 's': 'CN=ca', 'v': True, 'w': when, 'e': 'cACompromise'})
    openssh = keys[10].public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    for number, public, reason in ((1, openssh.decode(), 'keyCompromise'), (2, 'sk-ssh nothing', 'keyCompromise'),
                                   (3, openssh.decode(), 'left the company')):
        run('INSERT INTO ssh_certificates VALUES (:i, :r, :x, :v, :w, :e)', {
            'i': number, 'r': f'ssh-{number}', 'x': public, 'v': True, 'w': when, 'e': reason})
    for number, serial, digest, reason in ((1, '8', None, 'keyCompromise'), (2, '900', _digest(keys[11]), 'keyCompromise'),
                                           (3, '901', _digest(keys[12]), 'superseded'), (4, '902', None, 'keyCompromise'),
                                           (5, '903', _digest(keys[13]), 'cACompromise')):
        run('INSERT INTO revoked_serials VALUES (:i, :c, :n, :d, :w, :e)', {
            'i': number, 'c': 'ca', 'n': serial, 'd': digest, 'w': when, 'e': reason})
    # Already there: kept as it is
    run('INSERT INTO compromised_keys (public_key_sha256, revoked_at, source, cert_refid) VALUES (:d, :w, :s, :r)', {
        'd': _digest(keys[7]), 'w': when, 's': 'external', 'r': 'before'})
    return {_digest(keys[0]): ('local', 'cert-1'), _digest(keys[1]): ('acme_client', 'cert-2'),
            _digest(keys[2]): ('external', 'cert-3'), _digest(keys[7]): ('external', 'before'),
            _digest(keys[9]): ('external', 'ca-2'), _digest(keys[10]): ('local', 'ssh-1'),
            _digest(keys[5]): ('local', 'cert-8'), _digest(keys[11]): ('local', None)}


def _kept(rows):
    return {digest: (source, refid) for digest, source, refid in rows}


READ = 'SELECT public_key_sha256, source, cert_refid FROM compromised_keys'


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_sqlite_keeps_the_keys_already_revoked():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)  # no table yet: created whole from the models
    conn.executescript(TABLES.format(serial='INTEGER'))
    wanted = _fill(conn.execute)
    conn.commit()
    for _ in range(2):  # idempotent
        _step().upgrade(conn)
        assert not conn.in_transaction
        rows = conn.execute(READ).fetchall()
        assert len(rows) == len(wanted) and _kept(rows) == wanted
    assert {w for (w,) in conn.execute('SELECT revoked_at FROM compromised_keys')} == {str(WHEN)}


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_keeps_the_keys_already_revoked():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_220_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            for statement in TABLES.format(serial='SERIAL').split(';'):
                conn.execute(text(statement))
            wanted = _fill(lambda sql, values: conn.execute(text(sql), values))
            for _ in range(2):
                _step().upgrade(conn)
                rows = conn.execute(text(READ)).fetchall()
                assert len(rows) == len(wanted) and _kept(rows) == wanted
            assert {w for (w,) in conn.execute(text('SELECT revoked_at FROM compromised_keys'))} == {WHEN}
        finally:
            conn.rollback()
            conn.close()
            engine.dispose()


def test_a_restored_archive_older_than_the_register_leaves_its_keys(target):  # noqa: F811
    from tests.test_backup_cross_installation import PASSWORD, _service
    from tests.test_backup_hostile_corpus import _reseal
    issuer = _authority_row('restore-220-ca')
    row = _certificate_row('restore-220', issuer)
    key = ec.generate_private_key(ec.SECP256R1())
    row.crt = _crt(key)
    row.revoked, row.revoke_reason, row.revoked_at = True, 'keyCompromise', WHEN
    db.session.commit()
    blob = _snapshot()
    data = _service()._decrypt_framed(blob, PASSWORD)[1]
    assert data.pop('compromised_keys')  # an archive of a release that did not have it
    blob = _reseal(blob, data)
    CompromisedKeyRecord.query.filter_by(public_key_sha256=_digest(key)).delete()
    db.session.commit()
    _restore(blob, mode='merge')
    kept = CompromisedKeyRecord.query.filter_by(public_key_sha256=_digest(key)).one()
    assert (kept.cert_refid, kept.source, kept.revoked_at) == ('restore-220', 'local', WHEN)
    assert kept.created_at.year >= 2026

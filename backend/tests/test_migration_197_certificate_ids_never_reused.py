"""Migration 197 (#503): an existing certificates table stops handing deleted ids out again.

The session database of the suite forces AUTOINCREMENT on every table (conftest), so the
product's own DDL is built here on databases of their own, from the models."""
import importlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.schema import CreateIndex, CreateTable

from models import Certificate
from models.est_signer_cert import EstSignerCert

FIXTURES = Path(__file__).parent / 'fixtures'
PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
CERTS = Certificate.__tablename__
STEP = '197_certificate_ids_never_reused'


def _migration():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _model_schema(*models, without_autoincrement=False):
    """The tables create_all builds from the models, or as they were before 197."""
    conn = sqlite3.connect(':memory:')
    dialect = sqlite_dialect.dialect()
    for model in models:
        table, options = model.__table__, model.__table__.dialect_options['sqlite']
        saved = options['autoincrement']
        if without_autoincrement and model is Certificate:
            options['autoincrement'] = False
        try:
            statements = [str(CreateTable(table).compile(dialect=dialect))]
            statements += [str(CreateIndex(index).compile(dialect=dialect)) for index in table.indexes]
        finally:
            options['autoincrement'] = saved
        for statement in statements:
            conn.execute(statement)
    return conn


def _table_sql(conn, table):
    return conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]


def _schema(conn, table):
    index_sql = sorted(r[0] for r in conn.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type = 'index' AND sql IS NOT NULL", (table,)))
    return {'columns': [r[1:] for r in conn.execute(f"PRAGMA table_info({table})")],
            'indexes': sorted(r[1:5] for r in conn.execute(f"PRAGMA index_list({table})")),
            'index_sql': index_sql,
            'foreign_keys': [r[2:] for r in conn.execute(f"PRAGMA foreign_key_list({table})")]}


def _new_cert(conn):
    return conn.execute(f"INSERT INTO {CERTS} (refid, descr) VALUES (?, 'd')", (str(uuid.uuid4()),)).lastrowid


def test_the_step_runs_after_196():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('196_ssh_revocation_tombstones') + 1


def test_the_product_table_never_hands_out_the_last_deleted_id():
    """What the product builds (not the suite's session database): the last id deleted stays unused."""
    conn = _model_schema(Certificate)
    first, last = _new_cert(conn), _new_cert(conn)
    conn.execute(f"DELETE FROM {CERTS} WHERE id = ?", (last,))
    assert _new_cert(conn) == last + 1 and first < last


def test_the_table_before_the_step_did_hand_it_out():
    conn = _model_schema(Certificate, without_autoincrement=True)
    _new_cert(conn)
    last = _new_cert(conn)
    conn.execute(f"DELETE FROM {CERTS} WHERE id = ?", (last,))
    assert _new_cert(conn) == last


def test_an_upgraded_table_is_the_fresh_one_and_keeps_its_rows():
    fresh = _model_schema(Certificate)
    upgraded = _model_schema(Certificate, without_autoincrement=True)
    assert 'AUTOINCREMENT' not in _table_sql(upgraded, CERTS).upper()
    ids = [_new_cert(upgraded) for _ in range(4)]
    upgraded.execute(f"DELETE FROM {CERTS} WHERE id = ?", (ids[1],))
    upgraded.execute(f"UPDATE {CERTS} SET related_certificate_id = ? WHERE id = ?", (ids[0], ids[2]))
    rows = upgraded.execute(f"SELECT * FROM {CERTS} ORDER BY id").fetchall()
    upgraded.execute(f"DELETE FROM {CERTS} WHERE id = ?", (ids[-1],))
    upgraded.commit()
    _migration().upgrade(upgraded)
    _migration().upgrade(upgraded)
    assert 'AUTOINCREMENT' in _table_sql(upgraded, CERTS).upper()
    assert _schema(upgraded, CERTS) == _schema(fresh, CERTS)
    assert upgraded.execute(f"SELECT * FROM {CERTS} ORDER BY id").fetchall() == rows[:-1]
    assert _new_cert(upgraded) == ids[-2] + 1
    upgraded.execute(f"DELETE FROM {CERTS}")
    assert _new_cert(upgraded) == ids[-2] + 2


def test_the_counter_starts_above_every_id_another_row_still_names():
    """A hole in the table, and an id the audit log names above the largest row."""
    conn = _model_schema(Certificate, without_autoincrement=True)
    conn.executescript("""
        CREATE TABLE approval_requests (id INTEGER PRIMARY KEY, certificate_id INTEGER, request_data TEXT);
        CREATE TABLE revoked_serials (id INTEGER PRIMARY KEY, certificate_id INTEGER);
        CREATE TABLE key_recovery_requests (id INTEGER PRIMARY KEY, cert_id INTEGER);
        CREATE TABLE deploy_bindings (id INTEGER PRIMARY KEY, certificate_id INTEGER, attention_successor_id INTEGER);
        CREATE TABLE system_config (id INTEGER PRIMARY KEY, key VARCHAR(100), value TEXT);
        CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, resource_type VARCHAR(50), resource_id TEXT);
    """)
    for _ in range(3):
        _new_cert(conn)
    conn.execute(f"DELETE FROM {CERTS} WHERE id = 2")
    conn.commit()

    def floor_after(statement, *args):
        conn.execute(statement, args)
        conn.commit()
        _migration().upgrade(conn)
        return conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (CERTS,)).fetchone()[0]

    assert floor_after("SELECT 1") == 3
    assert floor_after("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('certificate', '40')") == 40
    assert floor_after("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('csr', '41,7')") == 41
    assert floor_after("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('ca', '900')") == 41
    assert floor_after("INSERT INTO revoked_serials (certificate_id) VALUES (42)") == 42
    assert floor_after("INSERT INTO key_recovery_requests (cert_id) VALUES (43)") == 43
    assert floor_after("INSERT INTO deploy_bindings (certificate_id, attention_successor_id) VALUES (1, 44)") == 44
    assert floor_after("INSERT INTO approval_requests (certificate_id) VALUES (45)") == 45
    assert floor_after("INSERT INTO approval_requests (request_data) VALUES (?)", json.dumps({'csr_id': '46'})) == 46
    assert floor_after("INSERT INTO approval_requests (request_data) VALUES ('not json')") == 46
    assert floor_after("INSERT INTO system_config (key, value) VALUES ('cert_scts_47', 'x')") == 47
    assert floor_after("INSERT INTO system_config (key, value) VALUES ('ocsp_responder_cert_1', '48')") == 48
    assert floor_after("INSERT INTO system_config (key, value) VALUES ('acme_public_tls_cert_id', '49')") == 49
    assert floor_after("INSERT INTO system_config (key, value) VALUES ('scep_ca_id', '90')") == 49
    assert _new_cert(conn) == 50


def test_rows_referring_to_a_certificate_keep_their_link_and_their_foreign_key():
    conn = _model_schema(Certificate, EstSignerCert, without_autoincrement=True)
    conn.executescript("""
        CREATE TABLE certificate_authorities (id INTEGER PRIMARY KEY, refid VARCHAR(36) UNIQUE);
        CREATE TABLE certificate_templates (id INTEGER PRIMARY KEY);
        CREATE TABLE groups (id INTEGER PRIMARY KEY);
    """)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("INSERT INTO certificate_authorities (id, refid) VALUES (1, 'ca')")
    first, second = _new_cert(conn), _new_cert(conn)
    conn.execute("INSERT INTO est_signer_certs (ca_id, certificate_id, serial_number, issuer_fingerprint) "
                 "VALUES (1, ?, '01', 'f')", (second,))
    conn.commit()
    _migration().upgrade(conn)
    assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert sorted(r[2:4] for r in conn.execute("PRAGMA foreign_key_list(est_signer_certs)")) == [
        ('certificate_authorities', 'ca_id'), ('certificates', 'certificate_id')]
    assert conn.execute("SELECT certificate_id FROM est_signer_certs").fetchall() == [(second,)]
    # The cascade still runs on the rebuilt table
    conn.execute(f"DELETE FROM {CERTS} WHERE id = ?", (second,))
    assert conn.execute("SELECT COUNT(*) FROM est_signer_certs").fetchone() == (0,)
    assert first == 1


def test_a_rebuild_that_would_break_a_foreign_key_is_rolled_back(monkeypatch):
    conn = _model_schema(Certificate, without_autoincrement=True)
    _new_cert(conn)
    conn.commit()
    before = (_table_sql(conn, CERTS), _schema(conn, CERTS))
    faults = iter([[], [('est_signer_certs', 1, 'certificates', 0)]])
    monkeypatch.setattr(_migration(), '_foreign_key_faults', lambda _conn: next(faults))
    with pytest.raises(RuntimeError, match='foreign key'):
        _migration().upgrade(conn)
    assert (_table_sql(conn, CERTS), _schema(conn, CERTS)) == before


def test_a_failure_halfway_leaves_the_table_untouched_and_a_rerun_completes(monkeypatch):
    conn = _model_schema(Certificate, without_autoincrement=True)
    _new_cert(conn)
    conn.commit()
    before = (_table_sql(conn, CERTS), _schema(conn, CERTS))

    def _crash(_conn, _statements):
        raise RuntimeError('interrupted')

    monkeypatch.setattr(_migration(), '_recreate_dependents', _crash)
    with pytest.raises(RuntimeError, match='interrupted'):
        _migration().upgrade(conn)
    assert (_table_sql(conn, CERTS), _schema(conn, CERTS)) == before
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE '%_s197'").fetchone() == (0,)
    monkeypatch.undo()
    _migration().upgrade(conn)
    assert 'AUTOINCREMENT' in _table_sql(conn, CERTS).upper()


def test_a_2254_install_upgraded_by_the_runner_never_reuses_a_certificate_id(tmp_path):
    import migration_runner
    path = tmp_path / 'ucm2254.db'
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_v2254_sqlite.sql').read_text())
    conn.execute(f"INSERT INTO {CERTS} (id, refid, descr) VALUES (8, 'r8', 'd')")
    conn.commit()
    conn.close()
    assert migration_runner._run_pending_sqlite(['300_upgrade_from_2_254'], False, db_path=str(path))
    conn = sqlite3.connect(path)
    assert 'AUTOINCREMENT' in _table_sql(conn, CERTS).upper()
    assert _schema(conn, CERTS)['index_sql'] == _schema(_model_schema(Certificate), CERTS)['index_sql']
    conn.execute(f"DELETE FROM {CERTS}")
    assert _new_cert(conn) == 9


@contextmanager
def _pg_schema(name):
    admin = create_engine(PG_URL, pool_pre_ping=True)
    try:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS {name} CASCADE'))
            connection.execute(text(f'CREATE SCHEMA {name}'))
        separator = '&' if '?' in PG_URL else '?'
        yield f'{PG_URL}{separator}options=-csearch_path%3D{name}'
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS {name} CASCADE'))
        admin.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgresql_moves_the_sequence_above_the_same_floor_only():
    schema = f"migtest_197_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    with _pg_schema(schema) as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                conn.execute(text(f"CREATE TABLE {CERTS} (id SERIAL PRIMARY KEY, refid VARCHAR(36))"))
                conn.execute(text("CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, "
                                  "resource_type VARCHAR(50), resource_id TEXT)"))
                conn.execute(text("CREATE TABLE revoked_serials (id SERIAL PRIMARY KEY, certificate_id INTEGER)"))

                def _next():
                    return conn.execute(text(f"INSERT INTO {CERTS} (refid) VALUES (:v) RETURNING id"),
                                        {'v': uuid.uuid4().hex[:30]}).scalar()

                for _ in range(3):
                    _next()
                conn.execute(text(f"DELETE FROM {CERTS} WHERE id = 3"))
                conn.execute(text("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('certificate', '3')"))
                # The sequence never went back: the step finds nothing to move
                _migration().upgrade(conn)
                _migration().upgrade(conn)
                assert _next() == 4
                # A sequence realigned on MAX(id) (a backend switch) is moved past what other rows name
                conn.execute(text(f"DELETE FROM {CERTS} WHERE id >= 3"))
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{CERTS}', 'id'), 2)"))
                conn.execute(text("INSERT INTO audit_logs (resource_type, resource_id) VALUES ('csr', '12')"))
                conn.execute(text("INSERT INTO revoked_serials (certificate_id) VALUES (9)"))
                _migration().upgrade(conn)
                assert _next() == 13
        finally:
            engine.dispose()

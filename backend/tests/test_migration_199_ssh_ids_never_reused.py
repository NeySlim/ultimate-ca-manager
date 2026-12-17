"""Migration 199 (#503): the SSH CA, SSH certificate and SSH host tables stop handing deleted
ids out again.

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

from models.ssh import SSHCertificate, SSHCertificateAuthority, SSHHost

FIXTURES = Path(__file__).parent / 'fixtures'
PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '199_ssh_ids_never_reused'
MODELS = {m.__tablename__: m for m in (SSHCertificateAuthority, SSHCertificate, SSHHost)}
TABLES = tuple(MODELS)
ID_LIMIT = 2 ** 30

# The tables naming an SSH id, minimal, for those the test does not build from the models
SIDE_TABLES = {
    'ssh_cas': 'CREATE TABLE ssh_cas (id INTEGER PRIMARY KEY)',
    'ssh_certificates': 'CREATE TABLE ssh_certificates (id INTEGER PRIMARY KEY, ssh_ca_id INTEGER)',
    'ssh_hosts': 'CREATE TABLE ssh_hosts (id INTEGER PRIMARY KEY, ssh_ca_id INTEGER, certificate_id INTEGER)',
    'ssh_krls': 'CREATE TABLE ssh_krls (ssh_ca_id INTEGER PRIMARY KEY)',
    'ssh_revocation_tombstones': 'CREATE TABLE ssh_revocation_tombstones (id INTEGER PRIMARY KEY, ssh_ca_id INTEGER)',
    'ssh_host_enrollment_tokens': ('CREATE TABLE ssh_host_enrollment_tokens (id INTEGER PRIMARY KEY, '
                                   'ssh_ca_id INTEGER, used_by_host_id INTEGER)'),
    'audit_logs': 'CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, resource_type VARCHAR(50), resource_id TEXT)',
    'system_config': 'CREATE TABLE system_config (id INTEGER PRIMARY KEY, key VARCHAR(100), value TEXT)',
}


def _audit(resource_type, resource_id):
    return f"INSERT INTO audit_logs (resource_type, resource_id) VALUES ('{resource_type}', '{resource_id}')"


def _marked(entries):
    return ("INSERT INTO system_config (key, value) VALUES ('ssh_serial_duplicates_marked', '"
            + json.dumps(entries) + "')")


# Per table: (statement, the floor expected after it), each source above the ones before
FLOORS = {
    'ssh_cas': [
        ("SELECT 1", 3),
        (_audit('ssh_ca', 40), 40),
        (_audit('ssh_certificate', 900), 40),
        (_audit('ssh_ca', ID_LIMIT + 1), 40),
        ("INSERT INTO ssh_certificates (ssh_ca_id) VALUES (41)", 41),
        ("INSERT INTO ssh_krls (ssh_ca_id) VALUES (42)", 42),
        ("INSERT INTO ssh_revocation_tombstones (ssh_ca_id) VALUES (43)", 43),
        ("INSERT INTO ssh_hosts (ssh_ca_id) VALUES (44)", 44),
        ("INSERT INTO ssh_host_enrollment_tokens (ssh_ca_id) VALUES (45)", 45),
        (_marked([{'ssh_ca_id': 46, 'ids': [901]}]), 46),
        ("INSERT INTO system_config (key, value) VALUES ('ssh_serial_duplicates_marked', 'not json')", 46),
    ],
    'ssh_certificates': [
        ("SELECT 1", 3),
        (_audit('ssh_certificate', 40), 40),
        (_audit('ssh_ca', 900), 40),
        (_audit('ssh_certificate', ID_LIMIT + 1), 40),
        ("INSERT INTO ssh_hosts (certificate_id) VALUES (41)", 41),
        (_marked([{'ssh_ca_id': 902, 'ids': [7, 42]}]), 42),
        (_marked([{'kind': 'revoked_by_key_id', 'ids': [8], 'revoked': [[8, 43]]}]), 43),
        ("INSERT INTO system_config (key, value) VALUES ('ssh_serial_duplicates_marked', 'not json')", 43),
    ],
    'ssh_hosts': [
        ("SELECT 1", 3),
        (_audit('ssh_host', 40), 40),
        (_audit('ssh_host_token', 900), 40),
        (_audit('ssh_host', ID_LIMIT + 1), 40),
        ("INSERT INTO ssh_host_enrollment_tokens (used_by_host_id) VALUES (41)", 41),
    ],
}


def _migration():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _model_schema(*models, without_autoincrement=False):
    """The tables create_all builds from the models, or as they were before 199."""
    conn = sqlite3.connect(':memory:')
    dialect = sqlite_dialect.dialect()
    for model in models:
        table, options = model.__table__, model.__table__.dialect_options['sqlite']
        saved = options['autoincrement']
        if without_autoincrement:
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


def _new_row(conn, table, **values):
    """A row with every required column filled, unique text in each; its id."""
    for _cid, name, kind, notnull, default, pk in conn.execute(f'PRAGMA table_info("{table}")').fetchall():
        if name in values or pk or not notnull or default is not None:
            continue
        numeric = any(t in (kind or '').upper() for t in ('INT', 'BOOL', 'NUM'))
        values[name] = 0 if numeric else str(uuid.uuid4())
    columns = ', '.join(f'"{c}"' for c in values) or 'id'
    marks = ', '.join('?' for _ in values) or 'NULL'
    return conn.execute(f'INSERT INTO {table} ({columns}) VALUES ({marks})', tuple(values.values())).lastrowid


def _seq(conn, table):
    row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)).fetchone()
    return row and row[0]


def test_the_step_runs_after_198():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('198_audit_resource_index') + 1


def test_every_ssh_table_whose_audit_names_an_id_is_covered():
    assert set(_migration().TABLES) == set(TABLES)
    assert _migration().ID_LIMIT == ID_LIMIT


@pytest.mark.parametrize('table', TABLES)
def test_the_product_table_never_hands_out_the_last_deleted_id(table):
    """What the product builds (not the suite's session database): the last id deleted stays unused."""
    conn = _model_schema(MODELS[table])
    first, last = _new_row(conn, table), _new_row(conn, table)
    conn.execute(f"DELETE FROM {table} WHERE id = ?", (last,))
    assert _new_row(conn, table) == last + 1 and first < last


@pytest.mark.parametrize('table', TABLES)
def test_the_table_before_the_step_did_hand_it_out(table):
    conn = _model_schema(MODELS[table], without_autoincrement=True)
    _new_row(conn, table)
    last = _new_row(conn, table)
    conn.execute(f"DELETE FROM {table} WHERE id = ?", (last,))
    assert _new_row(conn, table) == last


@pytest.mark.parametrize('table', TABLES)
def test_an_upgraded_table_is_the_fresh_one_and_keeps_its_rows(table):
    fresh = _model_schema(MODELS[table])
    upgraded = _model_schema(MODELS[table], without_autoincrement=True)
    assert 'AUTOINCREMENT' not in _table_sql(upgraded, table).upper()
    ids = [_new_row(upgraded, table) for _ in range(4)]
    upgraded.execute(f"DELETE FROM {table} WHERE id = ?", (ids[1],))
    rows = upgraded.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
    upgraded.execute(f"DELETE FROM {table} WHERE id = ?", (ids[-1],))
    upgraded.commit()
    _migration().upgrade(upgraded)
    _migration().upgrade(upgraded)
    assert 'AUTOINCREMENT' in _table_sql(upgraded, table).upper()
    assert _schema(upgraded, table) == _schema(fresh, table)
    assert upgraded.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() == rows[:-1]
    assert _new_row(upgraded, table) == ids[-2] + 1
    upgraded.execute(f"DELETE FROM {table}")
    assert _new_row(upgraded, table) == ids[-2] + 2


def test_the_partial_serial_index_is_kept():
    conn = _model_schema(SSHCertificate, without_autoincrement=True)
    _migration().upgrade(conn)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'uq_ssh_certificates_ca_serial'").fetchone()[0]
    assert 'WHERE serial <> 0 AND NOT serial_duplicate' in sql
    _new_row(conn, 'ssh_certificates', ssh_ca_id=1, serial=5)
    with pytest.raises(sqlite3.IntegrityError):
        _new_row(conn, 'ssh_certificates', ssh_ca_id=1, serial=5)


@pytest.mark.parametrize('table', TABLES)
def test_the_counter_starts_above_every_id_another_row_still_names(table):
    """A hole in the table, then each source of the floor, one by one."""
    conn = _model_schema(MODELS[table], without_autoincrement=True)
    for name, statement in SIDE_TABLES.items():
        if name != table:
            conn.execute(statement)
    for _ in range(3):
        _new_row(conn, table)
    conn.execute(f"DELETE FROM {table} WHERE id = 2")
    conn.commit()

    def floor_after(statement):
        conn.execute(statement)
        conn.commit()
        _migration().upgrade(conn)
        return _seq(conn, table)

    for statement, expected in FLOORS[table]:
        assert (statement, floor_after(statement)) == (statement, expected)
    assert _new_row(conn, table) == FLOORS[table][-1][1] + 1


@pytest.mark.parametrize('table', TABLES)
def test_a_counter_already_above_the_floor_never_goes_back(table):
    """A table already in AUTOINCREMENT whose counter passed MAX(id), nothing else naming an id."""
    conn = _model_schema(MODELS[table])
    for name, statement in SIDE_TABLES.items():
        if name != table:
            conn.execute(statement)
    for _ in range(5):
        _new_row(conn, table)
    conn.execute(f"DELETE FROM {table} WHERE id = 5")
    conn.commit()
    assert _seq(conn, table) == 5
    _migration().upgrade(conn)
    assert _seq(conn, table) == 5 and _new_row(conn, table) == 6


def test_a_floor_beyond_the_limit_is_not_applied_and_is_logged(caplog):
    conn = _model_schema(SSHCertificate, without_autoincrement=True)
    conn.execute(SIDE_TABLES['audit_logs'])
    _new_row(conn, 'ssh_certificates')
    conn.execute(_audit('ssh_certificate', ID_LIMIT + 5))
    conn.commit()
    with caplog.at_level('WARNING'):
        _migration().upgrade(conn)
    assert _seq(conn, 'ssh_certificates') == 1
    assert any(str(ID_LIMIT + 5) in r.getMessage() for r in caplog.records)


def _linked_schema():
    conn = _model_schema(SSHCertificateAuthority, SSHCertificate, SSHHost, without_autoincrement=True)
    conn.executescript("""
        CREATE TABLE hsm_keys (id INTEGER PRIMARY KEY);
        CREATE TABLE groups (id INTEGER PRIMARY KEY);
    """)
    return conn


def test_rows_referring_to_an_ssh_row_keep_their_link_and_their_foreign_key():
    conn = _linked_schema()
    conn.execute("PRAGMA foreign_keys = ON")
    ca = _new_row(conn, 'ssh_cas')
    cert = _new_row(conn, 'ssh_certificates', ssh_ca_id=ca)
    host = _new_row(conn, 'ssh_hosts', ssh_ca_id=ca, certificate_id=cert)
    conn.commit()
    keys = {t: sorted(r[2:4] for r in conn.execute(f"PRAGMA foreign_key_list({t})")) for t in TABLES}
    _migration().upgrade(conn)
    assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert {t: sorted(r[2:4] for r in conn.execute(f"PRAGMA foreign_key_list({t})")) for t in TABLES} == keys
    assert ('ssh_certificates', 'certificate_id') in keys['ssh_hosts']
    assert conn.execute("SELECT ssh_ca_id, certificate_id FROM ssh_hosts").fetchall() == [(ca, cert)]
    # ON DELETE SET NULL and CASCADE still run on the rebuilt tables
    conn.execute("DELETE FROM ssh_certificates WHERE id = ?", (cert,))
    assert conn.execute("SELECT certificate_id FROM ssh_hosts WHERE id = ?", (host,)).fetchone() == (None,)
    conn.execute("DELETE FROM ssh_cas WHERE id = ?", (ca,))
    assert conn.execute("SELECT COUNT(*) FROM ssh_hosts").fetchone() == (0,)


def _all_schemas(conn):
    return {t: (_table_sql(conn, t), _schema(conn, t)) for t in TABLES}


@pytest.mark.parametrize('table', TABLES)
def test_a_rebuild_that_would_break_a_foreign_key_is_rolled_back(monkeypatch, table):
    conn = _linked_schema()
    _new_row(conn, table)
    conn.commit()
    before = _all_schemas(conn)
    real = _migration()._foreign_key_faults

    def faults(_conn):
        # A fault that appears once *table* is rebuilt
        rebuilt = 'AUTOINCREMENT' in _table_sql(_conn, table).upper()
        return real(_conn) + ([('ssh_hosts', 1, table, 0)] if rebuilt else [])

    monkeypatch.setattr(_migration(), '_foreign_key_faults', faults)
    with pytest.raises(RuntimeError, match='foreign key'):
        _migration().upgrade(conn)
    assert _all_schemas(conn) == before


@pytest.mark.parametrize('table', TABLES)
def test_a_failure_halfway_leaves_the_tables_untouched_and_a_rerun_completes(monkeypatch, table):
    conn = _linked_schema()
    _new_row(conn, table)
    conn.commit()
    before = _all_schemas(conn)
    real = _migration()._recreate_dependents

    def _crash(_conn, statements):
        if any(f' ON {table} ' in s for s in statements):
            raise RuntimeError('interrupted')
        real(_conn, statements)

    monkeypatch.setattr(_migration(), '_recreate_dependents', _crash)
    with pytest.raises(RuntimeError, match='interrupted'):
        _migration().upgrade(conn)
    assert _all_schemas(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE '%_s199'").fetchone() == (0,)
    monkeypatch.undo()
    _migration().upgrade(conn)
    assert all('AUTOINCREMENT' in _table_sql(conn, t).upper() for t in TABLES)


def test_a_2254_install_upgraded_by_the_runner_never_reuses_an_ssh_id(tmp_path):
    import migration_runner
    path = tmp_path / 'ucm2254.db'
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_v2254_sqlite.sql').read_text())
    _new_row(conn, 'ssh_cas', id=8)
    _new_row(conn, 'ssh_certificates', id=8, ssh_ca_id=8)
    conn.commit()
    conn.close()
    assert migration_runner._run_pending_sqlite(['300_upgrade_from_2_254'], False, db_path=str(path))
    conn = sqlite3.connect(path)
    for table in TABLES:
        assert 'AUTOINCREMENT' in _table_sql(conn, table).upper()
        assert _schema(conn, table)['index_sql'] == _schema(_model_schema(MODELS[table]), table)['index_sql']
    _new_row(conn, 'ssh_hosts', ssh_ca_id=8, certificate_id=8)
    for table in ('ssh_hosts', 'ssh_certificates', 'ssh_cas'):
        conn.execute(f"DELETE FROM {table}")
    assert _new_row(conn, 'ssh_cas') == 9
    assert _new_row(conn, 'ssh_certificates', ssh_ca_id=9) == 9
    assert _new_row(conn, 'ssh_hosts', ssh_ca_id=9) == 2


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


# Per table: a reference another table holds, and the audit type naming it
PG_SOURCES = {
    'ssh_cas': ("INSERT INTO ssh_krls (ssh_ca_id) VALUES (9)", 'ssh_ca'),
    'ssh_certificates': ("INSERT INTO ssh_hosts (ssh_ca_id, certificate_id) VALUES (1, 9)", 'ssh_certificate'),
    'ssh_hosts': ("INSERT INTO ssh_host_enrollment_tokens (ssh_ca_id, used_by_host_id) VALUES (1, 9)", 'ssh_host'),
}


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
@pytest.mark.parametrize('table', TABLES)
def test_postgresql_moves_the_sequence_above_the_same_floor_only(table):
    schema = f"migtest_199_{table}_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    reference, audit_type = PG_SOURCES[table]
    with _pg_schema(schema) as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                for name in TABLES:
                    conn.execute(text(f"CREATE TABLE {name} (id SERIAL PRIMARY KEY, ssh_ca_id INTEGER, "
                                      "certificate_id INTEGER)"))
                conn.execute(text("CREATE TABLE ssh_krls (ssh_ca_id INTEGER PRIMARY KEY)"))
                conn.execute(text("CREATE TABLE ssh_host_enrollment_tokens (id SERIAL PRIMARY KEY, "
                                  "ssh_ca_id INTEGER, used_by_host_id INTEGER)"))
                conn.execute(text("CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, "
                                  "resource_type VARCHAR(50), resource_id TEXT)"))

                def _next():
                    return conn.execute(text(f"INSERT INTO {table} DEFAULT VALUES RETURNING id")).scalar()

                for _ in range(3):
                    _next()
                conn.execute(text(f"DELETE FROM {table} WHERE id = 3"))
                conn.execute(text(_audit(audit_type, 3)))
                # The sequence never went back: the step finds nothing to move
                _migration().upgrade(conn)
                _migration().upgrade(conn)
                assert _next() == 4
                # A sequence realigned on MAX(id) (a backend switch) is moved past what other rows name
                conn.execute(text(f"DELETE FROM {table} WHERE id >= 3"))
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), 2)"))
                conn.execute(text(_audit(audit_type, 12)))
                conn.execute(text(reference))
                conn.execute(text(_audit(audit_type, ID_LIMIT + 1)))
                _migration().upgrade(conn)
                assert _next() == 13
                # A sequence already above the floor is left where it is
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), 30)"))
                _migration().upgrade(conn)
                assert _next() == 31
        finally:
            engine.dispose()

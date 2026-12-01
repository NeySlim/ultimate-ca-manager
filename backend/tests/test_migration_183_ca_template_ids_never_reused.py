"""Migration 183: an existing CA or template table stops handing deleted ids out again.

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

from models import CA
from models.certificate_template import CertificateTemplate

FIXTURES = Path(__file__).parent / 'fixtures'
PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
CAS = CA.__tablename__
TEMPLATES = CertificateTemplate.__tablename__


def _migration():
    return importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')


def _model_schema(*models, without_autoincrement=False):
    """The tables create_all builds from the models, or as they were before 183."""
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


def _new_ca(conn):
    return conn.execute(f"INSERT INTO {CAS} (refid, descr, crt, subject, issuer) "
                        "VALUES (?, 'd', 'c', 's', 'i')", (str(uuid.uuid4()),)).lastrowid


def _new_template(conn):
    return conn.execute(f"INSERT INTO {TEMPLATES} (name, template_type, extensions_template) "
                        "VALUES (?, 'custom', '{{}}')", (uuid.uuid4().hex,)).lastrowid


def test_the_step_runs_last_in_number_order():
    from migrations._from_2_254 import STEPS
    own = STEPS.index('183_ca_template_ids_never_reused')
    assert all((int(s[:3]) < 183) == (i < own) for i, s in enumerate(STEPS) if i != own)


@pytest.mark.parametrize('model, create', [(CA, _new_ca), (CertificateTemplate, _new_template)])
def test_the_product_table_never_hands_out_the_last_deleted_id(model, create):
    """What the product builds (not the suite's session database): the last id deleted stays unused."""
    conn = _model_schema(model)
    first, last = create(conn), create(conn)
    conn.execute(f"DELETE FROM {model.__tablename__} WHERE id = ?", (last,))
    assert create(conn) == last + 1 and first < last


@pytest.mark.parametrize('model, create', [(CA, _new_ca), (CertificateTemplate, _new_template)])
def test_an_upgraded_table_is_the_fresh_one_and_keeps_its_rows(model, create):
    table = model.__tablename__
    fresh = _model_schema(model)
    upgraded = _model_schema(model, without_autoincrement=True)
    assert 'AUTOINCREMENT' not in _table_sql(upgraded, table).upper()
    ids = [create(upgraded) for _ in range(3)]
    rows = upgraded.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
    upgraded.execute(f"DELETE FROM {table} WHERE id = ?", (ids[-1],))
    upgraded.commit()
    _migration().upgrade(upgraded)
    _migration().upgrade(upgraded)
    assert 'AUTOINCREMENT' in _table_sql(upgraded, table).upper()
    assert _schema(upgraded, table) == _schema(fresh, table)
    assert upgraded.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() == rows[:-1]
    # Deleted before the upgrade, while nothing remembered it: the counter starts above the rows left
    assert create(upgraded) == ids[-2] + 1
    upgraded.execute(f"DELETE FROM {table}")
    assert create(upgraded) == ids[-2] + 2


def test_the_counter_starts_above_ids_pending_requests_and_other_rows_still_name():
    conn = _model_schema(CA, CertificateTemplate, without_autoincrement=True)
    conn.executescript("""
        CREATE TABLE approval_requests (id INTEGER PRIMARY KEY, request_data TEXT);
        CREATE TABLE certificate_policies (id INTEGER PRIMARY KEY, ca_id INTEGER, template_id INTEGER);
        CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, resource_type VARCHAR(50), resource_id TEXT);
    """)
    _new_ca(conn), _new_template(conn)
    conn.executemany("INSERT INTO approval_requests (request_data) VALUES (?)", [
        (json.dumps({'ca_id': 7, 'template_id': '4'}),), (json.dumps({'target_ca_id': '9', 'ca_id': 'a-refid'}),),
        (json.dumps({'ca_id': True, 'template_id': 99999999999}),), ('not json',), (None,), ('[1, 2]',)])
    conn.execute("INSERT INTO certificate_policies (ca_id, template_id) VALUES (3, 6)")
    conn.executemany("INSERT INTO audit_logs (resource_type, resource_id) VALUES (?, ?)",
                     [('ca', '11'), ('template', '2,5'), ('certificate', '40'), ('ca', 'x')])
    conn.commit()
    _migration().upgrade(conn)
    assert _new_ca(conn) == 12
    assert _new_template(conn) == 7



@pytest.mark.parametrize('key, value', [('acme.issuing_ca_id', '19'), ('scep_ca_id', '19'),
                                        ('scep_challenge_19', 'x'), ('scep_challenge_19_generated_at', 'x'),
                                        ('ocsp_responder_cert_19', '3'), ('ca_url_alias_19', 'a-refid')])
def test_the_counter_starts_above_a_ca_number_a_setting_still_names(key, value):
    conn = _model_schema(CA, CertificateTemplate, without_autoincrement=True)
    conn.executescript("CREATE TABLE system_config (id INTEGER PRIMARY KEY, key VARCHAR(100), value TEXT);")
    _new_ca(conn)
    conn.executemany("INSERT INTO system_config (key, value) VALUES (?, ?)",
                     [(key, value), ('scep_ca_refid', '50'), ('ca_url_alias_my-slug', 'b-refid')])
    conn.commit()
    _migration().upgrade(conn)
    assert _new_ca(conn) == 20
    assert _new_template(conn) == 1
def test_a_failure_halfway_leaves_both_tables_untouched_and_a_rerun_completes(monkeypatch):
    conn = _model_schema(CA, CertificateTemplate, without_autoincrement=True)
    _new_ca(conn), _new_template(conn)
    conn.commit()
    before = {t: (_table_sql(conn, t), _schema(conn, t)) for t in (CAS, TEMPLATES)}

    def _crash(_conn, _statements):
        raise RuntimeError('interrupted')

    monkeypatch.setattr(_migration(), '_recreate_dependents', _crash)
    with pytest.raises(RuntimeError, match='interrupted'):
        _migration().upgrade(conn)
    assert {t: (_table_sql(conn, t), _schema(conn, t)) for t in (CAS, TEMPLATES)} == before
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE '%_s183'").fetchone() == (0,)
    monkeypatch.undo()
    _migration().upgrade(conn)
    assert all('AUTOINCREMENT' in _table_sql(conn, t).upper() for t in (CAS, TEMPLATES))


def test_a_2254_install_upgraded_by_the_runner_never_reuses_a_ca_or_template_id(tmp_path):
    import migration_runner
    path = tmp_path / 'ucm2254.db'
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_v2254_sqlite.sql').read_text())
    conn.execute(f"INSERT INTO {CAS} (id, refid, descr, crt) VALUES (4, 'r4', 'd', 'c')")
    conn.execute(f"INSERT INTO {TEMPLATES} (id, name, template_type, extensions_template) "
                 "VALUES (6, 't6', 'custom', '{}')")
    conn.commit()
    conn.close()
    assert migration_runner._run_pending_sqlite(['300_upgrade_from_2_254'], False, db_path=str(path))
    conn = sqlite3.connect(path)
    fresh = _model_schema(CA, CertificateTemplate)
    for table in (CAS, TEMPLATES):
        assert 'AUTOINCREMENT' in _table_sql(conn, table).upper()
        upgraded = _schema(conn, table)
        assert upgraded['index_sql'] == _schema(fresh, table)['index_sql']
        conn.execute(f"DELETE FROM {table}")
    assert _new_ca(conn) == 5
    assert _new_template(conn) == 7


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
def test_postgresql_never_reused_an_id_and_the_step_changes_nothing_there():
    schema = f"migtest_183_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    with _pg_schema(schema) as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                conn.execute(text(f"CREATE TABLE {CAS} (id SERIAL PRIMARY KEY, refid VARCHAR(36))"))
                conn.execute(text(f"CREATE TABLE {TEMPLATES} (id SERIAL PRIMARY KEY, name VARCHAR(100))"))
                conn.execute(text("CREATE TABLE approval_requests (id SERIAL PRIMARY KEY, request_data TEXT)"))

                def _next(table, column):
                    return conn.execute(text(f"INSERT INTO {table} ({column}) VALUES (:v) RETURNING id"),
                                        {'v': uuid.uuid4().hex[:30]}).scalar()

                for _ in range(3):
                    _next(CAS, 'refid'), _next(TEMPLATES, 'name')
                conn.execute(text(f"DELETE FROM {CAS} WHERE id = 3"))
                conn.execute(text(f"DELETE FROM {TEMPLATES} WHERE id = 3"))
                conn.execute(text("INSERT INTO approval_requests (request_data) VALUES (:d)"),
                             {'d': json.dumps({'ca_id': 3, 'template_id': 3})})
                # The sequence never went back: the step finds nothing to move
                _migration().upgrade(conn)
                _migration().upgrade(conn)
                assert _next(CAS, 'refid') == 4
                assert _next(TEMPLATES, 'name') == 4
                # A sequence realigned on MAX(id) (a backend switch) is moved past what requests name
                conn.execute(text(f"DELETE FROM {CAS} WHERE id >= 3"))
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{CAS}', 'id'), 2)"))
                conn.execute(text("INSERT INTO approval_requests (request_data) VALUES (:d)"),
                             {'d': json.dumps({'target_ca_id': '8'})})
                _migration().upgrade(conn)
                assert _next(CAS, 'refid') == 9
        finally:
            engine.dispose()

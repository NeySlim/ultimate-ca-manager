"""Step 184 (#464): a 3.4 database gains the CA scopes, twice in a row, on both backends.

The tables and columns it adds are those create_all builds from the models; each approval
request gets the CA its data names, as stored_ca reads it; the system row of the built-in
role `none` is added beside the others once, never on a table not seeded yet. A 3.x database
whose registry lacks the step runs it at its next start.
"""
import importlib
import json
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from models import db

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '184_ca_scopes'
TABLES = ('pro_custom_roles', 'groups', 'approval_requests', 'custom_role_ca_scopes', 'group_ca_scopes')
DROPPED = ("DROP TABLE custom_role_ca_scopes", "DROP TABLE group_ca_scopes",
           "DROP INDEX ix_approval_requests_ca_id",
           "ALTER TABLE approval_requests DROP COLUMN ca_id",
           "ALTER TABLE pro_custom_roles DROP COLUMN scoped_permissions",
           'ALTER TABLE "groups" DROP COLUMN scoped_permissions')
# request_data -> the CA id the step must record (CAs 7 'r7' and 9 'r9')
REQUESTS = ((json.dumps({'ca_refid': 'r9', 'ca_id': 7}), 9), (json.dumps({'ca_id': 7}), 7),
            (json.dumps({'ca_id': '7'}), 7), (json.dumps({'ca_id': 'r9'}), 9),
            (json.dumps({'ca_id': 42}), None), (json.dumps({'ca_refid': 'gone'}), None),
            (json.dumps({'cn': 'x'}), None), ('not json', None), (None, None))
# Revoking a CA or a cross-certificate is global (study 3.6): never a CA, whatever its data names
GLOBAL_REQUESTS = (('ca_revocation', json.dumps({'ca_id': 7, 'target_ca_id': 9})),
                   ('cross_revocation', json.dumps({'ca_id': 9, 'cross_certificate_id': 1})))


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _metadata():
    from services.database_admin.helpers import _force_register_all_models
    _force_register_all_models()
    return db.metadata


def _shape(conn, table):
    insp = inspect(conn)
    return {
        'columns': sorted((c['name'], str(c['type']).upper(), c['nullable']) for c in insp.get_columns(table)),
        'indexes': sorted((i['name'], tuple(i['column_names']), bool(i['unique'])) for i in insp.get_indexes(table)),
        'unique': sorted((u['name'], tuple(u['column_names'])) for u in insp.get_unique_constraints(table)),
        'foreign_keys': sorted((tuple(f['constrained_columns']), f['referred_table'], tuple(f['referred_columns']),
                                (f.get('options') or {}).get('ondelete')) for f in insp.get_foreign_keys(table)),
    }


def _seed_3_4(execute):
    """Two CAs, the requests above, and the seeded system row of a 3.4 database."""
    for ca_id in (7, 9):
        execute(f"INSERT INTO certificate_authorities (id, refid, descr, crt, subject, issuer) "
                f"VALUES ({ca_id}, 'r{ca_id}', 'd', 'c', 's', 'i')")
    for position, (data, _ca) in enumerate(REQUESTS, start=1):
        execute("INSERT INTO approval_requests (id, request_type, request_data) VALUES "
                f"({position}, 'certificate', {'NULL' if data is None else repr(data)})")
    for position, (kind, data) in enumerate(GLOBAL_REQUESTS, start=len(REQUESTS) + 1):
        execute(f"INSERT INTO approval_requests (id, request_type, request_data) VALUES ({position}, '{kind}', {data!r})")
    execute("INSERT INTO pro_custom_roles (name, permissions, is_system) VALUES ('Viewer', '[]', "
            f"{'true' if execute.pg else '1'})")


def _check_data(fetch):
    assert dict(fetch("SELECT id, ca_id FROM approval_requests")) == {
        position: ca for position, (_data, ca) in enumerate(REQUESTS, start=1)} | {
        position: None for position in range(len(REQUESTS) + 1, len(REQUESTS) + len(GLOBAL_REQUESTS) + 1)}
    rows = fetch("SELECT name, is_system, permissions FROM pro_custom_roles WHERE name = 'No access'")
    assert len(rows) == 1
    name, is_system, permissions = rows[0]
    assert bool(is_system) and (json.loads(permissions) if isinstance(permissions, str) else permissions) == []


def test_the_step_runs_in_number_order():
    from migrations._from_2_254 import STEPS
    at = STEPS.index(STEP)
    assert all(int(s[:3]) < 184 for s in STEPS[:at])
    assert all(int(s[:3]) > 184 for s in STEPS[at + 1:])


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    applied = {UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}
    assert pending_steps(applied) == [STEP]
    assert pending_steps(applied | {recorded(STEP)}) == []


def test_sqlite_a_3_4_database_gets_the_schema_of_a_new_one_twice(tmp_path):
    metadata = _metadata()
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    metadata.create_all(fresh)
    path = tmp_path / 'old.db'
    old = create_engine(f"sqlite:///{path}")
    metadata.create_all(old)
    with old.begin() as conn:
        for statement in DROPPED:
            conn.execute(text(statement))
    old.dispose()

    raw = sqlite3.connect(path)

    def execute(sql):
        raw.execute(sql)
    execute.pg = False
    _seed_3_4(execute)
    raw.commit()
    _step().upgrade(raw)
    _step().upgrade(raw)
    _check_data(lambda q: raw.execute(q).fetchall())
    raw.close()

    with fresh.connect() as a, old.connect() as b:
        for table in TABLES:
            assert _shape(b, table) == _shape(a, table), table
    fresh.dispose()
    old.dispose()


def test_sqlite_a_scope_row_goes_with_its_ca_and_its_holder():
    conn = sqlite3.connect(':memory:')
    conn.execute("PRAGMA foreign_keys = ON")
    for ddl in ("CREATE TABLE certificate_authorities (id INTEGER PRIMARY KEY, refid TEXT)",
                "CREATE TABLE pro_custom_roles (id INTEGER PRIMARY KEY, name TEXT, description TEXT, "
                "permissions JSON, is_system BOOLEAN, created_at DATETIME, updated_at DATETIME)",
                'CREATE TABLE "groups" (id INTEGER PRIMARY KEY, name TEXT)'):
        conn.execute(ddl)
    _step().upgrade(conn)
    assert conn.execute("SELECT COUNT(*) FROM pro_custom_roles").fetchone() == (0,)  # not seeded yet
    conn.executemany("INSERT INTO certificate_authorities VALUES (?, ?)", [(1, 'a'), (2, 'b')])
    conn.execute("INSERT INTO pro_custom_roles (id, name) VALUES (5, 'r')")
    conn.execute('INSERT INTO "groups" (id, name) VALUES (6, \'g\')')
    conn.executemany("INSERT INTO custom_role_ca_scopes (role_id, ca_id) VALUES (5, ?)", [(1,), (2,)])
    conn.executemany("INSERT INTO group_ca_scopes (group_id, ca_id) VALUES (6, ?)", [(1,), (2,)])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO group_ca_scopes (group_id, ca_id) VALUES (6, 1)")
    conn.execute("DELETE FROM certificate_authorities WHERE id = 1")
    assert conn.execute("SELECT ca_id FROM custom_role_ca_scopes").fetchall() == [(2,)]
    conn.execute('DELETE FROM "groups"')
    assert conn.execute("SELECT COUNT(*) FROM group_ca_scopes").fetchone() == (0,)


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_a_3_4_database_gets_the_schema_of_a_new_one_twice():
    metadata = _metadata()
    worker = os.getenv('PYTEST_XDIST_WORKER', 'main')
    engine = create_engine(PG_URL)
    schemas = {name: f"migtest_184_{name}_{worker}" for name in ('fresh', 'old')}
    conns = {}
    try:
        for name, schema in schemas.items():
            conn = conns[name] = engine.connect()
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
            conn.execute(text(f"CREATE SCHEMA {schema}"))
            conn.execute(text(f"SET search_path TO {schema}"))
            metadata.create_all(conn)
        old = conns['old']
        for statement in DROPPED:
            old.execute(text(statement))

        def execute(sql):
            old.execute(text(sql))
        execute.pg = True
        _seed_3_4(execute)
        _step().upgrade(old)
        _step().upgrade(old)
        _check_data(lambda q: old.execute(text(q)).fetchall())
        old.execute(text("INSERT INTO pro_custom_roles (id, name) VALUES (500, 'r')"))
        old.execute(text("INSERT INTO custom_role_ca_scopes (role_id, ca_id) VALUES (500, 7), (500, 9)"))
        old.execute(text("DELETE FROM approval_requests"))
        old.execute(text("DELETE FROM certificate_authorities WHERE id = 7"))
        assert old.execute(text("SELECT ca_id FROM custom_role_ca_scopes")).fetchall() == [(9,)]
        for table in TABLES:
            assert _shape(old, table) == _shape(conns['fresh'], table), table
    finally:
        for name, conn in conns.items():
            conn.rollback()
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schemas[name]} CASCADE"))
            conn.commit()
            conn.close()
        engine.dispose()

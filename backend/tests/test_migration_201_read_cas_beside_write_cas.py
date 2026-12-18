"""Step 201 (#504): a read:cas limited beside write:cas on every CA is stored as held on every CA.

Row by row on custom roles and groups, in the three stored forms of a JSON column, on both
backends; a role whose write:cas is inherited is left as it is; each holder rewritten is named
in the log; a second run changes nothing.
"""
import importlib
import json
import logging
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from models.group import Group, permission_list
from models.rbac import CustomRole

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '201_read_cas_beside_write_cas'
ROLES, GROUPS = CustomRole.__tablename__, Group.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_right_after_200():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('200_audit_foreign_resource') + 1


def _forms(value):
    """The column text of ``value`` as a list, as JSON text, as doubly encoded JSON text."""
    return json.dumps(value), json.dumps(json.dumps(value)), json.dumps(json.dumps(json.dumps(value)))


def _rows():
    """(table, id, name, permissions, scoped_permissions, inherits_from) as stored before the step."""
    rows = []
    for n, (perms, scoped) in enumerate(zip(_forms(['write:cas']), _forms(['read:cas', 'read:csrs'])), 1):
        rows.append((ROLES, n, f'writer-{n}', perms, scoped, None))
    rows += [
        (ROLES, 4, 'wildcard', json.dumps(['write:*']), json.dumps(['read:cas']), None),
        (ROLES, 5, 'under-writer', json.dumps(['read:templates']), json.dumps(['read:cas']), 1),
        (ROLES, 6, 'reader', json.dumps(['read:templates']), json.dumps(['read:cas']), None),
        (ROLES, 7, 'empty', None, None, None),
        (GROUPS, 1, 'group-writer', json.dumps(['write:cas', 'read:certificates']), json.dumps(['read:cas']), None),
        (GROUPS, 2, 'group-reader', json.dumps(['read:certificates']), json.dumps(['read:cas']), None),
    ]
    return rows


# A wildcard a role stores is never granted: its limit stays
FOLDED = {'writer-1', 'writer-2', 'writer-3', 'group-writer'}


def _expected(name, perms, scoped):
    perms, scoped = permission_list(perms), permission_list(scoped)
    if name in FOLDED:
        return perms + ['read:cas'], [p for p in scoped if p != 'read:cas']
    return perms, scoped


def _check(found, logged):
    by_name = {row[2]: row for row in _rows()}
    assert set(found) == set(by_name)
    for name, (perms, scoped) in found.items():
        assert (permission_list(perms), permission_list(scoped)) == _expected(name, *by_name[name][3:5]), name
    for name in by_name:
        assert (name in logged) is (name in FOLDED), (name, logged)


def _run_twice(conn, caplog):
    """The log lines of the first run; the second one rewrites and names nothing."""
    runs = []
    for _ in range(2):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=_step().__name__):
            _step().upgrade(conn)
        runs.append(' '.join(r.getMessage() for r in caplog.records if r.getMessage().startswith('[201]')))
    assert not any(name in runs[1] for name in FOLDED), runs[1]
    return runs[0]


def test_sqlite_moves_the_read_in_every_form_once(caplog):
    conn = sqlite3.connect(':memory:')
    conn.execute(f"CREATE TABLE {ROLES} (id INTEGER PRIMARY KEY, name TEXT, permissions JSON, "
                 "scoped_permissions JSON, inherits_from INTEGER)")
    conn.execute(f"CREATE TABLE {GROUPS} (id INTEGER PRIMARY KEY, name TEXT, permissions JSON, scoped_permissions JSON)")
    for table, row_id, name, perms, scoped, parent in _rows():
        if table == ROLES:
            conn.execute(f"INSERT INTO {ROLES} VALUES (?, ?, ?, ?, ?)", (row_id, name, perms, scoped, parent))
        else:
            conn.execute(f"INSERT INTO {GROUPS} VALUES (?, ?, ?, ?)", (row_id, name, perms, scoped))
    conn.commit()
    logged = _run_twice(conn, caplog)
    found = {name: (p, s) for table in (ROLES, GROUPS)
             for name, p, s in conn.execute(f"SELECT name, permissions, scoped_permissions FROM {table}")}
    _check(found, logged)


def test_a_database_without_the_tables_is_left_alone():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master").fetchall() == []


def test_a_partial_schema_is_read_with_what_it_has(caplog):
    """An old or minimal database: a table without permissions is skipped, one without name is still folded."""
    conn = sqlite3.connect(':memory:')
    conn.execute(f"CREATE TABLE {ROLES} (id INTEGER PRIMARY KEY, scoped_permissions JSON)")
    conn.execute(f"INSERT INTO {ROLES} VALUES (1, ?)", (json.dumps(['read:cas']),))
    conn.execute(f"CREATE TABLE {GROUPS} (id INTEGER PRIMARY KEY, permissions JSON, scoped_permissions JSON)")
    conn.execute(f"INSERT INTO {GROUPS} VALUES (1, ?, ?)", (json.dumps(['write:cas']), json.dumps(['read:cas'])))
    conn.commit()
    with caplog.at_level(logging.INFO):
        _step().upgrade(conn)
    assert [r.getMessage() for r in caplog.records if '[201]' in r.getMessage()] == [
        f'[201] group None (#1): read:cas limited beside write:cas normalised to every CA ({GROUPS})']
    assert conn.execute(f"SELECT scoped_permissions FROM {ROLES}").fetchone() == (json.dumps(['read:cas']),)
    perms, scoped = conn.execute(f"SELECT permissions, scoped_permissions FROM {GROUPS}").fetchone()
    assert json.loads(perms) == ['write:cas', 'read:cas'] and scoped is None


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgres_moves_the_read_in_every_form_once(caplog):
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_201_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f"CREATE TABLE {ROLES} (id SERIAL PRIMARY KEY, name VARCHAR(100), permissions JSON, "
                              "scoped_permissions JSON, inherits_from INTEGER)"))
            conn.execute(text(f"CREATE TABLE {GROUPS} (id SERIAL PRIMARY KEY, name VARCHAR(100), permissions JSON, "
                              "scoped_permissions JSON)"))
            for table, row_id, name, perms, scoped, parent in _rows():
                extra = ', inherits_from' if table == ROLES else ''
                conn.execute(text(
                    f"INSERT INTO {table} (id, name, permissions, scoped_permissions{extra}) VALUES "
                    f"(:i, :n, CAST(:p AS JSON), CAST(:s AS JSON){', :h' if extra else ''})"),
                    {'i': row_id, 'n': name, 'p': perms, 's': scoped, 'h': parent})
            logged = _run_twice(conn, caplog)
            found = {name: (p, s) for table in (ROLES, GROUPS) for name, p, s in conn.execute(
                text(f"SELECT name, permissions, scoped_permissions FROM {table}"))}
            _check(found, logged)
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

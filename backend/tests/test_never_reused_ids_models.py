"""Every table a backend switch carries the id counter of (NEVER_REUSED_IDS) is built by the
product with a counter that never hands out a deleted id again (#503).

The suite's session database forces AUTOINCREMENT on every table (conftest): each model's DDL
is compiled here on a database of its own."""
import sqlite3
import uuid

import pytest
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.schema import CreateTable

from models import db
from services.database_admin.helpers import NEVER_REUSED_IDS


def _product_table(name):
    conn = sqlite3.connect(':memory:')
    conn.execute(str(CreateTable(db.metadata.tables[name]).compile(dialect=sqlite_dialect.dialect())))
    return conn


def _insert(conn, table):
    values = {}
    for _cid, name, kind, notnull, default, pk in conn.execute(f'PRAGMA table_info("{table}")').fetchall():
        if not pk and notnull and default is None:
            numeric = any(t in (kind or '').upper() for t in ('INT', 'BOOL', 'NUM'))
            values[name] = 0 if numeric else str(uuid.uuid4())
    columns = ', '.join(f'"{c}"' for c in values)
    marks = ', '.join('?' for _ in values)
    return conn.execute(f'INSERT INTO {table} ({columns}) VALUES ({marks})', tuple(values.values())).lastrowid


def test_the_ssh_tables_are_carried():
    assert {'ssh_cas', 'ssh_certificates', 'ssh_hosts'} <= set(NEVER_REUSED_IDS)


@pytest.mark.parametrize('table', NEVER_REUSED_IDS)
def test_the_product_table_never_hands_out_the_last_deleted_id(table):
    conn = _product_table(table)
    _insert(conn, table)
    last = _insert(conn, table)
    conn.execute(f'DELETE FROM {table} WHERE id = ?', (last,))
    assert _insert(conn, table) == last + 1

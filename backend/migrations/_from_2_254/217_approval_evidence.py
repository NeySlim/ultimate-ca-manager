"""Upgrade step 217: a decided approval request outlives what it names.

approval_requests.requester_username and policy_name keep the names of the day, read once from the
account and the policy still there; users.approvals_void_before is when an account was last disabled,
or enabled again, whose earlier votes no longer count. SQLite gave a new request or policy the id of the last one
deleted: both tables are rebuilt with AUTOINCREMENT, as step 199 did, and on both backends the counter
starts above every id still named.
"""
import importlib
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

_183 = importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')
_199 = importlib.import_module('migrations._from_2_254.199_ssh_ids_never_reused')

ID_LIMIT = _199.ID_LIMIT
REQUESTS, POLICIES, USERS = 'approval_requests', 'certificate_policies', 'users'
# (table, column, SQLite type, PostgreSQL type)
COLUMNS = (
    (REQUESTS, 'requester_username', 'VARCHAR(80)', 'VARCHAR(80)'),
    (REQUESTS, 'policy_name', 'VARCHAR(100)', 'VARCHAR(100)'),
    (USERS, 'approvals_void_before', 'DATETIME', 'TIMESTAMP'),
)
# table -> (columns of other tables holding its id, audit resource_type)
TABLES = {REQUESTS: ((), 'approval'), POLICIES: (((REQUESTS, 'policy_id'),), 'policy')}
# What fills the new columns: (statement, the tables it reads)
FILLS = (
    (f"UPDATE {REQUESTS} SET requester_username = (SELECT username FROM {USERS} WHERE {USERS}.id = "
     f"{REQUESTS}.requester_id) WHERE requester_username IS NULL AND requester_id IS NOT NULL", (REQUESTS, USERS)),
    (f"UPDATE {REQUESTS} SET policy_name = (SELECT name FROM {POLICIES} WHERE {POLICIES}.id = "
     f"{REQUESTS}.policy_id) WHERE policy_name IS NULL AND policy_id IS NOT NULL", (REQUESTS, POLICIES)),
)


def _floor(table, rows, has_column):
    """The highest id of *table* the database still names, up to ID_LIMIT (0 if none)."""
    references, audit_type = TABLES[table]
    named = [rows(f"SELECT MAX({column}) FROM {other} WHERE {column} <= {ID_LIMIT}")[0][0] or 0
             for other, column in ((table, 'id'), *references) if has_column(other, column)]
    if has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type'):
        named += _183._ids_in_audit(rows(f"SELECT resource_id FROM audit_logs WHERE resource_type = '{audit_type}'"))
    return max((i for i in named if 0 < i <= ID_LIMIT), default=0)


# --- SQLite -----------------------------------------------------------------

def _change_sqlite(conn):
    def rows(query, *params):
        return conn.execute(query, params).fetchall()

    def has_column(table, column):
        return any(row[1] == column for row in rows(f'PRAGMA table_info("{table}")'))

    present = {name for (name,) in rows("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, column, kind, _pg in COLUMNS:
        if table in present and not has_column(table, column):
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {kind}')
    for statement, read in FILLS:
        if set(read) <= present:
            conn.execute(statement)
    for table in TABLES:
        if table not in present:
            continue
        stored = rows("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", table)[0][0]
        if 'AUTOINCREMENT' not in stored.upper():
            _199._rebuild_sqlite(conn, table, stored)
        seed = _floor(table, rows, has_column)
        current = rows("SELECT seq FROM sqlite_sequence WHERE name = ?", table)
        if not current:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (table, seed))
        elif current[0][0] < seed:
            conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (seed, table))


def _upgrade_sqlite(conn):
    # PRAGMA foreign_keys is ignored inside a transaction: switched off before it, so
    # dropping an old table neither cascades nor fails, and put back after it
    if conn.in_transaction:
        conn.commit()
    enforced = conn.execute('PRAGMA foreign_keys').fetchone()[0]
    conn.execute('PRAGMA foreign_keys = OFF')
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            _change_sqlite(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.execute(f'PRAGMA foreign_keys = {"ON" if enforced else "OFF"}')
    logger.info("[217] approval requests keep their names, their ids are never reused (SQLite)")


# --- PostgreSQL ---------------------------------------------------------------

def _upgrade_pg(conn):
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    columns = {t: {c['name'] for c in inspector.get_columns(t)} for t in inspector.get_table_names()}

    def rows(query):
        return conn.execute(text(query)).fetchall()

    def has_column(table, column):
        return column in columns.get(table, ())

    for table, column, _sqlite, kind in COLUMNS:
        if table in columns and not has_column(table, column):
            conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {column} {kind}'))
    for statement, read in FILLS:
        if set(read) <= set(columns):
            conn.execute(text(statement))
    for table in TABLES:
        if table not in columns:
            continue
        sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {'t': table}).scalar()
        if not sequence:
            logger.warning("[217] %s.id owns no sequence, left as it is (PostgreSQL)", table)
            continue
        seed = _floor(table, rows, has_column)
        current = conn.execute(text("SELECT pg_sequence_last_value(CAST(:s AS regclass))"),
                               {'s': sequence}).scalar() or 0
        if seed > current:
            conn.execute(text("SELECT setval(CAST(:s AS regclass), :n, true)"), {'s': sequence, 'n': seed})
    logger.info("[217] approval requests keep their names, their ids are never reused (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without the columns ignores them."""
    pass

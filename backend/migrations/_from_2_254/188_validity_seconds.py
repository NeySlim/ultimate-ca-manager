"""Upgrade step 188: durations in seconds and short-lived certificates (#477).

certificate_templates.validity_seconds and windows_enrollment_profiles.validity_seconds, NULL
(the days alone, as every row stored them); certificates.no_rev_avail, false; and
certificate_authorities.short_lived_revocation, false by default and set true, in the
transaction that adds it, on the CAs already there so they keep publishing revocation for every
leaf. A second run, or one after an interruption, keeps what was written since.
Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

# (table, column, SQLite type, PostgreSQL type)
COLUMNS = (
    ('certificate_templates', 'validity_seconds', 'INTEGER', 'INTEGER'),
    ('windows_enrollment_profiles', 'validity_seconds', 'INTEGER', 'INTEGER'),
    ('certificates', 'no_rev_avail', 'BOOLEAN NOT NULL DEFAULT 0', 'BOOLEAN NOT NULL DEFAULT FALSE'),
    ('certificate_authorities', 'short_lived_revocation',
     'BOOLEAN NOT NULL DEFAULT 0', 'BOOLEAN NOT NULL DEFAULT FALSE'),
)
# Set on the rows present when the column is added, in the transaction that adds it
EXISTING_ROWS = {('certificate_authorities', 'short_lived_revocation'): 'TRUE'}


def _upgrade_sqlite(conn):
    if not conn.in_transaction:
        conn.execute("BEGIN")
    for table, column, sqlite_type, _pg in COLUMNS:
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if present and column not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}")
            if (table, column) in EXISTING_ROWS:
                conn.execute(f"UPDATE {table} SET {column} = 1")
            logger.info(f"[188] {table}.{column} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, column, _sqlite, pg_type in COLUMNS:
        if table not in tables or column in {c['name'] for c in inspector.get_columns(table)}:
            continue
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {pg_type}"))
        if (table, column) in EXISTING_ROWS:
            conn.execute(text(f"UPDATE {table} SET {column} = {EXISTING_ROWS[(table, column)]}"))
        logger.info(f"[188] {table}.{column} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.7 ignores the columns."""
    pass

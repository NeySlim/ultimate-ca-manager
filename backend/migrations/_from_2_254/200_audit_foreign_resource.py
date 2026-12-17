"""Upgrade step 200: audit_logs.foreign_resource, the mark of an entry naming no object here (#503).

A restore sets it on the entries whose resource_id is an id of another installation, so the
history of the object holding that id here leaves them out. It is outside the entry's seal.
False on every existing entry. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'audit_logs'
COLUMN = 'foreign_resource'


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if present and COLUMN not in present:
        conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} BOOLEAN NOT NULL DEFAULT 0")
        logger.info(f"[200] {TABLE}.{COLUMN} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE not in set(inspector.get_table_names()):
        return
    if COLUMN not in {c['name'] for c in inspector.get_columns(TABLE)}:
        conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} BOOLEAN NOT NULL DEFAULT FALSE"))
        logger.info(f"[200] {TABLE}.{COLUMN} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: an older version ignores the column."""
    pass

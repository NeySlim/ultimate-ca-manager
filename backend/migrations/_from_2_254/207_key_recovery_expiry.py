"""Upgrade step 207: the deadline of an approved key recovery (#520).

key_recovery_requests.expires_at, NULL on the requests already there: an approval without it stands
seven days from its decision (models/key_recovery.py). Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'key_recovery_requests'
COLUMN = 'expires_at'


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if present and COLUMN not in present:
        conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} DATETIME")
        logger.info(f"[207] {TABLE}.{COLUMN} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE in inspector.get_table_names() and COLUMN not in {c['name'] for c in inspector.get_columns(TABLE)}:
        conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} TIMESTAMP"))
        logger.info(f"[207] {TABLE}.{COLUMN} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without the deadline ignores the column."""
    pass

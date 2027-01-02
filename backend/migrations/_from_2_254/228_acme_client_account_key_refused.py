"""Upgrade step 228: acme_client_accounts.key_change_refused_at, when the CA refused the next key of an account
(RFC 8555 §7.3.5) for the first time. NULL on existing accounts: not refused. Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE, COLUMN = 'acme_client_accounts', 'key_change_refused_at'


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
        if present and COLUMN not in present:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} DATETIME")
            logger.info(f"[228] {TABLE}.{COLUMN} added (SQLite)")
        conn.commit()
        return
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE in inspector.get_table_names() and COLUMN not in {c['name'] for c in inspector.get_columns(TABLE)}:
        conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} TIMESTAMP WITHOUT TIME ZONE"))
        logger.info(f"[228] {TABLE}.{COLUMN} added (PostgreSQL)")


def downgrade(conn):
    """No downgrade: a version without this column ignores it."""

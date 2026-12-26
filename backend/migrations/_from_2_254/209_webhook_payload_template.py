"""Upgrade step 209: the payload template of a webhook (#526).

webhook_endpoints.payload_template, NULL on the webhooks already there, which keep the body they send.
Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'webhook_endpoints'
COLUMN = 'payload_template'


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if present and COLUMN not in present:
        conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} TEXT")
        logger.info(f"[209] {TABLE}.{COLUMN} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE in inspector.get_table_names() and COLUMN not in {c['name'] for c in inspector.get_columns(TABLE)}:
        conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {COLUMN} TEXT"))
        logger.info(f"[209] {TABLE}.{COLUMN} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without the template ignores the column."""
    pass

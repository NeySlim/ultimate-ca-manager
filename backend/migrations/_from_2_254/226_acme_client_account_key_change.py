"""Upgrade step 226: the key change of an ACME CA account under way (RFC 8555 §7.3.5).

acme_client_accounts.next_account_key (stored like account_key) and key_change_at. NULL on existing
accounts: no change under way. Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'acme_client_accounts'
# name: (SQLite type, PostgreSQL type)
COLUMNS = {'next_account_key': ('TEXT', 'TEXT'), 'key_change_at': ('DATETIME', 'TIMESTAMP WITHOUT TIME ZONE')}


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
        for name, (kind, _pg) in COLUMNS.items():
            if present and name not in present:
                conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} {kind}")
                logger.info(f"[226] {TABLE}.{name} added (SQLite)")
        conn.commit()
        return
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE not in inspector.get_table_names():
        return
    present = {c['name'] for c in inspector.get_columns(TABLE)}
    for name, (_sqlite, kind) in COLUMNS.items():
        if name not in present:
            conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {name} {kind}"))
            logger.info(f"[226] {TABLE}.{name} added (PostgreSQL)")


def downgrade(conn):
    """No downgrade: a version without these columns ignores them."""

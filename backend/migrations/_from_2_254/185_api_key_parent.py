"""Upgrade step 185: the API key a key descends from.

``api_keys.parent_key_hash`` names, by its hash, the key that created or regenerated it; NULL, as
for every key written before it, is a key without a parent. Indexed: a revocation reads the
descendants. A name longer than the model's 100 characters, which SQLite let through, is cut
to 100 so that the database moves to PostgreSQL. Only adds: a 3.4 node ignores the column.
Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

KEYS = 'api_keys'
COLUMN = 'parent_key_hash'
DDL = f"ALTER TABLE {KEYS} ADD COLUMN {COLUMN} VARCHAR(255)"
INDEX = f"CREATE INDEX IF NOT EXISTS ix_{KEYS}_{COLUMN} ON {KEYS} ({COLUMN})"
CUT_NAMES = f"UPDATE {KEYS} SET name = substr(name, 1, 100) WHERE length(name) > 100"


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({KEYS})")}
        if not columns:
            return
        if COLUMN not in columns:
            conn.execute(DDL)
            logger.info("[185] api_keys.parent_key_hash added (SQLite)")
        conn.execute(INDEX)
        conn.execute(CUT_NAMES)
        conn.commit()
        return
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if KEYS not in inspector.get_table_names():
        return
    if COLUMN not in {c['name'] for c in inspector.get_columns(KEYS)}:
        conn.execute(text(DDL))
        logger.info("[185] api_keys.parent_key_hash added (PostgreSQL)")
    conn.execute(text(INDEX))
    conn.execute(text(CUT_NAMES))


def downgrade(conn):
    """No downgrade: 3.4 ignores the column."""
    pass

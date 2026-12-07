"""Upgrade step 191: the CA/Browser Forum mode of a CA (#483).

certificate_authorities.cabf_mode (false), cabf_validation_type and cabf_enabled_at (NULL):
every CA stays out of the mode. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'certificate_authorities'
# (column, SQLite type, PostgreSQL type)
COLUMNS = (
    ('cabf_mode', 'BOOLEAN NOT NULL DEFAULT 0', 'BOOLEAN NOT NULL DEFAULT FALSE'),
    ('cabf_validation_type', 'VARCHAR(2)', 'VARCHAR(2)'),
    ('cabf_enabled_at', 'DATETIME', 'TIMESTAMP WITHOUT TIME ZONE'),
)


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if not present:
        return
    for column, sqlite_type, _pg in COLUMNS:
        if column not in present:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {column} {sqlite_type}")
            logger.info(f"[191] {TABLE}.{column} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE not in inspector.get_table_names():
        return
    present = {c['name'] for c in inspector.get_columns(TABLE)}
    for column, _sqlite, pg_type in COLUMNS:
        if column not in present:
            conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {column} {pg_type}"))
            logger.info(f"[191] {TABLE}.{column} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.7 ignores the columns (UPGRADE.md: update every node first)."""
    pass

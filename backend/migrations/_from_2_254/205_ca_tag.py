"""Upgrade step 205: the free tag of a CA (#499).

certificate_authorities.tag, NULL: no tag of its own. It sorts CAs in lists and is read nowhere else.
Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'certificate_authorities'
ADD = f"ALTER TABLE {TABLE} ADD COLUMN tag VARCHAR(64)"


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if present and 'tag' not in present:
        conn.execute(ADD)
        logger.info(f"[205] {TABLE}.tag added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE in inspector.get_table_names() and 'tag' not in {c['name'] for c in inspector.get_columns(TABLE)}:
        conn.execute(text(ADD))
        logger.info(f"[205] {TABLE}.tag added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without tags ignores the column."""
    pass

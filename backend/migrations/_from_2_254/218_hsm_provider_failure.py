"""Upgrade step 218: why an HSM provider cannot be used, since when, and the configuration it took last.

hsm_providers.failure_cause and failing_since, NULL: nothing known against it. 'credentials_refused' suspends
the provider on every node until its credentials change. accepted_config, NULL: no login on record yet. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'hsm_providers'
COLUMNS = {'failure_cause': ('VARCHAR(32)', 'VARCHAR(32)'), 'failing_since': ('DATETIME', 'TIMESTAMP'),
           'accepted_config': ('VARCHAR(64)', 'VARCHAR(64)')}


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
        for name, (kind, _pg) in COLUMNS.items():
            if present and name not in present:
                conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} {kind}")
                logger.info(f"[218] {TABLE}.{name} added (SQLite)")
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
            logger.info(f"[218] {TABLE}.{name} added (PostgreSQL)")


def downgrade(conn):
    """No downgrade: a version without these columns ignores them."""

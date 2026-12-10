"""Upgrade step 194: the STARTTLS protocol of discovery (#496).

discovery_scan_profiles.protocol, the profile's choice (NULL: auto, by port), and
discovered_certificates.protocol, the protocol a certificate was read with (NULL: direct TLS,
as every row found before). Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLES = ('discovery_scan_profiles', 'discovered_certificates')
COLUMN = 'protocol'


def _upgrade_sqlite(conn):
    for table in TABLES:
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if present and COLUMN not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {COLUMN} VARCHAR(16)")
            logger.info(f"[194] {table}.{COLUMN} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table in TABLES:
        if table in tables and COLUMN not in {c['name'] for c in inspector.get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {COLUMN} VARCHAR(16)"))
            logger.info(f"[194] {table}.{COLUMN} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.8 ignores the columns."""
    pass

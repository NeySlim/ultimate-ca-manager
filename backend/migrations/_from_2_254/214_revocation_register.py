"""Upgrade step 214: what the revocation register and the publication state need.

crl_metadata.entries_recorded: whether the entries of an external CRL are in revoked_serials. NULL on
the CRLs served before this step: the scheduler's first pass, or the next CRL signed, records them.
certificate_authorities.crl_failure, crl_failed_at: why the last CRL could not be signed.
Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

# (table, column, SQLite type, PostgreSQL type)
COLUMNS = (
    ('crl_metadata', 'entries_recorded', 'BOOLEAN', 'BOOLEAN'),
    ('certificate_authorities', 'crl_failure', 'VARCHAR(32)', 'VARCHAR(32)'),
    ('certificate_authorities', 'crl_failed_at', 'DATETIME', 'TIMESTAMP'),
)


def _upgrade_sqlite(conn):
    for table, column, kind, _ in COLUMNS:
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if present and column not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            logger.info(f"[214] {table}.{column} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, column, _, kind in COLUMNS:
        if table in tables and column not in {c['name'] for c in inspector.get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
            logger.info(f"[214] {table}.{column} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without these columns ignores them."""

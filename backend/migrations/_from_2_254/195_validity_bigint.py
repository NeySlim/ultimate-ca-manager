"""Upgrade step 195: durations in seconds as BIGINT, and templates without expiry (#497).

A PostgreSQL integer ends at 2**31 - 1 seconds, 68 years: the SSH CA TTLs, the SSH token and
host durations, and the template and Windows profile durations widen to BIGINT (SQLite's
INTEGER already holds 64 bits). certificate_templates.no_expiry is added, false on every
existing row. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

COLUMNS = (
    ('ssh_cas', 'default_ttl'), ('ssh_cas', 'max_ttl'),
    ('ssh_host_enrollment_tokens', 'validity_seconds'), ('ssh_hosts', 'validity_seconds'),
    ('certificate_templates', 'validity_seconds'), ('windows_enrollment_profiles', 'validity_seconds'),
)
TEMPLATES = 'certificate_templates'
NO_EXPIRY = 'no_expiry'


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TEMPLATES})")}
    if present and NO_EXPIRY not in present:
        conn.execute(f"ALTER TABLE {TEMPLATES} ADD COLUMN {NO_EXPIRY} BOOLEAN NOT NULL DEFAULT 0")
        logger.info(f"[195] {TEMPLATES}.{NO_EXPIRY} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import BigInteger, inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, column in COLUMNS:
        if table not in tables:
            continue
        kind = next((c['type'] for c in inspector.get_columns(table) if c['name'] == column), None)
        if kind is not None and not isinstance(kind, BigInteger):
            conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE BIGINT"))
            logger.info(f"[195] {table}.{column} widened to BIGINT (PostgreSQL)")
    if TEMPLATES in tables and NO_EXPIRY not in {c['name'] for c in inspector.get_columns(TEMPLATES)}:
        conn.execute(text(f"ALTER TABLE {TEMPLATES} ADD COLUMN {NO_EXPIRY} BOOLEAN NOT NULL DEFAULT FALSE"))
        logger.info(f"[195] {TEMPLATES}.{NO_EXPIRY} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a 3.8 node reads the wider columns as they are and ignores no_expiry."""
    pass

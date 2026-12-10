"""Upgrade step 193: validation types, profiles and quotas of an EAB credential (#491).

acme_eab_credentials.allowed_validation_types, allowed_profiles and quotas (NULL: no restriction,
every credential keeps its behaviour), and acme_eab_issuances, what the quotas count.
Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'acme_eab_credentials'
COLUMNS = ('allowed_validation_types', 'allowed_profiles', 'quotas')
LEDGER = (
    "CREATE TABLE IF NOT EXISTS acme_eab_issuances ("
    "id {serial} PRIMARY KEY, eab_kid VARCHAR(255) NOT NULL, order_id VARCHAR(64), "
    "validation_type VARCHAR(4) NOT NULL, issued_at {timestamp} NOT NULL)"
)
INDEX = ("CREATE INDEX IF NOT EXISTS ix_acme_eab_issuances_kid_issued_at "
         "ON acme_eab_issuances (eab_kid, issued_at)")


def _upgrade_sqlite(conn):
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if present:
        for column in COLUMNS:
            if column not in present:
                conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {column} TEXT")
                logger.info(f"[193] {TABLE}.{column} added (SQLite)")
    conn.execute(LEDGER.format(serial='INTEGER', timestamp='DATETIME'))
    conn.execute(INDEX)
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE in inspector.get_table_names():
        present = {c['name'] for c in inspector.get_columns(TABLE)}
        for column in COLUMNS:
            if column not in present:
                conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {column} TEXT"))
                logger.info(f"[193] {TABLE}.{column} added (PostgreSQL)")
    conn.execute(text(LEDGER.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.8 ignores the columns and the table."""
    pass

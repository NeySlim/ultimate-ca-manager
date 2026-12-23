"""Upgrade step 203: ACME renewals a policy need not hold for approval (#514).

certificate_policies.acme_renewal_without_approval (false: every policy goes on holding them), and
acme_orders.renewal_exempted_order, the one order the certificate of a row renewed without approval
(NULL: none). Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

# (table, column, SQLite type, PostgreSQL type)
COLUMNS = (
    ('certificate_policies', 'acme_renewal_without_approval',
     'BOOLEAN NOT NULL DEFAULT 0', 'BOOLEAN NOT NULL DEFAULT FALSE'),
    ('acme_orders', 'renewal_exempted_order', 'VARCHAR(64)', 'VARCHAR(64)'),
)


def _upgrade_sqlite(conn):
    for table, column, sqlite_type, _pg in COLUMNS:
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if present and column not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}")
            logger.info(f"[203] {table}.{column} added (SQLite)")
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, column, _sqlite, pg_type in COLUMNS:
        if table in tables and column not in {c['name'] for c in inspector.get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {pg_type}"))
            logger.info(f"[203] {table}.{column} added (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without the option ignores the columns and holds every renewal."""
    pass

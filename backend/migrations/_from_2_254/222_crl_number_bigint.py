"""Upgrade step 222: CRL numbers as BIGINT, since some CAs number their CRLs by date and time.

A PostgreSQL integer ends at 2**31 - 1; SQLite's INTEGER already holds 64 bits. Only the columns still
``integer`` change, those of one table in one statement: it is rewritten once. Idempotent.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

COLUMNS = {
    'crl_metadata': ('crl_number', 'base_crl_number'),
    'crl_number_counters': ('last_number',),
}


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        return
    from sqlalchemy import text
    for table, columns in COLUMNS.items():
        narrow = set(conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = :name AND data_type = 'integer'"), {'name': table}).scalars())
        changes = [f'ALTER COLUMN {column} TYPE BIGINT' for column in columns if column in narrow]
        if changes:
            conn.execute(text(f"ALTER TABLE {table} {', '.join(changes)}"))
            logger.info(f"[222] {table}: {len(changes)} column(s) widened to BIGINT (PostgreSQL)")


def downgrade(conn):
    """No downgrade: a node of the release before reads and writes the wider columns."""

"""Upgrade step 225: the CSR an ACME client order sent to its CA, and the CA's last refusal of it.

acme_client_orders.sent_csr (PEM) and finalize_problem (JSON: type, detail, status, key type, whether
the CSR was refused). NULL on existing orders: nothing on record. Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'acme_client_orders'
COLUMNS = ('sent_csr', 'finalize_problem')


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
        for name in COLUMNS:
            if present and name not in present:
                conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} TEXT")
                logger.info(f"[225] {TABLE}.{name} added (SQLite)")
        conn.commit()
        return
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if TABLE not in inspector.get_table_names():
        return
    present = {c['name'] for c in inspector.get_columns(TABLE)}
    for name in COLUMNS:
        if name not in present:
            conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN {name} TEXT"))
            logger.info(f"[225] {TABLE}.{name} added (PostgreSQL)")


def downgrade(conn):
    """No downgrade: a version without these columns ignores them."""

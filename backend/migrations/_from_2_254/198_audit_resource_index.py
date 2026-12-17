"""Upgrade step 198: the audit entries of one resource are found by index (#503).

The history of a certificate asks the audit log for its own entries (resource_type and
resource_id). Partial: a resource_id longer than the 1024 characters an entry keeps (a bulk
list written before that cap) names no single resource and could exceed a PostgreSQL index row.
Both backends; idempotent.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

INDEX = 'ix_audit_logs_resource'
# Same name and predicate as the model's index, so create_all and this agree
CREATE_INDEX = (f"CREATE INDEX IF NOT EXISTS {INDEX} ON audit_logs (resource_type, resource_id) "
                "WHERE length(resource_id) <= 1024")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit_logs'").fetchone():
            conn.execute(CREATE_INDEX)
            conn.commit()
        logger.info(f"[198] {INDEX} (SQLite)")
        return
    from sqlalchemy import text
    if conn.execute(text("SELECT to_regclass('audit_logs')")).scalar() is not None:
        conn.execute(text(CREATE_INDEX))
    logger.info(f"[198] {INDEX} (PostgreSQL)")


def downgrade(conn):
    """No downgrade: an index is harmless."""
    pass

"""Upgrade step 196: the revocations of deleted SSH certificates without expiry (#497).

``ssh_revocation_tombstones`` keeps the KRL line of a revoked certificate without expiry once
its row is deleted: nothing else would ever take it out of the KRL. Both backends; idempotent.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'ssh_revocation_tombstones'
DDL = (f"CREATE TABLE IF NOT EXISTS {TABLE} ("
       "id {serial} PRIMARY KEY, refid VARCHAR(36) NOT NULL UNIQUE, "
       "ssh_ca_id INTEGER NOT NULL REFERENCES ssh_cas (id) ON DELETE CASCADE, "
       "serial INTEGER NOT NULL, key_id TEXT, line TEXT NOT NULL, "
       "revoked_at {timestamp}, revoke_reason VARCHAR(255), deleted_at {timestamp} NOT NULL)")
INDEX = f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_ssh_ca_id ON {TABLE} (ssh_ca_id)"


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        conn.execute(DDL.format(serial='INTEGER', timestamp='DATETIME'))
        conn.execute(INDEX)
        conn.commit()
        logger.info(f"[196] {TABLE} (SQLite)")
        return
    from sqlalchemy import text
    conn.execute(text(DDL.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))
    logger.info(f"[196] {TABLE} (PostgreSQL)")


def downgrade(conn):
    """No downgrade: an unused table is harmless."""
    pass

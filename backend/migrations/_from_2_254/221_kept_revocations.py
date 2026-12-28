"""Upgrade step 221: the final revocations of a deleted CA, kept for its issuer.

``kept_revocations`` holds them under the key of ``crl_number_counters`` (CA name and key), so the CA
imported again takes them back and its CRL lists them (RFC 5280 §3.3). Both backends; idempotent.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'kept_revocations'
DDL = (f"CREATE TABLE IF NOT EXISTS {TABLE} ("
       "id {serial} PRIMARY KEY, issuer_key VARCHAR(64) NOT NULL, serial_number VARCHAR(100) NOT NULL, "
       "revoked_at {timestamp} NOT NULL, revoke_reason VARCHAR(100), invalidity_at {timestamp}, "
       "valid_to {timestamp} NOT NULL, public_key_sha256 VARCHAR(64), published BOOLEAN, "
       "created_at {timestamp}, "
       f"CONSTRAINT uq_{TABLE}_issuer_serial UNIQUE (issuer_key, serial_number))")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        conn.execute(DDL.format(serial='INTEGER', timestamp='DATETIME'))
        conn.commit()
        logger.info(f"[221] {TABLE} (SQLite)")
        return
    from sqlalchemy import text
    conn.execute(text(DDL.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    logger.info(f"[221] {TABLE} (PostgreSQL)")


def downgrade(conn):
    """No downgrade: an unused table is harmless."""

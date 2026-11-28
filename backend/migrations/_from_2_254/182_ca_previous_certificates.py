"""Upgrade step 182: certificates a CA carried before a same-key reissue (RFC 5280 §4.1.2.2).

``ca_previous_certificates`` keeps the replaced certificate of a CA whose serial was not positive,
beside the one it carries now. Both backends; idempotent, a second run keeps the rows.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = (
    "CREATE TABLE IF NOT EXISTS ca_previous_certificates ("
    "id {serial} PRIMARY KEY, "
    "ca_id INTEGER NOT NULL REFERENCES certificate_authorities (id) ON DELETE CASCADE, "
    "crt TEXT NOT NULL, fingerprint_sha256 VARCHAR(64) NOT NULL UNIQUE, serial_number VARCHAR(100), "
    "valid_from {timestamp}, valid_to {timestamp}, reason VARCHAR(32) NOT NULL DEFAULT 'serial_reissue', "
    "replaced_at {timestamp} NOT NULL, replaced_by VARCHAR(80))"
)
INDEX = ("CREATE INDEX IF NOT EXISTS ix_ca_previous_certificates_ca_id "
         "ON ca_previous_certificates (ca_id)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        conn.execute(TABLE.format(serial='INTEGER', timestamp='DATETIME'))
        conn.execute(INDEX)
        conn.commit()
        logger.info("[182] ca_previous_certificates (SQLite)")
        return
    from sqlalchemy import text
    conn.execute(text(TABLE.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))
    logger.info("[182] ca_previous_certificates (PostgreSQL)")


def downgrade(conn):
    """No downgrade: an unused table is harmless."""
    pass

"""Upgrade step 215: a replaced CA certificate says who issued it and whether it is revoked.

``ca_previous_certificates`` gains ``issuer``, ``issuer_caref`` and the revocation columns, as
``ca_cross_certificates`` has them. The rows already there are self-signed roots reissued under
another serial (step 182): their issuer is their own subject. Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'ca_previous_certificates'
COLUMNS = (('issuer', 'TEXT'), ('issuer_caref', 'VARCHAR(36)'),
           ('revoked', 'BOOLEAN NOT NULL DEFAULT {false}'), ('revoked_at', '{timestamp}'),
           ('revoke_reason', 'VARCHAR(100)'))
INDEX = f'CREATE INDEX IF NOT EXISTS ix_{TABLE}_issuer_caref ON {TABLE} (issuer_caref)'
SELF_ISSUED = (f"UPDATE {TABLE} SET issuer = (SELECT subject FROM certificate_authorities ca "
               f"WHERE ca.id = {TABLE}.ca_id) WHERE issuer IS NULL AND reason = 'serial_reissue'")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        held = {row[1] for row in conn.execute(f'PRAGMA table_info("{TABLE}")')}
        if not held:
            return
        for name, kind in COLUMNS:
            if name not in held:
                conn.execute(f'ALTER TABLE {TABLE} ADD COLUMN {name} {kind.format(false="0", timestamp="DATETIME")}')
        conn.execute(INDEX)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'certificate_authorities'").fetchone():
            conn.execute(SELF_ISSUED)
        conn.commit()
        logger.info('[215] issuer and revocation of replaced CA certificates (SQLite)')
        return
    from sqlalchemy import inspect, text
    if not inspect(conn).has_table(TABLE):
        return
    for name, kind in COLUMNS:
        conn.execute(text(f'ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS {name} '
                          + kind.format(false='FALSE', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))
    if inspect(conn).has_table('certificate_authorities'):
        conn.execute(text(SELF_ISSUED))
    logger.info('[215] issuer and revocation of replaced CA certificates (PostgreSQL)')


def downgrade(conn):
    """No downgrade: the older release ignores the columns."""
    pass

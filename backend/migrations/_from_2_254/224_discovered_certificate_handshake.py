"""Upgrade step 224: the handshake that presented a discovered certificate (#531): the fingerprint it
belongs to, TLS version, cipher and chain sent, NULL until the next scan. The serial number takes any
length (PostgreSQL; SQLite enforces none): a server may present one of 60 bytes. Both backends; idempotent."""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'discovered_certificates'
COLUMNS = {'handshake_fingerprint': 'VARCHAR(64)', 'tls_version': 'TEXT',
           'cipher': 'TEXT', 'presented_chain': 'TEXT'}


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        present = {row[1] for row in conn.execute(f'PRAGMA table_info({TABLE})')}
        for name, kind in COLUMNS.items():
            if present and name not in present:
                conn.execute(f'ALTER TABLE {TABLE} ADD COLUMN {name} {kind}')
                logger.info(f'[224] {TABLE}.{name} added (SQLite)')
        conn.commit()
        return
    from sqlalchemy import inspect, text
    if TABLE not in inspect(conn).get_table_names():
        return
    # Already TEXT: PostgreSQL changes nothing and rewrites nothing
    conn.execute(text(f'ALTER TABLE {TABLE} ALTER COLUMN serial_number TYPE TEXT'))
    for name, kind in COLUMNS.items():
        conn.execute(text(f'ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS {name} {kind}'))
    logger.info(f'[224] {TABLE}: {", ".join(COLUMNS)} (PostgreSQL)')


def downgrade(conn):
    """No downgrade: a version without these columns ignores them."""

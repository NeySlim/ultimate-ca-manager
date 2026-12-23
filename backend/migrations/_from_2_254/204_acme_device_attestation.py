"""Upgrade step 204: ACME device attestation (#515).

acme_devices, the devices allowed to enroll; acme_accounts.device_attestation (false: every
existing account stays an ordinary one); the attested key and format of an authorization (NULL);
and the index that finds the certificates of a device. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

# (table, column, SQLite type, PostgreSQL type)
COLUMNS = (
    ('acme_accounts', 'device_attestation', 'BOOLEAN NOT NULL DEFAULT 0', 'BOOLEAN NOT NULL DEFAULT FALSE'),
    ('acme_authorizations', 'attested_key_sha256', 'VARCHAR(64)', 'VARCHAR(64)'),
    ('acme_authorizations', 'attestation_format', 'VARCHAR(20)', 'VARCHAR(20)'),
)
DEVICES = (
    "CREATE TABLE IF NOT EXISTS acme_devices ("
    "id {serial} PRIMARY KEY, identifier VARCHAR(255) NOT NULL UNIQUE, name VARCHAR(64) NOT NULL, "
    "san_dns TEXT, san_email TEXT, enabled BOOLEAN NOT NULL, created_at {timestamp} NOT NULL, "
    "updated_at {timestamp}, last_issued_at {timestamp}, created_by VARCHAR(255))"
)
# Same name as the model's index, so create_all and this agree
HOLDER_INDEX = ("CREATE INDEX IF NOT EXISTS ix_certificates_subject_holder "
                "ON certificates (subject_holder)")


def _upgrade_sqlite(conn):
    for table, column, sqlite_type, _pg in COLUMNS:
        present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if present and column not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}")
            logger.info(f"[204] {table}.{column} added (SQLite)")
    conn.execute(DEVICES.format(serial='INTEGER', timestamp='DATETIME'))
    if 'subject_holder' in {row[1] for row in conn.execute("PRAGMA table_info(certificates)")}:
        conn.execute(HOLDER_INDEX)
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, column, _sqlite, pg_type in COLUMNS:
        if table in tables and column not in {c['name'] for c in inspector.get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {pg_type}"))
            logger.info(f"[204] {table}.{column} added (PostgreSQL)")
    conn.execute(text(DEVICES.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    if 'certificates' in tables and 'subject_holder' in {c['name'] for c in inspector.get_columns('certificates')}:
        conn.execute(text(HOLDER_INDEX))


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without device attestation ignores the table and the columns."""
    pass

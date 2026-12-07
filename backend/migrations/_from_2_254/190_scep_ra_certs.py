"""Upgrade step 190: the RA certificate of a SCEP profile (#481).

scep_profiles.ra_enabled, false on every profile there; scep_ra_certs, the current and previous
RA certificate of each profile, one row per (profile, role). A second run, or one after an
interruption, keeps what was written since. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

PROFILES = 'scep_profiles'
CERTS = 'certificates'
TABLE = 'scep_ra_certs'
COLUMN = 'ra_enabled'
COLUMN_TYPES = {'sqlite': 'BOOLEAN NOT NULL DEFAULT 0', 'postgresql': 'BOOLEAN NOT NULL DEFAULT FALSE'}
CREATE = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} ("
    "id {serial} PRIMARY KEY, "
    f"profile_id INTEGER NOT NULL REFERENCES {PROFILES} (id) ON DELETE CASCADE, "
    f"certificate_id INTEGER NOT NULL REFERENCES {CERTS} (id) ON DELETE CASCADE, "
    "serial_number VARCHAR(100) NOT NULL, issuer_fingerprint VARCHAR(64) NOT NULL, "
    "role VARCHAR(16) NOT NULL, created_at {timestamp}, "
    "CONSTRAINT uq_scep_ra_certs_profile_role UNIQUE (profile_id, role))"
)
INDEX = f"CREATE INDEX IF NOT EXISTS ix_scep_ra_certs_certificate_id ON {TABLE} (certificate_id)"


def _upgrade_sqlite(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if PROFILES not in tables:
        return
    if not conn.in_transaction:
        conn.execute("BEGIN")
    if COLUMN not in {row[1] for row in conn.execute(f"PRAGMA table_info({PROFILES})")}:
        conn.execute(f"ALTER TABLE {PROFILES} ADD COLUMN {COLUMN} {COLUMN_TYPES['sqlite']}")
        logger.info(f"[190] {PROFILES}.{COLUMN} added (SQLite)")
    conn.execute(CREATE.format(serial='INTEGER', timestamp='DATETIME'))
    conn.execute(INDEX)
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    if PROFILES not in tables or CERTS not in tables:
        return
    if COLUMN not in {c['name'] for c in inspector.get_columns(PROFILES)}:
        conn.execute(text(f"ALTER TABLE {PROFILES} ADD COLUMN {COLUMN} {COLUMN_TYPES['postgresql']}"))
        logger.info(f"[190] {PROFILES}.{COLUMN} added (PostgreSQL)")
    conn.execute(text(CREATE.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.7 ignores the column and the table."""
    pass

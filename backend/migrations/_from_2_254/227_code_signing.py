"""Upgrade step 227: remote code signing (#537). The signing profiles, the API keys each one accepts and
the journal of the signatures. Three new tables, nothing existing is changed. Both backends; idempotent."""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLES = (
    """
CREATE TABLE IF NOT EXISTS code_signing_profiles (
    id {serial},
    refid VARCHAR(36) NOT NULL,
    name VARCHAR(100) NOT NULL,
    certificate_refid VARCHAR(36) NOT NULL,
    digest_algorithms TEXT NOT NULL,
    file_types TEXT NOT NULL,
    program_name TEXT,
    program_url TEXT,
    timestamp BOOLEAN NOT NULL,
    hourly_quota INTEGER NOT NULL,
    enabled BOOLEAN NOT NULL,
    created_at {timestamp},
    created_by VARCHAR(80),
    updated_at {timestamp},
    updated_by VARCHAR(80),
    UNIQUE (refid),
    UNIQUE (name)
)""",
    """
CREATE TABLE IF NOT EXISTS code_signing_profile_keys (
    id {plain},
    profile_id INTEGER NOT NULL,
    key_hash VARCHAR(255) NOT NULL,
    key_reference VARCHAR(36) NOT NULL,
    created_at {timestamp},
    created_by VARCHAR(80),
    UNIQUE (key_hash),
    FOREIGN KEY(profile_id) REFERENCES code_signing_profiles (id) ON DELETE CASCADE
)""",
    """
CREATE TABLE IF NOT EXISTS code_signatures (
    id {serial},
    refid VARCHAR(36) NOT NULL,
    state VARCHAR(16) NOT NULL,
    requested_at {timestamp} NOT NULL,
    completed_at {timestamp},
    profile_id INTEGER,
    profile_name VARCHAR(100) NOT NULL,
    key_reference VARCHAR(36),
    key_name VARCHAR(100),
    key_prefix VARCHAR(20),
    username VARCHAR(80),
    client_ip VARCHAR(64),
    file_type VARCHAR(16) NOT NULL,
    digest_algorithm VARCHAR(16) NOT NULL,
    digest VARCHAR(128) NOT NULL,
    file_name TEXT,
    certificate_refid VARCHAR(36),
    certificate_serial VARCHAR(100),
    certificate_sha256 VARCHAR(64),
    timestamp_serial VARCHAR(100),
    timestamp_time {timestamp},
    UNIQUE (refid)
)""",
)
INDEXES = (
    'CREATE INDEX IF NOT EXISTS ix_code_signing_profiles_certificate_refid '
    'ON code_signing_profiles (certificate_refid)',
    'CREATE INDEX IF NOT EXISTS ix_code_signing_profile_keys_profile_id ON code_signing_profile_keys (profile_id)',
    'CREATE INDEX IF NOT EXISTS ix_code_signing_profile_keys_key_reference '
    'ON code_signing_profile_keys (key_reference)',
    'CREATE INDEX IF NOT EXISTS ix_code_signatures_key_reference ON code_signatures (key_reference)',
    'CREATE INDEX IF NOT EXISTS ix_code_signatures_profile_requested ON code_signatures (profile_id, requested_at)',
    'CREATE INDEX IF NOT EXISTS ix_code_signatures_state_requested ON code_signatures (state, requested_at)',
    'CREATE INDEX IF NOT EXISTS ix_code_signatures_requested_at ON code_signatures (requested_at)',
    'CREATE INDEX IF NOT EXISTS ix_code_signatures_digest ON code_signatures (digest)',
    'CREATE INDEX IF NOT EXISTS ix_code_signatures_certificate_sha256 ON code_signatures (certificate_sha256)',
)


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        for table in TABLES:
            conn.execute(table.format(serial='INTEGER PRIMARY KEY AUTOINCREMENT', plain='INTEGER PRIMARY KEY',
                                      timestamp='DATETIME'))
        for index in INDEXES:
            conn.execute(index)
        conn.commit()
        logger.info('[227] code signing profiles, keys and signatures (SQLite)')
        return
    from sqlalchemy import text
    for table in TABLES:
        conn.execute(text(table.format(serial='SERIAL PRIMARY KEY', plain='SERIAL PRIMARY KEY',
                                       timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    for index in INDEXES:
        conn.execute(text(index))
    logger.info('[227] code signing profiles, keys and signatures (PostgreSQL)')


def downgrade(conn):
    """No downgrade: a version without the tables ignores them."""

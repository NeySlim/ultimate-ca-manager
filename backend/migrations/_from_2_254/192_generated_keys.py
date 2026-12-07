"""Upgrade step 192: the keys UCM generated, kept beyond the row that holds them (#483, BR 6.1.1.3).

``generated_keys`` holds the SHA-256 of each SubjectPublicKeyInfo; filled from the certificates
and CAs whose key UCM generated (imported_from), and from those holding a private key nobody imported
(re-keys, EST serverkeygen, a CSR UCM generated then signed). Both backends; idempotent.
"""
import base64
import hashlib
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = (
    "CREATE TABLE IF NOT EXISTS generated_keys ("
    "id {serial} PRIMARY KEY, public_key_sha256 VARCHAR(64) NOT NULL UNIQUE, created_at {timestamp})"
)
INDEX = "CREATE INDEX IF NOT EXISTS ix_generated_keys_public_key_sha256 ON generated_keys (public_key_sha256)"
# (table, imported_from values whose key UCM generated)
SOURCES = (
    ('certificates', ('generated', 'csr_generated')),
    ('certificate_authorities', ('generated', 'external_csr')),
)


def _digest(crt, csr):
    """SHA-256 of the key of a stored certificate, else of its CSR; None when neither reads."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    for value, load in ((crt, x509.load_pem_x509_certificate), (csr, x509.load_pem_x509_csr)):
        if not value:
            continue
        try:
            key = load(base64.b64decode(value)).public_key()
            return hashlib.sha256(key.public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()
        except Exception:  # noqa: BLE001 - unreadable here: the next source, or nothing to keep
            continue
    return None


def _digests(rows):
    return {d for d in (_digest(crt, csr) for crt, csr in rows) if d}


# imported_from of a row whose key came from outside UCM, with msca:<name>
IMPORTS = ('manual', 'import', 'imported', 'opnsense', 'smart_import')


def _select(table, values):
    marks = ', '.join(f"'{v}'" for v in values)
    imports = ', '.join(f"'{v}'" for v in IMPORTS)
    return (f"SELECT crt, csr FROM {table} WHERE imported_from IN ({marks}) "
            f"OR (prv IS NOT NULL AND prv <> '' AND (imported_from IS NULL "
            f"OR (imported_from NOT IN ({imports}) AND imported_from NOT LIKE 'msca:%')))")


def _upgrade_sqlite(conn):
    conn.execute(TABLE.format(serial='INTEGER', timestamp='DATETIME'))
    conn.execute(INDEX)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    found = set()
    for table, values in SOURCES:
        if table in tables:
            found |= _digests(conn.execute(_select(table, values)).fetchall())
    conn.executemany("INSERT OR IGNORE INTO generated_keys (public_key_sha256, created_at) "
                     "VALUES (?, CURRENT_TIMESTAMP)", [(d,) for d in sorted(found)])
    conn.commit()
    logger.info(f"[192] generated_keys, {len(found)} key(s) found (SQLite)")


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    conn.execute(text(TABLE.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))
    tables = set(inspect(conn).get_table_names())
    found = set()
    for table, values in SOURCES:
        if table in tables:
            found |= _digests(conn.execute(text(_select(table, values))).fetchall())
    for digest in sorted(found):
        conn.execute(text("INSERT INTO generated_keys (public_key_sha256, created_at) "
                          "VALUES (:d, CURRENT_TIMESTAMP) ON CONFLICT (public_key_sha256) DO NOTHING"),
                     {'d': digest})
    logger.info(f"[192] generated_keys, {len(found)} key(s) found (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.7 ignores the table."""
    pass

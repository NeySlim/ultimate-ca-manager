"""Upgrade step 192: the keys UCM generated, kept beyond the row that holds them (#483, BR 6.1.1.3).

``generated_keys`` holds the SHA-256 of each SubjectPublicKeyInfo and its origin: 'generated' for
the rows whose imported_from says UCM generated the key, 'presumed' for every other row holding a
private key. A presumption: before 3.7 the origin of a held key was not recorded (a re-key of an
imported certificate keeps imported_from='manual'), so a key held at the upgrade is refused by
default. Both backends; idempotent.
"""
import base64
import hashlib
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = (
    "CREATE TABLE IF NOT EXISTS generated_keys ("
    "id {serial} PRIMARY KEY, public_key_sha256 VARCHAR(64) NOT NULL, "
    "origin VARCHAR(16) NOT NULL DEFAULT 'generated', created_at {timestamp})"
)
# The model's unique=True, index=True: one unique index, as a fresh install builds it
INDEX = ("CREATE UNIQUE INDEX IF NOT EXISTS ix_generated_keys_public_key_sha256 "
         "ON generated_keys (public_key_sha256)")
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


def _select(table, values):
    """(crt, csr, generated) of each row whose key UCM generated or held."""
    marks = ', '.join(f"'{v}'" for v in values)
    return (f"SELECT crt, csr, CASE WHEN imported_from IN ({marks}) THEN 1 ELSE 0 END FROM {table} "
            f"WHERE imported_from IN ({marks}) OR (prv IS NOT NULL AND prv <> '')")


def _origins(found, rows):
    """Adds {digest: origin} of *rows* to *found*; 'generated' wins over 'presumed'."""
    for crt, csr, generated in rows:
        digest = _digest(crt, csr)
        if digest and found.get(digest) != 'generated':
            found[digest] = 'generated' if generated else 'presumed'


def _upgrade_sqlite(conn):
    conn.execute(TABLE.format(serial='INTEGER', timestamp='DATETIME'))
    conn.execute(INDEX)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    found = {}
    for table, values in SOURCES:
        if table in tables:
            _origins(found, conn.execute(_select(table, values)).fetchall())
    conn.executemany("INSERT OR IGNORE INTO generated_keys (public_key_sha256, origin, created_at) "
                     "VALUES (?, ?, CURRENT_TIMESTAMP)", sorted(found.items()))
    conn.commit()
    logger.info(f"[192] generated_keys, {len(found)} key(s) found (SQLite)")


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    conn.execute(text(TABLE.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))
    tables = set(inspect(conn).get_table_names())
    found = {}
    for table, values in SOURCES:
        if table in tables:
            _origins(found, conn.execute(text(_select(table, values))).fetchall())
    for digest, origin in sorted(found.items()):
        conn.execute(text("INSERT INTO generated_keys (public_key_sha256, origin, created_at) "
                          "VALUES (:d, :o, CURRENT_TIMESTAMP) ON CONFLICT (public_key_sha256) DO NOTHING"),
                     {'d': digest, 'o': origin})
    logger.info(f"[192] generated_keys, {len(found)} key(s) found (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version older than 3.7 ignores the table."""
    pass

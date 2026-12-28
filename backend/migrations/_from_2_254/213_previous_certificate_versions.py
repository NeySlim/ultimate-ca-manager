"""Upgrade step 213: a renewed certificate keeps its earlier versions.

certificates gains the link to the record that replaced the row and the fate chosen for it, NULL on
every row already there: what an earlier release overwrote cannot be brought back, and the serials it
revoked as superseded stay revoked. key_recovery_requests.cert_sha256 is read from the certificate of
an open request unless it was renewed since. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import base64
import hashlib
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

CERTS, REQUESTS = 'certificates', 'key_recovery_requests'
INDEX = 'ix_certificates_version_of_id'
# Nearly every row is NULL: only the versions are indexed
ON_VERSIONS = f'{INDEX} ON {CERTS} (version_of_id) WHERE version_of_id IS NOT NULL'
COLUMNS = {
    CERTS: (('version_of_id', 'INTEGER'), ('replaced_at', 'DATETIME'),
            ('old_certificate_policy', 'VARCHAR(20)'), ('planned_revocation_at', 'DATETIME'),
            ('replacement_deployed_at', 'DATETIME')),
    REQUESTS: (('cert_sha256', 'VARCHAR(64)'),),
}
# The row a request names still holds the certificate it was opened on
_OPEN = (f"SELECT r.id, c.crt FROM {REQUESTS} r JOIN {CERTS} c ON c.id = r.cert_id AND c.refid = r.cert_refid "
         "WHERE r.cert_sha256 IS NULL AND r.status IN ('pending', 'approved') AND c.crt IS NOT NULL "
         "AND (c.renewed_at IS NULL OR c.renewed_at <= r.requested_at)")


def _digests(rows):
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    for request_id, crt in rows:
        try:
            der = x509.load_pem_x509_certificate(base64.b64decode(crt)).public_bytes(Encoding.DER)
        except ValueError:
            continue  # unreadable: the request stays without a digest
        yield request_id, hashlib.sha256(der).hexdigest()


def _upgrade_sqlite(conn):
    present = {table: {row[1] for row in conn.execute(f"PRAGMA table_info({table})")} for table in COLUMNS}
    for table, columns in COLUMNS.items():
        for name, kind in columns:
            if present[table] and name not in present[table]:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                logger.info(f"[213] {table}.{name} added (SQLite)")
    if present[CERTS]:
        conn.execute(f"CREATE INDEX IF NOT EXISTS {ON_VERSIONS}")
    if present[CERTS] and present[REQUESTS]:
        conn.executemany(f"UPDATE {REQUESTS} SET cert_sha256 = ? WHERE id = ?",
                         [(digest, i) for i, digest in _digests(conn.execute(_OPEN).fetchall())])
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, columns in COLUMNS.items():
        if table not in tables:
            continue
        present = {c['name'] for c in inspector.get_columns(table)}
        for name, kind in columns:
            if name not in present:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind.replace('DATETIME', 'TIMESTAMP')}"))
                logger.info(f"[213] {table}.{name} added (PostgreSQL)")
    if CERTS in tables:
        conn.execute(text(f"CREATE INDEX IF NOT EXISTS {ON_VERSIONS}"))
    if set(COLUMNS) <= tables:
        for i, digest in _digests(conn.execute(text(_OPEN)).fetchall()):
            conn.execute(text(f"UPDATE {REQUESTS} SET cert_sha256 = :digest WHERE id = :id"),
                         {'digest': digest, 'id': i})


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: a version without these columns ignores them."""

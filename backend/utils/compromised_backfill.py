"""The keys of rows already revoked for a compromise, put in ``compromised_keys``.

Run once by upgrade step 220 and after each restore, whose archive may be older than the register. SQL
alone, no model: it reads a database of any 3.x. Idempotent, SQLite and PostgreSQL.
"""
import sqlite3

from utils.datetime_utils import utc_now
from utils.revocation_reasons import normalize_revocation_reason
from utils.spki_digest import certificate_key_sha256, ssh_key_sha256

COMPROMISES = ('keyCompromise', 'cACompromise')
_REASON = "{0}.revoke_reason IS NOT NULL AND lower({0}.revoke_reason) LIKE '%compromise%'"
_LOCAL = "'local'"
_ISSUED = ("CASE WHEN r.caref IS NOT NULL AND r.caref <> '' THEN 'local' "
           "WHEN r.source IN ('acme_client', 'msca') THEN r.source ELSE 'external' END")
_READ = certificate_key_sha256
# (tables read, reader of the key, SELECT reason, key, revoked_at, refid, subject, source): the rows
# that name a certificate first, the records of one deleted since last
SOURCES = (
    (('certificates',), _READ,
     f"SELECT r.revoke_reason, r.crt, r.revoked_at, r.refid, r.subject, {_ISSUED} FROM certificates r "
     f"WHERE r.revoked AND {_REASON.format('r')} ORDER BY r.id"),
    (('certificate_authorities',), _READ,
     f"SELECT r.revoke_reason, r.crt, r.revoked_at, r.refid, r.subject, {_LOCAL} FROM certificate_authorities r "
     f"WHERE r.revoked AND {_REASON.format('r')} ORDER BY r.id"),
    (('ca_cross_certificates', 'certificate_authorities'), _READ,
     f"SELECT r.revoke_reason, r.crt, r.revoked_at, a.refid, r.subject, "
     f"CASE WHEN r.issuer_caref IS NULL THEN 'external' ELSE {_LOCAL} END FROM ca_cross_certificates r "
     f"JOIN certificate_authorities a ON a.id = r.ca_id WHERE r.revoked AND {_REASON.format('r')} ORDER BY r.id"),
    (('ca_previous_certificates', 'certificate_authorities'), _READ,
     f"SELECT r.revoke_reason, r.crt, r.revoked_at, a.refid, a.subject, "
     f"CASE WHEN r.issuer_caref IS NULL THEN 'external' ELSE {_LOCAL} END FROM ca_previous_certificates r "
     f"JOIN certificate_authorities a ON a.id = r.ca_id WHERE r.revoked AND {_REASON.format('r')} ORDER BY r.id"),
    (('ssh_certificates',), ssh_key_sha256,
     f"SELECT r.revoke_reason, r.public_key, r.revoked_at, r.refid, NULL, {_LOCAL} FROM ssh_certificates r "
     f"WHERE r.revoked AND {_REASON.format('r')} ORDER BY r.id"),
    # A record whose certificate row does not say revoked, then the ones that kept the digest
    (('revoked_serials', 'certificates'), _READ,
     f"SELECT s.revoke_reason, r.crt, s.revoked_at, r.refid, r.subject, {_LOCAL} FROM revoked_serials s "
     f"JOIN certificates r ON r.caref = s.caref AND r.serial_number = s.serial_number "
     f"WHERE s.public_key_sha256 IS NULL AND {_REASON.format('s')} ORDER BY s.id"),
    (('revoked_serials',), lambda digest: digest,
     f"SELECT s.revoke_reason, s.public_key_sha256, s.revoked_at, NULL, NULL, {_LOCAL} FROM revoked_serials s "
     f"WHERE s.public_key_sha256 IS NOT NULL AND {_REASON.format('s')} ORDER BY s.id"),
)
_KEEP = ("INSERT INTO compromised_keys (public_key_sha256, revoked_at, source, cert_refid, subject, created_at) "
         "VALUES (:digest, COALESCE(:revoked_at, :now), :source, :refid, :subject, :now) "
         "ON CONFLICT (public_key_sha256) DO NOTHING")


def keep_revoked_keys(conn) -> int:
    """Adds the missing keys; the count of the keys found. *conn*: sqlite3 or SQLAlchemy. No commit."""
    if isinstance(conn, sqlite3.Connection):
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        run, now = conn.execute, str(utc_now())
    else:
        from sqlalchemy import inspect, text
        tables = set(inspect(conn).get_table_names())
        now = str(utc_now()) if conn.dialect.name == 'sqlite' else utc_now()

        def run(sql, values=None):
            return conn.execute(text(sql), values or {})
    if 'compromised_keys' not in tables:
        return 0
    found = {}
    for needed, digest_of, select in SOURCES:
        if not set(needed) <= tables:
            continue
        for reason, key, revoked_at, refid, subject, source in run(select).fetchall():
            digest = digest_of(key) if normalize_revocation_reason(reason) in COMPROMISES else None
            if digest:
                found.setdefault(digest, {'digest': digest, 'revoked_at': revoked_at, 'refid': refid,
                                          'subject': subject, 'source': source, 'now': now})
    for digest in sorted(found):
        run(_KEEP, found[digest])
    return len(found)

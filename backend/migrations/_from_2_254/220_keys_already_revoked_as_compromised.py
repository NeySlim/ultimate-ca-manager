"""Upgrade step 220: the keys of certificates, CAs, cross-certificates and SSH certificates already
revoked for keyCompromise, or a CA's for cACompromise, join ``compromised_keys``, which every signature reads.

Until 3.13 the register only held keys revoked since 2.254, for keyCompromise, and the signature of a CA
never read it (RFC 5280 §5.3.1, BR 4.9.12, 6.1.1.3). Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True


def upgrade(conn):
    from utils.compromised_backfill import keep_revoked_keys
    found = keep_revoked_keys(conn)
    if isinstance(conn, sqlite3.Connection):
        conn.commit()
    if found:
        logger.info("[220] %s key(s) revoked as compromised, no longer certified", found)


def downgrade(conn):
    """No downgrade: an older version reads the same register."""

"""Upgrade step 186: users.totp_secret widened to VARCHAR(255), room for a database-key token.

Widening only: the secrets are encrypted later, by the elected node once no 3.4 node beats
(auth.totp), never here while 3.4 nodes may still serve. SQLite does not enforce the length.
Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

WIDTH = 255


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        logger.info("[186] users.totp_secret: nothing to do on SQLite")
        return
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    if 'users' not in inspector.get_table_names():
        return
    column = next((c for c in inspector.get_columns('users') if c['name'] == 'totp_secret'), None)
    if column is None or (getattr(column['type'], 'length', None) or WIDTH) >= WIDTH:
        return
    conn.execute(text(f"ALTER TABLE users ALTER COLUMN totp_secret TYPE VARCHAR({WIDTH})"))
    logger.info("[186] users.totp_secret widened to VARCHAR(%d) (PostgreSQL)", WIDTH)


def downgrade(conn):
    """No downgrade: a 3.4 node reads the wider column as it is."""
    pass

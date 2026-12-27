"""Upgrade step 211 (PostgreSQL): validity dates shifted by the server's time zone are put right.

Until 3.12 a date bound with an offset was stored in the zone of the session, not in UTC. The dates
of the CAs, certificates, mTLS enrollments, trust store entries and discovered certificates are read
again in their certificate (utils/certificate_dates.py); only the wrong rows are written. Every row is
compared: the zone may have changed since. Idempotent; the runner commits it with its registry row.
SQLite never shifted a date.
"""
import sqlite3
import time

pg_compatible = True


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        return
    from sqlalchemy import inspect, text
    from migrations._from_2_254 import Progress, say
    from utils import certificate_dates
    tables = set(inspect(conn).get_table_names())
    total = sum(conn.execute(text(f'SELECT count(*) FROM {d.table} WHERE {d.certificate} IS NOT NULL')).scalar()
                for d in certificate_dates.CHECKED if d.table in tables)
    # Read before the first row: a node still on the former version may shift one after it is read
    certificate_dates.expect_recheck(conn)
    started = time.monotonic()
    outcome = certificate_dates.correct(conn, Progress('dates compared with their certificate', total))
    say(f"    {outcome.describe()} ({time.monotonic() - started:.1f} s)")


def downgrade(conn):
    """No downgrade: the dates are those of the certificates."""

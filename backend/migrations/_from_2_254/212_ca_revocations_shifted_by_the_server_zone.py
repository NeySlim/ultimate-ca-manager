"""Upgrade step 212 (PostgreSQL): what step 211 left of the dates shifted by the server's time zone.

3.13 compared neither the cross-certificates nor the revocation records of a CA or a cross-certificate:
west of UTC such a revocation left the CRL hours before its certificate expired. The comparison of step
211 (utils/certificate_dates.py), which now holds them, runs again. Idempotent; SQLite never shifted a date.
"""
import sqlite3
import time

pg_compatible = True


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        return
    from migrations._from_2_254 import say
    from utils import certificate_dates
    started = time.monotonic()
    outcome = certificate_dates.correct(conn)
    say(f"    {outcome.describe()} ({time.monotonic() - started:.1f} s)")


def downgrade(conn):
    """No downgrade: the dates are those of the certificates."""

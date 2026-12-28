"""Upgrade step 219: what failed and is not settled stays known.

``auto_renewal_failures``: the certificates the scheduled renewal could not renew, filled by its next pass.
``deploy_deliveries.failed_at``: when a deployment was given up. A failure already there gets the date it was
queued when it is the last delivery of its deployment and younger than the retention of the successful ones:
beyond, the success that followed it may be gone. NULL otherwise, a failure nobody is asked to settle.
``ix_notification_log_recipient``: the last mail of an address. Idempotent, dual-backend.
"""
import logging
import sqlite3
from datetime import timedelta

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = ("CREATE TABLE IF NOT EXISTS auto_renewal_failures ("
         "id {serial} PRIMARY KEY, certificate_id INTEGER NOT NULL, serial_number VARCHAR(100), error TEXT, "
         "first_failed_at {timestamp} NOT NULL, last_failed_at {timestamp} NOT NULL, emailed_at {timestamp})")
# The model's unique=True, index=True: one unique index, as a fresh install builds it
INDEX = ("CREATE UNIQUE INDEX IF NOT EXISTS ix_auto_renewal_failures_certificate_id "
         "ON auto_renewal_failures (certificate_id)")
SETTING = "SELECT value FROM system_config WHERE key = 'deliveries.retention.succeeded_days'"
DEFAULT_DAYS = 30
LAST_FAILURES = ("UPDATE deploy_deliveries SET failed_at = created_at WHERE status = 'failed' AND failed_at IS NULL "
                 "AND created_at >= {since} AND NOT EXISTS (SELECT 1 FROM deploy_deliveries newer "
                 "WHERE newer.binding_id = deploy_deliveries.binding_id "
                 "AND newer.binding_type = deploy_deliveries.binding_type AND newer.id > deploy_deliveries.id)")
LOG_INDEX = "CREATE INDEX IF NOT EXISTS ix_notification_log_recipient ON notification_log (recipient, id)"


def _since(row):
    """The oldest failure to keep in sight, as the stored naive-UTC text (0 or less: no limit)."""
    from utils.datetime_utils import utc_now
    try:
        days = int(row[0]) if row else DEFAULT_DAYS
    except (TypeError, ValueError):
        days = DEFAULT_DAYS
    if not 0 < days <= 36500:
        return '1970-01-01 00:00:00'
    return (utc_now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')


def _upgrade_sqlite(conn):
    conn.execute(TABLE.format(serial='INTEGER', timestamp='DATETIME'))
    conn.execute(INDEX)
    columns = {row[1] for row in conn.execute('PRAGMA table_info(deploy_deliveries)')}
    if columns:
        if 'failed_at' not in columns:
            conn.execute('ALTER TABLE deploy_deliveries ADD COLUMN failed_at DATETIME')
        # Whether or not this run added the column: SQLite may have kept it from a run cut before the update
        setting = (conn.execute(SETTING).fetchone()
                   if conn.execute('PRAGMA table_info(system_config)').fetchall() else None)
        conn.execute(LAST_FAILURES.format(since='?'), (_since(setting),))
    if conn.execute('PRAGMA table_info(notification_log)').fetchall():
        conn.execute(LOG_INDEX)
    conn.commit()
    logger.info('[219] failures that stay visible (SQLite)')


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    conn.execute(text(TABLE.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    conn.execute(text(INDEX))
    inspector = inspect(conn)
    tables = inspector.get_table_names()
    if 'deploy_deliveries' in tables:
        if 'failed_at' not in {c['name'] for c in inspector.get_columns('deploy_deliveries')}:
            conn.execute(text('ALTER TABLE deploy_deliveries ADD COLUMN failed_at TIMESTAMP WITHOUT TIME ZONE'))
        setting = conn.execute(text(SETTING)).fetchone() if 'system_config' in tables else None
        conn.execute(text(LAST_FAILURES.format(since='CAST(:since AS TIMESTAMP)')), {'since': _since(setting)})
    if 'notification_log' in tables:
        conn.execute(text(LOG_INDEX))
    logger.info('[219] failures that stay visible (PostgreSQL)')


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: an older version ignores the table, the column and the index."""
    pass

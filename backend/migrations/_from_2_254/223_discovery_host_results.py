"""Upgrade step 223: what a discovery scan made of each host (#531), and the count of each outcome
on its run: NULL on the runs of before, whose hosts were never kept. Both backends; idempotent."""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'discovery_host_results'
RUNS = 'discovery_scan_runs'
DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    id {{serial}} PRIMARY KEY,
    run_id INTEGER NOT NULL,
    target VARCHAR(1024) NOT NULL,
    port INTEGER NOT NULL,
    sni_hostname VARCHAR(1024) NOT NULL,
    outcome VARCHAR(16) NOT NULL,
    error TEXT,
    discovered_certificate_id INTEGER,
    checked_at {{timestamp}} NOT NULL,
    FOREIGN KEY(run_id) REFERENCES {RUNS} (id) ON DELETE CASCADE,
    FOREIGN KEY(discovered_certificate_id) REFERENCES discovered_certificates (id) ON DELETE SET NULL
)
"""
INDEXES = (
    f'CREATE INDEX IF NOT EXISTS ix_discovery_host_results_run ON {TABLE} (run_id, outcome, id)',
    f'CREATE INDEX IF NOT EXISTS ix_{TABLE}_discovered_certificate_id ON {TABLE} (discovered_certificate_id)',
)


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        present = {row[1] for row in conn.execute(f'PRAGMA table_info({RUNS})')}
        if not present:
            return
        conn.execute(DDL.format(serial='INTEGER', timestamp='DATETIME'))
        for index in INDEXES:
            conn.execute(index)
        if 'outcome_counts' not in present:
            conn.execute(f'ALTER TABLE {RUNS} ADD COLUMN outcome_counts TEXT')
        conn.commit()
        logger.info(f'[223] {TABLE} and {RUNS}.outcome_counts (SQLite)')
        return
    from sqlalchemy import inspect, text
    if RUNS not in inspect(conn).get_table_names():
        return
    conn.execute(text(DDL.format(serial='SERIAL', timestamp='TIMESTAMP WITHOUT TIME ZONE')))
    for index in INDEXES:
        conn.execute(text(index))
    conn.execute(text(f'ALTER TABLE {RUNS} ADD COLUMN IF NOT EXISTS outcome_counts TEXT'))
    logger.info(f'[223] {TABLE} and {RUNS}.outcome_counts (PostgreSQL)')


def downgrade(conn):
    """No downgrade: a version without the table ignores it."""

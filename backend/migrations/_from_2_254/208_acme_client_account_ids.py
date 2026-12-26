"""Upgrade step 208: the ACME proxy setting names an account that exists, and an ACME CA account
id is never handed out again (#524).

Deleting the account chosen for the proxy left its id in `acme.proxy.acme_account_id`: an id
without an account is emptied (no account chosen). SQLite then gave that id to the next account
created, whose history the audit entries of the old one also became: the table is rebuilt with
AUTOINCREMENT, as step 199 did; on both backends the counter starts above every id still named.
"""
import importlib
import logging
import sqlite3

from migrations._from_2_254 import say

logger = logging.getLogger(__name__)
pg_compatible = True

_183 = importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')
_199 = importlib.import_module('migrations._from_2_254.199_ssh_ids_never_reused')

TABLE = 'acme_client_accounts'
SETTING = 'acme.proxy.acme_account_id'
AUDIT_TYPE = 'acme_client_account'
ID_LIMIT = _199.ID_LIMIT
# Columns that keep an account id, with a foreign key or without one
REFERENCES = (('acme_client_orders', 'acme_client_account_id'), ('acme_dns_update_keys', 'acme_client_account_id'),
              ('acme_proxy_dns_challenges', 'acme_client_account_id'))


def _named_by(value):
    """The id the proxy reads in the setting (int() takes ' +05 '), or None."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _floor(rows, has_column, setting):
    """The highest id the database still names anywhere, up to ID_LIMIT (0 if none)."""
    named = [rows(f"SELECT MAX({column}) FROM {table} WHERE {column} <= {ID_LIMIT}")[0][0] or 0
             for table, column in ((TABLE, 'id'), *REFERENCES) if has_column(table, column)]
    if has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type'):
        named += _183._ids_in_audit(rows(
            f"SELECT resource_id FROM audit_logs WHERE resource_type = '{AUDIT_TYPE}'"))
    named.append(_named_by(setting) or 0)
    return max((i for i in named if 0 < i <= ID_LIMIT), default=0)


def _dangling(rows, setting):
    """Whether the setting names an id no account has."""
    chosen = _named_by(setting)
    return chosen is not None and chosen not in {i for (i,) in rows(f"SELECT id FROM {TABLE}")}


def _said(setting):
    say(f"    {SETTING} named the ACME CA account {setting!r}, which does not exist: emptied, "
        "choose the upstream CA account of the ACME proxy again")


# --- SQLite -----------------------------------------------------------------

def _repair_sqlite(conn):
    """The counter above every id named, then the setting emptied if it dangles: its value, else None."""
    def rows(query):
        return conn.execute(query).fetchall()

    def has_column(table, column):
        return any(row[1] == column for row in rows(f'PRAGMA table_info("{table}")'))

    found = rows(f"SELECT value FROM system_config WHERE key = '{SETTING}'") if has_column('system_config', 'key') else []
    setting = found[0][0] if found else None
    seed = _floor(rows, has_column, setting)
    current = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (TABLE,)).fetchone()
    if current is None:
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (TABLE, seed))
    elif current[0] < seed:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (seed, TABLE))
    if not _dangling(rows, setting):
        return None
    conn.execute("UPDATE system_config SET value = '' WHERE key = ?", (SETTING,))
    return setting


def _upgrade_sqlite(conn):
    stored = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)).fetchone()
    if stored is None:
        return
    # PRAGMA foreign_keys is ignored inside a transaction: switched off before it, so
    # dropping the old table neither cascades nor fails, and put back after it
    if conn.in_transaction:
        conn.commit()
    enforced = conn.execute('PRAGMA foreign_keys').fetchone()[0]
    conn.execute('PRAGMA foreign_keys = OFF')
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            if 'AUTOINCREMENT' not in stored[0].upper():
                _199._rebuild_sqlite(conn, TABLE, stored[0])
            emptied = _repair_sqlite(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.execute(f'PRAGMA foreign_keys = {"ON" if enforced else "OFF"}')
    if emptied is not None:
        _said(emptied)
    logger.info("[208] ACME CA account ids never reused (SQLite)")


# --- PostgreSQL ---------------------------------------------------------------

def _upgrade_pg(conn):
    """A sequence never goes back; it is only moved above the ids rows still name."""
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    if TABLE not in tables:
        return

    def rows(query):
        return conn.execute(text(query)).fetchall()

    def has_column(table, column):
        return table in tables and column in {c['name'] for c in inspector.get_columns(table)}

    found = rows(f"SELECT value FROM system_config WHERE key = '{SETTING}'") if 'system_config' in tables else []
    setting = found[0][0] if found else None
    sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {'t': TABLE}).scalar()
    if sequence:
        seed = _floor(rows, has_column, setting)
        current = conn.execute(text("SELECT pg_sequence_last_value(CAST(:s AS regclass))"),
                               {'s': sequence}).scalar() or 0
        if seed > current:
            conn.execute(text("SELECT setval(CAST(:s AS regclass), :n, true)"), {'s': sequence, 'n': seed})
    else:
        logger.warning("[208] %s.id owns no sequence, left as it is (PostgreSQL)", TABLE)
    # Only the value read: a node still serving may choose an account meanwhile
    if _dangling(rows, setting) and conn.execute(
            text("UPDATE system_config SET value = '' WHERE key = :k AND value = :v"),
            {'k': SETTING, 'v': setting}).rowcount:
        _said(setting)
    logger.info("[208] ACME CA account ids never reused (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: going back would hand deleted ids out again."""
    pass

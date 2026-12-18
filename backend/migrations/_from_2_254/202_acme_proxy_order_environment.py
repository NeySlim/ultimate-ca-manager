"""Upgrade step 202: an ACME proxy order stores the environment of its CA account (#507).

The proxy stored ``staging`` when its upstream URL contained the word, else ``production``; an
order now reads ``staging`` or ``production`` for the exact Let's Encrypt URLs and ``custom`` for
any other CA, as the client's orders do. Only proxy orders whose account still exists are read
(the key has no ON DELETE): the others stay as they are. The URLs are written here, not
imported, so the step stays what it was. Idempotent, dual-backend.
"""
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

LE_STAGING_URL = 'https://acme-staging-v02.api.letsencrypt.org/directory'
LE_PRODUCTION_URL = 'https://acme-v02.api.letsencrypt.org/directory'

ORDER_COLUMNS = {'id', 'environment', 'is_proxy_order', 'acme_client_account_id'}
ACCOUNT_COLUMNS = {'id', 'directory_url'}

# The inner join is the EXISTS guard: an order without an account, or whose account is gone, is not read
SELECT = ('SELECT o.id, o.environment, a.directory_url FROM acme_client_orders o '
          'JOIN acme_client_accounts a ON a.id = o.acme_client_account_id WHERE o.is_proxy_order')


def environment_of(directory_url):
    if directory_url == LE_STAGING_URL:
        return 'staging'
    if directory_url == LE_PRODUCTION_URL:
        return 'production'
    return 'custom'


def _changes(rows):
    return [(environment_of(url), row_id) for row_id, environment, url in rows
            if environment_of(url) != environment]


def _log(changes):
    if changes:
        logger.info(f"[202] {len(changes)} ACME proxy order(s) now carry the environment of their CA account")


def _upgrade_sqlite(conn):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def columns(table):
        return {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')} if table in tables else set()
    if not (ORDER_COLUMNS <= columns('acme_client_orders') and ACCOUNT_COLUMNS <= columns('acme_client_accounts')):
        return
    changes = _changes(conn.execute(SELECT).fetchall())
    conn.executemany('UPDATE acme_client_orders SET environment = ? WHERE id = ?', changes)
    conn.commit()
    _log(changes)


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())

    def columns(table):
        return {c['name'] for c in inspector.get_columns(table)} if table in tables else set()
    if not (ORDER_COLUMNS <= columns('acme_client_orders') and ACCOUNT_COLUMNS <= columns('acme_client_accounts')):
        return
    changes = _changes(conn.execute(text(SELECT)).fetchall())
    for environment, row_id in changes:
        conn.execute(text('UPDATE acme_client_orders SET environment = :e WHERE id = :i'),
                     {'e': environment, 'i': row_id})
    _log(changes)


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: the former value was a guess from the URL."""
    pass

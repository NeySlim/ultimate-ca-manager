"""Step 202 (#507): an ACME proxy order stores the environment of its CA account.

Let's Encrypt staging or production by exact URL, any other CA reads custom; an order whose
account is gone or unset, and every order of the client, stay as they are; a second run changes
nothing; on both backends.
"""
import importlib
import logging
import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from models.acme_client_account import AcmeClientAccount
from models.acme_models import AcmeClientOrder

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '202_acme_proxy_order_environment'
ORDERS, ACCOUNTS = AcmeClientOrder.__tablename__, AcmeClientAccount.__tablename__
LE_STAGING = 'https://acme-staging-v02.api.letsencrypt.org/directory'
LE_PRODUCTION = 'https://acme-v02.api.letsencrypt.org/directory'

# (id, directory_url)
ACCOUNT_ROWS = ((1, 'https://acme.zerossl.example/v2/DV90'), (2, 'https://ca.example/staging/directory'),
                (3, LE_STAGING), (4, LE_PRODUCTION))
# (id, environment, is_proxy_order, acme_client_account_id, expected environment)
ORDER_ROWS = (
    (1, 'production', True, 1, 'custom'),
    (2, 'staging', True, 2, 'custom'),
    (3, 'staging', True, 3, 'staging'),
    (4, 'production', True, 4, 'production'),
    (5, 'production', True, 99, 'production'),    # orphan: the account is gone
    (6, 'production', True, None, 'production'),  # no account
    (7, 'production', False, 1, 'production'),    # an order of the client
)


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_the_step_runs_right_after_201():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('201_read_cas_beside_write_cas') + 1


def test_the_step_writes_the_lets_encrypt_urls_of_the_model():
    assert (_step().LE_STAGING_URL, _step().LE_PRODUCTION_URL) == (
        AcmeClientAccount.LE_STAGING_URL, AcmeClientAccount.LE_PRODUCTION_URL)


def _run_twice(conn, caplog):
    """The log of each run: the first names the rewritten orders, the second nothing."""
    runs = []
    for _ in range(2):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=_step().__name__):
            _step().upgrade(conn)
        runs.append([r.getMessage() for r in caplog.records if r.getMessage().startswith('[202]')])
    assert runs[0] and not runs[1], runs
    return runs[0]


def _check(found):
    assert found == {row[0]: row[4] for row in ORDER_ROWS}


def test_sqlite_recomputes_proxy_orders_once(caplog):
    conn = sqlite3.connect(':memory:')
    conn.execute(f"CREATE TABLE {ACCOUNTS} (id INTEGER PRIMARY KEY, directory_url VARCHAR(500) NOT NULL)")
    conn.execute(f"CREATE TABLE {ORDERS} (id INTEGER PRIMARY KEY, environment VARCHAR(20) NOT NULL, "
                 f"is_proxy_order BOOLEAN, acme_client_account_id INTEGER REFERENCES {ACCOUNTS}(id))")
    conn.executemany(f"INSERT INTO {ACCOUNTS} VALUES (?, ?)", ACCOUNT_ROWS)
    conn.executemany(f"INSERT INTO {ORDERS} VALUES (?, ?, ?, ?)", [row[:4] for row in ORDER_ROWS])
    conn.commit()
    logged = _run_twice(conn, caplog)
    assert logged == ['[202] 2 ACME proxy order(s) now carry the environment of their CA account']
    _check(dict(conn.execute(f"SELECT id, environment FROM {ORDERS}").fetchall()))


def test_a_database_without_the_tables_is_left_alone():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.execute("SELECT name FROM sqlite_master").fetchall() == []


def test_orders_without_the_proxy_column_are_left_alone():
    conn = sqlite3.connect(':memory:')
    conn.execute(f"CREATE TABLE {ACCOUNTS} (id INTEGER PRIMARY KEY, directory_url VARCHAR(500))")
    conn.execute(f"CREATE TABLE {ORDERS} (id INTEGER PRIMARY KEY, environment VARCHAR(20), "
                 "acme_client_account_id INTEGER)")
    conn.execute(f"INSERT INTO {ACCOUNTS} VALUES (1, 'https://acme.zerossl.example/v2/DV90')")
    conn.execute(f"INSERT INTO {ORDERS} VALUES (1, 'production', 1)")
    conn.commit()
    _step().upgrade(conn)
    assert conn.execute(f"SELECT environment FROM {ORDERS}").fetchall() == [('production',)]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgres_recomputes_proxy_orders_once(caplog):
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_202_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            conn.execute(text(f"CREATE TABLE {ACCOUNTS} (id SERIAL PRIMARY KEY, "
                              "directory_url VARCHAR(500) NOT NULL)"))
            # No key: an orphan is what a database written without enforcement may hold
            conn.execute(text(f"CREATE TABLE {ORDERS} (id SERIAL PRIMARY KEY, environment VARCHAR(20) NOT NULL, "
                              "is_proxy_order BOOLEAN, acme_client_account_id INTEGER)"))
            for row_id, url in ACCOUNT_ROWS:
                conn.execute(text(f"INSERT INTO {ACCOUNTS} (id, directory_url) VALUES (:i, :u)"),
                             {'i': row_id, 'u': url})
            for row_id, environment, proxy, account, _expected in ORDER_ROWS:
                conn.execute(text(f"INSERT INTO {ORDERS} (id, environment, is_proxy_order, "
                                  "acme_client_account_id) VALUES (:i, :e, :p, :a)"),
                             {'i': row_id, 'e': environment, 'p': proxy, 'a': account})
            logged = _run_twice(conn, caplog)
            assert logged == ['[202] 2 ACME proxy order(s) now carry the environment of their CA account']
            _check(dict(conn.execute(text(f"SELECT id, environment FROM {ORDERS}")).fetchall()))
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()

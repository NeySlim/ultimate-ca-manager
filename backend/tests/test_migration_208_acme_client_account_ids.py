"""Step 208 (#524): the ACME proxy setting that names a deleted CA account is emptied, and the ids
of the ACME CA accounts are never handed out again.

The suite's session database forces AUTOINCREMENT on every table (conftest): the product's own
DDL is built here from the models, on databases of their own."""
import importlib
import os
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

from models import AcmeClientAccount, AcmeClientOrder, AuditLog, SystemConfig
from models.acme_dns_update import AcmeDnsUpdateKey, AcmeProxyDnsChallenge
from tests.test_migration_199_ssh_ids_never_reused import (
    _model_schema, _new_row, _pg_schema, _schema, _seq, _table_sql,
)

FIXTURES = Path(__file__).parent / 'fixtures'
PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '208_acme_client_account_ids'
TABLE = AcmeClientAccount.__tablename__
SETTING = 'acme.proxy.acme_account_id'
ID_LIMIT = 2 ** 30
MODELS = (AcmeClientAccount, AcmeClientOrder, AcmeDnsUpdateKey, AcmeProxyDnsChallenge, AuditLog, SystemConfig)


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _database(accounts=3, setting=None, **options):
    """The tables as 3.12 left them, *accounts* rows and the setting."""
    conn = _model_schema(*MODELS, **{'without_autoincrement': True, **options})
    for _ in range(accounts):
        _new_row(conn, TABLE, directory_url='https://ca.example/dir')
    if setting is not None:
        _new_row(conn, 'system_config', key=SETTING, value=setting)
    _new_row(conn, 'system_config', key='acme.proxy.upstream_url', value='https://ca.example/dir')
    conn.commit()
    return conn


def _setting(conn):
    row = conn.execute('SELECT value FROM system_config WHERE key = ?', (SETTING,)).fetchone()
    return row and row[0]


def _audit(conn, resource_id, resource_type='acme_client_account'):
    _new_row(conn, 'audit_logs', resource_type=resource_type, resource_id=str(resource_id))


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('207_key_recovery_expiry') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


# --- the setting ----------------------------------------------------------------

@pytest.mark.parametrize('value', ['9', '09', ' +9 ', '0', '-1', '99999999999999999999'])
def test_an_id_without_an_account_is_emptied_and_said(capsys, value):
    conn = _database(setting=value)
    _step().upgrade(conn)
    assert _setting(conn) == ''
    said = [line for line in capsys.readouterr().out.splitlines() if SETTING in line]
    assert len(said) == 1 and repr(value) in said[0] and 'emptied' in said[0]
    _step().upgrade(conn)
    assert _setting(conn) == '' and SETTING not in capsys.readouterr().out


@pytest.mark.parametrize('value', ['2', ' 02 ', '', 'not a number', None])
def test_a_setting_that_names_an_account_or_none_is_left_alone(capsys, value):
    conn = _database(setting=value)
    _step().upgrade(conn)
    assert _setting(conn) == value and SETTING not in capsys.readouterr().out
    assert conn.execute("SELECT value FROM system_config WHERE key = 'acme.proxy.upstream_url'").fetchone() == (
        'https://ca.example/dir',)


# --- the ids ----------------------------------------------------------------------

def test_the_table_before_the_step_handed_the_deleted_id_out_again():
    """What the report describes, on the table a 3.12 install built, upgraded or new."""
    conn = _database(accounts=2, setting='2')
    conn.execute(f'DELETE FROM {TABLE} WHERE id = 2')
    assert _new_row(conn, TABLE) == 2 == int(_setting(conn))


def test_the_id_the_setting_named_goes_to_no_account():
    conn = _database(accounts=2, setting='2')
    conn.execute(f'DELETE FROM {TABLE} WHERE id = 2')
    conn.commit()
    _step().upgrade(conn)
    assert _setting(conn) == '' and _new_row(conn, TABLE) == 3


def test_an_upgraded_table_is_the_fresh_one_and_keeps_its_rows_and_links():
    fresh, upgraded = _database(without_autoincrement=False), _database()
    assert 'AUTOINCREMENT' in _table_sql(fresh, TABLE).upper()
    assert 'AUTOINCREMENT' not in _table_sql(upgraded, TABLE).upper()
    upgraded.execute(f"UPDATE {TABLE} SET account_key = 'ENC:key-2', proxy_slug = 'two' WHERE id = 2")
    order = _new_row(upgraded, 'acme_client_orders', acme_client_account_id=2)
    key = _new_row(upgraded, 'acme_dns_update_keys', acme_client_account_id=2)
    upgraded.commit()
    upgraded.execute('PRAGMA foreign_keys = ON')    # dropping the old table must not cascade
    rows = upgraded.execute(f'SELECT * FROM {TABLE} ORDER BY id').fetchall()
    _step().upgrade(upgraded)
    _step().upgrade(upgraded)
    assert 'AUTOINCREMENT' in _table_sql(upgraded, TABLE).upper()
    assert _schema(upgraded, TABLE) == _schema(fresh, TABLE)
    assert upgraded.execute(f'SELECT * FROM {TABLE} ORDER BY id').fetchall() == rows
    assert upgraded.execute('SELECT id, acme_client_account_id FROM acme_client_orders').fetchall() == [(order, 2)]
    assert upgraded.execute('SELECT id, acme_client_account_id FROM acme_dns_update_keys').fetchall() == [(key, 2)]
    assert upgraded.execute('PRAGMA foreign_keys').fetchone() == (1,)
    assert upgraded.execute('PRAGMA foreign_key_check').fetchall() == []


def test_the_counter_starts_above_every_id_still_named():
    """Each source of the floor above the ones before; an id beyond the limit is not one."""
    conn = _database()
    sources = [
        (lambda: None, 3),
        (lambda: _audit(conn, 40), 40),
        (lambda: _audit(conn, 900, 'acme_account'), 40),
        (lambda: _audit(conn, ID_LIMIT + 1), 40),
        (lambda: _new_row(conn, 'acme_client_orders', acme_client_account_id=41), 41),
        (lambda: _new_row(conn, 'acme_dns_update_keys', acme_client_account_id=42), 42),
        (lambda: _new_row(conn, 'acme_proxy_dns_challenges', acme_client_account_id=43), 43),
        (lambda: _new_row(conn, 'system_config', key=SETTING, value='44'), 44),
    ]
    for position, (source, expected) in enumerate(sources):
        source()
        conn.commit()
        _step().upgrade(conn)
        assert (position, _seq(conn, TABLE)) == (position, expected)
    assert _new_row(conn, TABLE) == 45


def test_a_failure_halfway_changes_nothing_and_a_rerun_completes(monkeypatch):
    conn = _database(setting='9')
    before = _table_sql(conn, TABLE)

    def cut(*_args):
        raise RuntimeError('interrupted')

    monkeypatch.setattr(_step(), '_dangling', cut)
    with pytest.raises(RuntimeError, match='interrupted'):
        _step().upgrade(conn)
    assert (_table_sql(conn, TABLE), _setting(conn)) == (before, '9')
    monkeypatch.undo()
    _step().upgrade(conn)
    assert _setting(conn) == '' and 'AUTOINCREMENT' in _table_sql(conn, TABLE).upper()


def test_a_2254_install_upgraded_by_the_runner_is_repaired(tmp_path):
    import migration_runner
    path = tmp_path / 'ucm2254.db'
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_v2254_sqlite.sql').read_text())
    _new_row(conn, TABLE)
    gone = _new_row(conn, TABLE)
    conn.execute(f'DELETE FROM {TABLE} WHERE id = ?', (gone,))
    _new_row(conn, 'system_config', key=SETTING, value=str(gone))
    conn.commit()
    conn.close()
    assert migration_runner._run_pending_sqlite(['300_upgrade_from_2_254'], False, db_path=str(path))
    conn = sqlite3.connect(path)
    assert _setting(conn) == '' and _new_row(conn, TABLE) == gone + 1
    conn.close()


# --- PostgreSQL ---------------------------------------------------------------------

@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgresql_empties_the_setting_and_moves_the_sequence(capsys):
    with _pg_schema(f"migtest_208_{os.getenv('PYTEST_XDIST_WORKER', 'main')}") as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                _step().upgrade(conn)    # no table yet: nothing to do
                conn.execute(text(f'CREATE TABLE {TABLE} (id SERIAL PRIMARY KEY, label TEXT)'))
                conn.execute(text('CREATE TABLE system_config (id SERIAL PRIMARY KEY, key TEXT UNIQUE, value TEXT)'))
                conn.execute(text('CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, resource_type TEXT, resource_id TEXT)'))

                def account():
                    return conn.execute(text(f"INSERT INTO {TABLE} (label) VALUES ('a') RETURNING id")).scalar()

                def setting(value=None):
                    if value is not None:
                        conn.execute(text('INSERT INTO system_config (key, value) VALUES (:k, :v) '
                                          'ON CONFLICT (key) DO UPDATE SET value = :v'), {'k': SETTING, 'v': value})
                    return conn.execute(text('SELECT value FROM system_config WHERE key = :k'), {'k': SETTING}).scalar()

                account(), account()
                setting('2')
                _step().upgrade(conn)
                assert setting() == '2' and SETTING not in capsys.readouterr().out
                for dangling in ('9', ' +09 ', '99999999999999999999'):
                    setting(dangling)
                    _step().upgrade(conn)
                    _step().upgrade(conn)
                    said = [line for line in capsys.readouterr().out.splitlines() if SETTING in line]
                    assert setting() == '' and len(said) == 1
                assert account() == 10
                conn.execute(text("INSERT INTO audit_logs (resource_type, resource_id) "
                                  "VALUES ('acme_client_account', '30'), ('acme_account', '900')"))
                _step().upgrade(conn)
                assert account() == 31
        finally:
            engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgresql_keeps_the_account_chosen_while_the_step_runs(capsys):
    """A node still serving stores a choice between the step's read and its write: the choice stays."""
    with _pg_schema(f"migtest_208c_{os.getenv('PYTEST_XDIST_WORKER', 'main')}") as url:
        engine = create_engine(url)
        chosen = []

        def choose(_conn, _cursor, statement, *_args):
            if statement.startswith('UPDATE system_config') and not chosen:
                chosen.append(True)
                with engine.begin() as other:
                    other.execute(text("UPDATE system_config SET value = '1' WHERE key = :k"), {'k': SETTING})

        try:
            with engine.begin() as conn:
                conn.execute(text(f'CREATE TABLE {TABLE} (id SERIAL PRIMARY KEY, label TEXT)'))
                conn.execute(text('CREATE TABLE system_config (id SERIAL PRIMARY KEY, key TEXT UNIQUE, value TEXT)'))
                conn.execute(text(f"INSERT INTO {TABLE} (label) VALUES ('a')"))
                conn.execute(text("INSERT INTO system_config (key, value) VALUES (:k, '9')"), {'k': SETTING})
            event.listen(engine, 'before_cursor_execute', choose)
            with engine.begin() as conn:
                _step().upgrade(conn)
            event.remove(engine, 'before_cursor_execute', choose)
            with engine.connect() as conn:
                assert chosen and conn.execute(text('SELECT value FROM system_config')).scalar() == '1'
            assert SETTING not in capsys.readouterr().out
        finally:
            engine.dispose()

"""Step 217: an approval request keeps the names of its account and policy, and neither its id nor the one
of a policy is handed out again.

The suite's session database forces AUTOINCREMENT on every table (conftest): the product's own
DDL is built here from the models, on databases of their own."""
import importlib
import os
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from models import AuditLog, User
from models.policy import ApprovalRequest, CertificatePolicy
from tests.test_migration_199_ssh_ids_never_reused import _model_schema, _new_row, _pg_schema, _schema, _table_sql

FIXTURES = Path(__file__).parent / 'fixtures'
PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '217_approval_evidence'
MODELS = (User, CertificatePolicy, ApprovalRequest, AuditLog)
REQUESTS, POLICIES, USERS = (m.__tablename__ for m in (ApprovalRequest, CertificatePolicy, User))


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _before():
    """The tables as 3.13 left them."""
    conn = _model_schema(*MODELS, without_autoincrement=True)
    for table, column in ((REQUESTS, 'requester_username'), (REQUESTS, 'policy_name'),
                          (USERS, 'approvals_void_before')):
        conn.execute(f'ALTER TABLE {table} DROP COLUMN {column}')
    return conn


def _request(conn, **values):
    return _new_row(conn, REQUESTS, request_type='certificate', **values)


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('215_ca_previous_certificate_issuer') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_the_table_before_the_step_handed_a_deleted_id_out_again():
    conn = _before()
    _request(conn)
    last = _request(conn)
    conn.execute(f'DELETE FROM {REQUESTS} WHERE id = ?', (last,))
    assert _request(conn) == last


def test_the_names_are_those_still_known_and_the_rows_stay():
    conn = _before()
    user = _new_row(conn, USERS, username='alice')
    policy = _new_row(conn, POLICIES, name='Servers')
    whole = _request(conn, requester_id=user, policy_id=policy, status='approved', approvals='[{"user_id": 1}]')
    orphan = _request(conn, requester_id=99, policy_id=None, status='rejected')
    conn.commit()
    conn.execute('PRAGMA foreign_keys = ON')
    _step().upgrade(conn)
    # A name kept is the one of the day: a later run never reads it again
    conn.execute(f"UPDATE {USERS} SET username = 'bob'")
    conn.commit()
    _step().upgrade(conn)
    rows = conn.execute(f'SELECT id, requester_username, policy_name, status, approvals FROM {REQUESTS} '
                        'ORDER BY id').fetchall()
    assert rows == [(whole, 'alice', 'Servers', 'approved', '[{"user_id": 1}]'), (orphan, None, None, 'rejected', None)]
    assert conn.execute('PRAGMA foreign_keys').fetchone() == (1,)


def test_an_upgraded_table_has_the_columns_and_indexes_of_a_fresh_one():
    fresh, upgraded = _model_schema(*MODELS), _before()
    _step().upgrade(upgraded)
    for table in (REQUESTS, POLICIES):
        now, new = _schema(upgraded, table), _schema(fresh, table)
        assert 'AUTOINCREMENT' in _table_sql(upgraded, table).upper()
        assert sorted(c[0] for c in now['columns']) == sorted(c[0] for c in new['columns'])
        assert now['index_sql'] == new['index_sql'] and sorted(now['foreign_keys']) == sorted(new['foreign_keys'])


@pytest.mark.parametrize('table, audit_type', [(REQUESTS, 'approval'), (POLICIES, 'policy')])
def test_the_counter_starts_above_every_id_still_named(table, audit_type):
    conn = _before()
    _new_row(conn, 'audit_logs', resource_type=audit_type, resource_id='40')
    _new_row(conn, 'audit_logs', resource_type='user', resource_id='900')
    _new_row(conn, 'audit_logs', resource_type=audit_type, resource_id=str(2 ** 30 + 1))
    conn.commit()
    _step().upgrade(conn)
    assert _new_row(conn, table) == 41


def test_a_policy_id_a_request_names_goes_to_no_policy():
    conn = _before()
    _request(conn, policy_id=12)
    conn.commit()
    _step().upgrade(conn)
    assert _new_row(conn, POLICIES) == 13


def test_a_failure_halfway_changes_nothing_and_a_rerun_completes(monkeypatch):
    conn = _before()
    before = _table_sql(conn, REQUESTS)

    def cut(*_args):
        raise RuntimeError('interrupted')
    monkeypatch.setattr(_step(), '_floor', cut)
    with pytest.raises(RuntimeError, match='interrupted'):
        _step().upgrade(conn)
    assert _table_sql(conn, REQUESTS) == before
    monkeypatch.undo()
    _step().upgrade(conn)
    assert 'policy_name' in _table_sql(conn, REQUESTS)


def test_a_2254_install_upgraded_by_the_runner_keeps_its_requests(tmp_path):
    import migration_runner
    path = tmp_path / 'ucm2254.db'
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_v2254_sqlite.sql').read_text())
    user = _new_row(conn, USERS, username='alice')
    policy = _new_row(conn, POLICIES, name='Servers')
    kept = _request(conn, requester_id=user, policy_id=policy, status='approved')
    conn.commit()
    conn.close()
    assert migration_runner._run_pending_sqlite(['300_upgrade_from_2_254'], False, db_path=str(path))
    conn = sqlite3.connect(path)
    assert conn.execute(f'SELECT id, requester_username, policy_name FROM {REQUESTS}').fetchall() == [
        (kept, 'alice', 'Servers')]
    conn.execute(f'DELETE FROM {REQUESTS}')
    assert _request(conn) == kept + 1
    conn.close()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='UCM_TEST_PG_URL or UCM_TEST_APP_PG_URL not set')
def test_postgresql_fills_the_names_and_moves_the_sequences():
    with _pg_schema(f"migtest_217_{os.getenv('PYTEST_XDIST_WORKER', 'main')}") as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                _step().upgrade(conn)    # no table yet: nothing to do
                for statement in (
                        f'CREATE TABLE {USERS} (id SERIAL PRIMARY KEY, username TEXT)',
                        f'CREATE TABLE {POLICIES} (id SERIAL PRIMARY KEY, name TEXT)',
                        f'CREATE TABLE {REQUESTS} (id SERIAL PRIMARY KEY, requester_id INTEGER, policy_id INTEGER)',
                        'CREATE TABLE audit_logs (id SERIAL PRIMARY KEY, resource_type TEXT, resource_id TEXT)',
                        f"INSERT INTO {USERS} (username) VALUES ('alice')",
                        f"INSERT INTO {POLICIES} (name) VALUES ('Servers')",
                        f'INSERT INTO {REQUESTS} (requester_id, policy_id) VALUES (1, 1), (1, NULL)',
                        "INSERT INTO audit_logs (resource_type, resource_id) VALUES ('approval', '30'), ('policy', '20')"):
                    conn.execute(text(statement))
                _step().upgrade(conn)
                _step().upgrade(conn)
                assert conn.execute(text(f'SELECT requester_username, policy_name FROM {REQUESTS} ORDER BY id')
                                    ).fetchall() == [('alice', 'Servers'), ('alice', None)]
                assert conn.execute(text(f'SELECT approvals_void_before FROM {USERS}')).scalar() is None
                assert conn.execute(text(f'INSERT INTO {REQUESTS} DEFAULT VALUES RETURNING id')).scalar() == 31
                assert conn.execute(text(f"INSERT INTO {POLICIES} (name) VALUES ('b') RETURNING id")).scalar() == 21
        finally:
            engine.dispose()

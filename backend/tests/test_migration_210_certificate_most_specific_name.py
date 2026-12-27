"""Step 210: subject_cn of a stored certificate whose subject has several CNs becomes the most specific one.
Only those rows change; the work queue then recognizes the newer certificate of the same subject."""
import importlib
import os
import sqlite3
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, text

from utils.datetime_utils import utc_now

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
STEP = '210_certificate_most_specific_name'
TABLE = 'CREATE TABLE certificates (id INTEGER PRIMARY KEY, subject TEXT, subject_cn VARCHAR(255))'

# (subject as rfc4514_string() stores it, subject_cn before, after)
ROWS = [
    ('CN=Alice,CN=Users,DC=example', 'Users', 'Alice'),
    ('CN=Alice,CN=Users,DC=example', 'Alice', 'Alice'),
    ('CN=c.test,CN=b.test,CN=a.test', 'a.test', 'c.test'),
    ('O=Org,CN=Bob,CN=Users', 'Users', 'Bob'),           # the CN is not the first RDN
    ('CN=Doe\\, John,CN=Users,DC=example', 'Users', 'Doe, John'),
    ('CN=Doe\\, John,CN=Doe', 'Doe', 'Doe, John'),
    ('CN=Alice+CN=Users,O=Org', 'Users', 'Alice'),
    ('CN=100%_x,CN=Users', 'Users', '100%_x'),
    ('CN=Alice,CN=Users', 'A name given', 'A name given'),
    ('CN=Alice,CN=Users', None, None),
    ('CN=Alice,CN=Users', '', ''),
    ('CN=,CN=Users', 'Users', 'Users'),                  # an empty CN names nothing
    ('CN=single.test,O=CN=Org', 'single.test', 'single.test'),
    ('CN=single.test,O=x', 'other', 'other'),
    (None, 'request', 'request'),
]


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('209_webhook_payload_template') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


@pytest.mark.parametrize('batch', [500, 2])
def test_sqlite_renames_those_rows_only(monkeypatch, batch):
    monkeypatch.setattr(_step(), '_WRONG', _step()._WRONG.replace('LIMIT 500', f'LIMIT {batch}'))
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)  # no table yet: created whole from the models
    conn.execute(TABLE)
    conn.executemany('INSERT INTO certificates (subject, subject_cn) VALUES (?, ?)', [r[:2] for r in ROWS])
    conn.commit()
    writes = []
    conn.set_trace_callback(lambda sql: writes.append(sql) if sql.startswith('UPDATE') else None)
    for _ in range(2):
        _step().upgrade(conn)
        got = [r[0] for r in conn.execute('SELECT subject_cn FROM certificates ORDER BY id')]
        assert got == [r[2] for r in ROWS]
    assert len(writes) == sum(before != after for _s, before, after in ROWS)


def test_the_rows_already_right_are_not_read_out(monkeypatch):
    """A directory's certificates all have several CNs: a large base leaves SQL with the wrong ones only."""
    seen = []
    names = _step()._names
    monkeypatch.setattr(_step(), '_names', lambda rows: seen.extend(rows) or names(rows))
    conn = sqlite3.connect(':memory:')
    conn.execute(TABLE)
    conn.executemany('INSERT INTO certificates (subject, subject_cn) VALUES (?, ?)',
                     [(f'CN=User {n},CN=Users', f'User {n}') for n in range(50)] + [ROWS[0][:2]])
    _step().upgrade(conn)
    assert [r[0] for r in seen] == [51]


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres_renames_those_rows_only():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_210_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _step().upgrade(conn)
            conn.execute(text(TABLE.replace('INTEGER PRIMARY KEY', 'SERIAL PRIMARY KEY')))
            for subject, before, _after in ROWS:
                conn.execute(text('INSERT INTO certificates (subject, subject_cn) VALUES (:s, :n)'),
                             {'s': subject, 'n': before})
            for _ in range(2):
                _step().upgrade(conn)
                got = conn.execute(text('SELECT subject_cn FROM certificates ORDER BY id')).fetchall()
                assert [r[0] for r in got] == [r[2] for r in ROWS]
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()


def test_the_queue_recognizes_the_newer_certificate_of_a_renamed_row(app):
    """An old row under the first CN, a new one under the last: replaced, once the step has run."""
    from models import Certificate, db
    from services.dashboard_aggregates import _superseded
    subject = f'CN=Alice {uuid.uuid4().hex[:8]},CN=Users,DC=example'
    name = subject[3:].split(',')[0]
    with app.app_context():
        common = dict(descr='step 210', subject=subject, crt=None, revoked=False)
        old = Certificate(refid=str(uuid.uuid4()), subject_cn='Users', valid_to=utc_now() + timedelta(days=5), **common)
        new = Certificate(refid=str(uuid.uuid4()), subject_cn=name, valid_to=utc_now() + timedelta(days=400), **common)
        from models import CA
        ca = CA(refid=str(uuid.uuid4()), descr='step 210', crt='')
        db.session.add(ca)
        db.session.flush()
        old.caref = new.caref = ca.refid
        db.session.add_all([old, new])
        db.session.commit()
        db.session.query(Certificate).filter(Certificate.id == new.id).update({Certificate.crt: 'held'})
        db.session.commit()
        replaced = lambda: Certificate.query.filter(Certificate.id == old.id, _superseded(utc_now())).count()  # noqa: E731
        try:
            assert replaced() == 0
            connection = db.session.connection()
            _step().upgrade(connection if db.engine.dialect.name == 'postgresql'
                            else connection.connection.driver_connection)
            db.session.commit()
            assert replaced() == 1
        finally:
            for row in (old, new, ca):
                db.session.delete(row)
            db.session.commit()

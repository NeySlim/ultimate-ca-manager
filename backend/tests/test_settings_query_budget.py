"""The settings and report-schedule readers load their keys in one query, not one per key."""
import json
import threading
from contextlib import contextmanager

import pytest
from sqlalchemy import event

from models import db


def _count(app, fn):
    """Statements fn() runs on this thread: a thread left by another test is not its cost."""
    statements, mine = [], threading.get_ident()

    def spy(conn, cursor, statement, *a):
        if threading.get_ident() == mine:
            statements.append(statement)

    engine = db.engine
    event.listen(engine, 'before_cursor_execute', spy)
    try:
        with app.test_request_context('/'):
            result = fn()
    finally:
        event.remove(engine, 'before_cursor_execute', spy)
    return result, statements


def test_general_settings_read_in_few_queries(app):
    view = app.view_functions['settings_v2.get_general_settings'].__wrapped__
    with app.app_context():
        response, statements = _count(app, view)
    assert len(statements) <= 2, f'{len(statements)} queries'


_LEFTOVERS = (('max_login_attempts', '3'), ('session_timeout', '99'))


@contextmanager
def _seeded_leftovers(app):
    # seeds the keys that are missing and deletes exactly those on exit
    from models import SystemConfig
    with app.app_context():
        inserted = []
        for k, v in _LEFTOVERS:
            if not SystemConfig.query.filter_by(key=k).first():
                db.session.add(SystemConfig(key=k, value=v))
                inserted.append(k)
        db.session.commit()
    try:
        yield
    finally:
        with app.app_context():
            SystemConfig.query.filter(SystemConfig.key.in_(inserted)).delete(synchronize_session=False)
            db.session.commit()


@pytest.fixture
def leftover_settings(app):
    with _seeded_leftovers(app):
        yield


def test_seeded_leftovers_leave_no_row_behind(app):
    # a session_timeout row left in the shared database logs out every later client
    from models import SystemConfig
    keys = [k for k, _ in _LEFTOVERS]
    with app.app_context():
        saved = {r.key: r.value for r in SystemConfig.query.filter(SystemConfig.key.in_(keys))}
        SystemConfig.query.filter(SystemConfig.key.in_(keys)).delete(synchronize_session=False)
        db.session.commit()
    try:
        with _seeded_leftovers(app):
            pass
        with app.app_context():
            assert SystemConfig.query.filter(SystemConfig.key.in_(keys)).count() == 0
    finally:
        with app.app_context():
            SystemConfig.query.filter(SystemConfig.key.in_(keys)).delete(synchronize_session=False)
            for k, v in saved.items():
                db.session.add(SystemConfig(key=k, value=v))
            db.session.commit()


def test_general_settings_values_are_unchanged_by_the_batch(app, auth_client, leftover_settings):
    # stored values come back through the batched read, even over rows another test left
    from models import SystemConfig
    keys = ('max_login_attempts', 'session_timeout')
    with app.app_context():
        saved = {r.key: r.value for r in SystemConfig.query.filter(SystemConfig.key.in_(keys))}
        for k, v in (('max_login_attempts', '9'), ('session_timeout', '1234')):
            row = SystemConfig.query.filter_by(key=k).first()
            if row:
                row.value = v
            else:
                db.session.add(SystemConfig(key=k, value=v))
        db.session.commit()
    try:
        data = auth_client.get('/api/v2/settings/general').get_json()['data']
        assert data['max_login_attempts'] == 9 and data['session_timeout'] == 1234
    finally:
        with app.app_context():
            for k in keys:
                row = SystemConfig.query.filter_by(key=k).first()
                if k in saved:
                    row.value = saved[k]
                elif row:
                    db.session.delete(row)
            db.session.commit()


def test_report_schedule_reads_in_one_query(app):
    view = app.view_functions['reports_pro.get_schedule_settings'].__wrapped__
    with app.app_context():
        response, statements = _count(app, view)
    assert len(statements) <= 1, f'{len(statements)} queries'
    response = response[0] if isinstance(response, tuple) else response
    body = json.loads(response.get_data())
    assert 'pdf_executive' in body['data'] and 'expiring_certificates' in body['data']


def test_a_statement_of_another_thread_is_not_counted(app):
    from sqlalchemy import text

    def other_thread():
        with app.app_context():
            db.session.execute(text('SELECT 1'))
            db.session.remove()

    def call():
        worker = threading.Thread(target=other_thread)
        worker.start()
        worker.join()

    with app.app_context():
        _, statements = _count(app, call)
    assert statements == []


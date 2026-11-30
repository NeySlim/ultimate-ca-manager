"""Statement listeners of the measuring tests see their own thread only: a thread left by another
test (request in flight, scheduler, websocket) is not the cost of the call they measure."""
import threading

from sqlalchemy import event, text

from models import SystemConfig, db
from tests.db_write_probe import watching_writes
from tests.own_thread import on_this_thread


def _in_thread(app, work):
    errors = []

    def run():
        try:
            with app.app_context():
                work()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            with app.app_context():
                db.session.remove()
    thread = threading.Thread(target=run)
    thread.start()
    thread.join(10)
    assert not thread.is_alive() and errors == [], errors


def test_a_statement_of_another_thread_is_not_counted(app):
    seen = []
    with app.app_context():
        engine = db.engine
        spy = on_this_thread(lambda conn, cursor, statement, *a: seen.append(statement))
        event.listen(engine, 'before_cursor_execute', spy)
        try:
            _in_thread(app, lambda: db.session.execute(text("SELECT 'foreign thread'")))
            db.session.execute(text("SELECT 'measuring thread'"))
        finally:
            event.remove(engine, 'before_cursor_execute', spy)
        db.session.rollback()
    assert [s for s in seen if 'thread' in s] == ["SELECT 'measuring thread'"], seen


def test_a_pending_write_of_another_thread_is_not_ours(app):
    written, release = threading.Event(), threading.Event()
    errors = []

    def foreign():
        try:
            with app.app_context():
                db.session.execute(text("UPDATE system_config SET value = value WHERE key = 'own-thread-none'"))
                written.set()
                release.wait(10)
                db.session.rollback()
                db.session.remove()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
            written.set()
    with app.app_context(), watching_writes() as pending_writes:
        thread = threading.Thread(target=foreign)
        thread.start()
        try:
            assert written.wait(10)
            assert pending_writes() == []
        finally:
            release.set()
            thread.join(10)
    assert errors == [], errors


def test_the_end_of_another_threads_transaction_keeps_our_pending_write(app):
    with app.app_context(), watching_writes() as pending_writes:
        db.session.add(SystemConfig(key='own-thread-pending', value='x'))
        db.session.flush()

        def foreign():
            db.session.execute(text('SELECT 1'))
            db.session.rollback()
        try:
            _in_thread(app, foreign)
            assert [s for s in pending_writes() if s.lstrip().upper().startswith('INSERT')], pending_writes()
        finally:
            db.session.rollback()

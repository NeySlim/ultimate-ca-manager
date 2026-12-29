"""The scheduled session purge follows the configured store."""
import os
import struct
import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from models import db
from services.session_cleanup_task import SessionCleanupTask


def _flask_sessions_table():
    """Flask-Session 0.8's table shape, built apart from migration 138 (a no-op on SQLite)."""
    from sqlalchemy import Column, DateTime, Integer, LargeBinary, MetaData, String, Table
    return Table('flask_sessions', MetaData(),
                 Column('id', Integer, primary_key=True),
                 Column('session_id', String(255), unique=True),
                 Column('data', LargeBinary), Column('expiry', DateTime))


@pytest.fixture
def sql_store(app, monkeypatch):
    """The test database with the Flask-Session table, the SQL store selected."""
    monkeypatch.setitem(app.config, 'SESSION_TYPE', 'sqlalchemy')
    monkeypatch.setitem(app.config, 'SESSION_SQLALCHEMY_TABLE', 'flask_sessions')
    with app.app_context():
        _flask_sessions_table().create(db.engine, checkfirst=True)
        db.session.execute(text('DELETE FROM flask_sessions'))
        db.session.commit()
    yield
    with app.app_context():
        db.session.rollback()
        db.session.execute(text('DROP TABLE IF EXISTS flask_sessions'))
        db.session.commit()


def test_sql_store_drops_only_expired_rows(app, sql_store):
    now = datetime.utcnow()
    with app.app_context():
        for sid, delta in (('old', -timedelta(hours=1)), ('older', -timedelta(days=3)),
                           ('live', timedelta(hours=1))):
            db.session.execute(text("INSERT INTO flask_sessions (session_id, data, expiry) "
                                    "VALUES (:s, :d, :e)"), {'s': sid, 'd': b'x', 'e': now + delta})
        db.session.commit()

        SessionCleanupTask.execute()

        left = db.session.execute(text('SELECT session_id FROM flask_sessions')).scalars().all()
    assert left == ['live']


def test_filesystem_store_still_drops_old_files(app, tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, 'SESSION_TYPE', 'filesystem')
    monkeypatch.setitem(app.config, 'SESSION_FILE_DIR', str(tmp_path))
    stale, fresh = tmp_path / 'stale', tmp_path / 'fresh'
    stale.write_bytes(b'x')
    fresh.write_bytes(b'x')
    old = time.time() - 30 * 86400
    os.utime(stale, (old, old))

    with app.app_context():
        SessionCleanupTask.execute()

    assert not stale.exists() and fresh.exists()


def test_filesystem_store_drops_a_recent_file_past_its_own_expiry(app, tmp_path, monkeypatch):
    """A session is stored for 24 h and a move's pointer for 5 min, however long a session may last."""
    from cachelib.file import FileSystemCache
    monkeypatch.setitem(app.config, 'SESSION_TYPE', 'filesystem')
    monkeypatch.setitem(app.config, 'SESSION_FILE_DIR', str(tmp_path))
    monkeypatch.setattr('services.settings_registry.effective', lambda key: 30 * 86400)
    cache = FileSystemCache(str(tmp_path), threshold=0)
    cache.set('over', {'user_id': 1}, 86400)
    cache.set('live', {'user_id': 1}, 86400)
    cache.set('kept', {'user_id': 1}, 0)
    over = tmp_path / os.path.basename(cache._get_filename('over'))
    over.write_bytes(struct.pack('I', int(time.time()) - 60) + over.read_bytes()[4:])
    being_written = tmp_path / 'tmpabc.__wz_cache'
    being_written.write_bytes(struct.pack('I', 1))

    with app.app_context():
        SessionCleanupTask.execute()

    assert not over.exists()
    assert cache.has('live') and cache.has('kept') and being_written.exists()


def test_redis_store_is_left_to_redis(app, tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, 'SESSION_TYPE', 'redis')
    monkeypatch.setitem(app.config, 'SESSION_FILE_DIR', str(tmp_path))
    stale = tmp_path / 'stale'
    stale.write_bytes(b'x')
    old = time.time() - 30 * 86400
    os.utime(stale, (old, old))

    with app.app_context():
        SessionCleanupTask.execute()

    assert stale.exists()


def test_sql_store_logs_only_when_rows_were_removed(app, sql_store, caplog):
    import logging
    with app.app_context(), caplog.at_level(logging.INFO, logger='services.session_cleanup_task'):
        SessionCleanupTask.execute()
    assert not [r for r in caplog.records if 'Session cleanup' in r.getMessage()]

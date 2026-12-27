"""One decision per request: it is taken on the row as stored now, locked until the commit."""
import functools
import sqlite3

from sqlalchemy import update
from sqlalchemy.exc import OperationalError

BUSY_PROBLEM = 'urn:ucm:problem:database-busy'
BUSY_RETRY_AFTER_SECONDS = 5


def is_locked(error) -> bool:
    """SQLite held by another writer beyond the wait of the connection."""
    error = getattr(error, 'orig', error)
    return (isinstance(error, sqlite3.OperationalError)
            and (getattr(error, 'sqlite_errorcode', 0) & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED))


def busy_answers_503(route):
    """A decision that could not take the row is to be tried again (503), never an internal error."""
    @functools.wraps(route)
    def answered(*args, **kwargs):
        from models import db
        from utils.response import error_response
        try:
            return route(*args, **kwargs)
        except OperationalError as e:
            db.session.rollback()
            if not is_locked(e):
                raise
            response, status = error_response('The database is busy with another write: retry shortly.', 503,
                                              problem_type=BUSY_PROBLEM)
            response.headers['Retry-After'] = str(BUSY_RETRY_AFTER_SECONDS)
            return response, status
    return answered


def lock_pending(model, request_id):
    """The *model* row *request_id* read again, or None. While its status is 'pending' the write
    holds it until the commit on both engines (SELECT ... FOR UPDATE locks nothing on SQLite), so a
    concurrent decision waits, then reads this one."""
    from models import db
    db.session.execute(
        update(model).where(model.id == request_id, model.status == 'pending')
        .values(status='pending').execution_options(synchronize_session=False))
    return db.session.query(model).populate_existing().filter(model.id == request_id).first()

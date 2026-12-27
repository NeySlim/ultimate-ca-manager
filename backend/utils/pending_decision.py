"""One decision per request: it is taken on the row as stored now, locked until the commit."""
from sqlalchemy import update


def lock_pending(model, request_id):
    """The *model* row *request_id* read again, or None. While its status is 'pending' the write
    holds it until the commit on both engines (SELECT ... FOR UPDATE locks nothing on SQLite), so a
    concurrent decision waits, then reads this one."""
    from models import db
    db.session.execute(
        update(model).where(model.id == request_id, model.status == 'pending')
        .values(status='pending').execution_options(synchronize_session=False))
    return db.session.query(model).populate_existing().filter(model.id == request_id).first()

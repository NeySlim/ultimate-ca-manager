"""A CA given a parent locks the parent's row until its commit (#490): a deletion of the parent's
tree, which holds that row locked, is waited for, and a parent this transaction read but another
deleted meanwhile refuses the CA. A parent never read here (a restore naming one it writes later)
is not looked for."""
from sqlalchemy import inspect, select, update


class ParentGone(Exception):
    """The parent a CA names was deleted before the CA could be written under it."""


PARENTS_READ = 'ca_parents_read'
# What a route answers, 409, when ParentGone refuses the CA it writes
PARENT_GONE = 'The parent CA was deleted meanwhile'


def note_parent_read(refid) -> None:
    """A parent a lookup of this session found (no object kept): a flush naming it must find it again."""
    from models import db
    if refid:
        db.session.info.setdefault(PARENTS_READ, set()).add(refid)


def _new_parents(session) -> set:
    from models.ca import CA
    parents = set()
    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, CA) and obj.caref:
            if obj in session.new or inspect(obj).attrs.caref.history.has_changes():
                parents.add(obj.caref)
    return parents


def lock_parents_on_flush(session, flush_context) -> None:
    """After a flush that gave a CA a parent: the parent row locked (FOR UPDATE on PostgreSQL, the
    write lock SQLite already holds), or ParentGone when a parent this session read is gone."""
    from flask import has_app_context
    from models import db
    from models.ca import CA
    if not has_app_context() or session is not db.session():
        return
    parents = _new_parents(session)
    if not parents:
        return
    table = CA.__table__
    connection = session.connection()
    sqlite = connection.dialect.name == 'sqlite'
    # The refids already loaded, read without a refresh (a row deleted meanwhile would raise)
    read = {inspect(obj).dict.get('refid') for obj in session.identity_map.values() if isinstance(obj, CA)}
    read |= session.info.get(PARENTS_READ, set())
    for refid in sorted(parents):
        if sqlite:
            connection.execute(update(table).where(table.c.refid == refid).values(id=table.c.id))
        locked = connection.execute(select(table.c.id).where(table.c.refid == refid).with_for_update()).first()
        if locked is None and refid in read:
            raise ParentGone(f'The parent CA {refid} was deleted meanwhile')


def listen() -> None:
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    if not event.contains(Session, 'after_flush', lock_parents_on_flush):
        event.listen(Session, 'after_flush', lock_parents_on_flush)

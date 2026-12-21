"""At least one active administrator, always.

Every change that could leave none (demotion, deactivation, deletion, SSO role sync) takes
:func:`lock_admin_set` first and decides on the account and the count read under it.
"""
from sqlalchemy import text

from models import User, db

LAST_ACTIVE_ADMIN = 'last_active_admin'
# PostgreSQL advisory lock id ('ucmadmn'); held to the commit, it covers every node in HA mode
_ADMIN_SET_LOCK = 0x75636D61646D6E


def is_last_active_admin(user):
    """True iff this user is the only remaining active admin."""
    if not user or user.role != 'admin' or not user.active:
        return False
    # No autoflush: a pending change (an e-mail) is written at the caller's commit, where its conflict is handled
    with db.session.no_autoflush:
        others = User.query.filter(
            User.id != user.id,
            User.role == 'admin',
            User.active.is_(True),
        ).count()
    return others == 0


def lock_admin_set():
    """Serialise, until the commit, the changes that could leave no active administrator.
    A lock on the whole set, never a row lock (each writer would count the other), and taken
    before any row lock (:func:`auth.twofa_enforcement.lock_user`): the two never wait in reverse."""
    session = db.session
    # No autoflush: a pending change of the account would take its row lock first
    with session.no_autoflush:
        if session.get_bind().dialect.name == 'postgresql':
            session.execute(text('SELECT pg_advisory_xact_lock(:k)'), {'k': _ADMIN_SET_LOCK})
        else:
            # SQLite: a first write holds the database write lock until the commit
            session.execute(text(f'UPDATE {User.__tablename__} SET role = role WHERE 1 = 0'))


def locked_user(user_id):
    """The account read afresh under :func:`lock_admin_set`, or None."""
    lock_admin_set()
    return db.session.query(User).filter_by(id=user_id).populate_existing().one_or_none()


def reread_under_lock(user):
    """``user`` with its role and active flag read again under :func:`lock_admin_set`; other
    pending changes of it are kept."""
    lock_admin_set()
    with db.session.no_autoflush:
        db.session.refresh(user, attribute_names=['role', 'active'])
    return user

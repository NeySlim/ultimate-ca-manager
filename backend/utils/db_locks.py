"""PostgreSQL's lock errors, and background work that gives way. Imports no model: the models use it."""
from sqlalchemy import text


def sqlstate(exc):
    """PostgreSQL's code for ``exc``, or None."""
    orig = getattr(exc, 'orig', None)
    return getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None)


def is_deadlock(exc) -> bool:
    """Whether ``exc`` is PostgreSQL's deadlock_detected (40P01)."""
    return sqlstate(exc) == '40P01'


def is_lock_timeout(exc) -> bool:
    """Whether ``exc`` is PostgreSQL's lock_not_available (55P03): lock_timeout elapsed."""
    return sqlstate(exc) == '55P03'


def give_way(connection) -> None:
    """For background work that is tried again: until its transaction ends it drops a lock wait at once
    (is_lock_timeout), before PostgreSQL looks for a deadlock and ends the other transaction for it."""
    if connection.dialect.name == 'postgresql':
        connection.execute(text("SET LOCAL lock_timeout = '20ms'"))

"""The count of certificates a CA issued, kept in ``certificate_authorities.serial``.

Signed serials are random (RFC 5280 §4.1.2.2); this counter only counts. It is
incremented by one UPDATE in the database, so concurrent workers never lose a count.
"""
from contextvars import ContextVar

from sqlalchemy import func, select, update
from sqlalchemy.orm.attributes import set_committed_value


class IssuerGone(LookupError):
    """The CA counting an issuance was deleted by another transaction (its row is gone)."""


def _refuse_withdrawn(ca) -> None:
    """Judge the locked issuer again as stored now, its parents included: one taken offline or revoked
    while the certificate was being signed stores nothing. Raises IssuerWithdrawn."""
    from models import CA, db
    from models.ca import clear_request_caches
    from services.ca.ca_signing import CAOfflineError, CASigningMixin, IssuerWithdrawn
    for row in list(db.session.identity_map.values()):
        if isinstance(row, CA) and row is not ca and not db.session.is_modified(row):
            db.session.expire(row, ['offline', 'revoked'])
    db.session.refresh(ca, ['offline', 'offline_reason', 'revoked', 'enforce_unique_subject'])
    clear_request_caches()
    try:
        CASigningMixin._check_ca_offline(ca)
    except CAOfflineError as e:
        raise IssuerWithdrawn(str(e)) from e


def next_ca_serial(ca) -> int:
    """Count one more issuance under *ca* in the current transaction; return the new count.
    The CA is locked, then judged again: IssuerWithdrawn when it can no longer sign."""
    from models import CA, db
    from services.cert.unique_subject import lock_issuer_records
    table = CA.__table__
    # The row lock (PostgreSQL) is held until the commit
    bump = (update(table).where(table.c.id == ca.id)
            .values(serial=func.coalesce(table.c.serial, 0) + 1))
    # SQLAlchemy 2.1 autoflushes before a Core statement too: the pending certificate
    # is flushed by its caller, where a refused row is handled
    with db.session.no_autoflush:
        # A twin record's lowest one is locked before this row (unique subject); a caller
        # counting under several CAs locks them all first, in id order (lock_issuers)
        enforced = db.session.execute(
            select(table.c.enforce_unique_subject).where(table.c.id == ca.id)).first()
        if enforced is not None:  # read now: the option may have been turned on during the signature
            set_committed_value(ca, 'enforce_unique_subject', enforced[0])
        lock_issuer_records(ca)
        if not db.session.get_bind().dialect.update_returning:
            # SQLite before 3.35: no RETURNING; the UPDATE holds the write lock until the commit
            db.session.execute(bump)
            count = db.session.execute(
                select(table.c.serial).where(table.c.id == ca.id)).scalar_one_or_none()
        else:
            count = db.session.execute(bump.returning(table.c.serial)).scalar_one_or_none()
    if count is None:
        # Said to whoever asked for the issuance: no internal identifier
        raise IssuerGone('The issuing CA was deleted meanwhile')
    with db.session.no_autoflush:
        _refuse_withdrawn(ca)
    set_committed_value(ca, 'serial', count)
    return count


INDEX = 'uix_certificates_ca_serial'
# PostgreSQL names the index, SQLite the columns
_COLLISION_MARKERS = (INDEX, 'certificates.caref, certificates.serial_number')


def is_serial_collision(exc) -> bool:
    """True when *exc* is the unique (caref, serial_number) index refusing a row."""
    from sqlalchemy.exc import IntegrityError
    return isinstance(exc, IntegrityError) and any(m in str(exc.orig) for m in _COLLISION_MARKERS)


def rollback_unless_serial_collision(exc):
    """Roll the session back, except on a serial collision: retry_on_serial_collision
    then undoes its attempt only, keeping what the caller flushed before."""
    from models import db
    if not is_serial_collision(exc):
        db.session.rollback()


# True while an attempt runs that retry_on_serial_collision signs again on a collision
_RETRY_FOLLOWS: ContextVar[bool] = ContextVar('serial_collision_retry_follows', default=False)


def log_commit_failure(log, message: str, exc) -> None:
    """Log a failed issuance commit with its trace, except a collision the decorator
    signs again (its own warning is then the only line) and an RFC 9763 refusal (the caller reports it)."""
    if is_serial_collision(exc) and _RETRY_FOLLOWS.get():
        return
    from services.cert.related_pair import RelatedCertificateRefused
    if isinstance(exc, RelatedCertificateRefused):  # an expected refusal, answered 400
        return
    log.error(f"{message}: {exc}", exc_info=True)


def _attempt_savepoint():
    """The savepoint of one attempt; None on SQLite while the transaction has written nothing.
    There a savepoint would open the transaction and freeze what it reads: a write another process
    commits during the signature would then refuse the certificate (SQLITE_BUSY_SNAPSHOT)."""
    from models import db
    db.session.flush()  # the caller's pending rows belong to its transaction, not to the attempt
    if db.session.get_bind().dialect.name == 'sqlite' \
            and not db.session.connection().connection.driver_connection.in_transaction:
        return None
    return db.session.begin_nested()


def retry_on_serial_collision(issue):
    """Sign once more with a fresh random serial when the first one is already
    taken under the CA. A collision undoes that attempt only, never what the caller
    wrote before in its transaction; a second collision is raised."""
    import functools
    import logging

    @functools.wraps(issue)
    def issue_with_retry(*args, **kwargs):
        from models import db
        for attempt in (1, 2):
            savepoint = _attempt_savepoint()
            token = _RETRY_FOLLOWS.set(attempt == 1)
            try:
                return issue(*args, **kwargs)
            except Exception as exc:
                if not is_serial_collision(exc):
                    raise
                # A savepoint already released by the attempt's commit has nothing to undo
                if savepoint is None:
                    db.session.rollback()  # the caller had written nothing
                elif db.session().get_nested_transaction() is savepoint:
                    savepoint.rollback()
                if attempt == 2:
                    raise
                logging.getLogger(__name__).warning(
                    'Random serial already issued by this CA; signing again with a new one')
            finally:
                _RETRY_FOLLOWS.reset(token)
    return issue_with_retry

"""A certificate or a CA that enters UCM shows at once on the endpoints the discovery saw serve it (#531).

Told after the commit, on a connection of its own: nothing the discovery does, fails at or waits for reaches
the transaction that stores the certificate. What could not be told, the next scan writes.
"""
import base64
import hashlib
import logging
import time

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from sqlalchemy import bindparam, event, inspect, select
from sqlalchemy.orm import Session, object_session
from sqlalchemy.pool import QueuePool

from models.ca import CA
from models.certificate import Certificate
from models.discovered_certificate import DiscoveredCertificate
from utils.db_locks import give_way, is_deadlock, is_lock_timeout
from utils.sqlite_wait import is_locked, wait_at_most

logger = logging.getLogger(__name__)

# All a request may wait here for the endpoints another writer holds, its certificate stored already
TELL_SECONDS = 1.0
TOLD_AT_ONCE = 200
_STORED, _COMMITTED = 'discovery_stored', 'discovery_stored_committed'


def certificate_digest(crt):
    """The SHA-256 a scan records for the certificate stored in ``crt`` (base64 of PEM): the first one,
    its chain may follow. None when it cannot be read."""
    try:
        first = x509.load_pem_x509_certificate(base64.b64decode(crt))
    except Exception:  # noqa: BLE001 - whatever the column holds, it is no certificate a scan can meet
        return None
    return hashlib.sha256(first.public_bytes(serialization.Encoding.DER)).hexdigest().upper()


@event.listens_for(Certificate, 'after_insert')
@event.listens_for(CA, 'after_insert')
def _stored(_mapper, _connection, record):
    if record.crt:
        object_session(record).info.setdefault(_STORED, set()).add((type(record), record.id))


@event.listens_for(Certificate, 'after_update')
@event.listens_for(CA, 'after_update')
def _replaced(mapper, connection, record):
    if inspect(record).attrs.crt.history.has_changes():
        _stored(mapper, connection, record)


@event.listens_for(Session, 'after_commit')
def _committed(session):
    # The outermost commit only, never a RELEASE SAVEPOINT
    if not session.in_nested_transaction():
        stored = session.info.pop(_STORED, None)
        if stored:
            session.info[_COMMITTED] = stored


@event.listens_for(Session, 'after_transaction_end')
def _ended(session, transaction):
    if transaction.parent is not None:
        return
    session.info.pop(_STORED, None)  # rolled back, or closed without a commit
    stored = session.info.pop(_COMMITTED, None)
    if stored:
        try:
            _tell(session.get_bind(inspect(DiscoveredCertificate)).engine, stored)
        except Exception as e:  # noqa: BLE001 - the certificate is stored: the next scan makes up for it
            logger.warning('Discovery not told of a certificate stored: %s', e)


def _pool_is_full(pool):
    """Whether a connection would have to be waited for, DB_POOL_TIMEOUT seconds."""
    limit = pool._max_overflow if isinstance(pool, QueuePool) else -1  # -1: no limit
    return limit >= 0 and pool.checkedout() >= pool.size() + limit


def _tell(engine, stored):
    deadline = time.monotonic() + TELL_SECONDS
    for model in (Certificate, CA):
        ids = sorted(number for kind, number in stored if kind is model)
        for start in range(0, len(ids), TOLD_AT_ONCE):
            while True:
                if _pool_is_full(engine.pool):
                    raise RuntimeError('every database connection is in use')
                try:
                    with wait_at_most(max(deadline - time.monotonic(), 0)), engine.begin() as connection:
                        give_way(connection)
                        _mark(connection, model, ids[start:start + TOLD_AT_ONCE])
                    break
                except Exception as e:
                    if not (is_locked(e) or is_deadlock(e) or is_lock_timeout(e)) or time.monotonic() >= deadline:
                        raise
                time.sleep(0.05)


def _mark(connection, model, ids):
    # Read again: a savepoint rolled back meanwhile took its certificates with it
    table, seen = model.__table__, DiscoveredCertificate.__table__
    held = {certificate_digest(crt): number for number, crt in connection.execute(
        select(table.c.id, table.c.crt).where(table.c.id.in_(ids), table.c.crt.isnot(None)))}
    held.pop(None, None)
    waiting = connection.execute(
        select(seen.c.id, seen.c.fingerprint_sha256)
        .where(seen.c.fingerprint_sha256.in_(list(held)), seen.c.status == 'unmanaged')
        .order_by(seen.c.id).with_for_update()).all()
    if waiting:
        connection.execute(
            seen.update().where(seen.c.id == bindparam('row')).values(
                status='managed', ucm_certificate_id=bindparam('holder')),
            [{'row': row, 'holder': held[digest] if model is Certificate else None} for row, digest in waiting])

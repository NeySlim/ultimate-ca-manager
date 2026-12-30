"""A PIN the module refused is not shown to it again: most tokens lock, or erase themselves, after a few.

What is kept says only that it was refused: a PIN is short, and any digest of it could be searched
offline. It ends when the login itself changes, seen as the provider row is written, or with an
administrator's test. The `system_config` row waits for the end of the caller's transaction, which may
hold SQLite's write lock; until then a file next to the database tells every process.

Requests share one thread (gevent): one that let the others run while it holds that lock would see them block
the thread on it. It waits for its turn shortly and without yielding, then is told to try again; it never
logs in without its turn, and nobody waits for that lock here.
"""
import logging
import os
import threading
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from pathlib import Path

from sqlalchemy import delete, event, insert, inspect, select, text, update
from sqlalchemy.orm import Session, object_session

from config.settings import Config
from models import SystemConfig, db
from models.hsm import PIN_REFUSED_PREFIX, HsmProvider
from services.hsm.base_provider import HsmCredentialsRefused, HsmSuspended, HsmTryAgain
from utils.datetime_utils import utc_now
from utils.pkcs11_config import normalize_pkcs11_config, user_pin_of
from utils.process_lock import LockBusyError, process_lock

logger = logging.getLogger(__name__)

# Seconds a login waits for another one on the same provider
LOGIN_LOCK_TIMEOUT = 15
# The same while holding SQLite's write lock: well under the 5 s another process waits for that lock
WRITER_LOCK_TIMEOUT = 2
SUSPENDED = ('The module refused the PIN or credentials. UCM does not try again until they are changed '
             'or an administrator tests the connection, which makes one attempt.')

_PROVIDERS, _SETTINGS = HsmProvider.__table__, SystemConfig.__table__
_PENDING = 'ucm_hsm_refusals'
_LIFTED = 'ucm_hsm_lifted_refusals'
_WAITED = 'ucm_hsm_waited_in_vain'
# (provider id, thread of the system) of the turns taken in this process
_turns = Counter()
# Provider id -> (since, type, config) of a refusal met here that its row does not say yet
_unsaved = {}


def _marker(provider_id) -> Path:
    return Path(Config.DATA_DIR) / f'.ucm_hsm_refused_{provider_id}'


def _row(provider_id):
    return _SETTINGS.c.key == f'{PIN_REFUSED_PREFIX}{provider_id}'


def same_login(kind, config, other_kind, other_config) -> bool:
    """Whether two stored configurations show the same PIN to the same token."""
    def login(kind, config):
        fields = normalize_pkcs11_config(HsmProvider(config=config).get_config())
        shown = [fields.get(name) for name in ('module_path', 'token_label', 'slot_index')] + [user_pin_of(fields)]
        return [kind] + [None if value in (None, '') else str(value) for value in shown]
    return login(kind, config) == login(other_kind, other_config)


def _on_disk(provider_id):
    try:
        return _marker(provider_id).read_text() or 'unknown'
    except FileNotFoundError:
        return None


def _noted(provider_id, session):
    """The refusal its row may not say yet, unless the transaction of *session* lifted it."""
    lifted = [since for _, number, since in session.info.get(_LIFTED, ()) if number == provider_id]
    # The memory of the process for a data directory that took no file
    for noted in (_on_disk(provider_id), _unsaved.get(provider_id, (None,))[0]):
        if noted and noted not in lifted:
            return noted
    return None


def _holds_write_lock() -> bool:
    """Whether the transaction of the caller has written to SQLite, which has one writer at a time."""
    session = db.session()
    return (db.engine.dialect.name == 'sqlite' and session.in_transaction()
            and session.connection().connection.driver_connection.in_transaction)


def _wait_for_turn(provider_id) -> dict:
    """How long the caller may wait for its turn, and whether other requests run meanwhile."""
    if not _holds_write_lock():
        return {'timeout': LOGIN_LOCK_TIMEOUT}
    # A turn taken on this very thread is another request's, which cannot end it while this one waits.
    # A session that has waited in vain does not stop the process again: a bulk action is one session.
    in_vain = _turns[provider_id, threading.get_native_id()] or db.session().info.get(_WAITED)
    return {'timeout': 0 if in_vain else min(WRITER_LOCK_TIMEOUT, LOGIN_LOCK_TIMEOUT), 'yielding': False}


def refused_since(provider_id):
    """When the module refused the PIN of this provider, or None."""
    # The file first: it goes once the row is in
    noted = _noted(provider_id, db.session())
    if noted:
        return noted
    with db.session.no_autoflush:
        return db.session.execute(select(_SETTINGS.c.value).where(_row(provider_id))).scalar()


def lift(provider_id, session=None, connection=None) -> bool:
    """Forget the refusal once the transaction of the caller is committed; whether there was one."""
    session = session or db.session()
    connection = connection or session
    # A refusal being written holds this row: it ends first, and is deleted too
    connection.execute(select(_PROVIDERS.c.id).where(_PROVIDERS.c.id == provider_id).with_for_update())
    lifted = bool(connection.execute(delete(_SETTINGS).where(_row(provider_id))).rowcount)
    while noted := _noted(provider_id, session):  # by its file, then by this process
        session.info.setdefault(_LIFTED, []).append(
            (session.get_nested_transaction() or session.get_transaction(), provider_id, noted))
        lifted = True
    return lifted


@contextmanager
def _turn_taken(provider_id):
    turn = provider_id, threading.get_native_id()
    _turns[turn] += 1
    db.session().info.pop(_WAITED, None)
    try:
        yield
    finally:
        _turns[turn] -= 1


@contextmanager
def login_turn(provider_id, name, kind, config, retry_of=None):
    """The one login to the provider at a time, in every process: a refusal is known before the next one.

    *retry_of*: the refusal an administrator saw and chose to try again; a later one still stops them.
    """
    try:
        with process_lock(Path(Config.DATA_DIR) / f'.ucm_hsm_login_{provider_id}.lock',
                          **_wait_for_turn(provider_id),
                          purpose='logging in to an HSM', subject='HSM login'), _turn_taken(provider_id):
            if provider_id in _unsaved and not _holds_write_lock():
                _write_row(db.engine, provider_id, _unsaved[provider_id][0])
            since = refused_since(provider_id)
            if since and since != retry_of:
                raise HsmSuspended(f"HSM '{name}' is suspended. {SUSPENDED}")
            with db.session.no_autoflush:
                stored = db.session.execute(select(_PROVIDERS.c.type, _PROVIDERS.c.config)
                                            .where(_PROVIDERS.c.id == provider_id)).one_or_none()
            if stored and not same_login(*stored, kind, config):
                raise HsmTryAgain(f"The configuration of HSM '{name}' has just changed: try again")
            try:
                yield
            except HsmCredentialsRefused as e:
                logger.error("HSM provider %s suspended: %s", name, e)
                _suspend(provider_id, kind, config)
                raise HsmCredentialsRefused(f"HSM '{name}' refused its PIN. {SUSPENDED}") from e
    except LockBusyError as e:
        db.session().info[_WAITED] = True
        raise HsmTryAgain(f"HSM '{name}' is busy with another login: try again in a moment") from e


def _suspend(provider_id, kind, config):
    since = utc_now().isoformat()
    _unsaved[provider_id] = (since, kind, config)
    told = True
    try:
        with open(os.open(_marker(provider_id), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as out:
            out.write(since)
            out.flush()
            os.fsync(out.fileno())
    except OSError as e:
        logger.error("HSM provider %s: its refused PIN could not be noted on disk: %s", provider_id, e)
        told = False
    write = partial(_write_row, db.engine, provider_id, since)
    session = db.session()
    # Without the file, the row alone tells the other processes: at once when it can be written
    if session.in_transaction() and (told or _holds_write_lock()):
        session.info.setdefault(_PENDING, []).append(write)
    else:
        write()


def _write_row(engine, provider_id, since):
    """Write the row of the refusal met at *since*, unless that was done, or the refusal lifted, meanwhile."""
    refusal = _unsaved.get(provider_id)
    if refusal is None or refusal[0] != since:
        return
    try:
        with engine.connect() as connection, _not_waiting(connection), connection.begin():
            _store(connection, provider_id, refusal[1], refusal[2], since)
    except Exception as e:  # the file, or the memory, stands in: the next caller writes it
        logger.error("HSM provider %s: its suspension could not be written: %s", provider_id, e)
        return
    _forget(provider_id, since)


def _forget(provider_id, since):
    """Drop what stood in for the row of the refusal met at *since*, not of a later one."""
    if _unsaved.get(provider_id, (None,))[0] == since:
        del _unsaved[provider_id]
    if _on_disk(provider_id) == since:
        _marker(provider_id).unlink(missing_ok=True)


@contextmanager
def _not_waiting(connection):
    """SQLite's write lock is not waited for: that wait stops every request of the process, its holder too."""
    if connection.dialect.name != 'sqlite':
        yield
        return
    driver = connection.connection.driver_connection
    usual = driver.execute('PRAGMA busy_timeout').fetchone()[0]
    driver.execute('PRAGMA busy_timeout = 0')
    try:
        yield
    finally:
        driver.execute(f'PRAGMA busy_timeout = {usual}')


def _store(connection, provider_id, kind, config, since):
    if connection.dialect.name == 'sqlite':
        # The write lock before the provider is read: no test comes in between
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    if connection.dialect.name == 'postgresql':
        # Whoever holds the row may be another request of this very process
        connection.execute(text("SET LOCAL lock_timeout = '3s'"))
    stored = connection.execute(select(
        _PROVIDERS.c.type, _PROVIDERS.c.config, _PROVIDERS.c.status, _PROVIDERS.c.last_tested_at)
        .where(_PROVIDERS.c.id == provider_id).with_for_update()).one_or_none()
    if stored is None or not same_login(*stored[:2], kind, config):
        return  # another PIN was saved meanwhile: that one was not refused
    if stored.status == 'connected' and stored.last_tested_at and stored.last_tested_at > datetime.fromisoformat(since):
        return  # the module took it since, in the test of an administrator, whatever process made it
    connection.execute(delete(_SETTINGS).where(_row(provider_id)))
    connection.execute(insert(_SETTINGS).values(
        key=f'{PIN_REFUSED_PREFIX}{provider_id}', value=since, encrypted=False,
        description='When the HSM provider of this number refused its PIN'))
    # updated_at is named so its onupdate does not date a refusal as an edit
    connection.execute(update(_PROVIDERS).where(_PROVIDERS.c.id == provider_id).values(
        status='error', error_message=SUSPENDED, updated_at=_PROVIDERS.c.updated_at))


@event.listens_for(Session, 'after_transaction_end')
def _write_pending(session, transaction):
    if transaction.parent is None:
        session.info.pop(_LIFTED, None)
        for write in session.info.pop(_PENDING, ()):
            write()


@event.listens_for(Session, 'after_commit')
def _forget_lifted(session):
    if not session.in_nested_transaction():  # a savepoint released may still be undone
        for _, provider_id, since in session.info.pop(_LIFTED, ()):
            _forget(provider_id, since)


@event.listens_for(Session, 'after_soft_rollback')
def _keep_what_was_undone(session, undone):
    def within(transaction):
        while transaction is not None and transaction is not undone:
            transaction = transaction.parent
        return transaction is not None
    if session.info.get(_LIFTED):
        session.info[_LIFTED] = [lifted for lifted in session.info[_LIFTED] if not within(lifted[0])]


@event.listens_for(HsmProvider, 'before_update')
def _login_changed(_mapper, connection, provider):
    state = inspect(provider).attrs
    if not (state.config.history.has_changes() or state.type.history.has_changes()):
        return
    before = connection.execute(select(_PROVIDERS.c.type, _PROVIDERS.c.config)
                                .where(_PROVIDERS.c.id == provider.id)).one_or_none()
    if before and not same_login(*before, provider.type, provider.config) and lift(
            provider.id, object_session(provider), connection):
        provider.status, provider.error_message = 'unknown', None


@event.listens_for(HsmProvider, 'after_insert')
@event.listens_for(HsmProvider, 'after_delete')
def _another_provider(_mapper, connection, provider):
    # SQLite gives the number of a deleted row again
    lift(provider.id, object_session(provider), connection)

"""A PIN the module refused is not shown to it again: most tokens lock, or erase themselves, after a few.

What is kept says only that it was refused: a PIN is short, and any digest of it could be searched
offline. It ends when the login itself changes, seen as the provider row is written, or with an
administrator's test. The `system_config` row waits for the end of the caller's transaction, which may
hold SQLite's write lock; until then a file next to the database tells every process.
"""
import logging
import os
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from sqlalchemy import delete, event, insert, inspect, select, text, update
from sqlalchemy.orm import Session

from config.settings import Config
from models import SystemConfig, db
from models.hsm import PIN_REFUSED_PREFIX, HsmProvider
from services.hsm.base_provider import HsmConnectionError, HsmCredentialsRefused, HsmSuspended
from utils.datetime_utils import utc_now
from utils.pkcs11_config import normalize_pkcs11_config, user_pin_of
from utils.process_lock import LockBusyError, process_lock

logger = logging.getLogger(__name__)

# Seconds a login waits for another one on the same provider
LOGIN_LOCK_TIMEOUT = 15
SUSPENDED = ('The module refused the PIN or credentials. UCM does not try again until they are changed '
             'or an administrator tests the connection, which makes one attempt.')

_PROVIDERS, _SETTINGS = HsmProvider.__table__, SystemConfig.__table__
_PENDING = 'ucm_hsm_refusals'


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


def _noted(provider_id):
    try:
        return _marker(provider_id).read_text() or 'unknown'
    except FileNotFoundError:
        return None


def refused_since(provider_id):
    """When the module refused the PIN of this provider, or None."""
    # The file first: it goes once the row is in
    noted = _noted(provider_id)
    if noted:
        return noted
    with db.session.no_autoflush:
        return db.session.execute(select(_SETTINGS.c.value).where(_row(provider_id))).scalar()


def lift(provider_id, connection=None) -> bool:
    """Forget the refusal, with the transaction of the caller; whether there was one."""
    noted = _noted(provider_id)
    _marker(provider_id).unlink(missing_ok=True)
    return bool((connection or db.session).execute(delete(_SETTINGS).where(_row(provider_id))).rowcount or noted)


@contextmanager
def login_turn(provider_id, name, kind, config, retry_of=None):
    """The one login to the provider at a time, in every process: a refusal is known before the next one.

    *retry_of*: the refusal an administrator saw and chose to try again; a later one still stops them.
    """
    try:
        with process_lock(Path(Config.DATA_DIR) / f'.ucm_hsm_login_{provider_id}.lock',
                          timeout=LOGIN_LOCK_TIMEOUT, purpose='logging in to an HSM', subject='HSM login'):
            since = refused_since(provider_id)
            if since and since != retry_of:
                raise HsmSuspended(f"HSM '{name}' is suspended. {SUSPENDED}")
            with db.session.no_autoflush:
                stored = db.session.execute(select(_PROVIDERS.c.type, _PROVIDERS.c.config)
                                            .where(_PROVIDERS.c.id == provider_id)).one_or_none()
            if stored and not same_login(*stored, kind, config):
                raise HsmConnectionError(f"The configuration of HSM '{name}' has just changed: try again")
            try:
                yield
            except HsmCredentialsRefused as e:
                logger.error("HSM provider %s suspended: %s", name, e)
                _suspend(provider_id, kind, config)
                raise HsmCredentialsRefused(f"HSM '{name}' refused its PIN. {SUSPENDED}") from e
    except LockBusyError as e:
        raise HsmConnectionError(f"HSM '{name}' is busy with another login") from e


def _suspend(provider_id, kind, config):
    since = utc_now().isoformat()
    try:
        with open(os.open(_marker(provider_id), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as out:
            out.write(since)
            out.flush()
            os.fsync(out.fileno())
    except OSError as e:
        logger.error("HSM provider %s: its refused PIN could not be noted on disk: %s", provider_id, e)
    record = partial(_record, db.engine, provider_id, kind, config, since)
    session = db.session()
    if session.in_transaction():
        session.info.setdefault(_PENDING, []).append(record)
    else:
        record()


def _record(engine, provider_id, kind, config, since):
    try:
        with engine.begin() as connection:
            _store(connection, provider_id, kind, config, since)
    except Exception as e:  # the file stands in
        logger.error("HSM provider %s: its suspension could not be written: %s", provider_id, e)
        return
    if _noted(provider_id) == since:
        _marker(provider_id).unlink(missing_ok=True)


def _store(connection, provider_id, kind, config, since):
    if connection.dialect.name == 'postgresql':
        # Whoever holds the row may be another request of this very process
        connection.execute(text("SET LOCAL lock_timeout = '3s'"))
    stored = connection.execute(select(_PROVIDERS.c.type, _PROVIDERS.c.config)
                                .where(_PROVIDERS.c.id == provider_id).with_for_update()).one_or_none()
    if stored is None or not same_login(*stored, kind, config):
        return  # another PIN was saved meanwhile: that one was not refused
    connection.execute(delete(_SETTINGS).where(_row(provider_id)))
    connection.execute(insert(_SETTINGS).values(
        key=f'{PIN_REFUSED_PREFIX}{provider_id}', value=since, encrypted=False,
        description='When the HSM provider of this number refused its PIN'))
    # updated_at is named so its onupdate does not date a refusal as an edit
    connection.execute(update(_PROVIDERS).where(_PROVIDERS.c.id == provider_id).values(
        status='error', error_message=SUSPENDED, updated_at=_PROVIDERS.c.updated_at))


@event.listens_for(Session, 'after_transaction_end')
def _record_pending(session, transaction):
    if transaction.parent is None:
        for record in session.info.pop(_PENDING, ()):
            record()


@event.listens_for(HsmProvider, 'before_update')
def _login_changed(_mapper, connection, provider):
    state = inspect(provider).attrs
    if not (state.config.history.has_changes() or state.type.history.has_changes()):
        return
    before = connection.execute(select(_PROVIDERS.c.type, _PROVIDERS.c.config)
                                .where(_PROVIDERS.c.id == provider.id)).one_or_none()
    if before and not same_login(*before, provider.type, provider.config) and lift(provider.id, connection):
        provider.status, provider.error_message = 'unknown', None


@event.listens_for(HsmProvider, 'after_insert')
@event.listens_for(HsmProvider, 'after_delete')
def _another_provider(_mapper, connection, provider):
    # SQLite gives the number of a deleted row again
    lift(provider.id, connection)

"""Every use of an HSM provider goes through ``run``: no login after a refusal, no database connection
kept while the module is waited for, and each outage written on the provider.

A token locks, or erases itself, after a few wrong PINs: its logins follow each other, everywhere. A
remote service counts none, and only its first login is waited for. The first refusal suspends the
provider for every process and node until the credentials change or an administrator retries. The row
says so; as the caller's own transaction may hold the SQLite write lock, it is written once that ends,
and a file next to the database holds the refusal from the instant it happens.
"""
import hashlib
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import cached_property
from pathlib import Path

from flask import current_app, g, has_request_context
from sqlalchemy import event, or_, select, text, update
from sqlalchemy.orm import Session

from config.settings import Config
from models import db
from models.hsm import CREDENTIALS_REFUSED, HsmProvider
from services.hsm import module_lane
from services.hsm.base_provider import (
    LONG_CALL, HsmBusy, HsmConnectionError, HsmCredentialsRefused, HsmError, HsmSuspended, HsmTimeout)
from utils.datetime_utils import utc_now
from utils.db_transaction import release_connection
from utils.ha import ha_enabled
from utils.process_lock import LockBusyError, process_lock

logger = logging.getLogger(__name__)

_TABLE = HsmProvider.__table__
_PENDING = 'ucm_hsm_records'
# First key of the advisory lock one login takes across nodes: the ASCII of 'UCMH'; the second is the provider's id
_CLUSTER_LOCK = 0x55434D48
# By then the transaction of the caller that met the refusal has ended, and written the row or never will
_ROW_LATE = timedelta(minutes=2)
SUSPENDED = ('The module refused the PIN or credentials. UCM does not try again until they are changed '
             'or an administrator retries.')
_VERDICTS = {e.cause: e for e in (HsmConnectionError, HsmCredentialsRefused, HsmTimeout, HsmBusy)}


def _marker(provider_id) -> Path:
    return Path(Config.DATA_DIR) / f'.ucm_hsm_refused_{provider_id}'


class _Use:
    """What one use of a provider needs of its row, read before anything waits."""

    def __init__(self, provider):
        self.app = current_app._get_current_object()
        self.id, self.name, self.config = provider.id, provider.name, provider.config or ''
        self.cause = self.since = self.status = self.accepted = None
        self.released = False  # whether the caller's session keeps no database connection

    @property
    def marker(self) -> Path:
        return _marker(self.id)

    @cached_property
    def digest(self) -> str:
        # Of the stored text, secrets encrypted: another configuration is another provider
        return hashlib.sha256(self.config.encode()).hexdigest()

    def read(self, connection=None):
        """The state on record now, whatever this session had loaded."""
        query = select(_TABLE.c.failure_cause, _TABLE.c.failing_since, _TABLE.c.status,
                       _TABLE.c.accepted_config).where(_TABLE.c.id == self.id)
        if connection is None and self.released:
            with db.engine.connect() as brief:
                row = brief.execute(query).one_or_none()
        else:
            with db.session.no_autoflush:
                row = (connection or db.session).execute(query).one_or_none()
        self.cause, self.since, self.status, self.accepted = row or (None,) * 4

    def marked(self):
        """When this configuration was refused, by the file, or None."""
        try:
            digest, since = self.marker.read_text().split()
            return datetime.fromisoformat(since) if digest == self.digest else None
        except (OSError, ValueError):
            return None

    def mark(self, since):
        partial = self.marker.with_suffix(f'.{os.getpid()}.tmp')
        try:
            descriptor = os.open(partial, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, 'w') as out:
                out.write(f'{self.digest} {since.isoformat()}')
                out.flush()
                os.fsync(out.fileno())
            os.replace(partial, self.marker)
        except OSError as e:
            logger.error("HSM provider %s: its refused PIN could not be noted on disk: %s", self.id, e)

    def suspended_since(self):
        return self.marked() or (self.since if self.cause == CREDENTIALS_REFUSED else None)

    # -- what gets written on the provider

    def suspend(self, connection, retry_of):
        """The refusal just met, on record once: no further attempt by any process of this node, and with
        *connection* of any node. On disk before anything is asked of the database, which may not answer."""
        if self.marked() not in (None, retry_of):
            return
        since = utc_now()
        self.mark(since)
        try:
            self.read(connection)
        except Exception as e:
            logger.error("HSM provider %s: its state could not be read as it refused its PIN: %s", self.id, e)
        if self.cause == CREDENTIALS_REFUSED and self.since != retry_of:
            if connection is not None:
                self.marker.unlink(missing_ok=True)  # another node met it first, and shares it by the row
            return
        self._record_suspension(since, connection)
        logger.error("HSM provider %s refused its PIN or credentials: suspended", self.name)

    def _record_suspension(self, since, connection=None):
        values = {'status': 'error', 'error_message': SUSPENDED, 'failure_cause': CREDENTIALS_REFUSED,
                  'failing_since': since, 'accepted_config': None}
        # Another configuration may have been saved meanwhile: it was not refused. Written once per refusal
        where = (_TABLE.c.config == self.config,
                 or_(_TABLE.c.failing_since.is_(None), _TABLE.c.failing_since != since))
        written = False
        if connection is not None:
            try:
                changed = connection.execute(_statement(self.id, values, where)).rowcount
                connection.commit()  # ends the turn too: whoever takes it next reads the row
                written = bool(changed)
            except Exception as e:  # the file and the write below stand in
                connection.rollback()
                logger.error("HSM provider %s: its suspension could not be shared at once: %s", self.id, e)
        self._record(values, where, 'hsm_provider_suspended', f'HSM provider {self.name} suspended: {SUSPENDED}',
                     written=written)

    def failing(self, error):
        if self.cause == error.cause:
            return  # on record already
        self._record({'status': 'error', 'error_message': str(error), 'failure_cause': error.cause,
                      'failing_since': utc_now()},
                     (_TABLE.c.config == self.config,
                      or_(_TABLE.c.failure_cause.is_(None), _TABLE.c.failure_cause != CREDENTIALS_REFUSED)),
                     'hsm_provider_unavailable', f'HSM provider {self.name} unavailable: {error}')

    def taken(self):
        """The module takes this configuration: from now on a login it does not answer holds nobody back."""
        if self.accepted == self.digest or self.cause == CREDENTIALS_REFUSED:
            return
        self._record({'accepted_config': self.digest},
                     (_TABLE.c.config == self.config,
                      or_(_TABLE.c.failure_cause.is_(None), _TABLE.c.failure_cause != CREDENTIALS_REFUSED)),
                     None, None)

    def recovered(self):
        if self.cause is None and self.status != 'error':
            return
        self._record({'status': 'connected', 'error_message': None, 'failure_cause': None, 'failing_since': None,
                      'accepted_config': self.digest},
                     (_TABLE.c.failing_since == self.since,) if self.since else (_TABLE.c.failing_since.is_(None),),
                     'hsm_provider_recovered', f'HSM provider {self.name} answers again', success=True)

    def _record(self, values, where, action, details, success=False, written=False):
        def write():
            _write(self, values, where, action, details, success, written)
        session = db.session()
        if session.in_transaction():
            session.info.setdefault(_PENDING, []).append(write)
        else:
            write()

    def suspend_late(self, error):
        """For a refusal that came after the caller had left, on the module's thread: the file now, and
        what writes the row where a database session works."""
        if not isinstance(error, HsmCredentialsRefused):
            return None
        since = utc_now()
        self.mark(since)

        def write():
            self.released = True  # the caller is gone, and its session with it
            with self.app.app_context():
                self.read()
                if self.cause != CREDENTIALS_REFUSED:
                    self._record_suspension(since)
        return write


def _statement(provider_id, values, where):
    # updated_at is named so its onupdate does not date an outage as an edit
    return update(_TABLE).where(_TABLE.c.id == provider_id, *where).values(updated_at=_TABLE.c.updated_at, **values)


def _write(use, values, where, action, details, success, written):
    """The change and its audit entry, in a session of their own; *written*: the change is there already."""
    from services.audit_service import AuditService
    with use.app.app_context():
        try:
            changed = written or db.session.execute(_statement(use.id, values, where)).rowcount
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error("HSM provider %s: its state could not be written: %s", use.id, e)
            return
        if action is None:
            return
        if ha_enabled() and values['failure_cause'] in (None, CREDENTIALS_REFUSED):
            # The row is what the nodes share: a retry that succeeds on another node clears it, not this file.
            # An outage says nothing of a refusal the row may have missed
            use.marker.unlink(missing_ok=True)
        if changed:
            AuditService.log_action(action=action, resource_type='hsm_provider', resource_id=use.id,
                                    resource_name=use.name, details=details, success=success, username='system')


@event.listens_for(Session, 'after_transaction_end')
def _write_pending(session, transaction):
    if transaction.parent is None:
        for write in session.info.pop(_PENDING, ()):
            write()


# -- one login at a time

_cluster_engines = {}


def _cluster_connection(turn='login', wait=30):
    """A connection outside the application pool, whose every connection a waiting caller may hold; the
    callers inside one kind of *turn* do not keep another from being taken. *wait*: the seconds it may take,
    one value per *turn*."""
    from sqlalchemy import create_engine
    from services.scheduler_leader import application_url
    from utils.db_url import postgres_engine_options
    url = application_url()
    key = os.getpid(), url, turn
    if key not in _cluster_engines:
        _cluster_engines[key] = create_engine(
            url, pool_size=1, max_overflow=4, pool_timeout=wait, hide_parameters=True,
            **postgres_engine_options(url.render_as_string(hide_password=False)))
    return _cluster_engines[key].connect()


@contextmanager
def _cluster_turn(use, seconds):
    """The login turn of *use* among the nodes of a cluster, with the connection that holds it."""
    deadline = time.monotonic() + seconds
    with _cluster_connection() as connection:
        while not connection.execute(text('SELECT pg_try_advisory_xact_lock(:a, :b)'),
                                     {'a': _CLUSTER_LOCK, 'b': use.id}).scalar():
            connection.rollback()
            if time.monotonic() >= deadline:
                raise HsmBusy(f"HSM '{use.name}' is busy with the login of another node")
            time.sleep(0.05)
        # The caller's own transaction may hold the row: never wait for it
        connection.execute(text("SET LOCAL lock_timeout = '3s'"))
        try:
            yield connection
        finally:
            try:
                connection.commit()  # the lock goes with what was written under it
            except Exception as e:
                logger.error("HSM provider %s: the login turn of this node ended badly: %s", use.id, e)


@contextmanager
def _login_turn(use, seconds):
    """No other login to this provider starts inside the block: a refusal is known before the next one."""
    path = Path(Config.DATA_DIR) / f'.ucm_hsm_login_{use.id}.lock'
    try:
        with process_lock(path, timeout=seconds, purpose='logging in', subject='HSM login'):
            if ha_enabled():
                with _cluster_turn(use, seconds) as connection:
                    yield connection
            else:
                yield None
    except LockBusyError:
        raise HsmBusy(f"HSM '{use.name}' is busy with the login of another process") from None


class _Turn:
    """A login turn. With a PIN the module never took it outlives its caller when the login does: until the
    module has answered, no process nor node tries that PIN again."""

    def __init__(self, use, seconds):
        self.outlives = False
        self._turn = _login_turn(use, seconds)
        self.connection = self._turn.__enter__()

    def outlive(self):
        self.outlives = True

    def end(self):
        turn, self._turn = self._turn, None
        if turn is not None:
            turn.__exit__(None, None, None)

    def end_after(self, late):
        """*late* (see ``Lane.run``), then the end of the turn, whatever happens to either."""
        def last(value, error):
            write = None
            try:
                write = late(value, error)
            except Exception:
                logger.exception("HSM login: what followed its late end failed")

            def after():
                try:
                    if write is not None:
                        write()
                finally:
                    self.end()
            return after
        return last


# -- the one way in

def forget(provider_id):
    """What is noted of a provider that is gone: its id may serve again."""
    _marker(provider_id).unlink(missing_ok=True)
    module_lane.drop(provider_id)


def suspension(provider):
    """When *provider* was suspended, or None: what an administrator's retry is about."""
    use = _Use(provider)
    use.read()
    return use.suspended_since()


def run(provider, hsm, work, *, long=False, manual=False, retry_of=None, own_login=False):
    """``work(hsm)`` on the open provider, whose time limit applies to the login and again to the work.

    *long*: making a key, listing them all. *manual*: an administrator asks, an outage is probed at once.
    *retry_of*: the suspension they saw and chose to retry; a later refusal is another one.
    *own_login*: *work* logs in and out itself, and returns a connection test's verdict.
    """
    use = _Use(provider)
    limit = provider.call_seconds
    lane = module_lane.lane_for(hsm, use.id, use.digest)
    failed, failed_config = lane.failed_for
    if failed == use.id and failed_config != use.digest:
        manual = True  # changed since that outage, which says nothing of the new configuration
    use.released = release_connection()
    try:
        slot = lane.take(use.name, max(limit, module_lane.WAITING_SECONDS) if use.released else limit,
                         manual, holding=not use.released)
        try:
            return _run_in(lane, slot, use, hsm, work, limit, LONG_CALL if long else 1, retry_of, own_login)
        finally:
            if not lane.lost(slot):
                lane.give(slot)
    except HsmError as e:
        raise noted(e, use.name)


def _run_in(lane, slot, use, hsm, work, limit, stretch, retry_of, own_login):
    began = time.monotonic()
    in_turn = getattr(hsm, 'COUNTS_REFUSALS', True)

    def refused(connection=None):
        """The refusal just met, on record once, however many callers met it side by side."""
        lane.accepted = None
        if connection is None and not in_turn:
            try:
                with _login_turn(use, limit) as held:
                    return use.suspend(held, retry_of)
            except HsmBusy:
                pass
            except Exception as e:
                logger.error("HSM provider %s: its refusal is noted without its turn: %s", use.id, e)
        return use.suspend(connection, retry_of)

    def log_in(turn=None):
        connection = turn.connection if turn is not None else None
        use.read(connection)
        if connection is not None and use.cause == CREDENTIALS_REFUSED:
            use.marker.unlink(missing_ok=True)  # the row is what the nodes share
        since = use.suspended_since()
        if since is not None and since != retry_of:
            if use.cause != CREDENTIALS_REFUSED and utc_now() - since > _ROW_LATE:
                use._record_suspension(since)  # whoever met the refusal ended before writing the row
            raise HsmSuspended(f"HSM '{use.name}' is suspended: {SUSPENDED}")
        if turn is not None and in_turn and (since is not None or use.accepted != use.digest):
            turn.outlive()
        ending = turn.end_after if turn is not None and turn.outlives else lambda late: late
        result = None
        try:
            if own_login:
                result = lane.run(slot, lambda: work(hsm), limit,
                                  late=ending(lambda verdict, _error: use.suspend_late(_refusal_in(verdict))))
                if error := _refusal_in(result):
                    raise error
            else:
                def opened_late(_value, error):
                    if error is None:
                        hsm.__exit__(None, None, None)
                    return use.suspend_late(error)
                lane.run(slot, hsm.__enter__, limit, late=ending(opened_late))
        except HsmCredentialsRefused:
            refused(connection)
            raise
        except BaseException:
            lane.accepted = None
            raise
        accepted = not own_login or bool(result.get('success'))
        lane.accepted = use.digest if accepted else None
        if since is not None and accepted:
            use.marker.unlink(missing_ok=True)
        if accepted and in_turn:
            use.taken()
        return result, accepted

    def known():
        return not in_turn and lane.accepted == use.digest

    def log_in_first():
        turn = _Turn(use, limit)
        try:
            # Accepted while this caller waited: it needs no turn any more
            opened = None if known() else log_in(turn)
        except BaseException as e:
            if not (turn.outlives and getattr(e, 'left_behind', False)):
                turn.end()
            raise
        turn.end()
        return opened

    try:
        opened = None if known() else log_in_first()
        result, accepted = opened or log_in()

        if not own_login:
            def connected():
                try:
                    return work(hsm)
                finally:
                    hsm.__exit__(None, None, None)

            def ended_late(_value, error):
                logger.warning("HSM provider %s: a call ended %.0f s after it began, unread%s", use.name,
                               time.monotonic() - began,
                               '; synchronize its keys, one may have been made' if stretch > 1 and not error else '')
                return use.suspend_late(error)
            try:
                result = lane.run(slot, connected, limit * stretch, late=ended_late)
            except HsmCredentialsRefused:
                refused()
                raise
            except HsmTimeout as e:
                e.unread = True  # what was asked may be done all the same
                raise
    except (HsmBusy, HsmCredentialsRefused):
        raise  # not an outage: the first never reached the module, the second is on record
    except HsmConnectionError as e:
        # A module that takes its time to fail is no better than one that says nothing
        if isinstance(e, HsmTimeout) or time.monotonic() - began > module_lane.SLOW_AFTER:
            lane.failed(type(e), use.id, use.digest)
        use.failing(e)
        raise
    if accepted:
        lane.worked()
        use.recovered()
    return result


def _refusal_in(verdict):
    """The HsmError a failed connection test names, or None."""
    if not isinstance(verdict, dict) or verdict.get('success'):
        return None
    kind = _VERDICTS.get(verdict.get('cause'))
    return kind(verdict.get('message') or 'Connection failed') if kind else None


# -- what the caller is told

# How a sentence says to ask the same again: left out where that cannot work (``without_retry``)
_RETRIES = (' Try again shortly.', ': sync the keys before you try again.')
_SENTENCES = {
    'suspended': "HSM '{name}' is suspended: it refused its PIN or credentials. Change them, or retry from the HSM page.",
    'credentials_refused': "HSM '{name}' refused its PIN or credentials: UCM stopped using it. Change them, or retry "
                           "from the HSM page.",
    'timeout': "HSM '{name}' did not answer in time. Try again shortly.",
    'key_unsettled': "HSM '{name}' did not answer in time and may still make the key: sync the keys before you try again.",
    'unreachable': "HSM '{name}' cannot be reached.",
    'busy': "HSM '{name}' is busy with another call. Try again shortly.",
    'key_missing': "The key is no longer in HSM '{name}'.",
    'public_key_missing': "HSM '{name}' gives no public key for this key: restore it in the module, then sync the keys.",
    'symmetric_key': "This key is symmetric in HSM '{name}': it has no public key. Sync the keys.",
    'key_disabled': "The key is disabled in HSM '{name}': enable it, or delete it with the service's own tools, then "
                    "sync the keys.",
    'over_quota': "HSM '{name}' refused the request: its quota is exceeded. Try again shortly.",
    'key_not_ready': "HSM '{name}' is not done making or importing the key: sync the keys in a moment, then try again.",
    'new_key_not_ready': "HSM '{name}' has the new key and is not done making it. In a moment, sync the keys, then choose "
                         "it as an existing key instead of making a new one.",
    'key_unread': "HSM '{name}' made the key, but UCM could not read it{why}. Once this is solved, sync the keys, then "
                  "choose it as an existing key instead of making a new one.",
    'new_key_unsure': "HSM '{name}' failed and may have made the key: sync the keys, then if it is there choose it as an "
                      "existing key instead of making a new one.",
    'provider_deleted': "HSM provider '{name}' was deleted while the key '{label}' was being made: the key stays in the "
                        "module, delete it with the module's own tools.",
    'key_never_made': "HSM '{name}' could not make or import the key, which can never be used: make another one, under "
                      "another name.",
    'key_to_be_destroyed': "The key is scheduled for destruction in HSM '{name}': if a CA uses it, restore it there "
                           "and enable it before it is destroyed for good.",
    'key_ambiguous': "The key has several versions in HSM '{name}' and UCM cannot tell which one is meant: sync the keys, "
                     "then use the version you want.",
    'signs_otherwise': "The key in HSM '{name}' signs only with {signs}, and this operation asks for something else: "
                       "use another key.",
    'wrong_key': 'The key in the module is not the key of {holder}: nothing was signed.',
}
PROBLEM = 'urn:ucm:problem:hsm'


def noted(error, name=None):
    """*error*, remembered for the answer to this request (``answer_hsm_500``)."""
    error.provider_name = name or getattr(error, 'provider_name', None) or ''
    if has_request_context():
        g.ucm_hsm_failure = error
    return error


def noted_failure():
    """The HSM failure this request met last, or None."""
    return g.get('ucm_hsm_failure') if has_request_context() else None


def sentence(error) -> str:
    """What to tell a person about *error*: one cause, never the library's own words."""
    known = _SENTENCES.get(getattr(error, 'told_as', None) or getattr(error, 'cause', None))
    if not known:
        return 'The HSM refused the operation.'
    return known.format(name=getattr(error, 'provider_name', None) or '', holder=getattr(error, 'holder', 'this CA'),
                        signs=getattr(error, 'signs', ''), why=getattr(error, 'why', ''),
                        label=getattr(error, 'label', ''))


def without_retry(message: str) -> str:
    """*message* for one who has something else to do than to ask the same again."""
    for retry in _RETRIES:
        message = message.removesuffix(retry)
    return message.rstrip('.') + '.'


def told(error, otherwise: str) -> str:
    """``sentence`` where the cause says more than *otherwise*, the text of a route for an outage."""
    return sentence(error) if error.cause in _SENTENCES and error.cause != 'unreachable' else otherwise


def status_of(error) -> int:
    return 503 if isinstance(error, HsmConnectionError) else 409


def answer_hsm_500(response):
    """after_request: the generic 500 of an API route an HSM failed names the cause instead."""
    from flask import request
    from utils.response import build_problem, PROBLEM_CONTENT_TYPE
    error = g.pop('ucm_hsm_failure', None)
    if response.status_code != 500 or error is None or error.cause not in _SENTENCES \
            or not request.path.startswith('/api/'):
        return response
    from flask import json
    status = status_of(error)
    response.set_data(json.dumps(build_problem(sentence(error), status, details={'cause': error.cause},
                                               problem_type=PROBLEM)))
    response.status_code = status
    response.headers['Content-Type'] = PROBLEM_CONTENT_TYPE
    return response

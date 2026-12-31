"""Events of a committed action that the database did not take: kept on disk, queued at the next pass.

An event is published after its action's commit. When its queue cannot be written then (another
write holds SQLite, PostgreSQL is cut or fails over, a restore refuses writes), a file under
DATA_DIR/kept_events holds it until the node that wrote it writes its rows. The file goes only after
their commit, so a writer must recognise the rows an earlier try left.
"""
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import DataError, InternalError, TimeoutError as PoolTimeout

from models import db
from services.delivery_outcomes import UNAVAILABLE
from services.scheduler_leader import cluster_utc_now
from utils.datetime_utils import utc_now
from utils.process_lock import LockBusyError, process_lock
from utils.sqlite_wait import is_locked

logger = logging.getLogger(__name__)

# InternalError: a primary turned standby refuses writes (25006)
REFUSED = UNAVAILABLE + (InternalError, PoolTimeout)

DIRECTORY = 'kept_events'
_LOCK = '.lock'
_NAME = re.compile(r'\d{20}-(\w+)-[0-9a-f]{32}\.json')  # what _keep writes; any other file is not ours
# What a damaged event raises, in its file or in its writer; a fault of the disk (OSError) is tried again
_UNREADABLE = (ValueError, KeyError, TypeError, AttributeError, RecursionError, DataError)
BAD, BAD_KEPT = '.bad', 20
# Files still there though done with (this process): their rows are committed, or they do not read
_queued = set()
# What stands in the way of the folder, said once until it changes
_told = {}


def directory():
    from config.settings import Config
    return os.path.join(str(Config.DATA_DIR), DIRECTORY)


class _StillCommitting(Exception):
    """An earlier try of this event has not ended on the server: its rows cannot be seen yet."""


def _commit(write, event, again):
    """Commit what ``write(event, again)`` wrote, if it wrote: the publisher's objects do not expire."""
    session = db.session()
    expire = session.expire_on_commit
    try:
        # A commit whose connection was cut may still wait for a standby: PostgreSQL gives its lock back
        # once its rows are visible
        if session.get_bind().dialect.name == 'postgresql' and not session.execute(text(
                'SELECT pg_try_advisory_xact_lock(hashtextextended(:id, 0))'), {'id': event['id']}).scalar():
            raise _StillCommitting('an earlier try is not over')
        session.expire_on_commit = False
        if write(event, again):
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    finally:
        session.expire_on_commit = expire


def queue(name, write, event):
    """Write the rows of *event* (JSON values) in the queue *name*, or keep it. Never raises.
    ``write(event, again)`` returns how many it wrote; ``event['at']`` is the instant of the event."""
    event = {**event, 'id': uuid.uuid4().hex}
    what = f"{event['event_type']} for the {name} queue"
    try:
        event['at'] = cluster_utc_now().isoformat()  # next_attempt_at is a lease: one clock for every node
        _commit(write, event, False)
    except REFUSED as e:
        db.session.rollback()
        event.setdefault('at', utc_now().isoformat())
        cause = getattr(e, 'orig', None) or e
        try:
            _keep(name, event)
        except OSError as unwritable:
            logger.error(f'Event {what} lost: {cause}, and it could not be kept on disk: {unwritable}')
            return
        logger.warning(f'Event {what} kept until the database takes it: {cause}')
    except Exception as e:
        logger.error(f'Event {what} not queued: {e}')


def _keep(name, event):
    folder = directory()
    os.makedirs(folder, 0o700, exist_ok=True)
    path = os.path.join(folder, f'{time.time_ns():020d}-{name}-{uuid.uuid4().hex}.json')
    with open(os.open(f'{path}.tmp', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as handle:
        json.dump(event, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(f'{path}.tmp', path)
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)  # the name too outlives a power cut
    finally:
        os.close(fd)


def _say_once(what, error):
    if _told.get(what) != str(error):
        _told[what] = str(error)
        logger.error(f'{what}: {error}')


def _waiting(name):
    try:
        found = os.listdir(directory())
    except FileNotFoundError:
        return []
    _queued.intersection_update(found)
    return sorted(f for f in found if f not in _queued and (ours := _NAME.fullmatch(f)) and ours[1] == name)


def _read(path):
    with open(path, encoding='utf-8') as handle:
        event = json.load(handle)
    datetime.fromisoformat(event['at'])
    return {**event, 'event_type': str(event['event_type']), 'id': str(event['id'])}


def _set_aside(folder, file_name, error):
    """Renamed, so that no pass reads it again; only the last BAD_KEPT stay."""
    logger.error(f'Kept event {file_name} does not read, set aside: {type(error).__name__}: {error}')
    try:
        os.replace(os.path.join(folder, file_name), os.path.join(folder, file_name + BAD))
        for old in sorted(f for f in os.listdir(folder) if f.endswith('.json' + BAD))[:-BAD_KEPT]:
            os.unlink(os.path.join(folder, old))
    except OSError as e:
        _queued.add(file_name)
        _say_once('Kept events not set aside', e)


def replay(name, write):
    """Queue the events this node kept for *name*, oldest first. Raises while SQLite is busy: they stay.
    Nothing else raises: a folder at fault never keeps the queue from being sent."""
    try:
        if not _waiting(name):
            return
        folder = directory()
        with process_lock(os.path.join(folder, _LOCK), purpose='queueing the kept events', subject='kept events'):
            for file_name in _waiting(name):
                if not _replay_one(folder, file_name, name, write):
                    return
        _told.pop('Kept events not read', None)
    except LockBusyError:
        pass  # another process queues them now
    except OSError as e:
        _say_once('Kept events not read', e)


def _replay_one(folder, file_name, name, write) -> bool:
    """False when the database takes nothing now."""
    path = os.path.join(folder, file_name)
    try:
        event = _read(path)
        _commit(write, event, True)
    except FileNotFoundError:
        return True
    except _StillCommitting:
        return True  # the next pass sees its rows
    except REFUSED as e:
        if is_locked(e):
            raise
        logger.warning(f'Kept events wait for the database ({name}): {getattr(e, "orig", None) or e}')
        return False
    except _UNREADABLE as e:
        _set_aside(folder, file_name, e)
        return True
    except Exception as e:
        _say_once(f'Kept event {file_name} not queued, tried again at each pass', e)
        return True
    try:
        os.unlink(path)
    except OSError as e:
        _queued.add(file_name)
        _say_once('Kept events queued but not removed', e)
    logger.info(f"Kept event {event['event_type']} queued ({name})")
    return True


def replay_all():
    """HA, on every node: the passes of the queues run on the leader, the files are where they were written."""
    from services.deploy.service import DeployService
    from services.webhook_service import WebhookService
    for service in (WebhookService, DeployService):
        replay(service._QUEUE, service._write_deliveries)

"""Events of a committed action that the database did not take: kept on disk, queued at the next pass.

An event is published after its action's commit. When its queue cannot be written then (another
write holds SQLite, a restore refuses writes), a file under DATA_DIR/kept_events holds it until the
pass of that queue writes its rows. The file goes only after their commit, so a writer must
recognise the rows an earlier try left. Single node only: in HA another node may run the pass.
"""
import json
import logging
import os
import time
import uuid

from models import db
from services.delivery_outcomes import UNAVAILABLE
from utils.process_lock import LockBusyError, process_lock
from utils.sqlite_wait import is_locked

logger = logging.getLogger(__name__)

DIRECTORY = 'kept_events'
_LOCK = '.lock'


def directory():
    from config.settings import Config
    return os.path.join(str(Config.DATA_DIR), DIRECTORY)


def _commit(write, event, again):
    """Commit what ``write(event, again)`` wrote, if it wrote: the publisher's objects do not expire."""
    session = db.session()
    expire = session.expire_on_commit
    try:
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
    ``write(event, again)`` returns how many it wrote."""
    from services.cluster_maintenance import MaintenanceActive
    from utils.ha import ha_enabled
    what = f"{event['event_type']} for the {name} queue"
    try:
        _commit(write, event, False)
    except (*UNAVAILABLE, MaintenanceActive) as e:
        cause = getattr(e, 'orig', e)
        if ha_enabled():
            logger.error(f'Event {what} lost: {cause}')
            return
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


def _waiting(name):
    try:
        return sorted(f for f in os.listdir(directory()) if f.endswith('.json') and f.split('-')[1] == name)
    except FileNotFoundError:
        return []


def replay(name, write):
    """Queue the events kept for *name*, oldest first. Raises while the database is busy: they stay."""
    if not _waiting(name):
        return
    folder = directory()
    try:
        with process_lock(os.path.join(folder, _LOCK), purpose='queueing the kept events', subject='kept events'):
            for file_name in _waiting(name):
                path = os.path.join(folder, file_name)
                try:
                    with open(path, encoding='utf-8') as handle:
                        event = json.load(handle)
                    _commit(write, event, True)
                except Exception as e:
                    if is_locked(e):
                        raise
                    logger.error(f'Kept event {file_name} not queued, tried again at the next pass: {e}')
                    continue
                os.unlink(path)
                logger.info(f"Kept event {event['event_type']} queued ({name})")
    except LockBusyError:
        pass  # another process queues them now

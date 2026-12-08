"""How many live server-side sessions an account holds at one session version.

Reads the store the application uses (files, SQL table or Redis); None when the
store cannot be listed, so a caller never reports a count it did not see.
"""
import logging
import os
from datetime import datetime, timezone

from flask import current_app

logger = logging.getLogger(__name__)


def count_sessions(user, version, other_than=None):
    """Sessions of ``user`` (signed in or waiting on a second factor) still at ``version``,
    not already ended by the application's lifetime or inactivity limits, and not left by
    an earlier account of the same id (SQLite hands the last deleted id out again).
    ``other_than``: the store id of a record left out of the count."""
    from auth.session_start import holds_account
    from auth.unified import AuthManager
    user_id = user.id
    from utils.datetime_utils import utc_now
    iface = current_app.session_interface
    serializer = getattr(iface, 'serializer', None)
    if serializer is None:
        return None
    try:
        blobs = _stored_blobs(iface, other_than)
        if blobs is None:
            return None
        count = 0
        now, limits = utc_now(), AuthManager.session_limits()
        for blob in blobs:
            try:
                # The file store keeps the dict itself, the others its encoding
                data = blob if isinstance(blob, dict) else serializer.decode(blob)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            owner = data.get('user_id', data.get('pending_2fa_user_id'))
            if (owner == user_id and (data.get('session_version') or 0) == version
                    and holds_account(data, user)
                    and not AuthManager.session_ended(data, now, limits=limits, log=False)):
                count += 1
        return count
    except Exception as exc:
        logger.warning("Could not count the sessions of user %s: %s", user_id, exc)
        return None


def _stored_blobs(iface, other_than=None):
    """Every live entry but ``other_than`` as the store keeps it, or None for a store not
    listed here."""
    prefix = getattr(iface, 'key_prefix', '')
    model = getattr(iface, 'sql_session_model', None)
    if model is not None:
        store = iface._store() if hasattr(iface, '_store') else None
        session = store if store is not None else iface.client.session
        now = datetime.now(timezone.utc).replace(tzinfo=None)  # the store's naive UTC
        try:
            rows = session.query(model.data).filter(
                model.session_id.startswith(prefix), model.session_id != (other_than or ''),
                model.expiry > now).all()
        finally:
            if store is not None:
                store.close()
        return [bytes(row.data) for row in rows if row.data is not None]
    from cachelib.file import FileSystemCache
    cache = getattr(iface, 'cache', None) or getattr(iface, 'client', None)
    if isinstance(cache, FileSystemCache):
        skipped = cache._get_filename(other_than) if other_than else None
        return list(_file_entries(cache, skipped))
    redis_scan = getattr(cache, 'scan_iter', None)
    if redis_scan is not None:
        skipped = other_than.encode() if other_than else None
        keys = (key for key in redis_scan(match=f'{prefix}*')
                if (key if isinstance(key, bytes) else key.encode()) != skipped)
        return [blob for blob in (cache.get(key) for key in keys) if blob]
    return None


def _file_entries(cache, skipped=None):
    """Each unexpired value of a cachelib file cache but the file ``skipped``, read as its
    own get() reads it."""
    import struct
    import time
    now = time.time()
    for name in cache._list_dir():
        if name == skipped:
            continue
        try:
            with open(name, 'rb') as f:
                expires = struct.unpack('I', f.read(4))[0]
                if expires != 0 and expires < now:
                    continue
                yield cache.serializer.load(f)
        except (OSError, EOFError, struct.error):
            continue


def remove_sessions(matches):
    """Removes every stored session whose data ``matches(data)``: the count removed, or None
    when the store cannot be listed. A request in flight never writes a removed record back
    (KeepsRemovedRecordsGone); the sockets of a removed session close on every node."""
    iface = current_app.session_interface
    serializer = getattr(iface, 'serializer', None)
    if serializer is None:
        return None

    def read(blob):
        try:
            data = blob if isinstance(blob, dict) else serializer.decode(blob)
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    prefix = getattr(iface, 'key_prefix', '')
    removed = []
    model = getattr(iface, 'sql_session_model', None)
    if model is not None:
        store = iface._store() if hasattr(iface, '_store') else None
        try:
            rows = (store if store is not None else iface.client.session).query(
                model.session_id, model.data).filter(model.session_id.startswith(prefix)).all()
        finally:
            if store is not None:
                store.close()
        paused = getattr(iface, '_writes_paused', lambda: False)
        for store_id, blob in rows:
            data = read(bytes(blob)) if blob is not None else None
            if data is None or not matches(data):
                continue
            # An HA maintenance pause removes nothing: such a session is not counted as closed
            if paused():
                continue
            if iface._remove_if_present(store_id):
                removed.append(store_id[len(prefix):])
            else:
                # Moved since it was listed: removed where its pointer leads
                removed.extend(iface._remove_moved(store_id))
        _close_sockets(removed)
        return len(removed)
    from cachelib.file import FileSystemCache
    cache = getattr(iface, 'cache', None) or getattr(iface, 'client', None)
    if isinstance(cache, FileSystemCache):
        return _remove_session_files(cache, read, matches)
    if getattr(cache, 'scan_iter', None) is not None:
        for key in list(cache.scan_iter(match=f'{prefix}*')):
            blob = cache.get(key)
            data = read(blob) if blob else None
            if data is not None and matches(data) and cache.delete(key):
                name = key.decode() if isinstance(key, bytes) else key
                removed.append(name[len(prefix):])
        _close_sockets(removed)
        return len(removed)
    return None


def _remove_session_files(cache, read, matches):
    """The file store names a record by a digest of its identifier: the files are read and
    removed under the store's removal lock; their sockets close at their next revalidation."""
    from utils.session_store import removal_lock
    count = 0
    with removal_lock(cache._path, 'sessions of a withdrawn credential removed'):
        for name in list(cache._list_dir()):
            try:
                with open(name, 'rb') as f:
                    f.read(4)
                    data = read(cache.serializer.load(f))
            except Exception:  # noqa: BLE001 - a file being written or not a session
                continue
            if data is None or not matches(data):
                continue
            try:
                os.remove(name)
            except FileNotFoundError:
                continue
            cache._update_count(delta=-1)
            count += 1
    return count


def _close_sockets(sids):
    from auth.session_start import close_session_sockets
    for sid in sids:
        close_session_sockets(sid)

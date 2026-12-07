"""The Debian weak key lists of the CA/Browser Forum mode (#483, BR 6.1.1.3 item 5), kept in the data directory.

UCM does not ship them: github.com/CVE-2008-0166/dwk_blocklists declares no licence. They are put in
place when a CA enters the mode, from the files an administrator dropped in the directory or else
downloaded at a pinned commit, each checked against its pinned SHA-256, then converted to the sorted
8-byte prefixes ``weak_keys`` reads. ``requests`` honours HTTPS_PROXY and NO_PROXY.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import requests

from utils.process_lock import LockBusyError, process_lock

logger = logging.getLogger(__name__)

SOURCE_REPOSITORY = 'https://github.com/CVE-2008-0166/dwk_blocklists'
SOURCE_COMMIT = '38b221be821e79475bd07063b16d841a7bf4b3cc'
RAW_URL = 'https://raw.githubusercontent.com/CVE-2008-0166/dwk_blocklists/{commit}/{file}'
# list name: (source file, SHA-256 of that file at SOURCE_COMMIT)
SOURCES = {
    'rsa-2048': ('sha256_modulus_2048.csv', 'f034520b265645397a81e068434655758680ac540876c0905555afff64c15c33'),
    'rsa-3072': ('sha256_modulus_3072.csv', '6406dc95ee84ea5eb6470ad98e50e6af530e75d6145f523a13794787defb98ea'),
    'rsa-4096': ('sha256_modulus_4096.csv', '12c135281a583e51630a7bafd92beb9fcb74a1fc9eedd6f06cabb9815ed6cae2'),
    'rsa-8192': ('sha256_modulus_8192.csv', '45ee3fcfb2dc0660a6bfaa9974e135186404c237d8d07416a184f5d4f25b0825'),
    'secp256r1': ('sha256_xcoord_secp256r1.csv', '88b7fbe141277cf574e91535676d19111819a01e0ffae12fcbbdee3fac29c752'),
    'secp384r1': ('sha256_xcoord_secp384r1.csv', '7fb43df053fec7c572c32fdb65c830fd438faa67f0a44a9b80ef94b32ac1a09b'),
    'secp521r1': ('sha256_xcoord_secp521r1.csv', '718cdd86993bcaabbe6ed67d0d9e4683fbd6b5c04fc8a7e7d1eca9c3156c6c47'),
}
PREFIX = 8  # bytes of SHA-256 kept per key: a false match is below 2^-45 per check
MANIFEST = 'manifest.json'
MAX_SOURCE_BYTES = 64 * 1024 * 1024  # each source is 19 MB
TIMEOUT = (10, 60)  # connect, then between two reads
RETRY_AFTER = 300  # seconds a signature waits after a failed fetch before the next one
LOCK_WAIT = 300  # seconds a process waits for another one's fetch

_lock = threading.Lock()
_clock = time.monotonic
_failure = None  # (time of the last failed fetch, its message)


class ListsUnavailable(Exception):
    """The lists are not in place and could not be put there; the message says what to do."""


def directory() -> Path:
    from config.settings import DATA_DIR
    return Path(DATA_DIR) / 'cabf' / 'debian_weak_keys'


def list_path(name: str) -> Path:
    return directory() / f'{name}.bin'


def source_url(file: str) -> str:
    return RAW_URL.format(commit=SOURCE_COMMIT, file=file)


def _manifest(folder: Path) -> dict:
    try:
        data = json.loads((folder / MANIFEST).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _valid(path: Path) -> bool:
    try:
        size = path.stat().st_size
    except OSError:
        return False
    return size > 0 and size % PREFIX == 0


def _installed(folder: Path, manifest: dict, name: str) -> bool:
    """List *name* converted from the pinned source, and still there."""
    return manifest.get(name) == SOURCES[name][1] and _valid(folder / f'{name}.bin')


def present() -> bool:
    folder = directory()
    manifest = _manifest(folder)
    return all(_installed(folder, manifest, name) for name in SOURCES)


def _write_atomic(path: Path, data: bytes) -> None:
    """A reader sees the old file or the new one, never a part."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.')
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_manifest(folder: Path, manifest: dict) -> None:
    _write_atomic(folder / MANIFEST, json.dumps(manifest, indent=1, sort_keys=True).encode())


def _what_to_do(folder: Path) -> str:
    return (f'Let this server reach raw.githubusercontent.com over HTTPS (HTTPS_PROXY is honoured), or copy the '
            f'seven files of commit {SOURCE_COMMIT} of {SOURCE_REPOSITORY} into {folder} (see "CA/Browser Forum '
            'mode" in the administration guide), then try again.')


def _download(url: str, folder: Path) -> bytes:
    from services.updates import _ca_bundle
    try:
        with requests.get(url, timeout=TIMEOUT, stream=True, verify=_ca_bundle or True) as response:
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_content(1 << 16):
                size += len(chunk)
                if size > MAX_SOURCE_BYTES:
                    raise ListsUnavailable(f'{url} is larger than {MAX_SOURCE_BYTES} bytes: nothing was installed. '
                                           + _what_to_do(folder))
                chunks.append(chunk)
    except requests.RequestException as exc:
        raise ListsUnavailable(f'The Debian weak key lists could not be downloaded ({url}: {exc}). '
                               + _what_to_do(folder)) from exc
    return b''.join(chunks)


def _source(folder: Path, file: str, sha256: str) -> bytes:
    """The source file *file*: the one dropped in *folder*, else downloaded; checked either way."""
    dropped = folder / file
    if dropped.exists():
        if dropped.stat().st_size > MAX_SOURCE_BYTES:
            raise ListsUnavailable(f'{dropped} is larger than {MAX_SOURCE_BYTES} bytes: it is not the expected file. '
                                   + _what_to_do(folder))
        data = dropped.read_bytes()
        got = hashlib.sha256(data).hexdigest()
        if got != sha256:
            raise ListsUnavailable(f'{dropped} has SHA-256 {got}, not {sha256}: replace it with {source_url(file)} '
                                   'or delete it to have UCM download it. ' + _what_to_do(folder))
        return data
    url = source_url(file)
    data = _download(url, folder)
    got = hashlib.sha256(data).hexdigest()
    if got != sha256:
        raise ListsUnavailable(f'{url} answered a file whose SHA-256 is {got}, not {sha256}: nothing was installed. '
                               + _what_to_do(folder))
    return data


def _convert(file: str, data: bytes) -> bytes:
    """One SHA-256 in hex per line, to the sorted first PREFIX bytes of each."""
    try:
        hashes = [bytes.fromhex(line.decode('ascii')) for line in data.split()]
    except (UnicodeDecodeError, ValueError) as exc:
        raise ListsUnavailable(f'{file}: a line is not a SHA-256 in hexadecimal') from exc
    if not hashes or any(len(h) != 32 for h in hashes):
        raise ListsUnavailable(f'{file}: a line is not a SHA-256')
    return b''.join(sorted({h[:PREFIX] for h in hashes}))


def ensure_lists() -> None:
    """Put the seven lists in place unless they are; ListsUnavailable says why not and what to do.
    A list converted before a failure stays: the next attempt fetches only the others."""
    global _failure
    folder = directory()
    with _lock:
        try:
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ListsUnavailable(f'{folder} cannot be created ({exc}). ' + _what_to_do(folder)) from exc
            # One process at a time (web worker, scheduler); the wait polls, so gevent keeps serving
            with process_lock(folder / '.lock', timeout=LOCK_WAIT, purpose='fetching the Debian weak key lists',
                              subject='Debian weak key list fetch'):
                manifest = _manifest(folder)
                for name, (file, sha256) in SOURCES.items():
                    if _installed(folder, manifest, name):
                        continue
                    _write_atomic(folder / f'{name}.bin', _convert(file, _source(folder, file, sha256)))
                    manifest[name] = sha256
                    _write_manifest(folder, manifest)
                    logger.info('CA/B Forum mode: Debian weak key list %s installed from %s', name, file)
        except LockBusyError as exc:
            _failure = (_clock(), str(exc))
            raise ListsUnavailable(f'{exc} ' + _what_to_do(folder)) from exc
        except ListsUnavailable as exc:
            _failure = (_clock(), str(exc))
            logger.error('CA/B Forum mode: Debian weak key lists unavailable: %s', exc)
            raise
        except OSError as exc:
            _failure = (_clock(), str(exc))
            logger.error('CA/B Forum mode: Debian weak key lists cannot be written: %s', exc)
            raise ListsUnavailable(f'{folder} cannot be written ({exc}). ' + _what_to_do(folder)) from exc
        _failure = None


def ensure_on_demand() -> None:
    """``ensure_lists`` for a signature: after a failure, the next fetch waits RETRY_AFTER seconds,
    and the signatures in between are refused without one."""
    if present():
        return
    failure: Optional[tuple] = _failure
    if failure is not None and _clock() - failure[0] < RETRY_AFTER:
        raise ListsUnavailable(failure[1])
    ensure_lists()

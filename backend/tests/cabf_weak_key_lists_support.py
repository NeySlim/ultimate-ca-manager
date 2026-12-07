"""Synthetic Debian weak key lists for the tests (#483): the real lists are not in the repository.

Each list holds a neutral entry no key hashes to in practice, and the values a test lists. No test
reaches the network: ``NO_NETWORK`` stands for ``requests`` in the module that downloads the lists.
"""
import hashlib
from types import SimpleNamespace

import requests

from services.cabf import weak_key_lists, weak_keys

NAMES = tuple(weak_key_lists.SOURCES)
NEUTRAL = b'\xff' * weak_key_lists.PREFIX
REAL_DIRECTORY = weak_key_lists.directory


def _no_network(url, **kwargs):
    raise requests.ConnectionError(f'no network in the tests: {url}')


NO_NETWORK = SimpleNamespace(get=_no_network, RequestException=requests.RequestException)


def digest(value: int) -> bytes:
    """SHA-256 of *value* as the lists hash it: minimal big-endian bytes."""
    return hashlib.sha256(value.to_bytes((value.bit_length() + 7) // 8, 'big')).digest()


def write_lists(directory, listed=None):
    """The seven compact lists in *directory*, recorded as converted from the pinned sources;
    *listed* maps a list name to the values it holds."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        prefixes = sorted({NEUTRAL} | {digest(v)[:weak_key_lists.PREFIX] for v in (listed or {}).get(name, ())})
        (directory / f'{name}.bin').write_bytes(b''.join(prefixes))
    weak_key_lists._write_manifest(directory, {name: sha for name, (_file, sha) in weak_key_lists.SOURCES.items()})
    return directory


def use(monkeypatch, directory):
    """The weak key checks read, and download to, the lists of *directory* from now on."""
    monkeypatch.setattr(weak_key_lists, 'directory', lambda: directory)
    monkeypatch.setattr(weak_key_lists, '_failure', None)
    monkeypatch.setattr(weak_keys, '_lists', {})

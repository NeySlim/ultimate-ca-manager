"""Synthetic Debian weak key lists for the tests (#483): the real lists are not in the repository.

Each list holds a neutral entry no key hashes to in practice, and the values a test lists.
"""
import hashlib

from services.cabf import weak_keys

NAMES = ('rsa-2048', 'rsa-3072', 'rsa-4096', 'rsa-8192', 'secp256r1', 'secp384r1', 'secp521r1')
NEUTRAL = b'\xff' * weak_keys.PREFIX


def digest(value: int) -> bytes:
    """SHA-256 of *value* as the lists hash it: minimal big-endian bytes."""
    return hashlib.sha256(value.to_bytes((value.bit_length() + 7) // 8, 'big')).digest()


def write_lists(directory, listed=None):
    """The seven compact lists in *directory*; *listed* maps a list name to the values it holds."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        prefixes = sorted({NEUTRAL} | {digest(v)[:weak_keys.PREFIX] for v in (listed or {}).get(name, ())})
        (directory / f'{name}.bin').write_bytes(b''.join(prefixes))
    return directory


def use(monkeypatch, directory):
    """The weak key checks read the lists of *directory* from now on."""
    monkeypatch.setattr(weak_keys, 'DEBIAN_DIR', directory)
    monkeypatch.setattr(weak_keys, '_lists', {})

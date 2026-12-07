"""Weak public keys a CA in CA/Browser Forum mode refuses (BR 6.1.6, 6.1.1.3 items 3 and 5).

RSA: the public exponent (odd, 3 or more), a modulus anyone can factor (a factor below 752, a
perfect power), the Debian weak keys of github.com/cabforum/Debian-weak-keys, the ROCA fingerprint
and close primes (Fermat in 100 rounds). ECDSA: the Debian weak keys of the three curves. The
Debian lists are read from the data directory (``weak_key_lists``).
"""
from __future__ import annotations

import bisect
import functools
import hashlib
import math
import mmap
import threading
from typing import List, Optional

from . import weak_key_lists
from .errors import Requirement
from .weak_key_lists import PREFIX

FERMAT_ROUNDS = 100
EXPONENT_MIN, EXPONENT_MAX = 2 ** 16 + 1, 2 ** 256 - 1
SMALL_FACTOR_BOUND = 752
# RSA sizes and curves github.com/cabforum/Debian-weak-keys lists; other RSA sizes up to 8192 bits
# cannot be checked, so they are refused (BR 6.1.1.3 item 5.1)
DEBIAN_RSA_SIZES = (2048, 3072, 4096, 8192)
DEBIAN_CURVES = ('secp256r1', 'secp384r1', 'secp521r1')
DEBIAN_UNLISTED_LIMIT = 8192

# ROCA (Nemec et al., CCS 2017): the modulus of an affected key lies, modulo each of these primes,
# in the subgroup that 65537 generates (the test of github.com/crocs-muni/roca)
ROCA_PRIMES = (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73, 79, 83, 89, 97,
               101, 103, 107, 109, 113, 127, 131, 137, 139, 149, 151, 157, 163, 167)
ROCA_MASKS = tuple(sum(1 << r for r in {pow(65537, k, p) for k in range(p)}) for p in ROCA_PRIMES)


_lists = {}  # path: mapped list, per process
_lists_lock = threading.Lock()


class WeakKeyListMissing(Exception):
    """A Debian weak key list is neither in the data directory nor obtainable: nothing is admitted unchecked."""


def _list(name: str):
    path = weak_key_lists.list_path(name)
    with _lists_lock:
        if path in _lists:
            return _lists[path]
    # Outside the lock: a fetch can take a while; it waits RETRY_AFTER after a failure
    try:
        weak_key_lists.ensure_on_demand()
    except weak_key_lists.ListsUnavailable as exc:
        raise WeakKeyListMissing(str(exc)) from exc
    with _lists_lock:
        if path not in _lists:
            try:
                with open(path, 'rb') as handle:
                    data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            except (OSError, ValueError) as exc:  # ValueError: an empty file cannot be mapped
                raise WeakKeyListMissing(f'{path}: {exc}') from exc
            if len(data) % PREFIX:
                raise WeakKeyListMissing(f'{path}: not a list of {PREFIX}-byte entries')
            _lists[path] = data
        return _lists[path]


class _Entries:
    """The sorted fixed-width entries of a mapped list, as a sequence bisect can search."""

    def __init__(self, data):
        self._data = data

    def __len__(self):
        return len(self._data) // PREFIX

    def __getitem__(self, i):
        return self._data[i * PREFIX:(i + 1) * PREFIX]


def _listed(name: str, value: int) -> bool:
    """Whether SHA-256 of *value* (minimal big-endian bytes, as the lists hash it) is in list *name*."""
    digest = hashlib.sha256(value.to_bytes((value.bit_length() + 7) // 8, 'big')).digest()[:PREFIX]
    entries = _Entries(_list(name))
    i = bisect.bisect_left(entries, digest)
    return i < len(entries) and entries[i] == digest


def is_debian_weak_rsa(n: int) -> Optional[bool]:
    """True or False for a listed size, None when the lists have no entry of this size."""
    bits = n.bit_length()
    return _listed(f'rsa-{bits}', n) if bits in DEBIAN_RSA_SIZES else None


def is_debian_weak_ec(x: int, curve: str) -> Optional[bool]:
    return _listed(curve, x) if curve in DEBIAN_CURVES else None


def has_roca_fingerprint(n: int) -> bool:
    return all((1 << (n % p)) & mask for p, mask in zip(ROCA_PRIMES, ROCA_MASKS))


def fermat_round(n: int, rounds: int = FERMAT_ROUNDS) -> Optional[int]:
    """The round (0-based) in which Fermat's method factors *n*, None if not within *rounds*."""
    a = math.isqrt(n)
    if a * a == n:
        return 0
    a += 1
    for i in range(rounds):
        b2 = a * a - n
        b = math.isqrt(b2)
        if b * b == b2:
            return i
        a += 1
    return None


def small_factor(n: int) -> Optional[int]:
    """The least prime factor of *n* below 752, None if it has none."""
    small = _primes_to(SMALL_FACTOR_BOUND - 1)
    if math.gcd(n, math.prod(small)) == 1:
        return None
    return next(p for p in small if n % p == 0)


def _iroot(n: int, k: int) -> int:
    """The integer k-th root of n (floor), by Newton's method from above."""
    x = 1 << -(-n.bit_length() // k)
    while True:
        y = ((k - 1) * x + n // x ** (k - 1)) // k
        if y >= x:
            return x
        x = y


@functools.lru_cache(maxsize=8)
def _primes_to(top: int) -> tuple:
    sieve = bytearray([1]) * (top + 1)
    sieve[:2] = b'\x00\x00'
    for i in range(2, math.isqrt(top) + 1):
        if sieve[i]:
            sieve[i * i::i] = bytearray(len(sieve[i * i::i]))
    return tuple(i for i, prime in enumerate(sieve) if prime)


@functools.lru_cache(maxsize=4096)
def _residue_primes(k: int, count: int = 6) -> tuple:
    """The first primes q = 1 (mod k): modulo each, a k-th power is a k-th power residue."""
    out, q = [], 2 * k + 1
    while len(out) < count:
        if all(q % d for d in range(2, math.isqrt(q) + 1)):
            out.append(q)
        q += 2 * k
    return tuple(out)


def _not_a_power(n: int, k: int) -> bool:
    """True when some q = 1 (mod k) proves n no k-th power: n^((q-1)/k) is not 1 modulo q."""
    for q in _residue_primes(k):
        r = n % q
        if r and pow(r, (q - 1) // k, q) != 1:
            return True
    return False


def perfect_power(n: int) -> Optional[int]:
    """An exponent k >= 2 with n a k-th power, None if there is none. Without a factor below 752,
    a k-th power has k < log2(n) / 9.5, and only prime exponents need trying."""
    for k in _primes_to(n.bit_length() // 9 + 1):
        if not _not_a_power(n, k) and _iroot(n, k) ** k == n:
            return k
    return None


@functools.lru_cache(maxsize=512)
def _modulus_weakness(n: int) -> tuple:
    """(code suffix, message) of what makes the modulus factorable, Debian lists aside; cached,
    since a request is checked as a CSR, a precertificate and a certificate."""
    bits = n.bit_length()
    factor = small_factor(n)
    if factor is not None:
        return (('rsa_modulus_factorable', f'the RSA modulus has the factor {factor}: anyone can factor it '
                 '(BR 6.1.6: no factor smaller than 752)'),)
    k = perfect_power(n)
    if k is not None:
        return (('rsa_modulus_factorable', f'the RSA modulus is a perfect power (exponent {k}): anyone can '
                 'factor it (BR 6.1.6)'),)
    out = []
    if has_roca_fingerprint(n):
        out.append(('roca', f'RSA-{bits} key with the ROCA fingerprint (CVE-2017-15361): its factors can be found'))
    if fermat_round(n) is not None:
        out.append(('close_primes', f'RSA-{bits} key whose primes are close: Fermat\'s method factors it within '
                    f'{FERMAT_ROUNDS} rounds'))
    return tuple(out)


def _req(section: str, code: str, message: str) -> Requirement:
    return Requirement(section, code, message)


def rsa_violations(n: int, e: int, prefix: str = 'key', listed_sizes_only: bool = True) -> List[Requirement]:
    """Refusals of the RSA key (n, e); *prefix* names whose key it is (``key``: the certified key,
    ``ca_key``: the CA's). *listed_sizes_only*: refuse the sizes the Debian lists cannot check."""
    bits = n.bit_length()
    out: List[Requirement] = []
    if e < 3 or e % 2 == 0:
        out.append(_req('6.1.6', f'cabf.{prefix}_rsa_exponent',
                        f'the RSA public exponent {e} is not an odd number of 3 or more'))
    weakness = _modulus_weakness(n)
    if weakness and weakness[0][0] == 'rsa_modulus_factorable':
        return out + [_req('6.1.1.3', f'cabf.{prefix}_{code}', text) for code, text in weakness]
    try:
        weak = is_debian_weak_rsa(n)
    except WeakKeyListMissing as exc:
        out.append(_unavailable(exc))
        weak = False
    if weak:
        out.append(_req('6.1.1.3', f'cabf.{prefix}_debian_weak',
                        f'RSA-{bits} key generated by a vulnerable Debian OpenSSL (CVE-2008-0166)'))
    elif weak is None and listed_sizes_only and bits <= DEBIAN_UNLISTED_LIMIT:
        out.append(_req('6.1.1.3', f'cabf.{prefix}_debian_unchecked_size',
                        f'RSA-{bits} key: the Debian weak key lists cover RSA-2048, 3072, 4096 and 8192 only, '
                        'and an RSA key of 8192 bits or less must be checked against them'))
    return out + [_req('6.1.1.3', f'cabf.{prefix}_{code}', text) for code, text in weakness]


def ec_violations(x: int, curve: str, prefix: str = 'key') -> List[Requirement]:
    try:
        weak = is_debian_weak_ec(x, curve)
    except WeakKeyListMissing as exc:
        return [_unavailable(exc)]
    if weak:
        return [_req('6.1.1.3', f'cabf.{prefix}_debian_weak',
                     f'{curve} key generated by a vulnerable Debian OpenSSL (CVE-2008-0166)')]
    return []


def _unavailable(exc) -> Requirement:
    import logging
    logging.getLogger(__name__).error('CA/B Forum mode: Debian weak key list unavailable: %s', exc)
    return _req('6.1.1.3', 'cabf.weak_key_list_unavailable',
                'the Debian weak key lists cannot be read or obtained on this node: no key is admitted unchecked '
                '(see "CA/Browser Forum mode" in the administration guide)')


def rsa_exponent_notices(e: int) -> List[Requirement]:
    """BR 6.1.6 SHOULD: an exponent between 2^16+1 and 2^256-1."""
    if 3 <= e and e % 2 and not EXPONENT_MIN <= e <= EXPONENT_MAX:
        return [_req('6.1.6', 'cabf.rsa_exponent_out_of_range',
                     f'the RSA public exponent {e} is outside the recommended 2^16+1 to 2^256-1')]
    return []


def public_key_violations(public_key, prefix: str = 'ca_key') -> List[Requirement]:
    """The checks above on a pyca public key (the CA's: no refusal of a size the lists lack)."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    if isinstance(public_key, rsa.RSAPublicKey):
        numbers = public_key.public_numbers()
        return rsa_violations(numbers.n, numbers.e, prefix, False)
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        return ec_violations(public_key.public_numbers().x, public_key.curve.name, prefix)
    return []

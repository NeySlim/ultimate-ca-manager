"""What loading a private key costs the single web worker, priced before it runs.

The primality check of an RSA key, and the public value the library computes for a PKCS#8 DSA or DH key, grow with
the cube of the size, in one call nothing interrupts. One request spends at most MAX_KEY_COST on them."""
import base64
import re

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# One RSA-8192 key (a few seconds), 16 RSA-4096 or 128 RSA-2048; elliptic curve, EdDSA and ML-DSA keys cost nothing
MAX_KEY_COST = 1040
TOO_COSTLY = ('Private keys too large or too many for one request: '
              'at most one RSA-8192 key, 16 RSA-4096 or 128 RSA-2048')
# An encrypted key that cannot be opened here is left to the library up to this size, an RSA-2048 key
MAX_UNINSPECTED = 1300
_PLAIN_PKCS8 = re.compile(rb'-----BEGIN PRIVATE KEY-----(.*?)-----', re.DOTALL)


class RequestTooCostly(ValueError):
    """What one request holds would keep the worker for too long; refused before the work, the message says why."""


# What becomes of the keys of a request. Stored: the primes of an RSA key are checked. Previewed: they are not, but
# their check is priced, so that what a preview accepts is what the import accepts. Read: compared or converted.
STORED, PREVIEWED, READ = 'stored', 'previewed', 'read'


class KeyBudget:
    """What one request may still spend on loading private keys, and what it does with them."""

    def __init__(self, use=STORED):
        self.left, self.use = MAX_KEY_COST, use

    def spend(self, cost) -> None:
        if cost > self.left:
            raise RequestTooCostly(TOO_COSTLY)
        self.left -= cost


def _prime_cost(prime: int) -> float:
    bits = prime.bit_length()
    return (bits / 512) ** 3 / 2 * (2 if bits > 2048 else 1)  # OpenSSL doubles its rounds past 2048 bits


def _public_value_cost(der: bytes) -> float:
    """The cost of the public value of a PKCS#8 DSA or DH key, from the size of its prime; 0 for any other."""
    from utils.key_codec import _der_tlv
    try:
        _, pos, _ = _der_tlv(der, 0)
        _, _, pos = _der_tlv(der, pos)  # version
        _, pos, end = _der_tlv(der, pos)  # AlgorithmIdentifier
        _, _, pos = _der_tlv(der, pos)  # its OID
        tag, pos, _ = _der_tlv(der, pos) if pos < end else (0, 0, 0)
        if tag != 0x30:
            return 0
        tag, start, stop = _der_tlv(der, pos)
        return ((stop - start) * 8 / 2048) ** 3 if tag == 0x02 else 0
    except (ValueError, IndexError):
        return 0


def _plain_ders(data: bytes):
    """DER of each unencrypted PKCS#8 of *data*, PEM or DER; its header lines, if any, dropped."""
    if not data.lstrip().startswith(b'-----'):
        yield data
        return
    for match in _PLAIN_PKCS8.finditer(data):
        body = b''.join(line for line in match.group(1).splitlines() if b':' not in line)
        try:
            yield base64.b64decode(body)
        except ValueError:
            continue


def spend_public_value(data: bytes, budget: KeyBudget) -> None:
    """Before the library loads *data* (PEM or DER): the public value it may have to compute."""
    budget.spend(max(map(_public_value_cost, _plain_ders(data)), default=0))


def rsa_cost(key) -> float:
    numbers = key.private_numbers()
    return _prime_cost(numbers.p) + _prime_cost(numbers.q)


def check_rsa(key, budget: KeyBudget) -> None:
    """The checks a loading without ``unsafe_skip_rsa_key_validation`` runs, once priced; ValueError when one fails.
    For a key that is not stored: its numbers agree, whether p and q are prime is not checked."""
    if not isinstance(key, rsa.RSAPrivateKey):
        return
    if budget.use != READ:
        budget.spend(rsa_cost(key))
    if budget.use == STORED:
        _check_primes(key)
    elif not _numbers_agree(key.private_numbers()):
        raise ValueError('Invalid private key')


def _check_primes(key) -> None:
    key.private_numbers().private_key()


def _numbers_agree(n: rsa.RSAPrivateNumbers) -> bool:
    p, q, d = n.p, n.q, n.d
    return (p > 2 and q > 2 and p * q == n.public_numbers.n
            and (d * n.public_numbers.e - 1) % (p - 1) == 0 and (d * n.public_numbers.e - 1) % (q - 1) == 0
            and n.dmp1 == d % (p - 1) and n.dmq1 == d % (q - 1) and n.iqmp * q % p == 1)


def loading_cost(der: bytes) -> float:
    """What the library spends on loading the PKCS#8 *der*; 0 for one it cannot load."""
    cost = _public_value_cost(der)
    if cost:
        return cost
    try:
        key = serialization.load_der_private_key(der, None, unsafe_skip_rsa_key_validation=True)
    except Exception:  # noqa: BLE001  # refused by the library as fast as here
        return 0
    return rsa_cost(key) if isinstance(key, rsa.RSAPrivateKey) else 0

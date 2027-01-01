"""What loading a private key costs the single web worker, priced from its encoding before the library reads it.

What the numbers of each family cost; one larger than its modulus allows, or a family not listed, is refused:
  RSA, RSA-PSS  the check of the primes of a stored key: the cube of their size. n at most MAX_RSA_BITS,
                e MAX_EXPONENT_BITS, d, p and q the size of n, dP, dQ and qInv the size of their prime
  DSA           y = g^x mod p, computed by the library: p at most MAX_DSA_BITS, q MAX_DSA_ORDER_BITS,
                x the size of q, g and y the size of p
  DH, X9.42 DH  refused: no key of a certificate, and x has no bound of its own
  EC            fixed by the curve; no number, explicit parameters included, above MAX_EC_NUMBER bytes
  X25519, X448, Ed25519, Ed448, ML-DSA, ML-KEM  strings of a fixed size, bounded by MAX_KEY_DER"""
from asn1crypto import core
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import rsa

# One RSA-8192 key (a few seconds), 16 RSA-4096 or 128 RSA-2048; elliptic curve, EdDSA and ML-DSA keys cost nothing
MAX_KEY_COST = 1040
TOO_COSTLY = ('Private keys too large or too many for one request: '
              'at most one RSA-8192 key, 16 RSA-4096 or 128 RSA-2048')
# A PKCS#8: an RSA-16384 key takes 9 KB, an ML-DSA-87 one with its expanded key 5 KB
MAX_KEY_DER = 16 * 1024
# The largest moduli OpenSSL computes with
MAX_RSA_BITS, MAX_DSA_BITS = 16384, 10000
MAX_DSA_ORDER_BITS = 256  # FIPS 186-4 section 4.2
MAX_EXPONENT_BITS = 256  # FIPS 186-5 section 5.1: e < 2^256
MAX_EC_NUMBER = 2 * 72 + 2  # an uncompressed point of a 571-bit curve, in a BIT STRING
OVERSIZED = f'The private key is refused: its encoding takes more than {MAX_KEY_DER // 1024} KB'
DISPROPORTIONATE = 'Malformed private key: one of its numbers is larger than its key size allows'
NO_DH = 'Diffie-Hellman private keys are not supported'

_RSA, _DSA, _EC = 'rsa', 'dsa', 'ec'
_FAMILIES = {'1.2.840.113549.1.1.1': _RSA, '1.2.840.113549.1.1.10': _RSA, '1.2.840.10040.4.1': _DSA,
             '1.2.840.10045.2.1': _EC, '1.2.840.113549.1.3.1': 'dh', '1.2.840.10046.2.1': 'dh',
             **dict.fromkeys((f'1.3.101.{n}' for n in range(110, 114)), 'fixed'),
             **dict.fromkeys((f'2.16.840.1.101.3.4.3.{n}' for n in (17, 18, 19)), 'fixed'),
             **dict.fromkeys((f'2.16.840.1.101.3.4.4.{n}' for n in (1, 2, 3)), 'fixed')}


class MalformedKey(ValueError):
    """A key whose encoding UCM reads but whose content is inconsistent; the message says why."""


class RequestTooCostly(ValueError):
    """What one request holds would keep the worker for too long; refused before the work, the message says why."""


# What becomes of the keys of a request. Stored: the primes of an RSA key are checked. Previewed: they are not, but
# their check is priced, so that what a preview accepts is what the import accepts. Read: compared or converted.
STORED, PREVIEWED, READ = 'stored', 'previewed', 'read'


# Microseconds of derivation one request may run, over all its passwords and encrypted objects, at the costs of
# ``pkcs12_layers``: each derivation of a PKCS#12 runs here, then in the library
MAX_DERIVATION_COST = 2_100_000
TOO_LONG_TO_OPEN = 'Opening the encrypted private keys of this request would take more than about 2 seconds in all'


class KeyBudget:
    """What one request may still spend on loading private keys, and what it does with them."""

    def __init__(self, use=STORED):
        self.left, self.use, self.derivations = MAX_KEY_COST, use, MAX_DERIVATION_COST

    def spend(self, cost) -> None:
        if cost > self.left:
            raise RequestTooCostly(TOO_COSTLY)
        self.left -= cost

    def spend_derivation(self, cost) -> None:
        if cost > self.derivations:
            raise RequestTooCostly(TOO_LONG_TO_OPEN)
        self.derivations -= cost


def _prime_cost(bits: int) -> float:
    return (bits / 512) ** 3 / 2 * (2 if bits > 2048 else 1)  # OpenSSL doubles its rounds past 2048 bits


def _children(der: bytes, start: int = 0, end: int = None) -> list:
    """[(tag, value start, value end)] of the DER elements of *der* between *start* and *end*."""
    from utils.key_codec import _der_tlv
    found, end = [], len(der) if end is None else end
    while start < end:
        tag, at, start = _der_tlv(der, start)
        if start > end:
            raise ValueError('truncated DER')
        found.append((tag, at, start))
    return found


def _sequence(der: bytes, start: int = 0, end: int = None) -> list:
    """The elements of the one SEQUENCE that *der* holds there."""
    [(tag, at, stop)] = _children(der, start, end)
    if tag != 0x30:
        raise ValueError('not a SEQUENCE')
    return _children(der, at, stop)


def _bits(der: bytes, elements) -> list:
    """The size of each INTEGER of *elements*."""
    if any(tag != 0x02 for tag, _, _ in elements):
        raise ValueError('not an INTEGER')
    return [int.from_bytes(der[at:stop], 'big').bit_length() for _, at, stop in elements]


def _within(sizes, limit: int) -> None:
    if max(sizes, default=0) > limit:
        raise MalformedKey(DISPROPORTIONATE)


def _price_rsa(der: bytes, elements, primes: bool, stored: bool) -> float:
    if len(elements) != 9:
        raise ValueError('not a two-prime RSA key')
    n, e, d, p, q, dp, dq, qinv = _bits(der, elements)[1:]
    if n > MAX_RSA_BITS:
        raise RequestTooCostly(TOO_COSTLY)
    _within([e], n if stored else MAX_EXPONENT_BITS)
    _within([d, p, q], n)
    _within([dp, qinv], p)
    _within([dq], q)
    return _prime_cost(p) + _prime_cost(q) if primes else 0


def _price_dsa(p: int, q: int, g: int, *rest: int) -> float:
    """*rest*: y when the key holds it, then x."""
    if p > MAX_DSA_BITS:
        raise RequestTooCostly(TOO_COSTLY)
    _within([q], MAX_DSA_ORDER_BITS)
    _within([rest[-1]], q)
    _within([g, *rest[:-1]], p)
    return 2 * (p / 4096) ** 2


def _price_ec(der: bytes, start: int, end: int, depth: int = 0) -> float:
    if depth > 8:
        raise ValueError('not an elliptic curve key')
    for tag, at, stop in _children(der, start, end):
        if tag & 0x20:
            _price_ec(der, at, stop, depth + 1)
        elif stop - at > MAX_EC_NUMBER:
            raise MalformedKey(DISPROPORTIONATE)
    return 0


def _refuse_other_der(der: bytes) -> None:
    """ValueError for what is not a private key: each encoding is a SEQUENCE that starts with its version, 0 or 1."""
    from utils.key_codec import _der_tlv
    tag, at, _ = _der_tlv(der, 0)
    if tag != 0x30 or der[at:at + 2] != b'\x02\x01' or der[at + 2] > 1:
        raise ValueError('not a private key')


def price_private_key(der: bytes, primes: bool = False, stored: bool = False) -> float:
    """What the library spends on loading the unencrypted *der* (PKCS#8, or the older RSA, EC and DSA encodings).
    *primes*: it checks those of an RSA key too. *stored*: a key only read, as one UCM holds: its exponent is
    not refused. Raises for one it must not be given: MalformedKey or
    RequestTooCostly when too large, UnsupportedAlgorithm for a family not priced here, ValueError otherwise."""
    try:
        _refuse_other_der(der)
        if len(der) > MAX_KEY_DER:
            raise MalformedKey(OVERSIZED)
        elements = _sequence(der)
        if elements[1][0] == 0x30:
            return _price_pkcs8(der, elements, primes, stored)
        if elements[1][0] == 0x04:
            return _price_ec(der, 0, len(der))
        if len(elements) == 6:
            return _price_dsa(*_bits(der, elements)[1:])
        return _price_rsa(der, elements, primes, stored)
    except (IndexError, TypeError) as e:
        raise ValueError('Could not deserialize key data') from e


def _price_pkcs8(der: bytes, elements, primes: bool, stored: bool) -> float:
    (_, at, stop), (tag, inner, inner_end) = elements[1:3]
    algorithm = _children(der, at, stop)
    oid = der[algorithm[0][1]:algorithm[0][2]]
    if algorithm[0][0] != 0x06 or tag != 0x04:
        raise ValueError('not a PKCS#8 private key')
    dotted = core.ObjectIdentifier(contents=oid).dotted
    family = _FAMILIES.get(dotted)
    if family is None:
        raise UnsupportedAlgorithm(f'Unknown key type: {dotted}')
    if family == 'dh':
        raise MalformedKey(NO_DH)
    if family == _RSA:
        return _price_rsa(der, _sequence(der, inner, inner_end), primes, stored)
    if family == _DSA:
        _, start, end = algorithm[1]
        return _price_dsa(*_bits(der, _children(der, start, end) + _children(der, inner, inner_end)))
    if family == _EC:
        return _price_ec(der, at, stop) + _price_ec(der, inner, inner_end)
    return 0


def rsa_cost(key) -> float:
    numbers = key.private_numbers()
    return _prime_cost(numbers.p.bit_length()) + _prime_cost(numbers.q.bit_length())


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

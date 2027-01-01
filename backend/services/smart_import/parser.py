"""
Smart Parser - Detect and extract cryptographic objects from any input

Supports:
- PEM format (certificates, keys, CSRs)
- DER format (binary)
- PKCS#12/PFX bundles
- PKCS#7/CMS chains
- Mixed content (multiple objects in one input)
"""

import re
import base64
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import ExtensionOID

from utils.cert_issuer import is_self_signed
from utils.dn_parse import most_specific_common_name
from utils.certificate_readability import (
    MAX_CERTIFICATE_BYTES, TOO_LARGE, UnreadableCertificate, not_der_reason, require_readable_extensions)

from fips_mode import FipsRestricted
from utils.cooperative import give_turn
from utils.csr_extensions import csr_extensions
from utils.foreign_algorithms import comparable_spki
from utils.key_codec import MalformedKey, load_private_key_any, normalize_private_key_pem
from utils.key_cost import STORED, KeyBudget, RequestTooCostly, price_private_key
from utils.signature_check import verification_cost
from utils import pkcs12_layers
from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
from utils.pkcs12_import import UNREADABLE_KEY, load_key_and_certificates, looks_like_pkcs12, refuse_pkcs12_import

WRONG_PASSWORD = 'Private key could not be decrypted with any of the passwords given'
NOT_TRIED = 'Password not tried: this import already made too many password attempts'
# Raised through the readers that turn any other failure into "not that format"
_THROUGH = (FipsRestricted, RequestTooCostly)

# Key derivations one parse may run, whatever the number of passwords and encrypted objects
# (a PKCS#12 PBE derives its key, then its IV: two; a MAC, PBES1 or PBES2 one)
MAX_PASSWORD_ATTEMPTS = 64
# Far above what OpenSSL and pyca produce: a costlier derivation is refused, never run
MAX_KDF_ITERATIONS = 2_000_000
# pyca derives every key of one PKCS#12 in a single call nothing can interrupt: their sum is bounded too
MAX_PKCS12_ITERATIONS = 2 * MAX_KDF_ITERATIONS
# Microseconds of derivation one request may run, over all its passwords and encrypted objects, at the costs of
# ``pkcs12_layers``: each derivation of a PKCS#12 runs here, then in the library
MAX_DERIVATION_COST = 2_100_000
TOO_LONG = ('Password not tried: the key derivations of this request would take more than about 2 seconds in all; '
            'import this file alone, or export it again with fewer iterations')
# Containers and bags of the PKCS#12 files of one request
MAX_REQUEST_PARTS = 5 * pkcs12_layers.MAX_PARTS
# Encrypted keys of PKCS#12 files whose derivation one request may price
MAX_PRICED_KEYS = 1000
# What one import may hold, the certificates inside a PKCS#7 or a PKCS#12 counted; ``utils.key_cost`` bounds RSA keys
MAX_PRIVATE_KEYS = 1000
MAX_OBJECTS = 5000
TOO_MANY_OBJECTS = f'Too many objects: at most {MAX_OBJECTS} certificates, keys and CSRs at once'
# ``verification_cost`` of the public keys of one import: 5000 RSA-4096, or 625 RSA-16384, with the usual exponent
MAX_VERIFICATION_COST = 40_000
TOO_LARGE_PUBLIC_KEYS = 'The RSA public keys of this import are too large, or have too large an exponent, for one request'

_PBES2 = '1.2.840.113549.1.5.13'
_PBKDF2 = '1.2.840.113549.1.5.12'
_PBMAC1 = '1.2.840.113549.1.5.14'
_SCRYPT = '1.3.6.1.4.1.11591.4.11'
# PBES1 (RFC 8018) and PKCS#12 PBE (RFC 7292) parameters: SEQUENCE { salt, iterations }
_SALT_ITERATIONS_ARCS = ('1.2.840.113549.1.5.', '1.2.840.113549.1.12.1.')
_SEALED_PEM = re.compile(rb'-----BEGIN\s+ENCRYPTED\s+PRIVATE\s+KEY-----([A-Za-z0-9+/=\s]+)-----END')


class PasswordNotTried(Exception):
    """An encrypted object no password was tried on; the message says why."""


class Attempts:
    """What is left to one request: key derivations, their cost, that of its private keys, its objects."""

    def __init__(self, left: int = MAX_PASSWORD_ATTEMPTS, use: str = STORED):
        self.left, self.derivation_cost = left, MAX_DERIVATION_COST
        self.priced, self.objects, self.parts = MAX_PRICED_KEYS, MAX_OBJECTS, MAX_REQUEST_PARTS
        self.keys, self.verifications = KeyBudget(use), MAX_VERIFICATION_COST

    def spend(self, count: int = 1) -> None:
        """Spend *count* derivations, or none and refuse when fewer are left."""
        if count > self.left:
            raise PasswordNotTried(NOT_TRIED)
        self.left -= count
        give_turn()

    def spend_cost(self, cost: float, then: float = 0) -> None:
        """Spend the *cost* of derivations before they run, or nothing and refuse when less is left for them
        and for those that follow them (*then*, not spent yet)."""
        if cost + then > self.derivation_cost:
            raise PasswordNotTried(TOO_LONG)
        self.derivation_cost -= cost

    def spend_parts(self, count: int) -> None:
        if count > self.parts:
            raise RequestTooCostly(f'Too many containers and bags in the PKCS#12 files: at most {MAX_REQUEST_PARTS}')
        self.parts -= count

    def price(self, count: int) -> None:
        if count > self.priced:
            raise PasswordNotTried(NOT_TRIED)
        self.priced -= count

    def one_object(self, holder=None) -> None:
        """Count one object, and what the signatures checked with its key cost when it is a certificate or a CSR."""
        if not self.objects:
            raise RequestTooCostly(TOO_MANY_OBJECTS)
        self.objects -= 1
        self.verifications -= verification_cost(holder) if holder is not None else 0
        if self.verifications < 0:
            raise RequestTooCostly(TOO_LARGE_PUBLIC_KEYS)


def _is_wrong_password(exc: Exception) -> bool:
    """pyca's ValueError for an encrypted key the password does not open."""
    return 'password' in str(exc).lower()


def _sealed_algorithm(der: bytes) -> Optional[bytes]:
    """DER of the encryptionAlgorithm of an EncryptedPrivateKeyInfo (RFC 5958), None for anything else."""
    from pyasn1.codec.ber import decoder
    from pyasn1.codec.der import encoder
    from pyasn1_modules import rfc5958
    try:
        info, rest = decoder.decode(der, asn1Spec=rfc5958.EncryptedPrivateKeyInfo())
    except Exception:
        return None
    return None if rest else encoder.encode(info['encryptionAlgorithm'])


def _is_encrypted_pkcs8(der: bytes) -> bool:
    """Whether *der* is an EncryptedPrivateKeyInfo, as 'ENCRYPTED' tells a PEM block."""
    return _sealed_algorithm(der) is not None


def _sealed_key_algorithm(data) -> Optional[bytes]:
    """``_sealed_algorithm`` of an encrypted PKCS#8 given as PEM or DER."""
    raw = data.encode() if isinstance(data, str) else bytes(data)
    match = _SEALED_PEM.search(raw)
    if match:
        try:
            raw = base64.b64decode(b''.join(match.group(1).split()))
        except Exception:
            return None
    elif raw.lstrip().startswith(b'-----'):
        return None
    return _sealed_algorithm(raw)


# A PEM block encrypted as RFC 1421 says (one MD5 round derives its key), as `openssl rsa -aes256` writes
_PEM_ENCRYPTED = re.compile(r'Proc-Type:\s*4\s*,\s*ENCRYPTED')
_SEALED_LABEL = re.compile(rb'BEGIN\s+ENCRYPTED\s+PRIVATE\s+KEY')

# Every PEM header, whatever its label: each one gives an object, an error or a warning (#482)
_PEM_BEGIN = re.compile(r'-----BEGIN\s+(?!\s)([^\r\n]*?)-----')
_PEM_END = re.compile(r'-----END\s+(?!\s)([^\r\n]*?)-----')
# The end of a BEGIN line and the blank lines after it, matched one way only: a body that may start
# with a blank line is tried again from each of them, which is quadratic
_OPENED = r'-----(?:[^\S\n]*\n)+(?![^\S\n]*\n)'
# RFC 1421 header lines; none holds an armour line, or each BEGIN would read all those after it
_HEADERS = r'(?:[A-Za-z][A-Za-z0-9-]*:(?:(?!-----)[^\n])*\n)*'
_READ_LABELS = frozenset({'CERTIFICATE', 'X509 CERTIFICATE', 'X.509 CERTIFICATE', 'TRUSTED CERTIFICATE',
                          'PRIVATE KEY', 'RSA PRIVATE KEY', 'EC PRIVATE KEY', 'ENCRYPTED PRIVATE KEY', 'CERTIFICATE REQUEST', 'NEW CERTIFICATE REQUEST', 'PKCS7'})
# The wrappers the import form puts binary files in
_BINARY_LABELS = frozenset({'PKCS12', 'DER CERTIFICATE', 'DER KEY', 'BINARY DATA'})
_KEY_LABEL = re.compile(r'(?:^|\s)PRIVATE\s+KEY$')
NOTHING_FOUND = 'no certificate, private key, CSR, PKCS#7 or PKCS#12 found'
NOT_BINARY_OBJECT = 'not a certificate, private key, CSR, PKCS#7 or PKCS#12'
PKCS12_NOT_OPENED = 'the PKCS#12 could not be opened with the password given'
PKCS12_NEEDS_PASSWORD = 'the PKCS#12 needs its password'
NOT_IMPORTED = 'is not imported: Smart Import reads certificates, private keys, CSRs, PKCS#7 and PKCS#12'
TRUSTED_UNREAD = ('an OpenSSL TRUSTED CERTIFICATE whose certificate does not decode '
                  'before its trust settings')
LEGACY_LABEL = 'read as CERTIFICATE for backwards compatibility'
NO_TRUST_SETTINGS = 'are not imported: UCM keeps no per-usage trust settings'
UNINSPECTED_KEY = 'Password not tried: the encrypted private key could not be inspected'


def too_many_objects(texts) -> Optional[str]:
    """Why *texts* hold more private keys or PEM blocks than one import reads, else None. Nothing is decoded."""
    blocks = keys = 0
    for text in texts:
        for match in _PEM_BEGIN.finditer(text):
            blocks += 1
            keys += bool(_KEY_LABEL.search(match.group(1)))
    if keys > MAX_PRIVATE_KEYS:
        return f'Too many private keys: at most {MAX_PRIVATE_KEYS} per import'
    if blocks > MAX_OBJECTS:
        return f'Too many PEM blocks: at most {MAX_OBJECTS} per import'
    return None


def _first_der_value(der: bytes) -> bytes:
    """The first DER value of *der*, definite length: the certificate of a TRUSTED CERTIFICATE."""
    if len(der) < 2:
        raise ValueError('Too short')
    count = der[1] & 0x7f if der[1] & 0x80 else 0
    if der[1] == 0x80 or count > 4 or len(der) < 2 + count:
        raise ValueError('Not a definite-length DER value')
    length = int.from_bytes(der[2:2 + count], 'big') if count else der[1]
    return der[:2 + count + length]


def _der_element(buf: bytes, pos: int) -> Tuple[int, int, int]:
    """(tag, value start, value end) of the definite-length DER element at *pos*."""
    if pos + 2 > len(buf):
        raise ValueError('Truncated DER')
    tag, length, pos = buf[pos], buf[pos + 1], pos + 2
    if length & 0x80:
        count = length & 0x7f
        if not 0 < count <= 4 or pos + count > len(buf):
            raise ValueError('Not a definite-length DER value')
        length, pos = int.from_bytes(buf[pos:pos + count], 'big'), pos + count
    if pos + length > len(buf):
        raise ValueError('Truncated DER')
    return tag, pos, pos + length


def _oid_name(body: bytes) -> str:
    """The name of a DER OBJECT IDENTIFIER value, its dotted form when cryptography has none."""
    arcs, value = [], 0
    if not body or body[-1] & 0x80:
        raise ValueError('Bad OBJECT IDENTIFIER')
    for i, byte in enumerate(body):
        if byte == 0x80 and (i == 0 or not body[i - 1] & 0x80):  # a padded subidentifier
            raise ValueError('Bad OBJECT IDENTIFIER')
        value = (value << 7) | (byte & 0x7f)
        if not byte & 0x80:
            arcs.append(value)
            value = 0
    first = min(arcs[0] // 40, 2)
    dotted = '.'.join(map(str, [first, arcs[0] - 40 * first] + arcs[1:]))
    name = getattr(x509.ObjectIdentifier(dotted), '_name', 'Unknown OID')
    return dotted if name == 'Unknown OID' else name


# OpenSSL's X509_CERT_AUX: trust SEQUENCE OF OID, reject [0] SEQUENCE OF OID, alias UTF8String,
# keyid OCTET STRING, other [1] SEQUENCE OF AlgorithmIdentifier, each optional, in that order
_AUX_FIELDS = (0x30, 0xa0, 0x0c, 0x04, 0xa1)


def trust_settings(aux: bytes) -> Tuple[bool, List[str]]:
    """(whether *aux*, what follows the certificate of a TRUSTED CERTIFICATE, holds anything; the uses
    its [0] list rejects). Raises ValueError when it is not an X509_CERT_AUX."""
    if not aux:
        return False, []
    tag, content, end = _der_element(aux, 0)
    if tag != 0x30 or end != len(aux):
        raise ValueError('Not an X509_CERT_AUX')
    rejected, last, pos = [], -1, content
    while pos < end:
        tag, start, stop = _der_element(aux, pos)
        if tag not in _AUX_FIELDS or _AUX_FIELDS.index(tag) <= last:
            raise ValueError('Not an X509_CERT_AUX')
        last = _AUX_FIELDS.index(tag)
        item = start
        while tag in (0x30, 0xa0, 0xa1) and item < stop:
            inner, value, item = _der_element(aux, item)
            if inner != (0x30 if tag == 0xa1 else 0x06):
                raise ValueError('Not an X509_CERT_AUX')
            if tag != 0xa1:
                name = _oid_name(aux[value:item])
                if tag == 0xa0:
                    rejected.append(name)
        if tag == 0x0c:
            aux[start:stop].decode('utf-8')
        pos = stop
    return end > content, rejected


def inspected_key(data, password, attempts: Optional[Attempts] = None):
    """(data, password) to load a key given as PEM or DER with, outside a parse. An encrypted
    PKCS#8 comes back as the DER whose derivation was costed, refused (PasswordNotTried) when too
    costly or unreadable here, or past what *attempts* has left; DER that is not one comes back
    without the password."""
    raw = data.encode() if isinstance(data, str) else bytes(data)
    if not password:
        return raw, None
    if _SEALED_LABEL.search(raw):
        bodies = _SEALED_PEM.findall(raw)
        if len(bodies) != 1 or len(_SEALED_LABEL.findall(raw)) != 1:
            raise PasswordNotTried(UNINSPECTED_KEY)
        try:
            raw = base64.b64decode(b''.join(bodies[0].split()), validate=True)
        except ValueError:
            raise PasswordNotTried(UNINSPECTED_KEY) from None
        if _sealed_algorithm(raw) is None:
            raise PasswordNotTried(UNINSPECTED_KEY)
    elif b'-----BEGIN ' in raw:
        return raw, password  # PEM encryption (RFC 1421) derives with one MD5 round
    sealed = _sealed_algorithm(raw)
    if sealed is None:
        return raw, None
    refusal = kdf_refusal(sealed)
    if refusal:
        raise PasswordNotTried(refusal)
    (attempts or Attempts()).spend_cost(pkcs12_layers.opening_cost(sealed)[0])
    return raw, password


def open_pkcs12(data: bytes, password=None):
    """(key, certificate, additional certificates) of a PKCS#12, outside a parse, each derivation
    costed and budgeted as a parse would; PasswordNotTried when one is refused."""
    return _load_pkcs12(data, password, Attempts())


def kdf_refusal(algorithm_der: bytes) -> Optional[str]:
    """Why the key derivation an AlgorithmIdentifier names is too costly to run, else None."""
    return _kdf_cost(algorithm_der)[1]


def _kdf_cost(algorithm_der: bytes) -> Tuple[int, Optional[str]]:
    """(iterations, refusal) of the key derivation an AlgorithmIdentifier names; a scrypt counts N*r*p, about as long.
    Parameters this cannot read cost 0: they are left to pyca, which reads them before deriving."""
    from pyasn1.codec.ber import decoder
    from pyasn1.codec.der import encoder
    from pyasn1_modules import rfc5280, rfc7292, rfc7914, rfc8018
    iterations = 0
    try:
        alg, _ = decoder.decode(algorithm_der, asn1Spec=rfc5280.AlgorithmIdentifier())
        oid = str(alg['algorithm'])
        params = bytes(alg['parameters']) if alg['parameters'].isValue else b''
        if oid in (_PBES2, _PBMAC1):
            spec = rfc8018.PBES2_params() if oid == _PBES2 else rfc8018.PBMAC1_params()
            return _kdf_cost(encoder.encode(decoder.decode(params, asn1Spec=spec)[0]['keyDerivationFunc']))
        if oid == _SCRYPT:
            p = decoder.decode(params, asn1Spec=rfc7914.Scrypt_params())[0]
            n, block, parallel = (int(p[k]) for k in ('costParameter', 'blockSize', 'parallelizationParameter'))
            if pkcs12_layers.scrypt_refused(n, block, parallel):
                return 0, f'Key derivation refused: scrypt with N={n} costs more than this instance runs'
            return n * block * parallel, None
        elif oid == _PBKDF2:
            iterations = int(decoder.decode(params, asn1Spec=rfc8018.PBKDF2_params())[0]['iterationCount'])
        elif oid.startswith(_SALT_ITERATIONS_ARCS):
            iterations = int(decoder.decode(params, asn1Spec=rfc7292.Pkcs_12PbeParams())[0]['iterations'])
    except Exception:
        pass
    if iterations > MAX_KDF_ITERATIONS:
        return iterations, f'Key derivation refused: {iterations} iterations, at most {MAX_KDF_ITERATIONS} are run'
    return iterations, None


def _pkcs12_algorithms(data: bytes) -> Tuple[int, List[bytes]]:
    """(iterations of the MAC, the algorithms readable without the password) of a PKCS#12; (0, []) if unreadable."""
    from asn1crypto import core
    from asn1crypto import pkcs12 as asn1_pkcs12
    try:
        pfx = asn1_pkcs12.Pfx.load(bytes(data))
        algorithms, mac_iterations = [], 0
        mac = pfx['mac_data']
        if not isinstance(mac, core.Void):
            mac_iterations = mac['iterations'].native
            algorithms.append(mac['mac']['digest_algorithm'].dump())
        for info in pfx.authenticated_safe:
            kind = info['content_type'].native
            if kind == 'encrypted_data':
                algorithms.append(
                    info['content']['encrypted_content_info']['content_encryption_algorithm'].dump())
            elif kind == 'data':
                algorithms += pkcs12_layers.shrouded_algorithms(info['content'].native)
    except Exception:
        return 0, []
    return mac_iterations, algorithms


def pkcs12_kdf_refusal(data: bytes, inside=(), attempts: Optional[Attempts] = None) -> Optional[str]:
    """``kdf_refusal`` for the MAC of a PKCS#12, the encryptions readable without its password and those
    *inside* its opened layers, then for all of them together."""
    mac_iterations, algorithms = _pkcs12_algorithms(data)
    if attempts:
        attempts.price(len(algorithms) + len(inside))
    if mac_iterations > MAX_KDF_ITERATIONS:
        return (f'Key derivation refused: a PKCS#12 MAC of {mac_iterations} iterations, '
                f'at most {MAX_KDF_ITERATIONS} are run')
    algorithms += inside
    refusal = next((r for r in map(kdf_refusal, algorithms) if r), None)
    total = mac_iterations + sum(_kdf_cost(a)[0] for a in algorithms)
    if refusal is None and total > MAX_PKCS12_ITERATIONS:
        return (f'Key derivation refused: a PKCS#12 of {total} iterations in all, '
                f'at most {MAX_PKCS12_ITERATIONS} are run')
    return refusal


def _password_failed(exc: Exception, data: bytes) -> bool:
    """A wrong password can also unpad by chance: a decoding failure on an encrypted key is the password's."""
    return _is_wrong_password(exc) or _is_encrypted_pkcs8(data)


def _candidates(password) -> List[Optional[bytes]]:
    """The passwords to try in turn: one, or several (the import form's per-file ones); [None] for none."""
    values = [password] if password is None or isinstance(password, (str, bytes)) else list(password)
    out: List[Optional[bytes]] = []
    for value in values:
        raw = value.encode() if isinstance(value, str) else value
        if raw and raw not in out:
            out.append(raw)
    return out or [None]


def _load_key(data, password, attempts: Attempts):
    """load_private_key_any with each candidate password; the last failure when none opens the key.
    Each password tried on an encrypted key spends an attempt; a key that is not encrypted, none."""
    sealed = _sealed_key_algorithm(data)
    if sealed is None and not _PEM_ENCRYPTED.search(data if isinstance(data, str) else bytes(data).decode('latin-1')):
        return load_private_key_any(data, password=None, budget=attempts.keys)
    candidates = _candidates(password)
    if sealed is not None and candidates[0] is not None and (refusal := kdf_refusal(sealed)):
        raise PasswordNotTried(refusal)
    cost = pkcs12_layers.opening_cost(sealed)[0] if sealed is not None else 0
    failure = None
    for pwd in candidates:
        if pwd is not None:
            attempts.spend()
            attempts.spend_cost(cost)
        try:
            return load_private_key_any(data, password=pwd, budget=attempts.keys)
        except (*_THROUGH, MalformedKey):
            raise
        except (TypeError, ValueError) as e:
            failure = e
    raise failure


def _both_costs(sealed) -> Tuple[float, float]:
    """(the cost here, the cost in the library) of opening each (algorithm, ciphertext) with one secret."""
    costs = [pkcs12_layers.opening_cost(algorithm.dump(), len(content.native or b'')) for algorithm, content in sealed]
    return sum(here for here, _ in costs), sum(library for _, library in costs)


def _spend_pkcs12_key(sealed, bare, password, attempts: Attempts) -> None:
    """Price the private key pyca loads with a PKCS#12, in a call nothing interrupts: the costliest one it holds."""
    ders = [key.untag().dump() for key in bare]
    for key in sealed:
        try:
            ders.append(pkcs12_layers.open_key(key, password))
        except pkcs12_layers.WrongPassword:  # nor does pyca open it
            continue
        except pkcs12_layers.LayerUnsupported:
            raise PasswordNotTried(UNINSPECTED_KEY) from None
    try:
        attempts.keys.spend(max((price_private_key(der, primes=True) for der in ders), default=0))
    except (MalformedKey, RequestTooCostly):
        raise
    except (UnsupportedAlgorithm, ValueError) as e:  # nor would the library load it
        raise UnsupportedForKeyAlgorithm(UNREADABLE_KEY, export_format='PKCS#12') from e


def _load_pkcs12(data: bytes, password, attempts: Attempts):
    """load_key_and_certificates with each candidate password; the last failure when none opens it.
    The MAC, the encryptedData layers and the keys are opened here first, so what pyca derives and
    loads is priced before it runs; every derivation spends an attempt, those of the keys here excepted."""
    from asn1crypto import pkcs12 as asn1_pkcs12
    if not looks_like_pkcs12(data):  # pyca would refuse it before deriving anything
        raise ValueError('Not a PKCS#12')
    try:
        pfx = asn1_pkcs12.Pfx.load(bytes(data))
        attempts.spend_parts(pkcs12_layers.count_parts(pfx))  # an unreadable AuthenticatedSafe refuses here
    except RequestTooCostly:
        raise
    except Exception as e:  # noqa: BLE001
        raise ValueError('Unreadable PKCS#12') from e
    refusal = pkcs12_kdf_refusal(data, (), attempts)
    if refusal:
        raise PasswordNotTried(refusal)
    try:
        layers, library_layers = _both_costs(
            (layer['content_encryption_algorithm'], layer['encrypted_content'])
            for layer in pkcs12_layers.encrypted_layers(pfx))
        mac, library_mac = pkcs12_layers.mac_cost(pfx)
        plain = pkcs12_layers.plain_safe_contents(pfx)
        sealed, bare = _keys_in(plain)
    except pkcs12_layers.LayerUnsupported as e:
        raise PasswordNotTried(str(e)) from e
    except Exception as e:  # noqa: BLE001  # bags that cannot be inspected are not handed on
        raise ValueError('Unreadable PKCS#12 bags') from e
    failure = None
    for pwd in _candidates(password):
        try:
            # the MAC, tried without then with an empty password when none is given; the layers without a MAC
            tries = 1 if pwd else 2
            # and what follows a good password: the layers after a MAC here, then all of it in the library
            rest = (layers if mac else 0) + library_mac * tries + library_layers
            attempts.spend_cost((mac or layers) * tries, then=rest + sum(_both_costs(
                (key['encryption_algorithm'], key['encrypted_data']) for key in sealed)))
            opened = pkcs12_layers.open_pfx(pfx, pwd, attempts.spend)
            more_sealed, more_bare = _keys_in(opened.contents)
        except pkcs12_layers.LayerUnsupported as e:
            raise PasswordNotTried(str(e)) from e
        except pkcs12_layers.WrongPassword as e:
            failure = e
            continue
        inside = [key['encryption_algorithm'].dump() for key in more_sealed]
        refusal = pkcs12_kdf_refusal(data, inside, attempts)
        if refusal:
            raise PasswordNotTried(refusal)
        shrouded = [(key['encryption_algorithm'], key['encrypted_data']) for key in sealed + more_sealed]
        attempts.spend(opened.derivations + sum(pkcs12_layers.derivations(algorithm) for algorithm, _ in shrouded))
        attempts.spend_parts(opened.parts)
        attempts.spend_cost(rest + sum(_both_costs(shrouded)))
        _spend_pkcs12_key(sealed + more_sealed, bare + more_bare, pwd, attempts)
        try:
            return load_key_and_certificates(data, pwd)
        except FipsRestricted:
            raise
        except Exception as e:  # noqa: BLE001  # the next password may open it
            failure = e
    raise failure


def _keys_in(all_contents) -> Tuple[list, list]:
    """(the shrouded, the bare) private key bags of SafeContents."""
    return tuple([key for contents in all_contents for key in pkcs12_layers.sealed_keys(contents, kinds=(kind,))]
                 for kind in ('pkcs8_shrouded_key_bag', 'key_bag'))


class ObjectType(Enum):
    CERTIFICATE = "certificate"
    PRIVATE_KEY = "private_key"
    CSR = "csr"
    PUBLIC_KEY = "public_key"
    UNKNOWN = "unknown"


class ImportParts(tuple):
    """The (file name or None, text) files of one import form, told apart from a single content by
    their type: a list sent as `content` is never read as parts. ``problems`` holds what the
    archives of the form left out, reported before what the parse could not read."""
    problems: Tuple[Tuple[str, str], ...] = ()


@dataclass
class ParsedObject:
    """Represents a detected cryptographic object"""
    type: ObjectType
    raw_pem: str = ""
    raw_der: bytes = b""
    spki: bytes = b""  # the public key, in the one encoding keys are matched on; empty for a sealed key
    index: int = 0  # Position in input
    
    # Certificate-specific
    subject: str = ""
    issuer: str = ""
    # Read on the loaded x509.Name: its RFC 4514 string may not parse back
    subject_cn: Optional[str] = None
    issuer_cn: Optional[str] = None
    serial_number: str = ""
    not_before: Optional[str] = None
    not_after: Optional[str] = None
    is_ca: bool = False
    key_cert_sign: bool = False
    is_self_signed: bool = False
    san_dns: List[str] = field(default_factory=list)
    san_ip: List[str] = field(default_factory=list)
    san_email: List[str] = field(default_factory=list)
    san_uri: List[str] = field(default_factory=list)
    ski: Optional[str] = None  # Subject Key Identifier (hex)
    aki: Optional[str] = None  # Authority Key Identifier (hex)
    
    # Key-specific
    key_algorithm: str = ""
    key_size: Optional[int] = 0  # None for a post-quantum key
    is_encrypted: bool = False
    error: Optional[str] = None  # why a key that was read cannot be used
    loaded_key: Any = field(default=None, repr=False)  # the key itself, so that nothing loads it again
    
    # Matching info (filled by matcher)
    matched_cert_index: Optional[int] = None
    matched_key_index: Optional[int] = None
    
    # Chain info (filled by chain_builder)
    chain_position: str = ""  # "leaf", "intermediate", "root"
    chain_depth: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type.value,
            "index": self.index,
            "subject": self.subject,
            "issuer": self.issuer,
            "serial_number": self.serial_number,
            "not_before": self.not_before,
            "not_after": self.not_after,
            "is_ca": self.is_ca,
            "key_cert_sign": self.key_cert_sign,
            "is_self_signed": self.is_self_signed,
            "san_dns": self.san_dns,
            "san_ip": self.san_ip,
            "san_email": self.san_email,
            "san_uri": self.san_uri,
            "key_algorithm": self.key_algorithm,
            "key_size": self.key_size,
            "is_encrypted": self.is_encrypted,
            "error": self.error,
            "matched_cert_index": self.matched_cert_index,
            "matched_key_index": self.matched_key_index,
            "chain_position": self.chain_position,
            "chain_depth": self.chain_depth,
        }


class SmartParser:
    """
    Intelligent parser that detects and extracts cryptographic objects
    from any input format.
    """
    
    # PEM patterns
    # RFC 7468 5.1: X509 and X.509 CERTIFICATE are read only as its backwards-compatibility exception,
    # with a warning; TRUSTED CERTIFICATE is OpenSSL's certificate followed by its trust settings.
    # The END label repeats the BEGIN one, or the block is not read.
    PEM_CERT_PATTERN = re.compile(
        r'-----BEGIN\s+(?P<label>(X509\s+|X\.509\s+|TRUSTED\s+)?CERTIFICATE)' + _OPENED +
        r'([A-Za-z0-9+/=\s]+)'
        r'-----END\s+(?P=label)-----',
        re.MULTILINE
    )
    
    PEM_KEY_PATTERNS = [
        # RFC 1421 encryption puts Proc-Type and DEK-Info header lines before the base64
        re.compile(r'-----BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY' + _OPENED + r'(' + _HEADERS + r'[A-Za-z0-9+/=\s]+)-----END\s+(?:RSA\s+)?PRIVATE\s+KEY-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+EC\s+PRIVATE\s+KEY' + _OPENED + r'(' + _HEADERS + r'[A-Za-z0-9+/=\s]+)-----END\s+EC\s+PRIVATE\s+KEY-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+ENCRYPTED\s+PRIVATE\s+KEY' + _OPENED + r'([A-Za-z0-9+/=\s]+)-----END\s+ENCRYPTED\s+PRIVATE\s+KEY-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+PRIVATE\s+KEY' + _OPENED + r'([A-Za-z0-9+/=\s]+)-----END\s+PRIVATE\s+KEY-----', re.MULTILINE),
    ]
    
    PEM_CSR_PATTERNS = [
        re.compile(r'-----BEGIN\s+CERTIFICATE\s+REQUEST' + _OPENED + r'([A-Za-z0-9+/=\s]+)-----END\s+CERTIFICATE\s+REQUEST-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+NEW\s+CERTIFICATE\s+REQUEST' + _OPENED + r'([A-Za-z0-9+/=\s]+)-----END\s+NEW\s+CERTIFICATE\s+REQUEST-----', re.MULTILINE),
    ]
    
    PEM_PKCS7_PATTERN = re.compile(
        r'-----BEGIN\s+PKCS7' + _OPENED + r'([A-Za-z0-9+/=\s]+)-----END\s+PKCS7-----',
        re.MULTILINE
    )

    def __init__(self, shared_budget: bool = False, use: str = STORED):
        # shared_budget: every parse() of this parser draws on one budget (one request, several parses)
        # use: what becomes of the private keys (``utils.key_cost``)
        self._shared, self.use = shared_budget, use
        self._attempts = Attempts(use=use)

    def parse(self, content: str | bytes, password=None) -> List[ParsedObject]:
        """
        Parse any input and return list of detected objects.

        Args:
            content: PEM string, DER bytes, or base64-encoded data
            password: Optional password for encrypted keys/PKCS12, or a list of them tried in turn;
                at most MAX_PASSWORD_ATTEMPTS tries on encrypted objects per call, or per parser
                built with ``shared_budget``

        Returns:
            List of ParsedObject instances; what gave none is in ``problems``
        """
        return self.parse_parts([(None, content)], password)

    def parse_parts(self, parts, password=None) -> List[ParsedObject]:
        """``parse`` of each (file name or None, content) in turn, under one password budget.
        ``problems`` lists ('error' or 'warning', message) for each block or part that gave no object."""
        if not self._shared:
            self._attempts = Attempts(use=self.use)
        # The format probes below swallow their errors: an unreadable certificate is raised once they are done
        self._unreadable: List[UnreadableCertificate] = []
        self.problems: List[Tuple[str, str]] = list(getattr(parts, 'problems', ()))
        self._trust_settings = 0
        objects: List[ParsedObject] = []
        for name, content in parts:
            self._read_at: Dict[int, None] = {}
            self._reasons: Dict[int, str] = {}
            self._notes: Dict[int, Any] = {}
            self._reason: Optional[str] = None
            found = self._parse_content(content, password)
            self.problems.extend(self._unread(name, found))
            for obj in found:
                obj.index = len(objects)
                objects.append(obj)
        if self._trust_settings:
            # One line for every block whose settings reject nothing: a system bundle carries them on each
            count = self._trust_settings
            self.problems.append(('warning', f"The trust settings of {count} TRUSTED CERTIFICATE "
                                             f"block{'s' if count > 1 else ''} {NO_TRUST_SETTINGS}"))
        if self._unreadable:
            raise self._unreadable[0]
        return objects

    def _read(self, position: int, found) -> None:
        """Record that the block at *position* gave *found* (objects, or None when it gave none)."""
        give_turn()
        if found:
            self._read_at[position] = None
        elif self._reason:
            self._reasons[position] = self._reason
        self._reason = None

    def _unread(self, name: Optional[str], objects: List[ParsedObject]) -> List[Tuple[str, str]]:
        """The errors and warnings of one part: its blocks that gave no object, or the part itself."""
        problems = []
        begins = list(_PEM_BEGIN.finditer(self._text))
        for n, match in enumerate(begins, 1):
            label = ' '.join(match.group(1).split())
            where = f'{name}, block {n} ({label})' if name else f'Block {n} ({label})'
            if match.start() in self._read_at:
                note = self._notes.get(match.start())
                if note:
                    problems.append(('warning', note(where, f'{name}, block {n}' if name else f'block {n}')))
                continue
            reason = self._reasons.get(match.start()) or self._label_mismatch(match, begins[n:n + 1], label)
            if label in _BINARY_LABELS:
                where = name or f'Block {n} (binary content)'
                problems.append(('error', f'{where} could not be read: {reason or NOT_BINARY_OBJECT}'))
                continue
            if label in _READ_LABELS:
                problems.append(('error', f'{where} could not be read' + (f': {reason}' if reason else '')))
            else:
                problems.append(('warning', f'{where} {NOT_IMPORTED}'))
        if not objects and not any(kind == 'error' for kind, _ in problems):
            found = self._reason or NOTHING_FOUND
            problems.append(('error', f'{name}: {found}' if name else found[0].upper() + found[1:]))
        return problems

    def _label_mismatch(self, begin, following, label: str) -> Optional[str]:
        """Why a block is unread when its END line, before the next BEGIN, names another label."""
        stop = following[0].start() if following else len(self._text)
        end = _PEM_END.search(self._text, begin.end(), stop)
        # Raw text, as PEM_CERT_PATTERN's backreference compares it (spacing included)
        if end and end.group(1) != begin.group(1):
            return f"its BEGIN and END labels differ (END {' '.join(end.group(1).split())})"
        return None

    def _parse_content(self, content: str | bytes, password=None) -> List[ParsedObject]:
        objects: List[ParsedObject] = []

        self._text = ''
        # Convert bytes to string if needed (for PEM detection)
        if isinstance(content, bytes):
            # Try to decode as UTF-8 for PEM, otherwise treat as DER
            try:
                content_str = content.decode('utf-8')
            except UnicodeDecodeError:
                # Binary data - try DER/PKCS12
                return self._parse_binary(content, password)
        else:
            content_str = content
        content_str = content_str.lstrip('\ufeff')
        self._text = content_str
        
        # Check for pseudo-PEM wrappers for binary data (from frontend)
        objects.extend(self._parse_pseudo_pem_binary(content_str, password))
        
        # Check if it's base64-encoded binary
        if self._looks_like_base64(content_str) and '-----BEGIN' not in content_str:
            try:
                decoded = base64.b64decode(content_str)
                return self._parse_binary(decoded, password)
            except _THROUGH:
                raise
            except Exception:
                pass
        
        # Parse PEM content
        objects.extend(self._parse_pem_certificates(content_str))
        objects.extend(self._parse_pem_keys(content_str, password))
        objects.extend(self._parse_pem_csrs(content_str))
        objects.extend(self._parse_pem_pkcs7(content_str))
        
        # Re-index objects by their position in the original content
        objects.sort(key=lambda o: o.index)
        for i, obj in enumerate(objects):
            obj.index = i
            
        return objects
    
    def _parse_pseudo_pem_binary(self, content: str, password=None) -> List[ParsedObject]:
        """Parse pseudo-PEM wrapped binary data (PKCS12, DER) from frontend uploads"""
        objects: List[ParsedObject] = []
        readers = (
            (r'PKCS12', self._parse_pkcs12),
            (r'DER\s+CERTIFICATE', lambda data, _password: self._parse_der_cert(data)),
            (r'DER\s+KEY', self._parse_der_key),
            (r'BINARY\s+DATA', self._parse_binary),
        )
        for label, reader in readers:
            pattern = re.compile(
                rf'-----BEGIN\s+{label}' + _OPENED + rf'([A-Za-z0-9+/=\s]+)-----END\s+{label}-----', re.MULTILINE)
            for match in pattern.finditer(content):
                found = None
                try:
                    found = reader(base64.b64decode(''.join(match.group(1).split())), password)
                except _THROUGH:
                    raise
                except Exception:
                    pass
                found = [found] if isinstance(found, ParsedObject) else found or []
                for obj in found:  # in the order of the content, after the objects before the block
                    obj.index += match.start()
                self._read(match.start(), found)
                objects.extend(found)
        return objects
    
    def _looks_like_base64(self, content: str) -> bool:
        """Check if content looks like base64-encoded data"""
        clean = content.strip().replace('\n', '').replace('\r', '')
        if len(clean) < 20:
            return False
        # Base64 pattern: only alphanumeric, +, /, = and length multiple of 4
        if re.match(r'^[A-Za-z0-9+/]+={0,2}$', clean):
            return len(clean) % 4 == 0
        return False
    
    def _parse_binary(self, data: bytes, password=None) -> List[ParsedObject]:
        """Parse binary data (DER, PKCS12, PKCS7)"""
        objects: List[ParsedObject] = []
        
        # Try PKCS12 first (most common binary format)
        refuse_pkcs12_import(data)
        try:
            private_key, cert, additional_certs = _load_pkcs12(data, password, self._attempts)
            
            idx = 0
            if cert:
                obj = self._parse_x509_cert(cert)
                obj.index = idx
                objects.append(obj)
                idx += 1
                
            if private_key:
                obj = self._parse_private_key(private_key)
                obj.index = idx
                objects.append(obj)
                idx += 1
                
            if additional_certs:
                for add_cert in additional_certs:
                    obj = self._parse_x509_cert(add_cert)
                    obj.index = idx
                    objects.append(obj)
                    idx += 1
                    
            if objects:
                return objects
        except _THROUGH:
            raise
        except MalformedKey as e:
            return [self._malformed_der_key(data, e)]
        except PasswordNotTried as e:
            return [self._sealed_der_key(data, str(e))]
        except pkcs12_layers.WrongPassword:
            self._reason = PKCS12_NOT_OPENED if _candidates(password)[0] else PKCS12_NEEDS_PASSWORD
        except Exception:
            pass

        # Try DER certificate
        not_der = None
        try:
            cert = x509.load_der_x509_certificate(data, default_backend())
            obj = self._parse_x509_cert(cert)
            obj.raw_der = data
            return [obj]
        except _THROUGH:
            raise
        except Exception as e:  # said only when nothing else reads the bytes
            not_der = not_der_reason(e, labelled=False)
        
        # Try DER private key
        try:
            key = _load_key(data, password, self._attempts)
            obj = self._parse_private_key(key)
            obj.raw_der = data
            return [obj]
        except _THROUGH:
            raise
        except MalformedKey as e:
            return [self._malformed_der_key(data, e)]
        except PasswordNotTried as e:
            return [self._sealed_der_key(data, str(e))]
        except ValueError as e:
            if _candidates(password)[0] and _password_failed(e, data):
                return [self._sealed_der_key(data)]
        except Exception:
            pass
        
        # Try DER CSR, kept as PEM as the import reads it
        try:
            csr = x509.load_der_x509_csr(data, default_backend())
            return [self._csr_object(csr, csr.public_bytes(serialization.Encoding.PEM).decode())]
        except _THROUGH:
            raise
        except Exception:
            pass

        # Try PKCS7
        try:
            certs = pkcs7.load_der_pkcs7_certificates(data)
            for i, cert in enumerate(certs):
                obj = self._parse_x509_cert(cert)
                obj.index = i
                objects.append(obj)
            if objects:
                return objects
        except _THROUGH:
            raise
        except Exception:
            pass

        if not objects and not_der and not self._reason:
            self._reason = not_der
        return objects
    
    def _parse_pem_certificates(self, content: str) -> List[ParsedObject]:
        """Extract all PEM certificates"""
        objects = []
        for match in self.PEM_CERT_PATTERN.finditer(content):
            pem_block = match.group(0)
            legacy = (match.group(2) or '').strip()
            try:
                if legacy:
                    der = base64.b64decode(''.join(match.group(3).split()))
                    first = _first_der_value(der) if legacy == 'TRUSTED' else der
                    cert = x509.load_der_x509_certificate(first, default_backend())
                    pem_block = cert.public_bytes(serialization.Encoding.PEM).decode()
                else:
                    cert = x509.load_pem_x509_certificate(pem_block.encode(), default_backend())
            except Exception as e:
                reason = not_der_reason(e)
                if legacy == 'TRUSTED':
                    reason = f'{TRUSTED_UNREAD} ({reason})' if reason else TRUSTED_UNREAD
                if reason:
                    self._reason = reason
                    self._read(match.start(), None)
                continue
            try:
                obj = self._parse_x509_cert(cert)
            except _THROUGH:
                raise
            except Exception:
                continue
            if legacy == 'TRUSTED':
                self._note_trust_settings(match.start(), der[len(first):], cert)
            elif legacy:
                self._notes[match.start()] = lambda where, place: f'{where} {LEGACY_LABEL}'
            obj.raw_pem = pem_block
            obj.index = match.start()
            objects.append(obj)
            self._read(match.start(), True)
        return objects

    def _note_trust_settings(self, position: int, aux: bytes, cert: x509.Certificate) -> None:
        """Warn of trust settings left behind: named per block when they reject a use or do not decode,
        counted otherwise. The alias is free text from the file and is never repeated."""
        subject = cert.subject.rfc4514_string()
        try:
            present, rejected = trust_settings(aux)
        except ValueError:
            self._notes[position] = lambda where, place: (
                f'The trust settings of {place} ({subject}) could not be decoded and {NO_TRUST_SETTINGS}')
            return
        if rejected:
            uses = ', '.join(rejected)
            self._notes[position] = lambda where, place: (
                f'The trust settings of {place} ({subject}) reject {uses} and {NO_TRUST_SETTINGS}')
        elif present:
            self._trust_settings += 1

    def _parse_pem_keys(self, content: str, password=None) -> List[ParsedObject]:
        """Extract all PEM private keys"""
        objects = []
        seen_positions = set()  # Deduplicate by position
        pwd = _candidates(password)[0]  # whether any password was given
        
        for pattern in self.PEM_KEY_PATTERNS:
            for match in pattern.finditer(content):
                # Skip if we already processed a key at this position
                if match.start() in seen_positions:
                    continue
                seen_positions.add(match.start())
                self._read(match.start(), True)  # read, or shown with its error
                
                pem_block = match.group(0)
                is_encrypted = 'ENCRYPTED' in pem_block
                
                try:
                    key = _load_key(pem_block, password, self._attempts)
                    obj = self._parse_private_key(key)
                    # an encrypted block keeps the decrypted PKCS#8: the importer reads it without a password
                    if not is_encrypted:
                        pem_block = normalize_private_key_pem(pem_block)  # ML-DSA "both" -> seed
                        obj.raw_pem = pem_block
                    obj.index = match.start()
                    obj.is_encrypted = is_encrypted
                    objects.append(obj)
                except _THROUGH:
                    raise
                except MalformedKey as e:
                    objects.append(ParsedObject(
                        type=ObjectType.PRIVATE_KEY, raw_pem=pem_block, index=match.start(),
                        is_encrypted=is_encrypted, key_algorithm="invalid", error=str(e)))
                except Exception as e:
                    # Encrypted without a password, with a wrong one or none tried: the latter two are errors
                    obj = ParsedObject(
                        type=ObjectType.PRIVATE_KEY,
                        raw_pem=pem_block,
                        index=match.start(),
                        is_encrypted=True,
                        key_algorithm="unknown (encrypted)",
                        error=(str(e) if isinstance(e, PasswordNotTried)
                               else WRONG_PASSWORD if pwd and is_encrypted else None),
                    )
                    objects.append(obj)
                    
        return objects
    
    def _parse_pem_csrs(self, content: str) -> List[ParsedObject]:
        """Extract all PEM CSRs"""
        objects = []
        for pattern in self.PEM_CSR_PATTERNS:
            for match in pattern.finditer(content):
                pem_block = match.group(0)
                try:
                    obj = self._csr_object(x509.load_pem_x509_csr(pem_block.encode(), default_backend()), pem_block)
                except _THROUGH:
                    raise
                except Exception:
                    continue
                obj.index = match.start()
                objects.append(obj)
                self._read(match.start(), True)
        return objects

    def _csr_object(self, csr: x509.CertificateSigningRequest, pem_block: str) -> ParsedObject:
        """The CSR object of *csr*, its subject, key and SANs, kept as *pem_block*."""
        if len(csr.tbs_certrequest_bytes) > MAX_CERTIFICATE_BYTES:
            raise RequestTooCostly(f'The CSR cannot be imported: {TOO_LARGE}')
        self._attempts.one_object(csr)
        obj = ParsedObject(
            type=ObjectType.CSR,
            raw_pem=pem_block,
            subject=csr.subject.rfc4514_string(),
            subject_cn=most_specific_common_name(csr.subject),
        )
        obj.key_algorithm, obj.key_size = self._public_key_info(csr)
        obj.spki = self._spki(csr)
        try:
            san_ext = csr_extensions(csr).get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name in san_ext.value:
                if isinstance(name, x509.DNSName):
                    obj.san_dns.append(name.value)
                elif isinstance(name, x509.IPAddress):
                    obj.san_ip.append(str(name.value))
                elif isinstance(name, x509.RFC822Name):
                    obj.san_email.append(name.value)
                elif isinstance(name, x509.UniformResourceIdentifier):
                    obj.san_uri.append(name.value)
        except x509.ExtensionNotFound:
            pass
        return obj
    
    def _parse_pem_pkcs7(self, content: str) -> List[ParsedObject]:
        """Extract certificates from PKCS7 PEM blocks"""
        objects = []
        
        for match in self.PEM_PKCS7_PATTERN.finditer(content):
            pem_block = match.group(0)
            try:
                certs = pkcs7.load_pem_pkcs7_certificates(pem_block.encode())
                for cert in certs:
                    obj = self._parse_x509_cert(cert)
                    obj.index = match.start()
                    objects.append(obj)
                self._read(match.start(), certs)
            except _THROUGH:
                raise
            except Exception:
                continue
                
        return objects
    
    def _parse_x509_cert(self, cert: x509.Certificate) -> ParsedObject:
        """Convert x509.Certificate to ParsedObject"""
        try:
            require_readable_extensions(cert)
        except UnreadableCertificate as e:
            getattr(self, '_unreadable', []).append(e)
            raise
        self._attempts.one_object(cert)
        give_turn()
        obj = ParsedObject(type=ObjectType.CERTIFICATE)
        
        obj.subject = cert.subject.rfc4514_string()
        obj.issuer = cert.issuer.rfc4514_string()
        obj.subject_cn = most_specific_common_name(cert.subject)
        obj.issuer_cn = most_specific_common_name(cert.issuer)
        obj.serial_number = str(cert.serial_number)
        obj.not_before = cert.not_valid_before_utc.isoformat() if hasattr(cert, 'not_valid_before_utc') else cert.not_valid_before.isoformat()
        obj.not_after = cert.not_valid_after_utc.isoformat() if hasattr(cert, 'not_valid_after_utc') else cert.not_valid_after.isoformat()
        
        # Check if CA (BasicConstraints) and CA signing capability (KeyUsage)
        try:
            basic_constraints = cert.extensions.get_extension_for_oid(ExtensionOID.BASIC_CONSTRAINTS)
            obj.is_ca = basic_constraints.value.ca
        except x509.ExtensionNotFound:
            obj.is_ca = False
        try:
            key_usage = cert.extensions.get_extension_for_oid(ExtensionOID.KEY_USAGE)
            obj.key_cert_sign = bool(key_usage.value.key_cert_sign)
        except x509.ExtensionNotFound:
            obj.key_cert_sign = False

        # Signed by its own key: a subordinate may carry its issuer's DN (#475)
        obj.is_self_signed = is_self_signed(cert)
        
        # Extract SANs
        try:
            san_ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name in san_ext.value:
                if isinstance(name, x509.DNSName):
                    obj.san_dns.append(name.value)
                elif isinstance(name, x509.IPAddress):
                    obj.san_ip.append(str(name.value))
                elif isinstance(name, x509.RFC822Name):
                    obj.san_email.append(name.value)
                elif isinstance(name, x509.UniformResourceIdentifier):
                    obj.san_uri.append(name.value)
        except x509.ExtensionNotFound:
            pass
        
        # Extract SKI/AKI for reliable chain matching
        try:
            ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
            obj.ski = ext.value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass
        try:
            ext = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
            if ext.value.key_identifier:
                obj.aki = ext.value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass
        
        # Key info
        obj.key_algorithm, obj.key_size = self._public_key_info(cert)
        obj.spki = self._spki(cert)
        
        # Store PEM
        obj.raw_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
        obj.raw_der = cert.public_bytes(serialization.Encoding.DER)
        
        return obj
    
    def _parse_private_key(self, key) -> ParsedObject:
        """Convert private key to ParsedObject"""
        self._attempts.one_object()
        obj = ParsedObject(type=ObjectType.PRIVATE_KEY, loaded_key=key)
        obj.key_algorithm, obj.key_size = self._get_key_info(key)
        obj.spki = key.public_key().public_bytes(serialization.Encoding.DER,
                                                 serialization.PublicFormat.SubjectPublicKeyInfo)
        give_turn()
        
        # Store PEM, unencrypted
        obj.raw_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        ).decode()
        
        return obj
    
    def _parse_pkcs12(self, data: bytes, password=None) -> List[ParsedObject]:
        """Parse PKCS12 binary data"""
        objects = []
        refuse_pkcs12_import()
        try:
            private_key, cert, additional_certs = _load_pkcs12(data, password, self._attempts)
            
            idx = 0
            if cert:
                obj = self._parse_x509_cert(cert)
                obj.index = idx
                objects.append(obj)
                idx += 1
                
            if private_key:
                obj = self._parse_private_key(private_key)
                obj.index = idx
                objects.append(obj)
                idx += 1
                
            if additional_certs:
                for add_cert in additional_certs:
                    obj = self._parse_x509_cert(add_cert)
                    obj.index = idx
                    objects.append(obj)
                    idx += 1
        except _THROUGH:
            raise
        except MalformedKey as e:
            return [self._malformed_der_key(data, e)]
        except PasswordNotTried as e:
            return [self._sealed_der_key(data, str(e))]
        except pkcs12_layers.WrongPassword:
            self._reason = PKCS12_NOT_OPENED if _candidates(password)[0] else PKCS12_NEEDS_PASSWORD
        except Exception:
            pass
        return objects
    
    def _parse_der_cert(self, data: bytes) -> Optional[ParsedObject]:
        """Parse DER certificate"""
        try:
            cert = x509.load_der_x509_certificate(data, default_backend())
            obj = self._parse_x509_cert(cert)
            obj.raw_der = data
            return obj
        except _THROUGH:
            raise
        except Exception as e:
            self._reason = not_der_reason(e) or self._reason
            return None
    
    def _parse_der_key(self, data: bytes, password=None) -> Optional[ParsedObject]:
        """Parse DER private key"""
        try:
            pwd = _candidates(password)[0]  # whether any password was given
            key = _load_key(data, password, self._attempts)
            obj = self._parse_private_key(key)
            obj.raw_der = data
            return obj
        except _THROUGH:
            raise
        except MalformedKey as e:
            return self._malformed_der_key(data, e)
        except PasswordNotTried as e:
            return self._sealed_der_key(data, str(e))
        except ValueError as e:
            return self._sealed_der_key(data) if pwd and _password_failed(e, data) else None
        except Exception:
            return None

    @staticmethod
    def _sealed_der_key(data: bytes, error: str = WRONG_PASSWORD) -> ParsedObject:
        """An encrypted key, or PKCS#12, left unopened, with the reason."""
        return ParsedObject(type=ObjectType.PRIVATE_KEY, raw_der=data, is_encrypted=True,
                            key_algorithm="unknown (encrypted)", error=error)

    @staticmethod
    def _malformed_der_key(data: bytes, error: MalformedKey) -> ParsedObject:
        """A DER key that was read but cannot be used, kept with its reason."""
        return ParsedObject(type=ObjectType.PRIVATE_KEY, raw_der=data,
                            key_algorithm="invalid", error=str(error))
    
    @staticmethod
    def _spki(cert_or_csr) -> bytes:
        try:
            return comparable_spki(cert_or_csr)
        except Exception:  # noqa: BLE001 - a key nothing here can read matches no private key
            return b''

    def _public_key_info(self, cert_or_csr) -> Tuple[str, Optional[int]]:
        """Algorithm and size of a certificate's or CSR's key; a key pyca cannot load keeps its name or OID."""
        from utils.foreign_algorithms import describe_public_key
        foreign = describe_public_key(cert_or_csr)
        if foreign:
            return foreign['label'], foreign['key_size']
        return self._get_key_info(cert_or_csr.public_key())

    def _get_key_info(self, key) -> Tuple[str, Optional[int]]:
        """Algorithm and size of any key type; a post-quantum key has no size (None)"""
        from cryptography.hazmat.primitives.asymmetric import rsa, ec, ed25519, ed448
        from utils import key_algorithms

        label = key_algorithms.label_for_public_key(key) or key_algorithms.label_for_private_key(key)
        if key_algorithms.is_post_quantum(label):
            return label, None
        if isinstance(key, (rsa.RSAPublicKey, rsa.RSAPrivateKey)):
            return "RSA", key.key_size
        elif isinstance(key, (ec.EllipticCurvePublicKey, ec.EllipticCurvePrivateKey)):
            return f"EC {key.curve.name}", key.key_size
        elif isinstance(key, (ed25519.Ed25519PublicKey, ed25519.Ed25519PrivateKey)):
            return "Ed25519", 256
        elif isinstance(key, (ed448.Ed448PublicKey, ed448.Ed448PrivateKey)):
            return "Ed448", 448
        else:
            return "Unknown", 0

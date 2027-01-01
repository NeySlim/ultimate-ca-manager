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

from fips_mode import FipsRestricted
from utils.certificate_size import MAX_CERTIFICATE_BYTES, TOO_LARGE
from utils.csr_extensions import csr_extensions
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
# Microseconds of derivation one request may run, over all its passwords and encrypted objects, at the costs of
# ``pkcs12_layers``: each derivation of a PKCS#12 runs here, then in the library
MAX_DERIVATION_COST = 2_100_000
TOO_LONG = ('Password not tried: the key derivations of this request would take more than about 2 seconds in all; '
            'import this file alone, or export it again with fewer iterations')
# Containers and bags of the PKCS#12 files of one request
MAX_REQUEST_PARTS = 5 * pkcs12_layers.MAX_PARTS
# Encrypted keys of PKCS#12 files whose derivation one request may price
MAX_PRICED_KEYS = 1000
# What one request may hold, the certificates inside a PKCS#7 or a PKCS#12 counted; ``utils.key_cost`` bounds RSA keys
MAX_OBJECTS = 1000
TOO_MANY_OBJECTS = f'Too many objects: at most {MAX_OBJECTS} certificates, keys and CSRs at once'
# ``verification_cost`` of the public keys of one import: 625 RSA-16384 with the usual exponent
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


_SEALED_LABEL = re.compile(rb'BEGIN\s+ENCRYPTED\s+PRIVATE\s+KEY')
UNINSPECTED_KEY = 'Password not tried: the encrypted private key could not be inspected'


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


def pkcs12_kdf_refusal(data: bytes, attempts: Optional[Attempts] = None) -> Optional[str]:
    """``kdf_refusal`` for the MAC of a PKCS#12 and the encryptions readable without its password."""
    from asn1crypto import core
    from asn1crypto import pkcs12 as asn1_pkcs12
    try:
        pfx = asn1_pkcs12.Pfx.load(bytes(data))
        algorithms = []
        mac = pfx['mac_data']
        if not isinstance(mac, core.Void):
            iterations = mac['iterations'].native
            if iterations > MAX_KDF_ITERATIONS:
                return (f'Key derivation refused: a PKCS#12 MAC of {iterations} iterations, '
                        f'at most {MAX_KDF_ITERATIONS} are run')
            algorithms.append(mac['mac']['digest_algorithm'].dump())
        for info in pfx.authenticated_safe:
            kind = info['content_type'].native
            if kind == 'encrypted_data':
                algorithms.append(
                    info['content']['encrypted_content_info']['content_encryption_algorithm'].dump())
            elif kind == 'data':
                algorithms += pkcs12_layers.shrouded_algorithms(info['content'].native)
    except Exception:
        return None
    if attempts:
        attempts.price(len(algorithms))
    return next((r for r in map(kdf_refusal, algorithms) if r), None)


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
    if sealed is None:
        return load_private_key_any(data, password=None, budget=attempts.keys)
    candidates = _candidates(password)
    if candidates[0] is not None and (refusal := kdf_refusal(sealed)):
        raise PasswordNotTried(refusal)
    cost = pkcs12_layers.opening_cost(sealed)[0]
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
    refusal = pkcs12_kdf_refusal(data, attempts)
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
        attempts.price(len(more_sealed))
        refusal = next((r for key in more_sealed if (r := kdf_refusal(key['encryption_algorithm'].dump()))), None)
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


@dataclass
class ParsedObject:
    """Represents a detected cryptographic object"""
    type: ObjectType
    raw_pem: str = ""
    raw_der: bytes = b""
    index: int = 0  # Position in input
    
    # Certificate-specific
    subject: str = ""
    issuer: str = ""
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
    
    # PEM patterns. The BEGIN line ends at its first newline: a body that may start with a blank line, tried
    # again from each of them, is quadratic
    PEM_CERT_PATTERN = re.compile(
        r'-----BEGIN\s+CERTIFICATE-----[^\S\n]*\n'
        r'([A-Za-z0-9+/=\s]+)'
        r'-----END\s+CERTIFICATE-----',
        re.MULTILINE
    )
    
    PEM_KEY_PATTERNS = [
        re.compile(r'-----BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+(?:RSA\s+)?PRIVATE\s+KEY-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+EC\s+PRIVATE\s+KEY-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+EC\s+PRIVATE\s+KEY-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+ENCRYPTED\s+PRIVATE\s+KEY-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+ENCRYPTED\s+PRIVATE\s+KEY-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+PRIVATE\s+KEY-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+PRIVATE\s+KEY-----', re.MULTILINE),
    ]
    
    PEM_CSR_PATTERNS = [
        re.compile(r'-----BEGIN\s+CERTIFICATE\s+REQUEST-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+CERTIFICATE\s+REQUEST-----', re.MULTILINE),
        re.compile(r'-----BEGIN\s+NEW\s+CERTIFICATE\s+REQUEST-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+NEW\s+CERTIFICATE\s+REQUEST-----', re.MULTILINE),
    ]
    
    PEM_PKCS7_PATTERN = re.compile(
        r'-----BEGIN\s+PKCS7-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+PKCS7-----',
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
            List of ParsedObject instances
        """
        if not self._shared:
            self._attempts = Attempts(use=self.use)
        objects: List[ParsedObject] = []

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
        if content_str.count('-----BEGIN') > MAX_OBJECTS:
            raise RequestTooCostly(TOO_MANY_OBJECTS)
        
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
        
        # PKCS12 pattern
        pkcs12_pattern = re.compile(
            r'-----BEGIN\s+PKCS12-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+PKCS12-----',
            re.MULTILINE
        )
        for match in pkcs12_pattern.finditer(content):
            try:
                b64_data = match.group(1).replace('\n', '').replace('\r', '').replace(' ', '')
                binary_data = base64.b64decode(b64_data)
                objs = self._parse_pkcs12(binary_data, password)
                objects.extend(objs)
            except _THROUGH:
                raise
            except Exception:
                pass
        
        # DER certificate pattern
        der_cert_pattern = re.compile(
            r'-----BEGIN\s+DER\s+CERTIFICATE-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+DER\s+CERTIFICATE-----',
            re.MULTILINE
        )
        for match in der_cert_pattern.finditer(content):
            try:
                b64_data = match.group(1).replace('\n', '').replace('\r', '').replace(' ', '')
                binary_data = base64.b64decode(b64_data)
                obj = self._parse_der_cert(binary_data)
                if obj:
                    objects.append(obj)
            except _THROUGH:
                raise
            except Exception:
                pass
        
        # DER key pattern
        der_key_pattern = re.compile(
            r'-----BEGIN\s+DER\s+KEY-----[^\S\n]*\n([A-Za-z0-9+/=\s]+)-----END\s+DER\s+KEY-----',
            re.MULTILINE
        )
        for match in der_key_pattern.finditer(content):
            try:
                b64_data = match.group(1).replace('\n', '').replace('\r', '').replace(' ', '')
                binary_data = base64.b64decode(b64_data)
                obj = self._parse_der_key(binary_data, password)
                if obj:
                    objects.append(obj)
            except _THROUGH:
                raise
            except Exception:
                pass
        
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
        except Exception:
            pass

        # Try DER certificate
        try:
            cert = x509.load_der_x509_certificate(data, default_backend())
            obj = self._parse_x509_cert(cert)
            obj.raw_der = data
            return [obj]
        except _THROUGH:
            raise
        except Exception:
            pass
        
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
        
        return objects
    
    def _parse_pem_certificates(self, content: str) -> List[ParsedObject]:
        """Extract all PEM certificates"""
        objects = []
        for match in self.PEM_CERT_PATTERN.finditer(content):
            pem_block = match.group(0)
            try:
                cert = x509.load_pem_x509_certificate(pem_block.encode(), default_backend())
                obj = self._parse_x509_cert(cert)
                obj.raw_pem = pem_block
                obj.index = match.start()
                objects.append(obj)
            except _THROUGH:
                raise
            except Exception:
                continue
        return objects
    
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
                
                pem_block = match.group(0)
                is_encrypted = 'ENCRYPTED' in pem_block
                
                try:
                    key = _load_key(pem_block, password, self._attempts)
                    obj = self._parse_private_key(key)
                    # an encrypted block keeps the decrypted PKCS#8: matcher and importer read it without a password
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
                    csr = x509.load_pem_x509_csr(pem_block.encode(), default_backend())
                    if len(csr.tbs_certrequest_bytes) > MAX_CERTIFICATE_BYTES:
                        raise RequestTooCostly(f'The CSR cannot be imported: {TOO_LARGE}')
                    self._attempts.one_object(csr)
                    obj = ParsedObject(
                        type=ObjectType.CSR,
                        raw_pem=pem_block,
                        index=match.start(),
                        subject=csr.subject.rfc4514_string(),
                    )
                    
                    # Extract key info from CSR
                    obj.key_algorithm, obj.key_size = self._public_key_info(csr)
                    
                    # Extract SANs if present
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
                        
                    objects.append(obj)
                except _THROUGH:
                    raise
                except Exception:
                    continue
                    
        return objects
    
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
            except _THROUGH:
                raise
            except Exception:
                continue
                
        return objects
    
    def _parse_x509_cert(self, cert: x509.Certificate) -> ParsedObject:
        """Convert x509.Certificate to ParsedObject"""
        if len(cert.tbs_certificate_bytes) > MAX_CERTIFICATE_BYTES:
            raise RequestTooCostly(f'The certificate cannot be imported: {TOO_LARGE}')
        self._attempts.one_object(cert)
        obj = ParsedObject(type=ObjectType.CERTIFICATE)
        
        obj.subject = cert.subject.rfc4514_string()
        obj.issuer = cert.issuer.rfc4514_string()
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

        # Check if self-signed
        obj.is_self_signed = (obj.subject == obj.issuer)
        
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
        
        # Store PEM
        obj.raw_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
        obj.raw_der = cert.public_bytes(serialization.Encoding.DER)
        
        return obj
    
    def _parse_private_key(self, key) -> ParsedObject:
        """Convert private key to ParsedObject"""
        self._attempts.one_object()
        obj = ParsedObject(type=ObjectType.PRIVATE_KEY, loaded_key=key)
        obj.key_algorithm, obj.key_size = self._get_key_info(key)
        
        # Store PEM (unencrypted for matching)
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
        except Exception:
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

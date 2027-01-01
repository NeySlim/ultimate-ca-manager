"""ACME account keys as JSON Web Keys, and the JWS algorithms they sign with: RSA and EC (RFC 7518),
ML-DSA (RFC 9964). One table and one reader for the ACME server, the proxy, the client and the
administration."""
import base64
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

import fips_mode
from utils import key_algorithms


@dataclass(frozen=True)
class JwsAlgorithm:
    kty: str
    hash: Optional[type] = None   # None when the scheme fixes its own (ML-DSA)
    curve: Optional[str] = None   # pyca name of the one curve an ES algorithm takes (RFC 7518 §3.4)
    crv: Optional[str] = None     # its JWK name
    size: int = 0                 # octets of each coordinate, and of R and of S


# The ML-DSA names are both JWS algorithms (RFC 9964 §5) and key_algorithms labels
ML_DSA_ALGS = ('ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87')

# Asymmetric only (RFC 8555 §6.2): neither 'none' nor a MAC. PS* is left out, no PSS is verified
JWS_ALGORITHMS: Dict[str, JwsAlgorithm] = {
    'RS256': JwsAlgorithm('RSA', hashes.SHA256),
    'RS384': JwsAlgorithm('RSA', hashes.SHA384),
    'RS512': JwsAlgorithm('RSA', hashes.SHA512),
    'ES256': JwsAlgorithm('EC', hashes.SHA256, 'secp256r1', 'P-256', 32),
    'ES384': JwsAlgorithm('EC', hashes.SHA384, 'secp384r1', 'P-384', 48),
    'ES512': JwsAlgorithm('EC', hashes.SHA512, 'secp521r1', 'P-521', 66),
    **{label: JwsAlgorithm('AKP') for label in ML_DSA_ALGS},
}
_ES_BY_CURVE = {spec.curve: name for name, spec in JWS_ALGORITHMS.items() if spec.curve}
_BASE64URL = re.compile(r'[A-Za-z0-9_-]+')


def accepted_algs() -> Tuple[str, ...]:
    """What UCM verifies and signs with now: an ML-DSA one needs a build that has it and, in
    FIPS mode, a module that approves it."""
    fips = fips_mode.enabled()
    return tuple(
        name for name in JWS_ALGORITHMS
        if name not in ML_DSA_ALGS
        or (key_algorithms.get(name) is not None and (not fips or key_algorithms.fips_approved(name))))


def jws_alg_for_key(key) -> Optional[str]:
    """The JWS algorithm UCM uses with a public or private *key*, None when it has none."""
    if isinstance(key, (rsa.RSAPublicKey, rsa.RSAPrivateKey)):
        return 'RS256'
    if isinstance(key, (ec.EllipticCurvePublicKey, ec.EllipticCurvePrivateKey)):
        return _ES_BY_CURVE.get(key.curve.name)
    label = key_algorithms.label_for_public_key(key) or key_algorithms.label_for_private_key(key)
    return label if label in ML_DSA_ALGS else None


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _uint(value: int, size: int = 0) -> str:
    # RFC 7518: the fewest octets for an RSA number, the size of the curve for a coordinate
    return b64url(value.to_bytes(size or (value.bit_length() + 7) // 8, 'big'))


def public_jwk(public_key) -> Dict[str, str]:
    """The public JWK of an RSA, NIST EC or ML-DSA key, its required members only; ValueError
    for any other key."""
    alg = jws_alg_for_key(public_key)
    if alg is None:
        raise ValueError(f'Unsupported ACME account key: {type(public_key).__name__}')
    spec = JWS_ALGORITHMS[alg]
    if spec.kty == 'AKP':
        return {'kty': 'AKP', 'alg': alg, 'pub': b64url(public_key.public_bytes_raw())}
    numbers = public_key.public_numbers()
    if spec.kty == 'RSA':
        return {'kty': 'RSA', 'e': _uint(numbers.e), 'n': _uint(numbers.n)}
    return {'kty': 'EC', 'crv': spec.crv,
            'x': _uint(numbers.x, spec.size), 'y': _uint(numbers.y, spec.size)}


_PRIVATE_MEMBERS = ('d', 'p', 'q', 'dp', 'dq', 'qi', 'oth')  # RFC 7518 §6.2.2 and §6.3.2
PRIVATE_MEMBER = "Invalid JWK: a public key must not carry "


def private_member_error(jwk) -> Optional[str]:
    """Why a key someone presents is refused when it carries part of its private half, or None. Never
    for a stored key: an account of before this rule keeps signing."""
    if not isinstance(jwk, dict):
        return None
    kty = jwk.get('kty')
    for name in ('priv',) if kty == 'AKP' else _PRIVATE_MEMBERS if kty in ('RSA', 'EC') else ():  # RFC 9964 §3
        if name in jwk:
            return f"{PRIVATE_MEMBER}'{name}'"
    return None


def mldsa_public_key(jwk: Dict[str, Any]):
    """The ML-DSA public key of an AKP JWK (RFC 9964 §3); ValueError says what is wrong with it,
    never repeating a member."""
    if 'priv' in jwk:
        raise ValueError("a public key must not carry 'priv'")
    alg, pub = jwk.get('alg'), jwk.get('pub')
    if not isinstance(alg, str) or alg not in ML_DSA_ALGS:
        raise ValueError(f"'alg' must be one of {', '.join(ML_DSA_ALGS)}")
    row = key_algorithms.get(alg)
    if row is None:
        raise ValueError(f'{alg} keys are not available on this server')
    # One spelling per key, or one key would have several thumbprints
    raw = b''
    if isinstance(pub, str) and _BASE64URL.fullmatch(pub) and len(pub) % 4 != 1:
        raw = base64.urlsafe_b64decode(pub + '=' * (-len(pub) % 4))
    if not raw or b64url(raw) != pub:
        raise ValueError("'pub' is not unpadded base64url")
    try:
        return row.public_class.from_public_bytes(raw)
    except ValueError:
        raise ValueError(f"'pub' is not an {alg} public key") from None


def jws_sign(private_key, data: bytes) -> bytes:
    """The JWS signature of *data* under the algorithm of ``jws_alg_for_key``."""
    alg = jws_alg_for_key(private_key)
    if alg is None:
        raise ValueError(f'Unsupported ACME account key: {type(private_key).__name__}')
    spec = JWS_ALGORITHMS[alg]
    if spec.kty == 'AKP':
        return private_key.sign(data)  # pure ML-DSA with an empty context (RFC 9964 §5)
    if spec.kty == 'RSA':
        return private_key.sign(data, padding.PKCS1v15(), spec.hash())
    # R||S and not the DER of X.509 (RFC 7518 §3.4)
    r, s = utils.decode_dss_signature(private_key.sign(data, ec.ECDSA(spec.hash())))
    return r.to_bytes(spec.size, 'big') + s.to_bytes(spec.size, 'big')


def jws_signature_valid(alg: str, public_key, data: bytes, signature: bytes) -> bool:
    """Whether *signature* is the one of *data* under *alg*, by a key of the type *alg* takes."""
    spec = JWS_ALGORITHMS[alg]
    try:
        if spec.kty == 'AKP':
            public_key.verify(signature, data)  # an empty context, so any other one fails
        elif spec.kty == 'RSA':
            public_key.verify(signature, data, padding.PKCS1v15(), spec.hash())
        else:
            # A DER signature is not a JWS one
            if len(signature) != 2 * spec.size:
                return False
            r, s = (int.from_bytes(part, 'big') for part in (signature[:spec.size], signature[spec.size:]))
            public_key.verify(utils.encode_dss_signature(r, s), data, ec.ECDSA(spec.hash()))
    except Exception:
        return False
    return True

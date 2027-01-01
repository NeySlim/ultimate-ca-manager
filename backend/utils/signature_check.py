"""What verifying a signature costs depends on the key, which whoever made it chose: an RSA exponent as long as the
modulus, a DSA modulus of any size. A key outside FIPS 186-5 section 5.1 (RSA, e < 2^256) or FIPS 186-4 section 4.2
(DSA, L at most 3072 and N at most 256) verifies nothing here."""
from typing import Optional

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed448, ed25519, rsa

from utils import key_algorithms
from utils.key_cost import MAX_DSA_ORDER_BITS, MAX_EXPONENT_BITS

MAX_DSA_VERIFIED_BITS = 3072
LARGE_EXPONENT = f'RSA public exponent of more than {MAX_EXPONENT_BITS} bits'
LARGE_DSA = f'DSA key of more than {MAX_DSA_VERIFIED_BITS} bits, or {MAX_DSA_ORDER_BITS} for its subgroup'

# The cost of a verification, an RSA-2048 key with the usual exponent counting 1
_CURVE_COSTS = {'secp224r1': 1.5, 'secp256r1': 1.5, 'secp384r1': 7, 'secp521r1': 7.5}
_DEAREST = 64  # an RSA-16384 key; also a family not listed in ``_cost``


class RefusedKey(InvalidSignature):
    """The public key is not one FIPS 186 allows."""


def key_refusal(public_key) -> Optional[str]:
    """Why *public_key* verifies nothing here, None for an ordinary one."""
    if isinstance(public_key, rsa.RSAPublicKey):
        return LARGE_EXPONENT if public_key.public_numbers().e.bit_length() > MAX_EXPONENT_BITS else None
    if isinstance(public_key, dsa.DSAPublicKey):
        order = public_key.parameters().parameter_numbers().q.bit_length()
        return LARGE_DSA if public_key.key_size > MAX_DSA_VERIFIED_BITS or order > MAX_DSA_ORDER_BITS else None
    return None


def refuse_key(public_key) -> None:
    """Before *public_key* verifies anything."""
    refusal = key_refusal(public_key)
    if refusal:
        raise RefusedKey(refusal)


def _cost(key) -> float:
    if isinstance(key, rsa.RSAPublicKey):
        return (key.key_size / 2048) ** 2 * key.public_numbers().e.bit_length() / 17
    if isinstance(key, dsa.DSAPublicKey):
        return 4.5 * (key.key_size / 2048) ** 2
    if isinstance(key, ec.EllipticCurvePublicKey):
        return _CURVE_COSTS.get(key.curve.name) or 15 * (key.key_size / 512) ** 1.6
    if isinstance(key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
        return 2.5
    if key_algorithms.family_for_public_key(key) == 'ML-DSA':
        return 4
    return _DEAREST


def verification_cost(holder) -> float:
    """What verifying one signature with the key of a certificate or CSR costs; 1 when that key verifies nothing:
    the library cannot load it, or ``key_refusal`` names it."""
    try:
        key = holder.public_key()
    except (UnsupportedAlgorithm, ValueError):
        return 1
    return 1 if key_refusal(key) else _cost(key)


def csr_signature_valid(csr) -> bool:
    """``csr.is_signature_valid``, False for a key that verifies nothing here."""
    return not key_refusal(csr.public_key()) and csr.is_signature_valid


def crl_signature_valid(crl, public_key) -> bool:
    """``crl.is_signature_valid(public_key)``, False for a key that verifies nothing here."""
    return not key_refusal(public_key) and crl.is_signature_valid(public_key)


def verify_directly_issued_by(cert, issuer) -> None:
    """``cert.verify_directly_issued_by(issuer)``, RefusedKey for such an issuer key."""
    refuse_key(issuer.public_key())
    cert.verify_directly_issued_by(issuer)

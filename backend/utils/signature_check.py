"""Verifying a signature with an RSA key costs in proportion to its public exponent, which whoever made the key
chose: one as long as the modulus makes each verification as slow as a signature. FIPS 186-5 (section 5.1) wants
it below 2^256: a key above that verifies nothing here."""
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import rsa

from utils.key_cost import MAX_EXPONENT_BITS

LARGE_EXPONENT = f'RSA public exponent of more than {MAX_EXPONENT_BITS} bits'


class LargeExponent(InvalidSignature):
    """The RSA public key is not one FIPS 186-5 allows."""


def has_large_exponent(public_key) -> bool:
    return (isinstance(public_key, rsa.RSAPublicKey)
            and public_key.public_numbers().e.bit_length() > MAX_EXPONENT_BITS)


def refuse_large_exponent(public_key) -> None:
    """Before *public_key* verifies anything."""
    if has_large_exponent(public_key):
        raise LargeExponent(LARGE_EXPONENT)


def verification_cost(holder) -> float:
    """What verifying one signature with the key of a certificate or CSR costs, an RSA-2048 key with the usual
    exponent counting 1; 0 for the other families, and for a key that verifies nothing."""
    try:
        key = holder.public_key()
    except (UnsupportedAlgorithm, ValueError):
        return 0
    if not isinstance(key, rsa.RSAPublicKey) or has_large_exponent(key):
        return 0
    return (key.key_size / 2048) ** 2 * key.public_numbers().e.bit_length() / 17


def csr_signature_valid(csr) -> bool:
    """``csr.is_signature_valid``, False for a key with too large an exponent."""
    return not has_large_exponent(csr.public_key()) and csr.is_signature_valid


def crl_signature_valid(crl, public_key) -> bool:
    """``crl.is_signature_valid(public_key)``, False for a key with too large an exponent."""
    return not has_large_exponent(public_key) and crl.is_signature_valid(public_key)


def verify_directly_issued_by(cert, issuer) -> None:
    """``cert.verify_directly_issued_by(issuer)``, LargeExponent for such an issuer key."""
    refuse_large_exponent(issuer.public_key())
    cert.verify_directly_issued_by(issuer)

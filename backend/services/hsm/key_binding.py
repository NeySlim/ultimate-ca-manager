"""The key of the HSM that backs a CA signs through that CA only.

Several ``hsm_keys`` rows may name one key of the token (two providers on one token): they are told
by their public key, and count as one.
"""
import base64

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization

from models import CA, db
from models.hsm import HsmKey
from utils.foreign_algorithms import spki_der


class HsmKeyBound(ValueError):
    """The key backs a CA: it signs through that CA only (409)."""


def _of_key(pem):
    try:
        return serialization.load_pem_public_key(pem.encode()).public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    except (AttributeError, ValueError, UnsupportedAlgorithm):
        return None


def _of_certificate(crt):
    try:
        return spki_der(x509.load_pem_x509_certificate(base64.b64decode(crt or '')))
    except ValueError:
        return None


def token_key_holders(key):
    """Names of the CAs on *key*, or on another row that names the same key of the token.

    A row whose public key was never read is read now, and an HsmError goes up: what cannot be told
    from the key of a CA is not used."""
    from services.hsm import HsmService
    bound = (db.session.query(CA.id, CA.descr, CA.crt, CA.hsm_key_id, HsmKey.public_key_pem)
             .join(HsmKey, CA.hsm_key_id == HsmKey.id).order_by(CA.id).all())
    held = [row for row in bound if row.hsm_key_id == key.id]
    if not held and bound and key.key_type == 'asymmetric':
        spki = _of_key(HsmService.get_public_key(key.id))
        held = [row for row in bound if spki is not None
                and spki in (_of_key(row.public_key_pem), _of_certificate(row.crt))]
    return [f"X.509 CA '{row.descr or ''}'" for row in held]


def summary(names, limit=5):
    """'A, B (+2 more)' for a refusal message."""
    more = '' if len(names) <= limit else f' (+{len(names) - limit} more)'
    return ', '.join(names[:limit]) + more

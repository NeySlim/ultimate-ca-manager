"""Certificates whose private key never leaves UCM (#481): the RA certificate of a SCEP profile
decrypts that profile's requests and carries the Certificate Request Agent EKU, so no export,
recovery or deployment hands its key out; the certificate alone stays exportable."""

KEPT_SOURCES = frozenset({'scep_ra'})
KEY_KEPT = ('The private key of a SCEP RA certificate never leaves UCM: it decrypts the requests '
            'of its profile. Export the certificate without its key')


class KeyKeptError(ValueError):
    """A service asked for a key that never leaves UCM: the API answers 403."""


def key_kept(row) -> bool:
    return getattr(row, 'source', None) in KEPT_SOURCES


def not_kept():
    """SQL criterion of the certificates whose key may serve outside UCM's own use."""
    from sqlalchemy import or_
    from models import Certificate
    return or_(Certificate.source.is_(None), Certificate.source.notin_(KEPT_SOURCES))


def refuse_kept_key(row):
    """A 403 response when *row*'s key never leaves UCM, else None."""
    if not key_kept(row):
        return None
    from utils.response import error_response
    return error_response(KEY_KEPT, 403)

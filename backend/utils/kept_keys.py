"""Certificates whose private key never leaves UCM nor serves another role (#481): the RA
certificate of a SCEP profile decrypts that profile's requests and carries the Certificate Request
Agent EKU. Answered 403 KEY_KEPT: the export with its key (certificate and user certificate
routes), key recovery, a deploy binding sending the key (key path or HTTP template), the HTTPS
certificate, the ACME public vhost certificate, the SAML SP certificate, an mTLS assignment and
PKCS#12 download, ACME client orders reusing the key, and a
relatedCertRequest (RFC 9763) signed with it; an import replacing it answers 409. Left out of the SAML SP, mTLS, OCSP
responder and TSA signer candidates; the certificate alone stays exportable."""

KEPT_SOURCES = frozenset({'scep_ra'})
KEY_KEPT = ('The private key of a SCEP RA certificate never leaves UCM: it decrypts the requests '
            'of its profile. Export the certificate without its key')
KEY_KEPT_RELATED = ('The private key of a SCEP RA certificate never leaves UCM: it signs no '
                    'relatedCertRequest')
KEY_KEPT_IMPORT = ('The private key of a SCEP RA certificate never leaves UCM: an import does not '
                   'replace an RA certificate, which its profile rotates')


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

"""Certificates whose private key never leaves UCM nor serves another role. Two cases:

- the RA certificate of a SCEP profile (#481): it decrypts that profile's requests and carries the
  Certificate Request Agent EKU;
- the certificate of a code signing profile (#537), enabled or not, as long as the profile names it.
  Every row holding that same key is kept with it: an earlier version, a copy, a CA.

Answered 403: the export with its key (certificate, user certificate, request and CA routes, the related
member of a hybrid bundle included), the copy of a request with its key, key recovery, a deploy binding
sending the key (key path or HTTP template), the HTTPS certificate, the ACME public vhost certificate, the
SAML SP certificate, an mTLS assignment and PKCS#12 download, ACME client orders reusing the key, and a
relatedCertRequest (RFC 9763) signed with it; an import replacing it answers 409. Left out of the SAML SP,
mTLS, OCSP responder and TSA signer candidates; the certificate alone stays exportable."""
import base64

KEPT_SOURCES = frozenset({'scep_ra'})
EXPORT, RELATED, IMPORT = 'export', 'related', 'import'
_RA = {
    EXPORT: ('The private key of a SCEP RA certificate never leaves UCM: it decrypts the requests '
             'of its profile. Export the certificate without its key'),
    RELATED: 'The private key of a SCEP RA certificate never leaves UCM: it signs no relatedCertRequest',
    IMPORT: ('The private key of a SCEP RA certificate never leaves UCM: an import does not '
             'replace an RA certificate, which its profile rotates'),
}
_SIGNING = {
    EXPORT: ('This private key is reserved to a code signing profile and never leaves UCM. Export the '
             'certificate without its key, or delete the profile first'),
    RELATED: 'This private key is reserved to a code signing profile: it signs no relatedCertRequest',
    IMPORT: ('This certificate is reserved to a code signing profile: an import does not replace it. '
             'Renew it, or choose another certificate in the profile'),
}


class KeyKeptError(ValueError):
    """A service asked for a key that never leaves UCM: the API answers 403."""


def _key_digest(row):
    """SHA-256 of the public key of *row*: its certificate's, else its request's."""
    from cryptography import x509
    from utils.spki_digest import certificate_key_sha256, public_key_sha256
    crt, csr = getattr(row, 'crt', None), getattr(row, 'csr', None)
    if crt:
        return certificate_key_sha256(crt)
    try:
        pem = csr.encode() if csr.startswith('-----BEGIN') else base64.b64decode(csr)
        return public_key_sha256(x509.load_pem_x509_csr(pem).public_key())
    except Exception:  # noqa: BLE001 - no request, or one that does not read: not a key UCM can compare
        return None


def _signs_code(row) -> bool:
    """Whether a code signing profile names *row*, or a certificate holding the same key."""
    from models import Certificate, db
    from models.code_signing import CodeSigningProfile
    refids = {refid for (refid,) in db.session.query(CodeSigningProfile.certificate_refid)}
    if not refids:
        return False
    if isinstance(row, Certificate) and row.refid in refids:
        return True
    held = db.session.query(Certificate.id, Certificate.crt).filter(Certificate.refid.in_(refids)).all()
    ids = [cert_id for cert_id, _crt in held]
    if getattr(row, 'version_of_id', None) in ids:
        return True
    digest = _key_digest(row)
    if digest is None:
        return False
    from utils.spki_digest import certificate_key_sha256
    held += db.session.query(Certificate.id, Certificate.crt).filter(Certificate.version_of_id.in_(ids)).all()
    return any(certificate_key_sha256(crt) == digest for _id, crt in held)


def kept_message(row, purpose=EXPORT):
    """Why the key of *row* stays in UCM, None when it is free to leave."""
    if getattr(row, 'source', None) in KEPT_SOURCES:
        return _RA[purpose]
    return _SIGNING[purpose] if row is not None and _signs_code(row) else None


def key_kept(row) -> bool:
    return kept_message(row) is not None


def not_kept():
    """SQL criterion of the certificates whose key may serve outside UCM's own use."""
    from sqlalchemy import or_, select
    from models import Certificate
    from models.code_signing import CodeSigningProfile
    return (or_(Certificate.source.is_(None), Certificate.source.notin_(KEPT_SOURCES))
            & Certificate.refid.notin_(select(CodeSigningProfile.certificate_refid)))


def refuse_kept_key(row):
    """A 403 response when *row*'s key never leaves UCM, else None."""
    message = kept_message(row)
    if message is None:
        return None
    from utils.response import error_response
    return error_response(message, 403)

"""The certificates a CA carried before its current one: kept at every replacement.

Each stays valid at the relying parties that hold it, so its issuer keeps answering for it
until its end (RFC 5280 §4.1.2.5, RFC 6960 §2.2) and can still revoke it.
"""
import hashlib
from typing import Optional

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, db
from models.ca_previous_certificate import CAPreviousCertificate
from utils.ca_serial import der_of_stored, serial_of_der
from utils.datetime_utils import to_naive_utc, utc_now

CSR_RENEWAL, REINSTALLED, IMPORTED, RESTORED = 'csr_renewal', 'reinstalled', 'imported', 'restored'


def fingerprint_of(cert: x509.Certificate) -> str:
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def _revocation_facts(ca: CA):
    """``(revoked_at, reason)`` of the certificate *ca* holds, None while it is not revoked."""
    if ca.is_revoked:
        return ca.revocation_facts()
    listing = ca.issuer_crl_listing()
    return listing[1][:2] if listing is not None and listing[0] == 'revoked' else None


def keep(ca: CA, new_cert: x509.Certificate, reason: str, username: str = 'system') -> Optional[CAPreviousCertificate]:
    """Before *new_cert* replaces the certificate of *ca*, under the CA row lock: keep the one it holds,
    with its revocation. A kept certificate that becomes current again is no longer a previous one. No commit."""
    new_print = fingerprint_of(new_cert)
    der = der_of_stored(ca.crt)
    held_print = hashlib.sha256(der).hexdigest() if der else None
    if held_print == new_print:
        return None
    CAPreviousCertificate.query.filter_by(ca_id=ca.id, fingerprint_sha256=new_print).delete(
        synchronize_session='fetch')
    if held_print is None:
        return None
    row = CAPreviousCertificate.query.filter_by(fingerprint_sha256=held_print).first()
    if row is not None and row.ca_id != ca.id:
        return row  # a duplicate record of this certificate already keeps it
    issuer, revoked = ca.issuing_ca(), _revocation_facts(ca)
    if row is None:
        row = CAPreviousCertificate(ca_id=ca.id, fingerprint_sha256=held_print, crt=ca.crt)
        db.session.add(row)
    serial = serial_of_der(der)
    row.serial_number = str(serial) if serial is not None else ca.serial_number
    try:
        # From the certificate itself: the columns of the CA can lag behind it
        cert = x509.load_der_x509_certificate(der)
        row.valid_from, row.valid_to, row.issuer = (
            to_naive_utc(cert.not_valid_before_utc), to_naive_utc(cert.not_valid_after_utc),
            cert.issuer.rfc4514_string())
    except ValueError:  # kept and exportable as it is stored
        row.valid_from, row.valid_to, row.issuer = ca.valid_from, ca.valid_to, ca.issuer
    row.issuer_caref = issuer.refid if issuer is not None else None
    row.revoked = revoked is not None
    row.revoked_at, row.revoke_reason = revoked or (None, None)
    row.reason, row.replaced_at, row.replaced_by = reason, utc_now(), username
    return row

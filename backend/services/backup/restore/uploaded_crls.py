"""The CRL uploaded for a CA whose key is elsewhere: UCM cannot sign it again, so the archive carries the one served.

It joins those kept here and is served only above them, never in place of a newer one (RFC 5280 §5.2.3).
"""
import base64
import logging
from typing import Any, Dict, List, Mapping, Optional

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, db
from models.crl import CRLMetadata, CRLNumberCounter

from .transaction import tick

logger = logging.getLogger(__name__)

# What the column holds; SQLite has 64 bits for the dates and times some CAs number their CRLs with
MAX_NUMBER, MAX_NUMBER_SQLITE = 2 ** 31 - 1, 2 ** 63 - 1


def published_numbers() -> Dict[str, int]:
    """The last CRL number of each issuer here, read before the restore raises it to the archive's."""
    return dict(db.session.query(CRLNumberCounter.issuer_key, CRLNumberCounter.last_number))


def restore_uploaded_crls(rows, plan, published: Mapping[str, int]) -> int:
    """Add each archived CRL to its CA; returns how many. One that is not of the CA, or older than the last
    one *published* here, is left out and said. No commit."""
    from services.crl.external import _naive_utc
    from services.crl.numbering import raise_crl_number_floor
    from utils.crl_issuer import crl_issuer_key
    count = 0
    for row in rows:
        tick(1)
        ca = CA.query.filter_by(refid=(row.get('ca_id_ref') or {}).get('refid')).first()
        if ca is None or not ca.crt:
            continue  # the CA is not in the archive, or not here
        number, crl, issuer = row.get('crl_number'), _archived(row), _certificate_of(ca)
        if crl is None or not _numbered(crl, number) or not _signed_by(crl, issuer):
            plan.warnings.append(f"uploaded_crls: CRL #{number} of CA {ca.descr} was not restored: it cannot be "
                                 "read, is not signed by this CA, or has a number UCM cannot keep. Upload the current one")
            continue
        this_update = _naive_utc(crl.last_update_utc)
        served = _served(ca)
        if not _keeps_the_order(ca, served, number, this_update):
            continue
        last = published.get(crl_issuer_key(issuer)) or 0
        if number < last and (served is None or served.crl_number < number):
            plan.warnings.append(f"uploaded_crls: CRL #{number} of CA {ca.descr} was not restored: #{last} is "
                                 "the last number used here for this CA. Upload a newer one")
            continue
        db.session.add(CRLMetadata(
            ca_id=ca.id, crl_number=number, this_update=this_update, next_update=_naive_utc(crl.next_update_utc),
            crl_pem=crl.public_bytes(serialization.Encoding.PEM).decode(),
            crl_der=crl.public_bytes(serialization.Encoding.DER), revoked_count=len(crl),
            generated_by=row.get('generated_by'), is_delta=False, is_external=True))
        raise_crl_number_floor(ca, issuer, number)
        count += 1
    db.session.flush()
    return count


def _archived(row) -> Optional[x509.CertificateRevocationList]:
    try:
        crl = x509.load_pem_x509_crl(row['crl_pem'].encode())
        delta = any(e.oid == x509.DeltaCRLIndicator.oid for e in crl.extensions)
        return crl if crl.next_update_utc is not None and not delta else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _numbered(crl, number) -> bool:
    """Whether *number* is the CRL's own (UCM numbers one that has none) and one UCM can keep."""
    from services.crl.external import _crl_number
    own = _crl_number(crl)
    sqlite = db.session.get_bind().dialect.name == 'sqlite'
    highest = MAX_NUMBER_SQLITE if own is not None and sqlite else MAX_NUMBER
    return type(number) is int and 0 < number <= highest and own in (None, number)


def _certificate_of(ca) -> Optional[x509.Certificate]:
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    except ValueError:
        return None


def _signed_by(crl, issuer) -> bool:
    try:
        return issuer is not None and crl.issuer == issuer.subject and crl.is_signature_valid(issuer.public_key())
    except Exception as e:  # noqa: BLE001 - a key type that cannot verify it
        logger.warning("Restore: signature of an uploaded CRL not verified: %s", e)
        return False


def _served(ca) -> Optional[CRLMetadata]:
    return CRLMetadata.query.filter(CRLMetadata.ca_id == ca.id, CRLMetadata.is_delta.isnot(True)).order_by(
        CRLMetadata.crl_number.desc()).first()


def _keeps_the_order(ca, served, number, this_update) -> bool:
    """Whether the CRL is new here, and older or newer than the one served by its number and its date alike."""
    if CRLMetadata.query.filter_by(ca_id=ca.id, crl_number=number).first() is not None:
        return False
    if served is None:
        return True
    return this_update >= served.this_update if number > served.crl_number else this_update <= served.this_update


def settle_suspensions() -> List[Dict[str, Any]]:
    """The suspensions the archive brought back follow the uploaded CRLs served, as at their upload;
    returns the audit entries of those that ended, logged after the commit. No commit."""
    from models.ca import clear_request_caches
    from services.crl.external import _latest_issuer_crl, stored_entries
    from services.crl.register import follow_holds
    db.session.flush()
    clear_request_caches()
    entries: List[Dict[str, Any]] = []
    uploaded = db.session.query(CRLMetadata.ca_id).filter(CRLMetadata.is_external.is_(True)).distinct()
    for ca in CA.query.filter(CA.id.in_(uploaded), CA.crt != '').order_by(CA.id).all():
        latest = _latest_issuer_crl(ca)
        if latest is None or not latest.is_external:
            continue
        row = db.session.get(CRLMetadata, latest.id)
        listed = stored_entries(row)
        if listed is not None:
            follow_holds(ca, listed, row.crl_number, tell=lambda username, **entry: entries.append(entry))
    clear_request_caches()
    return entries

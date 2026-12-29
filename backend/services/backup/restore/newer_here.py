"""In a merge, a certificate or a key held here is never emptied, nor replaced by an older one of the archive.

A certificate renewed here says so (``_renewed_since``); this judges the others: an external certificate
received, a CSR signed, a certificate imported over another, a key given back to its CA.
"""
import base64
import hashlib
from types import SimpleNamespace
from typing import Any, Dict, Optional

from cryptography import x509

from models import CA
from models.ca_previous_certificate import CAPreviousCertificate
from utils.ca_serial import der_of_stored
from utils.datetime_utils import to_naive_utc
from utils.serial_format import canonical_serial
from utils.spki_digest import certificate_key_sha256

# Where the key of a CA is, its offline state included: one goes with the others
CUSTODY = ('prv', 'hsm_key_id', 'offline', 'offline_mode', 'offline_reason')


def _stored(data: Dict[str, Any]) -> Optional[str]:
    pem = data.get('certificate_pem')
    return base64.b64encode(pem.encode()).decode() if pem else None


def _print(crt) -> Optional[str]:
    der = der_of_stored(crt)
    return hashlib.sha256(der).hexdigest() if der else None


def _start(der, column):
    """The start of a certificate; *column*, what its row says of it, when it does not read."""
    try:
        return to_naive_utc(x509.load_der_x509_certificate(der).not_valid_before_utc)
    except (TypeError, ValueError):
        return to_naive_utc(column)


def _has_key(row) -> bool:
    return bool(row.prv or getattr(row, 'hsm_key_id', None))


def same_key(row, data) -> bool:
    """Whether the archive's certificate has the key of the one held here; True while none is held."""
    return not row.crt or certificate_key_sha256(row.crt) == certificate_key_sha256(_stored(data))


def same_certificate(row, data) -> bool:
    """Whether the archive writes on *row*, a certificate or a CA, the one it holds: a revocation belongs to
    its certificate. True when it cannot be told."""
    held, archived = der_of_stored(row.crt), der_of_stored(_stored(data))
    if held and archived:
        return held == archived
    here, there = canonical_serial(row.serial_number), canonical_serial(data.get('serial_number'))
    if not here:
        return True
    return here == there if there else bool(data.get('certificate_pem'))


def archive_replaces(row, data, replaced) -> Optional[bool]:
    """Whether the archive's certificate of a CA came after the one held here, by the replacements either side
    recorded (*replaced*: fingerprints of those the archive knows as replaced); None when neither did."""
    if CAPreviousCertificate.query.filter_by(
            ca_id=row.id, fingerprint_sha256=_print(_stored(data))).first() is not None:
        return False
    return True if _print(row.crt) in replaced else None


def kept_because(row, data, valid_from, later: Optional[bool]) -> str:
    """Why *row*, a certificate or a CA, stays as it is over the archive's *data*, '' when that is written.
    *later*: whether the archive's certificate came after, None to compare their starts (*valid_from*: the
    archive's column)."""
    if not row.crt:
        return ''
    if not data.get('certificate_pem'):
        return 'the backup has no certificate for it'
    held, archived = der_of_stored(row.crt), der_of_stored(_stored(data))
    if held == archived:
        return ''
    if later is None:
        ours, theirs = _start(held, row.valid_from), _start(archived, valid_from)
        later = ours is None or theirs is None or theirs >= ours
    if not later:
        return f"the backup's {data.get('serial_number')} is older"
    archived_key = data.get('private_key_pem_encrypted') or data.get('hsm_key_id') is not None
    if _has_key(row) and not archived_key and not same_key(row, data):
        return f"the backup's {data.get('serial_number')} comes without its key"
    return ''


def custody_kept(ca: CA, data) -> Optional[Dict[str, Any]]:
    """The key a CA holds here, to put back when the archive holds none in software for that same key."""
    if not _has_key(ca) or data.get('private_key_pem_encrypted') or not same_key(ca, data):
        return None
    return {column: getattr(ca, column) for column in CUSTODY}


def revoke_previous(ca: CA, data, revoked_at, order) -> None:
    """The archive's revocation of a certificate *ca* held before goes to that one, unless *order* ranks the
    one it has first: the archive can only revoke more."""
    row = CAPreviousCertificate.query.filter_by(ca_id=ca.id, fingerprint_sha256=_print(_stored(data))).first()
    if row is None or not data.get('revoked'):
        return
    archived = SimpleNamespace(revoked_at=revoked_at, revoke_reason=data.get('revoke_reason'))
    if not row.revoked or order(archived) < order(row):
        row.revoked, row.revoked_at, row.revoke_reason = True, revoked_at, archived.revoke_reason

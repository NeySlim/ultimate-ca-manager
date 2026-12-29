"""A revocation made for good here outlives a restore, whatever the archive says of it.

An archive is older than what it is restored over: a certificate revoked since would come back valid
and the next CRL would drop its entry (RFC 5280 §3.3). A suspension follows the archive.
"""
from typing import Any, Dict

from models import CA, Certificate, RevokedSerial, db
from models.ca import clear_request_caches
from models.revoked_serial import NO_KNOWN_EXPIRY
from services.cert.serial_resolution import resolve_record_serial
from utils.datetime_utils import utc_now
from utils.revocation_reasons import HOLD_REASONS
from utils.serial_format import serial_to_int

SHOWN = 5


def is_final(reason) -> bool:
    return reason not in (*HOLD_REASONS, 'removeFromCRL')


def _archived_serial(row):
    """The serial of an archived certificate or CA, from its certificate when it reads."""
    import base64
    from types import SimpleNamespace
    pem = row.get('certificate_pem')
    return resolve_record_serial(SimpleNamespace(
        id=None, crt=base64.b64encode(pem.encode()).decode() if isinstance(pem, str) else None,
        serial_number=row.get('serial_number')))


def same_certificate(here_crt, archived_pem) -> bool:
    """False only when both read and are two certificates: a row renewed since the backup, whose
    revocation is its new serial's and not the archived one's."""
    import base64
    from cryptography import x509
    try:
        here = x509.load_pem_x509_certificate(base64.b64decode(here_crt))
        return here == x509.load_pem_x509_certificate(archived_pem.encode())
    except Exception:
        return True


def _archived_finals(backup_data) -> tuple:
    """``({(issuer refid, serial)}, {refid of a certificate or CA})`` the archive says revoked for good."""
    serials, refids = set(), set()
    for row in backup_data.get('revoked_serials') or []:
        if is_final(row.get('revoke_reason')):
            serials.add((row.get('caref'), serial_to_int(row.get('serial_number'))))
    for section in ('certificates', 'certificate_authorities'):
        for row in backup_data.get(section) or []:
            if row.get('revoked') and is_final(row.get('revoke_reason')):
                refids.add(row.get('refid'))
                serials.add((row.get('caref'), _archived_serial(row)))
    return serials, refids


def keep_final_revocations(backup_data, replacement) -> Dict[str, Any]:
    """Spare, in a replacing restore, the final revocation records of the authorities that stay, and
    record those a row alone carries. ``{'count', 'names'}`` of what the archive does not say. No commit."""
    doomed_cas = replacement.doomed.get('certificate_authorities', set())
    staying = {refid: descr for ca_id, refid, descr in db.session.query(CA.id, CA.refid, CA.descr)
               if ca_id not in doomed_cas}
    archived, archived_refids = _archived_finals(backup_data)
    doomed_records = replacement.doomed.get('revoked_serials', set())
    recorded, kept = set(), {}
    for record_id, caref, column, reason in db.session.query(
            RevokedSerial.id, RevokedSerial.caref, RevokedSerial.serial_number,
            RevokedSerial.revoke_reason).order_by(RevokedSerial.id):
        if caref not in staying or not is_final(reason):
            continue
        doomed_records.discard(record_id)
        key = (caref, serial_to_int(column))
        recorded.add(key)
        if key not in archived:
            kept.setdefault(key, f'serial {column} of CA {staying[caref]}')

    for model in (Certificate, CA):
        for row in model.query.filter(model.revoked.is_(True)).order_by(model.id):
            if not is_final(row.revoke_reason):
                continue
            parent = row.issuing_ca() if model is CA else None
            issuer = parent.refid if parent is not None else row.caref
            serial = resolve_record_serial(row)
            key = (issuer, serial)
            if issuer in staying and serial is not None:
                if key not in recorded:
                    recorded.add(key)
                    db.session.add(RevokedSerial(
                        caref=issuer, serial_number=str(serial), revoked_at=row.revoked_at or utc_now(),
                        revoke_reason=row.revoke_reason, invalidity_at=row.invalidity_at,
                        valid_to=row.valid_to or NO_KNOWN_EXPIRY))
                if key not in archived:
                    kept[key] = row.descr or row.refid
            elif row.refid not in archived_refids and row.id not in replacement.doomed.get(
                    'certificates' if model is Certificate else 'certificate_authorities', set()):
                # No issuer here to record it under: the row alone keeps it
                kept[(model.__name__, row.refid)] = row.descr or row.refid
    db.session.flush()
    clear_request_caches()  # issuing_ca() answered from what the restore replaces
    return {'count': len(kept), 'names': list(kept.values())[:SHOWN]}

"""A revocation made for good here outlives a restore, whatever the archive says of it.

An archive is older than what it is restored over: a certificate revoked since would come back valid
and the next CRL would drop its entry (RFC 5280 §3.3). A suspension follows the archive.
"""
import base64
from typing import Dict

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


def _stored(pem):
    """An archived PEM as ``crt`` stores it, None without one."""
    return base64.b64encode(pem.encode()).decode() if isinstance(pem, str) and pem else None


def _archived_serial(row):
    """The serial of an archived certificate or CA, from its certificate when it reads."""
    from types import SimpleNamespace
    return resolve_record_serial(SimpleNamespace(
        id=None, crt=_stored(row.get('certificate_pem')), serial_number=row.get('serial_number')))


def same_certificate(here_crt, archived_pem) -> bool:
    """False when the archive holds no certificate (a request signed since) or both read and are two
    certificates (a row renewed since): the revocation is that serial's, not the archived row's."""
    from cryptography import x509
    if here_crt and not archived_pem:
        return False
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


def _archived_twins(backup_data, doomed_cas) -> Dict[str, str]:
    """``{refid of a CA the restore removes: refid the archive has for the same subject and key}``."""
    from utils.crl_issuer import crl_issuer_key_of_stored
    if not doomed_cas:
        return {}
    archived = {}
    for row in backup_data.get('certificate_authorities') or []:
        key = crl_issuer_key_of_stored(_stored(row.get('certificate_pem')))
        if key is not None:
            archived.setdefault(key, row.get('refid'))
    twins = {refid: archived.get(crl_issuer_key_of_stored(crt))
             for ca_id, refid, crt in db.session.query(CA.id, CA.refid, CA.crt) if ca_id in doomed_cas}
    return {refid: twin for refid, twin in twins.items() if twin}


def keep_final_revocations(backup_data, replacement) -> tuple:
    """``(report, moved)`` of a replacing restore. The final revocation records of the authorities that
    stay are spared and those a row alone carries recorded; those of a removed CA the archive carries
    under another refid are *moved*, for ``add_moved_revocations`` once that CA exists. *report*:
    ``{'count', 'names'}`` of what the archive does not say. No commit."""
    doomed_cas = replacement.doomed.get('certificate_authorities', set())
    holders = {refid: refid for ca_id, refid in db.session.query(CA.id, CA.refid) if ca_id not in doomed_cas}
    staying = set(holders)
    holders.update(_archived_twins(backup_data, doomed_cas))
    names = dict(db.session.query(CA.refid, CA.descr))
    archived, archived_refids = _archived_finals(backup_data)
    doomed_records = replacement.doomed.get('revoked_serials', set())
    recorded, kept, moved = set(), {}, []
    facts = ('serial_number', 'revoked_at', 'revoke_reason', 'invalidity_at', 'valid_to', 'public_key_sha256')
    for record_id, caref, *values in db.session.query(
            RevokedSerial.id, RevokedSerial.caref, *(getattr(RevokedSerial, name) for name in facts)
            ).order_by(RevokedSerial.id):
        record = dict(zip(facts, values))
        if caref not in holders or not is_final(record['revoke_reason']):
            continue
        if caref in staying:
            doomed_records.discard(record_id)
        else:
            moved.append({'caref': holders[caref], **record})
        key = (holders[caref], serial_to_int(record['serial_number']))
        recorded.add(key)
        if key not in archived:
            kept.setdefault(key, f"serial {record['serial_number']} of CA {names[caref]}")

    for model in (Certificate, CA):
        for row in model.query.filter(model.revoked.is_(True)).order_by(model.id):
            if not is_final(row.revoke_reason):
                continue
            parent = row.issuing_ca() if model is CA else None
            issuer = parent.refid if parent is not None else row.caref
            serial = resolve_record_serial(row)
            if issuer in holders and serial is not None:
                key = (holders[issuer], serial)
                if key not in recorded:
                    recorded.add(key)
                    record = dict(
                        caref=holders[issuer], serial_number=str(serial), revoked_at=row.revoked_at or utc_now(),
                        revoke_reason=row.revoke_reason, invalidity_at=row.invalidity_at,
                        valid_to=row.valid_to or NO_KNOWN_EXPIRY)
                    if issuer in staying:
                        db.session.add(RevokedSerial(**record))
                    else:
                        moved.append(record)
                if key not in archived:
                    kept[key] = row.descr or row.refid
            elif row.refid not in archived_refids and row.id not in replacement.doomed.get(
                    'certificates' if model is Certificate else 'certificate_authorities', set()):
                # No issuer here to record it under: the row alone keeps it
                kept[(model.__name__, row.refid)] = row.descr or row.refid
    db.session.flush()
    clear_request_caches()  # issuing_ca() answered from what the restore replaces
    return {'count': len(kept), 'names': list(kept.values())[:SHOWN]}, moved


def add_moved_revocations(moved) -> None:
    """Write the records of ``keep_final_revocations`` under the archived CA, unless it has a final one
    of the serial. No commit."""
    if not moved:
        return
    known = {(caref, serial_to_int(column)) for caref, column, reason in db.session.query(
        RevokedSerial.caref, RevokedSerial.serial_number, RevokedSerial.revoke_reason) if is_final(reason)}
    for record in moved:
        if (record['caref'], serial_to_int(record['serial_number'])) not in known:
            db.session.add(RevokedSerial(**record))
    db.session.flush()

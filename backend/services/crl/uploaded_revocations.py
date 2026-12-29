"""The revocations of a CRL uploaded for a CA (#302), kept once UCM signs that CA's CRL itself.

While the uploaded CRL is the one served, it answers for its entries. The first CRL UCM signs over
it must list them too (RFC 5280 §3.3), so each becomes a ``revoked_serials`` record of the CA.
"""
import logging

from cryptography import x509

from models import CA, Certificate, OCSPResponse, RevokedSerial, db
from models.crl import CRLMetadata
from models.revoked_serial import NO_KNOWN_EXPIRY
from services.cert.serial_resolution import resolve_record_serial
from utils.cert_issuer import same_key_refids
from utils.revocation_reasons import HOLD_REASONS, REASON_FLAGS, REVOCATION_REASONS
from utils.serial_format import serial_named_by, unambiguous_serial_spellings

logger = logging.getLogger(__name__)

_REASON_NAMES = {REASON_FLAGS[name]: name for name in REVOCATION_REASONS}


def _from_uploads(refids):
    """The records written here, told by their expiry and their missing link to a certificate."""
    return RevokedSerial.query.filter(
        RevokedSerial.caref.in_(refids), RevokedSerial.valid_to == NO_KNOWN_EXPIRY,
        RevokedSerial.certificate_id.is_(None))


def record_uploaded_revocations(ca: CA) -> int:
    """Record what the last external CRL of *ca*'s key revokes. No commit: the caller holds the
    issuer's CRL number lock. ValueError when the CRL still served cannot be read.

    A CRL an earlier release already signed over gives its final revocations only: a suspension
    may have been lifted since."""
    from .external import UnreadableExternalCRL, _external_entries
    refids = same_key_refids(ca)
    ca_ids = [row.id for row in CA.query.with_entities(CA.id).filter(CA.refid.in_(refids))]
    full = db.session.query(CRLMetadata.id, CRLMetadata.ca_id, CRLMetadata.crl_number).filter(
        CRLMetadata.ca_id.in_(ca_ids), CRLMetadata.is_delta.isnot(True)
    ).order_by(CRLMetadata.crl_number.desc(), CRLMetadata.id.desc())
    uploaded = full.filter(CRLMetadata.is_external.is_(True)).first()
    if uploaded is None:
        return 0
    served = full.first().id == uploaded.id
    entries = _external_entries(uploaded.ca_id, uploaded.id)
    if entries is None:
        if served:
            raise UnreadableExternalCRL(
                f"The external CRL #{uploaded.crl_number} of CA {ca.descr} cannot be read: a CRL signed "
                "now would drop its revocations. Take the CA offline and upload a newer CRL, with a higher number.")
        return 0
    if not served:
        # Every CRL signed asks: columns only, no more when all of them are known
        entries = {serial: facts for serial, facts in entries.items()
                   if facts[1] is not x509.ReasonFlags.certificate_hold}
        for column, reason in db.session.query(RevokedSerial.serial_number, RevokedSerial.revoke_reason).filter(
                RevokedSerial.caref.in_(refids)):
            if reason not in HOLD_REASONS:
                entries.pop(serial_named_by(column), None)
    if not entries:
        return 0
    return _record(ca, refids, ca_ids, entries)


def _record(ca, refids, ca_ids, entries) -> int:
    """A final revocation known here keeps its date and reason; a suspension gives way to one."""
    final, held = set(), {}
    for record in RevokedSerial.query.filter(RevokedSerial.caref.in_(refids)).order_by(RevokedSerial.id):
        serial = serial_named_by(record.serial_number)
        if record.revoke_reason in HOLD_REASONS:
            held.setdefault(serial, []).append(record)
        else:
            final.add(serial)
    row_holds = set()
    for model in (Certificate, CA):
        for row in model.query.filter(model.caref.in_(refids), model.revoked.is_(True)):
            held_here = row.revoke_reason in (*HOLD_REASONS, 'removeFromCRL')
            (row_holds if held_here else final).add(resolve_record_serial(row))

    fresh, replaced = [], 0
    for serial, (revoked_at, flag, invalidity_at) in entries.items():
        reason = _REASON_NAMES.get(flag, 'unspecified')
        is_hold = reason in HOLD_REASONS
        if serial in final or (is_hold and (serial in held or serial in row_holds)):
            continue
        if len(str(serial)) > 100:
            logger.error("CA %s: a serial of its external CRL is too long to be recorded", ca.id)
            continue
        if serial in held:
            for record in held[serial]:
                record.revoked_at, record.revoke_reason = revoked_at, reason
                record.invalidity_at = invalidity_at or record.invalidity_at
            replaced += 1
            continue
        fresh.append({'caref': ca.refid, 'serial_number': str(serial), 'revoked_at': revoked_at,
                      'revoke_reason': reason, 'invalidity_at': invalidity_at,
                      'valid_to': NO_KNOWN_EXPIRY, 'certificate_id': None})
    if fresh:
        db.session.execute(RevokedSerial.__table__.insert(), fresh)
    if fresh or replaced:
        # A 'good' cached before the entry was known never outlives it (RFC 6960 §2.2)
        OCSPResponse.query.filter(OCSPResponse.ca_id.in_(ca_ids)).delete(synchronize_session=False)
        logger.info("CA %s: %d revocation(s) of its external CRL recorded", ca.id, len(fresh) + replaced)
    db.session.flush()
    return len(fresh) + replaced


def follow_uploaded_holds(ca: CA, crl: x509.CertificateRevocationList) -> int:
    """The suspensions an earlier uploaded CRL left here follow *crl*, with the mark they put on a
    certificate: lifted when it no longer lists them, final when it says so. One set in UCM is not
    touched. Returns how many were lifted. No commit."""
    from .external import crl_entries
    refids = same_key_refids(ca)
    records = _from_uploads(refids).filter(RevokedSerial.revoke_reason.in_(HOLD_REASONS)).all()
    if not records:
        return 0
    entries, changed = crl_entries(crl), {}
    for record in records:
        serial = serial_named_by(record.serial_number)
        revoked_at, flag, invalidity_at = entries.get(serial, (None, None, None))
        reason = _REASON_NAMES.get(flag, 'unspecified') if serial in entries else None
        if reason not in HOLD_REASONS:
            changed[serial] = record, (reason is not None, revoked_at, reason, invalidity_at)
    columns = sorted({form for serial in changed for form in unambiguous_serial_spellings(serial)})
    for start in range(0, len(columns), 500):
        for cert in Certificate.query.filter(
                Certificate.caref.in_(refids), Certificate.serial_number.in_(columns[start:start + 500]),
                Certificate.revoked.is_(True), Certificate.revoke_reason.in_(HOLD_REASONS)).all():
            record, state = changed.get(resolve_record_serial(cert), (None, None))
            if record is not None and cert.revoked_at == record.revoked_at:
                cert.revoked, cert.revoked_at, cert.revoke_reason, cert.invalidity_at = state
    lifted = 0
    for record, (revoked, *facts) in changed.values():
        if revoked:
            record.revoked_at, record.revoke_reason, record.invalidity_at = facts
        else:
            db.session.delete(record)
            lifted += 1
    if lifted:
        logger.info("CA %s: %d suspension(s) lifted by its new external CRL", ca.id, lifted)
    return lifted

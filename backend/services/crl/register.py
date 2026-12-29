"""The entries of an external CRL kept as revocation records.

A revocation another machine decided is as final as one made here (RFC 5280 §3.3): each entry of an
uploaded CRL becomes a record of its CA, whether UCM holds the certificate or not. The first CRL UCM
signs for that CA then carries it, and the inventory, OCSP and mTLS answer it.

``crl_metadata.entries_recorded`` says where a CRL stands: a recording cut short is taken up by the next
CRL signed, the next upload or the scheduler's pass. Entries are written by batches, each committed.
"""
import logging
import time
from typing import List, Optional

from cryptography import x509
from sqlalchemy import func

from models import CA, Certificate, RevokedSerial, db
from models.crl import CRLMetadata
from models.revoked_serial import NO_KNOWN_EXPIRY
from utils.revocation_reasons import HOLD_REASONS
from utils.serial_format import canonical_serial

logger = logging.getLogger(__name__)

BATCH = 500


# A longer serial fits no column of the register (RFC 5280 §4.1.2.2 allows 20 octets)
_TOO_LONG = 10 ** RevokedSerial.__table__.c.serial_number.type.length


def fits_register(serial: int) -> bool:
    return serial < _TOO_LONG


class RegisterIncomplete(ValueError):
    """An external CRL whose entries cannot be recorded: UCM signs no CRL that would drop them."""


def _facts(entry) -> tuple:
    """``(revoked_at, stored reason, invalidity_at)`` of a parsed CRL entry."""
    from services.crl.external import _reason_name
    return entry[0], _reason_name(entry[1]), entry[2]


def _pending_rows(ca_ids) -> list:
    return db.session.query(CRLMetadata.id, CRLMetadata.ca_id).filter(
        CRLMetadata.ca_id.in_(ca_ids), CRLMetadata.is_external.is_(True),
        CRLMetadata.entries_recorded.isnot(True)).order_by(CRLMetadata.crl_number, CRLMetadata.id).all()


def record_pending_crls(ca: CA, username: str = 'system', set_aside: Optional[list] = None) -> int:
    """Record every external CRL of *ca*'s key not recorded yet, the oldest first; returns the number
    of records written. One that cannot be read is set aside, audited, once a newer one is recorded;
    raises until then: nothing is signed over an unknown revocation. *set_aside* receives their row ids."""
    from services.ocsp_service import twin_ca_ids
    if not cas_with_pending_crls():
        return 0  # one statement where nothing waits: every CRL signed asks
    written, unreadable, ca_ids = 0, [], twin_ca_ids(ca.id)
    for row_id, ca_id in _pending_rows(ca_ids):
        try:
            written += record_crl_entries(ca_id, row_id, username)
        except RegisterIncomplete as e:
            unreadable.append((row_id, e))
    for row_id, error in unreadable:
        if not _set_aside(row_id, ca_ids, username):
            raise error
        if set_aside is not None:
            set_aside.append(row_id)
    return written


def _set_aside(row_id: int, ca_ids, username) -> bool:
    """Mark unreadable CRL *row_id* recorded when a newer external CRL of its key is: that one is complete."""
    from services.audit.staging import stage_audit_entry
    from services.crl.failures import CRL_UNREADABLE
    row = db.session.get(CRLMetadata, row_id)
    newer = db.session.query(func.max(CRLMetadata.crl_number)).filter(
        CRLMetadata.ca_id.in_(ca_ids), CRLMetadata.is_external.is_(True),
        CRLMetadata.entries_recorded.is_(True), CRLMetadata.crl_number > row.crl_number).scalar()
    if newer is None:
        return False
    if CRLMetadata.query.filter(CRLMetadata.id == row_id, CRLMetadata.entries_recorded.isnot(True)).update(
            {'entries_recorded': True}, synchronize_session='fetch'):
        CA.query.filter(CA.id.in_(ca_ids), CA.crl_failure == CRL_UNREADABLE).update(
            {'crl_failure': None, 'crl_failed_at': None}, synchronize_session='fetch')
        stage_audit_entry(
            action='external_crl_unreadable', resource_type='ca', resource_id=str(row.ca_id),
            resource_name=row.ca.descr, username=username, success=False,
            details=f'The external CRL #{row.crl_number} of CA {row.ca.descr} cannot be read: what it alone '
                    f'revoked is not in the register. The external CRL #{newer} replaces it')
    db.session.commit()
    return True


def waits_for_a_newer_crl(ca: CA) -> bool:
    """Whether an external CRL of *ca*'s key cannot be read: UCM signs none until a newer one is uploaded."""
    from services.crl.external import stored_entries
    from services.ocsp_service import twin_ca_ids
    return any(stored_entries(db.session.get(CRLMetadata, row_id)) is None
               for row_id, _ in _pending_rows(twin_ca_ids(ca.id)))


def cas_with_pending_crls() -> List[int]:
    return [ca_id for (ca_id,) in db.session.query(CRLMetadata.ca_id).filter(
        CRLMetadata.is_external.is_(True), CRLMetadata.entries_recorded.isnot(True))
        .distinct().order_by(CRLMetadata.ca_id)]


def record_crl_entries(ca_id: int, row_id: int, username: str = 'system') -> int:
    """Record the entries of external CRL *row_id*. A suspension counts only on the CRL served: an
    older one may have been lifted since. Commits each batch, then the mark."""
    from services.crl.content import NOT_FINAL
    from services.crl.external import stored_entries
    row = db.session.get(CRLMetadata, row_id)
    ca = db.session.get(CA, ca_id)
    if row is None or ca is None or row.entries_recorded:
        return 0
    entries = stored_entries(row)
    if entries is None:
        raise RegisterIncomplete(f"The external CRL #{row.crl_number} of CA {ca.descr} cannot be read: "
                                 "its revocations are not in the register")
    newer = db.session.query(CRLMetadata.id).filter(
        CRLMetadata.ca_id == ca_id, CRLMetadata.is_delta.isnot(True),
        CRLMetadata.crl_number > row.crl_number).first() is not None
    kept = {}
    for serial, entry in entries.items():
        facts = _facts(entry)
        if not fits_register(serial):
            logger.warning("External CRL #%s of CA %s: a serial of %s bits is too long, not recorded",
                           row.crl_number, ca.descr, serial.bit_length())
        elif serial > 0 and facts[1] != 'removeFromCRL' and not (newer and facts[1] in NOT_FINAL):
            kept[canonical_serial(serial)] = facts
    number, columns, written = row.crl_number, sorted(kept), 0
    authorities = _authorities(ca)
    for start in range(0, len(columns), BATCH):
        chunk = columns[start:start + BATCH]
        try:
            written += _record_batch(ca_id, row_id, number, {column: kept[column] for column in chunk},
                                     authorities, username)
        except Exception:
            db.session.rollback()
            raise
        time.sleep(0)  # the worker serves other requests between two batches
    CRLMetadata.query.filter_by(id=row_id).update({'entries_recorded': True}, synchronize_session='fetch')
    db.session.commit()
    if written:
        logger.info("External CRL #%s of CA %s: %s revocation(s) recorded", number, ca_id, written)
    return written


def _authorities(ca: CA) -> dict:
    """``{serial column: (issuer refid, valid_to, [(model, id)])}`` of the CA certificates *ca*'s key signed:
    those CAs hold now, those they replaced and cross-certificates, the last two with their rows. A CA
    reads its record under the issuer it is filed with."""
    from sqlalchemy import or_
    from models.ca_cross_certificate import CACrossCertificate
    from models.ca_previous_certificate import CAPreviousCertificate
    from services.ca import cross_certs
    from services.crl.external import _managed_children
    from utils.cert_issuer import same_key_refids
    refids, found = same_key_refids(ca), {}
    for model in (CACrossCertificate, CAPreviousCertificate):
        for row in model.query.filter(or_(model.issuer_caref.in_(refids), model.issuer == ca.subject)).order_by(model.id):
            issuer = cross_certs.issuer_of(row)  # an issuer imported since is found by its signature
            if issuer is not None and issuer.refid in refids and row.serial_number:
                found.setdefault(canonical_serial(row.serial_number), (issuer.refid, row.valid_to, []))[2].append(
                    (model, row.id))
    for child, parent in _managed_children(ca):
        column = canonical_serial(child.certificate_serial)
        found[column] = parent.refid, child.valid_to, found[column][2] if column in found else []
    return found


def _record_batch(ca_id: int, row_id: int, number: int, facts_of: dict, authorities: dict,
                  username: str) -> int:
    from services.cert.issued_lookup import gravest_records_by_serial, record_reason_replaceable
    from utils.cert_issuer import same_key_refids
    from utils.spki_digest import certificate_key_sha256
    # The write comes first: it takes SQLite's write lock and PostgreSQL's row lock, so of two
    # processes recording one CRL the second reads what the first wrote
    if not CRLMetadata.query.filter(CRLMetadata.id == row_id, CRLMetadata.entries_recorded.isnot(True)).update(
            {'entries_recorded': False}, synchronize_session=False):
        db.session.rollback()
        return 0
    ca = db.session.get(CA, ca_id)
    refids = same_key_refids(ca)
    columns = list(facts_of)
    held = gravest_records_by_serial(RevokedSerial.query.filter(
        RevokedSerial.caref.in_(refids), RevokedSerial.serial_number.in_(columns))
        .order_by(RevokedSerial.id).with_for_update().populate_existing().all())
    rows = {}
    for cert in Certificate.query.filter(
            Certificate.caref.in_(refids), Certificate.serial_number.in_(columns),
            Certificate.crt.isnot(None)).order_by(Certificate.id):
        rows.setdefault(cert.serial_number, []).append(cert)
    written, fresh = 0, []
    for column, (revoked_at, reason, invalidity_at) in facts_of.items():
        copies, record = rows.get(column, []), held.get(column)
        known = next((copy for copy in copies if copy.valid_to is not None), None)
        issuer_refid, ca_expiry, _ = authorities.get(column, (ca.refid, None, None))
        expiry = known.valid_to if known is not None else ca_expiry
        if record is None:
            first = copies[0] if copies else None
            fresh.append(dict(
                caref=first.caref if first is not None else issuer_refid, serial_number=column,
                revoked_at=revoked_at, revoke_reason=reason, invalidity_at=invalidity_at,
                valid_to=expiry or NO_KNOWN_EXPIRY,
                certificate_id=first.id if first is not None else None,
                public_key_sha256=certificate_key_sha256(first.crt) if first is not None else None,
                published=True))
            written += 1
            continue
        record.published = True
        if expiry is not None and not record.expiry_known:
            record.valid_to = expiry
        if known is not None and record.certificate_id is None:
            record.certificate_id = known.id
        if reason not in HOLD_REASONS and record_reason_replaceable(record, reason):
            record.revoked_at, record.revoke_reason = revoked_at, reason
            record.invalidity_at = invalidity_at or record.invalidity_at
            written += 1
    if fresh:
        db.session.execute(RevokedSerial.__table__.insert(), fresh)
    db.session.flush()
    marked = _mark_rows(rows, number, username) if rows else []
    _mark_ca_certificates(facts_of, authorities, number, username)
    if written:
        # A 'good' cached before the entry was known never outlives it (RFC 6960 §2.2)
        from models import OCSPResponse
        from services.ocsp_service import twin_ca_ids
        OCSPResponse.query.filter(OCSPResponse.ca_id.in_(twin_ca_ids(ca_id))).delete(synchronize_session=False)
    db.session.commit()
    from services.approval_gate import record_cancellations
    record_cancellations()
    _announce(marked, number, username)
    return written


def _mark_rows(rows, number, username) -> list:
    """The inventory's certificates among the entries marked revoked, audited in the same transaction."""
    from models.compromised_key import remember_if_compromised
    from services.audit.staging import stage_audit_entry
    from services.cert.issued_lookup import apply_persisted_revocation, persisted_revocations_of
    certs = sorted((cert for copies in rows.values() for cert in copies), key=lambda cert: cert.id)
    records, marked = persisted_revocations_of(certs), []
    for cert in certs:
        record = records.get(cert.id)
        if record is None or (cert.revoked and (cert.revoked_at, cert.revoke_reason) == (
                record.revoked_at, record.revoke_reason)):
            continue  # a suspension every CRL lists again was told once
        if not apply_persisted_revocation(cert, record):
            continue
        remember_if_compromised(cert)
        name = cert.descr or cert.subject or f'Cert #{cert.id}'
        stage_audit_entry(
            action='cert_revoked', resource_type='certificate', resource_id=str(cert.id),
            resource_name=name, username=username, success=True,
            details=f'Revoked certificate: {name} - Reason: {record.revoke_reason or "unspecified"} '
                    f'(listed by the external CRL #{number} of its CA)')
        marked.append(cert.id)
    return marked


def _mark_ca_certificates(facts_of, authorities, number, username) -> None:
    """The cross-certificates and replaced CA certificates among the final entries revoked, no longer
    served, their revocation requests closed, and audited."""
    from models.ca_cross_certificate import CACrossCertificate
    from services.audit.staging import stage_audit_entry
    from services.ca.cross_certs import _close_pending_requests
    ids = {}
    for column, facts in facts_of.items():
        for model, row_id in authorities[column][2] if column in authorities and facts[1] not in HOLD_REASONS else ():
            ids.setdefault(model, []).append(row_id)
    for model, wanted in ids.items():
        cross = model is CACrossCertificate
        for row in model.query.filter(model.id.in_(wanted), model.revoked.isnot(True)).order_by(
                model.id).with_for_update().all():
            row.revoked_at, row.revoke_reason, _ = facts_of[canonical_serial(row.serial_number)]
            row.revoked = True
            if cross:
                row.served = False
                _close_pending_requests(row, username)
            stage_audit_entry(
                action='ca_cross_certificate_revoked' if cross else 'ca_previous_certificate_revoked',
                resource_type='ca', resource_id=str(row.ca_id), resource_name=row.ca.descr, username=username, success=True,
                details=f"{'Cross-certificate' if cross else 'Replaced certificate'} of CA {row.ca.descr} (serial "
                        f'{row.serial_number}) by {row.issuer} revoked - Reason: {row.revoke_reason} '
                        f'(listed by the external CRL #{number} of its CA)')


def _announce(marked, number, username) -> None:
    """After the commit: the sessions the certificates opened end, and the event bus is told."""
    if not marked:
        return
    from auth.certificate_sessions import close_certificate_sessions
    from services.mtls_enrollment import enrolments_for_certificate
    from services.ocsp_service import OCSPService
    from services.webhook_service import emit_cert_revoked
    for cert_id in marked:
        try:
            cert = db.session.get(Certificate, cert_id)
            snapshot, reason, caref = cert.to_dict(), cert.revoke_reason, cert.caref
            close_certificate_sessions(enrolments_for_certificate(cert),
                                       f'certificate revoked ({reason}) by the external CRL #{number}',
                                       username=username)
            for responder_ca_id in OCSPService.responder_cas_for_certificate(cert_id):
                OCSPService.invalidate_ca_cache(responder_ca_id)
            emit_cert_revoked(snapshot, reason=reason, ca_refid=caref, actor=username)
        except Exception as e:  # noqa: BLE001 - the revocation stands
            db.session.rollback()
            logger.error("Certificate %s revoked by an external CRL, not announced: %s", cert_id, e)


def announce_lifted(lifted, username) -> None:
    """After the commit of the CRL that lifted them (``follow_holds``): what an unhold tells."""
    from services.ocsp_service import OCSPService
    from services.webhook_service import emit_cert_unheld
    for cert_id in lifted:
        try:
            cert = db.session.get(Certificate, cert_id)
            snapshot, caref = cert.to_dict(), cert.caref
            for responder_ca_id in OCSPService.responder_cas_for_certificate(cert_id):
                OCSPService.invalidate_ca_cache(responder_ca_id)
            emit_cert_unheld(snapshot, ca_refid=caref, actor=username)
        except Exception as e:  # noqa: BLE001 - the lift stands
            db.session.rollback()
            logger.error("Hold of certificate %s lifted by an external CRL, not announced: %s", cert_id, e)


def _uploads_that_held(ca: CA, holds) -> set:
    """Of *holds* (``(serial, date)``), those an external CRL kept for *ca*'s key lists on hold since that
    very date: that CRL made the suspension, whatever was restored since."""
    from services.crl.external import _load_crl, stored_entries
    from services.ocsp_service import twin_ca_ids
    found = set()
    for (row_id,) in db.session.query(CRLMetadata.id).filter(
            CRLMetadata.ca_id.in_(twin_ca_ids(ca.id)), CRLMetadata.is_external.is_(True)).order_by(
            CRLMetadata.crl_number.desc()).all():
        left = [held for held in holds if held not in found]
        if not left:
            break
        row = db.session.get(CRLMetadata, row_id)
        try:  # looked up before it is parsed whole: most kept CRLs name none of them
            crl = _load_crl(row.crl_der)
            if all(crl.get_revoked_certificate_by_serial_number(serial) is None for serial, _ in left):
                continue
        except ValueError:
            pass
        entries = stored_entries(row) or {}
        found.update((serial, since) for serial, since in left if serial in entries
                     and entries[serial][:2] == (since, x509.ReasonFlags.certificate_hold))
    return found


def follow_holds(ca: CA, entries: dict, number=None, username: str = 'system', tell=None) -> list:
    """The suspensions external CRLs made follow the one now served (*entries*, CRL *number*): lifted when it
    no longer lists them, dated as it dates them. A hold decided in UCM is untouched. *tell* takes the audit
    entry of each lift, staged by default. Returns the ids of the certificates lifted. No commit."""
    from services.audit.staging import stage_audit_entry
    from utils.cert_issuer import same_key_refids
    tell = tell or stage_audit_entry
    hold = x509.ReasonFlags.certificate_hold
    refids, moved, lifted = same_key_refids(ca), {}, []
    for column, since in db.session.query(RevokedSerial.serial_number, RevokedSerial.revoked_at).filter(
            RevokedSerial.caref.in_(refids), RevokedSerial.revoke_reason.in_(HOLD_REASONS)):
        if not column.isdecimal():
            continue  # negative: no external CRL recorded it
        now = entries.get(int(column))
        if now is None or now[1] == x509.ReasonFlags.remove_from_crl:
            moved[int(column), since] = None
        elif now[1] == hold and now[0] != since:
            moved[int(column), since] = now[0]
    # A CRL dates to the second (RFC 5280 §5.1.2.6): a finer date is a hold decided in UCM, looked up in none
    moved = {held: since for held, since in moved.items() if not held[1].microsecond}
    if not moved:
        return lifted
    moved = {(canonical_serial(serial), made_at): moved[serial, made_at]
             for serial, made_at in _uploads_that_held(ca, moved)}
    columns = sorted({column for column, _ in moved})
    for start in range(0, len(columns), BATCH):
        for record in RevokedSerial.query.filter(
                RevokedSerial.caref.in_(refids), RevokedSerial.serial_number.in_(columns[start:start + BATCH]),
                RevokedSerial.revoke_reason.in_(HOLD_REASONS)).order_by(RevokedSerial.id).with_for_update().all():
            made_at = record.revoked_at
            if (record.serial_number, made_at) not in moved:
                continue
            since = moved[record.serial_number, made_at]
            values = ({'revoked': False, 'revoked_at': None, 'revoke_reason': None, 'invalidity_at': None}
                      if since is None else {'revoked_at': since})
            held = Certificate.query.filter(
                Certificate.caref.in_(refids), Certificate.serial_number == record.serial_number,
                Certificate.revoke_reason.in_(HOLD_REASONS), Certificate.revoked_at == made_at)
            for cert in held.order_by(Certificate.id).all() if since is None else ():
                tell(
                    action='certificate_unheld', resource_type='certificate', resource_id=str(cert.id),
                    resource_name=cert.descr or cert.refid, username=username, success=True,
                    details=f'Certificate hold removed: the external CRL #{number} of its CA no longer lists it')
                lifted.append(cert.id)
            held.update(values, synchronize_session='fetch')
            if since is None:
                db.session.delete(record)
            else:
                record.revoked_at = since
    return lifted

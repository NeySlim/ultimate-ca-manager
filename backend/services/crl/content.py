"""What the CRL served for a CA really lists, against the final revocations UCM knows.

A final revocation of an unexpired certificate belongs on every complete CRL of its issuer
(RFC 5280 §3.3, §5): the scheduler, the work queue, an external CRL's upload and the state shown
after a revocation all compare the serials, never the dates. A hold is not final: it may be lifted.
"""
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

from cryptography import x509
from sqlalchemy import func, or_

from models import CA, Certificate, RevokedSerial, db
from models.crl import CRLMetadata
from models.revoked_serial import NO_KNOWN_EXPIRY
from utils.datetime_utils import utc_now
from utils.revocation_reasons import HOLD_REASONS

# What a revocation is not: a suspension, or its lift in progress
NOT_FINAL = (*HOLD_REASONS, 'removeFromCRL')
_NOT_FINAL_FLAGS = (x509.ReasonFlags.certificate_hold, x509.ReasonFlags.remove_from_crl)
# RFC 5280 §4.1.2.2: no builder writes a longer serial on a CRL
MAX_SERIAL_BITS = 159


@dataclass(frozen=True)
class KnownRevocation:
    """A final revocation of an unexpired certificate, as UCM holds it."""
    serial: int
    revoked_at: Optional[datetime]
    reason: Optional[str]
    invalidity_at: Optional[datetime]
    valid_to: Optional[datetime]
    caref: Optional[str]

    @property
    def expiry_known(self) -> bool:
        return self.valid_to is None or self.valid_to < NO_KNOWN_EXPIRY


def is_final(reason) -> bool:
    return reason not in NOT_FINAL


def served_row(ca_id: int):
    """``(id, crl_number, this_update, next_update, is_external)`` of the complete CRL served, or None."""
    return db.session.query(
        CRLMetadata.id, CRLMetadata.crl_number, CRLMetadata.this_update, CRLMetadata.next_update,
        CRLMetadata.is_external,
    ).filter(CRLMetadata.ca_id == ca_id, CRLMetadata.is_delta.isnot(True)).order_by(
        CRLMetadata.crl_number.desc()).first()


def lists_final(entries: dict, serial: int) -> bool:
    """Whether a CRL's *entries* say *serial* is revoked for good; an entry on hold may be lifted."""
    entry = entries.get(serial)
    return entry is not None and entry[1] not in _NOT_FINAL_FLAGS


def known_final_revocations(ca: CA, now=None, refids=None) -> List[KnownRevocation]:
    """The final revocations of unexpired certificates under *ca*'s key: its register, the revoked
    CA certificates it issued, and the revoked certificates that never had a record."""
    from services.crl.query import _revoked_child_cas, _revoked_other_certificates
    from utils.cert_issuer import same_key_refids
    from services.cert.serial_resolution import resolve_record_serial
    now = now or utc_now()
    refids = refids if refids is not None else same_key_refids(ca)
    found: Dict[int, KnownRevocation] = {}

    def add(serial, revoked_at, reason, invalidity_at, valid_to, caref):
        if serial is not None and serial > 0 and serial not in found:
            found[serial] = KnownRevocation(serial, revoked_at, reason, invalidity_at, valid_to, caref)

    record = RevokedSerial
    not_final = func.coalesce(record.revoke_reason, 'unspecified').in_(NOT_FINAL)
    for serial, *facts in db.session.query(
            record.serial_number, record.revoked_at, record.revoke_reason, record.invalidity_at,
            record.valid_to, record.caref).filter(
            record.caref.in_(refids), record.valid_to > now, ~not_final).order_by(record.id):
        add(int(serial) if serial.isdecimal() else None, *facts)
    unlisted = _no_rev_avail_serials(refids, found)
    for child in _revoked_child_cas(ca, now):
        if is_final(child.revoke_reason):
            add(resolve_record_serial(child), child.revoked_at, child.revoke_reason, child.invalidity_at,
                child.valid_to, child.caref)
    for row in _revoked_other_certificates(refids, now, retained=False):
        add(int(row.serial_number), row.revoked_at, row.revoke_reason, None, row.valid_to, row.issuer_caref)
    # Rows no record speaks for: revoked before the register existed
    recorded = db.session.query(record.id).filter(
        record.caref == Certificate.caref, record.serial_number == Certificate.serial_number).exists()
    for row in Certificate.query.filter(
            Certificate.caref.in_(refids), Certificate.revoked.is_(True), Certificate.no_rev_avail.isnot(True),
            or_(Certificate.valid_to.is_(None), Certificate.valid_to > now), ~recorded):
        if is_final(row.revoke_reason):
            add(resolve_record_serial(row), row.revoked_at, row.revoke_reason, row.invalidity_at,
                row.valid_to, row.caref)
    return [known for serial, known in found.items() if serial not in unlisted]


def _no_rev_avail_serials(refids, serials) -> set:
    """RFC 9608: no CRL lists a noRevAvail certificate, whatever record names its serial."""
    if db.session.query(Certificate.id).filter(
            Certificate.caref.in_(refids), Certificate.no_rev_avail.is_(True)).first() is None:
        return set()
    return {int(serial) for (serial,) in db.session.query(Certificate.serial_number).filter(
        Certificate.caref.in_(refids), Certificate.no_rev_avail.is_(True))
        if serial and serial.isdecimal() and int(serial) in serials}


def unlisted_revocations(ca: CA, entries: dict, now=None, refids=None) -> List[KnownRevocation]:
    """The known final revocations *entries* does not carry, the oldest first."""
    return sorted((known for known in known_final_revocations(ca, now, refids)
                   if not lists_final(entries, known.serial)),
                  key=lambda known: (known.revoked_at or datetime.min, known.serial))


def missing_from_served_crl(ca: CA, row=None, now=None) -> List[KnownRevocation]:
    """The known final revocations the CRL served for *ca* must carry and does not; [] without a CRL.
    On an uploaded CRL, an entry whose certificate UCM does not hold may have expired: not counted."""
    row = row if row is not None else served_row(ca.id)
    if row is None:
        return []
    from services.crl.external import _served_entries
    missing = unlisted_revocations(ca, _served_entries(ca.id, row.id), now)
    if row.is_external:
        return [known for known in missing if known.expiry_known]
    return [known for known in missing if known.serial.bit_length() <= MAX_SERIAL_BITS]


# {ca id: (what the answer was read from, (count, oldest date))}: a cache only, read again from the
# database by every process as soon as the CRL served or the register changes
_GUARD = threading.Lock()
_ANSWERS: Dict[int, tuple] = {}


def cas_with_unlisted(cas, records, latest, now=None) -> Dict[int, tuple]:
    """``{ca id: (count, oldest revocation date)}`` of the CAs of *cas* whose served CRL misses a known
    final revocation. *records*: every CA record, already read; *latest*: ``{ca id: served_row}``."""
    from utils.cert_issuer import same_key_refids
    now = now or utc_now()
    register = _register_marks(now)
    children = {}
    for child in records:
        if child.revoked and child.caref and is_final(child.revoke_reason) and (
                child.valid_to is None or child.valid_to > now):
            children.setdefault(child.caref, []).append((child.id, child.revoked_at))
    found = {}
    for ca in cas:
        row = latest.get(ca.id)
        if row is None:
            continue
        refids = [ca.refid] if not ca.crt else same_key_refids(ca, records)
        marks = tuple(register[refid] for refid in refids if refid in register)
        revoked = tuple(sorted(children.get(ca.refid, ()), key=lambda c: c[0]))
        if not marks and not revoked:
            continue
        basis = (row.id, marks, revoked)
        with _GUARD:
            cached = _ANSWERS.get(ca.id)
        if cached is None or cached[0] != basis:
            missing = missing_from_served_crl(ca, row, now)
            oldest = min((known.revoked_at for known in missing if known.revoked_at), default=None)
            cached = (basis, (len(missing), oldest))
            with _GUARD:
                _ANSWERS[ca.id] = cached
        if cached[1][0]:
            found[ca.id] = cached[1]
    return found


def served_rows() -> Dict[int, tuple]:
    """``served_row`` of every CA that serves a complete CRL, in one statement."""
    newest = db.session.query(CRLMetadata.ca_id, func.max(CRLMetadata.crl_number).label('number')).filter(
        CRLMetadata.is_delta.isnot(True)).group_by(CRLMetadata.ca_id).subquery()
    return {row.ca_id: row for row in db.session.query(
        CRLMetadata.id, CRLMetadata.ca_id, CRLMetadata.crl_number, CRLMetadata.this_update,
        CRLMetadata.next_update, CRLMetadata.is_external).join(newest, db.and_(
            newest.c.ca_id == CRLMetadata.ca_id, newest.c.number == CRLMetadata.crl_number)).filter(
        CRLMetadata.is_delta.isnot(True))}


def cas_to_publish(now=None) -> Dict[int, tuple]:
    """``{ca id: (count, oldest revocation date)}`` of the active CAs that distribute a CRL which misses a
    final revocation: what the work queue and the pages say is left to publish."""
    from services.cert.chain_revocation import every_ca_of_request
    now, rows, every = now or utc_now(), served_rows(), every_ca_of_request()
    publishing = [ca for ca in every if ca.id in rows and ca.crt and not ca.revoked
                  and (ca.valid_to is None or ca.valid_to > now)
                  and (ca.cdp_enabled or rows[ca.id].is_external)]
    return cas_with_unlisted(publishing, every, rows, now) if publishing else {}


def _register_marks(now) -> Dict[str, tuple]:
    """Per CA refid, what changes when a final revocation of its register does: one statement."""
    record = RevokedSerial
    return {row[0]: tuple(row) for row in db.session.query(
        record.caref, func.count(), func.max(record.id), func.max(record.revoked_at),
        func.min(record.valid_to)).filter(
        record.valid_to > now, ~func.coalesce(record.revoke_reason, 'unspecified').in_(NOT_FINAL),
    ).group_by(record.caref)}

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


class _Reads:
    """What ``known_final_revocations`` reads for one CA. ``_BatchReads`` answers the same for many at once."""

    def __init__(self, now):
        self.now = now

    def records(self, refids) -> list:
        return _final_records(refids, self.now)

    def no_rev_avail(self, refids) -> list:
        return _no_rev_avail_rows(refids)

    def child_cas(self, ca) -> list:
        from services.crl.query import _revoked_child_cas
        return _revoked_child_cas(ca, self.now)

    def other_certificates(self, ca, refids) -> list:
        from services.crl.query import _revoked_other_certificates
        return _revoked_other_certificates(ca, refids, self.now, retained=False)

    def without_record(self, refids) -> list:
        return _revoked_without_record(refids, self.now)


def _final_records(refids, now) -> list:
    record = RevokedSerial
    return db.session.query(
        record.serial_number, record.revoked_at, record.revoke_reason, record.invalidity_at,
        record.valid_to, record.caref).filter(
        record.caref.in_(refids), record.valid_to > now,
        ~func.coalesce(record.revoke_reason, 'unspecified').in_(NOT_FINAL)).order_by(record.id).all()


def _no_rev_avail_rows(refids) -> list:
    """RFC 9608: no CRL lists a noRevAvail certificate, whatever record names its serial."""
    return db.session.query(Certificate.serial_number, Certificate.caref).filter(
        Certificate.caref.in_(refids), Certificate.no_rev_avail.is_(True)).all()


def _revoked_without_record(refids, now) -> list:
    """Rows no record speaks for: revoked before the register existed."""
    recorded = db.session.query(RevokedSerial.id).filter(
        RevokedSerial.caref == Certificate.caref, RevokedSerial.serial_number == Certificate.serial_number).exists()
    return Certificate.query.filter(
        Certificate.caref.in_(refids), Certificate.revoked.is_(True), Certificate.no_rev_avail.isnot(True),
        or_(Certificate.valid_to.is_(None), Certificate.valid_to > now), ~recorded).order_by(Certificate.id).all()


def known_final_revocations(ca: CA, now=None, refids=None, reads=None) -> List[KnownRevocation]:
    """The final revocations of unexpired certificates under *ca*'s key: its register, the revoked
    CA certificates it issued, and the revoked certificates that never had a record."""
    from services.ca.cross_certs import without_storing
    from services.cert.serial_resolution import resolve_record_serial
    from utils.cert_issuer import same_key_refids
    reads = reads if reads is not None else _Reads(now or utc_now())
    refids = refids if refids is not None else same_key_refids(ca)
    found: Dict[int, KnownRevocation] = {}

    def add(serial, revoked_at, reason, invalidity_at, valid_to, caref):
        if serial is not None and serial > 0 and serial not in found:
            found[serial] = KnownRevocation(serial, revoked_at, reason, invalidity_at, valid_to, caref)

    for serial, *facts in reads.records(refids):
        add(int(serial) if serial.isdecimal() else None, *facts)
    unlisted = {int(row.serial_number) for row in reads.no_rev_avail(refids)
                if row.serial_number and row.serial_number.isdecimal()}
    for child in reads.child_cas(ca):
        if is_final(child.revoke_reason):
            add(resolve_record_serial(child), child.revoked_at, child.revoke_reason, child.invalidity_at,
                child.valid_to, child.caref)
    with without_storing():
        others = reads.other_certificates(ca, refids)
    for row in others:
        add(int(row.serial_number), row.revoked_at, row.revoke_reason, None, row.valid_to, row.issuer_caref)
    for row in reads.without_record(refids):
        if is_final(row.revoke_reason):
            add(resolve_record_serial(row), row.revoked_at, row.revoke_reason, row.invalidity_at,
                row.valid_to, row.caref)
    return [known for serial, known in found.items() if serial not in unlisted]


def unlisted_revocations(ca: CA, entries: dict, now=None, refids=None, reads=None) -> List[KnownRevocation]:
    """The known final revocations *entries* does not carry, the oldest first."""
    return sorted((known for known in known_final_revocations(ca, now, refids, reads)
                   if not lists_final(entries, known.serial)),
                  key=lambda known: (known.revoked_at or datetime.min, known.serial))


def missing_from_served_crl(ca: CA, row=None, now=None, refids=None, reads=None, entries=None) -> List[KnownRevocation]:
    """The known final revocations the CRL served for *ca* must carry and does not; [] without a CRL.
    On an uploaded CRL, an entry whose certificate UCM does not hold may have expired: not counted."""
    row = row if row is not None else served_row(ca.id)
    if row is None:
        return []
    from services.crl.external import _served_entries
    entries = entries if entries is not None else _served_entries(ca.id, row.id)
    missing = unlisted_revocations(ca, entries, now, refids, reads)
    if row.is_external:
        return [known for known in missing if known.expiry_known]
    return [known for known in missing if known.serial.bit_length() <= MAX_SERIAL_BITS]


# {ca id: (what the answer was read from, (count, oldest date))}: a cache only, read again from the
# database by every process as soon as the CRL served or the register changes
_GUARD = threading.Lock()
_ANSWERS: Dict[int, tuple] = {}


# CAs read together when their answers are not in the cache: a page asks a few statements, not some per CA
READ_TOGETHER = 50
# Up to this many, the CRL is read through the cache the OCSP responder uses
FEW = 8


class _BatchReads(_Reads):
    """``_Reads`` of several CAs, one statement per table for all of them."""

    def __init__(self, now, records, others, refids):
        super().__init__(now)
        self._children = _grouped((r for r in records if r.revoked and r.caref and (
            r.valid_to is None or r.valid_to > now)), 'caref')
        self._others = others
        self._records = _grouped(_final_records(refids, now), 'caref')
        self._no_rev_avail = _grouped(_no_rev_avail_rows(refids), 'caref')
        self._without_record = _grouped(_revoked_without_record(refids, now), 'caref')

    def records(self, refids):
        return [row for refid in refids for row in self._records.get(refid, ())]

    def no_rev_avail(self, refids):
        return [row for refid in refids for row in self._no_rev_avail.get(refid, ())]

    def child_cas(self, ca):
        return self._children.get(ca.refid, ())

    def other_certificates(self, ca, refids):
        from services.crl.query import signed_by_key
        return signed_by_key(self._others.candidates(ca, refids), refids)

    def without_record(self, refids):
        return [row for refid in refids for row in self._without_record.get(refid, ())]


def _grouped(rows, column) -> dict:
    found = {}
    for row in rows:
        found.setdefault(getattr(row, column), []).append(row)
    return found


class _OtherCertificates:
    """The revoked, unexpired cross-certificates and replaced certificates of every CA, by issuer."""

    def __init__(self, now):
        from models.ca_cross_certificate import CACrossCertificate
        from models.ca_previous_certificate import CAPreviousCertificate
        rows = [row for model in (CACrossCertificate, CAPreviousCertificate) for row in model.query.filter(
            model.revoked.is_(True), or_(model.valid_to.is_(None), model.valid_to > now)).order_by(model.id)]
        self._linked, self._named = _grouped(rows, 'issuer_caref'), _grouped(rows, 'issuer')

    def candidates(self, ca, refids) -> list:
        """Those linked to one of *refids*, then those that only name *ca* as their issuer."""
        linked = [row for refid in refids for row in self._linked.get(refid, ())]
        return linked + [row for row in self._named.get(ca.subject, ()) if row.issuer_caref not in refids]


def cas_with_unlisted(cas, records, latest, now=None) -> Dict[int, tuple]:
    """``{ca id: (count, oldest revocation date)}`` of the CAs of *cas* whose served CRL misses a known
    final revocation. *records*: every CA record, already read; *latest*: ``{ca id: served_row}``."""
    from utils.cert_issuer import same_key_refids
    now = now or utc_now()
    register, others, homonyms = _register_marks(now), _OtherCertificates(now), _grouped(records, 'subject')
    children = {}
    for child in records:
        if child.revoked and child.caref and is_final(child.revoke_reason) and (
                child.valid_to is None or child.valid_to > now):
            children.setdefault(child.caref, []).append((child.id, child.revoked_at))
    found, answers, unknown = {}, {}, []
    for ca in cas:
        row = latest.get(ca.id)
        if row is None:
            continue
        refids = [ca.refid] if not ca.crt else same_key_refids(ca, homonyms.get(ca.subject, ()))
        marks = tuple(register[refid] for refid in refids if refid in register)
        revoked = tuple(sorted(children.get(ca.refid, ()), key=lambda c: c[0]))
        other = tuple((one.__tablename__, one.id, one.revoke_reason) for one in others.candidates(ca, refids))
        if not marks and not revoked and not other:
            continue
        basis = (row.id, marks, revoked, other)
        with _GUARD:
            cached = _ANSWERS.get(ca.id)
        if cached is not None and cached[0] == basis:
            answers[ca.id] = cached[1]
        else:
            unknown.append((ca, row, refids, basis))
    for start in range(0, len(unknown), READ_TOGETHER):
        answers.update(_read_unlisted(unknown[start:start + READ_TOGETHER], records, others, now))
    for ca in cas:
        if answers.get(ca.id, (0, None))[0]:
            found[ca.id] = answers[ca.id]
    return found


def _read_unlisted(unknown, records, others, now) -> Dict[int, tuple]:
    """The answers of ``(ca, served row, refids, basis)``, kept in the cache."""
    from services.crl.external import parsed_entries
    reads = _BatchReads(now, records, others, sorted({refid for _, _, refids, _ in unknown for refid in refids}))
    served = {row_id: parsed_entries(der) or {} for row_id, der in db.session.query(
        CRLMetadata.id, CRLMetadata.crl_der).filter(CRLMetadata.id.in_([row.id for _, row, _, _ in unknown]))
        } if len(unknown) > FEW else {}
    answers = {}
    for ca, row, refids, basis in unknown:
        missing = missing_from_served_crl(ca, row, now, refids, reads, served.get(row.id))
        oldest = min((known.revoked_at for known in missing if known.revoked_at), default=None)
        answers[ca.id] = (len(missing), oldest)
        with _GUARD:
            _ANSWERS[ca.id] = (basis, answers[ca.id])
    return answers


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

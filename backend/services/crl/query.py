import logging
from typing import List, Optional
from sqlalchemy import func, or_, select, true
from models import db, CA, Certificate, KeyRecoveryRequest
from models.crl import CRLMetadata
from services.cert.serial_resolution import resolve_record_serial
from utils.cert_issuer import same_key_refids
from utils.datetime_utils import utc_now
from utils.revocation_reasons import HOLD_REASONS

logger = logging.getLogger(__name__)


def _not_expired(column, now):
    """Rows whose validity has not passed, including those that never said.

    RFC 5280 §5: an expired certificate needs no CRL entry, a client rejects
    it on its own dates. A row with no ``valid_to`` says nothing about its
    dates, and ``column > now`` answers NULL for it — neither true nor false
    — on SQLite and on PostgreSQL alike, so both silently dropped the
    revocation while the OCSP responder, which filters on nothing of the
    sort, went on answering revoked. Unknown expiry is not expiry: the entry
    stays until something says otherwise.
    """
    return or_(column.is_(None), column > now)


def last_signed_at(ca_id: int):
    """thisUpdate of the newest complete CRL UCM signed for the CA, or None."""
    return db.session.query(func.max(CRLMetadata.this_update)).filter(
        CRLMetadata.ca_id == ca_id, CRLMetadata.is_delta.isnot(True),
        CRLMetadata.is_external.isnot(True)).scalar()


def _still_listed(model, now, signed_at):
    """RFC 5280 §3.3: an entry stays until it is on a complete CRL issued after its certificate expired.
    Since *signed_at*, the last one issued listed what had expired before it."""
    if signed_at is None:
        return true()
    return or_(_not_expired(model.valid_to, now), model.valid_to >= signed_at, model.revoked_at >= signed_at)


def _dropped_since(ca):
    """The thisUpdate every CA record publishing the revocations of *ca* has passed: what expired and was
    revoked before it left each of their CRLs. None while one of them has signed none."""
    refids = same_key_refids(ca)
    dates = [last_signed_at(row.id) for row in CA.query.filter(CA.refid.in_(refids))
             if row.id == ca.id or (row.cdp_enabled and row.has_private_key)]
    return None if None in dates else min(dates)


def _revoked_child_cas(ca, now, signed_at=None, retained=False) -> list:
    """Revoked child CAs of ``ca`` whose validity has not passed.
    A revoked child CA is listed from its own row too: its record under
    this CA can be missing (a backup restored without certificates),
    and OCSP already answers revoked from the flag (review of #343)."""
    return CA.query.filter(
        CA.caref == ca.refid,
        CA.revoked == True,
        _still_listed(CA, now, signed_at) if retained else _not_expired(CA.valid_to, now)
    ).all()


def signed_by_key(rows, refids) -> list:
    """The *rows* (cross-certificates, replaced certificates) the key of *refids* signed: a link to a CA
    deleted since is resolved by the signature (``cross_certs.issuer_of``)."""
    from services.ca.cross_certs import issuer_of
    found = []
    for row in rows:
        issuer = None if row.issuer_caref in refids else issuer_of(row)
        if row.issuer_caref in refids or (issuer is not None and issuer.refid in refids):
            found.append(row)
    return found


def _revoked_other_certificates(ca, refids, now, signed_at=None, retained=True) -> list:
    """Revoked cross-certificates and replaced certificates of CAs the key of *ca* (*refids*) signed, listed
    from their own rows too: their record can be missing, as for a child CA."""
    from models.ca_cross_certificate import CACrossCertificate
    from models.ca_previous_certificate import CAPreviousCertificate
    return [row for model in (CACrossCertificate, CAPreviousCertificate) for row in signed_by_key(model.query.filter(
        or_(model.issuer_caref.in_(refids), model.issuer == ca.subject), model.revoked.is_(True),
        _still_listed(model, now, signed_at) if retained else _not_expired(model.valid_to, now)
    ).order_by(model.id).all(), refids)]


_TRUE_WORDS = frozenset({'true', '1', 'yes', 'on'})


def _setting_enabled(key: str) -> bool:
    """A housekeeping flag: on for true/1/yes/on (any case), off otherwise."""
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=key).first()
    if row is None or row.value is None:
        return False
    return str(row.value).strip().lower() in _TRUE_WORDS


def _dedupe_live_records(records: list) -> list:
    """First record of each resolved serial, in the given order.

    Live records hold their certificate, so the integer they resolve to is
    the CRL entry; the column only decides when no integer can be read."""
    kept, seen_ints, seen_columns = [], set(), set()
    for record in records:
        serial_int = resolve_record_serial(record)
        if serial_int is not None:
            if serial_int in seen_ints:
                continue
            seen_ints.add(serial_int)
        else:
            column = getattr(record, 'serial_number', None)
            if column is not None and column in seen_columns:
                continue
        column = getattr(record, 'serial_number', None)
        if column is not None:
            seen_columns.add(column)
        kept.append(record)
    return kept


def _without_no_rev_avail(records: list, refids) -> list:
    """RFC 9608 §2: a CRL never lists a noRevAvail certificate, whatever record names its serial."""
    from utils.serial_format import canonical_serial
    columns = sorted({canonical_serial(r.serial_number) for r in records if r.serial_number})
    unlisted = set()
    for start in range(0, len(columns), 500):
        unlisted.update(serial for (serial,) in db.session.query(Certificate.serial_number).filter(
            Certificate.caref.in_(refids), Certificate.no_rev_avail.is_(True),
            Certificate.serial_number.in_(columns[start:start + 500])))
    return [r for r in records if canonical_serial(r.serial_number) not in unlisted] if unlisted else records


class CRLQueryMixin:
    @staticmethod
    def get_revoked_certificates(ca_id: int, delta: bool = False) -> list:
        """Revoked entries the full CRL (or with ``delta``, the delta CRL) of this CA
        carries; the revoked child CAs come from ``_revoked_child_cas``, the other
        certificates of a CA's key from ``_revoked_other_certificates``."""
        ca = db.session.get(CA, ca_id)
        if not ca:
            raise ValueError(f"CA with id {ca_id} not found")
        from models.revoked_serial import RevokedSerial
        now, signed_at = utc_now(), last_signed_at(ca_id)
        refids = same_key_refids(ca)
        certificates = Certificate.query.filter(
            Certificate.caref.in_(refids),
            Certificate.revoked == True,  # noqa: E712
            Certificate.no_rev_avail.isnot(True),  # RFC 9608: its revocation is local
            _still_listed(Certificate, now, signed_at),
        ).order_by(Certificate.id).all()
        child_cas = sorted(_revoked_child_cas(ca, now, signed_at, retained=True), key=lambda c: c.id)
        from services.cert.issued_lookup import answered_revocation, gravest_records_by_serial, revocation_order
        # Every record of the key in one query, expired ones included as persisted_revocation reads them
        records = _without_no_rev_avail(RevokedSerial.query.filter(RevokedSerial.caref.in_(refids)).all(), refids)
        by_serial = gravest_records_by_serial(records)
        # A held row under a final record of its serial is listed with the graver reason, as OCSP
        certificates = [answered_revocation(c, ca, by_serial, delta=delta) for c in certificates]
        # The certificate record comes first: it carries the invalidity date
        live = _dedupe_live_records(certificates + child_cas)
        # Gravest record of a serial first, as persisted_revocation answers OCSP
        persisted = sorted((r for r in records if signed_at is None or r.valid_to is None or r.valid_to > now
                            or r.valid_to >= signed_at or (r.revoked_at and r.revoked_at >= signed_at)),
                           key=revocation_order)
        entries = live + CRLQueryMixin._filter_orphan_serials(persisted, live)
        # After the records, which carry the invalidity date
        entries += CRLQueryMixin._filter_orphan_serials(_revoked_other_certificates(ca, refids, now, signed_at), entries)
        from services.cabf.revocation import in_mode
        if in_mode(ca):
            # The mode signs no CRL holding a suspension (BR 4.9.13): one that expired would stop it for good
            entries = [e for e in entries if e.revoke_reason not in HOLD_REASONS
                       or e.valid_to is None or e.valid_to > now]
        return entries

    @staticmethod
    def _filter_orphan_serials(revoked_serials: List, live_records: List) -> List:
        """Revocation records a CRL must still carry once the live records are listed.

        Dropped: a serial a live record already lists (identical column or
        same resolved integer, as ``same_serial``), and repeats of a serial
        kept earlier in the list. A record says revoked whichever row it is linked to."""
        listed_columns, listed_ints = set(), set()

        def _remember(record):
            column = getattr(record, 'serial_number', None)
            if column is not None:
                listed_columns.add(column)
            serial_int = resolve_record_serial(record)
            if serial_int is not None:
                listed_ints.add(serial_int)

        def _listed(record) -> bool:
            column = getattr(record, 'serial_number', None)
            if column is not None and column in listed_columns:
                return True
            serial_int = resolve_record_serial(record)
            return serial_int is not None and serial_int in listed_ints

        for record in live_records:
            _remember(record)

        kept = []
        for record in revoked_serials:
            if _listed(record):
                continue
            _remember(record)
            kept.append(record)
        return kept

    @staticmethod
    def purge_stale_revoked_serials(ca_id) -> int:
        """Delete this CA's revocation records whose ``valid_to`` has passed, once no CRL owes them."""
        ca = db.session.get(CA, ca_id)
        dropped = _dropped_since(ca) if ca else None
        if dropped is None:
            return 0
        from models.revoked_serial import RevokedSerial
        try:
            count = RevokedSerial.query.filter(
                RevokedSerial.caref == ca.refid,
                RevokedSerial.valid_to < min(dropped, utc_now()), RevokedSerial.revoked_at < dropped,
            ).delete(synchronize_session=False)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"CRL: purge of stale revoked serials failed for CA {ca_id}: {e}",
                         exc_info=True)
            return 0
        if count:
            logger.info(f"CRL: purged {count} stale revoked serial(s) for CA {ca_id}")
        return count

    @staticmethod
    def is_auto_delete_enabled():
        return _setting_enabled('crl_auto_delete_expired_revoked')

    @staticmethod
    def is_purge_stale_serials_enabled():
        return _setting_enabled('crl_auto_purge_stale_serials')

    @staticmethod
    def purge_expired_revoked_certificates(ca_id) -> int:
        """Delete this CA's revoked certificates whose ``valid_to`` has passed,
        through the deletion service once no CRL owes them; a row without ``valid_to`` is kept."""
        ca = db.session.get(CA, ca_id)
        dropped = _dropped_since(ca) if ca else None
        if dropped is None:
            return 0
        from services.cert.service import CertificateService
        cert_ids = [row.id for row in Certificate.query.with_entities(Certificate.id).filter(
            Certificate.caref == ca.refid,
            Certificate.revoked == True,  # noqa: E712
            Certificate.valid_to.isnot(None),
            Certificate.valid_to < min(dropped, utc_now()),
            or_(Certificate.revoked_at.is_(None), Certificate.revoked_at < dropped),
            # What the key of an earlier version, or one being recovered, encrypted is read with it only
            or_(Certificate.replaced_at.is_(None), Certificate.prv.is_(None), Certificate.prv == ''),
            Certificate.id.notin_(select(KeyRecoveryRequest.cert_id).where(
                KeyRecoveryRequest.status.in_(KeyRecoveryRequest.OPEN_STATUSES))),
        ).order_by(Certificate.id).all()]
        deleted = 0
        for cert_id in cert_ids:
            try:
                if CertificateService.delete_certificate(cert_id, username='system'):
                    deleted += 1
            except Exception as e:
                db.session.rollback()
                logger.error(f"CRL: could not delete expired revoked certificate {cert_id}: {e}",
                             exc_info=True)
        if deleted:
            logger.info(f"CRL: deleted {deleted} expired revoked certificate(s) of CA {ca_id}")
        return deleted

    @staticmethod
    def get_latest_crl(ca_id: int) -> Optional[CRLMetadata]:
        return CRLMetadata.query.filter_by(
            ca_id=ca_id, is_delta=False
        ).order_by(CRLMetadata.crl_number.desc()).first()

    @staticmethod
    def get_latest_crl_by_refid(ca_refid: str) -> Optional[CRLMetadata]:
        ca = CA.query.filter_by(refid=ca_refid).first()
        if not ca:
            return None
        return CRLQueryMixin.get_latest_crl(ca.id)

    @staticmethod
    def get_crl_pem(ca_refid: str) -> Optional[str]:
        crl = CRLQueryMixin.get_latest_crl_by_refid(ca_refid)
        return crl.crl_pem if crl else None

    @staticmethod
    def get_crl_der(ca_refid: str) -> Optional[bytes]:
        crl = CRLQueryMixin.get_latest_crl_by_refid(ca_refid)
        return crl.crl_der if crl else None

    @staticmethod
    def get_latest_delta_crl(ca_id: int) -> Optional[CRLMetadata]:
        return CRLMetadata.query.filter_by(
            ca_id=ca_id, is_delta=True
        ).order_by(CRLMetadata.crl_number.desc()).first()

    @staticmethod
    def get_latest_base_crl(ca_id: int) -> Optional[CRLMetadata]:
        return CRLMetadata.query.filter_by(
            ca_id=ca_id, is_delta=False
        ).order_by(CRLMetadata.crl_number.desc()).first()

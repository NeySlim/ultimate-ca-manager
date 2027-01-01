"""Externally-signed CRL upload for key-less / offline CAs (#302).

UCM can hold a CA it cannot sign for: an offline CA whose key was
file-exported and wiped, the certificate-only import of an external root,
or the (externally held) parent of an external-CSR intermediate. Revocations
decided next to that CA's offline key are published by generating the CRL
in the air-gapped environment and uploading it here; UCM validates it and
serves it on the CA's existing CDP path, and OCSP consults it for that
issuer's serials.
"""
import base64
import logging
import threading
from typing import Optional, Tuple

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

from models import db, CA
from models.crl import CRLMetadata
from utils.revocation_reasons import HOLD_REASONS
from utils.signature_check import crl_signature_valid

logger = logging.getLogger(__name__)


class ExternalCRLConflict(ValueError):
    """Upload refused because of CA state or CRL monotonicity, not content."""


class ExternalCRLIncomplete(ExternalCRLConflict):
    """The uploaded CRL lacks revocations UCM knows as final: nothing is installed until exactly these
    are confirmed. ``report`` names them (services/crl/missing.py)."""

    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


# Parsed-entry cache: ca_id -> (crl_metadata_id, {serial: (revoked_at, reason flag, invalidity)}).
# Invalidated when a newer CRL row is served (id mismatch) or on upload.
_ENTRY_CACHE_GUARD = threading.Lock()
_ENTRY_CACHE = {}
_ENTRY_CACHE_MAX_CAS = 32


def _naive_utc(value):
    """DB stores naive UTC — align aware datetimes from cryptography."""
    if value is None:
        return None
    return value.replace(tzinfo=None) if value.tzinfo else value


def _load_crl(raw: bytes) -> x509.CertificateRevocationList:
    try:
        return x509.load_pem_x509_crl(raw, default_backend())
    except Exception:
        pass
    return x509.load_der_x509_crl(raw, default_backend())


def _own_entries(crl, tolerant=False):
    """The entries of *crl* that belong to its issuer. RFC 5280 5.3.3: in an indirect CRL an entry
    belongs to the issuer its certificateIssuer names, and the following entries inherit it.
    *tolerant*: an entry whose extensions cannot be read inherits it too, instead of raising."""
    own = True
    for entry in crl:
        try:
            names = entry.extensions.get_extension_for_class(x509.CertificateIssuer).value
        except x509.ExtensionNotFound:
            names = None
        except ValueError:
            if not tolerant:
                raise
            names = None
        if names is not None:
            own = crl.issuer in names.get_values_for_type(x509.DirectoryName)
        if own:
            yield entry


def _crl_number(crl: x509.CertificateRevocationList) -> Optional[int]:
    try:
        return crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number
    except x509.ExtensionNotFound:
        return None


def _entry_reason(entry) -> Optional[x509.ReasonFlags]:
    try:
        return entry.extensions.get_extension_for_class(x509.CRLReason).value.reason
    except x509.ExtensionNotFound:
        return None


def _entry_invalidity(entry):
    """The entry's invalidityDate (RFC 5280 5.3.2), naive UTC, or None."""
    try:
        value = entry.extensions.get_extension_for_class(x509.InvalidityDate).value
    except x509.ExtensionNotFound:
        return None
    return _naive_utc(getattr(value, 'invalidity_date_utc', None) or value.invalidity_date)


def _reason_name(flag) -> str:
    """The stored spelling of a CRLReason, 'unspecified' when the entry has none."""
    from utils.revocation_reasons import REASON_BY_CODE, REASON_CODES
    return REASON_BY_CODE.get(REASON_CODES.get(flag), 'unspecified') if flag is not None else 'unspecified'


def _external_crl_subjects() -> frozenset:
    """Subjects of the CAs that serve an uploaded CRL, asked once per request: a twin shares its
    subject, so an issuer outside this set serves none and costs no further query."""
    from flask import has_app_context
    if not has_app_context():
        return frozenset()  # a CA described without a database (a parsed file) has no issuer CRL
    from models.ca import _request_cache
    cache = _request_cache('_ucm_external_hold')
    if cache is not None and '_subjects' in cache:
        return cache['_subjects']
    found = frozenset(subject for (subject,) in db.session.query(CA.subject).join(
        CRLMetadata, CRLMetadata.ca_id == CA.id).filter(CRLMetadata.is_external.is_(True)).distinct())
    if cache is not None:
        cache['_subjects'] = found
    return found


def _any_external_crl() -> bool:
    """Whether some CA serves an uploaded CRL: without one nothing is on hold."""
    return bool(_external_crl_subjects())


def _latest_issuer_crl(parent):
    """The most recent base CRL served by *parent* or a record of its key: (id, ca_id, is_external)
    or None. Memoized per issuer for the request: a list of CAs asks it once per parent."""
    from models.ca import _request_cache
    if parent.subject not in _external_crl_subjects():
        return None
    cache = _request_cache('_ucm_external_hold')
    key = ('_latest', parent.id)
    if cache is not None and key in cache:
        return cache[key]
    from services.ocsp_service import twin_ca_ids
    row = db.session.query(CRLMetadata.id, CRLMetadata.ca_id, CRLMetadata.is_external).filter(
        CRLMetadata.ca_id.in_(twin_ca_ids(parent.id)), CRLMetadata.is_delta.is_(False)).order_by(
        CRLMetadata.this_update.desc(), CRLMetadata.crl_number.desc(), CRLMetadata.id.desc()).first()
    if cache is not None:
        cache[key] = row
    return row


def _issuer_entry(ca):
    """(revoked_at, reason flag, invalidity) of *ca*'s current certificate in the latest base CRL of
    its issuer when that CRL is an uploaded one, else None. Read from the database each time (HA)."""
    if not ca.crt or not _any_external_crl():
        return None
    serial = ca.certificate_serial
    parent = ca.issuing_ca() if serial is not None else None
    if parent is None or parent.id is None:
        return None
    row = _latest_issuer_crl(parent)
    if row is None or not row.is_external:
        return None
    return _served_entries(row.ca_id, row.id).get(serial)


def listing(ca):
    """What the latest base CRL of *ca*'s issuer, an uploaded one, says of its current certificate:
    ('hold', (since, 'certificateHold')), ('revoked', (revoked_at, reason, invalidity)) or None.
    None once the CA row is revoked; removeFromCRL is ignored in a base CRL."""
    if ca.revoked:
        return None
    entry = _issuer_entry(ca)
    if entry is None or entry[1] == x509.ReasonFlags.remove_from_crl:
        # A CRL UCM signs carries the hold its register keeps: the CA stays on hold with it
        record = ca.persisted_hold()
        return ('hold', (record.revoked_at, 'certificateHold')) if record is not None else None
    if entry[1] == x509.ReasonFlags.certificate_hold:
        return 'hold', (entry[0], 'certificateHold')
    return 'revoked', (entry[0], _reason_name(entry[1]), entry[2])


def hold_entry(ca):
    """(held since, 'certificateHold') while the latest base CRL of *ca*'s issuer lists its current
    certificate on hold, or its register keeps it so; None otherwise. A revoked CA is not on hold."""
    found = listing(ca)
    return found[1] if found is not None and found[0] == 'hold' else None


def _permanent(entry) -> bool:
    return entry is not None and entry[1] not in (x509.ReasonFlags.certificate_hold,
                                                  x509.ReasonFlags.remove_from_crl)


def _revoke_from_entry(ca, parent, entry, username='system'):
    """Revoke *ca* under *parent* as revoke_ca does, with the entry's date, reason and invalidity:
    the parent's record (published, the CRL lists it) and the CA's columns. No commit; returns
    whether the CA was not revoked before."""
    from models import RevokedSerial
    from utils.serial_format import canonical_serial
    serial = ca.certificate_serial
    column = canonical_serial(serial)
    record = (RevokedSerial.query.filter_by(caref=parent.refid, serial_number=column)
              .order_by(RevokedSerial.id).first())
    on_hold = record is not None and record.revoke_reason in HOLD_REASONS
    was_revoked = bool(ca.revoked) or (record is not None and not on_hold)
    if on_hold:
        # A suspension made final takes the entry's date and reason
        record.revoked_at, record.revoke_reason, record.invalidity_at = (
            entry[0], _reason_name(entry[1]), entry[2])
        record.published = True
    elif record is None:
        revoked_at, reason, invalidity = entry
        cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend())
        record = RevokedSerial(
            caref=parent.refid, serial_number=column, revoked_at=revoked_at,
            revoke_reason=_reason_name(reason), invalidity_at=invalidity,
            valid_to=_naive_utc(cert.not_valid_after_utc), certificate_id=None, published=True)
        db.session.add(record)
    elif not record.published:
        record.published = True
    if not record.expiry_known:
        cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend())
        record.valid_to = _naive_utc(cert.not_valid_after_utc)
    # The serial of the certificate held now, as revoke_ca writes it
    ca.serial_number = str(serial)
    if not ca.revoked:
        ca.revoked = True
        ca.revoked_at = record.revoked_at
        ca.revoke_reason = record.revoke_reason
        ca.invalidity_at = record.invalidity_at
    if ca.id is not None:
        from services.ca.cross_certs import stop_serving
        stop_serving(ca)
        # A revocation of this CA waiting for approval is closed by this one, as revoke_ca closes it
        from services.approval_gate import nothing_left_to_revoke, resolve_moot_requests
        from services.ca.key_certificates import still_valid
        resolve_moot_requests('ca_revocation', 'target_ca_id', ca.id, outcome='approved', username=username,
                              reason="Revoked by the issuer's external CRL", commit=False,
                              naming=nothing_left_to_revoke(still_valid(ca)))
    return not was_revoked


def revoke_from_served_crl(ca) -> bool:
    """A CA created from an imported certificate that the issuer's served external CRL revokes for
    good arrives revoked (#494). No commit; returns whether it applied."""
    entry = _issuer_entry(ca)
    if not _permanent(entry):
        return False
    return _revoke_from_entry(ca, ca.issuing_ca(), entry)


def _managed_children(ca):
    """The CAs whose current certificate *ca*'s key signed (any record of that key), with that issuer."""
    from sqlalchemy import or_
    from utils.cert_issuer import same_key_refids
    refids = set(same_key_refids(ca))
    found = []
    for child in CA.query.filter(or_(CA.issuer == ca.subject, CA.caref.in_(refids)),
                                 CA.refid.notin_(refids)).order_by(CA.id).all():
        if not child.crt:
            continue
        parent = child.issuing_ca()
        if parent is not None and parent.refid in refids and child.certificate_serial is not None:
            found.append((child, parent))
    return found


def _sync_listed_cas(ca, crl, children, username='system'):
    """Apply what *crl* says of *children* (``(child, parent, held before)``): a permanent entry revokes,
    certificateHold suspends (read at issuance, nothing stored). Returns the effects to audit."""
    # removeFromCRL is ignored in a base CRL (warned above): its serial reads as not listed
    entries = {entry.serial_number: entry for entry in _own_entries(crl)
               if _entry_reason(entry) != x509.ReasonFlags.remove_from_crl}
    effects = []
    for child, parent, held_before in children:
        entry = entries.get(child.certificate_serial)
        if entry is None:
            if held_before:
                effects.append(('lifted', child, None))
            continue
        flag = _entry_reason(entry)
        facts = (_naive_utc(entry.revocation_date_utc), flag, _entry_invalidity(entry))
        if flag == x509.ReasonFlags.certificate_hold:
            if not child.revoked:
                effects.append(('held', child, facts) if not held_before else ('still_held', child, facts))
            continue
        if _revoke_from_entry(child, parent, facts, username):
            effects.append(('revoked', child, facts))
    return effects


def _audit_effects(effects, ca, number, username):
    from services.audit_service import AuditService
    for kind, child, facts in effects:
        if kind == 'revoked':
            revoked_at, flag, invalidity = facts
            details = (f"CA {child.descr} revoked by the external CRL #{number} of CA {ca.descr}: "
                       f"reason {_reason_name(flag)}, revoked at {revoked_at.isoformat()}"
                       + (f", invalidity date {invalidity.isoformat()}" if invalidity else '')
                       + f"; CRL imported by {username}")
            AuditService.log_ca('ca_revoked_by_external_crl', child, details, username=username)
        elif kind == 'held':
            AuditService.log_ca(
                'ca_held_by_external_crl', child,
                f"CA {child.descr} on hold (certificateHold) in the external CRL #{number} of CA {ca.descr} "
                f"since {facts[0].isoformat()}: it cannot issue while a CRL lists it; CRL imported by {username}",
                username=username)
        elif kind == 'lifted':
            AuditService.log_ca(
                'ca_hold_lifted_by_external_crl', child,
                f"CA {child.descr} is no longer on hold: the external CRL #{number} of CA {ca.descr} "
                f"does not list it; CRL imported by {username}",
                username=username)


class ExternalCRLMixin:

    @staticmethod
    def install_external_crl(ca_id: int, raw: bytes, username: str = 'system',
                             confirm_missing: Optional[str] = None) -> CRLMetadata:
        """Validate and store an externally-generated CRL for a key-less/offline CA.

        Raises ValueError on invalid content (parse/issuer/signature/profile)
        and ExternalCRLConflict when the CA can sign for itself or the CRL is
        not newer than the one currently served. A CRL without a revocation UCM knows
        as final raises ExternalCRLIncomplete unless *confirm_missing* is the fingerprint
        of exactly the revocations it lacks (RFC 5280 §3.3).
        """
        from .register import (RegisterIncomplete, announce_lifted, follow_holds, fits_register,
                               record_pending_crls, waits_for_a_newer_crl)
        known = db.session.get(CA, ca_id)
        if known is not None and known.crt:
            try:
                record_pending_crls(known, username)  # what an earlier CRL revoked counts below
            except RegisterIncomplete:
                db.session.rollback()  # set aside below, once this newer CRL is recorded
        # Locked as a lift locks it (PostgreSQL): a lift never runs between this check and the commit
        ca = CA.query.filter_by(id=ca_id).with_for_update().populate_existing().first()
        if not ca:
            raise ValueError(f"CA with id {ca_id} not found")

        if not ca.crt:
            raise ExternalCRLConflict(
                "CA is awaiting its certificate: cannot validate a CRL without it"
            )
        if ca.has_private_key and not ca.offline and not waits_for_a_newer_crl(ca):
            raise ExternalCRLConflict(
                "CA holds its private key and signs its own CRLs: "
                "external CRL upload is only for key-less or offline CAs"
            )

        try:
            crl = _load_crl(raw)
        except Exception:
            raise ValueError("Invalid CRL file: expected PEM or DER")

        ca_cert_pem = base64.b64decode(ca.crt)
        ca_cert = x509.load_pem_x509_certificate(ca_cert_pem, default_backend())

        if crl.issuer != ca_cert.subject:
            raise ValueError(
                "CRL issuer does not match this CA's subject "
                f"({crl.issuer.rfc4514_string()!r} != {ca_cert.subject.rfc4514_string()!r})"
            )

        try:
            signature_valid = crl_signature_valid(crl, ca_cert.public_key())
        except Exception as e:
            logger.warning(f"External CRL signature check failed for CA {ca_id}: {e}")
            signature_valid = False
        if not signature_valid:
            raise ValueError("CRL signature does not verify against this CA's certificate")

        try:
            crl.extensions.get_extension_for_class(x509.DeltaCRLIndicator)
            raise ValueError(
                "Delta CRLs are not supported for external upload: upload the complete CRL"
            )
        except x509.ExtensionNotFound:
            pass

        from services.cabf import revocation as cabf_revocation
        if cabf_revocation.in_mode(ca):
            # BR 4.9.13, 7.2: what an offline CA in the CA/Browser Forum mode publishes passes the gate's checks
            from services.cabf import CabfRefused
            from services.cabf.crl_checks import signed_crl_violations
            from services.cabf.gate import issuer_facts
            violations = signed_crl_violations(crl.public_bytes(serialization.Encoding.DER), crl.tbs_certlist_bytes,
                                               issuer_facts(ca), cabf_revocation.authority_only(ca))
            if violations:
                raise CabfRefused(violations)

        this_update = _naive_utc(crl.last_update_utc)
        next_update = _naive_utc(crl.next_update_utc)
        if not next_update:
            raise ValueError(
                "CRL has no nextUpdate: conforming CRL issuers must include it (RFC 5280 §5.1.2.5)"
            )

        from .numbering import (MAX_CRL_NUMBER, allocate_crl_number, locked_crl_number_floor,
                                raise_crl_number_floor)
        number = _crl_number(crl)
        if number is not None and number > MAX_CRL_NUMBER:
            # RFC 5280 §5.2.3 allows 20 octets; a longer one is not printed
            shown = number if number.bit_length() <= 160 else f'of {number.bit_length()} bits'
            raise ValueError(f"CRL number {shown} is above {MAX_CRL_NUMBER}, the highest UCM can keep")
        latest = CRLMetadata.query.filter_by(ca_id=ca.id, is_delta=False).order_by(
            CRLMetadata.crl_number.desc()
        ).first()
        if latest:
            if this_update < latest.this_update:
                raise ExternalCRLConflict(
                    "CRL is older than the currently served one "
                    f"(thisUpdate {this_update.isoformat()} < {latest.this_update.isoformat()})"
                )
            if number is not None:
                if number < latest.crl_number:
                    raise ExternalCRLConflict(
                        f"CRL number {number} is lower than the currently served "
                        f"CRL number {latest.crl_number}: numbers must increase monotonically"
                    )
                if number == latest.crl_number and this_update == latest.this_update:
                    raise ExternalCRLConflict("This CRL is already being served")

        # No CRLNumber extension (e.g. plain `openssl ca -gencrl`): keep the
        # internal counter monotonic so ordering and future self-signed CRLs
        # (after a restore) stay consistent.
        if number is None:
            stored_number = allocate_crl_number(ca, ca_cert)
        else:
            # The counter outlives the served rows (restore, re-import): a number
            # at or below it was already published, unless it is a row still here.
            floor = locked_crl_number_floor(ca, ca_cert)
            exists = CRLMetadata.query.filter_by(ca_id=ca.id, crl_number=number).first()
            if number < floor or (number == floor and exists is None):
                db.session.rollback()
                raise ExternalCRLConflict(
                    f"CRL number {number} is not above {floor}, the highest number this "
                    "CA has published: numbers must increase monotonically")
            raise_crl_number_floor(ca, ca_cert, number)
            if exists is not None:
                db.session.rollback()
                # RFC 5280 §5.2.3: two CRLs of one issuer MUST NOT share a number
                raise ExternalCRLConflict(
                    f"CRL number {number} is already used by another CRL of this CA")
            stored_number = number

        parsed = _parsed(crl)
        previous = _served_entries(ca.id, latest.id) if latest else None
        from .missing import missing_report
        report = missing_report(ca, parsed, previous)
        if report['count'] and report['fingerprint'] != confirm_missing:
            db.session.rollback()
            raise ExternalCRLIncomplete(report['message'], report)

        for entry in _own_entries(crl):
            if _entry_reason(entry) == x509.ReasonFlags.remove_from_crl:
                # RFC 5280 5.3.1: removeFromCRL belongs to delta CRLs only
                logger.warning("External CRL of CA %s lists serial %x with removeFromCRL: ignored in a base CRL",
                               ca.descr, entry.serial_number)
        # Read before the new row is served: which listed CA was already on hold
        children = [(child, parent, hold_entry(child) is not None) for child, parent in _managed_children(ca)]

        entries = len(crl)
        crl_metadata = CRLMetadata(
            ca_id=ca.id,
            crl_number=stored_number,
            this_update=this_update,
            next_update=next_update,
            crl_pem=crl.public_bytes(serialization.Encoding.PEM).decode('utf-8'),
            crl_der=crl.public_bytes(serialization.Encoding.DER),
            revoked_count=entries,
            generated_by=username,
            is_delta=False,
            base_crl_number=None,
            is_external=True,
        )
        db.session.add(crl_metadata)
        # What this CRL lists reaches relying parties: its records may never be lifted (#450)
        from services.cert.local_revocation import publish_serials
        publish_serials(ca, [serial for serial in parsed if fits_register(serial)])
        # Same transaction as the CRL: a refused CRL revokes nothing (#494)
        effects = _sync_listed_cas(ca, crl, children, username)
        lifted = follow_holds(ca, parsed, stored_number, username)

        # Drop the CA's cached OCSP responses in the same transaction: a
        # pre-generated 'good' answer must not outlive a CRL that revokes the
        # serial (RFC 6960 freshness — same rule as revocation elsewhere).
        from models import OCSPResponse
        from services.ocsp_service import twin_ca_ids
        purged = OCSPResponse.query.filter(OCSPResponse.ca_id.in_(twin_ca_ids(ca.id))).delete(
            synchronize_session=False)

        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        with _ENTRY_CACHE_GUARD:
            _ENTRY_CACHE.pop(ca.id, None)
        unreadable = []
        try:
            # By batches, outside the install: cut short, the next pass or the next CRL takes it up
            record_pending_crls(ca, username, set_aside=unreadable)
        except Exception as e:
            db.session.rollback()
            logger.error("External CRL #%s of CA %s: its revocations are not all recorded yet: %s",
                         stored_number, ca_id, e, exc_info=True)

        # After the commit: written before it, an audit failure rolled back
        # the installed CRL and the purge of the cached responses with it,
        # while the caller was told the CRL was in place.
        from services.audit_service import AuditService
        AuditService.log_ca(
            'install_external_crl', ca,
            f"Installed externally-signed CRL #{stored_number} for CA {ca.descr} "
            f"({entries} entries, nextUpdate {next_update.isoformat()}, "
            f"{purged} cached OCSP response(s) invalidated)"
            + (f"; confirmed without {report['count']} revocation(s) UCM knows: {report['named']}"
               if report['count'] else ''),
            username=username,
        )
        _audit_effects(effects, ca, stored_number, username)
        announce_lifted(lifted, username)
        from services.approval_gate import record_cancellations
        record_cancellations()
        from models.ca import clear_request_caches
        clear_request_caches()
        # A CA this CRL revokes or holds signs no one in: the sessions of its certificates end now
        from auth.certificate_sessions import close_sessions_under_ca
        for kind, child, _ in effects:
            if kind in ('revoked', 'held'):
                state = 'revoked' if kind == 'revoked' else 'put on hold'
                close_sessions_under_ca(child, f'their CA {child.descr} was {state} by the external CRL '
                                               f'#{stored_number} of CA {ca.descr}', username=username)
        crl_metadata.ca_effects = {
            'revoked_cas': sum(1 for kind, _, _ in effects if kind == 'revoked'),
            'held_cas': sum(1 for kind, _, _ in effects if kind in ('held', 'still_held')),
        }

        crl_metadata.missing_report = report if report['count'] else None
        crl_metadata.set_aside = len(unreadable)

        logger.info(
            f"Installed external CRL #{stored_number} for CA {ca.descr} ({entries} entries)"
        )
        from services.events import event_bus
        event_bus.emit(
            'crl.updated',
            {'crl': {
                'id': crl_metadata.id,
                'ca_id': ca.id,
                'crl_number': stored_number,
                'is_external': True,
            }},
            ca_refid=ca.refid,
            meta={'actor': username},
        )
        return crl_metadata

    @staticmethod
    def get_external_revocation(ca_id: int, serial_int: int) -> Optional[Tuple]:
        """Revocation info for a serial from the CA's served external CRL.

        Returns (revoked_at, reason ReasonFlags or None) when the latest served
        CRL for this CA is an external upload containing the serial, else None.
        Entries are parsed once per CRL row and cached for OCSP lookups.
        """
        row = db.session.query(
            CRLMetadata.id, CRLMetadata.is_external
        ).filter_by(ca_id=ca_id, is_delta=False).order_by(
            CRLMetadata.crl_number.desc()
        ).first()
        if not row or not row.is_external:
            return None

        entry = _served_entries(ca_id, row.id).get(serial_int)
        return entry[:2] if entry is not None else None


def _served_entries(ca_id: int, row_id: int) -> dict:
    """{serial: (revoked_at, reason flag, invalidity)} of CRL row *row_id* of CA *ca_id*, parsed once.
    The row is immutable: the cache can only miss a newer one, which its id tells apart."""
    with _ENTRY_CACHE_GUARD:
        cached = _ENTRY_CACHE.get(ca_id)
    if cached and cached[0] == row_id:
        return cached[1]
    full = db.session.get(CRLMetadata, row_id)
    if not full or not full.crl_der:
        return {}
    mapping = stored_entries(full)
    if mapping is None:
        return {}
    with _ENTRY_CACHE_GUARD:
        if len(_ENTRY_CACHE) >= _ENTRY_CACHE_MAX_CAS:
            _ENTRY_CACHE.clear()
        _ENTRY_CACHE[ca_id] = (row_id, mapping)
    return mapping


def _parsed(crl) -> dict:
    return {entry.serial_number: (_naive_utc(entry.revocation_date_utc), _entry_reason(entry),
                                  _entry_invalidity(entry))
            for entry in _own_entries(crl)}


def _facts_as_stored(entry) -> tuple:
    """Of an entry a release before 3.14 took unread: revoked without a reason when that cannot be read."""
    try:
        return _naive_utc(entry.revocation_date_utc), _entry_reason(entry), _entry_invalidity(entry)
    except ValueError as e:
        logger.warning("Stored CRL: entry %x revoked without its extensions: %s", entry.serial_number, e)
        return _naive_utc(entry.revocation_date_utc), None, None


def stored_entries(row) -> Optional[dict]:
    """The entries of CRL *row*, from its PEM when its DER cannot be read; None when neither can."""
    entries = parsed_entries(row.crl_der)
    return entries if entries is not None else parsed_entries((row.crl_pem or '').encode())


def parsed_entries(raw) -> Optional[dict]:
    """{serial: (revoked_at, reason flag, invalidity)} of a stored CRL; None when it cannot be read."""
    try:
        return {entry.serial_number: _facts_as_stored(entry) for entry in _own_entries(_load_crl(raw), tolerant=True)}
    except Exception as e:
        logger.error(f"Failed to parse a stored CRL: {e}")
        return None

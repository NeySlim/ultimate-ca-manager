"""Cross-certificates of a CA's key (#400): attach, serve, revoke, detach.

A cross-certificate carries the CA's subject and key under another issuer. It
sits beside the CA's own certificate, never in place of it. At most one per CA
is served; a revoked, expired or not yet valid one, or one of a revoked CA, is kept and exportable
but never served.
"""
import base64
import hashlib
import contextlib
import contextvars
import logging
from typing import List, Optional, Tuple

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, db
from models.ca_cross_certificate import CACrossCertificate
from services import compromised_keys
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


class CrossCertError(Exception):
    """A refusal with the HTTP status and a stable code the UI can act on; of a 'duplicate', *holder*
    is the CA that has the certificate."""

    def __init__(self, message, status=400, code='invalid', holder=None):
        super().__init__(message)
        self.message, self.status, self.code, self.holder = message, status, code, holder

    problem_type = None

    @property
    def details(self):
        return {'code': self.code}


class CrossCertKeyCompromised(CrossCertError):
    """The key was revoked as compromised: its certificates are served by no CA, and held only to be revoked."""
    problem_type = compromised_keys.PROBLEM_TYPE

    def __init__(self, refusal):
        super().__init__(compromised_keys.told(refusal), 409, 'ca_key_compromised')
        self.refusal = refusal

    @property
    def details(self):
        return {**(compromised_keys.named(self.refusal) or {}), 'code': self.code}


def parse_certificate(data) -> x509.Certificate:
    """A certificate from PEM, base64 PEM or DER bytes/text."""
    if data is not None and not isinstance(data, (str, bytes, bytearray)):
        raise CrossCertError('Certificate must be text or bytes')
    raw = data.encode() if isinstance(data, str) else bytes(data or b'')
    raw = raw.strip()
    if not raw:
        raise CrossCertError('Certificate is required')
    if raw.startswith(b'-----BEGIN'):
        loaders = [x509.load_pem_x509_certificate]
    else:
        try:
            decoded = base64.b64decode(raw, validate=True)
        except Exception:
            decoded = None
        if decoded and decoded.lstrip().startswith(b'-----BEGIN'):
            raw, loaders = decoded, [x509.load_pem_x509_certificate]
        else:
            loaders = [x509.load_der_x509_certificate]
    from utils.certificate_readability import UnreadableCertificate, require_readable_extensions
    for load in loaders:
        try:
            cert = load(raw)
        except Exception:
            continue
        try:
            return require_readable_extensions(cert)
        except UnreadableCertificate as e:
            raise CrossCertError(str(e), 400, 'unreadable_extensions') from e
    raise CrossCertError('Certificate could not be parsed')


def _spki(cert):
    try:
        return cert.public_key().public_bytes(serialization.Encoding.DER,
                                              serialization.PublicFormat.SubjectPublicKeyInfo)
    except UnsupportedAlgorithm as e:
        raise CrossCertError('The key algorithm is not supported', 409, 'unsupported_key') from e


def _naive(moment):
    return moment.replace(tzinfo=None)


def _load_record(record) -> Optional[x509.Certificate]:
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(record.crt))
    except Exception:
        return None


def _issuer_candidates(cert, exclude_id):
    from utils.cert_issuer import authority_key_identifier_hex, cas_by_ski
    found = {}
    for row in CA.query.filter(CA.subject == cert.issuer.rfc4514_string()).all():
        found[row.id] = row
    aki = authority_key_identifier_hex(cert)
    for row in (cas_by_ski(aki) if aki else []):
        found[row.id] = row
    return [row for row in found.values() if row.id != exclude_id and row.crt]


def _resolve_issuer(cert, ca) -> Tuple[Optional[CA], bool]:
    """``(issuer, verified)``: the held CA whose key signed *cert*, or (None, False).

    Raises when held CAs carry the issuer's name and none of them signed it."""
    from utils.cert_issuer import UnsupportedIssuerKey, certificate_signed_by
    candidates = _issuer_candidates(cert, ca.id)
    unverifiable = False
    from utils.cert_issuer import self_signed_first
    for candidate in self_signed_first(sorted(candidates, key=lambda c: c.id)):
        issuer_cert = _load_record(candidate)
        if issuer_cert is None:
            continue
        try:
            if certificate_signed_by(cert, issuer_cert):
                return candidate, True
        except UnsupportedIssuerKey:
            unverifiable = True
    if candidates and not unverifiable:
        raise CrossCertError('The signature does not verify with the issuer held here', 400, 'bad_signature')
    return None, False


def _prefer_self_signed(ca: CA) -> CA:
    """*ca*, or the self-signed record of the same subject and key when one is held."""
    from utils.cert_issuer import same_key_refids, self_signed_first
    refids = same_key_refids(ca)
    if len(refids) == 1:
        return ca
    return self_signed_first(CA.query.filter(CA.refid.in_(refids)).order_by(CA.id).all())[0]


_read_only = contextvars.ContextVar('cross_certs_read_only', default=False)


@contextlib.contextmanager
def without_storing():
    """Inside, ``issuer_of`` resolves without writing: a GET must not take the database write lock."""
    token = _read_only.set(True)
    try:
        yield
    finally:
        _read_only.reset(token)


def issuer_of(row, store: Optional[bool] = None) -> Optional[CA]:
    """The held CA that signed *row*, a cross-certificate or a replaced certificate (none for a self-signed
    one); a missing or dangling link is resolved by signature and, unless *store* is False, stored."""
    if row.issuer_caref:
        linked = CA.query.filter_by(refid=row.issuer_caref).first()
        if linked is not None:
            return _prefer_self_signed(linked)
    from utils.cert_issuer import is_self_signed
    cert = _load_record(row)
    if cert is None or row.ca is None or is_self_signed(cert):
        return None
    try:
        issuer, _ = _resolve_issuer(cert, row.ca)
    except CrossCertError:
        return None
    if issuer is not None and (not _read_only.get() if store is None else store):
        row.issuer_caref = issuer.refid
        db.session.flush()
    return issuer


def rows_of_issuer(issuer: CA, variants, model=CACrossCertificate) -> list:
    """Rows of *model* (cross-certificates, or replaced certificates) *issuer* (or a record of its key)
    signed, among those with one of the serial *variants*."""
    from utils.cert_issuer import same_key_refids
    refids = set(same_key_refids(issuer))
    found, relinked = [], False
    for row in model.query.filter(model.serial_number.in_(list(variants))).order_by(model.id).all():
        if row.issuer_caref in refids:
            found.append(row)
        elif row.issuer == issuer.subject:
            before = row.issuer_caref
            linked = issuer_of(row)
            relinked = relinked or row.issuer_caref != before
            if linked is not None and linked.refid in refids:
                found.append(row)
    if relinked:
        db.session.commit()
    return found


def attach_certificate(ca: CA, cert: x509.Certificate, username: str = 'system', *,
                       served: bool = False, commit: bool = True) -> Tuple[CACrossCertificate, List[str]]:
    """Store *cert* as a cross-certificate of *ca*; returns (row, warnings). One of a compromised key is taken
    only to be revoked here, and not served even when *served*."""
    from utils.cert_issuer import is_self_signed
    own = _load_record(ca) if ca.crt else None
    if own is None:
        raise CrossCertError('CA has no certificate yet', 409, 'ca_pending')
    try:
        basic = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except x509.ExtensionNotFound:
        basic = None
    if basic is None or not basic.ca:
        raise CrossCertError('Not a CA certificate')
    if cert.subject != own.subject:
        raise CrossCertError("The subject differs from the CA's subject")
    if _spki(cert) != _spki(own):
        raise CrossCertError("The public key differs from the CA's key")
    if is_self_signed(cert):
        raise CrossCertError('A self-signed certificate is not a cross-certificate')
    fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    if hashlib.sha256(own.public_bytes(serialization.Encoding.DER)).hexdigest() == fingerprint:
        raise CrossCertError("This is the CA's own certificate", 409, 'duplicate', ca)
    attached = CACrossCertificate.query.filter_by(fingerprint_sha256=fingerprint).first()
    if attached is not None:
        raise CrossCertError('This cross-certificate is already attached', 409, 'duplicate', attached.ca)
    issuer, _ = _resolve_issuer(cert, ca)

    warnings = []
    for ext_class, label in ((x509.NameConstraints, 'name constraints'),
                             (x509.PolicyConstraints, 'policy constraints')):
        try:
            cert.extensions.get_extension_for_class(ext_class)
            warnings.append(f'The cross-certificate carries {label}: chains through it are restricted')
        except x509.ExtensionNotFound:
            pass
    if _naive(cert.not_valid_after_utc) <= utc_now():
        warnings.append('The cross-certificate is expired: it is kept but never served')

    from utils.cert_issuer import authority_key_identifier_hex
    row = CACrossCertificate(
        ca_id=ca.id,
        crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(),
        fingerprint_sha256=fingerprint,
        subject=cert.subject.rfc4514_string(),
        issuer=cert.issuer.rfc4514_string(),
        issuer_caref=issuer.refid if issuer else None,
        serial_number=str(cert.serial_number),
        aki=authority_key_identifier_hex(cert),
        valid_from=_naive(cert.not_valid_before_utc),
        valid_to=_naive(cert.not_valid_after_utc),
        served=False,
        created_by=username,
    )
    _apply_persisted_revocation(row)
    if not row.revoked:
        # Before the row joins the session: a bundle goes on, and commits, after a refusal
        try:
            compromised_keys.refuse_compromised_certificate(cert, compromised_keys.COMPROMISED_CA)
        except compromised_keys.CompromisedKey as e:
            if not _revocable_here(issuer, cert):
                raise CrossCertKeyCompromised(e) from e
            warnings.append(compromised_keys.LEFT_TO_REVOKE)
            served = False
    db.session.add(row)
    db.session.flush()
    if served:
        _serve(ca, row)
    if commit:
        db.session.commit()
    return row, warnings


def _revocable_here(issuer: Optional[CA], cert: x509.Certificate) -> bool:
    """Whether revoking *cert*, not expired, in UCM reaches relying parties: UCM signs for its *issuer*."""
    from services.cert.local_revocation import publishes_revocations
    return _naive(cert.not_valid_after_utc) > utc_now() and publishes_revocations(issuer)


def left_to_revoke(ca: CA, cert: x509.Certificate) -> bool:
    """Whether *cert*, of the compromised key of *ca*, is one UCM can revoke."""
    try:
        issuer, _ = _resolve_issuer(cert, ca)
    except CrossCertError:
        return False
    return _revocable_here(issuer, cert)


def _apply_persisted_revocation(row):
    """A cross-certificate its issuer revoked before it was attached, by its record or in the CRL
    uploaded for it, arrives revoked."""
    issuer = CA.query.filter_by(refid=row.issuer_caref).first() if row.issuer_caref else None
    if issuer is None:
        return
    record = published_record(row, issuer)
    facts = (record.revoked_at, record.revoke_reason) if record is not None else external_revocation(
        issuer, int(row.serial_number))
    if record is not None and not record.expiry_known:
        record.valid_to = row.valid_to
    if facts is not None:
        row.revoked, (row.revoked_at, row.revoke_reason) = True, facts


def external_revocation(issuer: CA, serial: int):
    """``(revoked_at, reason)`` when the CRL uploaded for *issuer* revokes *serial* for good, else None."""
    from services.crl.external import _permanent, _reason_name
    from services.crl_service import CRLService
    entry = CRLService.get_external_revocation(issuer.id, serial)
    return (entry[0] or utc_now(), _reason_name(entry[1])) if _permanent(entry) else None


def stop_serving(ca: CA) -> None:
    """A revoked CA serves no cross-certificate, nor takes one up again with its next certificate. No commit."""
    CACrossCertificate.query.filter_by(ca_id=ca.id, served=True).update({'served': False}, synchronize_session='fetch')


def _serve(ca, row):
    if not row.revoked and not row.expired:
        try:
            compromised_keys.refuse_compromised_certificate(certificate_of(row), compromised_keys.LEFT_TO_REVOKE)
        except compromised_keys.CompromisedKey as e:
            raise CrossCertKeyCompromised(e) from e
    if not row.servable:
        raise CrossCertError('A revoked, expired or not yet valid cross-certificate, or one of a revoked CA, '
                             'cannot be served', 409, 'not_servable')
    for other in CACrossCertificate.query.filter(CACrossCertificate.ca_id == ca.id,
                                                 CACrossCertificate.id != row.id).all():
        other.served = False
    row.served = True


def set_served(ca: CA, row: CACrossCertificate, served: bool, *, commit: bool = True):
    if served:
        _serve(ca, row)
    else:
        row.served = False
    if commit:
        db.session.commit()
    return row


def detach(row: CACrossCertificate, *, commit: bool = True):
    """Remove the row; the issuer's revocation record, if any, stays."""
    db.session.delete(row)
    if commit:
        db.session.commit()


def list_for(ca: CA) -> List[CACrossCertificate]:
    return CACrossCertificate.query.filter_by(ca_id=ca.id).order_by(CACrossCertificate.id).all()


def served_for(ca: CA) -> Optional[CACrossCertificate]:
    """The cross-certificate this CA serves now: a servable one, so none once the CA is revoked."""
    for row in CACrossCertificate.query.filter_by(ca_id=ca.id, served=True).order_by(CACrossCertificate.id).all():
        if row.servable:
            return row
    return None


def certificate_of(row: CACrossCertificate) -> x509.Certificate:
    cert = _load_record(row)
    if cert is None:
        raise CrossCertError('Stored certificate could not be read', 500, 'corrupt')
    return cert


def published_record(row, issuer: CA):
    """The issuer's final revocation record for *row*'s serial, or None; a hold may be lifted."""
    return record_of_serial(issuer, int(row.serial_number))


def record_of_serial(issuer: CA, serial: int):
    """The final revocation record of *serial* under *issuer*'s key, or None."""
    from services.cert.issued_lookup import persisted_revocation
    from utils.revocation_reasons import HOLD_REASONS
    record = persisted_revocation(issuer, serial)
    return None if record is None or record.revoke_reason in HOLD_REASONS else record


def record_revocation(issuer: CA, serial: int, now, reason: str, invalidity_at, valid_to) -> None:
    """The issuer's record of a revocation made here, over the hold its uploaded CRL may have left. No commit."""
    from models import RevokedSerial
    from services.cert.issued_lookup import persisted_revocation
    from services.cert.local_revocation import note_publication
    record = persisted_revocation(issuer, serial)
    fresh = record is None
    if fresh:
        record = RevokedSerial(caref=issuer.refid, serial_number=str(serial), certificate_id=None)
        db.session.add(record)
    record.revoked_at, record.revoke_reason, record.invalidity_at = now, reason, invalidity_at
    record.valid_to = valid_to
    note_publication(record, issuer, fresh, hold=True)


def _close_pending_requests(row, username):
    from services.approval_gate import resolve_moot_requests
    resolve_moot_requests('cross_revocation', 'cross_certificate_id', row.id, outcome='approved',
                          username=username, reason='Revoked directly', commit=False)


def revoke(row: CACrossCertificate, reason: str = 'unspecified', username: str = 'system',
           invalidity_at=None) -> List[str]:
    """Revoke the cross-certificate at its issuer (CRL and OCSP); the CA it certifies stays valid."""
    from services.import_service import lock_ca_row
    # One revocation at a time per certified CA: its own takes the same lock and may cover this row
    lock_ca_row(row.ca_id)
    db.session.refresh(row)
    issuer = issuer_of(row)
    if issuer is None:
        raise CrossCertError('The issuing CA is not held here: revoke it at that issuer', 400, 'issuer_not_held')
    if row.revoked:
        raise CrossCertError('Cross-certificate is already revoked', 409, 'already_revoked')
    if reason in ('certificateHold', 'certificate_hold'):
        raise CrossCertError('A cross-certificate cannot be put on hold: revocation is permanent')
    from services.cabf.revocation import refuse_reason
    refuse_reason(issuer, reason, ca_certificate=True)
    existing = published_record(row, issuer)
    if existing:
        # The issuer already publishes it: keep its date and reason, and only record that here
        row.revoked, row.revoked_at, row.revoke_reason, row.served = (
            True, existing.revoked_at, existing.revoke_reason, False)
        _mark_replaced_copy(row)
        _close_pending_requests(row, username)
        db.session.flush()
        return ['The issuing CA already published this revocation: its date and reason were kept.']
    now = utc_now()
    row.revoked, row.revoked_at, row.revoke_reason, row.served = True, now, reason, False
    _mark_replaced_copy(row)
    record_revocation(issuer, int(row.serial_number), now, reason, invalidity_at, row.valid_to)
    _close_pending_requests(row, username)
    db.session.commit()
    from models.ca import clear_request_caches
    clear_request_caches()
    warnings = publish_revocations(issuer, [row.serial_number], username)
    from services.revocation_publication import audit_unpublished, publication_of
    audit_unpublished(publication_of(issuer, int(row.serial_number), reason), 'ca', row.ca_id,
                      f'cross-certificate {row.subject}', username)
    return [text for _code, text in warnings]


def _mark_replaced_copy(row):
    """The same certificate kept among those the CA replaced carries the same revocation."""
    from models.ca_previous_certificate import CAPreviousCertificate
    for kept in CAPreviousCertificate.query.filter_by(fingerprint_sha256=row.fingerprint_sha256).all():
        kept.revoked, kept.revoked_at, kept.revoke_reason = True, row.revoked_at, row.revoke_reason


def reason_record(row: CACrossCertificate, reason: str):
    """(issuer, record) of a revoked cross-certificate whose entry has no reason the mode publishes,
    *reason* being one (BR 7.2.2, 7.3); CrossCertError for any other, CabfRefused for the reason."""
    from services.cabf import CabfRefused
    from services.cabf.revocation import reason_to_publish
    issuer = issuer_of(row)
    if issuer is None:
        raise CrossCertError('The issuing CA is not held here: revoke it at that issuer', 400, 'issuer_not_held')
    record = published_record(row, issuer) if row.revoked else None
    if record is None:
        raise CrossCertError('Cross-certificate is already revoked', 409, 'already_revoked')
    try:
        reason_to_publish(issuer, record, reason)
    except CabfRefused:
        raise
    except ValueError:
        raise CrossCertError('Cross-certificate is already revoked', 409, 'already_revoked')
    return issuer, record


def give_reason(row: CACrossCertificate, reason: str, username: str = 'system') -> List[str]:
    """Gives a cross-certificate revoked without a reason the mode publishes its *reason*; the
    revocation date stays (reason_record refuses any other)."""
    issuer, record = reason_record(row, reason)
    row.revoke_reason = record.revoke_reason = reason
    _mark_replaced_copy(row)
    db.session.commit()
    from models.ca import clear_request_caches
    clear_request_caches()
    return [text for _code, text in publish_revocations(issuer, [row.serial_number], username)]


def publish_revocations(issuer: CA, serials, username: str) -> List[Tuple[str, str]]:
    """The CRL of *issuer* signed again and its cached OCSP answers for *serials* dropped, after the commit;
    returns ``(code, warning)`` for what relying parties do not see yet."""
    from services.ca.parent_confirmation import readable
    warnings = []
    # The issuer is named only within the caller's read:cas scope
    shown = f"the issuing CA '{issuer.descr}'" if readable(issuer) else 'the issuing CA'
    if issuer.cdp_enabled:
        from services.crl_service import CRLService
        try:
            CRLService.generate_crl(issuer.id, username=username)
        except Exception as e:
            logger.warning(f"CRL of CA {issuer.descr} not regenerated after revoking a CA certificate: {e}")
            from services.audit_service import AuditService
            AuditService.log_ca('crl_auto_generation_failed', issuer,
                                f'Failed to auto-generate CRL after revoking CA certificate(s) {", ".join(serials)}: {e}',
                                username=username, success=False)
            warnings.append(('other_crl_not_regenerated', f"The CRL of {shown} could not be regenerated: "
                             "the CRL currently served does not list this certificate yet."))
    else:
        warnings.append(('other_cdp_disabled', f"CDP is disabled on {shown}: "
                         "relying parties learn the revocation through OCSP only."))
    from services.ocsp_service import OCSPService
    for serial in serials:
        OCSPService.invalidate_cached_responses(serial, ca_id=issuer.id)
    return warnings


def announce(ca: CA, action: str, row: CACrossCertificate, username: str, changes=None):
    """Audit entry and webhook; the CA snapshot is taken before the emit (subscribers may commit)."""
    from services.audit_service import AuditService
    AuditService.log_ca(f'ca_cross_certificate_{action}', ca,
                        f'Cross-certificate {action} on CA {ca.descr}: {row.subject} by {row.issuer}',
                        username=username)
    snapshot = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(snapshot, actor=username,
                    changes={'cross_certificate': action, 'cross_certificate_id': row.id, **(changes or {})})


def self_signed_counterpart(cert: x509.Certificate) -> Optional[CA]:
    """The stored self-signed CA whose subject and key *cert* re-certifies, or None."""
    from utils.cert_issuer import is_self_signed
    if is_self_signed(cert):
        return None
    from utils.foreign_algorithms import comparable_spki
    # Same key comparison as attach_certificate; a key pyca cannot read is refused by the attachment only
    wanted = comparable_spki(cert)
    for ca in CA.query.filter(CA.subject == cert.subject.rfc4514_string()).order_by(CA.id).all():
        stored = _load_record(ca) if ca.crt else None
        if stored is not None and is_self_signed(stored) and comparable_spki(stored) == wanted:
            return ca
    return None


def attach_to_counterpart(encoded_pem, username: str = 'system'):
    """Attach a base64 PEM that cross-certifies a stored self-signed CA; no commit.

    Returns ``(ca, row)``, or None when the certificate is not such a cross-certificate
    (the caller imports it as it would any CA). Raises CrossCertError on a refusal,
    a duplicate included, so the caller does not create a second record for the key."""
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(encoded_pem))
    except Exception:
        return None
    ca = self_signed_counterpart(cert)
    if ca is None:
        return None
    row, _ = attach_certificate(ca, cert, username, commit=False)
    return ca, row


def _alert_payload(row, now):
    from utils.days_remaining import days_remaining
    from utils.datetime_utils import utc_isoformat
    return {'type': 'ca_cross_certificate', 'cross_certificate_id': row.id, 'ca_id': row.ca_id,
            'ca_refid': row.ca.refid, 'subject': row.subject,
            'issuer': row.issuer, 'serial_number': row.serial_number, 'served': bool(row.served),
            'valid_to': utc_isoformat(row.valid_to), 'days_until_expiry': days_remaining(row.valid_to, now)}


def _alert_scope(row):
    if row.issuer_caref and CA.query.filter_by(refid=row.issuer_caref).first() is not None:
        return row.issuer_caref
    return row.ca.refid


def expiring_alerts(days: int = 30, expired_within_hours: int = 24, now=None, expired_after=None):
    """``(expiring, just_expired)`` payloads, each ``(scope_refid, dict)``, for unrevoked cross-certificates.

    The scope is the issuing CA while it is held, else the certified CA; ``ca_refid`` in the payload is the certified CA.
    Just expired: in (expired_after, now], the last *expired_within_hours* by default."""
    from datetime import timedelta
    now = now or utc_now()
    if expired_after is None:
        expired_after = now - timedelta(hours=expired_within_hours)
    base = CACrossCertificate.query.join(CA, CA.id == CACrossCertificate.ca_id).filter(
        CACrossCertificate.revoked.is_(False))
    soon = base.filter(CACrossCertificate.valid_to > now,
                       CACrossCertificate.valid_to <= now + timedelta(days=days)).all()
    gone = base.filter(CACrossCertificate.valid_to <= now,
                       CACrossCertificate.valid_to > expired_after).all()
    return ([(_alert_scope(row), _alert_payload(row, now)) for row in soon],
            [(_alert_scope(row), _alert_payload(row, now)) for row in gone])

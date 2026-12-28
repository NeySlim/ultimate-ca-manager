"""The other certificates of a CA's key: those it carried before, its cross-certificates, and copies
of the CA held under another issuer.

A certificate is revoked by its number (RFC 5280 §3.3), so revoking a CA leaves the others of its
key valid: a compromised key needs every one of them revoked.
"""
import base64
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from cryptography import x509
from sqlalchemy import or_

from models import CA, RevokedSerial, db
from models.ca_cross_certificate import CACrossCertificate
from services.ca import cross_certs
from services.ca.previous_certs import fingerprint_of
from utils.datetime_utils import to_naive_utc, utc_isoformat, utc_now
from utils.foreign_algorithms import comparable_spki
from utils.revocation_reasons import HOLD_REASONS

logger = logging.getLogger(__name__)

# Every certificate of the key falls with these reasons, unless the caller names the ones to revoke
COMPROMISE = ('keyCompromise', 'cACompromise')
# What a certificate needs to stop being trusted: revoked here, by an issuer UCM does not hold, or
# removed from the trust stores (a self-signed one is on no CRL)
REVOKE, AT_ISSUER, TRUST_STORES = 'revoke', 'at_issuer', 'trust_stores'


@dataclass
class KeyCertificate:
    """One certificate of the key, with every row that holds it (a replaced one can be attached as a cross)."""
    cert: x509.Certificate
    fingerprint: str
    kind: str  # 'cross', 'previous' or 'ca'
    issuer: Optional[CA]
    self_signed: bool
    rows: List[Tuple[str, object]] = field(default_factory=list)

    @property
    def serial(self) -> int:
        return self.cert.serial_number

    @property
    def valid_to(self):
        return to_naive_utc(self.cert.not_valid_after_utc)

    @property
    def expired(self) -> bool:
        return self.valid_to <= utc_now()

    @property
    def record(self) -> Optional[RevokedSerial]:
        return cross_certs.record_of_serial(self.issuer, self.serial) if self.issuer is not None else None

    @property
    def revoked(self) -> bool:
        if any(row.is_revoked if kind == 'ca' else row.revoked for kind, row in self.rows):
            return True
        return self.issuer is not None and (
            self.record is not None or cross_certs.external_revocation(self.issuer, self.serial) is not None)

    @property
    def action(self) -> str:
        return TRUST_STORES if self.self_signed else REVOKE if self.issuer is not None else AT_ISSUER

    def to_dict(self):
        from services.ca.parent_confirmation import readable
        kind, row = self.rows[0]
        named = self.issuer is not None and readable(self.issuer)
        shown = readable(row if kind == 'ca' else row.ca)
        return {
            'fingerprint_sha256': self.fingerprint, 'kind': self.kind, 'id': row.id if shown else None,
            'ca_id': (row.id if kind == 'ca' else row.ca_id) if shown else None, 'serial_number': str(self.serial),
            'subject': self.cert.subject.rfc4514_string(), 'issuer': self.cert.issuer.rfc4514_string(),
            'issuer_ca_id': self.issuer.id if named else None, 'issuer_ca_name': self.issuer.descr if named else None,
            'issuer_offline': bool(self.issuer is not None and self.issuer.offline),
            'valid_from': utc_isoformat(to_naive_utc(self.cert.not_valid_before_utc)),
            'valid_to': utc_isoformat(self.valid_to), 'expired': self.expired, 'revoked': self.revoked,
            'action': self.action}


def _other_records(ca: CA) -> List[CA]:
    """The other CA records that may hold the key of *ca*: same name or same key identifier."""
    same = [CA.subject == ca.subject] + ([CA.ski == ca.ski] if ca.ski else [])
    return CA.query.filter(CA.id != ca.id, or_(*same)).order_by(CA.id).all()


def others(ca: CA) -> List[KeyCertificate]:
    """Every certificate UCM knows of the key of *ca*, but the one *ca* holds now; read only."""
    from utils.cert_issuer import is_self_signed
    current = cross_certs._load_record(ca) if ca.crt else None
    if current is None:
        return []
    spki, found = comparable_spki(current), {}

    def add(kind, row, issuer_of):
        cert = cross_certs._load_record(row) if row.crt else None
        if cert is None or comparable_spki(cert) != spki:
            return
        fingerprint = fingerprint_of(cert)
        entry = found.get(fingerprint)
        if entry is None:
            self_signed = is_self_signed(cert)
            entry = found[fingerprint] = KeyCertificate(cert, fingerprint, kind, None, self_signed)
        if entry.issuer is None and not entry.self_signed:
            entry.issuer = issuer_of(row)
        entry.rows.append((kind, row))

    with cross_certs.without_storing():
        for holder in [ca, *_other_records(ca)]:
            if holder is not ca:
                add('ca', holder, CA.issuing_ca)
            for row in holder.cross_certificates:
                add('cross', row, cross_certs.issuer_of)
            for row in holder.previous_certificates:
                add('previous', row, cross_certs.issuer_of)
    found.pop(fingerprint_of(current), None)
    return list(found.values())


def lock_records(ca: CA) -> None:
    """Lock the other CA records of the key and read them again: a certificate installed on one meanwhile is
    judged itself, never revoked in place of the one it replaced. *ca* is already locked."""
    from models.ca import clear_request_caches
    from services.import_service import lock_ca_row
    for other in _other_records(ca):
        lock_ca_row(other.id)
    clear_request_caches()


def still_valid(ca: CA) -> List[KeyCertificate]:
    """The others that relying parties may still accept: neither expired nor revoked."""
    return [entry for entry in others(ca) if not entry.expired and not entry.revoked]


def reason_at(entry: KeyCertificate, reason: str) -> str:
    """*reason* as the issuer of *entry* publishes it; CabfRefused when it publishes none.
    An issuing CA in the CA/Browser Forum mode that lists no cACompromise says keyCompromise (BR 7.2.2)."""
    from services.cabf.revocation import reason_violations, refuse_reason
    if reason == 'cACompromise' and reason_violations(entry.issuer, reason, ca_certificate=True):
        reason = 'keyCompromise'
    refuse_reason(entry.issuer, reason, ca_certificate=True)
    return reason


def choose(ca: CA, reason: str, fingerprints=None, tolerant: bool = False
           ) -> Tuple[List[KeyCertificate], List[KeyCertificate]]:
    """``(to revoke, left valid)`` among the others still valid: those named by *fingerprints*, else every
    one UCM can revoke for a compromise and none for another reason. ValueError for a hold, no route lifting
    one, and for a certificate that is not one of them or that UCM cannot revoke, unless *tolerant*."""
    if reason in HOLD_REASONS:
        raise ValueError('A CA certificate cannot be put on hold: its revocation is permanent')
    known = {e.fingerprint: e for e in others(ca)}
    valid = [e for e in known.values() if not e.expired and not e.revoked]
    if fingerprints is None:
        chosen = [e for e in valid if e.action == REVOKE] if reason in COMPROMISE else []
    else:
        for fingerprint in () if tolerant else fingerprints:
            entry = known.get(fingerprint)
            if entry is None:
                raise ValueError(f'{fingerprint} is not another certificate of the key of this CA')
            if entry.action == AT_ISSUER and not entry.revoked:
                raise ValueError(f'UCM does not hold the issuer of the certificate {fingerprint}: revoke it at '
                                 f'{entry.cert.issuer.rfc4514_string()}')
            if entry.action == TRUST_STORES:
                raise ValueError(f'The certificate {fingerprint} is self-signed: relying parties remove it from '
                                 'their trust stores')
        chosen = [e for e in valid if e.action == REVOKE and e.fingerprint in set(fingerprints)]
    for entry in chosen:
        reason_at(entry, reason)
    taken = {e.fingerprint for e in chosen}
    # By ascending issuer: two revocations meeting on the same issuers lock them in one order
    return sorted(chosen, key=lambda e: e.issuer.id), [e for e in valid if e.fingerprint not in taken]


def missing_reasons(ca: CA, reason: str, fingerprints) -> List[KeyCertificate]:
    """Those *fingerprints* names that are revoked without a reason their issuer would publish in the
    CA/Browser Forum mode, *reason* being one."""
    from services.cabf import CabfRefused
    from services.cabf.revocation import reason_to_publish
    found = []
    for entry in others(ca):
        record = entry.record if entry.fingerprint in set(fingerprints or ()) else None
        if record is None:
            continue
        try:
            reason_to_publish(entry.issuer, record, reason)
        except CabfRefused:
            raise
        except ValueError:
            continue
        found.append(entry)
    return found


def give_reason(entry: KeyCertificate, reason: str) -> None:
    """*reason* on the record and the rows of a certificate already revoked; its date stays. No commit."""
    entry.record.revoke_reason = reason
    for _kind, row in entry.rows:
        row.revoke_reason = reason


def stage(entry: KeyCertificate, reason: str, now, invalidity_at=None, username: str = 'system') -> None:
    """Revoke *entry* at its issuer in the caller's transaction: the issuer's record, and every row of it."""
    reason = reason_at(entry, reason)
    for kind, row in entry.rows:
        row.revoked, row.revoked_at, row.revoke_reason = True, now, reason
        if kind == 'cross':
            row.served = False
            cross_certs._close_pending_requests(row, username)
        elif kind == 'ca':
            from services.approval_gate import nothing_left_to_revoke, resolve_moot_requests
            row.serial_number, row.valid_to, row.invalidity_at = str(entry.serial), entry.valid_to, invalidity_at
            cross_certs.stop_serving(row)
            resolve_moot_requests('ca_revocation', 'target_ca_id', row.id, outcome='approved', username=username,
                                  reason='Revoked directly', commit=False,
                                  naming=nothing_left_to_revoke(still_valid(row)))
    cross_certs.record_revocation(entry.issuer, entry.serial, now, reason, invalidity_at, entry.valid_to)


def announce(entry: KeyCertificate, username: str, reason_only: bool = False) -> None:
    """Audit entry, webhook and closed sessions of a certificate revoked by ``stage``, or the audit entry
    of a reason given (*reason_only*); after the commit."""
    from services.audit_service import AuditService
    for kind, row in entry.rows:
        reason = row.revoke_reason
        if reason_only:
            AuditService.log_ca('ca_revocation_reason_set', row if kind == 'ca' else row.ca,
                                f'Revocation reason of the CA certificate {entry.serial:x} by {row.issuer} set to '
                                f'{reason}', username=username)
            continue
        if kind == 'cross':
            cross_certs.announce(row.ca, 'revoked', row, username, {'reason': reason})
        elif kind == 'previous':
            AuditService.log_ca('ca_previous_certificate_revoked', row.ca,
                                f'Replaced certificate of CA {row.ca.descr} revoked: serial {entry.serial:x} by '
                                f'{row.issuer} - Reason: {reason}', username=username)
        else:
            from auth.certificate_sessions import close_sessions_under_ca
            from services.webhook_service import emit_ca_updated
            AuditService.log_ca('ca_revoked', row, f'Revoked CA: {row.descr} - Reason: {reason} (issuer: '
                                                   f'{entry.issuer.descr})', username=username)
            close_sessions_under_ca(row, f'their CA {row.descr} was revoked ({reason})', username=username)
            emit_ca_updated(row.to_dict(), actor=username, changes={'revoked': True, 'reason': reason})


def publish(entries: List[KeyCertificate], username: str, published: Optional[CA] = None, reasoned=()
            ) -> List[Tuple[str, str]]:
    """After the commit: each revocation, or reason given (*reasoned*), announced, and one CRL signed per
    issuer, but by *published*, which just signed its own. Returns the ``(code, warning)`` of what relying
    parties do not see yet."""
    from services.ocsp_service import OCSPService
    from services.revocation_publication import audit_unpublished, publication_of
    by_issuer = {}
    for entry in [*entries, *reasoned]:
        announce(entry, username, reason_only=entry in reasoned)
        by_issuer.setdefault(entry.issuer.id, []).append(entry)
    warnings = []
    for group in by_issuer.values():
        issuer, serials = group[0].issuer, [str(e.serial) for e in group]
        if published is not None and issuer.id == published.id:
            for serial in serials:
                OCSPService.invalidate_cached_responses(serial, ca_id=issuer.id)
        else:
            warnings += cross_certs.publish_revocations(issuer, serials, username)
    for entry in entries:  # judged once every CRL is signed
        kind, row = entry.rows[0]
        audit_unpublished(publication_of(entry.issuer, entry.serial, row.revoke_reason), 'ca',
                          row.id if kind == 'ca' else row.ca_id,
                          f'CA certificate {entry.serial:x} by {row.issuer}', username)
    return warnings


def outcome(revoked: List[KeyCertificate], left: List[KeyCertificate]) -> dict:
    return {'revoked': [e.to_dict() for e in revoked], 'still_valid': [e.to_dict() for e in left]}


def told(entry: dict) -> str:
    """One certificate of ``outcome`` in a message: its number and who issued it."""
    return f"{int(entry['serial_number']):x} issued by {entry['issuer']}"


def audit_suffix(revoked: List[KeyCertificate], left: List[KeyCertificate]) -> str:
    parts = [f'{label}: ' + ', '.join(told(e.to_dict()) for e in entries)
             for label, entries in (('also revoked', revoked), ('left valid with the same key', left)) if entries]
    return '; ' + '; '.join(parts) if parts else ''

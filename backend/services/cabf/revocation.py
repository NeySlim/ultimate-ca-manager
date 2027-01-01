"""What a CA in the CA/Browser Forum mode publishes about revocation (#483, BR 4.9.7, 4.9.9, 7.2).

CRL validity and publication cadence, the reasons a revocation may carry, the entries a CRL and
an OCSP response show (BR 7.2.2: no invalidityDate, the compromise date goes in revocationDate) and
the validity of an OCSP response. Outside the mode every function leaves things as they are.
"""
from __future__ import annotations

import base64
import contextvars
from contextlib import contextmanager
from functools import lru_cache
from typing import List, Optional

from .errors import CabfRefused, Requirement

SUBSCRIBER_REASONS = ('keyCompromise', 'affiliationChanged', 'superseded', 'cessationOfOperation',
                      'privilegeWithdrawn')
# An ARL also says a CA was compromised (pkilint's BR profile)
AUTHORITY_REASONS = SUBSCRIBER_REASONS + ('cACompromise',)
MAX_CRL_VALIDITY_DAYS = 10
MAX_ARL_VALIDITY_DAYS = 365
# BR 4.9.7: a new CRL every 4 days (96 hours) at least; the hourly scheduler pass may add one
# hour, and one more is kept as a margin
MAX_PUBLISH_HOURS = 94
# The cadence of a CA in the mode that sets none: a failed pass still leaves a day
DEFAULT_PUBLISH_HOURS = 72
MIN_OCSP_VALIDITY_HOURS = 8


def in_mode(ca) -> bool:
    return getattr(ca, 'cabf_mode', False) is True


def authority_only(ca) -> bool:
    """A self-signed CA without a live subscriber certificate: in the mode it certifies CAs only
    (BR 6.1.7), so its CRL is an ARL; one still covering subscribers publishes a CRL (BR 7.2)."""
    return _self_signed(getattr(ca, 'crt', None) or '') and live_subscriber_certificates(ca, stop_at=1) == 0


def live_subscriber_certificates(ca, stop_at: Optional[int] = None) -> int:
    """Subscriber certificates *ca* issued that are neither expired nor revoked (at most *stop_at*)."""
    try:
        from flask import has_app_context
    except Exception:  # noqa: BLE001
        return 0
    refid = getattr(ca, 'refid', None)
    if not refid or not has_app_context():
        return 0
    from cryptography import x509
    from models import Certificate
    from utils.cert_issuer import same_key_refids
    from utils.datetime_utils import utc_now
    from .issuance import kind_of
    # Every record of the key issues under the one CRL (CRLQueryMixin.get_revoked_certificates)
    rows = Certificate.query.with_entities(Certificate.crt).filter(
        Certificate.caref.in_(same_key_refids(ca)), Certificate.revoked.isnot(True), Certificate.valid_to > utc_now(),
        Certificate.crt.isnot(None), Certificate.crt != '').yield_per(200)
    found = 0
    for (crt,) in rows:
        try:
            certificate = x509.load_pem_x509_certificate(base64.b64decode(crt))
        except Exception:  # noqa: BLE001 - unreadable here: says nothing of what it certifies
            continue
        if kind_of(certificate) == 'subscriber':
            found += 1
            if stop_at is not None and found >= stop_at:
                break
    return found


@lru_cache(maxsize=64)
def _self_signed(crt: str) -> bool:
    try:
        from cryptography import x509
        certificate = x509.load_pem_x509_certificate(base64.b64decode(crt))
    except Exception:  # noqa: BLE001
        return False
    if certificate.issuer != certificate.subject:
        return False
    from utils.cert_issuer import verify_certificate_signature
    try:
        verify_certificate_signature(certificate, certificate.public_key())
    except Exception:  # noqa: BLE001
        return False
    return True


def max_validity_days(ca) -> int:
    return MAX_ARL_VALIDITY_DAYS if authority_only(ca) else MAX_CRL_VALIDITY_DAYS


def permitted_reasons(ca) -> tuple:
    return AUTHORITY_REASONS if authority_only(ca) else SUBSCRIBER_REASONS


# ---- revocation ------------------------------------------------------------------------------

def reason_violations(ca, reason, ca_certificate: bool = False) -> List[Requirement]:
    """Why *ca*, in the mode, refuses a revocation for *reason*; unspecified is left out of the CRL,
    except for a CA certificate, whose entry carries its reason (BR 7.2.2 reasonCode, 7.3)."""
    if not in_mode(ca):
        return []
    from utils.revocation_reasons import HOLD_REASONS, normalize_revocation_reason
    name = normalize_revocation_reason(reason)
    # A root lists cACompromise for a CA certificate on its CRL as on its ARL (ca_compromise_listed)
    allowed = AUTHORITY_REASONS if ca_certificate and ca_compromise_listed(ca) else permitted_reasons(ca)
    if name in (None, 'unspecified') and ca_certificate:
        return [Requirement('7.2.2', 'cabf.revocation_reason_required',
                            'a CA certificate revoked by a CA in CA/Browser Forum mode carries its reason: '
                            + ', '.join(allowed), {'reasons': ', '.join(allowed)})]
    if name == 'unspecified':
        return []
    if name in HOLD_REASONS:
        return [Requirement('7.2.2', 'cabf.certificate_hold',
                            'a CA in CA/Browser Forum mode does not suspend certificates (certificateHold): '
                            'revocation is final')]
    if name not in allowed:
        return [Requirement('7.2.2', 'cabf.revocation_reason',
                            f'revocation reason {reason}: a CA in CA/Browser Forum mode revokes for '
                            f'{", ".join(allowed)} or no reason (unspecified)',
                            {'reason': str(reason), 'reasons': ', '.join(allowed)})]
    return []


def subscriber_reason_violations(ca, reason) -> List[Requirement]:
    """``reason_violations`` for a revocation the subscriber asks (ACME): privilegeWithdrawn is
    the CA's to use, not offered to the subscriber (BR 7.2.2)."""
    from utils.revocation_reasons import normalize_revocation_reason
    if in_mode(ca) and normalize_revocation_reason(reason) == 'privilegeWithdrawn':
        return [Requirement('7.2.2', 'cabf.subscriber_privilege_withdrawn',
                            'privilegeWithdrawn is a reason the CA determines: it is not offered to the subscriber')]
    return reason_violations(ca, reason)


def refuse_reason(ca, reason, ca_certificate: bool = False) -> None:
    violations = reason_violations(ca, reason, ca_certificate)
    if violations:
        raise CabfRefused(violations)


def ca_compromise_listed(ca) -> bool:
    """A root's CRL says cACompromise for a CA certificate it issued, ARL or CRL of 10 days (BR 7.2.2)."""
    return _self_signed(getattr(ca, 'crt', None) or '')


def ca_certificate_serials(ca) -> set:
    """Serials of the CA certificates issued under every record of *ca*'s key: stored CAs, the
    certificates they replaced, cross-certificates, and the cACompromise records of a CA since deleted (BR 7.2.2)."""
    from cryptography import x509
    from models import CA, Certificate
    from models.ca_cross_certificate import CACrossCertificate
    from models.ca_previous_certificate import CAPreviousCertificate
    from models.revoked_serial import RevokedSerial
    from utils.cert_issuer import same_key_refids
    from utils.serial_format import serial_to_int
    refids = same_key_refids(ca)
    out = set()
    stored = CA.query.with_entities(CA.crt).filter(CA.caref.in_(refids), CA.crt.isnot(None)).all()
    others = [row for model in (CACrossCertificate, CAPreviousCertificate)
              for row in model.query.with_entities(model.crt).filter(model.issuer_caref.in_(refids)).all()]
    for (crt,) in stored + others:
        try:
            out.add(x509.load_pem_x509_certificate(base64.b64decode(crt)).serial_number)
        except Exception:  # noqa: BLE001 - unreadable: no serial to name
            continue
    # A CA or cross revocation writes no key digest, a subscriber's always does; a serial
    # still held by a certificate row is that certificate's. Rare case read as a CA's: a subscriber
    # record written without its digest (before step 128), cACompromise, its certificate deleted
    for (column,) in RevokedSerial.query.with_entities(RevokedSerial.serial_number).filter(
            RevokedSerial.caref.in_(refids), RevokedSerial.revoke_reason == 'cACompromise',
            RevokedSerial.public_key_sha256.is_(None), RevokedSerial.certificate_id.is_(None)):
        held = Certificate.query.filter(Certificate.caref.in_(refids), Certificate.serial_number == column).first()
        serial = serial_to_int(column)
        if held is None and serial is not None:
            out.add(serial)
    return out


_SERIALS = contextvars.ContextVar('cabf_ca_certificate_serials', default=None)


@contextmanager
def serials_read_once():
    """Inside the block (one CRL, one OCSP response), ca_certificate_serials is read once per CA."""
    token = _SERIALS.set({})
    try:
        yield
    finally:
        _SERIALS.reset(token)


def _ca_serials(ca) -> set:
    memo = _SERIALS.get()
    if memo is None:
        return ca_certificate_serials(ca)
    key = getattr(ca, 'refid', None) or id(ca)
    if key not in memo:
        memo[key] = ca_certificate_serials(ca)
    return memo[key]


def published_entry(ca, revoked_at, reason, invalidity_at, serial: Optional[int] = None):
    """``(revocationDate, reason or None, invalidityDate or None)`` a CRL entry or an OCSP answer of
    *ca* carries for *serial*. In the mode: a reason outside the table is omitted, no
    invalidityDate, and a known compromise date, of a key or a CA, goes in revocationDate (BR 7.2.2)."""
    if not in_mode(ca):
        return revoked_at, reason, invalidity_at
    from utils.datetime_utils import to_naive_utc
    from utils.revocation_reasons import HOLD_REASONS, normalize_revocation_reason
    name = normalize_revocation_reason(reason)
    of_a_ca = (name == 'cACompromise' and serial is not None and ca_compromise_listed(ca)
               and serial in _ca_serials(ca))
    if name not in HOLD_REASONS and name not in permitted_reasons(ca) and not of_a_ca:
        name = None  # a hold stays visible: the gate refuses the CRL rather than publish it as revoked
    # BR 7.2.2 note: the compromise date, of a subscriber key or (SHOULD) of a CA key on an ARL
    if name in ('keyCompromise', 'cACompromise') and invalidity_at is not None and revoked_at is not None \
            and to_naive_utc(invalidity_at) < to_naive_utc(revoked_at):
        revoked_at = invalidity_at
    return revoked_at, name, None


# ---- CRL schedule ----------------------------------------------------------------------------

def crl_setting_violations(ca, validity_days: Optional[int], publish_hours: Optional[int],
                           delta_enabled: bool) -> List[Requirement]:
    """What the CRL settings of *ca* break in the mode (R1, R2, R3); [] outside it."""
    if not in_mode(ca):
        return []
    out = []
    limit = max_validity_days(ca)
    validity = validity_days or 7
    if validity > limit:
        out.append(Requirement('7.2', 'cabf.crl_validity',
                               f'nextUpdate is at most {limit} days after thisUpdate on a CRL of this CA: '
                               f'its validity is {validity} days', {'limit': limit, 'days': validity}))
    if publish_hours and publish_hours > MAX_PUBLISH_HOURS:  # an ARL as a CRL
        out.append(Requirement('4.9.7', 'cabf.crl_publish_interval',
                               f'a new CRL at least every 4 days: publish every {MAX_PUBLISH_HOURS} hours '
                               f'at most, not {publish_hours}', {'max': MAX_PUBLISH_HOURS, 'hours': publish_hours}))
    if delta_enabled:
        out.append(Requirement('7.2.2', 'cabf.delta_crl',
                               'a CA in CA/Browser Forum mode publishes no delta CRL (deltaCRLIndicator and '
                               'freshestCRL are NOT RECOMMENDED)'))
    return out


def crl_validity_days(ca, validity_days: int) -> int:
    """*validity_days* within the mode's bound: a row restored or repaired past it still publishes."""
    return min(validity_days, max_validity_days(ca)) if in_mode(ca) else validity_days


def publish_interval_hours(ca) -> Optional[int]:
    """The CRL cadence the scheduler keeps for *ca*: its own; in the mode, 94 hours at most and the
    mode's when it sets none, an ARL as a CRL (BR 4.9.7)."""
    if not in_mode(ca):
        return ca.crl_publish_interval_hours or None
    return min(ca.crl_publish_interval_hours or DEFAULT_PUBLISH_HOURS, MAX_PUBLISH_HOURS)


# ---- OCSP ------------------------------------------------------------------------------------

def any_ca_in_mode() -> bool:
    from models import CA
    return CA.query.filter_by(cabf_mode=True).first() is not None


def ocsp_validity_violations(hours: int) -> List[Requirement]:
    if hours < MIN_OCSP_VALIDITY_HOURS:
        return [Requirement('4.9.9', 'cabf.ocsp_validity',
                            f'an OCSP response is valid {MIN_OCSP_VALIDITY_HOURS} hours to 10 days: '
                            f'{hours} hours is too short', {'min': MIN_OCSP_VALIDITY_HOURS, 'hours': hours})]
    return []


def ocsp_refresh_at(this_update, next_update):
    """When a CA in the mode provides an updated OCSP response (BR 4.9.10): before half its validity
    under 16 hours, else 8 hours before nextUpdate and 4 days after thisUpdate at the latest."""
    from datetime import timedelta
    validity = next_update - this_update
    if validity < timedelta(hours=16):
        return this_update + validity / 2
    return min(next_update - timedelta(hours=8), this_update + timedelta(days=4))


def ocsp_validity_hours(ca, hours: int) -> int:
    """*hours* raised to the mode's floor for *ca*: a setting restored below it still conforms."""
    return max(hours, MIN_OCSP_VALIDITY_HOURS) if in_mode(ca) else hours


# ---- activation ------------------------------------------------------------------------------

def _held_entries(ca) -> int:
    from services.crl.query import CRLQueryMixin
    from utils.revocation_reasons import HOLD_REASONS
    try:
        entries = CRLQueryMixin.get_revoked_certificates(ca.id)
    except Exception:  # noqa: BLE001 - a CA the query cannot read is caught by the other findings
        return 0
    return sum(1 for e in entries if getattr(e, 'revoke_reason', None) in HOLD_REASONS)


def cas_refusing_their_crl(cas=None) -> list:
    """Ids of the CAs in the mode (among *cas* when given) whose CRL lists an entry on hold, which the
    gate refuses to sign; judged on the entries the CRL carries, after a cheap look for any hold."""
    from models import CA, Certificate, db
    from models.revoked_serial import RevokedSerial
    from utils.cert_issuer import same_key_refids
    from utils.revocation_reasons import HOLD_REASONS
    cas = CA.query.filter(CA.cabf_mode.is_(True)).all() if cas is None else cas
    if not cas:
        return []
    # The records of these CAs and their namesakes, the only ones that can share a key
    subjects = db.select(CA.subject).where(CA.cabf_mode.is_(True))
    records = db.session.query(CA.id, CA.refid, CA.subject, CA.crt).filter(
        db.or_(CA.cabf_mode.is_(True), CA.subject.in_(subjects), CA.subject.is_(None)))  # IN never meets NULL
    refids = records.with_entities(CA.refid)

    def issuers(model, *held):
        return {caref for (caref,) in db.session.query(model.caref).filter(
            model.caref.in_(refids), *held).distinct()}
    # A lift in progress (removeFromCRL) is still its hold on a full CRL (answered_revocation)
    by_key = (issuers(Certificate, Certificate.revoked.is_(True),
                      Certificate.revoke_reason.in_((*HOLD_REASONS, 'removeFromCRL')))
              | issuers(RevokedSerial, RevokedSerial.revoke_reason.in_(HOLD_REASONS)))
    by_record = issuers(CA, CA.revoked.is_(True), CA.revoke_reason.in_(HOLD_REASONS))
    if not by_key and not by_record:
        return []
    namesakes = {}
    for row in records:
        namesakes.setdefault(row.subject, []).append(row)
    return [ca.id for ca in cas
            if (ca.refid in by_record or not by_key.isdisjoint(same_key_refids(ca, namesakes.get(ca.subject, ()))))
            and _held_entries(ca)]


def unpublished_ca_entries(ca) -> tuple:
    """(CA names, cross-certificate rows): the CA certificates the CRL of *ca* lists with no reason it
    would publish in the mode, revoked before it without one or with one it drops (BR 7.2.2
    reasonCode, 7.3 revocationReason); a cross-certificate gets its reason through its own route."""
    from models.ca_cross_certificate import CACrossCertificate
    from services.cert.serial_resolution import resolve_record_serial
    from services.crl.query import CRLQueryMixin
    from utils.cert_issuer import same_key_refids
    try:
        entries = CRLQueryMixin.get_revoked_certificates(ca.id)
    except Exception:  # noqa: BLE001 - a CA the query cannot read is caught by the other findings
        return [], []
    probe, names, crosses = _Probe(ca), [], []
    crosses_by_serial = {}
    for row in CACrossCertificate.query.filter(CACrossCertificate.issuer_caref.in_(same_key_refids(ca))):
        try:
            crosses_by_serial.setdefault(int(row.serial_number), row)
        except (TypeError, ValueError):
            continue
    with serials_read_once():
        serials = _ca_serials(probe)
        for entry in entries:
            serial = resolve_record_serial(entry)
            if serial in serials and published_entry(
                    probe, getattr(entry, 'revoked_at', None), entry.revoke_reason, None, serial)[1] is None:
                if not getattr(entry, 'descr', None) and serial in crosses_by_serial:
                    crosses.append(crosses_by_serial[serial])
                else:
                    names.append(getattr(entry, 'descr', None) or f'serial {serial:x}')
    return names, crosses


def reason_to_publish(issuer, record, reason) -> None:
    """Refuses giving *reason* to *record*, the revocation of a CA certificate by *issuer*, unless its
    entry has no reason the mode publishes and *reason* is one (ValueError, CabfRefused)."""
    from services.cert.serial_resolution import resolve_record_serial
    probe, serial = _Probe(issuer), resolve_record_serial(record)
    if serial is None or published_entry(probe, record.revoked_at, record.revoke_reason, None, serial)[1]:
        raise ValueError('CA is already revoked')
    refuse_reason(probe, reason, ca_certificate=True)


def activation_findings(ca) -> list:
    """Findings of the CRL and OCSP settings of *ca* for the mode (R1 to R5)."""
    from services.preflight_core import BLOCKER, WARNING

    def finding(severity, requirement):
        return requirement.as_finding(severity)

    probe = _Probe(ca)
    out = [finding(BLOCKER, r) for r in crl_setting_violations(
        probe, ca.crl_validity_days, ca.crl_publish_interval_hours, bool(ca.delta_crl_enabled))]
    held = _held_entries(ca)
    if held:
        out.append(finding(BLOCKER, Requirement(
            '7.2.2', 'cabf.certificate_hold',
            f'{held} certificate(s) on hold (certificateHold): revoke them for good or lift the hold first',
            {'variant': 'held', 'count': held})))
    unpublished, crosses = unpublished_ca_entries(ca)
    if unpublished:
        out.append(finding(BLOCKER, Requirement(
            '7.2.2', 'cabf.ca_revocation_reason_missing',
            f'CA certificate(s) revoked without a reason the mode publishes: {", ".join(unpublished)}; '
            'revoke each again with its reason first', {'cas': ', '.join(unpublished)})))
    if crosses:
        named = ', '.join(f'{row.subject} (CA {row.ca.descr})' for row in crosses)
        routes = ', '.join(f'POST /api/v2/cas/{row.ca_id}/cross-certificates/{row.id}/revoke' for row in crosses)
        out.append(finding(BLOCKER, Requirement(
            '7.2.2', 'cabf.cross_revocation_reason_missing',
            f'cross-certificate(s) revoked without a reason the mode publishes: {named}; revoke each again '
            f'with its reason from the cross-certificates of the CA it certifies ({routes})',
            {'crosses': named})))
    from services.ocsp_service import OCSPService
    out += [finding(BLOCKER, r) for r in ocsp_validity_violations(OCSPService._configured_validity_hours())]
    if _self_signed(getattr(ca, 'crt', None) or ''):
        live = live_subscriber_certificates(ca)
        if live:
            out.append(finding(WARNING, Requirement(
                '7.2', 'cabf.root_subscriber_certificates',
                f'{live} subscriber certificate(s) of this root are neither expired nor revoked: until then '
                f'its CRL is valid {MAX_CRL_VALIDITY_DAYS} days at most and published every 4 days, not an ARL '
                'of 12 months', {'count': live, 'days': MAX_CRL_VALIDITY_DAYS})))
    if not ca.cdp_enabled:
        # BR 4.9.7: the CA SHALL publish its CRL; the mode keeps regeneration on (cdp_off_refusal)
        out.append(finding(BLOCKER, Requirement(
            '4.9.7', 'cabf.crl_not_published',
            'automatic CRL regeneration is off: UCM would not publish a new CRL every 4 days and within 24 '
            'hours of a revocation')))
    return out


def cdp_off_refusal(ca, enabled, mode_after=None):
    """Why automatic CRL regeneration of *ca* cannot be switched off, else None (BR 4.9.7)."""
    in_mode_after = in_mode(ca) if mode_after is None else mode_after
    if enabled or not in_mode_after:
        return None
    return ('BR 4.9.7: a CA in CA/Browser Forum mode publishes its CRL: automatic CRL regeneration stays on '
            'while the mode is')


class _Probe:
    """*ca* as it would be in the mode, for the checks that read the mode from it."""
    cabf_mode = True

    def __init__(self, ca):
        self._ca = ca

    def __getattr__(self, name):
        return getattr(self._ca, name)

"""Earlier certificates of a record renewed in place, and what becomes of them.

A renewal writes into the record, which keeps its id and refid. The certificate and key it held
become a row of their own, archived, naming the record in ``version_of_id``: OCSP, the CRL, the
search and the discovery know it as any other row. It stays valid (NIST SP 1800-16B §5.1.12: revoke
once the new certificate is installed and in use) until what the renewal chose for it:

- ``keep``: until its end;
- ``after_deployment``: revoked once every deployment delivered the replacement and reloaded;
- ``after_days``: revoked that many days after the renewal;
- ``now``: revoked with the renewal.

The date is in the row (``planned_revocation_at``), so any node's scheduler carries it out.
"""
import base64
import hashlib
import json
import logging
import uuid
from datetime import timedelta
from typing import NamedTuple, Optional

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from sqlalchemy import or_

from models import Certificate, SystemConfig, db
from services.scheduler_leader import cluster_utc_now
from utils.datetime_utils import utc_now
from utils.spki_digest import certificate_key_sha256

logger = logging.getLogger(__name__)

KEEP, AFTER_DEPLOYMENT, AFTER_DAYS, NOW = 'keep', 'after_deployment', 'after_days', 'now'
CHOICES = (KEEP, AFTER_DEPLOYMENT, AFTER_DAYS, NOW)
DEFAULT_KEY, DEFAULT_DAYS_KEY = 'renewal_old_certificate', 'renewal_old_certificate_days'
DEFAULT_DAYS, MAX_DAYS = 7, 3650
# From the last reload to the revocation: connections opened with the old certificate end, and an
# operator who sees the service fail can still cancel
GRACE = timedelta(hours=1)
REASON = 'superseded'
ACTOR = 'renewal'

# What an earlier certificate keeps of the record as it was
_CARRIED = ('descr', 'comment', 'csr', 'prv', 'cert_type', 'subject', 'subject_cn', 'issuer', 'valid_from',
            'valid_to', 'san_dns', 'san_ip', 'san_email', 'san_uri', 'san_upn', 'ocsp_uri', 'ocsp_must_staple',
            'private_key_location', 'imported_from', 'created_by', 'source', 'template_id',
            'windows_profile_id', 'template_overrides', 'owner_group_id')


class Choice(NamedTuple):
    """What a renewal does with the certificate it replaces; ``days`` for ``after_days`` only."""
    policy: str
    days: Optional[int] = None

    def as_data(self) -> dict:
        data = {'old_certificate': self.policy}
        if self.days is not None:
            data['old_certificate_days'] = self.days
        return data


def parse_choice(data) -> Optional[Choice]:
    """The choice ``old_certificate`` / ``old_certificate_days`` of a request body make, None when it
    makes none (the instance's default then applies); ValueError says what is wrong."""
    policy, days = (data or {}).get('old_certificate'), (data or {}).get('old_certificate_days')
    if policy in (None, ''):
        if days not in (None, ''):
            raise ValueError('old_certificate_days goes with old_certificate "after_days"')
        return None
    if policy not in CHOICES:
        raise ValueError(f'old_certificate must be one of: {", ".join(CHOICES)}')
    if policy != AFTER_DAYS:
        if days not in (None, ''):
            raise ValueError('old_certificate_days goes with old_certificate "after_days"')
        return Choice(policy)
    if days in (None, ''):
        days = DEFAULT_DAYS
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise ValueError(f'old_certificate_days must be an integer between 1 and {MAX_DAYS}')
    return Choice(AFTER_DAYS, days)


def default_choice() -> Choice:
    """The instance's setting, ``after_deployment`` until one is saved."""
    stored = {row.key: row.value for row in SystemConfig.query.filter(
        SystemConfig.key.in_((DEFAULT_KEY, DEFAULT_DAYS_KEY)))}
    policy = stored.get(DEFAULT_KEY)
    if policy == AFTER_DAYS:
        try:
            return Choice(AFTER_DAYS, min(max(int(stored.get(DEFAULT_DAYS_KEY)), 1), MAX_DAYS))
        except (TypeError, ValueError):
            return Choice(AFTER_DAYS, DEFAULT_DAYS)
    return Choice(policy if policy in CHOICES else AFTER_DEPLOYMENT)


def certificate_digest(crt) -> Optional[str]:
    """SHA-256 of the certificate stored in ``crt`` (its DER), None when it cannot be read."""
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(crt))
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest()


# --- Deployments ---------------------------------------------------------------

def _bindings(record_id) -> list:
    from models.deploy import DeployBinding
    return DeployBinding.query.filter_by(certificate_id=record_id).order_by(DeployBinding.id).all()


def deployment_proof(record_id) -> str:
    """Whether the deployments of the record can prove a replacement: ``ready``, ``no_deployment``,
    ``no_reload`` when one of them reloads nothing UCM sees (no command, or an HTTP API), or ``paused`` when
    one is disabled: what it put on its server may still be served."""
    bindings = _bindings(record_id)
    if not bindings:
        return 'no_deployment'
    if any(b.target.is_http or not b.reload_command for b in bindings):
        return 'no_reload'
    return 'ready' if all(b.enabled and b.target.enabled for b in bindings) else 'paused'


def _reloaded_serial(binding):
    """The serial the binding's last delivery put in service, None unless delivered and reloaded."""
    from models.deploy import DeployDelivery
    last = (DeployDelivery.query.filter_by(binding_id=binding.id, binding_type=DeployDelivery.BINDING_CERTIFICATE)
            .order_by(DeployDelivery.id.desc()).first())
    if last is None or last.status != DeployDelivery.STATUS_DELIVERED:
        return None
    try:
        detail = json.loads(last.detail or '{}')
    except ValueError:
        return None
    return detail.get('serial_number') if detail.get('reload_exit') == 0 else None


def replacement_in_service(version) -> bool:
    """Whether every deployment of the record last delivered, and reloaded, a certificate
    later than ``version``."""
    record = db.session.get(Certificate, version.version_of_id)
    if record is None or deployment_proof(record.id) != 'ready':
        return False
    later = {record.serial_number} | {serial for (serial,) in db.session.query(Certificate.serial_number).filter(
        Certificate.version_of_id == record.id, Certificate.replaced_at > version.replaced_at)}
    return all(_reloaded_serial(b) in later for b in _bindings(record.id))


# --- At the renewal ------------------------------------------------------------

def capture(record) -> Optional[dict]:
    """The certificate of ``record`` before a renewal overwrites it, None when it holds none."""
    if not record.crt:
        return None
    scts = SystemConfig.query.filter_by(key=f'cert_scts_{record.id}').first()
    return {'columns': {name: getattr(record, name) for name in _CARRIED}, 'crt': record.crt,
            'caref': record.caref, 'serial_number': record.serial_number,
            # When this certificate, not the record, was issued
            'created_at': record.renewed_at or record.created_at,
            'revocation': {name: getattr(record, name)
                           for name in ('revoked', 'revoked_at', 'revoke_reason', 'invalidity_at')},
            'scts': scts.value if scts is not None else None}


def _plan(record, valid_to, choice, now):
    """``(policy, revocation date)`` the choice comes to for this record: a replacement no deployment can
    prove, and an end that comes first, keep the certificate. A paused deployment may prove it once enabled."""
    if valid_to is not None and valid_to <= now:
        return KEEP, None
    if choice.policy == AFTER_DEPLOYMENT and deployment_proof(record.id) not in ('ready', 'paused'):
        return KEEP, None
    if choice.policy == AFTER_DAYS:
        due = now + timedelta(days=choice.days or DEFAULT_DAYS)
        return (AFTER_DAYS, due) if valid_to is None or due < valid_to else (KEEP, None)
    return choice.policy, now if choice.policy == NOW else None


def store(record, captured, choice, now) -> Optional[Certificate]:
    """The captured certificate as a row of its own, staged once ``record`` carries the new one (a
    serial is unique under its CA); the caller commits both."""
    from services.cert.unique_subject import lineage
    if captured is None:
        return None
    # A record that named no CA learned it from its renewal; a twin already stored there keeps the serial
    caref = captured['caref'] or record.caref
    if captured['caref'] is None and Certificate.stored_under(caref, captured['serial_number']) is not None:
        caref = None
    policy, due = _plan(record, captured['columns']['valid_to'], choice, cluster_utc_now())
    version = Certificate(refid=str(uuid.uuid4()), crt=captured['crt'])
    for name, value in captured['columns'].items():
        setattr(version, name, value)
    version.caref, version.serial_number = caref, captured['serial_number']
    version.created_at, version.replaced_at = captured['created_at'], now
    version.archived, version.version_of_id = True, record.id
    for name, value in captured['revocation'].items():
        setattr(version, name, value)
    version.revoked = bool(version.revoked)
    version.old_certificate_policy, version.planned_revocation_at = policy, due
    # The same entity as the record, whatever key it held (RFC 5280 §4.1.2.6)
    version.subject_holder = lineage(record)
    db.session.add(version)
    db.session.flush()
    if captured['scts']:
        db.session.add(SystemConfig(key=f'cert_scts_{version.id}', value=captured['scts']))
    _follow(record, version)
    return version


def holds_newer(captured, cert) -> bool:
    """Whether the captured certificate starts after *cert* and ends no earlier. A new short-lived
    certificate starts later, so it replaces one that ends after it."""
    try:
        held = x509.load_pem_x509_certificate(base64.b64decode(captured['crt']))
    except (TypeError, ValueError):
        return False
    return (cert.not_valid_before_utc < held.not_valid_before_utc
            and cert.not_valid_after_utc <= held.not_valid_after_utc)


def capture_for_import(record, cert) -> Optional[dict]:
    """What ``record`` holds before an import gives it *cert*, None when it is that very certificate. The row
    is locked: of two imports at once, the second keeps the certificate of the first."""
    db.session.get(Certificate, record.id, populate_existing=True, with_for_update=True)
    if certificate_digest(record.crt) == hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest():
        return None
    return capture(record)


def _signer_held(captured) -> Optional[str]:
    """The refid of the stored CA whose key signed the captured certificate, None when none did or when it
    already holds that serial."""
    from utils.cert_issuer import signing_ca_for
    try:
        ca = signing_ca_for(x509.load_pem_x509_certificate(base64.b64decode(captured['crt'])))
    except (TypeError, ValueError):
        return None
    if ca is None or Certificate.stored_under(ca.refid, captured['serial_number']) is not None:
        return None
    return ca.refid


def store_imported(record, captured) -> Optional[Certificate]:
    """The certificate an import replaced, with its key, kept until its end: an import revokes nothing.
    Its revocation record follows it. One stored before its CA names it now, if that CA signed it."""
    from models import RevokedSerial
    from services.cert.issued_lookup import apply_persisted_revocation, record_serial_clause
    if captured is None:
        return None
    same_serial = captured['serial_number'] == record.serial_number
    named = None if same_serial else captured['caref'] or _signer_held(captured)  # a serial is unique under its CA
    captured = {**captured, 'caref': named}
    record.renewed_at, record.renewed_times = utc_now(), (record.renewed_times or 0) + 1
    version = store(record, captured, Choice(KEEP), record.renewed_at)
    if named is None:
        version.caref = None  # unlike a renewal, an import does not prove who signed the earlier one
    apply_persisted_revocation(version)
    if version.serial_number and not same_serial:
        RevokedSerial.query.filter(
            RevokedSerial.certificate_id == record.id, record_serial_clause(version.serial_number)).update(
            {RevokedSerial.certificate_id: version.id}, synchronize_session='fetch')
    return version


def _follow(record, version) -> None:
    """What named the replaced certificate names its row: the endpoints seen serving it, the decided
    approval requests that issued or revoked it, and the open recovery requests, which ask for its key."""
    from models.discovered_certificate import DiscoveredCertificate
    from models.key_recovery import KeyRecoveryRequest
    from models.policy import ApprovalRequest
    ApprovalRequest.query.filter_by(certificate_id=record.id).update(
        {'certificate_id': version.id}, synchronize_session='fetch')
    digest = certificate_digest(version.crt)
    if digest is not None:
        DiscoveredCertificate.query.filter_by(
            ucm_certificate_id=record.id, fingerprint_sha256=digest.upper()).update(
            {'ucm_certificate_id': version.id}, synchronize_session='fetch')
    open_requests = KeyRecoveryRequest.query.filter(
        KeyRecoveryRequest.cert_id == record.id, KeyRecoveryRequest.cert_refid == record.refid,
        KeyRecoveryRequest.status.in_(KeyRecoveryRequest.OPEN_STATUSES)).all()
    for req in open_requests:
        # Without a digest (asked on a node of the release before): the certificate it was asked on
        asked = req.cert_sha256 or (digest if req.requested_at >= version.created_at else None)
        if asked is not None and asked == digest:
            req.cert_id, req.cert_refid, req.cert_sha256 = version.id, version.refid, digest


# --- After the renewal ---------------------------------------------------------

def versions_of(record_id) -> list:
    """The earlier certificates of the record, latest first."""
    return (Certificate.query.filter(Certificate.version_of_id == record_id)
            .order_by(Certificate.replaced_at.desc(), Certificate.id.desc()).all())


def live_versions(record_id) -> list:
    """Those neither expired nor revoked for good."""
    from utils.revocation_reasons import HOLD_REASONS
    now = utc_now()
    return [v for v in versions_of(record_id) if (v.valid_to is None or v.valid_to > now)
            and (not v.revoked or v.revoke_reason in HOLD_REASONS)]


def held_with(record) -> list:
    """The earlier certificates its hold put on hold: those held no earlier than the record."""
    from utils.revocation_reasons import HOLD_REASONS
    if record.revoked_at is None:
        return []
    return [v for v in versions_of(record.id) if v.revoked and v.revoke_reason in HOLD_REASONS
            and v.revoked_at is not None and v.revoked_at >= record.revoked_at]


def holding(record_id, serial) -> Optional[Certificate]:
    """The earlier certificate of the record that carries ``serial``, or None."""
    from utils.serial_format import canonical_serial
    if not serial:
        return None
    return next((v for v in versions_of(record_id) if v.serial_number == canonical_serial(serial)), None)


def describe(version, record=None) -> dict:
    """An earlier certificate as the API answers it. ``deployment`` says why the record's deployments
    prove nothing (``deployment_proof``), while no date is planned."""
    from services.cert.issued_lookup import row_persisted_revocation, show_effective_revocation
    data = show_effective_revocation(version.to_dict(), version, row_persisted_revocation(version))
    shown = {key: data[key] for key in (
        'id', 'refid', 'serial_number', 'valid_from', 'valid_to', 'status', 'revoked', 'revoked_at', 'revoke_reason',
        'key_algorithm', 'has_private_key', 'version_of_id', 'replaced_at', 'old_certificate_policy',
        'planned_revocation_at', 'replacement_deployed_at')}
    waiting = version.version_of_id is not None and version.replacement_deployed_at is None
    shown['deployment'] = deployment_proof(version.version_of_id) if waiting else None
    return shown


def same_key(one, other) -> bool:
    """Whether two stored certificates carry one key; False when either does not read. Never judged by the
    SKI, which a CA may leave out or compute its own way (RFC 5280 §4.2.1.2)."""
    digest = certificate_key_sha256(one.crt)
    return digest is not None and digest == certificate_key_sha256(other.crt)


def reason_with(cert, version, reason) -> str:
    """The reason *version* is revoked for with *cert*, revoked for *reason*: another key is not compromised
    with that of *cert*."""
    return REASON if reason == 'keyCompromise' and not same_key(cert, version) else reason


def _reaches_clients(version, memo) -> bool:
    """Whether the CRL of its CA lists *version*, or its OCSP responder says so without a CRL; an ACME or Microsoft CA is told."""
    from services.cert.local_revocation import TOLD_SOURCES
    from services.revocation_publication import publication_of_certificate
    if version.source in TOLD_SOURCES:
        return True
    publication = publication_of_certificate(version, memo)
    return publication is not None and publication.reaches_clients


def outcome_fields(outcome) -> dict:
    """What an answer says of the earlier certificates revoked with another (``revoke_earlier``), those the
    caller may not read left out. ``previous_revoked`` names only those a client learns of."""
    from auth.ca_scope import covers_certificate
    memo = {}
    rows = [(db.session.get(Certificate, vid), serial, revoked) for vid, serial, revoked in outcome]
    readable = [entry for entry in rows if entry[0] is not None and covers_certificate(entry[0], 'read:certificates')]
    done = [(row, serial, _reaches_clients(row, memo)) for row, serial, revoked in readable if revoked]
    return {'previous_revoked': [{'id': row.id, 'serial_number': serial} for row, serial, told in done if told],
            'previous_unpublished': [{'id': row.id, 'serial_number': serial} for row, serial, told in done if not told],
            'previous_not_revoked': [{'id': row.id, 'serial_number': serial, 'retried': row.planned_revocation_at is not None}
                                     for row, serial, revoked in readable if not revoked]}


def outcome_sentence(fields) -> str:
    """``outcome_fields`` in words, to follow the message of the revocation; '' when there is nothing to say."""
    def named(rows):
        return ', '.join(row['serial_number'] for row in rows)
    done, failed, untold = (fields.get(f'previous_{name}') or [] for name in ('revoked', 'not_revoked', 'unpublished'))
    return ((f'. Previous versions revoked with it: {named(done)}' if done else '')
            + (f'. Previous versions revoked but not published yet: {named(untold)}' if untold else '')
            + (f'. Previous versions not revoked: {named(failed)}' if failed else '')
            + ('. UCM tries again in a few minutes' if any(row['retried'] for row in failed) else ''))


def owe_revocation(version_id, reason) -> None:
    """Plan now the revocation that has just failed; a hold is not planned. Never raises."""
    from utils.revocation_reasons import HOLD_REASONS
    if reason in HOLD_REASONS:
        return
    try:
        Certificate.query.filter(Certificate.id == version_id, Certificate.revoked.isnot(True)).update(
            {Certificate.planned_revocation_at: cluster_utc_now()}, synchronize_session='fetch')
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error("Revocation of certificate %s not planned again: %s", version_id, e, exc_info=True)


def _due_reason(version) -> tuple:
    """``(reason, invalidity date)`` a planned revocation is carried out with: those of the record once it is
    revoked for good, since it takes its earlier certificates with it."""
    from utils.revocation_reasons import HOLD_REASONS, normalize_revocation_reason
    record = db.session.get(Certificate, version.version_of_id) if version.version_of_id else None
    if record is None or not record.revoked or record.revoke_reason in HOLD_REASONS:
        return REASON, None
    asked = normalize_revocation_reason(record.revoke_reason) or REASON
    reason = reason_with(record, version, asked)
    return reason, record.invalidity_at if reason == asked else None


def _still_due(version) -> bool:
    """Asked under the row's lock: a cancellation committed meanwhile wins."""
    return version.planned_revocation_at is not None and version.planned_revocation_at <= cluster_utc_now()


def revoke_due(version_id, *, username=ACTOR, publish_crl=True) -> bool:
    """Carry out the planned revocation of one earlier certificate through the ordinary service. Never
    raises: what failed stays planned and the next pass takes it."""
    from services.cert.mixins.lifecycle import LifecycleMixin, NotDue
    try:
        version = db.session.get(Certificate, version_id)
        reason, invalidity_at = _due_reason(version) if version is not None else (REASON, None)
        version = LifecycleMixin.revoke_certificate(
            version_id, reason=reason, username=username, invalidity_at=invalidity_at, revoke_related=False,
            due=_still_due, publish_crl=publish_crl)
        tell_issuer(version, reason)
        return True
    except NotDue:
        db.session.rollback()
    except Exception as e:
        db.session.rollback()
        logger.error("Planned revocation of certificate %s failed, tried again later: %s", version_id, e,
                     exc_info=True)
    return False


def tell_issuer(cert, reason) -> None:
    """A certificate another CA publishes for (ACME, Microsoft) is revoked there too; never raises."""
    try:
        if cert.source == 'msca':
            from services.msca.propagation import propagate_revocation
            propagate_revocation(cert, reason)
        else:
            from services.cert.mixins.lifecycle import _propagate_to_acme_ca
            _propagate_to_acme_ca(cert, reason)
    except Exception as e:
        db.session.rollback()
        logger.error("Issuer of certificate %s not told of its revocation: %s", cert.id, e, exc_info=True)


def publish_crls(cert_ids, username) -> None:
    """One CRL for each CA the certificates name, when it publishes one, then the audit of the revocations
    still unpublished; a failure is logged and the hourly CRL pass takes it."""
    from services.cert.renewal import current_issuer
    from services.crl import CRLService
    seen = set()
    for cert_id in cert_ids:
        issuer = current_issuer(cert_id)
        if issuer is None or issuer[0] in seen:
            continue
        seen.add(issuer[0])
        if not issuer[2]:
            continue
        try:
            CRLService.generate_crl(issuer[0], username=username)
        except Exception as e:
            db.session.rollback()
            logger.error("CRL of CA %s not regenerated: %s", issuer[0], e, exc_info=True)
    from services.cert.mixins.lifecycle import _audit_actor
    from services.revocation_publication import audit_revocation
    for cert_id in cert_ids:
        cert = db.session.get(Certificate, cert_id)
        if cert is not None:
            audit_revocation(cert_id, cert.descr or cert.subject or f'Cert #{cert_id}', _audit_actor(username))


def cancel_planned_revocation(version_id) -> bool:
    """Keep the certificate until its end; False when nothing was planned any more."""
    changed = Certificate.query.filter(
        Certificate.id == version_id, Certificate.revoked.isnot(True),
        or_(Certificate.planned_revocation_at.isnot(None),
            Certificate.old_certificate_policy == AFTER_DEPLOYMENT)).update(
        {Certificate.old_certificate_policy: KEEP, Certificate.planned_revocation_at: None},
        synchronize_session='fetch')
    return changed == 1


def _confirm_replacements(now) -> int:
    from models.deploy import DeployBinding
    waiting = [i for (i,) in db.session.query(Certificate.id).filter(
        Certificate.version_of_id.in_(db.session.query(DeployBinding.certificate_id)
                                      .filter(DeployBinding.enabled.is_(True))),
        Certificate.replacement_deployed_at.is_(None), Certificate.revoked.isnot(True),
        Certificate.valid_to > now).order_by(Certificate.id)]
    confirmed = 0
    for version_id in waiting:
        try:
            version = db.session.get(Certificate, version_id, populate_existing=True)
            if version is None or version.replacement_deployed_at is not None or not replacement_in_service(version):
                continue
            Certificate.query.filter(Certificate.id == version_id).update(
                {Certificate.replacement_deployed_at: now}, synchronize_session='fetch')
            # In its own statement: a choice cancelled meanwhile plans nothing
            Certificate.query.filter(
                Certificate.id == version_id, Certificate.old_certificate_policy == AFTER_DEPLOYMENT,
                Certificate.planned_revocation_at.is_(None)).update(
                {Certificate.planned_revocation_at: now + GRACE}, synchronize_session='fetch')
            db.session.commit()
            confirmed += 1
        except Exception as e:
            db.session.rollback()
            logger.error("Deployment of the replacement of certificate %s not checked: %s", version_id, e,
                         exc_info=True)
    return confirmed


def process_previous_versions() -> dict:
    """Scheduler task (leader): note the replacements every deployment put in service, then revoke
    what is due. Each row is decided under its lock, so a second node revokes nothing twice."""
    now = cluster_utc_now()
    stats = {'confirmed': _confirm_replacements(now), 'revoked': 0}
    due = [i for (i,) in db.session.query(Certificate.id).filter(
        Certificate.planned_revocation_at <= now,
        Certificate.revoked.isnot(True), Certificate.valid_to > now).order_by(Certificate.id)]
    revoked = [i for i in due if revoke_due(i, publish_crl=False)]
    publish_crls(revoked, ACTOR)
    stats['revoked'] = len(revoked)
    return stats

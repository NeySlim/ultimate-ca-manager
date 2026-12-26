"""
Delegated OCSP Responder Auto-Renewal
Re-issues delegated OCSP responder certificates before they expire and
rebinds the responder configuration to the renewed certificate, so a
short-lived (e.g. 90-day) OCSP signing certificate rotates without manual
action (issue #226 follow-up).

The renewal reuses the responder's existing key pair and copies the old
certificate's extensions verbatim (KU, OCSPSigning EKU, id-pkix-ocsp-nocheck),
so the renewed certificate always passes the delegated-responder rule,
OCSPService.check_delegated_responder; a responder issued before the
extension was emitted gets it here.
"""
import base64
import logging
import uuid
from datetime import timedelta

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed448, ed25519
from cryptography.x509.oid import ExtensionOID
from utils.eku_validation import add_ocsp_nocheck_if_responder

from models import CA, AuditLog, Certificate, SystemConfig, db
from utils.datetime_utils import cert_not_before, utc_now
from utils.dn_parse import subject_common_name
from utils.key_codec import load_pem_bytes, refuse_eddsa_key

logger = logging.getLogger(__name__)

RESPONDER_KEY_PREFIX = 'ocsp_responder_cert_'
DEFAULT_RENEW_DAYS = 30


from utils.x509_aki import authority_key_identifier_from_issuer
from utils.cert_issuer import authority_key_identifier_hex
from utils.signing_hash import rsa_padding_for


def _get_config(key, default=None):
    row = SystemConfig.query.filter_by(key=key).first()
    return row.value if row else default


def renewed_by_responder_task(model=Certificate):
    """SQL condition: *model* is bound as a CA's delegated responder and this task
    renews it (it holds the key and ``ocsp_responder_auto_renew`` is unset or 'true')."""
    from sqlalchemy import String, and_, cast, or_, select
    # Uncorrelated, so read once per statement; no NULL in the list keeps NOT IN equal to NOT EXISTS
    bound = cast(model.id, String).in_(select(SystemConfig.value).where(
        SystemConfig.key.like(f'{RESPONDER_KEY_PREFIX}%'), SystemConfig.value.isnot(None)))
    switched_off = select(SystemConfig.id).where(
        SystemConfig.key == 'ocsp_responder_auto_renew',
        or_(SystemConfig.value.is_(None), SystemConfig.value != 'true')).exists()
    return and_(bound, model.prv.isnot(None), model.prv != '', ~switched_off)


def _renew_threshold_days(lifetime_days: int) -> int:
    """Days-before-expiry threshold, bounded so short-lived responders don't
    renew immediately after issuance (never earlier than 1/3 of lifetime left).
    """
    try:
        configured = int(_get_config('ocsp_responder_renew_days', DEFAULT_RENEW_DAYS))
    except (TypeError, ValueError):
        configured = DEFAULT_RENEW_DAYS
    return max(1, min(configured, max(1, lifetime_days // 3)))


def _renew_responder_cert(ca: CA, cert: Certificate):
    """Re-issue *cert* with the same key pair and extensions, signed by *ca*.

    Returns the new Certificate row (committed) or raises.
    """
    old_cert = x509.load_pem_x509_certificate(
        base64.b64decode(cert.crt), default_backend()
    )
    key_pem = load_pem_bytes(cert.prv, context=f"certificate {cert.id}")
    refuse_eddsa_key(key_pem, f'OCSP responder certificate {cert.id}')
    private_key = serialization.load_pem_private_key(
        key_pem, password=None, backend=default_backend()
    )

    ca_cert = x509.load_pem_x509_certificate(
        base64.b64decode(ca.crt), default_backend()
    )
    from utils.ca_signing_window import check_issuer_window, clamp_not_after
    check_issuer_window(ca_cert)
    from services.hsm.ca_key_loader import get_ca_signing_key
    ca_key = get_ca_signing_key(ca)

    lifetime_days = max(1, (cert.valid_to - cert.valid_from).days) \
        if cert.valid_from and cert.valid_to else 90

    now = utc_now()  # one clock for both ends: the span is exact
    not_before = cert_not_before(now)
    not_after = clamp_not_after(now + timedelta(days=lifetime_days), ca_cert)

    from utils.request_names import refuse_copied_subject
    refuse_copied_subject(old_cert.subject, 'The OCSP responder subject')
    builder = (
        x509.CertificateBuilder()
        .subject_name(old_cert.subject)
        .issuer_name(ca_cert.subject)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
    )

    # Copy extensions verbatim (same key => same SKI); the AKI is rebuilt from
    # the CA certificate in case the CA was re-keyed since original issuance.
    # BR 7.1.2.8: under a CA in CA/Browser Forum mode, no SAN, CRL pointer, policy or AIA, and
    # digitalSignature alone (A5); the responder's other extensions are carried over
    dropped = {ExtensionOID.AUTHORITY_KEY_IDENTIFIER}
    if ca.cabf_mode:
        dropped |= {ExtensionOID.SUBJECT_ALTERNATIVE_NAME, ExtensionOID.CRL_DISTRIBUTION_POINTS,
                    ExtensionOID.CERTIFICATE_POLICIES, ExtensionOID.AUTHORITY_INFORMATION_ACCESS,
                    ExtensionOID.KEY_USAGE, ExtensionOID.FRESHEST_CRL}
        builder = builder.add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False),
                                        critical=True)
    for ext in old_cert.extensions:
        if ext.oid in dropped:
            continue
        builder = builder.add_extension(ext.value, critical=ext.critical)
    # A responder issued before id-pkix-ocsp-nocheck was emitted gets it on
    # renewal (idempotent when the old certificate already carries it)
    try:
        old_ekus = list(old_cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        old_ekus = []
    builder = add_ocsp_nocheck_if_responder(builder, old_ekus)
    builder = builder.add_extension(
        authority_key_identifier_from_issuer(ca_cert),
        critical=False,
    )

    from services.policy_service import (PolicyEvaluationService, PolicyViolation,
                                         key_label_for_public_key)
    from utils.issuance_defaults import log_renewal_digest, renewal_digest
    # The policies judge a renewal by the CN they judged the issuance by, the first one
    scope_cn = subject_common_name(old_cert.subject) or cert.subject_cn
    sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
        PolicyEvaluationService.applicable_policies(ca.id, cert.template_id, scope_cn),
        ca_key, renewal_digest(old_cert, ca_key), explicit=False,
        key_type=key_label_for_public_key(private_key.public_key()),
        not_after=not_after.date(),
        context={'operation': 'renewal', 'subject': cert.subject_cn, 'ca_id': ca.id})
    if violations:
        raise PolicyViolation('; '.join(violations))
    log_renewal_digest(logger, old_cert, sign_hash, f'OCSP responder {cert.subject_cn}')
    new_cert = builder.sign(ca_key, sign_hash, default_backend(),
                            rsa_padding=rsa_padding_for(ca_key, sign_hash))

    cert_pem = new_cert.public_bytes(serialization.Encoding.PEM).decode()

    db_cert = Certificate(
        refid=str(uuid.uuid4())[:8],
        descr=cert.descr,
        caref=ca.refid,
        crt=base64.b64encode(cert_pem.encode()).decode(),
        prv=cert.prv,  # same key pair, same stored (possibly encrypted) form
        cert_type=cert.cert_type,
        subject=new_cert.subject.rfc4514_string(),
        subject_cn=cert.subject_cn,
        issuer=new_cert.issuer.rfc4514_string(),
        serial_number=str(new_cert.serial_number),
        aki=authority_key_identifier_hex(new_cert),
        ski=cert.ski,
        key_algo=cert.key_algo,
        valid_from=not_before,
        valid_to=not_after,
        source=cert.source,
        template_id=cert.template_id,
        template_overrides=cert.template_overrides,  # renewal at par keeps the record (#258)
        created_by='system:ocsp-renewal',
    )
    db.session.add(db_cert)
    db.session.flush()  # need the new id to rebind the responder pointer
    return db_cert


def _rebind(key, old_cert_id, new_cert_id) -> bool:
    """Point the responder binding at the new certificate only if it still names the old
    one: of two runners renewing the same responder, one rebinds and the other rolls back.
    A bulk UPDATE escapes the flush listener: the CA's records are published here (#450)."""
    rebound = SystemConfig.query.filter(
        SystemConfig.key == key, SystemConfig.value == str(old_cert_id),
    ).update({SystemConfig.value: str(new_cert_id)}, synchronize_session=False) == 1
    suffix = key[len(RESPONDER_KEY_PREFIX):]
    if rebound and suffix.isdigit():
        from services.cert.local_revocation import publish_signed_for
        publish_signed_for(db.session.get(CA, int(suffix)))
    return rebound


def _archive(cert_id, serial) -> bool:
    """Archive the old responder row only if it still holds the serial this run renewed
    (a row already archived included): re-checked after any lock wait, so a row renewed
    in place meanwhile is left as it is."""
    archived = Certificate.query.filter(
        Certificate.id == cert_id, Certificate.serial_number == serial,
    ).update({Certificate.archived: True}, synchronize_session=False) == 1
    if archived:
        from sqlalchemy.orm.attributes import set_committed_value
        set_committed_value(db.session.get(Certificate, cert_id), 'archived', True)
    return archived


def run_ocsp_responder_renewal():
    """Scheduled task: renew delegated OCSP responder certs nearing expiry."""
    if _get_config('ocsp_responder_auto_renew', 'true') != 'true':
        logger.debug("OCSP responder auto-renewal is disabled")
        return {'renewed': 0, 'failed': 0, 'skipped': 0}

    stats = {'renewed': 0, 'failed': 0, 'skipped': 0}

    bindings = SystemConfig.query.filter(
        SystemConfig.key.like(f'{RESPONDER_KEY_PREFIX}%')
    ).all()

    for binding in bindings:
        try:
            ca_id = int(binding.key[len(RESPONDER_KEY_PREFIX):])
            cert_id = int(binding.value)
        except (TypeError, ValueError):
            stats['skipped'] += 1
            continue

        cert = db.session.get(Certificate, cert_id)
        if not cert or not cert.crt or not cert.prv or cert.revoked:
            stats['skipped'] += 1
            continue

        if not cert.valid_to:
            stats['skipped'] += 1
            continue

        lifetime_days = max(1, (cert.valid_to - cert.valid_from).days) \
            if cert.valid_from else 90
        threshold = utc_now() + timedelta(days=_renew_threshold_days(lifetime_days))
        # An already-expired responder is renewed too: same-key re-issuance is
        # safe and restores OCSP service instead of leaving it degraded.
        if cert.valid_to > threshold:
            stats['skipped'] += 1
            continue

        ca = db.session.get(CA, ca_id)
        if not ca or not ca.crt or not ca.has_private_key or ca.offline or ca.revoked_in_chain:
            logger.warning(
                "OCSP responder renewal: CA %s unavailable for cert %s; skipping",
                ca_id, cert_id,
            )
            stats['skipped'] += 1
            continue
        try:
            from utils.ca_signing_window import check_issuer_window
            check_issuer_window(x509.load_pem_x509_certificate(
                base64.b64decode(ca.crt), default_backend()))
        except ValueError as e:
            # Outside its window the CA cannot sign: skipped like an offline
            # CA rather than counted as a failure at every run
            logger.warning("OCSP responder renewal: CA %s cannot sign (%s); skipping", ca_id, e)
            stats['skipped'] += 1
            continue

        try:
            binding_key = binding.key
            new_row = _renew_responder_cert(ca, cert)
            if not _rebind(binding_key, cert_id, new_row.id):
                db.session.rollback()
                logger.info("OCSP responder of CA %s already renewed by another runner", ca_id)
                stats['skipped'] += 1
                continue
            if not _archive(cert_id, cert.serial_number):
                db.session.rollback()
                logger.info("OCSP responder %s of CA %s renewed meanwhile; left as it is",
                            cert_id, ca_id)
                stats['skipped'] += 1
                continue
            # A renewal is an issuance, counted in this commit; the CA row is locked only
            # after the responder row, the order an in-place renewal of that row takes
            db.session.flush()
            from utils.ca_serial_counter import next_ca_serial
            next_ca_serial(ca)
            from services.audit.staging import stage_audit_entry
            stage_audit_entry(
                action='ocsp_responder.auto_renewed',
                resource_type='ca',
                resource_id=ca_id,
                resource_name=ca.descr,
                details=(
                    f'Delegated OCSP responder cert {cert.id} renewed as '
                    f'{new_row.id} (valid to {new_row.valid_to})'
                ),
            )
            db.session.commit()
            from services.webhook_service import emit_cert_renewed
            emit_cert_renewed(new_row.to_dict(), ca_refid=ca.refid, actor='system:ocsp-renewal')
            # The CA's cached answers embed the old responder certificate
            try:
                from services.ocsp_service import OCSPService
                OCSPService.invalidate_ca_cache(ca_id)
            except Exception as e:
                logger.warning("OCSP cache not dropped for CA %s after responder renewal: %s", ca_id, e)
            stats['renewed'] += 1
            logger.info(
                "OCSP responder renewed for CA %s: cert %s -> %s",
                ca_id, cert.id, new_row.id,
            )
        except Exception as e:
            db.session.rollback()
            stats['failed'] += 1
            logger.error(
                "OCSP responder renewal failed for CA %s cert %s: %s",
                ca_id, cert_id, e, exc_info=True,
            )
            try:
                from services.audit.staging import stage_audit_entry
                stage_audit_entry(
                    action='ocsp_responder.auto_renewal_failed',
                    resource_type='ca',
                    resource_id=ca_id,
                    details=f'Delegated OCSP responder renewal failed: {e}',
                )
                db.session.commit()
            except Exception:
                db.session.rollback()

    if stats['renewed'] or stats['failed']:
        logger.info(
            "OCSP responder renewal complete: %s renewed, %s failed, %s skipped",
            stats['renewed'], stats['failed'], stats['skipped'],
        )
    return stats

"""
Certificate Auto-Renewal Service
Automatically renews certificates before they expire.
Only certificates whose private key the server holds are candidates: a
certificate enrolled through SCEP, EST, WSTEP or ACME keeps its key on the
device, which renews through its protocol, and a certificate re-signed here
could never reach it. Auto-renewal does not re-key: the existing key pair is
re-signed, so exports made from the previous certificate keep working.
"""
import datetime
import json
import logging
from html import escape as html_escape

from sqlalchemy import func
from sqlalchemy.orm.exc import ObjectDeletedError

from models import db, Certificate, CA, SystemConfig
from services import auto_renewal_failures
from services.cert.renewal import (RenewalError, SERIAL_UNSET, check_renewable,
                                  renew_certificate_in_place)
from utils.datetime_utils import to_naive_utc, utc_now

logger = logging.getLogger(__name__)

# Actor of scheduled renewals: audit entries, approval requests, CRLs
AUTO_RENEWAL_ACTOR = 'auto-renewal'
# The pass runs every 12 hours: a certificate meets one in its last third only when that third
# lasts a pass or more, so shorter lifetimes are left to their protocol (#477)
PASS_INTERVAL = datetime.timedelta(hours=12)
MIN_RENEWABLE_LIFETIME = 3 * PASS_INTERVAL

# Settings stored as 'true' / 'false'
_FLAG_KEYS = ('enabled', 'notify_on_renewal', 'notify_on_failure')


def _json_list(key: str, raw):
    """The JSON list stored under ``key``, or None (with a warning) when
    the value is not valid JSON or not a list."""
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning(f"Setting {key} is not valid JSON; ignored")
        return None
    if not isinstance(value, list):
        logger.warning(f"Setting {key} is not a JSON list; ignored")
        return None
    return value


def stored_source_in(sources):
    """The certificates whose source is among *sources*; a NULL or empty source is a manual one, as the
    API reads it. Never NULL, so its negation is the certificates outside *sources*."""
    return func.coalesce(func.nullif(Certificate.source, ''), 'manual').in_(list(sources or []))

class AutoRenewalService:
    """Service for automatic certificate renewal"""

    @staticmethod
    def get_renewal_config():
        """Get auto-renewal configuration"""
        config = {
            'enabled': False,
            'days_before_expiry': 30,
            # Sources to auto-renew: manual covers the issue form and signed
            # requests; the protocol sources only match certificates whose
            # key the server holds (EST server-side key generation)
            'renewal_sources': ['manual', 'scep', 'acme', 'est'],
            'notify_on_renewal': True,
            'notify_on_failure': True,
        }

        # One query for the five settings: the dashboard queue reads them on every request
        stored = {row.key: row for row in SystemConfig.query.filter(SystemConfig.key.in_((
            'auto_renewal_enabled', 'auto_renewal_days', 'auto_renewal_sources',
            'auto_renewal_notify_on_renewal', 'auto_renewal_notify_on_failure')))}

        enabled = stored.get('auto_renewal_enabled')
        if enabled:
            config['enabled'] = enabled.value == 'true'

        days = stored.get('auto_renewal_days')
        if days:
            try:
                config['days_before_expiry'] = int(days.value)
            except (TypeError, ValueError):
                logger.warning("Setting auto_renewal_days is not an integer; ignored")

        sources = stored.get('auto_renewal_sources')
        if sources:
            parsed = _json_list('auto_renewal_sources', sources.value)
            if parsed is not None and all(isinstance(v, str) for v in parsed):
                config['renewal_sources'] = parsed
            elif parsed is not None:
                logger.warning("Setting auto_renewal_sources holds non-string values; ignored")

        for flag in ('notify_on_renewal', 'notify_on_failure'):
            row = stored.get(f'auto_renewal_{flag}')
            if row:
                config[flag] = row.value == 'true'
        return config

    @staticmethod
    def set_renewal_config(config: dict):
        """Update auto-renewal configuration"""
        # The stored keys get_renewal_config reads back
        db_keys = {'renewal_sources': 'auto_renewal_sources',
                   'days_before_expiry': 'auto_renewal_days'}
        for key, value in config.items():
            db_key = db_keys.get(key, f'auto_renewal_{key}')
            if key in _FLAG_KEYS:
                db_value = 'true' if value else 'false'
            elif key == 'renewal_sources':
                db_value = json.dumps(value)
            else:
                db_value = str(value)

            existing = SystemConfig.query.filter_by(key=db_key).first()
            if existing:
                existing.value = db_value
            else:
                db.session.add(SystemConfig(key=db_key, value=db_value))

        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Auto-renewal settings not saved: {_commit_err}", exc_info=True)
            raise

    @staticmethod
    def get_certificates_for_renewal():
        """Get certificates eligible for auto-renewal"""
        config = AutoRenewalService.get_renewal_config()
        if not config['enabled']:
            return []

        threshold = utc_now() + datetime.timedelta(days=config['days_before_expiry'])

        # NOTE: Certificate has no `status` column — `revoked` boolean + `archived` instead.
        # Expiry uses `valid_to`, not `not_after`.
        certs = Certificate.query.filter(
            Certificate.revoked.is_(False),
            (Certificate.archived.is_(False)) | (Certificate.archived.is_(None)),
            Certificate.valid_to.isnot(None),
            Certificate.valid_to <= threshold,
            Certificate.valid_to >= utc_now(),  # don't try to renew already-expired
            Certificate.crt.isnot(None),  # only issued certs, not CSRs
            # A certificate whose key the device holds cannot be delivered by
            # the scheduler; the device renews through its protocol
            Certificate.prv.isnot(None),
            Certificate.prv != '',
            stored_source_in(config['renewal_sources']),
            # A certificate of a Windows enrollment profile renews through Windows only
            Certificate.windows_profile_id.is_(None),
        ).all()

        return [c for c in certs if not AutoRenewalService._too_short(c)
                and AutoRenewalService._in_renewal_window(c, config['days_before_expiry'])]

    @staticmethod
    def waiting_certificates(config) -> dict:
        """Count the certificates expiring within the window that this pass
        leaves alone, by reason, so a run that renews nothing says why."""
        now = utc_now()
        rows = db.session.query(
            Certificate.prv, Certificate.source, Certificate.valid_from, Certificate.valid_to,
        ).filter(
            Certificate.revoked.is_(False),
            (Certificate.archived.is_(False)) | (Certificate.archived.is_(None)),
            Certificate.crt.isnot(None),
            Certificate.valid_to.isnot(None),
            Certificate.valid_to <= now + datetime.timedelta(days=config['days_before_expiry']),
            Certificate.valid_to >= now,
        ).all()
        waiting = {'not_yet_due': 0, 'no_private_key': 0, 'source_excluded': 0, 'too_short': 0}
        for cert in rows:
            if not cert.prv:
                waiting['no_private_key'] += 1
            elif (cert.source or 'manual') not in config['renewal_sources']:
                waiting['source_excluded'] += 1
            elif AutoRenewalService._too_short(cert):
                waiting['too_short'] += 1
            elif not AutoRenewalService._in_renewal_window(cert, config['days_before_expiry']):
                waiting['not_yet_due'] += 1
        return waiting

    @staticmethod
    def _too_short(cert) -> bool:
        """Whether the lifetime is under MIN_RENEWABLE_LIFETIME, which the pass does not renew."""
        if cert.valid_from is None:
            return False
        return to_naive_utc(cert.valid_to) - to_naive_utc(cert.valid_from) < MIN_RENEWABLE_LIFETIME

    @staticmethod
    def _in_renewal_window(cert: Certificate, days_before_expiry: int) -> bool:
        """Never before the last third of the lifetime, as ARI and the OCSP
        responder do: otherwise a certificate about as long as the window is
        re-signed on every pass from the day it is issued."""
        window = datetime.timedelta(days=days_before_expiry)
        if cert.valid_from is not None:
            lifetime = to_naive_utc(cert.valid_to) - to_naive_utc(cert.valid_from)
            if lifetime > datetime.timedelta(0):
                window = min(window, lifetime / 3)
        return to_naive_utc(cert.valid_to) <= to_naive_utc(utc_now()) + window

    @staticmethod
    def renew_certificate(cert: Certificate, regenerate_crl: bool = True, known_serial=SERIAL_UNSET) -> tuple:
        """Renew one certificate in place for the scheduler: ``(True, id)``,
        ``(None, message)`` when the row is gone or another request overtook the renewal,
        else ``(False, message)``."""
        # Read before the call: a rollback expires the instance
        try:
            cert_id, common_name = cert.id, cert.common_name
        except ObjectDeletedError:
            db.session.rollback()
            return None, 'Certificate no longer exists'

        try:
            outcome = renew_certificate_in_place(
                cert, username=AUTO_RENEWAL_ACTOR, actor_user_id=None, rekey=False,
                regenerate_crl=regenerate_crl, trigger='auto', known_serial=known_serial)
        except RenewalError as e:
            db.session.rollback()
            # Gone, or overtaken by another request: the next pass reads the row anew
            if e.overtaken or not AutoRenewalService._row_exists(cert_id):
                logger.info(f"Auto-renewal skipped cert {cert_id}: {e.message}")
                return None, e.message
            logger.warning(f"Auto-renewal of cert {cert_id} refused: {e.message}")
            AutoRenewalService._log_failure(cert_id, common_name, e.message)
            return False, e.message
        except Exception as e:
            db.session.rollback()
            logger.error(f"Auto-renewal of cert {cert_id} failed: {e}", exc_info=True)
            AutoRenewalService._log_failure(cert_id, common_name, 'Renewal failed')
            return False, 'Renewal failed'

        logger.info(f"Auto-renewed cert {cert_id} ({common_name})")
        for notice in outcome.get('notices') or []:
            logger.info(f"Auto-renewed cert {cert_id}: {notice}")
        return True, cert_id

    @staticmethod
    def _row_exists(cert_id) -> bool:
        """Whether the row is still stored, asked of the database rather
        than the identity map; True when that cannot be told."""
        try:
            return db.session.query(Certificate.id).filter(Certificate.id == cert_id).first() is not None
        except Exception:
            db.session.rollback()
            logger.warning(f"Could not check whether cert {cert_id} still exists", exc_info=True)
            return True

    @staticmethod
    def _log_failure(cert_id, common_name, reason: str):
        """Audit entry for a failed scheduled renewal; never raises."""
        from services.audit.staging import stage_audit_entry
        try:
            stage_audit_entry(
                action='certificate.auto_renewal_failed',
                resource_type='certificate',
                resource_id=str(cert_id),
                resource_name=common_name,
                details=f'Auto-renewal failed: {reason}',
                username=AUTO_RENEWAL_ACTOR,
                success=False,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.warning(f"Auto-renewal failure of cert {cert_id} not audited", exc_info=True)

    @staticmethod
    def _declined(cert) -> bool:
        """True when an approver rejected the scheduler's renewal of this
        very certificate (same serial): a decision, kept until it changes."""
        import json as _json
        from models.policy import ApprovalRequest
        from utils.serial_format import names_certificate
        rows = ApprovalRequest.query.filter_by(status='rejected', request_type='renewal').filter(
            ApprovalRequest.request_data.like(f'%"certificate_id": {int(cert.id)},%')).all()
        for row in rows:
            try:
                data = _json.loads(row.request_data or '{}')
            except ValueError:
                continue
            if (data.get('trigger') == 'auto' and data.get('certificate_id') == cert.id
                    and names_certificate(data.get('serial_number'), cert, row.created_at)):
                return True
        return False

    @staticmethod
    def _held_for_approval(cert, *, already_queued: bool):
        """Why a renewal policy holds ``cert`` (or the partner renewed with it):
        'queued' (a request is queued now or already waits), 'declined' (its
        renewal was rejected), or None when no policy requires approval."""
        from services.approval_gate import pair_policy, queue_renewal, renewal_policy_for
        from services.cert.renewal import renewal_partner
        partner = renewal_partner(cert)
        members = [cert] + ([partner] if partner is not None else [])
        declined = not already_queued and any(AutoRenewalService._declined(m) for m in members)
        if already_queued or declined:
            if pair_policy(renewal_policy_for(cert, 'renewal'),
                           renewal_policy_for(partner, 'renewal') if partner is not None else None) is None:
                return None
            return 'declined' if declined else 'queued'
        _policy, approval = queue_renewal(None, cert, scheduled_by=AUTO_RENEWAL_ACTOR, partner=partner)
        if approval is None:
            return None
        logger.info(f"Auto-renewal of cert {cert.id} queued for approval (request #{approval.id})")
        return 'queued'

    @staticmethod
    def run_auto_renewal():
        """
        Run auto-renewal for all eligible certificates.
        This is called by the scheduler service.
        """
        config = AutoRenewalService.get_renewal_config()
        if not config['enabled']:
            logger.debug("Auto-renewal is disabled")
            return {'renewed': 0, 'failed': 0, 'skipped': 0}

        certs = AutoRenewalService.get_certificates_for_renewal()
        # The batch works from the listing (id, serial): each commit in the
        # batch expires the listed instances, so every row is read again
        # before its turn (an operator may have renewed it, which is then
        # refused, or deleted it, which is then skipped)
        listed = [(c.id, c.serial_number) for c in certs]

        # Counted before the batch: a short certificate renewed here would
        # otherwise come back as not yet due
        stats = {'renewed': 0, 'failed': 0, 'skipped': 0, 'queued': 0, 'errors': [],
                 'waiting': AutoRenewalService.waiting_certificates(config)}
        # Renewed rows: the CRL of the CA each names by then is published once, after the batch
        renewed_ids = []

        # A renewal an operator queued for approval is a human decision the
        # scheduler does not pre-empt, as long as that decision (or the
        # request's expiry) comes before the certificate expires; the
        # certificate is picked up again once the request is resolved
        from services.approval_gate import (PairApprovalConflict, expire_stale_requests,
                                            pending_target_ids)
        from services.cert.renewal import renewal_partner
        expire_stale_requests()
        awaiting_approval = pending_target_ids('renewal', 'certificate_id')
        # Members of a related pair already renewed or queued with the other one: stats key
        done_with_pair = {}

        for cert_id, listed_serial in listed:
            if cert_id in done_with_pair:
                stats[done_with_pair[cert_id]] += 1
                continue
            # Read again from the database, not from the identity map: the
            # first row of the batch is not expired yet, and a row deleted
            # meanwhile would otherwise be found as listed
            cert = db.session.get(Certificate, cert_id, populate_existing=True)
            if cert is None:
                logger.info(f"Auto-renewal skipped cert {cert_id}: deleted meanwhile")
                stats['skipped'] += 1
                continue
            if cert.archived:
                stats['skipped'] += 1
                continue
            # Revoked by its CA's record: marked so once, not refused on every pass
            from services.cert.issued_lookup import apply_persisted_revocation
            from utils.db_transaction import commit_or_rollback
            if apply_persisted_revocation(cert):
                if commit_or_rollback(logger, f"Auto-renewal: revocation of cert {cert_id} not marked"):
                    logger.info(f"Auto-renewal skipped cert {cert_id}: revoked by its CA's record")
                stats['skipped'] += 1
                continue
            common_name = cert.common_name
            try:
                partner = renewal_partner(cert)
            except RenewalError:  # an unreadable member: the renewal below refuses and records it
                partner = None
            except Exception:  # the renewal itself then reports what is wrong with the row
                logger.warning(f"Auto-renewal: related certificate of {cert_id} not read", exc_info=True)
                partner = None
            pair_ids = [str(cert.id)] + ([str(partner.id)] if partner is not None else [])
            deadlines = [awaiting_approval[i] for i in pair_ids if i in awaiting_approval]
            valid_to = to_naive_utc(cert.valid_to)
            if valid_to is not None and any(d < valid_to for d in deadlines):
                logger.info(f"Auto-renewal skipped cert {cert.id}: renewal awaiting approval")
                stats['skipped'] += 1
                continue
            # A policy that requires approval for renewals holds the scheduler
            # too: the renewal is queued once, and performed on approval only.
            # As on the routes, a renewal no approval could honour is refused before the gate
            try:
                check_renewable(cert, 'auto')
                held = AutoRenewalService._held_for_approval(
                    cert, already_queued=bool(deadlines))
            except (PairApprovalConflict, RenewalError) as e:  # RenewalError: refused, or the pair not read
                db.session.rollback()
                # Gone, or overtaken by another request: the next pass reads the row anew
                if isinstance(e, RenewalError) and (
                        e.overtaken or not AutoRenewalService._row_exists(cert_id)):
                    logger.info(f"Auto-renewal skipped cert {cert_id}: {e.message}")
                    stats['skipped'] += 1
                    continue
                logger.warning(f"Auto-renewal of cert {cert_id} refused: {e}")
                AutoRenewalService._log_failure(cert_id, common_name, str(e))
                AutoRenewalService._count_failure(stats, cert_id, listed_serial, common_name, str(e))
                continue
            except Exception as e:
                db.session.rollback()
                logger.error(f"Auto-renewal policy evaluation failed for cert {cert_id}: {e}",
                             exc_info=True)
                AutoRenewalService._log_failure(cert_id, common_name, 'Policy evaluation failed')
                AutoRenewalService._count_failure(stats, cert_id, listed_serial, common_name,
                                                  'Policy evaluation failed')
                continue
            if held == 'declined':
                logger.info(f"Auto-renewal skipped cert {cert_id}: its renewal was rejected")
                stats['skipped'] += 1
                continue
            if held:
                stats['queued'] += 1
                if partner is not None:
                    done_with_pair[partner.id] = 'queued'
                continue

            partner_id = partner.id if partner is not None else None
            success, result = AutoRenewalService.renew_certificate(cert, regenerate_crl=False, known_serial=listed_serial)

            if success:
                stats['renewed'] += 1
                renewed_ids += [cert_id] + ([partner_id] if partner_id else [])
                if partner_id is not None:
                    done_with_pair[partner_id] = 'renewed'
            elif success is None:
                stats['skipped'] += 1
            else:
                AutoRenewalService._count_failure(stats, cert_id, listed_serial, common_name, result)

        # The renewal links a row to the CA that really signed it, and that record may have
        # been merged into another one since: the CRL to publish is the one the row names now
        from services.cert.renewal import current_issuer
        issuers = [current_issuer(row_id) for row_id in renewed_ids]
        AutoRenewalService._publish_crls(carefs={issuer[1] for issuer in issuers if issuer})
        logger.info(f"Auto-renewal complete: {stats['renewed']} renewed, {stats['failed']} failed")

        # Send notifications if configured
        if config.get('notify_on_renewal') and stats['renewed'] > 0:
            AutoRenewalService._send_renewal_notification(stats)

        auto_renewal_failures.prune({e['cert_id'] for e in stats['errors']})
        if config.get('notify_on_failure') and stats['errors']:
            # Once per failure, not per pass: the overview keeps it until the renewal
            errors = auto_renewal_failures.not_mailed(stats['errors'])
            if errors and AutoRenewalService._send_failure_notification({'failed': len(errors), 'errors': errors}):
                auto_renewal_failures.mailed(errors)

        return stats

    @staticmethod
    def _count_failure(stats, cert_id, serial, common_name, error):
        stats['failed'] += 1
        stats['errors'].append({'cert_id': cert_id, 'common_name': common_name, 'error': error})
        auto_renewal_failures.record(cert_id, serial, error)

    @staticmethod
    def _publish_crls(carefs) -> None:
        """Generate the CRL of each CA named in ``carefs`` that publishes a
        CDP; one failure does not stop the others."""
        from services.crl import CRLService
        for refid in sorted(carefs or ()):
            try:
                ca = CA.query.filter_by(refid=refid).first()
                if ca is None or not ca.cdp_enabled:
                    continue
                CRLService.generate_crl(ca.id, username=AUTO_RENEWAL_ACTOR)
            except Exception as e:
                db.session.rollback()
                logger.error(f"CRL of CA {refid} not published after auto-renewal: {e}", exc_info=True)

    @staticmethod
    def _send_renewal_notification(stats: dict):
        """Send notification about successful renewals"""
        recipients = SystemConfig.query.filter_by(key='auto_renewal_notify_emails').first()
        if not recipients:
            return

        emails = _json_list('auto_renewal_notify_emails', recipients.value)
        if emails is None:
            return

        text = f'{stats["renewed"]} certificates were automatically renewed.'
        AutoRenewalService._mail_each(emails, f'UCM: {stats["renewed"]} certificates auto-renewed', text, f'<p>{text}</p>')

    @staticmethod
    def _mail_each(emails, subject, text, html) -> bool:
        """One mail per address: one refused does not stop the others, and each not sent leaves a line in the log.
        True once anyone was served."""
        from services.email_service import EmailService
        served = False
        for email in emails:
            try:
                sent, message = EmailService.send_email(
                    recipients=[email], subject=subject, body_html=html, body_text=text, notification_type='auto_renewal')
            except Exception as e:
                sent, message = False, e
            served = served or bool(sent)
            if not sent:
                logger.error(f"Auto-renewal report not sent: {message}")
        return served

    @staticmethod
    def _send_failure_notification(stats: dict) -> bool:
        """Tell the failed renewals to the addresses of the settings, else to those of the expiry
        alerts; True once anyone was served."""
        from services.notification.recipients import alert_recipients
        stored = SystemConfig.query.filter_by(key='auto_renewal_notify_emails').first()
        emails = (_json_list('auto_renewal_notify_emails', stored.value) if stored else None) or alert_recipients(
            'auto_renewal')
        error_list = '\n'.join([
            f"- {e['common_name']} (ID: {e['cert_id']}): {e['error']}"
            for e in stats.get('errors', [])
        ])

        lead = 'The following certificate renewals failed:'
        after = ('UCM tries again on every pass and sends this message once per failure. '
                 'The Overview lists the certificates until they are renewed.')
        return AutoRenewalService._mail_each(
            emails, f'UCM: {stats["failed"]} certificate renewals FAILED', f'{lead}\n\n{error_list}\n\n{after}',
            f'<p>{lead}</p><pre>{html_escape(error_list)}</pre><p>{after}</p>')


# Scheduler task function
def run_auto_renewal_task():
    """Scheduled task for auto-renewal"""
    # Leader-only; each certificate is also claimed FOR UPDATE by renewal._reread (409 to a second renewer)
    return AutoRenewalService.run_auto_renewal()

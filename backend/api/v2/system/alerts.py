"""
System Alerts Operations
"""

from . import bp
from flask import request
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from utils.request_fields import BOOL, CHECKED, Body, accepts
from models import db
from services.audit_service import AuditService
from services.ca.expiry_alerts import alert_days as ca_alert_days
from services.notification_service import NotificationService
from services.notification.expiry_rule import recipients_refusal
import logging
import json as _json

logger = logging.getLogger(__name__)


_MAX_ALERT_DAYS = 3650  # mirrors NotificationConfig.MAX_ALERT_DAYS


def _alert_payload(config):
    from models.email_notification import NotificationConfig, SMTPConfig
    smtp = SMTPConfig.query.first()
    return {
        'enabled': bool(config.enabled) if config else False,
        'alert_days': config.get_alert_days() if config else list(NotificationConfig.DEFAULT_ALERT_DAYS),
        # Thresholds of the CAs, sent to the same recipients; [] when they are off
        'ca_alert_days': ca_alert_days(),
        'include_revoked': bool(config.include_revoked) if config else False,
        'exclude_acme': bool(config.exclude_acme) if config else False,
        'recipients': _json.loads(config.recipients) if config and config.recipients else [],
        # Alerts leave only through a mail server ready to send
        'delivery': smtp.delivery_state if smtp else 'not_configured',
    }


def _validate_alert_days(days, field='alert_days', empty=False):
    """Return a cleaned threshold list or raise ValueError (#323)."""
    if not isinstance(days, list) or not (days or empty):
        raise ValueError(f"{field} must be a {'' if empty else 'non-empty '}list of day counts")
    cleaned = []
    for d in days:
        if isinstance(d, bool) or not isinstance(d, int):
            raise ValueError(f'{field} entries must be integers')
        if d < 1 or d > _MAX_ALERT_DAYS:
            raise ValueError(f'{field} entries must be between 1 and {_MAX_ALERT_DAYS}')
        cleaned.append(d)
    return sorted(set(cleaned), reverse=True)


@bp.route('/api/v2/system/alerts/expiry', methods=['GET'])
@require_auth(['read:settings'])
def get_expiry_alert_settings():
    """Get certificate expiry alert settings from database"""
    try:
        from models.email_notification import NotificationConfig
        config = NotificationConfig.query.filter_by(type='cert_expiring').first()
        return success_response(data=_alert_payload(config))
    except Exception as e:
        logger.error(f"Failed to get expiry alert settings: {e}")
        return error_response("Failed to get settings", 500)


@bp.route('/api/v2/system/alerts/expiry', methods=['PUT'])
@require_auth(['admin:system'])
@accepts(Body({'enabled': BOOL, 'include_revoked': BOOL, 'exclude_acme': BOOL, 'alert_days': CHECKED,
               'ca_alert_days': CHECKED, 'recipients': CHECKED}, read_only=('delivery',)))
def update_expiry_alert_settings():
    """Update certificate expiry alert settings in database.

    Every selected threshold is stored (#323); the scheduled check reads the
    same row, so the selection, the recipients and the toggle are what the
    job actually uses (#324).
    """
    try:
        from models.email_notification import NotificationConfig
        data = request.get_json() or {}

        alert_days = ca_days = None
        try:
            if 'alert_days' in data:
                alert_days = _validate_alert_days(data['alert_days'])
            if 'ca_alert_days' in data:
                ca_days = _validate_alert_days(data['ca_alert_days'], 'ca_alert_days', empty=True)
        except ValueError as exc:
            return error_response(str(exc), 400)
        if 'recipients' in data:
            raw = data['recipients']
            if not isinstance(raw, list) or any(not isinstance(r, str) for r in raw):
                return error_response('recipients must be a list of e-mail addresses', 400)
            recipients = [r.strip() for r in raw if r.strip()]
        else:
            recipients = None

        config = NotificationConfig.query.filter_by(type='cert_expiring').first()
        refusal = recipients_refusal(
            bool(config.enabled) if config else False, config.recipients if config else '[]',
            data.get('enabled'), recipients)
        if refusal:
            return error_response(refusal[0], 400, details=refusal[1])
        if not config:
            # A missing row reads as off: the row created here starts off, not at the model default
            config = NotificationConfig(type='cert_expiring', enabled=False)
            db.session.add(config)

        if 'enabled' in data:
            config.enabled = data['enabled']
        if alert_days is not None:
            config.set_alert_days(alert_days)
        if 'include_revoked' in data:
            config.include_revoked = data['include_revoked']
        if 'exclude_acme' in data:
            config.exclude_acme = data['exclude_acme']
        if recipients is not None:
            config.recipients = _json.dumps(recipients)
        if ca_days is not None:
            row = NotificationConfig.query.filter_by(type='ca_expiring').first()
            if row is None:
                row = NotificationConfig(type='ca_expiring', recipients='[]')
                db.session.add(row)
            row.enabled = bool(ca_days)
            if ca_days:
                row.set_alert_days(ca_days)

        ok, err = safe_commit(logger, "Failed to update expiry alert settings")
        if not ok:
            return err

        return success_response(message="Expiry alert settings updated", data=_alert_payload(config))
    except Exception as e:
        logger.error(f"Failed to update expiry alert settings: {e}")
        return error_response("Failed to update settings", 500)


@bp.route('/api/v2/system/alerts/expiry/check', methods=['POST'])
@require_auth(['admin:system'])
def trigger_expiry_check():
    """Manually trigger expiry check using NotificationService"""
    try:
        result = NotificationService.run_scheduled_checks()
        if result.get('status') == 'skipped':
            return success_response(message="Check not run: another node is running it", data=result)
        total_sent = sum(v.get('notified', 0) for v in result.values() if isinstance(v, dict))
        if (result.get('cert_expiring') or {}).get('skipped') == 'no_recipients' and not total_sent:
            return success_response(message="No e-mail sent: expiry alerts have no recipient",
                                    data=result)
        message = f"Check complete: {total_sent} alerts sent"
        if result.get('undelivered'):
            message += '; not delivered to ' + ', '.join(
                f"{u['recipient']} ({u['error']})" for u in result['undelivered'])
        return success_response(message=message, data=result)
    except Exception as e:
        logger.error(f"Expiry check failed: {e}")
        return error_response("Expiry check failed", 500)

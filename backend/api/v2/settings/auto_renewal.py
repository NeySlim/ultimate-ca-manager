"""
Settings - Generic certificate auto-renewal configuration.

Exposes the existing AutoRenewalService config (system_config keys
`auto_renewal_enabled`, `auto_renewal_days`, `auto_renewal_sources`,
`auto_renewal_notify_emails`, `auto_renewal_notify_on_renewal`,
`auto_renewal_notify_on_failure`) over the REST API so the Settings UI
can manage it without touching the database directly.
"""

from flask import request
from auth.unified import require_auth
from utils.json_body import optional_json_object
from utils.response import success_response, error_response
from models import db, SystemConfig
from utils.db_transaction import safe_commit
from services.audit_service import AuditService
from services.auto_renewal_service import MIN_RENEWABLE_LIFETIME, AutoRenewalService
from services.cert import versions
from services.settings_registry import SETTINGS, bool_permissive
from utils.request_fields import BOOL, CHECKED, TEXTS, Body, accepts, whole_number
import json
import logging

from . import bp, get_config, set_config

logger = logging.getLogger(__name__)

# 'approval' is the source of a certificate an approval issued (#510); never selected by default
ALLOWED_SOURCES = {'scep', 'acme', 'est', 'manual', 'webui', 'api', 'approval'}


def _bool(raw, default):
    return default if raw is None else bool_permissive(raw, False)


def _load():
    """Return current config in API shape (also fills defaults)."""
    cfg = AutoRenewalService.get_renewal_config()

    notify_on_renewal_raw = get_config('auto_renewal_notify_on_renewal', None)
    notify_on_failure_raw = get_config('auto_renewal_notify_on_failure', None)
    emails_raw = get_config('auto_renewal_notify_emails', '[]')

    try:
        emails = json.loads(emails_raw) if emails_raw else []
        if not isinstance(emails, list):
            emails = []
    except (TypeError, ValueError):
        emails = []

    return {
        'enabled': bool(cfg.get('enabled', False)),
        'days_before_expiry': int(cfg.get('days_before_expiry', 30)),
        'renewal_sources': list(cfg.get('renewal_sources', ['manual', 'scep', 'acme', 'est'])),
        'notify_on_renewal': _bool(notify_on_renewal_raw, True),
        'notify_on_failure': _bool(notify_on_failure_raw, True),
        'notify_emails': [str(e).strip() for e in emails if str(e).strip()],
        # Shorter certificates renew through their protocol, never by the 12-hour pass (#477)
        'min_lifetime_seconds': int(MIN_RENEWABLE_LIFETIME.total_seconds()),
        # What every renewal that names no choice does with the certificate it replaces
        **versions.default_choice().as_data(),
    }


@bp.route('/api/v2/settings/auto-renewal', methods=['GET'])
@require_auth(['read:settings'])
def get_auto_renewal_settings():
    """Return current generic auto-renewal configuration."""
    return success_response(data=_load())


@bp.route('/api/v2/settings/auto-renewal', methods=['PATCH'])
@require_auth(['write:settings'])
@accepts(Body({
    'enabled': BOOL, 'days_before_expiry': SETTINGS['auto_renewal_days'].written_as(), 'renewal_sources': TEXTS,
    'notify_on_renewal': BOOL, 'notify_on_failure': BOOL, 'notify_emails': TEXTS,
    'old_certificate': CHECKED, 'old_certificate_days': CHECKED,
}, read_only=('min_lifetime_seconds',)))
def update_auto_renewal_settings():
    """Update generic auto-renewal configuration."""
    data, refused = optional_json_object()
    if refused:
        return refused

    # Validate
    if 'days_before_expiry' in data:
        data['days_before_expiry'] = whole_number(data['days_before_expiry'])

    if 'renewal_sources' in data:
        sources = list(dict.fromkeys(s.strip().lower() for s in data['renewal_sources'] if s.strip()))
        unknown = [s for s in sources if s not in ALLOWED_SOURCES]
        if unknown:
            # Dropped without a word, its certificates would not be renewed
            return error_response(
                f"renewal_sources: unknown source {unknown[0][:40]} (one of: {', '.join(sorted(ALLOWED_SOURCES))})", 400,
                details={'reason': 'invalid_value', 'field': 'renewal_sources'})
        data['renewal_sources'] = sources

    try:
        # The number of days alone changes that of the choice already saved
        old_certificate = versions.parse_choice(
            data if data.get('old_certificate') or data.get('old_certificate_days') in (None, '')
            else {**versions.default_choice().as_data(), 'old_certificate_days': data['old_certificate_days']})
    except ValueError as e:
        return error_response(str(e), 400)

    if 'notify_emails' in data:
        cleaned = []
        for e in data['notify_emails']:
            e = e.strip()
            if not e:
                continue
            if '@' not in e or len(e) > 320:
                return error_response(f'Invalid email: {e}', 400)
            cleaned.append(e)
        data['notify_emails'] = cleaned

    # Persist
    if old_certificate is not None:
        set_config(versions.DEFAULT_KEY, old_certificate.policy)
        if old_certificate.days is not None:
            set_config(versions.DEFAULT_DAYS_KEY, str(old_certificate.days))
    if 'enabled' in data:
        set_config('auto_renewal_enabled', 'true' if data['enabled'] else 'false')
    if 'days_before_expiry' in data:
        set_config('auto_renewal_days', str(data['days_before_expiry']))
    if 'renewal_sources' in data:
        set_config('auto_renewal_sources', json.dumps(data['renewal_sources']))
    if 'notify_on_renewal' in data:
        set_config(
            'auto_renewal_notify_on_renewal',
            'true' if data['notify_on_renewal'] else 'false',
        )
    if 'notify_on_failure' in data:
        set_config(
            'auto_renewal_notify_on_failure',
            'true' if data['notify_on_failure'] else 'false',
        )
    if 'notify_emails' in data:
        set_config('auto_renewal_notify_emails', json.dumps(data['notify_emails']))

    ok, err = safe_commit(logger, "Failed to update auto-renewal settings")
    if not ok:
        return err

    AuditService.log_action(
        action='settings_update',
        resource_type='settings',
        resource_name='Auto-Renewal Settings',
        details='Updated certificate auto-renewal configuration',
        success=True,
    )

    return success_response(data=_load(), message='Auto-renewal settings updated')


@bp.route('/api/v2/settings/auto-renewal/run', methods=['POST'])
@require_auth(['admin:settings'])
def run_auto_renewal_now():
    """
    Trigger an immediate auto-renewal pass (manual run).

    Returns the same stats dict produced by the scheduled task:
        {renewed, failed, skipped, errors[],
         waiting{not_yet_due, no_private_key, source_excluded, too_short}}
    """
    try:
        stats = AutoRenewalService.run_auto_renewal()
    except Exception as e:
        logger.error(f"Manual auto-renewal run failed: {e}")
        return error_response('Auto-renewal run failed', 500)

    AuditService.log_action(
        action='auto_renewal_manual_run',
        resource_type='settings',
        resource_name='Auto-Renewal',
        details=f'Manual run: {stats.get("renewed", 0)} renewed, '
                f'{stats.get("failed", 0)} failed, {stats.get("skipped", 0)} skipped',
        success=True,
    )

    return success_response(data=stats, message='Auto-renewal run completed')

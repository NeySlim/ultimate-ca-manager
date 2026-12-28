"""
System Audit Operations
"""

from . import bp
from flask import request, current_app
from auth.unified import require_auth
from utils.response import success_response, error_response, test_passed_response, test_verdict_response
from utils.db_transaction import safe_commit
from utils.port_number import port_number
from utils.request_fields import BOOL, CHECKED, Body, accepts
from models import db
from services.audit_service import AuditService
from services.retention_service import (
    RetentionPolicy, RetentionSettingError, cleanup_audit_logs as do_cleanup)
from services.settings_registry import SETTINGS
from services.syslog_service import syslog_forwarder
from services.audit.staging import forward_to_syslog, syslog_copy
from api.v2.settings import set_config
import logging

logger = logging.getLogger(__name__)


@bp.route('/api/v2/system/audit/retention', methods=['GET'])
@require_auth(['read:settings'])
def get_audit_retention():
    """Get audit log retention settings and stats"""
    try:
        return success_response(data=RetentionPolicy.get_stats())
    except Exception as e:
        logger.error(f"Failed to get retention settings: {e}")
        return error_response("Failed to get retention settings", 500)


@bp.route('/api/v2/system/audit/retention', methods=['PUT'])
@require_auth(['admin:system'])
@accepts(Body({
    'retention_days': SETTINGS['audit_retention_days'].written_as(), 'auto_cleanup': BOOL,
    'archive_before_delete': BOOL,
}, read_only=('total_logs', 'logs_to_delete', 'oldest_log', 'newest_log', 'last_cleanup', 'total_deleted',
              'total_deleted_lifetime', 'cutoff_date')))
def update_audit_retention():
    """Update audit log retention settings"""
    try:
        data = request.get_json() or {}
        settings = RetentionPolicy.update_settings(
            **{k: data[k] for k in ('retention_days', 'auto_cleanup', 'archive_before_delete') if k in data})
        return success_response(
            message="Retention settings updated",
            data=settings
        )
    except RetentionSettingError as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f"Failed to update retention settings: {e}")
        return error_response("Failed to update settings", 500)


@bp.route('/api/v2/system/audit/cleanup', methods=['POST'])
@require_auth(['admin:system'])
@accepts(Body({'retention_days': CHECKED}))
def cleanup_audit_logs():
    """Manually trigger audit log cleanup"""
    try:
        data = request.get_json() or {}
        result = do_cleanup(retention_days=data.get('retention_days'))
        return success_response(
            message=result.get('message', 'Cleanup complete'),
            data=result
        )
    except RetentionSettingError as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f"Cleanup failed: {e}")
        return error_response("Cleanup failed", 500)


# ============ Syslog Forwarding ============

@bp.route('/api/v2/system/audit/syslog', methods=['GET'])
@require_auth(['read:settings'])
def get_syslog_config():
    """Get remote syslog configuration"""
    try:
        return success_response(data=syslog_forwarder.config)
    except Exception as e:
        logger.error(f"Failed to get syslog config: {e}")
        return error_response("Failed to get syslog config", 500)


def _syslog_types_refusal(data):
    """Why a value given cannot be one of the forwarding, or None: a null never turns a check off nor moves the transport."""
    if not isinstance(data, dict):
        return 'Expected a JSON object'
    for flag in ('enabled', 'tls', 'tls_verify'):
        if flag in data and not isinstance(data[flag], bool):
            return f'{flag} must be a boolean'
    if 'port' in data and port_number(data['port']) is None:
        return 'Port must be a number between 1 and 65535'
    if not isinstance(data.get('protocol', ''), str):
        return "Protocol must be 'udp' or 'tcp'"
    if not isinstance(data.get('framing', ''), str):
        return "Framing must be 'octet' or 'line'"
    # These two alone take null: no host, every category
    host, categories = data.get('host'), data.get('categories')
    if host is not None and not isinstance(host, str):
        return 'Host must be a string'
    if categories is not None and not (isinstance(categories, list) and all(isinstance(c, str) for c in categories)):
        return 'Categories must be a list of names'
    return None


@bp.route('/api/v2/system/audit/syslog', methods=['PUT'])
@require_auth(['admin:system'])
@accepts(Body({key: CHECKED for key in (
    'enabled', 'host', 'port', 'protocol', 'tls', 'tls_verify', 'framing', 'categories')}))
def update_syslog_config():
    """Update remote syslog configuration: a key left out keeps its stored value"""
    try:
        # Silent: a body that is not JSON is no data, not a failure of the server
        data = request.get_json(silent=True)
        if not data:
            return error_response("No data provided", 400)
        refusal = _syslog_types_refusal(data)
        if refusal:
            return error_response(refusal, 400)

        # The stored values, not this process's forwarder, which may be late on another's save
        syslog_forwarder.load_from_db()
        stored = syslog_forwarder.config
        # It would forward nothing and look like a category; one already stored may be sent back
        known = [*syslog_forwarder.ALL_CATEGORIES, *stored['categories']]
        unknown = [c for c in data.get('categories') or [] if c not in known]
        if unknown:
            return error_response(
                f"Unknown category: {unknown[0][:40]} (one of: {', '.join(syslog_forwarder.ALL_CATEGORIES)})", 400,
                details={'reason': 'invalid_value', 'field': 'categories'})
        transport = (stored['protocol'], stored['tls'])
        framing_given = 'framing' in data
        data = {**stored, **data}

        # Validate the merged whole
        host = (data['host'] or '').strip()
        port = port_number(data['port'])
        protocol = data['protocol'].lower()
        enabled, tls, tls_verify = data['enabled'], data['tls'], data['tls_verify']
        # Another transport takes its own framing (RFC 5425 §4.3 over TLS) unless the request says it
        if framing_given or (protocol, tls) == transport:
            framing = data['framing'].lower()
        else:
            framing = 'octet' if protocol == 'tcp' and tls else 'line'
        # No box checked forwards everything: save and show it as every box
        categories = data['categories'] or list(syslog_forwarder.ALL_CATEGORIES)

        if protocol not in ('udp', 'tcp'):
            return error_response("Protocol must be 'udp' or 'tcp'", 400)
        if port is None:
            return error_response("Port must be between 1 and 65535", 400)
        if framing not in ('octet', 'line'):
            return error_response("Framing must be 'octet' or 'line'", 400)
        if enabled and not host:
            return error_response("Host is required when syslog is enabled", 400)

        # Save to database
        set_config('syslog_enabled', str(enabled).lower())
        set_config('syslog_host', host)
        set_config('syslog_port', str(port))
        set_config('syslog_protocol', protocol)
        set_config('syslog_tls', str(tls).lower())
        set_config('syslog_tls_verify', str(tls_verify).lower())
        set_config('syslog_framing', framing)
        set_config('syslog_categories', ','.join(categories))
        from services.cluster_commands import RELOAD_SYSLOG, emit
        emit(RELOAD_SYSLOG)  # same transaction: the other nodes reload only a committed config
        ok, err = safe_commit(logger, "Failed to update syslog config")
        if not ok:
            return err

        # Logged as settings (never filtered) and before reconfiguring, so the
        # collector that is being narrowed or turned off still hears of it
        old = syslog_forwarder.config
        syslog_forwarder.postpone_reload()
        entry = AuditService.log_action(
            action='syslog_config_updated',
            resource_type='settings',
            resource_name='syslog',
            details=(f"Syslog {'enabled' if enabled else 'disabled'}: "
                     f"{protocol.upper()}://{host}:{port}, categories {','.join(categories)} "
                     f"(was {'enabled' if old['enabled'] else 'disabled'}: "
                     f"{old['protocol'].upper()}://{old['host']}:{old['port']}, "
                     f"categories {','.join(old['categories'])})"),
        )

        syslog_forwarder.load_from_db()
        # A collector that was not the one being told also receives its own setup
        new = syslog_forwarder.config
        if entry is not None and enabled and any(
                old[k] != new[k] for k in ('enabled', 'host', 'port', 'protocol', 'tls')):
            forward_to_syslog(syslog_copy(entry))

        return success_response(
            message='Syslog configuration updated',
            data=syslog_forwarder.config
        )
    except Exception as e:
        logger.error(f"Failed to update syslog config: {e}")
        return error_response("Failed to update syslog config", 500)


@bp.route('/api/v2/system/audit/syslog/test', methods=['POST'])
@require_auth(['admin:system'])
def test_syslog():
    """Send a test message to the configured syslog server"""
    try:
        result = syslog_forwarder.test_connection()
        if result['success']:
            return test_passed_response(result['message'])
        return test_verdict_response(result['error'], reason=result.get('reason', 'failed'))
    except Exception as e:
        logger.error(f"Syslog test failed: {e}")
        return error_response("Syslog test failed", 500)

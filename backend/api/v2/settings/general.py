"""
Settings - General settings + Certificate Transparency routes
"""

from flask import g, request
from auth.unified import has_permission, require_auth
from services.settings_registry import DATE_FORMATS, SETTINGS, THEME_FAMILIES, THEME_MODES, Number, effective, stored_id
from utils.response import success_response, error_response
from models import db, Certificate
from services.audit_service import AuditService
from services.retention_service import RetentionPolicy
from api.v2.key_recovery import (
    APPROVAL_HOURS_KEY, _dual_control_enabled, _dual_control_env, approval_hours,
)
import json
import logging
import os
import re
from functools import lru_cache

from . import bp, get_config, set_config
from services.backup.settings_contract import (
    BACKUP_KDFS,
    BackupSettingError,
    schedule_password_refusal,
    validate_backup_kdf,
    validate_backup_password,
    validate_frequency,
    valid_frequencies,
)
from security.password_policy import load_policy_from_config
from utils.hsts import hsts_env_locked
from utils import admin_allowlist
import compliance_profiles
from utils.public_endpoints import validate_admin_base_url, validate_protocol_base_url
from utils.request_fields import (
    BOOL, CHECKED, LIST, Body, Field, accepts, nullable, text, whole_number)
from utils.row_id import row_id
from utils.ssrf_protection import validate_url_not_cloud_metadata

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _timezones():
    from zoneinfo import available_timezones
    return frozenset(available_timezones())


def _is_timezone(value):
    """An IANA name, or the one already stored. A host without a time zone database knows none:
    the shape of the name decides there."""
    if not isinstance(value, str) or len(value) > 64:
        return False
    if value in _timezones() or value == get_config('timezone', 'UTC'):
        return True
    return not _timezones() and re.fullmatch(r'[A-Z][A-Za-z0-9_+-]*(/[A-Z][A-Za-z0-9_+-]*){0,2}', value) is not None


# What the PATCH takes; the numbers and their bounds come from the settings registry
_GENERAL_BODY = Body({
    'system_name': nullable(text(255)),
    'timezone': Field('an IANA time zone such as Europe/Paris', _is_timezone),
    'date_format': CHECKED,
    'show_time': BOOL,
    'instance_theme_family': CHECKED,
    'instance_theme_mode': CHECKED,
    'base_url': nullable(text()),
    'protocol_base_url': nullable(text()),
    'http_protocol_port': CHECKED,
    'acme_public_vhost': CHECKED,
    'acme_public_port': SETTINGS['acme_public_port'].written_as(),
    'acme_public_tls_cert_id': CHECKED,
    'admin_allowed_networks': CHECKED,
    **{key: SETTINGS[key].written_as() for key in (
        'session_timeout', 'session_max_lifetime', 'max_login_attempts', 'lockout_duration',
        'min_password_length', 'max_password_length', 'hsts_max_age', APPROVAL_HOURS_KEY,
        'ocsp_response_validity_hours', 'ocsp_responder_renew_days',
        'backup_retention_days', 'backup_max_total_mb', 'audit_retention_days')},
    **{key: BOOL for key in (
        'password_require_uppercase', 'password_require_lowercase', 'password_require_numbers',
        'password_require_special', 'enforce_2fa', 'hsts_enabled', 'hsts_include_subdomains',
        'key_recovery_dual_control', 'ocsp_responder_auto_renew', 'crl_auto_delete_expired_revoked',
        'crl_auto_purge_stale_serials', 'auto_backup_enabled')},
    'metrics_token': nullable(text(secret=True)),
    'backup_frequency': CHECKED,
    'backup_kdf': CHECKED,
    'backup_password': nullable(text(secret=True)),
    'compliance_profile_default': CHECKED,
    # Of the request, not stored
    'clear_backup_password': BOOL,
    'force': BOOL,
}, read_only=(
    'backup_password_set', 'metrics_enabled', 'env_locked', 'hsts_env_locked',
    'key_recovery_dual_control_locked', 'admin_allowed_networks_env_locked',
    'admin_allowlist_disabled', 'admin_client_ip'))


# Writable with admin:settings only; write:settings alone has them dropped.
_ADMIN_ONLY_SETTINGS = frozenset([
    # Sign-in and session policy
    'enforce_2fa',
    'session_timeout',
    'session_max_lifetime',
    'max_login_attempts',
    'lockout_duration',
    'metrics_token',
    'key_recovery_dual_control',
    'key_recovery_approval_hours',
    'min_password_length',
    'max_password_length',
    'password_require_uppercase',
    'password_require_lowercase',
    'password_require_numbers',
    'password_require_special',
    'hsts_enabled',
    'hsts_include_subdomains',
    'hsts_max_age',
    # Public addresses the service advertises and redirects to
    'base_url',
    'protocol_base_url',
    'acme_public_vhost',
    'acme_public_port',
    'acme_public_tls_cert_id',
    # The whole backup schedule is admin-only, not just its password: an
    # operator who can shorten retention can have the daily task delete the
    # archives, which the dedicated admin:system route never allowed.
    'auto_backup_enabled',
    'backup_frequency',
    'backup_retention_days',
    'backup_max_total_mb',
    'backup_password',
    'backup_kdf',
    'clear_backup_password',
    'ocsp_responder_auto_renew',
    'ocsp_responder_renew_days',
    # CRL housekeeping deletes certificates and revoked serials
    'crl_auto_delete_expired_revoked',
    'crl_auto_purge_stale_serials',
    # Shortening it has the daily task delete audit history.
    'audit_retention_days',
    # Who may reach the admin UI at all (#402)
    'admin_allowed_networks',
    # Profile new CAs receive when the request names none
    'compliance_profile_default',
])


@bp.route('/api/v2/settings/general', methods=['GET'])
@require_auth(['read:settings'])
def get_general_settings():
    """Get general settings from database"""
    from utils.config_snapshot import config_snapshot
    with config_snapshot(_GENERAL_READ_KEYS):
        return _general_settings_response()


# Every SystemConfig key the screen reads, loaded together in one query
_GENERAL_READ_KEYS = (
    'system_name', 'timezone', 'auto_backup_enabled', 'backup_frequency', 'backup_retention_days',
    'backup_max_total_mb', 'backup_kdf', RetentionPolicy.CONFIG_KEY, 'backup_password', 'metrics_token',
    'session_timeout', 'session_max_lifetime', 'max_login_attempts', 'lockout_duration',
    'protocol_base_url', 'http_protocol_port', 'base_url', 'acme_public_vhost', 'acme_public_port',
    'acme_public_tls_cert_id', 'date_format', 'show_time', 'min_password_length', 'max_password_length',
    'password_require_uppercase', 'password_require_lowercase', 'password_require_numbers',
    'password_require_special', 'enforce_2fa', 'hsts_enabled', 'hsts_include_subdomains', 'hsts_max_age',
    'key_recovery_dual_control', 'key_recovery_approval_hours',
    'ocsp_response_validity_hours', 'ocsp_responder_auto_renew',
    'ocsp_responder_renew_days', 'crl_auto_delete_expired_revoked', 'crl_auto_purge_stale_serials',
    compliance_profiles.DEFAULT_SETTING, 'instance_theme_family', 'instance_theme_mode',
)


def _general_settings_response():
    from protocol_http_server import get_http_protocol_port
    from utils.public_endpoints import env_locked_fields
    env_locked = env_locked_fields()
    frequency, kdf = get_config('backup_frequency', 'daily'), get_config('backup_kdf', '')
    policy = load_policy_from_config()
    return success_response(data={
        'system_name': get_config('system_name', ''),
        'timezone': get_config('timezone', 'UTC'),
        'auto_backup_enabled': get_config('auto_backup_enabled', 'false') == 'true',
        'backup_frequency': frequency if frequency in valid_frequencies() else 'daily',
        'backup_retention_days': effective('backup_retention_days'),
        'backup_max_total_mb': effective('backup_max_total_mb'),
        'backup_kdf': kdf if kdf in BACKUP_KDFS else 'auto',
        'audit_retention_days': RetentionPolicy.get_retention_days(),
        'backup_password': '',  # Never return password
        # Whether one is stored, so the screen can say so without the value
        'backup_password_set': bool(get_config('backup_password', '')),
        'metrics_token': '',  # Never return the token
        'metrics_enabled': bool(get_config('metrics_token', '')),
        'session_timeout': effective('session_timeout'),
        'session_max_lifetime': effective('session_max_lifetime'),
        'max_login_attempts': effective('max_login_attempts'),
        'lockout_duration': effective('lockout_duration'),
        'protocol_base_url': get_config('protocol_base_url', ''),
        # The port really bound: the environment, when it sets one, wins over the stored value
        'http_protocol_port': (get_http_protocol_port() if env_locked['http_protocol_port_env']
                               else effective('http_protocol_port')),
        'env_locked': env_locked,
        'base_url': get_config('base_url', ''),
        # ACME public endpoint (local server + proxy directory URLs behind reverse proxy)
        'acme_public_vhost': get_config('acme_public_vhost', ''),
        'acme_public_port': effective('acme_public_port'),
        'acme_public_tls_cert_id': stored_id(get_config('acme_public_tls_cert_id')),
        'date_format': effective('date_format'),
        'show_time': effective('show_time'),
        # Password policy
        'min_password_length': policy.min_length,
        'max_password_length': policy.max_length,
        'password_require_uppercase': policy.require_uppercase,
        'password_require_lowercase': policy.require_lowercase,
        'password_require_numbers': policy.require_digit,
        'password_require_special': policy.require_special,
        # Security toggles
        'enforce_2fa': get_config('enforce_2fa', 'false') == 'true',
        # HSTS (HTTP Strict-Transport-Security) — issue #154.
        # Defaults match the previous hardcoded header (on + includeSubDomains, 1y).
        # `_locked` lists the keys forced by env vars (read-only toggle in UI).
        'hsts_enabled': effective('hsts_enabled'),
        'hsts_include_subdomains': effective('hsts_include_subdomains'),
        'hsts_max_age': effective('hsts_max_age'),
        'hsts_env_locked': hsts_env_locked(),
        # Key recovery dual control (four-eyes). Reports the *effective* value
        # (env override > DB > default ON); `_locked` is true when an env var
        # forces it, in which case the Settings toggle is read-only.
        'key_recovery_dual_control': _dual_control_enabled(),
        'key_recovery_dual_control_locked': _dual_control_env() is not None,
        # How long a new approval stands (hours, 1..720)
        'key_recovery_approval_hours': approval_hours(),
        # OCSP responder: signed response validity window (hours, 1..168)
        'ocsp_response_validity_hours': effective('ocsp_response_validity_hours'),
        # Delegated OCSP responder certificates: daily renewal before expiry
        'ocsp_responder_auto_renew': get_config('ocsp_responder_auto_renew', 'true') == 'true',
        'ocsp_responder_renew_days': effective('ocsp_responder_renew_days'),
        # CRL housekeeping, read exactly as CRL generation reads it
        'crl_auto_delete_expired_revoked': effective('crl_auto_delete_expired_revoked'),
        'crl_auto_purge_stale_serials': effective('crl_auto_purge_stale_serials'),
        # Admin source-address allowlist (#402); the env var, when set, locks it.
        'admin_allowed_networks': admin_allowlist.configured_entries(),
        'admin_allowed_networks_env_locked': admin_allowlist.env_locked(),
        'admin_allowlist_disabled': admin_allowlist.disabled_by_env(),
        'admin_client_ip': request.remote_addr or '',
        'compliance_profile_default': compliance_profiles.default_profile() or '',
        # The theme of whoever chose none, sign-in page included (#485)
        'instance_theme_family': effective('instance_theme_family'),
        'instance_theme_mode': effective('instance_theme_mode'),
    })


def _base_url_refusal(data):
    """403 when an API key moves base_url, whatever its scopes: it builds every
    password-reset link. A key may send back the value it read."""
    if 'base_url' not in data or getattr(g, 'auth_method', None) == 'session':
        return None
    raw = data['base_url']
    normalized, err = validate_admin_base_url(raw) if isinstance(raw, str) or raw is None else (None, 'x')
    if not err and (normalized or '') == (get_config('base_url', '') or ''):
        return None
    return error_response('These settings can only be changed in a signed-in session: base_url', 403)


@bp.route('/api/v2/settings/general', methods=['PATCH'])
@require_auth(['write:settings'])
def update_general_settings():
    """Update general settings in database"""
    data = request.json or {}
    if not isinstance(data, dict):
        return error_response('Request body must be a JSON object', 400)
    port_restart = False
    port_pinned_message = None
    ignored_keys = []
    refused = _base_url_refusal(data)
    if refused:
        return refused

    # Reserved keys are dropped before any validation; a body holding nothing
    # else is refused, so a mixed card still saves its other fields.
    if not has_permission('admin:settings', getattr(g, 'permissions', None) or []):
        reserved = sorted(_ADMIN_ONLY_SETTINGS.intersection(data))
        if reserved and len(reserved) == len(data):
            return error_response(
                'These settings require the admin:settings permission: '
                + ', '.join(reserved), 403)
        if reserved:
            logger.info('Ignored admin-only settings without admin:settings: %s',
                        ', '.join(reserved))
            ignored_keys = reserved
            data = {k: v for k, v in data.items() if k not in _ADMIN_ONLY_SETTINGS}

    # The whole body is judged here, before anything is written
    refused = _GENERAL_BODY.refuse(data)
    if refused:
        return refused
    for key in data:
        if isinstance(SETTINGS.get(key), Number) and _GENERAL_BODY.fields.get(key) is not CHECKED:
            data[key] = whole_number(data[key])

    # List of allowed settings
    allowed_keys = [
        'system_name', 'timezone', 'auto_backup_enabled', 'backup_frequency',
        'backup_retention_days', 'backup_max_total_mb', 'backup_password', 'backup_kdf',
        'session_timeout',
        'session_max_lifetime', 'max_login_attempts', 'lockout_duration',
        'protocol_base_url', 'http_protocol_port', 'base_url', 'date_format', 'show_time',
        'acme_public_vhost', 'acme_public_port', 'acme_public_tls_cert_id',
        # Password policy
        'min_password_length', 'max_password_length',
        'password_require_uppercase', 'password_require_lowercase',
        'password_require_numbers', 'password_require_special',
        # Security toggles
        'enforce_2fa',
        # HSTS (operator-configurable, issue #154)
        'hsts_enabled',
        'hsts_include_subdomains',
        'hsts_max_age',
        # Key recovery four-eyes control (env var, when set, overrides this)
        'key_recovery_dual_control',
        # How long a key recovery approval stands (#520)
        'key_recovery_approval_hours',
        # Prometheus metrics bearer token (empty = disabled)
        'metrics_token',
        # OCSP responder response validity window
        'ocsp_response_validity_hours',
        'ocsp_responder_auto_renew',
        'ocsp_responder_renew_days',
        # CRL housekeeping flags, stored 'true' or 'false'
        'crl_auto_delete_expired_revoked',
        'crl_auto_purge_stale_serials',
        # Audit log retention in days, 0 keeps every log
        'audit_retention_days',
        'compliance_profile_default',
        # The instance's default theme (#485)
        'instance_theme_family', 'instance_theme_mode',
    ]

    if 'ocsp_response_validity_hours' in data:
        # BR 4.9.9: 8 hours at least while a CA is in CA/Browser Forum mode (#483)
        from services.cabf import CabfRefused, revocation as cabf_revocation
        refused = cabf_revocation.ocsp_validity_violations(data['ocsp_response_validity_hours'])
        if refused and cabf_revocation.any_ca_in_mode():
            raise CabfRefused(refused)

    if 'base_url' in data:
        normalized, err = validate_admin_base_url(data.get('base_url') or '')
        if err:
            return error_response(err, 400)
        # Reachability guard (#303): a wrong base_url redirects the whole
        # admin UI (IP access included) to a dead hostname. Refuse unless the
        # operator explicitly overrides with {"force": true} (e.g. DNS not
        # published yet). UCM_DISABLE_CANONICAL_REDIRECT=1 is the recovery
        # escape hatch for an already locked-out instance.
        if normalized and not data.get('force'):
            from utils.public_endpoints import probe_admin_base_url
            probe_err = probe_admin_base_url(normalized)
            if probe_err:
                return error_response(
                    f'base_url looks unreachable from this server: {probe_err}. UCM checks '
                    'the name from where it runs, inside the container under Docker: make '
                    'it resolve and answer there (DNS, a hosts entry, or a network alias '
                    'on the reverse proxy container), or send the change through the API '
                    'with "force": true to apply it anyway. If the UI ever becomes '
                    'unreachable because of this setting, start the service with '
                    'UCM_DISABLE_CANONICAL_REDIRECT=1.', 400)
        data.pop('force', None)
        data['base_url'] = normalized or ''

    if 'protocol_base_url' in data:
        normalized, err = validate_protocol_base_url(data.get('protocol_base_url') or '')
        if err:
            return error_response(err, 400)
        data['protocol_base_url'] = normalized or ''

    # Validate http_protocol_port if provided
    if 'http_protocol_port' in data:
        port = whole_number(data['http_protocol_port'])
        if port is None:
            return error_response('http_protocol_port must be a port number', 400)
        pinned = os.getenv('HTTP_PROTOCOL_PORT')
        from protocol_http_server import get_http_protocol_port
        if pinned is not None and port == get_http_protocol_port():
            data.pop('http_protocol_port')  # the bound port GET showed: the stored one stays
        else:
            if port != 0 and (port < 1024 or port > 65535):
                return error_response('http_protocol_port must be 0 (disabled) or between 1024 and 65535', 400)
            from config.settings import Config
            if port == Config.HTTPS_PORT:
                return error_response('http_protocol_port cannot be the same as the HTTPS port', 400)
            data['http_protocol_port'] = str(port)
            # Bound when a worker starts: a new value needs a restart, unless the environment pins it
            stored_port = str(effective('http_protocol_port'))
            changed = data['http_protocol_port'] != stored_port
            port_restart = changed and pinned is None
            # The environment wins over the stored port: say so rather than report a save that never binds
            port_pinned_message = (
                f'HTTP_PROTOCOL_PORT={pinned} in the service environment sets this port: '
                'the saved value is not used until it is removed.'
                if changed and pinned is not None else None)

    if 'acme_public_vhost' in data:
        raw_vhost = data.get('acme_public_vhost')
        if raw_vhost is not None and not isinstance(raw_vhost, str):
            return error_response('acme_public_vhost must be a string', 400)
        host = (raw_vhost or '').strip().lower()
        if host:
            if host.startswith('*.'):
                return error_response(
                    'acme_public_vhost must be a concrete hostname (wildcard is TLS SAN only, not an advertised URL)',
                    400,
                )
            from utils.acme_public_url import is_valid_public_vhost
            if not is_valid_public_vhost(host):
                return error_response(
                    'acme_public_vhost must be a valid FQDN (no scheme, port, or path)',
                    400,
                )
            from utils.public_endpoints import validate_acme_public_vhost_host
            ssrf_err = validate_acme_public_vhost_host(host)
            if ssrf_err:
                return error_response(ssrf_err, 400)
        data['acme_public_vhost'] = host

    clear_tls_cert = False
    if 'acme_public_tls_cert_id' in data:
        cert_id_raw = data.get('acme_public_tls_cert_id')
        if cert_id_raw in (None, '', 0, '0'):
            data.pop('acme_public_tls_cert_id')
            clear_tls_cert = True
        else:
            cert_id = row_id(cert_id_raw)
            if cert_id is None:
                return error_response('acme_public_tls_cert_id must be an integer', 400)
            cert = db.session.get(Certificate, cert_id)
            if not cert:
                return error_response('ACME public TLS certificate not found', 404)
            if not cert.prv:
                return error_response('ACME public TLS certificate must include a private key', 400)
            from utils.kept_keys import refuse_kept_key
            kept = refuse_kept_key(cert)
            if kept:
                return kept
            data['acme_public_tls_cert_id'] = str(cert_id)

    # The backup schedule is validated by the same contract as PATCH
    # /api/v2/settings/backup/schedule. This route used to take any string as
    # a cadence and any value at all as a retention, and the scheduler
    # substituted a default when it read them back: a frequency nobody ran and
    # a retention nobody applied, both saved without a word.
    if 'backup_frequency' in data:
        try:
            data['backup_frequency'] = validate_frequency(data['backup_frequency'])
        except BackupSettingError as e:
            return error_response(str(e), 400)

    ceiling_change = None
    if 'backup_max_total_mb' in data:
        before = effective('backup_max_total_mb')
        if before != data['backup_max_total_mb']:
            ceiling_change = (before, data['backup_max_total_mb'])

    # The screen sends every setting back: an unchanged KDF must not block an
    # unrelated save once FIPS mode refuses it
    if 'backup_kdf' in data and data['backup_kdf'] != (get_config('backup_kdf', '') or 'auto'):
        try:
            data['backup_kdf'] = validate_backup_kdf(data['backup_kdf'])
        except BackupSettingError as e:
            return error_response(str(e), 400)

    if 'date_format' in data:
        if data['date_format'] not in DATE_FORMATS:
            return error_response(
                'date_format must be one of: ' + ', '.join(DATE_FORMATS), 400)

    # The interface knows these families and modes only: anything else is refused, not stored
    theme_change = None
    theme_keys = (('instance_theme_family', THEME_FAMILIES), ('instance_theme_mode', THEME_MODES))
    for key, known in theme_keys:
        if key in data and data[key] not in known:
            return error_response(f'{key} must be one of: ' + ', '.join(known), 400)
    if any(key in data for key, _ in theme_keys):
        before = tuple(effective(key) for key, _ in theme_keys)
        after = tuple(data.get(key, was) for (key, _), was in zip(theme_keys, before))
        if after != before:
            theme_change = (before, after)

    profile_change = None
    if 'compliance_profile_default' in data:
        profile, err = compliance_profiles.normalize(data['compliance_profile_default'])
        if err:
            return error_response(err.replace('complianceProfile', 'compliance_profile_default'), 400)
        before = compliance_profiles.default_profile()
        data['compliance_profile_default'] = profile or ''
        if profile != before:
            profile_change = (before, profile)

    # Saved only when it changed, and never to a list that would refuse the
    # caller's own address, unless the check is switched off for recovery.
    # The screen sends it back with every save.
    allowlist_change = None
    if 'admin_allowed_networks' in data:
        raw_networks = data.pop('admin_allowed_networks')
        if not admin_allowlist.env_locked():
            try:
                entries = admin_allowlist.parse_entries(raw_networks)
            except ValueError as e:
                return error_response(str(e), 400)
            current = admin_allowlist.split_entries(get_config(admin_allowlist.CONFIG_KEY, '') or '')
            if entries != current:
                client = request.remote_addr or ''
                if (entries and not admin_allowlist.disabled_by_env()
                        and not admin_allowlist.address_allowed_by(client, entries)):
                    return error_response(
                        f'The admin allowlist must include your own address ({client or "unknown"}), '
                        'otherwise this session would be locked out', 400)
                allowlist_change = (current, entries)

    # The password is never sent back, so a blank one keeps the stored value;
    # clearing it takes this explicit flag.
    clear_backup_password = data.pop('clear_backup_password', False)
    if clear_backup_password and data.get('backup_password'):
        return error_response(
            'Send either a new backup_password or clear_backup_password, '
            'not both', 400)
    # Scheduled backups on imply a stored password (or one in this request)
    was_on = get_config('auto_backup_enabled', 'false') == 'true'
    will_be_on = was_on
    if 'auto_backup_enabled' in data:
        will_be_on = data['auto_backup_enabled']
    refusal = schedule_password_refusal(
        was_on, will_be_on,
        bool(data.get('backup_password'))
        or (not clear_backup_password and bool(get_config('backup_password', ''))),
        clearing=clear_backup_password)
    if refusal:
        return error_response(refusal[0], 400, details=refusal[1])
    if data.get('backup_password'):
        # The rule the backup itself applies: a password refused at backup time would fail
        # every scheduled backup in silence
        try:
            validate_backup_password(data['backup_password'])
        except BackupSettingError as e:
            return error_response(str(e), 400)

    # Nothing is refused past this point: the writes
    if clear_tls_cert:
        # No dead empty-string row
        from models import SystemConfig
        SystemConfig.query.filter_by(key='acme_public_tls_cert_id').delete()
    if allowlist_change is not None:
        set_config(admin_allowlist.CONFIG_KEY, ','.join(allowlist_change[1]))
    if clear_backup_password:
        data.pop('backup_password', None)
        set_config('backup_password', '')

    for key in allowed_keys:
        if key in data:
            value = data[key]
            if key == 'backup_password' and not value:
                continue
            # Prometheus metrics token: the API never returns the current token,
            # so a blank value means "keep current" (avoids wiping it when other
            # general settings are saved). A sentinel disables it explicitly.
            if key == 'metrics_token':
                if not value:
                    continue
                if value == '__disable__':
                    value = ''
            # Convert booleans to string
            if isinstance(value, bool):
                value = 'true' if value else 'false'
            # Backup password is used for unattended scheduled backups, so it
            # must be stored — but encrypted at rest, never plaintext.
            if key == 'backup_password' and value:
                from utils.encryption import encrypt_if_needed
                value = encrypt_if_needed(value)
            set_config(key, value)

    if allowlist_change is not None:
        from services.cluster_commands import RELOAD_ADMIN_ALLOWLIST, emit
        emit(RELOAD_ADMIN_ALLOWLIST)  # committed with the list, or not at all
    from utils.ha import ha_enabled
    rolling = port_restart and ha_enabled()
    if rolling:
        from services.cluster_commands import RESTART, emit
        emit(RESTART)  # HA: queued with the port, or neither is saved

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update general settings: {e}")
        return error_response('Failed to update settings', 500)

    if allowlist_change is not None:
        admin_allowlist.invalidate_cache()
        before, after = allowlist_change
        AuditService.log_action(
            action='admin_allowlist_update',
            resource_type='settings',
            resource_name='Admin allowlist',
            details=f"Admin allowlist changed from [{', '.join(before) or 'none'}] "
                    f"to [{', '.join(after) or 'none'}]",
            success=True,
        )

    if profile_change is not None:
        AuditService.log_action(
            action='compliance_profile_default_update',
            resource_type='settings',
            resource_name='Default compliance profile',
            details=f"Default compliance profile changed from {profile_change[0] or 'none'} "
                    f"to {profile_change[1] or 'none'}",
            success=True,
        )

    if theme_change is not None:
        (family_was, mode_was), (family, mode) = theme_change
        AuditService.log_action(
            action='instance_theme_update',
            resource_type='settings',
            resource_name='Instance theme',
            details=f'Instance theme changed from {family_was}, {mode_was} to {family}, {mode}',
            success=True,
        )

    AuditService.log_action(
        action='settings_update',
        resource_type='settings',
        resource_name='General Settings',
        details='Updated general settings'
        + ('; backup password cleared' if clear_backup_password else '')
        + (f'; backup_max_total_mb {ceiling_change[0]} -> {ceiling_change[1]}'
           if ceiling_change else ''),
        success=True
    )

    restart_message = port_pinned_message
    if rolling:
        from services.cluster_commands import ROLLING_RESTART_MESSAGE
        restart_message = ROLLING_RESTART_MESSAGE
    elif port_restart:
        from config import settings as config_settings
        if config_settings.is_docker():
            restart_message = 'Restart the container to apply the HTTP protocol port.'
        else:
            restarted, detail = config_settings.restart_ucm_service()
            restart_message = ('Service restart initiated to apply the HTTP protocol port.'
                               if restarted else detail)
    return success_response(data={'needs_restart': port_restart, 'restart_message': restart_message,
                                  'ignored_keys': ignored_keys},
                            message='Settings saved successfully')


# --- Certificate Transparency (CT) ---

@bp.route('/api/v2/settings/ct', methods=['GET'])
@require_auth(['read:settings'])
def get_ct_settings():
    """Get Certificate Transparency configuration."""
    return success_response(data={
        'enabled': get_config('ct_enabled', 'false') == 'true',
        # None means "use the built-in log list"; an empty list here
        # used to read as "no logs configured".
        'log_urls': effective('ct_log_urls'),
        'auto_submit': get_config('ct_auto_submit', 'false') == 'true',
        'embed_sct': get_config('ct_embed_sct', 'false') == 'true',
        'required': get_config('ct_required', 'false') == 'true',
    })


@bp.route('/api/v2/settings/ct', methods=['PATCH'])
@require_auth(['admin:settings'])
@accepts(Body({'enabled': BOOL, 'log_urls': nullable(LIST), 'auto_submit': BOOL, 'embed_sct': BOOL,
               'required': BOOL}))
def update_ct_settings():
    """Update Certificate Transparency configuration."""
    data = request.get_json()
    if data is None:
        return error_response('Expected a JSON object', 400)

    # Refused before anything is written: a log URL is fetched with the CA's chains
    if data.get('log_urls') is not None:
        for url in data['log_urls']:
            if not isinstance(url, str) or not url.startswith(('http://', 'https://')):
                return error_response('Each log URL must start with http:// or https://', 400)
            try:
                validate_url_not_cloud_metadata(url)
            except ValueError as e:
                logger.warning(f"CT log URL refused: {e}")
                return error_response('A log URL must resolve, and not to loopback or a cloud metadata address', 400)

    if 'enabled' in data:
        set_config('ct_enabled', 'true' if data['enabled'] else 'false')
    if 'log_urls' in data:
        # null is what GET answers when no list is set: it keeps the built-in logs.
        if data['log_urls'] is None:
            set_config('ct_log_urls', None)
        else:
            set_config('ct_log_urls', json.dumps(data['log_urls']))
    if 'auto_submit' in data:
        set_config('ct_auto_submit', 'true' if data['auto_submit'] else 'false')
    if 'embed_sct' in data:
        set_config('ct_embed_sct', 'true' if data['embed_sct'] else 'false')
    if 'required' in data:
        set_config('ct_required', 'true' if data['required'] else 'false')

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update CT settings: {e}")
        return error_response('Failed to update CT settings', 500)

    AuditService.log_action(
        'ct_settings_updated',
        resource_type='settings',
        details='Certificate Transparency settings updated'
    )

    return success_response(message='CT settings updated')

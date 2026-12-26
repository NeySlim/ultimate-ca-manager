"""
ACME Client Settings Routes
GET/PATCH /api/v2/acme/client/settings
"""

import logging
from flask import request

from api.v2.acme_client import bp, _set_config, _coerce_bool
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils import issuance_defaults
from utils.db_transaction import safe_commit
from utils.acme_public_url import get_acme_public_base, get_acme_proxy_public_base
from models import db, SystemConfig
from utils.acme_debug import clear_acme_debug_cache
from services.audit_service import AuditService
from services.acme.acme_client_service import (
    ACCOUNT_KEY_TYPES, CERT_KEY_TYPES, fips_key_type_refusal, get_stored_tls_alpn_port,
)
from services.acme.acme_proxy_account import lock_accounts
from services.acme.dns_selfcheck import DNS_PROPAGATION_MAX_DELAY, dns_propagation_delay
from services.acme.outbound import UpstreamUrlRefused, validate_upstream_directory_url
from security.encryption import encrypt_text
from utils.dns_txt_lookup import (
    RESOLVER_MODES,
    configured_nameservers_raw,
    dns01_resolver_mode,
    format_resolver_entries,
    parse_resolver_entries,
)

from services.acme.dns_update import status as dns_update_status

logger = logging.getLogger(__name__)

# The settings whose change also writes an upstream CA account, or names one
ACCOUNT_SETTINGS = frozenset({'environment', 'directory_url', 'proxy_acme_account_id', 'reset_proxy_account',
                              'proxy_eab_kid', 'proxy_eab_hmac_key'})


@bp.route('/api/v2/acme/client/settings', methods=['GET'])
@require_auth(['read:acme'])
def get_settings():
    """Get ACME client settings"""
    # Get configured email
    email_cfg = SystemConfig.query.filter_by(key='acme.client.email').first()

    # Get default environment
    env_cfg = SystemConfig.query.filter_by(key='acme.client.environment').first()

    # Get auto-renewal settings
    renewal_enabled = SystemConfig.query.filter_by(key='acme.client.renewal_enabled').first()
    renewal_days = SystemConfig.query.filter_by(key='acme.client.renewal_days').first()

    # Check if accounts exist
    from models import AcmeClientAccount
    staging_account = AcmeClientAccount.query.filter_by(
        directory_url=AcmeClientAccount.LE_STAGING_URL
    ).first()
    production_account = AcmeClientAccount.query.filter_by(
        directory_url=AcmeClientAccount.LE_PRODUCTION_URL
    ).first()

    # LE Proxy settings
    proxy_email_cfg = SystemConfig.query.filter_by(key='acme.proxy_email').first()

    # EAB settings
    eab_kid_cfg = SystemConfig.query.filter_by(key='acme.client.eab_kid').first()
    eab_hmac_cfg = SystemConfig.query.filter_by(key='acme.client.eab_hmac_key').first()

    # Custom directory URL
    directory_cfg = SystemConfig.query.filter_by(key='acme.client.directory_url').first()

    # Key type settings
    key_type_cfg = SystemConfig.query.filter_by(key='acme.client.key_type').first()
    acct_key_type_cfg = SystemConfig.query.filter_by(key='acme.client.account_key_type').first()

    # Proxy upstream URL and mode
    proxy_upstream_cfg = SystemConfig.query.filter_by(key='acme.proxy.upstream_url').first()
    proxy_mode_cfg = SystemConfig.query.filter_by(key='acme.proxy.upstream_mode').first()
    proxy_account_id_cfg = SystemConfig.query.filter_by(key='acme.proxy.acme_account_id').first()
    client_verify_ssl_cfg = SystemConfig.query.filter_by(key='acme.client.verify_ssl').first()
    proxy_verify_ssl_cfg = SystemConfig.query.filter_by(key='acme.proxy.verify_ssl').first()
    proxy_prune_cfg = SystemConfig.query.filter_by(key='acme.proxy.prune_replaced_certificates').first()

    # Derive proxy account info from linked AcmeClientAccount when set
    proxy_acme_account_id = None
    proxy_account = None
    if proxy_account_id_cfg and proxy_account_id_cfg.value:
        try:
            proxy_acme_account_id = int(proxy_account_id_cfg.value)
            proxy_account = db.session.get(AcmeClientAccount, proxy_acme_account_id)
        except (TypeError, ValueError):
            proxy_acme_account_id = None

    if proxy_account:
        proxy_upstream_url = proxy_account.directory_url
        proxy_upstream_mode = proxy_account.derived_environment()
        proxy_account_url = proxy_account.account_url
        proxy_account_registered = proxy_account.is_registered()
        proxy_eab_kid = proxy_account.eab_kid
        proxy_eab_hmac_set = bool(proxy_account.eab_hmac_key)
    else:
        # The account, its URL and EAB live on the linked CA account only
        proxy_account_url = None
        proxy_upstream_url = proxy_upstream_cfg.value if proxy_upstream_cfg else None
        proxy_upstream_mode = proxy_mode_cfg.value if proxy_mode_cfg else 'staging'
        proxy_account_registered = False
        proxy_eab_kid = None
        proxy_eab_hmac_set = False
    dns_timeout_cfg = SystemConfig.query.filter_by(key='acme.client.dns_propagation_timeout').first()
    debug_logging_cfg = SystemConfig.query.filter_by(key='acme.client.debug_logging').first()
    allow_loopback_cfg = SystemConfig.query.filter_by(key='acme.client.allow_loopback_upstream').first()
    try:
        dns_timeout = int(dns_timeout_cfg.value) if dns_timeout_cfg else 120
    except (ValueError, TypeError):
        dns_timeout = 120
    tls_alpn_port = get_stored_tls_alpn_port()
    stored_dns_port = dns_update_status.get_stored_dns_update_port()

    return success_response(data={
        'email': email_cfg.value if email_cfg else None,
        'environment': env_cfg.value if env_cfg else 'staging',
        'renewal_enabled': renewal_enabled.value == 'true' if renewal_enabled else True,
        'renewal_days': int(renewal_days.value) if renewal_days else 30,
        'dns_propagation_timeout': dns_timeout,
        'dns_propagation_delay': dns_propagation_delay(),
        'tls_alpn_port': tls_alpn_port,
        'dns01_resolver_mode': dns01_resolver_mode(),
        'dns01_nameservers': configured_nameservers_raw(),
        'debug_logging': _coerce_bool(debug_logging_cfg.value if debug_logging_cfg else None, False),
        'allow_loopback_upstream': _coerce_bool(allow_loopback_cfg.value if allow_loopback_cfg else None, False),
        'has_staging_account': bool(staging_account and staging_account.is_registered()),
        'has_production_account': bool(production_account and production_account.is_registered()),
        'verify_ssl': _coerce_bool(client_verify_ssl_cfg.value if client_verify_ssl_cfg else None, True),
        'proxy_email': proxy_email_cfg.value if proxy_email_cfg else None,
        'proxy_registered': bool(proxy_email_cfg),
        'proxy_upstream_url': proxy_upstream_url,
        'proxy_upstream_mode': proxy_upstream_mode,
        'proxy_acme_account_id': proxy_acme_account_id,
        'proxy_verify_ssl': _coerce_bool(proxy_verify_ssl_cfg.value if proxy_verify_ssl_cfg else None, True),
        'proxy_prune_replaced_certificates': _coerce_bool(proxy_prune_cfg.value if proxy_prune_cfg else None, False),
        'proxy_account_url': proxy_account_url,
        'proxy_account_registered': proxy_account_registered,
        'proxy_eab_kid': proxy_eab_kid,
        'proxy_eab_hmac_key_set': proxy_eab_hmac_set,
        'directory_url': directory_cfg.value if directory_cfg else None,
        'eab_kid': eab_kid_cfg.value if eab_kid_cfg else None,
        'eab_hmac_key_set': bool(eab_hmac_cfg and eab_hmac_cfg.value),
        'key_type': ((key_type_cfg.value if key_type_cfg else '')
                     or issuance_defaults.DEFAULT_ACME_CLIENT_CERT_KEY_TYPE),
        'account_key_type': acct_key_type_cfg.value if acct_key_type_cfg else 'ES256',
        'acme_public_base_url': get_acme_public_base(request),
        'acme_proxy_public_base_url': get_acme_proxy_public_base(request),
        'dns_update_port': stored_dns_port,
        'dns_update_port_effective': dns_update_status.get_dns_update_port(stored_dns_port),
        'dns_update_port_env': dns_update_status.get_dns_update_port_env(),
        'dns_update_listening': dns_update_status.is_listening(),
    })


def _upstream_urls_refusal(data):
    """The 400 of an upstream URL the door refuses (an empty one clears the setting), or None.
    Judged with the allow_loopback_upstream the request sets, and before any lock or write: it resolves names."""
    loopback = data.get('allow_loopback_upstream')
    if 'allow_loopback_upstream' in data:
        try:
            loopback = _coerce_bool(loopback, False, strict=True)
        except ValueError:
            return error_response('allow_loopback_upstream must be a boolean', 400)
    for field, label in (('directory_url', 'Directory URL'), ('proxy_upstream_url', 'Proxy upstream URL')):
        url = (data.get(field) or '').strip()
        if not url:
            continue
        try:
            validate_upstream_directory_url(url, label=label, allow_loopback=loopback)
        except UpstreamUrlRefused as exc:
            return error_response(str(exc), 400, details={'reason': exc.reason, 'field': field})
    return None


@bp.route('/api/v2/acme/client/settings', methods=['PATCH'])
@require_auth(['write:acme'])
def update_settings():
    """Update ACME client settings"""
    data = request.json
    if not data:
        return error_response('Request body required', 400)

    refusal = _upstream_urls_refusal(data)
    if refusal:
        return refusal

    updates = []
    account_ids = lock_accounts() if ACCOUNT_SETTINGS.intersection(data) else set()

    if 'email' in data:
        _set_config('acme.client.email', data['email'], 'ACME client contact email')
        updates.append('email')

    if 'environment' in data:
        if data['environment'] not in ['staging', 'production']:
            return error_response('Environment must be staging or production', 400)
        _set_config('acme.client.environment', data['environment'], 'ACME client environment')
        updates.append('environment')

        # Update is_default flag on AcmeClientAccount rows
        from models import AcmeClientAccount
        target_url = (AcmeClientAccount.LE_STAGING_URL if data['environment'] == 'staging'
                      else AcmeClientAccount.LE_PRODUCTION_URL)
        # Clear all defaults, then set on target (creates row if missing)
        AcmeClientAccount.query.update({AcmeClientAccount.is_default: False})
        target = (AcmeClientAccount.query
                  .filter_by(directory_url=target_url)
                  .order_by(AcmeClientAccount.is_default.desc(),
                            AcmeClientAccount.id.asc())
                  .first())
        if target:
            target.is_default = True
        else:
            # Will be created by AcmeClientService on first use; nothing to set here
            pass

    if 'renewal_enabled' in data:
        _set_config('acme.client.renewal_enabled',
                   'true' if data['renewal_enabled'] else 'false',
                   'ACME auto-renewal enabled')
        updates.append('renewal_enabled')

    if 'renewal_days' in data:
        try:
            days = int(data['renewal_days'])
        except (TypeError, ValueError):
            return error_response('Renewal days must be an integer', 400)
        if days < 1 or days > 60:
            return error_response('Renewal days must be between 1 and 60', 400)
        _set_config('acme.client.renewal_days', str(days), 'ACME renewal days before expiry')
        updates.append('renewal_days')

    if 'dns_propagation_timeout' in data:
        try:
            if isinstance(data['dns_propagation_timeout'], bool):
                raise TypeError
            dns_to = int(data['dns_propagation_timeout'])
        except (TypeError, ValueError):
            return error_response('DNS propagation timeout must be an integer', 400)
        if dns_to < 0 or dns_to > 3600:
            return error_response('DNS propagation timeout must be between 0 and 3600 seconds', 400)
        _set_config('acme.client.dns_propagation_timeout', str(dns_to),
                    'Seconds to self-check DNS-01 TXT propagation before submitting to the CA')
        updates.append('dns_propagation_timeout')

    if 'dns_propagation_delay' in data:
        try:
            if isinstance(data['dns_propagation_delay'], bool):
                raise TypeError
            dns_delay = int(data['dns_propagation_delay'])
        except (TypeError, ValueError):
            return error_response('DNS propagation delay must be an integer', 400)
        if dns_delay < 0 or dns_delay > DNS_PROPAGATION_MAX_DELAY:
            return error_response(
                f'DNS propagation delay must be between 0 and {DNS_PROPAGATION_MAX_DELAY} seconds', 400)
        _set_config('acme.client.dns_propagation_delay', str(dns_delay),
                    'Seconds to wait after the DNS-01 TXT is visible before submitting to the CA')
        updates.append('dns_propagation_delay')

    if 'dns01_resolver_mode' in data or 'dns01_nameservers' in data:
        mode = data.get('dns01_resolver_mode', dns01_resolver_mode())
        if mode not in RESOLVER_MODES:
            return error_response(f"DNS-01 resolver mode must be one of: {', '.join(RESOLVER_MODES)}", 400)
        servers = data.get('dns01_nameservers', configured_nameservers_raw())
        try:
            entries = parse_resolver_entries(servers, strict=True)
        except ValueError as exc:
            return error_response(f'{exc} (expected an IP, ipv4:port or [ipv6]:port)', 400)
        if mode == 'custom' and not entries:
            return error_response('Custom DNS-01 resolver mode needs at least one resolver', 400)
        _set_config('acme.dns01_resolver_mode', mode,
                    'Resolvers used to check DNS-01 TXT records: auto, system or custom')
        _set_config('acme.dns01_nameservers', format_resolver_entries(entries),
                    'Comma-separated DNS resolvers for DNS-01 checks (ip, ipv4:port, [ipv6]:port)')
        updates.extend(k for k in ('dns01_resolver_mode', 'dns01_nameservers') if k in data)

    if 'tls_alpn_port' in data:
        try:
            tls_alpn_port = int(data['tls_alpn_port'])
        except (TypeError, ValueError):
            return error_response('TLS-ALPN-01 listen port must be an integer', 400)
        if tls_alpn_port < 1 or tls_alpn_port > 65535:
            return error_response(
                'TLS-ALPN-01 listen port must be between 1 and 65535', 400
            )
        effective_dns_port = dns_update_status.get_dns_update_port()
        if 'dns_update_port' in data and dns_update_status.get_dns_update_port_env() is None:
            try:
                if not isinstance(data['dns_update_port'], bool):
                    effective_dns_port = int(data['dns_update_port'])
            except (TypeError, ValueError):
                pass
        if effective_dns_port != 0 and tls_alpn_port == effective_dns_port:
            return error_response(
                'TLS-ALPN-01 listen port cannot be the same as the DNS UPDATE port', 400)
        _set_config(
            'acme.client.tls_alpn_port',
            str(tls_alpn_port),
            'TCP port for the ACME client TLS-ALPN-01 proof listener',
        )
        updates.append('tls_alpn_port')

    restart_needed = False
    env_override = False
    if 'dns_update_port' in data:
        raw_port = data['dns_update_port']
        try:
            if isinstance(raw_port, bool):
                raise TypeError
            dns_update_port = int(raw_port)
        except (TypeError, ValueError):
            return error_response('DNS UPDATE port must be an integer', 400)
        if dns_update_port != 0 and (dns_update_port < 1024 or dns_update_port > 65535):
            return error_response(
                'DNS UPDATE port must be 0 (disabled) or between 1024 and 65535', 400)
        if dns_update_port != 0:
            from config.settings import Config
            from protocol_http_server import get_http_protocol_port
            if dns_update_port == Config.HTTPS_PORT:
                return error_response('DNS UPDATE port cannot be the same as HTTPS port', 400)
            if dns_update_port == get_http_protocol_port():
                return error_response(
                    'DNS UPDATE port cannot be the same as HTTP protocol port', 400)
            effective_tls_alpn = (tls_alpn_port if 'tls_alpn_port' in data
                                  else get_stored_tls_alpn_port())
            if dns_update_port == effective_tls_alpn:
                return error_response(
                    'DNS UPDATE port cannot be the same as the TLS-ALPN-01 port', 400)
        env_override = dns_update_status.get_dns_update_port_env() is not None
        _set_config(
            dns_update_status.PORT_CONFIG_KEY,
            str(dns_update_port),
            'TCP/UDP port of the DNS UPDATE (RFC 2136) listener, 0 = disabled',
        )
        updates.append('dns_update_port')
        # The environment variable wins over the setting: no restart helps then.
        restart_needed = (dns_update_port != dns_update_status.listening_port()
                          and not env_override)

    if 'debug_logging' in data:
        try:
            debug_logging = _coerce_bool(data.get('debug_logging'), False, strict=True)
        except ValueError:
            return error_response('debug_logging must be a boolean', 400)
        _set_config(
            'acme.client.debug_logging',
            'true' if debug_logging else 'false',
            'Emit verbose ACME/DNS diagnostic logs at INFO level for troubleshooting',
        )
        clear_acme_debug_cache()
        updates.append('debug_logging')

    if 'allow_loopback_upstream' in data:
        try:
            allow_loopback = _coerce_bool(data.get('allow_loopback_upstream'), False, strict=True)
        except ValueError:
            return error_response('allow_loopback_upstream must be a boolean', 400)
        _set_config(
            'acme.client.allow_loopback_upstream',
            'true' if allow_loopback else 'false',
            'Allow ACME upstream traffic to a loopback address (colocated Pebble/step-ca)',
        )
        updates.append('allow_loopback_upstream')

    if 'verify_ssl' in data:
        try:
            verify_ssl = _coerce_bool(data.get('verify_ssl'), True, strict=True)
        except ValueError:
            return error_response('verify_ssl must be a boolean', 400)
        _set_config(
            'acme.client.verify_ssl',
            'true' if verify_ssl else 'false',
            'ACME client SSL certificate verification'
        )
        updates.append('verify_ssl')

    if 'proxy_verify_ssl' in data:
        try:
            proxy_verify_ssl = _coerce_bool(data.get('proxy_verify_ssl'), True, strict=True)
        except ValueError:
            return error_response('proxy_verify_ssl must be a boolean', 400)
        _set_config(
            'acme.proxy.verify_ssl',
            'true' if proxy_verify_ssl else 'false',
            'ACME proxy upstream SSL certificate verification'
        )
        updates.append('proxy_verify_ssl')

    if 'proxy_prune_replaced_certificates' in data:
        try:
            prune = _coerce_bool(data.get('proxy_prune_replaced_certificates'), False, strict=True)
        except ValueError:
            return error_response('proxy_prune_replaced_certificates must be a boolean', 400)
        _set_config(
            'acme.proxy.prune_replaced_certificates',
            'true' if prune else 'false',
            'Delete proxy-imported certificates superseded by a renewal (#240)'
        )
        updates.append('proxy_prune_replaced_certificates')

    if 'directory_url' in data:
        url_val = (data['directory_url'] or '').strip()
        # Clear stale client account credentials when CA changes
        old_dir = SystemConfig.query.filter_by(key='acme.client.directory_url').first()
        old_val = old_dir.value if old_dir else ''
        if url_val != old_val:
            for stale_key in [
                'acme.client.staging.account_url', 'acme.client.staging.account_key',
                'acme.client.production.account_url', 'acme.client.production.account_key',
            ]:
                stale = SystemConfig.query.filter_by(key=stale_key).first()
                if stale:
                    db.session.delete(stale)
            logger.info(f"Cleared client account credentials due to directory URL change")
            # Clear creds on any account row that targets the OLD directory URL
            from models import AcmeClientAccount
            if old_val:
                old_account = (AcmeClientAccount.query
                               .filter_by(directory_url=old_val)
                               .order_by(AcmeClientAccount.is_default.desc(),
                                         AcmeClientAccount.id.asc())
                               .first())
                if old_account:
                    old_account.account_url = None
                    old_account.account_key = None
                    logger.info(f"Cleared AcmeClientAccount creds for {old_val} (URL changed)")
        _set_config('acme.client.directory_url', url_val, 'Custom ACME directory URL')
        updates.append('directory_url')

    if 'eab_kid' in data:
        _set_config('acme.client.eab_kid', data['eab_kid'] or '', 'ACME EAB Key ID')
        updates.append('eab_kid')

    if 'eab_hmac_key' in data:
        hmac_val = data['eab_hmac_key'] or ''
        _set_config(
            'acme.client.eab_hmac_key',
            encrypt_text(hmac_val) if hmac_val else '',
            'ACME EAB HMAC Key',
        )
        updates.append('eab_hmac_key')

    if 'key_type' in data:
        valid_key_types = list(CERT_KEY_TYPES)
        if data['key_type'] not in valid_key_types:
            return error_response(f'Key type must be one of: {", ".join(valid_key_types)}', 400)
        if fips_key_type_refusal(data['key_type']):
            return error_response(fips_key_type_refusal(data['key_type']), 400)
        _set_config('acme.client.key_type', data['key_type'], 'Certificate key type')
        updates.append('key_type')

    if 'account_key_type' in data:
        valid_acct_types = list(ACCOUNT_KEY_TYPES)
        if data['account_key_type'] not in valid_acct_types:
            return error_response(f'Account key type must be one of: {", ".join(valid_acct_types)}', 400)
        _set_config('acme.client.account_key_type', data['account_key_type'], 'Account key algorithm')
        updates.append('account_key_type')

    if 'proxy_acme_account_id' in data:
        from models import AcmeClientAccount
        raw = data.get('proxy_acme_account_id')
        if raw is None or raw == '':
            cfg = SystemConfig.query.filter_by(key='acme.proxy.acme_account_id').first()
            if cfg:
                db.session.delete(cfg)
            updates.append('proxy_acme_account_id')
        else:
            try:
                account_id = int(raw)
            except (TypeError, ValueError):
                return error_response('proxy_acme_account_id must be an integer', 400)
            if account_id not in account_ids:
                return error_response('ACME CA account not found', 404)
            acct = db.session.get(AcmeClientAccount, account_id)
            _set_config(
                'acme.proxy.acme_account_id',
                str(account_id),
                'AcmeClientAccount id used as ACME proxy upstream',
            )
            # Keep legacy URL/mode in sync for older API consumers
            _set_config('acme.proxy.upstream_url', acct.directory_url, 'ACME proxy upstream directory URL')
            _set_config(
                'acme.proxy.upstream_mode',
                acct.derived_environment(),
                'ACME proxy upstream mode',
            )
            updates.append('proxy_acme_account_id')

    if 'proxy_upstream_url' in data:
        url_val = (data['proxy_upstream_url'] or '').strip()
        _set_config('acme.proxy.upstream_url', url_val, 'ACME proxy upstream directory URL')
        updates.append('proxy_upstream_url')

    if 'proxy_upstream_mode' in data:
        mode = data['proxy_upstream_mode']
        if mode not in ['production', 'staging', 'custom']:
            return error_response('Proxy upstream mode must be production, staging, or custom', 400)
        _set_config('acme.proxy.upstream_mode', mode, 'ACME proxy upstream mode')
        # Auto-set upstream URL based on mode
        mode_urls = {
            'production': 'https://acme-v02.api.letsencrypt.org/directory',
            'staging': 'https://acme-staging-v02.api.letsencrypt.org/directory',
        }
        if mode in mode_urls:
            _set_config('acme.proxy.upstream_url', mode_urls[mode], 'ACME proxy upstream directory URL')
        elif mode == 'custom':
            # Clear stale URL from previous staging/production mode
            _set_config('acme.proxy.upstream_url', '', 'ACME proxy upstream directory URL')
        updates.append('proxy_upstream_mode')

    if 'reset_proxy_account' in data and data['reset_proxy_account']:
        from models import AcmeClientAccount
        account_id_cfg = SystemConfig.query.filter_by(key='acme.proxy.acme_account_id').first()
        if account_id_cfg and account_id_cfg.value:
            try:
                acct = db.session.get(AcmeClientAccount, int(account_id_cfg.value))
                if acct:
                    acct.account_url = None
                    acct.account_key = None
            except (TypeError, ValueError):
                pass
        logger.info("Proxy upstream account credentials reset by user")
        updates.append('reset_proxy_account')

    if 'proxy_eab_kid' in data or 'proxy_eab_hmac_key' in data:
        from models import AcmeClientAccount
        account_id_cfg = SystemConfig.query.filter_by(key='acme.proxy.acme_account_id').first()
        acct = None
        if account_id_cfg and account_id_cfg.value and str(account_id_cfg.value).isdigit():
            acct = db.session.get(AcmeClientAccount, int(account_id_cfg.value))
        if acct is None:
            return error_response('Select the CA account the ACME proxy uses first', 400)
        if 'proxy_eab_kid' in data:
            acct.eab_kid = data['proxy_eab_kid'] or None
            updates.append('proxy_eab_kid')
        if 'proxy_eab_hmac_key' in data:
            acct.eab_hmac_key = data['proxy_eab_hmac_key'] or None
            updates.append('proxy_eab_hmac_key')

    ok, _err = safe_commit(logger, "Failed to update ACME client settings")
    if not ok:
        return _err

    AuditService.log_action(
        action='acme_client_settings_update',
        resource_type='acme_client',
        resource_name='ACME Client Settings',
        details=f'Updated ACME client settings: {", ".join(updates)}' if updates else 'No changes',
        success=True
    )

    message = f'Settings updated: {", ".join(updates)}' if updates else 'No changes'
    if restart_needed:
        message += ' (restart UCM to apply the DNS UPDATE port)'
    response_data = None
    if 'dns_update_port' in data:
        response_data = {'restart_required': restart_needed}
        if env_override:
            response_data['dns_update_port_env_override'] = True
            message += (f' ({dns_update_status.PORT_ENV} is set and overrides the '
                        'DNS UPDATE port setting)')
    return success_response(data=response_data, message=message)

"""
ACME Client Orders Routes
GET    /api/v2/acme/client/orders
GET    /api/v2/acme/client/orders/<id>
POST   /api/v2/acme/client/request
POST   /api/v2/acme/client/preflight
POST   /api/v2/acme/client/orders/<id>/verify
GET    /api/v2/acme/client/orders/<id>/status
POST   /api/v2/acme/client/orders/<id>/finalize
DELETE /api/v2/acme/client/orders/<id>
POST   /api/v2/acme/client/orders/<id>/renew
"""

import logging
import threading

import requests
import time
from flask import request, current_app, g

from api.v2.acme_client import bp
from auth import ca_scope
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from models import db, DnsProvider, AcmeClientOrder, SystemConfig
from services.acme.acme_client_service import (
    ORDER_NOT_FOUND_KEPT,
    order_gone_message,
    AcmeClientService,
    AUTHZ_INVALID_USER_MSG,
    cert_key_type_refusal,
    fips_private_key_refusal,
)
from services.audit_service import AuditService
from services.audit.staging import stage_audit_entry
from services.deletion_blockers import parse_bulk_ids
from services.compromised_keys import (
    CompromisedKey, PROBLEM_TYPE as COMPROMISED_PROBLEM, named, told)
from services.acme.http01 import wait_for_http01
from services.acme.order_key import OrderKeyRefused, change_key, checked_external_csr
from services.acme.order_lease import BUSY, OrderLease
from services.acme.dns_selfcheck import (
    dns_propagation_delay,
    dns_propagation_timeout as _shared_dns_propagation_timeout,
    wait_for_challenges as _shared_wait_for_challenges,
)
from utils.acme_debug import acme_log
from utils.acme_ip import normalize_ip_for_identifier
from utils.dns_txt_lookup import txt_record_present
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

RENEWAL_CA_UNREACHABLE = 'Renewal failed: the CA could not be reached'

# DNS-01 propagation: poll for the expected TXT record before telling the CA to
# validate, instead of a fixed sleep (#140). Timeout is configurable (up to
# 3600s). The automated path runs in a background thread (see
# _run_auto_poll_background), so it is NOT constrained by the gunicorn worker
# timeout and honors the full configured timeout.
# The manual verify endpoint runs the self-check synchronously inside the HTTP
# request, so its wait is capped regardless of dns_propagation_timeout (which
# can be up to 3600s): beyond this the client/proxy would time out first. The
# response then reports dns_not_ready and the user retries.
_MANUAL_VERIFY_MAX_WAIT_SEC = 30


def _dns_propagation_timeout() -> int:
    # Keep local wrapper for backwards-compatible tests/imports.
    return _shared_dns_propagation_timeout('acme.client.dns_propagation_timeout')


def _txt_present(name: str, expected: str) -> bool:
    """True if the DNS TXT record `name` currently serves the `expected` value."""
    return txt_record_present(name, expected)


def _dns_selfcheck(challenges: dict, timeout: int, delay=None, on_tick=None) -> dict:
    """Poll DNS until every dns-01 TXT record is visible, or until timeout.

    Each poll follows ``acme.dns01_resolver_mode`` (see utils.dns_txt_lookup):
    in ``auto`` a domain is ready once every authoritative nameserver that
    answers serves the expected TXT. Readiness is followed by the settle *delay*
    (default: ``acme.client.dns_propagation_delay``). ``timeout == 0`` means
    "single pass, no loop".

    The auto-poll background path short-circuits *before* calling this when the
    operator-configured ``dns_propagation_timeout`` is 0 ("submit immediately")
    — see :func:`_auto_poll_order`. That is distinct from this function's own
    ``timeout=0`` single-pass mode.

    Returns {'ok': bool, 'missing': [domains], 'waited': seconds}. Non-dns-01
    challenges (no dns_txt_value) are ignored.
    """
    # Keep local wrapper for backwards-compatible tests/imports.
    return _shared_wait_for_challenges(challenges, timeout, delay, on_tick=on_tick)


@bp.route('/api/v2/acme/client/orders', methods=['GET'])
@require_auth(['read:acme'])
def list_orders():
    """List all ACME client orders"""
    status = request.args.get('status')
    environment = request.args.get('environment')

    query = AcmeClientOrder.query

    if status:
        query = query.filter_by(status=status)
    if environment:
        query = query.filter_by(environment=environment)

    from utils.pagination import paginate, parse_request_pagination
    page, per_page = parse_request_pagination(default_per_page=100, max_per_page=100)
    result = paginate(query.order_by(AcmeClientOrder.created_at.desc(), AcmeClientOrder.id.desc()), page, per_page)
    return success_response(data=[o.to_dict() for o in result['items']], meta=result['meta'])


@bp.route('/api/v2/acme/client/orders/<int:order_id>', methods=['GET'])
@require_auth(['read:acme'])
def get_order(order_id):
    """Get a specific ACME client order, with the CSR sent to its CA (the list has none)"""
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)

    return success_response(data={**order.to_dict(), 'csr': order.csr_for_api()})


def _key_refused(exc):
    """The answer to a key or CSR an order cannot take."""
    if isinstance(exc.__cause__, CompromisedKey):
        return error_response(str(exc), exc.status, details=named(exc.__cause__), problem_type=COMPROMISED_PROBLEM)
    return error_response(str(exc), exc.status)


def _usable_dns_provider(dns_provider_id):
    """The enabled DnsProvider for an id, else ``(None, (message, status))``."""
    provider = db.session.get(DnsProvider, dns_provider_id)
    if not provider:
        return None, ('DNS provider not found', 404)
    if not provider.enabled:
        return None, ('DNS provider is disabled', 400)
    return provider, None


def _settled(order):
    """Challenges are cleaned up at the provider the order holds, so only a finished order may change it."""
    return order.status in ('issued', 'invalid', 'expired') or (order.status == 'valid' and bool(order.certificate_id))


def _dns_provider_change_refusal(order, dns_provider_id):
    """Why this order may not move to that provider: ``(provider, None)`` or ``(None, (message, status))``.

    A null id is manual DNS, the state of an order placed without a provider: ``(None, None)``."""
    if order.is_proxy_order:
        return None, ('A proxy order is renewed by the ACME client that placed it', 409)
    if order.renewal_of_order_id is not None:
        return None, (f'This order belongs to a renewal of order {order.renewal_of_order_id}: '
                      'change that order', 409)
    if (order.challenge_type or 'dns-01') != 'dns-01':
        return None, ('Only a DNS-01 order has a DNS provider', 400)
    if not _settled(order):
        return None, ('The order is still in progress: change its DNS provider once it is issued or failed', 409)
    if OrderLease.is_live(order):
        return None, (BUSY, 409)
    if dns_provider_id is None:
        return None, None
    if isinstance(dns_provider_id, bool) or not isinstance(dns_provider_id, int):
        return None, ('dns_provider_id must be an integer or null', 400)
    provider, refusal = _usable_dns_provider(dns_provider_id)
    if refusal:
        return None, refusal
    txt = AcmeClientService.single_txt_value_refusal(order.domains_list, provider.id)
    if txt:
        return None, (txt, 400)
    return provider, None


def _provider_name(provider_id):
    row = db.session.get(DnsProvider, provider_id) if provider_id else None
    return row.name if row else 'manual DNS'


def _apply_dns_provider(order, provider):
    """Move the order to the provider (None: manual DNS) and stage its audit entry; the caller commits both."""
    new_id = provider.id if provider else None
    if new_id == order.dns_provider_id:
        return
    old = _provider_name(order.dns_provider_id)
    order.dns_provider_id = new_id
    if (order.renewal_failures or 0) > 0 or order.last_error_at is not None:
        # A new provider gives the renewal a fresh start, like a completed renewal does.
        order.renewal_failures = 0
        order.error_message = None
        order.last_error_at = None
    user = getattr(g, 'current_user', None)
    stage_audit_entry(
        username=user.username if user else 'anonymous',
        action='acme_order_update',
        resource_type='acme_order',
        resource_id=str(order.id),
        resource_name=order.primary_domain,
        details=f'DNS provider of ACME order {order.id} changed from {old} to {provider.name if provider else _provider_name(None)}',
        success=True,
    )


@bp.route('/api/v2/acme/client/orders/<int:order_id>', methods=['PATCH'])
@require_auth(['write:acme'])
def update_order(order_id):
    """Change an order's automatic renewal and/or DNS provider: ``{"renewal_enabled": bool, "dns_provider_id": int|null}``."""
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)
    data = request.get_json(silent=True)
    allowed = {'renewal_enabled', 'dns_provider_id'}
    if not isinstance(data, dict) or not data or not set(data) <= allowed \
            or ('renewal_enabled' in data and not isinstance(data['renewal_enabled'], bool)):
        return error_response('Expected {"renewal_enabled": true|false} and/or {"dns_provider_id": id}', 400)
    if order.is_proxy_order:
        return error_response('A proxy order is renewed by the ACME client that placed it', 409)
    if order.renewal_of_order_id is not None:
        return error_response(
            f'This order belongs to a renewal of order {order.renewal_of_order_id}: change that order', 409)

    if 'dns_provider_id' in data:
        provider, refusal = _dns_provider_change_refusal(order, data['dns_provider_id'])
        if refusal:
            return error_response(*refusal)
        _apply_dns_provider(order, provider)
    if 'renewal_enabled' in data:
        order.renewal_enabled = data['renewal_enabled']
    ok, err = safe_commit(logger, 'Failed to update ACME order')
    if not ok:
        return err
    if 'renewal_enabled' in data:
        AuditService.log_action(
            action='acme_order_update',
            resource_type='acme_order',
            resource_id=str(order_id),
            resource_name=order.primary_domain,
            details=f"Automatic renewal turned {'on' if data['renewal_enabled'] else 'off'} for ACME order {order_id}",
            success=True,
        )
    return success_response(data=order.to_dict())


@bp.route('/api/v2/acme/client/orders/bulk/dns-provider', methods=['POST'])
@require_auth(['write:acme'])
def bulk_change_dns_provider():
    """Move several orders to one DNS provider; each order is judged and committed on its own."""
    data = request.get_json(silent=True)
    ids, ids_error = parse_bulk_ids(data)
    if ids_error:
        return ids_error
    if 'dns_provider_id' not in data:
        return error_response('dns_provider_id is required (null for manual DNS)', 400)
    provider_id = data['dns_provider_id']
    if provider_id is not None:
        if isinstance(provider_id, bool) or not isinstance(provider_id, int):
            return error_response('dns_provider_id must be an integer or null', 400)
        _, refusal = _usable_dns_provider(provider_id)
        if refusal:
            return error_response(*refusal)

    results = {'success': [], 'failed': []}
    unique = {}
    for i in ids:  # one pass per id, first position kept; the type keeps True apart from 1
        unique.setdefault((type(i).__name__, repr(i)), i)
    for order_id in unique.values():
        is_id = isinstance(order_id, int) and not isinstance(order_id, bool)
        order = db.session.get(AcmeClientOrder, order_id) if is_id else None
        if order is None:
            results['failed'].append({'id': order_id, 'error': 'Order not found'})
            continue
        provider, refusal = _dns_provider_change_refusal(order, provider_id)
        if refusal:
            results['failed'].append({'id': order_id, 'error': refusal[0]})
            continue
        _apply_dns_provider(order, provider)
        ok, _err = safe_commit(logger, 'Failed to update ACME order')
        if ok:
            results['success'].append(order_id)
        else:
            results['failed'].append({'id': order_id, 'error': 'Failed to update ACME order'})
    return success_response(
        data=results, message=f'{len(results["success"])} order(s) now on the DNS provider')


@bp.route('/api/v2/acme/client/request', methods=['POST'])
@require_auth(['write:acme'], ca_scoped=True)
def request_certificate():
    """
    Request a new certificate from Let's Encrypt.

    Body:
    {
        "domains": ["example.com", "www.example.com", "192.0.2.1"],
        "email": "admin@example.com",  // Optional, uses default if not set
        "challenge_type": "dns-01",    // dns-01, http-01, or tls-alpn-01
        "environment": "staging",      // staging, production or custom
        "dns_provider_id": 1           // Required for dns-01
    }
    """
    data = request.json
    if not data:
        return error_response('Request body required', 400)

    domains = data.get('domains', [])
    if not domains:
        return error_response('At least one domain is required', 400)
    if not isinstance(domains, list):
        return error_response('domains must be a list', 400)
    # RFC 1035 caps a single FQDN at 253 chars; ACME servers further cap the
    # number of identifiers per order (LE = 100). Enforce locally to avoid
    # passing junk upstream and to bound CSR size.
    if len(domains) > 100:
        return error_response('Too many domains (max 100 per order)', 400)

    from services.acme.identifiers import normalize_client_identifier
    normalized_domains = []
    has_ip_identifier = False
    for domain in domains:
        normalized, is_ip, problem = normalize_client_identifier(domain)
        if problem:
            return error_response(problem, 400)
        normalized_domains.append(normalized)
        has_ip_identifier = has_ip_identifier or is_ip
    domains = normalized_domains

    # Get email (from request or settings)
    email = data.get('email')
    if not email:
        email_cfg = SystemConfig.query.filter_by(key='acme.client.email').first()
        if email_cfg:
            email = email_cfg.value
    if not email:
        return error_response('Email is required. Set it in settings or provide in request.', 400)

    # Challenge type
    challenge_type = data.get('challenge_type', 'dns-01')
    if challenge_type not in ['dns-01', 'http-01', 'tls-alpn-01']:
        return error_response(
            'Challenge type must be dns-01, http-01, or tls-alpn-01', 400
        )
    if has_ip_identifier and challenge_type == 'dns-01':
        return error_response('dns-01 cannot be used with IP identifiers', 400)

    # Environment — fall back to configured default, NOT hardcoded staging.
    # Without this, a frontend race (modal opened before settings finished loading)
    # silently downgrades a production-default install to staging (#26).
    environment = data.get('environment')
    if not environment:
        env_cfg = SystemConfig.query.filter_by(key='acme.client.environment').first()
        environment = env_cfg.value if env_cfg else 'staging'
    # Only Let's Encrypt staging/production are gated to those two values. A
    # selected custom CA (ZeroSSL...) derives 'custom' and is allowed.
    if environment not in ['staging', 'production', 'custom']:
        return error_response('Environment must be staging, production, or custom', 400)

    # Explicit ACME CA account selection (multi-CA). When provided, the chosen
    # AcmeClientAccount wins over environment/default resolution and is pinned
    # to the order so renewals stay on the same authority.
    acme_account_id = data.get('acme_account_id')
    if acme_account_id not in (None, ''):
        from models.acme_client_account import AcmeClientAccount
        try:
            acme_account_id = int(acme_account_id)
        except (TypeError, ValueError):
            return error_response('acme_account_id must be an integer', 400)
        selected_account = db.session.get(AcmeClientAccount, acme_account_id)
        if not selected_account:
            return error_response('ACME account not found', 404)
        # Drive environment from the selected account so the order/Audit row
        # records the real CA context (staging/production/custom).
        environment = selected_account.derived_environment()
    else:
        acme_account_id = None

    # DNS provider (required for dns-01)
    dns_provider_id = data.get('dns_provider_id')
    provider = None
    if challenge_type == 'dns-01' and dns_provider_id:
        provider, refusal = _usable_dns_provider(dns_provider_id)
        if refusal:
            return error_response(*refusal)

    # Wildcard domains require dns-01
    has_wildcard = any(d.startswith('*.') for d in domains)
    if has_wildcard and challenge_type != 'dns-01':
        return error_response('Wildcard domains require DNS-01 challenge', 400)
    if provider is not None:
        refusal = AcmeClientService.single_txt_value_refusal(domains, provider.id)
        if refusal:
            return error_response(refusal, 400)

    # Key type for certificate (ignored when key_source=csr)
    key_type = data.get('key_type')
    refusal = cert_key_type_refusal(key_type)
    if refusal:
        return error_response(refusal, 400)

    key_source = (data.get('key_source') or 'generate').lower()
    if key_source not in ('generate', 'reuse', 'csr'):
        return error_response('key_source must be generate, reuse, or csr', 400)

    csr_pem = data.get('csr_pem') or data.get('csr')
    if key_source == 'csr':
        if not csr_pem:
            return error_response('csr_pem is required when key_source is csr', 400)
        try:
            csr_pem = checked_external_csr(csr_pem, domains)
        except OrderKeyRefused as exc:
            return _key_refused(exc)
    elif csr_pem:
        return error_response('csr_pem is only valid when key_source is csr', 400)

    if key_source == 'reuse' and data.get('source_certificate_id'):
        from models import Certificate
        try:
            src_id = int(data['source_certificate_id'])
        except (TypeError, ValueError):
            return error_response('source_certificate_id must be an integer', 400)
        no_key = 'source_certificate_id must reference a certificate with a stored private key'
        # Its key goes into a new certificate: the caller must read it, as an export with the key
        # demands (read:certificates and read:private_keys on its CA); unreadable reads as absent
        try:
            src_cert = ca_scope.readable_certificate(src_id, 'read:private_keys')
        except ca_scope.OutOfScope as refusal:
            return error_response(no_key, 400) if refusal.status == 404 else refusal.response()
        if not src_cert.prv:
            return error_response(no_key, 400)
        from utils.kept_keys import refuse_kept_key
        kept = refuse_kept_key(src_cert)  # its key would go into a new, exportable certificate
        if kept:
            return kept
        from cryptography.exceptions import UnsupportedAlgorithm
        from utils.acme_csr import load_private_key_from_certificate
        try:
            refusal = fips_private_key_refusal(load_private_key_from_certificate(src_cert))
        except (ValueError, UnsupportedAlgorithm) as exc:
            return error_response(str(exc), 400)
        if refusal:
            return error_response(refusal, 400)

    # Only a key UCM generates has a type to record; the setting is the default.
    generates_key = key_source == 'generate' or (
        key_source == 'reuse' and not data.get('source_certificate_id'))
    if generates_key and not key_type:
        try:
            key_type = AcmeClientService._get_default_key_type()
        except ValueError as exc:
            return error_response(str(exc), 400)

    # Create order
    try:
        client = AcmeClientService.for_issuance(
            environment=environment, account_id=acme_account_id
        )
        success, message, order = client.create_order(
            domains=domains,
            email=email,
            challenge_type=challenge_type,
            dns_provider_id=dns_provider_id
        )

        if not success:
            return error_response(message, 400)

        # Persist key options on order
        order.key_source = key_source
        order.key_type = key_type if generates_key else None
        if key_source == 'csr':
            order.csr_pem = csr_pem
        if key_source == 'reuse' and data.get('source_certificate_id'):
            order.source_certificate_id = int(data['source_certificate_id'])
        ok, _err = safe_commit(logger, "Failed to persist order key options")
        if not ok:
            return _err

        AuditService.log_action(
            action='acme_request',
            resource_type='acme_order',
            resource_id=str(order.id),
            resource_name=', '.join(domains),
            details=f'Requested certificate for {", ".join(domains)} ({environment})',
            success=True
        )

        # Set up DNS challenges if using dns-01
        challenge_info = {}
        challenge_warning = None
        auto_polling = False
        # The provider chosen for this request, not order.dns_provider: none is manual DNS as well
        manual_dns = challenge_type == 'dns-01' and _writes_by_hand(provider)
        if challenge_type == 'dns-01':
            setup_success, setup_message, challenge_info = client.setup_dns_challenge(order)
            if not setup_success:
                challenge_warning = setup_message
            elif manual_dns:
                # The operator writes the TXT record: the order stays pending, nothing submitted,
                # until they say it is there (#140); /verify reads the DNS first
                logger.info(f'Order {order.id}: manual DNS, awaiting the operator')
            else:
                # Automated provider: run the DNS self-check → verify → poll →
                # finalize flow in a BACKGROUND thread (DNS propagation + CA
                # polling can exceed the gunicorn worker timeout). The request
                # returns immediately; the frontend polls the status endpoint.
                order.status = 'processing'
                ok, _err = safe_commit(logger, 'Failed to mark order as processing')
                if not ok:
                    return _err
                auto_polling = True
                _run_auto_poll_background(order.id, environment)

        response_data = {
            'order': order.to_dict(),
            'challenges': challenge_info,
            'manual_dns': manual_dns,
            'auto_polling': auto_polling,
        }
        if challenge_warning:
            response_data['challenge_warning'] = challenge_warning

        return success_response(
            data=response_data,
            message=challenge_warning or message,
            status=201
        )

    except Exception as e:
        logger.error(f'Failed to create ACME order: {e}')
        return error_response('Failed to create order', 500)


def _writes_by_hand(provider) -> bool:
    """Manual DNS: no provider row, or the provider that publishes nothing."""
    return provider is None or provider.provider_type == 'manual'


def _client_driven_order_error(order):
    """409 for actions UCM cannot perform on a proxy order.

    A proxy order was placed by an external ACME client through UCM's ACME
    proxy: that client answers the challenges, submits its own CSR on
    finalize (the private key never enters UCM) and downloads the certificate.
    UCM only mirrors the order for tracking, so verify/finalize/renew from the
    UI have nothing to act on — finalize used to reach the SSRF guard with an
    empty finalize URL ("URL has no hostname") (#306).
    """
    if not getattr(order, 'is_proxy_order', False):
        return None
    return error_response(
        'This order was placed by an ACME client through the proxy: the client '
        'answers the challenges, finalizes with its own key and downloads the '
        'certificate, so UCM cannot drive it. Re-run the client and check its '
        'logs if it stopped.', 409)


@bp.route('/api/v2/acme/client/orders/<int:order_id>/verify', methods=['POST'])
@require_auth(['write:acme'])
def verify_challenges(order_id):
    """
    Trigger challenge verification for an order.

    Body (optional):
    {
        "domain": "example.com"  // Verify specific domain, or all if not specified
    }
    """
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)

    denied = _client_driven_order_error(order)
    if denied:
        return denied

    if order.status not in ['pending', 'processing', 'validating']:
        return error_response(f'Order cannot be verified (status: {order.status})', 400)

    data = request.json or {}
    specific_domain = data.get('domain')
    force = bool(data.get('force'))

    try:
        client = AcmeClientService.for_existing_order(order)
        if client is None:
            return error_response(AcmeClientService.missing_account_message(order), 409)

        results = {}
        challenges = order.challenges_dict

        domains_to_verify = [specific_domain] if specific_domain else list(challenges.keys())

        # DNS self-check before submitting: if the expected TXT record isn't
        # visible yet, don't submit (a failed validation marks the order invalid
        # and burns the token). Tell the user to wait and retry. `force` bypasses.
        # `dns_propagation_timeout=0` also bypasses ("submit immediately",
        # issue #171); otherwise poll so a slow-but-converging record does not
        # spuriously block — but capped at _MANUAL_VERIFY_MAX_WAIT_SEC since this
        # runs synchronously in the request (the background auto-poll honors the
        # full configured timeout).
        timeout = _dns_propagation_timeout()
        if not force and timeout > 0:
            to_check = {d: challenges[d] for d in domains_to_verify
                        if d in challenges and challenges[d].get('dns_txt_value')}
            if to_check:
                check = _dns_selfcheck(to_check, min(timeout, _MANUAL_VERIFY_MAX_WAIT_SEC),
                                       min(dns_propagation_delay(), _MANUAL_VERIFY_MAX_WAIT_SEC))
                if not check['ok']:
                    return success_response(
                        data={'dns_not_ready': True, 'missing': check['missing'],
                              'order': order.to_dict()},
                        message=('TXT record not visible yet for '
                                 f'{", ".join(check["missing"])}. Add the record, '
                                 'wait for propagation, then verify again.'))
        elif not force and timeout <= 0:
            logger.info(
                'DNS propagation wait skipped for manual verify '
                '(acme.client.dns_propagation_timeout=0); submitting to CA'
            )

        # Same gate for HTTP-01: a CA fetch that fails invalidates the authorization.
        if not force and order.challenge_type == 'http-01':
            to_probe = {d: challenges[d] for d in domains_to_verify
                        if d in challenges and challenges[d].get('status') != 'valid'}
            probe = wait_for_http01(to_probe, 0)
            if not probe['ok']:
                return success_response(
                    data={'http_not_ready': True, 'missing': probe['missing'],
                          'reasons': probe['reasons'], 'order': order.to_dict()},
                    message=('Challenge file not reachable for '
                             f'{", ".join(probe["missing"])}. Publish it, then verify again.'))

        for domain in domains_to_verify:
            if domain not in challenges:
                results[domain] = {'success': False, 'message': 'Domain not in order'}
                continue

            success, message = client.verify_challenge(order, domain)
            results[domain] = {'success': success, 'message': message}

        all_success = all(r['success'] for r in results.values())
        any_failed = any(not r['success'] for r in results.values())

        if all_success:
            # Check if LE has already validated (poll order status)
            try:
                le_status, _ = client.check_order_status(order)
                if le_status == 'gone':
                    new_status = order.status  # the check recorded it, with the reason
                else:
                    new_status = le_status if le_status in ['ready', 'valid'] else 'validating'
            except Exception:
                new_status = 'validating'
            AcmeClientService.write_order_status(order, new_status)
        elif any_failed:
            invalid_hit = any(
                AUTHZ_INVALID_USER_MSG in (r.get('message') or '')
                for r in results.values() if not r.get('success')
            )
            AcmeClientService.write_order_status(order, 'invalid' if invalid_hit else 'pending')
            order.error_message = '; '.join(
                f"{d}: {r['message']}" for d, r in results.items() if not r['success']
            )

        ok, _err = safe_commit(logger, "Failed to persist verification results")
        if not ok:
            return _err

        # Manual DNS: the operator has done their part, UCM follows the order to its certificate
        if (all_success and not specific_domain and order.challenge_type == 'dns-01'
                and order.status in ('validating', 'ready')
                and _writes_by_hand(db.session.get(DnsProvider, order.dns_provider_id)
                                    if order.dns_provider_id else None)):
            _run_auto_poll_background(order.id, order.environment, submitted=True)

        return success_response(
            data={
                'results': results,
                'order': order.to_dict()
            },
            message='Challenges submitted for verification' if all_success else 'Some challenges failed'
        )

    except Exception as e:
        try:
            db.session.rollback()
        except Exception as rb_err:
            logger.error(f'Rollback failed during ACME challenge verification: {rb_err}')
        logger.error(f'ACME challenge verification failed: {e}')
        return error_response('Verification failed', 500)


@bp.route('/api/v2/acme/client/orders/<int:order_id>/status', methods=['GET'])
@require_auth(['read:acme'])
def check_order_status(order_id):
    """Check current order status from ACME server"""
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)

    try:
        client = AcmeClientService.for_existing_order(order)
        if client is None:
            return error_response(AcmeClientService.missing_account_message(order), 409)
        status, data = client.check_order_status(order)
        if status == 'gone':
            status = order.status  # as the check recorded it, or issued as it was
        if status == 'valid' and data and _resumable_here(client, order):
            status = _resume_finalization(client, order) or status

        return success_response(data={
            'status': status,
            'order': order.to_dict(),
            'acme_data': data
        })

    except Exception as e:
        logger.error(f'ACME order status check failed: {e}')
        return error_response('Status check failed', 500)


def _requested_key():
    """``(new_key, refusal)``: the ``{key_type}`` or ``{csr_pem}`` of the body, None without either."""
    data = request.get_json(silent=True)
    asked = {name: data[name] for name in ('key_type', 'csr_pem') if name in data} if isinstance(data, dict) else {}
    if len(asked) > 1:
        return None, error_response('Send key_type or csr_pem, not both', 400)
    return asked or None, None


@bp.route('/api/v2/acme/client/orders/<int:order_id>/finalize', methods=['POST'])
@require_auth(['write:acme'])
def finalize_order(order_id):
    """Finalize order and obtain certificate; after the CA refused its CSR, with another
    ``{"key_type"}``, or ``{"csr_pem"}`` for an order placed with a CSR. Without either, the same
    request is sent again unless the CA answered badCSR."""
    new_key, refusal = _requested_key()
    if refusal:
        return refusal
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)

    denied = _client_driven_order_error(order)
    if denied:
        return denied

    if order.status == 'issued':
        return error_response('Order already issued', 400)

    parent = _renewal_parent(order)
    if parent is not None:
        return error_response(f'This order belongs to a renewal of order {parent.id}: renew that order', 409)

    try:
        lease = OrderLease.take(order_id)
    except Exception as e:
        logger.error(f'ACME order finalization failed: {e}')
        return error_response('Finalization failed', 500)
    if lease is None:
        return error_response(BUSY, 409)
    try:
        client = AcmeClientService.for_existing_order(order)
        if client is None:
            return error_response(AcmeClientService.missing_account_message(order), 409)
        if new_key:
            change_key(order, **new_key)
            if not lease.refresh():
                return error_response(BUSY, 409)
        success, message, cert_id = client.finalize_order(order, lease=lease, asked=True)

        if success:
            # Clean up DNS records
            client.cleanup_dns_challenge(order)

            AuditService.log_action(
                action='acme_finalize',
                resource_type='acme_order',
                resource_id=str(order_id),
                resource_name=f'Order {order_id}',
                details=f'Finalized ACME order {order_id}, certificate ID: {cert_id}',
                success=True
            )

            return success_response(
                data={
                    'order': order.to_dict(),
                    'certificate_id': cert_id
                },
                message=message
            )
        else:
            return error_response(message, 400)

    except OrderKeyRefused as e:
        db.session.rollback()
        return _key_refused(e)
    except Exception as e:
        logger.error(f'ACME order finalization failed: {e}')
        return error_response('Finalization failed', 500)
    finally:
        lease.release()


@bp.route('/api/v2/acme/client/orders/<int:order_id>', methods=['DELETE'])
@require_auth(['delete:acme'])
def cancel_order(order_id):
    """Cancel/delete an order"""
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)

    order_domains = ', '.join([d.get('value', '') for d in (order.identifiers_list if hasattr(order, 'identifiers_list') else [])]) or f'Order {order_id}'
    from services.acme.order_housekeeping import delete_order
    notes = delete_order(order)
    ok, _err = safe_commit(logger, "Failed to cancel ACME order")
    if not ok:
        return _err

    AuditService.log_action(
        action='acme_order_cancel',
        resource_type='acme_order',
        resource_id=str(order_id),
        resource_name=order_domains,
        details='; '.join([f'Cancelled/deleted ACME order {order_id}'] + notes),
        success=True
    )

    return success_response(message='Order deleted')


@bp.route('/api/v2/acme/client/orders/<int:order_id>/renew', methods=['POST'])
@require_auth(['write:acme'])
def renew_order(order_id):
    """Manually trigger renewal for an order; after the CA refused its CSR, with another
    ``{"key_type"}``, or ``{"csr_pem"}`` for an order placed with a CSR."""
    new_key, refusal = _requested_key()
    if refusal:
        return refusal
    order = db.session.get(AcmeClientOrder, order_id)
    if not order:
        return error_response('Order not found', 404)

    denied = _client_driven_order_error(order)
    if denied:
        return denied

    if order.status not in ('valid', 'issued'):
        return error_response('Only valid/issued orders can be renewed', 400)

    from services.acme_renewal_service import (
        RenewalBlocked, RenewalInProgress, record_renewal_failure, renew_certificate)

    try:
        success, message = renew_certificate(order, requester=g.current_user, new_key=new_key)

        if success:
            AuditService.log_action(
                action='acme_renew',
                resource_type='acme_order',
                resource_id=str(order_id),
                resource_name=f'Order {order_id}',
                details=f'Renewed ACME order {order_id}',
                success=True
            )
            return success_response(
                data={'order': order.to_dict()},
                message=message
            )
        else:
            return error_response(message, 400)

    except RenewalInProgress as e:
        return error_response(str(e), 409)
    except OrderKeyRefused as e:  # the choice, not the renewal: nothing is counted
        db.session.rollback()
        return _key_refused(e)
    except (RenewalBlocked, CompromisedKey) as e:
        return error_response(record_renewal_failure(order, e, manual=True), 409)
    except Exception as e:
        logger.error(f'ACME certificate renewal failed: {e}')
        message = record_renewal_failure(order, e, manual=True)
        if isinstance(e, (requests.RequestException, OSError)):
            message = RENEWAL_CA_UNREACHABLE  # its text names hosts and URLs
        return error_response(message, 422)


def _renewal_parent(order):
    from services.acme_renewal_service import renewal_parent
    return renewal_parent(order)


def _resumable_here(client, order) -> bool:
    """A finalization the CA completed and UCM never imported, which this order can finish."""
    # An order naming a certificate imported it already: its own import is not cut short
    if (order.status == 'issued' or order.is_proxy_order or order.certificate_id is not None
            or _renewal_parent(order) is not None):
        return False
    _key, key_error = client.held_finalize_key(order)
    return key_error is None


def _resume_finalization(client, order):
    """Import the certificate of a finalization a restart cut short; 'issued' on success."""
    lease = OrderLease.take(order.id)
    if lease is None:
        return None  # the finalization is still running elsewhere
    try:
        ok, message, cert_id = client.finalize_order(order, lease=lease)
    finally:
        lease.release()
    if not ok:
        logger.warning(f'Resumed finalization of order {order.id} failed: {message}')
        return None
    try:
        client.cleanup_dns_challenge(order)
    except Exception as cleanup_err:
        logger.warning(f'DNS cleanup after resumed finalization: {cleanup_err}')
    AuditService.log_action(
        action='acme_finalize', resource_type='acme_order', resource_id=str(order.id),
        resource_name=f'Order {order.id}',
        details=f'Resumed the finalization of ACME order {order.id}, certificate ID: {cert_id}',
        success=True)
    return 'issued'


def _wait_then_submit(client, order, challenges, result, set_status, touch) -> None:
    """The first two steps of the automatic path: the DNS wait, then the challenges at the CA."""
    set_status('processing')

    # 1. Self-check DNS propagation: poll for the expected TXT records up to
    #    the configured timeout before asking the CA to validate (#140).
    #    dns_propagation_timeout=0 = operator asked to skip the pre-check
    #    entirely ("submit immediately", issue #171): no DNS query is issued,
    #    the CA is told to validate right away.
    timeout = _dns_propagation_timeout()
    result['dns_propagation_wait'] = True
    acme_log(
        logger,
        'Auto-poll DNS propagation for order %s: timeout=%ss, domains=%s',
        order.id, timeout, ', '.join(sorted(challenges)),
    )
    if timeout <= 0:
        logger.info('DNS propagation pre-check skipped (timeout=0)')
        check = {'ok': True, 'missing': [], 'waited': 0}
    else:
        check = _dns_selfcheck(challenges, timeout, on_tick=touch)
    if check['ok']:
        logger.info(f'DNS propagation confirmed after {check["waited"]}s')
    else:
        logger.warning(
            f'DNS self-check timed out after {timeout}s; TXT not visible for '
            f'{check["missing"]}, submitting anyway (CA may still validate)')

    # 2. Submit challenges for validation
    for domain in challenges:
        success, msg = client.verify_challenge(order, domain)
        if success:
            result['challenge_submitted'] = True
            logger.info(f'Challenge submitted for {domain}')
        else:
            logger.warning(f'Challenge submission failed for {domain}: {msg}')

    set_status('validating')


def _auto_poll_and_finalize(client, order, submitted=False) -> dict:
    """Wait for DNS propagation, verify challenges, poll until ready, auto-finalize.
    *submitted*: the challenges are at the CA already, only the last two steps remain.

    Mirrors the renewal service flow (DNS wait → verify → poll → finalize).
    Runs in a background thread (see _run_auto_poll_background), so it honors the
    full configured DNS propagation timeout and is NOT constrained by the
    gunicorn worker timeout. Updates order.status / order.error_message at each
    transition (committed) so the status endpoint reflects progress. Returns a
    status dict (used for logging and, under TESTING, embedded in the response).
    """
    def _set_status(status, error_message=None):
        """Persist a status transition on the order (best-effort)."""
        try:
            written = AcmeClientService.write_order_status(order, status)
            if written and error_message is not None:
                order.error_message = error_message
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f'Failed to persist status={status} for order {order.id}: {e}')

    def _touch():
        """Refresh updated_at: a restart elsewhere resumes only idle processing orders."""
        try:
            AcmeClientOrder.query.filter(
                AcmeClientOrder.id == order.id, AcmeClientOrder.status == 'processing',
            ).update({'updated_at': utc_now()}, synchronize_session=False)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.warning(f'Failed to refresh order {order.id} during the DNS wait: {e}')

    # Set once the TXT records can serve no more: a pending order keeps them for Verify
    drop_txt = False
    result = {
        'dns_propagation_wait': False,
        'challenge_submitted': False,
        'polling_status': None,
        'finalized': False,
        'certificate_id': None,
        'error': None,
    }

    try:
        challenges = order.challenges_dict
        if not challenges:
            result['error'] = 'No challenges for this order'
            _set_status('pending', result['error'])
            return result

        if not submitted:
            _wait_then_submit(client, order, challenges, result, _set_status, _touch)

        poll = client.get_poll_settings()
        max_wait = poll['order_poll_timeout_sec']
        poll_interval = poll['order_poll_interval_sec']
        # Authorization status is one signed POST-as-GET per domain; polling it
        # on every iteration would double the traffic to the CA (rate limits).
        # Check it periodically — the order-status poll below still runs every
        # interval and catches the terminal 'invalid' state on its own.
        authz_check_every = max(poll_interval * 5, 15)
        next_authz_check = authz_check_every
        elapsed = 0
        while elapsed < max_wait:
            time.sleep(poll_interval)
            elapsed += poll_interval

            if elapsed >= next_authz_check:
                next_authz_check = elapsed + authz_check_every
                invalid = client.find_invalid_authorization(order)
                if invalid:
                    domain, msg = invalid
                    result['error'] = msg
                    logger.warning(f'Authorization invalid for {domain} on order {order.id}: {msg}')
                    _set_status('invalid', msg)
                    drop_txt = True
                    break

            le_status, le_data = client.check_order_status(order)
            result['polling_status'] = le_status
            logger.info(f'ACME order {order.id} status after {elapsed}s: {le_status}')

            if le_status == 'gone':  # recorded by the status check
                result['error'] = order_gone_message(order)
                drop_txt = True
                break

            if le_status in ('ready', 'valid'):
                # 4. Auto-finalize (finalize_order sets status='issued' on success)
                lease = OrderLease.take(order.id)
                if lease is None:  # a manual finalization runs: it owns the outcome
                    result['error'] = BUSY
                    break
                try:
                    fin_success, fin_msg, cert_id = client.finalize_order(order, lease=lease)
                finally:
                    lease.release()
                if fin_success:
                    result['finalized'] = True
                    result['certificate_id'] = cert_id
                    logger.info(f'Auto-finalized order {order.id}, cert ID: {cert_id}')
                    # Clean up DNS records
                    try:
                        client.cleanup_dns_challenge(order)
                    except Exception as cleanup_err:
                        logger.warning(f'DNS cleanup after auto-finalize: {cleanup_err}')
                else:
                    result['error'] = fin_msg
                    logger.warning(f'Auto-finalize failed: {fin_msg}')
                    # What the CA last said stays: only a valid order can be renewed, and one whose CSR
                    # was refused is still ready for another key
                    _set_status(order.status if order.status in ('valid', 'invalid') or order.csr_refused
                                or fin_msg == ORDER_NOT_FOUND_KEPT else 'pending', fin_msg)
                    drop_txt = True  # the authorizations were valid already
                break

            if le_status == 'invalid':
                order_error = le_data.get('error') or {}
                order_detail = order_error.get('detail') if isinstance(order_error, dict) else None
                invalid = None if order_detail else client.find_invalid_authorization(order)
                if invalid:
                    domain, result['error'] = invalid
                    logger.warning(
                        f'Authorization invalid for {domain} on order {order.id}: '
                        f'{result["error"]}'
                    )
                else:
                    result['error'] = f'Order became invalid: {order_detail or "Unknown"}'
                _set_status('invalid', result['error'])
                drop_txt = True
                break

            if elapsed >= max_wait:
                invalid = client.find_invalid_authorization(order)
                if invalid:
                    _, msg = invalid
                    result['error'] = msg
                    _set_status('invalid', msg)
                    drop_txt = True
                else:
                    result['error'] = f'Timeout after {max_wait}s (status: {le_status})'
                    _set_status('pending', result['error'])
                break

    except Exception as e:
        result['error'] = 'ACME order failed, see server logs for details'
        logger.error(f'Auto-poll error for order {order.id}: {e}', exc_info=True)
        # Reset to 'pending' so the manual Verify/Finalize path can recover.
        _set_status('pending', result['error'])

    if drop_txt:
        try:
            AcmeClientService.cleanup_dns_challenge(order)
        except Exception as cleanup_err:
            logger.warning(f'DNS cleanup after the failed auto-poll of order {order.id}: {cleanup_err}')

    logger.info(f'Auto-poll result for order {order.id}: status={result.get("polling_status")}, finalized={result["finalized"]}, error={result["error"]}')

    return result


def _run_auto_poll_background(order_id: int, environment: str, submitted: bool = False) -> None:
    """Run the automated DNS-01 flow (self-check → verify → poll → finalize) in a
    background thread; *submitted*: from the poll on.

    The synchronous HTTP request must not block on DNS propagation + CA polling
    (can exceed the gunicorn worker timeout). Instead request_certificate kicks
    this off and returns immediately with the order in 'processing' state; the
    frontend polls /orders/<id>/status for progress.

    Each background thread pushes its own app context (→ its own SQLAlchemy
    session), independent of the request's session — same pattern the scheduler
    uses for its tasks. Under TESTING we run synchronously instead, because the
    test DB uses a single shared (StaticPool) connection that a background
    thread would contend with.
    """
    app = current_app._get_current_object()

    def _worker():
        with app.app_context():
            try:
                order = db.session.get(AcmeClientOrder, order_id)
                if not order:
                    logger.error(f'Auto-poll background: order {order_id} not found')
                    return
                # Skip if the order was cancelled/finalized between request and run.
                if order.status in ('issued', 'invalid', 'expired'):
                    logger.info(f'Auto-poll background: order {order_id} already {order.status}, skipping')
                    return
                client = AcmeClientService.for_existing_order(order)
                if client is None:
                    order.status = 'pending'
                    order.error_message = AcmeClientService.missing_account_message(order)
                    db.session.commit()
                    return
                _auto_poll_and_finalize(client, order, submitted)
            except Exception as e:
                logger.error(f'Auto-poll background failed for order {order_id}: {e}', exc_info=True)
                try:
                    with app.app_context():
                        order = db.session.get(AcmeClientOrder, order_id)
                        if order and order.status not in ('issued', 'invalid', 'expired'):
                            order.status = 'pending'
                            order.error_message = 'Background processing failed; retry manually'
                            db.session.commit()
                except Exception:
                    db.session.rollback()

    # Under TESTING the DB is a single shared SQLite connection (StaticPool):
    # a background thread would contend with the test request's session. Run
    # inline so the flow remains deterministic and testable.
    if app.config.get('TESTING'):
        _worker()
        return

    thread = threading.Thread(target=_worker, name=f'acme-autopoll-{order_id}', daemon=True)
    thread.start()
    logger.info(f'Started background auto-poll thread for order {order_id}')


@bp.route('/api/v2/acme/client/preflight', methods=['POST'])
@require_auth(['write:acme'])
def preflight_certificate():
    """
    Dry-run / preflight validation for an ACME certificate request.

    Uses the Let's Encrypt staging directory (or validate-only for custom CAs)
    without changing global ACME settings or consuming production rate limits.
    """
    data = request.json
    if not data:
        return error_response('Request body required', 400)

    domains = data.get('domains', [])
    if not domains or not isinstance(domains, list):
        return error_response('At least one domain is required', 400)

    email = data.get('email')
    if not email:
        email_cfg = SystemConfig.query.filter_by(key='acme.client.email').first()
        if email_cfg:
            email = email_cfg.value

    challenge_type = data.get('challenge_type', 'dns-01')
    if challenge_type not in ('dns-01', 'http-01', 'tls-alpn-01'):
        return error_response(
            'Challenge type must be dns-01, http-01, or tls-alpn-01', 400
        )

    mode = (data.get('mode') or 'full').lower()
    if mode not in ('full', 'validate_only'):
        return error_response('mode must be full or validate_only', 400)

    acme_account_id = data.get('acme_account_id')
    if acme_account_id not in (None, ''):
        try:
            acme_account_id = int(acme_account_id)
        except (TypeError, ValueError):
            return error_response('acme_account_id must be an integer', 400)
    else:
        acme_account_id = None

    dns_provider_id = data.get('dns_provider_id')
    if dns_provider_id not in (None, ''):
        try:
            dns_provider_id = int(dns_provider_id)
        except (TypeError, ValueError):
            return error_response('dns_provider_id must be an integer', 400)
    else:
        dns_provider_id = None

    refusal = cert_key_type_refusal(data.get('key_type'))
    if refusal:
        return error_response(refusal, 400)

    key_source = (data.get('key_source') or 'generate').lower()
    csr_pem = data.get('csr_pem') or data.get('csr')

    from services.acme.acme_preflight_service import AcmePreflightService
    from services.webhook_service import emit_acme_preflight

    report = AcmePreflightService.run(
        domains=domains,
        email=email,
        challenge_type=challenge_type,
        dns_provider_id=dns_provider_id,
        acme_account_id=acme_account_id,
        key_source=key_source,
        csr_pem=csr_pem,
        verify_dns=bool(data.get('verify_dns')),
        mode=mode,
    )

    emit_acme_preflight(
        domains=domains,
        ok=report['ok'],
        mode=mode,
        steps=report['steps'],
    )

    AuditService.log_action(
        action='acme_preflight',
        resource_type='acme_order',
        resource_name=', '.join(domains),
        details=f"Preflight {'passed' if report['ok'] else 'failed'} ({mode})",
        success=report['ok'],
    )

    return success_response(data=report)

"""
ACME Proxy API Endpoints (RFC 8555)
Mirrors the standard ACME API but proxies requests to upstream providers.

Supports:
  - Legacy default proxy: /acme/proxy/directory
  - Per-CA proxy paths:   /acme/proxy/<slug>/directory
"""
from flask import Blueprint, request, jsonify, make_response
import base64
import json
import logging

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from api.acme.routing_problems import refuse_large_body
from models import db, AcmeClientOrder, Certificate
from services.acme.acme_client_service import AcmeClientService
from services.acme.acme_proxy_service import (
    AcmeProxyService,
    ProxyBadCsrError,
    ProxyChallengeIdentifierError,
    ProxyDns01OnlyError,
    ProxyInvalidProfileError,
    ProxySingleTxtValueError,
    ProxyOrderNotReadyError,
    ProxyResourceNotFoundError,
)
from services.cert_service import CertificateService
from services.acme.acme_proxy_account import (
    ProxyEndpointNotConfiguredError,
    normalize_proxy_slug,
    resolve_proxy_by_slug,
)
from services.acme import AcmeService, ari
from services.acme.account_requests import (
    NOT_AN_OBJECT,
    AccountRequestError,
    apply_account_update,
    consume_eab,
    parse_new_account,
    require_valid_account,
)
from services.acme import domain_match
from services.acme.jws_problems import jws_problem, problem_members
from services.acme.identifiers import MAX_ORDER_IDENTIFIERS, TOO_MANY_IDENTIFIERS, validate_acme_identifier
from services.acme.jwk_thumbprint import jwk_thumbprint_or_none
from services.acme.requested_validity import parse_order_time
from services.acme.upstream_problem import UpstreamProblem
from utils.acme_csr import decode_csr_b64
from utils.acme_jwk import mldsa_public_key
from utils.acme_public_url import get_acme_public_origin, get_acme_proxy_public_base

logger = logging.getLogger(__name__)

# RFC 8555 §7.3.6: these accounts are refused, never served.
_CLOSED_ACCOUNT_STATUSES = frozenset({'deactivated', 'revoked'})
_NOT_AN_OBJECT = NOT_AN_OBJECT

# Request-JWK thumbprints use the shared RFC 7638 helper (name kept for callers).
_jwk_thumbprint = jwk_thumbprint_or_none

acme_proxy_bp = Blueprint('acme_proxy', __name__, url_prefix='/acme/proxy')


@acme_proxy_bp.before_request
def _require_jose_content_type():
    """Require the RFC 8555 media type for every JWS POST (same as the native
    ACME server — the proxy must not accept arbitrary Content-Types)."""
    if request.method == 'POST' and request.mimetype != 'application/jose+json':
        return proxy_error(
            'malformed',
            'POST requests must use Content-Type application/jose+json',
            415,
        )
    return None


acme_proxy_bp.before_request(refuse_large_body)


_DIRECTORY_ENDPOINTS = frozenset({'acme_proxy.proxy_directory', 'acme_proxy.proxy_directory_slug'})


@acme_proxy_bp.after_request
def _link_directory(response):
    """RFC 8555 §7.1: every resource but the directory links it with rel="index",
    problems included; links the view set (up, alternate) are kept."""
    if request.endpoint in _DIRECTORY_ENDPOINTS:
        return response
    if any('rel="index"' in value for value in response.headers.getlist('Link')):
        return response
    slug = (request.view_args or {}).get('slug')
    if slug is not None:
        try:
            slug = normalize_proxy_slug(slug)
        except ValueError:
            return response  # no directory to link, and the raw path never reaches a header
    response.headers.add('Link', f'<{_proxy_base_url(slug)}/directory>;rel="index"')
    return response


# ==================== Helpers ====================

def _proxy_base_url(slug=None):
    root = get_acme_proxy_public_base(request)
    return f"{root}/{slug}" if slug else root


def get_proxy_service(slug=None):
    base_url = _proxy_base_url(slug)
    if slug:
        account = resolve_proxy_by_slug(slug)
        return AcmeProxyService(base_url, account_id=account.id)
    return AcmeProxyService(base_url)


def _get_nonce():
    """Generate a fresh replay nonce."""
    return AcmeService().generate_nonce()


def proxy_response(data, status=200, headers=None):
    """Build a JSON ACME response with nonce and cache headers."""
    if headers is None:
        headers = {}
    headers['Replay-Nonce'] = _get_nonce()
    headers['Cache-Control'] = 'no-store'
    return make_response(jsonify(data), status, headers)


def proxy_error(error_type, detail, status_code=400):
    """Build an RFC 7807 problem+json error response (RFC 8555 §6.7)."""
    error_type, status_code = jws_problem(error_type, detail, status_code)
    error_data = {
        "type": f"urn:ietf:params:acme:error:{error_type}",
        "detail": detail,
        "status": status_code,
        **problem_members(error_type),
    }
    resp = make_response(jsonify(error_data), status_code)
    resp.headers['Content-Type'] = 'application/problem+json'
    resp.headers['Replay-Nonce'] = _get_nonce()
    return resp


def upstream_problem_error(exc):
    """The upstream CA's problem, status and Retry-After as the client sees them."""
    logger.warning("ACME proxy upstream refusal: %s", exc)
    body, status = exc.client_problem()
    resp = make_response(jsonify(body), status)
    resp.headers['Content-Type'] = 'application/problem+json'
    resp.headers['Replay-Nonce'] = _get_nonce()
    if exc.retry_after:
        resp.headers['Retry-After'] = exc.retry_after
    return resp


def _relay_retry_after(resp, svc):
    """Copy the upstream Retry-After of the last order or authz read (RFC 8555 §7.1.3)."""
    value = getattr(svc, 'retry_after', None)
    if isinstance(value, str) and value:
        resp.headers['Retry-After'] = value
    return resp


def verify_proxy_jws():
    """Verify incoming JWS against the client's own key.

    The canonical expected URL is built from the configured public origin
    (query-less, matching the URLs the proxy advertises); verify_jws itself
    also accepts the same path on the inbound request origin, so a client
    reaching UCM on the internal hostname keeps working.

    Returns:
        Tuple of (is_valid, payload_dict, jwk, error_message)
    """
    try:
        jws_data = request.get_json()
        if not jws_data:
            return False, None, None, "Request body is not valid JSON"

        from api.acme.acme_api import verify_jws
        expected_url = f'{get_acme_public_origin(request)}{request.path}'
        return verify_jws(jws_data, expected_url)

    except Exception as e:
        logger.error(f"ACME proxy JWS verification error: {e}")
        return False, None, None, "JWS verification failed"


def _require_empty_payload(payload):
    """Validate POST-as-GET: payload MUST be empty (RFC 8555 §6.3)."""
    if payload:
        return proxy_error("malformed", "Payload must be empty for POST-as-GET requests")
    return None


def _request_protected_header():
    """Decode the JWS protected header of the current request, or {} on failure."""
    try:
        jws_data = request.get_json(silent=True) or {}
        protected_b64 = jws_data.get('protected', '')
        if not protected_b64:
            return {}
        protected_b64 += '=' * (-len(protected_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(protected_b64))
    except Exception:
        return {}


def _kid_account_id(protected):
    """Account id embedded in the JWS 'kid', or None."""
    kid = (protected or {}).get('kid', '')
    return kid.rstrip('/').rsplit('/', 1)[-1] if kid else None


def _kid_account_thumbprint(protected):
    """Stable JWK thumbprint of the account the (verified) kid resolves to.

    new-order/finalize are kid-signed (RFC 8555 §6.2), so the client JWK is not
    in the header; the order↔account binding must derive from the account the
    kid points at. verify_proxy_jws has already validated the signature against
    that account's key, so trusting the kid here is sound.
    """
    acct_id = _kid_account_id(protected)
    if not acct_id:
        return None
    try:
        from models import AcmeAccount
        acct = AcmeAccount.query.filter_by(account_id=acct_id).first()
        return acct.jwk_thumbprint if acct else None
    except Exception:
        return None


def _requester_identity(jwk=None):
    """(account_id, thumbprint) of the verified requester, for ownership checks.
    Only meaningful after verify_proxy_jws() succeeded: the kid (or jwk) has
    been validated against the account's key, so deriving identity from it is
    sound. kid-signed requests (the RFC 8555 §6.2 norm for these endpoints)
    resolve through the account's stored thumbprint; a jwk-signed request
    hashes the header JWK directly. Returns (None, None) when nothing can be
    derived: owner-bound resources then fail closed in the service layer."""
    protected = _request_protected_header()
    account_id = _kid_account_id(protected)
    thumbprint = jwk_thumbprint_or_none(jwk) or _kid_account_thumbprint(protected)
    return account_id, thumbprint


# Payload decoding helpers.
def _decode_b64url(value):
    """Strictly decode an unpadded base64url value."""
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid base64url value")
    try:
        padded = value + '=' * (-len(value) % 4)
        return base64.b64decode(padded, altchars=b'-_', validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError("Invalid base64url value") from exc


def _resolve_proxy_certificate(cert_obj, upstream_account_id=None):
    """Resolve an exact proxy-stored certificate from its DER value; the row a proxy
    order of this upstream names comes before one only an ACME server order names."""
    from utils.serial_format import canonical_serial
    wanted_der = cert_obj.public_bytes(serialization.Encoding.DER)
    rows = Certificate.query.filter(
        Certificate.serial_number == canonical_serial(cert_obj.serial_number),
        Certificate.crt.isnot(None),
    ).all()
    # A copy stored again must not stand in for the row a proxy order names
    from services.cert import issued_lookup
    ordered = issued_lookup.acme_ordered_first(rows)
    ordered.sort(key=lambda row: not _revocation_orders(row.id, upstream_account_id))
    for row in ordered:
        try:
            stored = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        except (ValueError, TypeError, base64.binascii.Error):
            continue
        if stored.public_bytes(serialization.Encoding.DER) == wanted_der:
            return row
    return None


def _jwk_public_key_der(jwk):
    """Return SubjectPublicKeyInfo DER for a supported JWK."""
    if not isinstance(jwk, dict):
        return None
    try:
        if jwk.get('kty') == 'RSA':
            public_key = rsa.RSAPublicNumbers(
                int.from_bytes(_decode_b64url(jwk['e']), 'big'),
                int.from_bytes(_decode_b64url(jwk['n']), 'big'),
            ).public_key()
        elif jwk.get('kty') == 'EC':
            curves = {
                'P-256': ec.SECP256R1,
                'P-384': ec.SECP384R1,
                'P-521': ec.SECP521R1,
            }
            curve_type = curves.get(jwk.get('crv'))
            if curve_type is None:
                return None
            public_key = ec.EllipticCurvePublicNumbers(
                int.from_bytes(_decode_b64url(jwk['x']), 'big'),
                int.from_bytes(_decode_b64url(jwk['y']), 'big'),
                curve_type(),
            ).public_key()
        elif jwk.get('kty') == 'AKP':
            public_key = mldsa_public_key(jwk)
        else:
            return None
        return public_key.public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    except (KeyError, TypeError, ValueError):
        return None


def _revocation_orders(cert_id, upstream_account_id):
    """Find proxy orders linking a certificate to the selected upstream."""
    orders = AcmeClientOrder.query.filter_by(
        is_proxy_order=True,
        certificate_id=cert_id,
    ).all()
    return [
        order for order in orders
        if order.acme_client_account_id in (None, upstream_account_id)
    ]


def _dual_route(rule, methods, endpoint):
    """Register both default and slug-scoped proxy routes."""

    def decorator(view_func):
        acme_proxy_bp.add_url_rule(
            rule,
            endpoint=endpoint,
            view_func=lambda **kw: view_func(slug=None, **kw),
            methods=methods,
        )
        acme_proxy_bp.add_url_rule(
            f'/<slug>{rule}',
            endpoint=f'{endpoint}_slug',
            view_func=view_func,
            methods=methods,
        )
        return view_func

    return decorator


# ==================== Endpoints ====================

@_dual_route('/directory', methods=['GET'], endpoint='proxy_directory')
def directory(slug=None):
    """ACME directory (RFC 8555 §7.1.1)"""
    try:
        svc = get_proxy_service(slug)
        return proxy_response(svc.get_directory())
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except RuntimeError as e:
        # Upstream failure — detail stays in the log, never echoed to the
        # ACME client.
        logger.error(f"ACME proxy directory error: {e}")
        return proxy_error("serverInternal", "Failed to retrieve directory", 500)
    except Exception as e:
        logger.error(f"ACME proxy directory error: {e}")
        return proxy_error("serverInternal", "Failed to retrieve directory", 500)


@_dual_route('/new-nonce', methods=['GET', 'HEAD'], endpoint='proxy_new_nonce')
def new_nonce(slug=None):
    """New nonce (RFC 8555 §7.2)"""
    try:
        svc = get_proxy_service(slug)
        nonce = svc.new_nonce()
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except RuntimeError as e:
        logger.error(f"ACME proxy new-nonce error: {e}")
        return proxy_error("serverInternal", "Failed to issue nonce", 500)
    # RFC 8555 §7.2: HEAD answers 200, GET 204
    resp = make_response('', 200 if request.method == 'HEAD' else 204)
    resp.headers['Replay-Nonce'] = nonce
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _problem(error):
    """problem+json response for an AccountRequestError."""
    return proxy_error(error.error_type, error.detail, error.status)


def _unknown_slug_error(slug):
    """Same refusal as /directory for a slug that names no enabled endpoint."""
    if not slug:
        return None
    try:
        resolve_proxy_by_slug(slug)
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    return None


def _account_response(account, slug, status_code, eab_data=None):
    """Account object (RFC 8555 §7.1.2) with its URL in Location; a new account
    echoes the binding it was created with (§7.3.4)."""
    acct_url = f"{_proxy_base_url(slug)}/acct/{account.account_id}"
    data = {
        "status": account.status,
        "contact": account.contact_list,
        "termsOfServiceAgreed": account.terms_of_service_agreed,
        "orders": f"{acct_url}/orders"
    }
    if eab_data:
        data["externalAccountBinding"] = eab_data
    resp = proxy_response(data, status_code)
    resp.headers['Location'] = acct_url
    return resp


@_dual_route('/new-account', methods=['POST'], endpoint='proxy_new_account')
def new_account(slug=None):
    """New account (RFC 8555 §7.3)"""
    from models import SystemConfig

    slug_error = _unknown_slug_error(slug)
    if slug_error:
        return slug_error

    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    if not jwk:
        return proxy_error("malformed", "Missing JWK in protected header")

    try:
        fields = parse_new_account(payload)
    except AccountRequestError as e:
        return _problem(e)

    # RFC 8555 §7.3.1: a known key gets its account back before any EAB check,
    # and onlyReturnExisting never creates one.
    try:
        from models import AcmeAccount
        thumbprint = jwk_thumbprint_or_none(jwk)
        existing = (
            AcmeAccount.query.filter_by(jwk_thumbprint=thumbprint).first()
            if thumbprint else None
        )
    except Exception as e:
        logger.error(f"ACME proxy account lookup error: {e}")
        # proxy_error issues a nonce in this session, which a failed
        # statement leaves unusable until it is rolled back.
        db.session.rollback()
        return proxy_error("serverInternal", "Failed to look up account", 500)
    if existing or fields['only_return_existing']:
        if not existing:
            return proxy_error('accountDoesNotExist', 'Account does not exist', 400)
        try:
            require_valid_account(existing)
        except AccountRequestError as e:
            return _problem(e)
        return _account_response(existing, slug, 200)

    eab_data = fields['external_account_binding']
    eab_cfg = SystemConfig.query.filter_by(key='acme_eab_required').first()
    eab_required = (eab_cfg.value if eab_cfg else 'false').lower() == 'true'

    if eab_required and not eab_data:
        return proxy_error('externalAccountRequired',
                           'External account binding required', 400)

    if eab_data:
        acme_svc = AcmeService()
        # Bind the inner EAB JWS to this newAccount URL (RFC 8555 §7.3.4), same
        # as the native server — otherwise an EAB signed for another endpoint
        # could be replayed here.
        new_account_url = f'{get_acme_public_origin(request)}{request.path}'
        eab_valid, eab_err = acme_svc.validate_eab(eab_data, jwk, new_account_url)
        if not eab_valid:
            return proxy_error('malformed',
                               f'Invalid external account binding: {eab_err}', 400)

    try:
        acme_svc = AcmeService()
        account, is_new = acme_svc.create_account(
            jwk=jwk,
            contact=fields['contact'],
            terms_of_service_agreed=fields['terms_of_service_agreed'],
        )

        if eab_data and is_new:
            consume_eab(acme_svc, eab_data, account)

        if not is_new:
            require_valid_account(account)
        return _account_response(account, slug, 201 if is_new else 200,
                                 eab_data if is_new else None)
    except AccountRequestError as e:
        return _problem(e)
    except Exception as e:
        logger.error(f"ACME proxy new-account error: {e}")
        # As in the lookup branch: roll back so proxy_error can issue a nonce.
        db.session.rollback()
        return proxy_error("serverInternal", "Failed to create account", 500)


def _kid_signed_account(account_id):
    """(account, payload, None) for a JWS signed by this account's kid, else
    (None, None, problem)."""
    from models import AcmeAccount

    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return None, None, proxy_error("malformed", err)
    if jwk:
        return None, None, proxy_error("malformed", "Account requests must be signed with the account kid")
    if _kid_account_id(_request_protected_header()) != account_id:
        return None, None, proxy_error("unauthorized", "JWS signed by different account than URL", 403)
    account = AcmeAccount.query.filter_by(account_id=account_id).first()
    if account is None:
        return None, None, proxy_error("accountDoesNotExist", "Account not found", 404)
    return account, payload, None


@_dual_route('/acct/<account_id>', methods=['POST'], endpoint='proxy_account')
def account_info(account_id, slug=None):
    """Account read, contact update and deactivation (RFC 8555 §7.3.2, §7.3.6)"""
    slug_error = _unknown_slug_error(slug)
    if slug_error:
        return slug_error
    account, payload, error = _kid_signed_account(account_id)
    if error:
        return error
    try:
        changed = apply_account_update(account, payload)
    except AccountRequestError as e:
        db.session.rollback()
        return _problem(e)
    if changed:
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"ACME proxy account update error: {e}")
            return proxy_error("serverInternal", "Failed to update account", 500)
    return _account_response(account, slug, 200)


@_dual_route('/acct/<account_id>/orders', methods=['POST'], endpoint='proxy_account_orders')
def account_orders(account_id, slug=None):
    """Orders of an account placed through this endpoint (RFC 8555 §7.1.2.1)"""
    slug_error = _unknown_slug_error(slug)
    if slug_error:
        return slug_error
    account, payload, error = _kid_signed_account(account_id)
    if error:
        return error
    empty_error = _require_empty_payload(payload)
    if empty_error:
        return empty_error
    try:
        upstream_id = get_proxy_service(slug).account.id
        orders = AcmeClientOrder.query.filter(
            AcmeClientOrder.is_proxy_order.is_(True),
            db.or_(AcmeClientOrder.account_id == account.account_id,
                   AcmeClientOrder.client_jwk_thumbprint == account.jwk_thumbprint),
            db.or_(AcmeClientOrder.acme_client_account_id.is_(None),
                   AcmeClientOrder.acme_client_account_id == upstream_id),
            AcmeClientOrder.status != 'invalid',
            AcmeClientOrder.upstream_order_url.isnot(None),
        ).order_by(AcmeClientOrder.id.desc()).all()
    except Exception as e:
        logger.error(f"ACME proxy account orders error: {e}")
        db.session.rollback()
        return proxy_error("serverInternal", "Failed to list orders", 500)
    base = _proxy_base_url(slug)
    return proxy_response({"orders": [
        f"{base}/order/{AcmeProxyService._proxy_id(order.upstream_order_url)}"
        for order in orders
    ]})


@_dual_route('/new-order', methods=['POST'], endpoint='proxy_new_order')
def new_order(slug=None):
    """New order (RFC 8555 §7.4)"""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    if not isinstance(payload, dict):
        return proxy_error("malformed", _NOT_AN_OBJECT)
    identifiers = payload.get('identifiers')
    if not identifiers:
        return proxy_error("malformed", "Missing 'identifiers' in payload")
    if not isinstance(identifiers, list):
        return proxy_error(
            "malformed", "The identifiers field has to be a list of identifier objects")
    if len(identifiers) > MAX_ORDER_IDENTIFIERS:
        return proxy_error("malformed", TOO_MANY_IDENTIFIERS)
    if any(
        not isinstance(identifier, dict) or identifier.get('type') != 'dns'
        for identifier in identifiers
    ):
        return proxy_error(
            'unsupportedIdentifier',
            'The ACME proxy supports DNS identifiers with dns-01 only; '
            'IP identifiers are not supported.',
            400,
        )
    # Same syntax rules the ACME server applies to its own new-order. Without
    # them a value carrying a port, userinfo, a scheme or whitespace went
    # unexamined into the order, into the DNS provider API as a record name,
    # and verbatim to the upstream CA. The rules are syntax only, so the names
    # an on-prem deployment actually uses -- `localhost`, `*.example.com`,
    # `host-1.internal.lan`, punycode, a trailing root dot -- stay acceptable.
    for identifier in identifiers:
        ok, err_type, err_detail = validate_acme_identifier(identifier)
        if not ok:
            return proxy_error(err_type, err_detail, 400)

    wildcard_denied = domain_match.wildcard_refused(identifiers)
    if wildcard_denied:
        return proxy_error('rejectedIdentifier',
                           'Wildcard certificates are not allowed for: ' + ', '.join(wildcard_denied),
                           400)

    requested_challenge = payload.get('challenge_type') or payload.get('challengeType')
    if requested_challenge and requested_challenge != 'dns-01':
        return proxy_error(
            'malformed',
            f'Challenge type {requested_challenge} is not supported by the '
            'ACME proxy; use dns-01.',
            400,
        )

    protected_header = _request_protected_header()
    requester_account_id = _kid_account_id(protected_header)
    # RFC 8555 §6.2: a jwk-signed JWS proves a key, not an account.
    if not requester_account_id or protected_header.get('jwk'):
        return proxy_error(
            'malformed',
            "new-order must be signed with the account 'kid' (RFC 8555 §6.2)",
            400,
        )
    acme_service = AcmeService()
    # Defense in depth: verify_jws already refuses a kid whose account is missing or not valid.
    account = acme_service.get_account_by_kid(requester_account_id)
    if not account:
        return proxy_error('accountDoesNotExist', 'Account not found', 404)
    if account.status in _CLOSED_ACCOUNT_STATUSES:
        return proxy_error(
            'unauthorized',
            f'This ACME account can no longer place orders (status: {account.status})',
            401,
        )
    if account.device_attestation:
        # Registered without external account binding, for device certificates of the ACME server alone
        return proxy_error('unauthorized', 'A device account orders device certificates only', 403)
    # EAB domain scope, reported as a single rejectedIdentifier (no compound here).
    eab_cred = acme_service.get_bound_eab_credential(requester_account_id)
    if eab_cred is not None:
        refused = [i['value'] for i in identifiers if not eab_cred.allows_identifier(i)]
        if refused:
            return proxy_error(
                'rejectedIdentifier',
                "Identifiers not allowed by this account's external account binding: "
                + ', '.join(refused),
                400,
            )

    try:  # malformed dates and upstream failures are mapped below
        not_before, not_after = (parse_order_time(payload.get(field), field)
                                 for field in ('notBefore', 'notAfter'))

        replaces = payload.get('replaces')
        if replaces is not None and (
            not isinstance(replaces, str) or ari.parse_certid(replaces) is None
        ):
            return proxy_error("malformed", "Invalid replacement certificate identifier")

        # Bind the order to its owner so finalize can reject cross-account use.
        client_thumbprint = _requester_identity()[1]

        svc = get_proxy_service(slug)
        order_data, order_id = svc.new_order(
            identifiers,
            not_before=not_before,
            not_after=not_after,
            client_thumbprint=client_thumbprint,
            replaces=replaces,
            profile=payload.get('profile'),
        )

        order_url = f"{_proxy_base_url(slug)}/order/{order_id}"
        resp = proxy_response(order_data, 201)
        resp.headers['Location'] = order_url
        return resp

    except ProxyDns01OnlyError as e:
        return proxy_error('unsupportedIdentifier', str(e), 400)
    except ProxySingleTxtValueError as e:
        return proxy_error('rejectedIdentifier', str(e), 400)
    except ProxyInvalidProfileError as e:
        return proxy_error('invalidProfile', str(e), 400)
    except ValueError as e:
        return proxy_error("malformed", str(e))
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except UpstreamProblem as e:
        return upstream_problem_error(e)
    except RuntimeError as e:
        logger.warning(f"ACME proxy new-order: {e}")
        return proxy_error("serverInternal", "Failed to create order", 500)
    except Exception as e:
        logger.error(f"ACME proxy new-order error: {e}")
        detail = str(e)
        if "No DNS provider" in detail:
            return proxy_error("serverInternal", detail)
        return proxy_error("serverInternal", "Internal server error", 500)


@_dual_route('/authz/<authz_id>', methods=['POST'], endpoint='proxy_authz')
def authz(authz_id, slug=None):
    """Get authorization (RFC 8555 §7.5) — POST-as-GET, or deactivate it (§7.5.2)"""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    deactivate = isinstance(payload, dict) and payload.get('status') == 'deactivated'
    if not deactivate:
        err_resp = _require_empty_payload(payload)
        if err_resp:
            return err_resp

    requester_account_id, requester_thumbprint = _requester_identity(jwk)
    try:
        svc = get_proxy_service(slug)
        fetch = svc.deactivate_authz if deactivate else svc.get_authz
        result = fetch(authz_id,
                       requester_account_id=requester_account_id,
                       requester_thumbprint=requester_thumbprint)
        if not result:
            return proxy_error("malformed", "Authorization not found", 404)

        data, _ = result
        return _relay_retry_after(proxy_response(data), svc)
    except UpstreamProblem as e:
        return upstream_problem_error(e)
    except PermissionError as e:
        return proxy_error("unauthorized", str(e), 403)
    except ProxyResourceNotFoundError as e:
        return proxy_error("malformed", str(e), 404)
    except ProxyDns01OnlyError as e:
        return proxy_error('malformed', str(e), 400)
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except RuntimeError as e:
        logger.warning(f"ACME proxy authz: {e}")
        return proxy_error("serverInternal", "Failed to retrieve authorization", 500)
    except Exception as e:
        logger.error(f"ACME proxy authz error: {e}")
        return proxy_error("serverInternal", "Internal server error", 500)


@_dual_route('/challenge/<chall_id>', methods=['POST'], endpoint='proxy_challenge')
def challenge(chall_id, slug=None):
    """Respond to challenge (RFC 8555 §7.5.1)"""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    requester_account_id, requester_thumbprint = _requester_identity(jwk)
    try:
        svc = get_proxy_service(slug)
        data, link_header = svc.respond_challenge(chall_id,
                                                  requester_account_id=requester_account_id,
                                                  requester_thumbprint=requester_thumbprint)
        resp = proxy_response(data)
        if link_header:
            resp.headers['Link'] = link_header
        return _relay_retry_after(resp, svc)
    except UpstreamProblem as e:
        return upstream_problem_error(e)
    except PermissionError as e:
        return proxy_error("unauthorized", str(e), 403)
    except ProxyResourceNotFoundError as e:
        return proxy_error("malformed", str(e), 404)
    except ProxyDns01OnlyError as e:
        return proxy_error('malformed', str(e), 400)
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except ProxyChallengeIdentifierError as e:
        logger.error(f"ACME proxy challenge: {e}")
        return proxy_error("serverInternal", str(e), 500)
    except RuntimeError as e:
        logger.warning(f"ACME proxy challenge: {e}")
        return proxy_error("serverInternal", "Failed to respond to challenge", 500)
    except Exception as e:
        logger.error(f"ACME proxy challenge error: {e}")
        return proxy_error("serverInternal", "Internal server error", 500)


@_dual_route('/order/<order_id>', methods=['POST'], endpoint='proxy_get_order')
def get_order(order_id, slug=None):
    """Get order status (RFC 8555 §7.4) — POST-as-GET"""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    err_resp = _require_empty_payload(payload)
    if err_resp:
        return err_resp

    requester_account_id, requester_thumbprint = _requester_identity(jwk)
    try:
        svc = get_proxy_service(slug)
        data = svc.get_order(order_id,
                             requester_account_id=requester_account_id,
                             requester_thumbprint=requester_thumbprint)
        order_url = f"{_proxy_base_url(slug)}/order/{order_id}"
        resp = proxy_response(data)
        resp.headers['Location'] = order_url
        return _relay_retry_after(resp, svc)
    except UpstreamProblem as e:
        return upstream_problem_error(e)
    except PermissionError as e:
        return proxy_error("unauthorized", str(e), 403)
    except ProxyResourceNotFoundError as e:
        return proxy_error("malformed", str(e), 404)
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except Exception as e:
        logger.error(f"ACME proxy get-order error: {e}")
        return proxy_error("serverInternal", "Internal server error", 500)


@_dual_route('/order/<order_id>/finalize', methods=['POST'], endpoint='proxy_finalize')
def finalize(order_id, slug=None):
    """Finalize order with CSR (RFC 8555 §7.4)"""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    # Ownership binding — mirrors new-order. The helper never raises;
    # finalize_order() fails closed when the order carries owner info but no
    # requester identity could be derived.
    requester_account_id, requester_thumbprint = _requester_identity(jwk)
    if not requester_account_id and not requester_thumbprint:
        logger.warning("ACME proxy finalize: no requester identity from verified JWS")

    if not isinstance(payload, dict):
        return proxy_error("malformed", _NOT_AN_OBJECT)
    try:
        csr_b64 = payload.get('csr')
        if not csr_b64:
            return proxy_error("malformed", "Missing 'csr' in payload")

        try:
            csr_obj = decode_csr_b64(csr_b64)
        except ValueError as exc:
            return proxy_error("malformed", str(exc))
        csr_pem = csr_obj.public_bytes(serialization.Encoding.PEM).decode()

        svc = get_proxy_service(slug)
        data = svc.finalize_order(
            order_id,
            csr_pem,
            requester_account_id=requester_account_id,
            requester_thumbprint=requester_thumbprint,
        )

        order_url = f"{_proxy_base_url(slug)}/order/{order_id}"
        resp = proxy_response(data)
        resp.headers['Location'] = order_url
        return _relay_retry_after(resp, svc)
    except UpstreamProblem as e:
        return upstream_problem_error(e)
    except PermissionError as e:
        return proxy_error("unauthorized", str(e), 403)
    except ProxyResourceNotFoundError as e:
        return proxy_error("malformed", str(e), 404)
    except ProxyOrderNotReadyError as e:
        return proxy_error("orderNotReady", str(e), 403)
    except ProxyBadCsrError as e:
        return proxy_error("badCSR", str(e), 400)
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except Exception as e:
        logger.error(f"ACME proxy finalize error: {e}")
        return proxy_error("serverInternal", "Internal server error", 500)


@_dual_route('/cert/<cert_id>', methods=['POST'], endpoint='proxy_cert')
def cert(cert_id, slug=None):
    """Download certificate (RFC 8555 §7.4.2) — POST-as-GET"""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    err_resp = _require_empty_payload(payload)
    if err_resp:
        return err_resp

    requester_account_id, requester_thumbprint = _requester_identity(jwk)
    try:
        svc = get_proxy_service(slug)
        content, content_type, link_header = svc.get_certificate(cert_id,
                                                                 requester_account_id=requester_account_id,
                                                                 requester_thumbprint=requester_thumbprint)

        resp = make_response(content, 200)
        resp.headers['Content-Type'] = content_type
        resp.headers['Replay-Nonce'] = _get_nonce()
        resp.headers['Cache-Control'] = 'no-store'
        if link_header:
            resp.headers['Link'] = link_header
        return resp
    except UpstreamProblem as e:
        return upstream_problem_error(e)
    except PermissionError as e:
        return proxy_error("unauthorized", str(e), 403)
    except ProxyResourceNotFoundError as e:
        return proxy_error("malformed", str(e), 404)
    except ValueError as e:
        return proxy_error("malformed", str(e), 400)
    except ProxyEndpointNotConfiguredError as e:
        return proxy_error("malformed", str(e), 404)
    except Exception as e:
        logger.error(f"ACME proxy cert error: {e}")
        return proxy_error("serverInternal", "Internal server error", 500)


@_dual_route('/renewal-info/<path:certid>', methods=['GET'], endpoint='proxy_renewal_info')
def renewal_info(certid, slug=None):
    """ACME Renewal Information (ARI) — RFC 9773 §4.2.

    Unauthenticated GET. A certificate issued through the proxy gets the
    window of the upstream CA that issued it, with its Retry-After; the
    local window is served when that CA announces no renewalInfo, gives no
    usable answer, or the certificate is revoked here.
    """
    parsed = ari.parse_certid(certid)
    if parsed is None:
        return proxy_error('malformed', 'Malformed certificate identifier', 400)

    aki_hex, serial_int = parsed
    rows = ari.find_certificates(aki_hex, serial_int)
    if not rows:
        return proxy_error('malformed', 'Unknown certificate', 404)
    # Each proxy download stores the certificate again: a revocation may be on any row
    cert = ari.renewal_row(rows)

    relayed = None if cert.revoked else _upstream_renewal_info(rows, slug)
    if relayed:
        data, retry_after = relayed
    else:
        data, retry_after = (ari.build_renewal_info(cert, ari.configured_renew_before_days()),
                             ari.RETRY_AFTER_SECONDS)
    resp = make_response(jsonify(data), 200)
    resp.headers['Content-Type'] = 'application/json'
    resp.headers['Retry-After'] = str(retry_after)
    resp.headers['Cache-Control'] = f'public, max-age={retry_after}'
    return resp


def _upstream_renewal_info(rows, slug):
    """RenewalInfo of the upstream CA account that issued the certificate stored as ``rows``
    through the proxy, else None; asked with the certID of the stored certificate, DER serial
    bytes included (RFC 9773 §4.1)."""
    order = (AcmeClientOrder.query
             .filter(AcmeClientOrder.is_proxy_order.is_(True),
                     AcmeClientOrder.certificate_id.in_([row.id for row in rows]))
             .order_by(AcmeClientOrder.id.desc()).first())
    if order is None or not order.acme_client_account_id:
        return None
    cert = next(row for row in rows if row.id == order.certificate_id)
    try:
        certid = AcmeClientService.certificate_identifier(cert)
        svc = AcmeProxyService(_proxy_base_url(slug), account_id=order.acme_client_account_id)
        return svc.upstream_renewal_info(certid)
    except Exception as exc:  # the local window still answers
        logger.warning("ACME proxy renewalInfo relay skipped for certificate %s: %s", cert.id, exc)
        return None


@_dual_route('/revoke-cert', methods=['POST'], endpoint='proxy_revoke_cert')
def revoke_cert(slug=None):
    """Revoke a proxy-issued certificate upstream (RFC 8555 §7.6)."""
    is_valid, payload, jwk, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)
    if not isinstance(payload, dict) or 'certificate' not in payload:
        return proxy_error("malformed", "Missing 'certificate' in payload")

    try:
        reason = AcmeClientService.validate_revocation_reason(payload.get('reason', 0))
    except ValueError:
        return proxy_error("badRevocationReason",
                           "Revocation reason must be an integer from 0 to 10, excluding 7 and 8", 400)
    try:
        cert_der = _decode_b64url(payload['certificate'])
        cert_obj = x509.load_der_x509_certificate(cert_der)
    except ValueError as exc:
        logger.warning(f"ACME proxy revoke-cert malformed request: {exc}")
        return proxy_error("malformed", "Invalid certificate or reason", 400)

    try:
        svc = get_proxy_service(slug)
        cert = _resolve_proxy_certificate(cert_obj, svc.account.id)
        if cert is None:
            return proxy_error("malformed", "Certificate not found", 404)

        orders = _revocation_orders(cert.id, svc.account.id)
        if not orders:
            return proxy_error("unauthorized", "Certificate is not managed by this proxy", 403)

        protected = _request_protected_header()
        requester_account_id = _kid_account_id(protected)
        authorized = bool(
            requester_account_id and any(
                order.account_id == requester_account_id for order in orders
            )
        )
        if not authorized and jwk:
            requester_key = _jwk_public_key_der(jwk)
            certificate_key = cert_obj.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            authorized = requester_key == certificate_key
        if not authorized:
            return proxy_error(
                "unauthorized", "Not authorized to revoke this certificate", 403
            )

        upstream_response = svc.revoke_certificate(cert_obj, reason)
        status_code = upstream_response.status_code
        if not 200 <= status_code < 300:
            return upstream_problem_error(UpstreamProblem.from_response(upstream_response))

        from utils.revocation_reasons import REASON_BY_CODE, revocable
        local_reason = REASON_BY_CODE[reason]
        if revocable(cert, local_reason):  # a hold may be made final
            try:
                # RFC 8555 §7.6 revokes the certificate presented, not its related one
                CertificateService.revoke_certificate(
                    cert_id=cert.id,
                    reason=local_reason,
                    username='acme_proxy',
                    revoke_related=False,
                )
            except Exception as exc:
                logger.error(
                    "ACME proxy local revocation update failed for certificate %s: %s",
                    cert.id,
                    exc,
                )

        response = make_response('', status_code)
        del response.headers['Content-Type']  # RFC 8555 §7.6: no body, no media type
        response.headers['Replay-Nonce'] = _get_nonce()
        response.headers['Cache-Control'] = 'no-store'
        return response
    except ProxyEndpointNotConfiguredError as exc:
        return proxy_error("malformed", str(exc), 404)
    except Exception as exc:
        logger.error(f"ACME proxy revoke-cert error: {exc}")
        return proxy_error("serverInternal", "Certificate revocation failed", 500)


@_dual_route('/key-change', methods=['POST'], endpoint='proxy_key_change')
def key_change(slug=None):
    """Key change (RFC 8555 §7.3.5)"""
    is_valid, payload, _, err = verify_proxy_jws()
    if not is_valid:
        return proxy_error("malformed", err)

    logger.warning("ACME proxy key-change called but not implemented")
    return proxy_error("serverInternal", "Key change via proxy is not supported", 501)

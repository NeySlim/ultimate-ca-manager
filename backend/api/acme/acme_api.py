"""
ACME Protocol API Endpoints (RFC 8555)
Implements the ACME server endpoints for automated certificate management
"""
from flask import Blueprint, g, has_request_context, request, jsonify, make_response
import json
import base64
from typing import Dict, Any, Tuple, Optional

from models import db, CA, Certificate
from services.acme import AcmeService, ari, domain_match
from services.acme.account_requests import (
    AccountRequestError,
    apply_account_update,
    parse_new_account,
    closed_account_detail,
    consume_eab,
    require_valid_account,
)
from services.acme.devices.identifier import loggable as loggable_identifier
from services.acme.caa_identities import directory_caa_identities
from services.acme.mixins.issuance import SERVER_FAILURE_DETAIL
from api.acme.routing_problems import refuse_large_body
from services.acme.jws_problems import BAD_NONCE, UNKNOWN_ACCOUNT, jws_problem
from models.acme_models import (
    AcmeAccount,
    AcmeAuthorization,
    AcmeChallenge,
    AcmeOrder,
)
from config.settings import Config
import logging
import re
from utils.datetime_utils import utc_now
from utils.acme_public_url import get_acme_public_origin, get_acme_expected_urls
from utils.signature_check import LARGE_EXPONENT, MAX_EXPONENT_BITS

logger = logging.getLogger(__name__)

# Create blueprint
acme_bp = Blueprint('acme', __name__, url_prefix='/acme')


def _audit_acme(action: str, *, resource_type: str, resource_id, details: str = '', success: bool = True) -> None:
    """Best-effort audit log for ACME server (RFC 8555) events.

    ACME has no UCM session — username is ``acme`` and ip_address is taken
    from the real ACME client (cert-manager pod, certbot, lego, ...) via the
    X-Forwarded-For chain so we can correlate reverse-proxied issuance.
    Failures are swallowed so audit issues never break the ACME flow.
    """
    try:
        from services.audit_service import AuditService
        # IP/UA are auto-captured by AuditService from the request context
        # via utils.trusted_proxy.client_ip() — only honors X-Forwarded-For
        # when the immediate peer is a configured trusted proxy.
        AuditService.log_action(
            username='acme',
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            details=details,
            success=success,
        )
    except Exception as audit_err:  # pragma: no cover - audit must never break ACME
        logger.warning(f"ACME audit log failed for {action}: {audit_err}")

# Note: ACME service is instantiated per-request (see get_acme_service)
# to avoid stale base_url issues behind reverse proxies or multi-hostname access.


def get_acme_service() -> AcmeService:
    """Get ACME service instance with per-request base URL.
    
    A new instance is created per call so base_url reflects the current
    request scheme/host. The service itself is stateless (DB-backed),
    so this is cheap and avoids stale base_url issues behind proxies
    or with multi-hostname access.
    """
    base_url = get_acme_public_origin(request)
    return AcmeService(base_url=base_url)


def index_link(service) -> str:
    """The Link to the directory this client uses (RFC 8555 §7.1): a device account has its own."""
    device = has_request_context() and (g.get('acme_device_account') or request.path.startswith('/acme/device/'))
    return f'<{service.base_url}/acme/{"device/" if device else ""}directory>;rel="index"'


def acme_response(data: Dict[str, Any], status_code: int = 200) -> Any:
    """Create ACME-compliant response with proper headers
    
    Args:
        data: Response data
        status_code: HTTP status code
        
    Returns:
        Flask Response object
    """
    service = get_acme_service()
    
    response = make_response(jsonify(data), status_code)
    response.headers['Content-Type'] = 'application/json'
    
    # Add Replay-Nonce header (required by ACME)
    response.headers['Replay-Nonce'] = service.generate_nonce()
    
    # Add Link header to directory
    response.headers['Link'] = index_link(service)
    
    # RFC 8555 §8: prevent caching of ACME responses
    response.headers['Cache-Control'] = 'no-store'
    
    return response


def acme_error(
    error_type: str,
    detail: str,
    status_code: int = 400,
    subproblems: Optional[list] = None,
) -> Any:
    """Create ACME error response per RFC 7807 (Problem Details).

    Args:
        error_type: ACME error type (e.g., 'malformed', 'unauthorized')
        detail: Human-readable error description
        status_code: HTTP status code
        subproblems: Identifier-specific ACME problems (RFC 8555 §6.7.1)

    Returns:
        Flask Response object with application/problem+json
    """
    service = get_acme_service()

    # Preserve the compact verify_jws return contract while emitting the
    # registered RFC 8555 problem types required for specific JWS failures.
    error_type, status_code = jws_problem(error_type, detail, status_code)

    error_data = {
        "type": f"urn:ietf:params:acme:error:{error_type}",
        "detail": detail,
        "status": status_code
    }
    if subproblems:
        error_data['subproblems'] = subproblems

    response = make_response(jsonify(error_data), status_code)
    response.headers['Content-Type'] = 'application/problem+json'
    response.headers['Replay-Nonce'] = service.generate_nonce()
    response.headers['Link'] = index_link(service)

    return response


@acme_bp.before_request
def _enforce_acme_enabled():
    """Turning ACME off in the settings turns the server off.

    The key was displayed, and read by the settings page and the dashboard
    tile; no endpoint under /acme consulted it.
    """
    from services.settings_registry import effective
    if effective('acme.enabled'):
        return None
    response = make_response(jsonify({
        'type': 'urn:ietf:params:acme:error:serverInternal',
        'detail': 'ACME is disabled on this server',
        'status': 503,
    }), 503)
    response.headers['Content-Type'] = 'application/problem+json'
    return response


@acme_bp.before_request
def require_jose_content_type():
    """Require the RFC 8555 media type for every JWS POST."""
    if request.method == 'POST' and request.mimetype != 'application/jose+json':
        return acme_error(
            'malformed',
            'POST requests must use Content-Type application/jose+json',
            415,
        )
    return None


acme_bp.before_request(refuse_large_body)


# Identifier syntax is judged in `services/acme/identifiers.py`, which the
# ACME proxy calls too: it takes the same unauthenticated `identifiers` array
# and used to forward it unexamined. Re-exported here because this module is
# where callers and tests have always imported it from.
from services.acme.identifiers import (  # noqa: E402
    MAX_ORDER_IDENTIFIERS,
    TOO_MANY_IDENTIFIERS,
    validate_acme_identifier,
)


def _identifier_subproblem(
    identifier: Any,
    error_type: str,
    detail: str,
) -> Dict[str, Any]:
    identifier_data = identifier if isinstance(identifier, dict) else {}
    return {
        'type': f'urn:ietf:params:acme:error:{error_type}',
        'detail': detail,
        'identifier': {
            'type': identifier_data.get('type'),
            'value': identifier_data.get('value'),
        },
    }


def _account_id_from_jws(jws_data: Dict[str, Any]) -> Optional[str]:
    """Extract account_id token from a JWS's protected header `kid`.
    
    Returns None if no kid present, kid is malformed, or jws_data is invalid.
    The caller must still verify the JWS signature via verify_jws() before
    trusting this value.
    """
    try:
        protected_b64 = jws_data.get('protected', '')
        if not protected_b64:
            return None
        protected_b64 += '=' * (-len(protected_b64) % 4)
        protected = json.loads(base64.urlsafe_b64decode(protected_b64).decode('utf-8'))
        kid = protected.get('kid', '')
        if not kid:
            return None
        return kid.rstrip('/').split('/')[-1] or None
    except Exception:
        return None


# RFC 8555 §6.2 explicit allowlist: forbid 'none' (RFC 7518 §3.6 attack) and
# any MAC-based algorithm. Asymmetric only.
# PS256/PS384/PS512 (RSA-PSS) intentionally excluded — UCM only validates
# RSASSA-PKCS1-v1_5 below; add here when PSS is wired.
ALLOWED_JWS_ALGS = frozenset({
    'RS256', 'RS384', 'RS512',
    'ES256', 'ES384', 'ES512',
})


_BASE64URL = re.compile(r'[A-Za-z0-9_-]+')


def _decode_jws_protected(protected_b64: str) -> Dict[str, Any]:
    """Decode a base64url JWS protected header. Raises on anything malformed."""
    padded = protected_b64 + '=' * (-len(protected_b64) % 4)
    return json.loads(base64.urlsafe_b64decode(padded).decode('utf-8'))


def _jws_url_error(protected: Dict[str, Any], expected_urls: list,
                   expected_url: str) -> Optional[str]:
    """RFC 8555 §6.4 — the signed ``url`` must be one UCM answers on."""
    if protected.get('url') not in expected_urls:
        return f"URL mismatch: expected {expected_url}, got {protected.get('url')}"
    return None


def _verify_jws_signature(protected: Dict[str, Any], signing_input: bytes,
                          signature_b64: str, key_to_verify: Optional[Dict],
                          expected_urls: list) -> Optional[str]:
    """Verify one JWS layer. Returns an error message, or None when it is good.

    Every JWS UCM accepts goes through here — the outer JWS of any ACME
    request and the inner JWS of a key-change alike. Keeping one gate is the
    point: the inner key-change JWS used to be verified by its own inline
    josepy calls, which skipped the algorithm allowlist and the key-type
    check, and compared its ``url`` against the canonical origin instead of
    the set of origins the outer JWS is allowed to use.

    Nonce handling stays with the caller: a nonce is consumed once, by the
    outer JWS, and an inner JWS carries none (RFC 8555 §7.3.5).
    """
    url_error = _jws_url_error(protected, expected_urls,
                               expected_urls[0] if expected_urls else '')
    if url_error:
        return url_error

    alg = protected.get('alg', '')
    if alg not in ALLOWED_JWS_ALGS:
        return f"Algorithm '{alg}' is not permitted (RFC 8555 §6.2)"

    if not isinstance(key_to_verify, dict):
        return f"Key is not a dict, it's a {type(key_to_verify)}"

    try:
        import josepy as jose
    except ImportError:
        logger.error("josepy library not installed. ACME JWS verification unavailable")
        return "JWS verification unavailable: josepy not installed"

    kty = key_to_verify.get('kty')
    try:
        if kty == 'RSA':
            public_key = jose.JWKRSA.json_loads(json.dumps(key_to_verify))
        elif kty == 'EC':
            public_key = jose.JWKEC.json_loads(json.dumps(key_to_verify))
        else:
            return f"Unsupported key type: {kty}"
    except Exception:
        return 'Invalid JWK: malformed public key parameters'
    if kty == 'RSA' and public_key.key.public_numbers().e.bit_length() > MAX_EXPONENT_BITS:
        return f'Invalid JWK: {LARGE_EXPONENT}'

    try:
        signature_bytes = base64.urlsafe_b64decode(
            signature_b64 + '=' * (-len(signature_b64) % 4))
    except Exception:
        return "Signature verification failed"

    if alg.startswith('RS'):  # RSA signatures (RS256, RS384, RS512)
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        hash_alg = {'RS256': hashes.SHA256, 'RS384': hashes.SHA384,
                    'RS512': hashes.SHA512}[alg]()
        try:
            public_key.key.verify(
                signature_bytes, signing_input, padding.PKCS1v15(), hash_alg)
        except Exception as e:
            logger.error(f"RSA signature verification failed: {e}")
            return "Signature verification failed"

    elif alg.startswith('ES'):  # EC signatures (ES256, ES384, ES512)
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, utils

        hash_alg, key_size, curve = {
            'ES256': (hashes.SHA256, 32, 'secp256r1'),
            'ES384': (hashes.SHA384, 48, 'secp384r1'),
            'ES512': (hashes.SHA512, 66, 'secp521r1'),
        }[alg]
        hash_alg = hash_alg()
        # Each ES alg names its curve, and its signature is R||S of exactly twice the
        # curve's size (RFC 7518 §3.4): a DER signature is not a JWS one
        if getattr(public_key.key, 'curve', None) is None or public_key.key.curve.name != curve:
            return f"Key curve does not match algorithm '{alg}' (RFC 7518 §3.4)"
        if len(signature_bytes) != 2 * key_size:
            return "Signature verification failed"
        try:
            r = int.from_bytes(signature_bytes[:key_size], 'big')
            s = int.from_bytes(signature_bytes[key_size:], 'big')
            der_signature = utils.encode_dss_signature(r, s)

            public_key.key.verify(der_signature, signing_input, ec.ECDSA(hash_alg))
        except Exception as e:
            logger.error(f"EC signature verification failed: {e}")
            return "Signature verification failed"
    else:
        return f"Unsupported signature algorithm: {alg}"

    return None


def verify_jws(jws_data: Dict[str, Any], expected_url: str, account_key: Optional[Dict] = None) -> Tuple[bool, Optional[Dict], Optional[Dict], Optional[str]]:
    """Verify JWS (JSON Web Signature) for ACME requests
    
    Args:
        jws_data: JWS object with protected, payload, signature
        expected_url: Expected URL in protected header
        account_key: Known account JWK for KID-based verification (optional)
        
    Returns:
        Tuple of (is_valid, payload_dict, jwk, error_message)
    """
    try:
        # Decode protected header (base64url)
        if 'protected' not in jws_data:
            return False, None, None, "Missing 'protected' field in JWS"
        
        protected_b64 = jws_data['protected']
        # Add padding if needed
        protected_b64 += '=' * (4 - len(protected_b64) % 4)
        protected_json = base64.urlsafe_b64decode(protected_b64).decode('utf-8')
        protected = json.loads(protected_json)
        
        # Verify URL matches expected (RFC 8555 §6.4). Besides the canonical
        # URL (public origin), the same path on the inbound request origin is
        # accepted so in-flight clients survive an acme_public_vhost change —
        # see get_acme_expected_urls.
        try:
            expected_urls = get_acme_expected_urls(request, expected_url)
        except RuntimeError:
            expected_urls = [expected_url]  # no request context (unit tests)
        url_error = _jws_url_error(protected, expected_urls, expected_url)
        if url_error:
            return False, None, None, url_error

        # Verify nonce
        # RFC 8555 §6.5: an absent nonce is badNonce; one outside base64url is malformed
        nonce = protected.get('nonce')
        if not nonce:
            return False, None, None, BAD_NONCE
        if not isinstance(nonce, str) or not _BASE64URL.fullmatch(nonce):
            return False, None, None, "Nonce is not base64url-encoded (RFC 8555 §6.5.1)"
        
        service = get_acme_service()
        if not service.validate_nonce(nonce):
            return False, None, None, BAD_NONCE
        
        # Get JWK or KID
        jwk = protected.get('jwk')
        kid = protected.get('kid')

        if not jwk and not kid:
            return False, None, None, "Must provide either 'jwk' or 'kid' in protected header"
        # RFC 8555 §6.2: 'jwk' and 'kid' are mutually exclusive
        if jwk and kid:
            return False, None, None, "'jwk' and 'kid' are mutually exclusive"

        # Reject a forbidden algorithm before doing any more work. The shared
        # gate below checks it again; this only keeps the error specific for a
        # request that is malformed in more than one way.
        alg_early = protected.get('alg', '')
        if alg_early not in ALLOWED_JWS_ALGS:
            return False, None, None, f"Algorithm '{alg_early}' is not permitted (RFC 8555 §6.2)"

        # Decode payload
        if 'payload' not in jws_data:
            return False, None, None, "Missing 'payload' field in JWS"
        
        payload_b64 = jws_data['payload']
        if payload_b64:  # Payload can be empty string for some requests
            payload_b64 += '=' * (4 - len(payload_b64) % 4)
            payload_json = base64.urlsafe_b64decode(payload_b64).decode('utf-8')
            payload = json.loads(payload_json) if payload_json else {}
        else:
            payload = {}
        # Every ACME request payload is a JSON object (RFC 8555 §7)
        if not isinstance(payload, dict):
            return False, None, None, "JWS payload must be a JSON object"
        
        # Resolve the key this layer is signed with, then hand it to the
        # shared gate (algorithm allowlist, key type, signature).
        try:
            key_to_verify = None
            account = None
            if jwk:
                # New account - JWK in protected header
                key_to_verify = jwk
            elif kid:
                if account_key:
                    # Existing account - use stored account key
                    key_to_verify = account_key
                else:
                    # KID provided — look up account to get key
                    try:
                        # Extract account ID from KID URL (account_id is a string token, not numeric)
                        acct_id = kid.rstrip('/').split('/')[-1]
                        account = AcmeAccount.query.filter_by(account_id=acct_id).first()
                        if not account:
                            return False, None, None, UNKNOWN_ACCOUNT
                        key_to_verify = json.loads(account.jwk) if isinstance(account.jwk, str) else account.jwk
                    except (ValueError, TypeError):
                        return False, None, None, "Invalid KID format"

            if not key_to_verify:
                return False, None, None, "No key available for verification"

            signing_input = (jws_data['protected'] + '.' + jws_data['payload']).encode('utf-8')
            error = _verify_jws_signature(
                protected, signing_input, jws_data.get('signature', ''),
                key_to_verify, expected_urls,
            )
            if error:
                return False, None, None, error
            # RFC 8555 §7.3.6: a closed account proves its key, then is refused
            if account is not None and account.status != 'valid':
                return False, None, None, closed_account_detail(account)

            if account is not None and account.device_attestation and has_request_context():
                g.acme_device_account = True

            # Signature valid!
            return True, payload, jwk, None

        except Exception as e:
            logger.error(f"Signature verification error: {e}")
            return False, None, None, "Signature verification error"
        
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in JWS: {e}")
        return False, None, None, "Invalid JSON in JWS"
    except Exception as e:
        logger.error(f"JWS verification error: {e}")
        return False, None, None, "JWS verification error"


# ==================== ACME Directory ====================

@acme_bp.route('/directory', methods=['GET'])
def directory():
    """ACME directory endpoint (RFC 8555 Section 7.1.1)
    
    Returns available ACME endpoints and metadata
    """
    service = get_acme_service()
    
    directory_data = service.get_directory()
    
    # Check if EAB is required
    from models import SystemConfig
    eab_config = SystemConfig.query.filter_by(key='acme_eab_required').first()
    eab_required = (eab_config.value if eab_config else 'false').lower() == 'true'
    
    # Add metadata
    from services.acme import terms
    directory_data['meta'] = {
        **terms.directory_meta(service.base_url),
        'website': 'https://github.com/NeySlim/ultimate-ca-manager',
        'caaIdentities': directory_caa_identities(request),
        'externalAccountRequired': eab_required
    }

    # ACME Profiles Extension (draft-ietf-acme-profiles): advertise the
    # selectable issuance profiles, only when the operator configured some.
    from services.acme import profiles as acme_profiles
    advertised_profiles = acme_profiles.directory_meta()
    if advertised_profiles:
        directory_data['meta']['profiles'] = advertised_profiles
    
    return acme_response(directory_data)


@acme_bp.route('/terms', methods=['GET'])
def terms_of_service():
    """Serve ACME Terms of Service content (RFC 8555 Section 7.1.1).
    
    Returns the terms of the ACME settings, rendered as HTML.
    Format: plain text with paragraph breaks (double newline).
    """
    from services.acme import terms

    held = terms.terms_of_service()
    title, body = held['title'], held['body']
    
    # Render body: paragraphs separated by double newline,
    # auto-linkify URLs and email addresses
    paragraphs = []
    if body:
        for block in body.split('\n\n'):
            block = block.strip()
            if block:
                # Escape HTML to prevent XSS. Quotes must be escaped too:
                # the autolink below interpolates into a double-quoted href,
                # and an unescaped quote in the URL breaks out of the
                # attribute (same flaw the admin preview had).
                block = (block.replace('&', '&amp;').replace('<', '&lt;')
                         .replace('>', '&gt;').replace('"', '&quot;')
                         .replace("'", '&#x27;'))
                # Auto-linkify URLs (after escaping; quotes can no longer
                # appear raw, and the class excludes them defensively)
                block = re.sub(
                    r'(https?://[^\s<>()"\']+)',
                    r'<a href="\1" target="_blank" rel="noopener">\1</a>',
                    block
                )
                # Convert single newlines within paragraph to <br>
                block = block.replace('\n', '<br>')
                paragraphs.append(block)
    
    title_html = title.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    updated = utc_now().strftime('%B %d, %Y')
    paragraphs_html = ''.join(f'<p>{p}</p>' for p in paragraphs)
    title_html_tag = f'<h1>{title_html}</h1>' if title_html else ''

    html = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title_html if title_html else 'Terms of Service'}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:800px;margin:0 auto;padding:2rem;background:#f5f5f5;color:#1a1a1a}}
h1{{font-size:1.8rem;margin-bottom:.5rem}}
p,li{{line-height:1.7;margin-bottom:1rem}}
a{{color:#2563eb}}
.updated{{font-size:.85rem;color:#666;margin-bottom:1.5rem}}
</style></head>
<body>
{title_html_tag}
<div class="updated">Last updated: {updated}</div>
{paragraphs_html}
</body></html>"""
    
    response = make_response(html, 200)
    response.headers['Content-Type'] = 'text/html; charset=utf-8'
    return response


# ==================== Nonce Management ====================

@acme_bp.route('/new-nonce', methods=['GET', 'HEAD'])
def new_nonce():
    """Generate new nonce (RFC 8555 Section 7.2)
    
    Returns empty response with Replay-Nonce header
    """
    service = get_acme_service()
    nonce = service.generate_nonce()

    # RFC 8555 §7.2: HEAD answers 200, GET 204; §7.1: every resource links the directory
    response = make_response('', 200 if request.method == 'HEAD' else 204)
    response.headers['Replay-Nonce'] = nonce
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Link'] = index_link(service)
    
    return response


# ==================== Account Management ====================

@acme_bp.route('/new-account', methods=['POST'])
def new_account():
    """Create or retrieve account (RFC 8555 Section 7.3)"""
    return register_account('/acme/new-account')


def register_account(path: str, device: bool = False):
    """newAccount of the directory serving *path*. A known key gets its account back unchanged by
    either directory; *device* marks a new account as one that orders device certificates only.
    
    Request body (JWS):
        {
            "protected": {...},
            "payload": {
                "termsOfServiceAgreed": true,
                "contact": ["mailto:admin@example.com"]
            },
            "signature": "..."
        }
    """
    service = get_acme_service()
    
    try:
        # Parse JWS (JSON Web Signature). force=True so we accept
        # application/jose+json (RFC 8555 §6.2). silent=True so empty/
        # invalid body returns None instead of raising 500.
        jws_data = request.get_json(force=True, silent=True)

        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body must be JWS')
        
        # Verify JWS
        expected_url = f"{service.base_url}{path}"
        is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
        
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        if not jwk:
            return acme_error('malformed', 'JWK required in protected header for new-account')
        
        try:
            fields = parse_new_account(payload)
        except AccountRequestError as e:
            return acme_error(e.error_type, e.detail, e.status)
        contact = fields['contact']
        terms_agreed = fields['terms_of_service_agreed']

        # RFC 8555 §7.3.1: a known key gets its account back before any EAB
        # check, and onlyReturnExisting never creates one.
        thumbprint = service._compute_jwk_thumbprint(jwk)
        existing = AcmeAccount.query.filter_by(jwk_thumbprint=thumbprint).first()
        if existing or fields['only_return_existing']:
            if not existing:
                return acme_error('accountDoesNotExist', 'Account does not exist', 400)
            try:
                require_valid_account(existing)
            except AccountRequestError as e:
                return acme_error(e.error_type, e.detail, e.status)
            account_url = f"{service.base_url}/acme/acct/{existing.account_id}"
            response_data = {
                "status": existing.status,
                "contact": existing.contact_list,
                "termsOfServiceAgreed": existing.terms_of_service_agreed,
                "orders": f"{account_url}/orders"
            }
            response = acme_response(response_data, 200)
            response.headers['Location'] = account_url
            return response
        
        # Validate EAB if required (RFC 8555 §7.3.4)
        eab_data = fields['external_account_binding']
        from models import SystemConfig
        eab_config = SystemConfig.query.filter_by(key='acme_eab_required').first()
        eab_required = (eab_config.value if eab_config else 'false').lower() == 'true'
        if device:
            # Its directory advertises externalAccountRequired false: the attestation is the proof
            eab_required = False
            if eab_data:
                return acme_error('malformed', 'The device directory takes no external account binding')
        
        if eab_required and not eab_data:
            return acme_error('externalAccountRequired', 'External account binding required')
        
        if eab_data:
            outer_protected = json.loads(base64.urlsafe_b64decode(
                jws_data['protected'] + '=' * (-len(jws_data['protected']) % 4)
            ))
            eab_valid, eab_error = service.validate_eab(
                eab_data,
                jwk,
                outer_protected.get('url'),
            )
            if not eab_valid:
                return acme_error('malformed', f'Invalid external account binding: {eab_error}')

        # Create or retrieve account
        account, is_new = service.create_account(
            jwk=jwk,
            contact=contact,
            terms_of_service_agreed=terms_agreed,
            device_attestation=device,
        )
        if not is_new:
            try:
                require_valid_account(account)
            except AccountRequestError as e:
                return acme_error(e.error_type, e.detail, e.status)

        # Consume the EAB only after account creation committed.
        if eab_data and is_new:
            try:
                consume_eab(service, eab_data, account)
            except AccountRequestError as e:
                return acme_error(e.error_type, e.detail, e.status)
        
        # Build response
        account_url = f"{service.base_url}/acme/acct/{account.account_id}"
        
        response_data = {
            "status": account.status,
            "contact": account.contact_list,
            "termsOfServiceAgreed": account.terms_of_service_agreed,
            "orders": f"{account_url}/orders"
        }
        # RFC 8555 §7.3.4: the new account echoes the binding it was created with
        if eab_data and is_new:
            response_data["externalAccountBinding"] = eab_data
        
        response = acme_response(response_data, 201 if is_new else 200)
        response.headers['Location'] = account_url

        if is_new:
            _audit_acme(
                'acme.account.register',
                resource_type='acme_account',
                resource_id=account.account_id,
                details=f"contact={','.join(contact) if contact else '(none)'} eab={'yes' if eab_data else 'no'}"
                        + (' device attestation' if device else ''),
            )

        return response
        
    except Exception as e:
        logger.error(f"ACME new-account error: {e}")
        return acme_error('serverInternal', 'Internal server error', 500)


@acme_bp.route('/acct/<account_id>', methods=['POST'])
def account_info(account_id: str):
    """Get/update account information (RFC 8555 Section 7.3.1-7.3.2)"""
    service = get_acme_service()
    
    account = service.get_account_by_kid(account_id)
    
    if not account:
        return acme_error('accountDoesNotExist', 'Account not found', 404)
    
    # Verify JWS — RFC 8555 §6.3 requires POST-as-GET for read operations too
    jws_data = request.get_json(force=True, silent=True)
    if not isinstance(jws_data, dict) or not jws_data:
        return acme_error('malformed', 'Request body must be JWS')
    
    expected_url = f"{service.base_url}/acme/acct/{account_id}"
    is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
    if not is_valid:
        return acme_error('malformed', f'Invalid JWS: {error}')
    
    # Verify the JWS was signed by this account's key — kid in JWS must match URL
    request_account_id = _account_id_from_jws(jws_data)
    if request_account_id != account_id:
        return acme_error('unauthorized', 'JWS signed by different account than URL', 403)
    
    # Contact update and deactivation (RFC 8555 §7.3.2, §7.3.6)
    try:
        changed = apply_account_update(account, payload)
    except AccountRequestError as e:
        db.session.rollback()
        return acme_error(e.error_type, e.detail, e.status)
    if changed:
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to update account: {e}")
            return acme_error('serverInternal', 'Failed to update account', 500)
    
    account_url = f"{service.base_url}/acme/acct/{account.account_id}"
    
    response_data = {
        "status": account.status,
        "contact": account.contact_list,
        "termsOfServiceAgreed": account.terms_of_service_agreed,
        "orders": f"{account_url}/orders"
    }
    
    response = acme_response(response_data)
    response.headers['Location'] = account_url
    
    return response


@acme_bp.route('/acct/<account_id>/orders', methods=['POST'])
def account_orders(account_id: str):
    """List account orders (RFC 8555 §7.1.2.1)"""
    service = get_acme_service()
    
    account = service.get_account_by_kid(account_id)
    if not account:
        return acme_error('accountDoesNotExist', 'Account not found', 404)
    
    # Verify JWS (POST-as-GET) — required, never optional
    jws_data = request.get_json(force=True, silent=True)
    if not isinstance(jws_data, dict) or not jws_data:
        return acme_error('malformed', 'Request body must be JWS')
    
    expected_url = f"{service.base_url}/acme/acct/{account_id}/orders"
    is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
    if not is_valid:
        return acme_error('malformed', f'Invalid JWS: {error}')
    
    # POST-as-GET: payload must be empty (RFC 8555 §6.3)
    if payload:
        return acme_error('malformed', 'POST-as-GET must have empty payload')
    
    # Verify ownership — JWS kid must match URL account_id
    request_account_id = _account_id_from_jws(jws_data)
    if request_account_id != account_id:
        return acme_error('unauthorized', 'JWS signed by different account than URL', 403)
    
    # Get orders for this account
    orders = AcmeOrder.query.filter_by(account_id=account_id).order_by(
        AcmeOrder.created_at.desc()
    ).all()
    
    order_urls = [
        f"{service.base_url}/acme/order/{order.order_id}"
        for order in orders
    ]
    
    response_data = {
        "orders": order_urls
    }
    
    return acme_response(response_data)


# ==================== Order Management ====================

@acme_bp.route('/new-authz', methods=['POST'])
def new_authz():
    """Pre-authorization for identifiers (RFC 8555 §7.4.1)
    
    Allows clients to pre-authorize identifiers before placing an order.
    """
    service = get_acme_service()
    
    try:
        jws_data = request.get_json(force=True, silent=True)
        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body required')
        
        expected_url = f"{service.base_url}/acme/new-authz"
        is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        # Must use kid (account required)
        protected = json.loads(base64.urlsafe_b64decode(jws_data['protected'] + '=='))
        kid = protected.get('kid', '')
        account_id = kid.split('/')[-1] if kid else None
        
        if not account_id:
            return acme_error('malformed', 'Account kid required')
        
        account = service.get_account_by_kid(account_id)
        if not account:
            return acme_error('accountDoesNotExist', 'Account not found', 404)
        
        if account.device_attestation:
            return acme_error('unauthorized', 'A device account orders device certificates only: '
                              'it has no pre-authorization', 403)

        # Validate identifier (RFC 8555 DNS + RFC 8738 IP)
        identifier = payload.get('identifier')
        ok, err_type, err_detail = validate_acme_identifier(identifier)
        if not ok:
            return acme_error(err_type, err_detail)

        # Accounts registered through EAB inherit the credential's domain scope.
        eab_cred = service.get_bound_eab_credential(account_id)
        if eab_cred is not None and not eab_cred.allows_identifier(identifier):
            return acme_error(
                'rejectedIdentifier',
                f"Identifier {identifier.get('value')} is not allowed by this account's "
                "external account binding",
            )

        auth = service.create_pre_authorization(account_id, identifier)
        
        authz_url = f"{service.base_url}/acme/authz/{auth.authorization_id}"
        
        # Build challenges
        challenges = []
        for challenge in auth.challenges:
            challenges.append(_challenge_wire_dict(challenge, service, account_id))
        
        response_data = {
            "status": auth.status,
            "identifier": auth.identifier_obj,
            "challenges": challenges,
            "expires": auth.expires.isoformat() + 'Z'
        }
        
        if auth.wildcard:
            response_data["wildcard"] = True
        
        response = acme_response(response_data, status_code=201)
        response.headers['Location'] = authz_url
        
        return response
        
    except Exception as e:
        logger.error(f"newAuthz error: {e}", exc_info=True)
        return acme_error('serverInternal', 'Internal server error', 500)


def _order_wire_dict(service, order) -> Dict[str, Any]:
    """The RFC 8555 §7.1.3 order object, the same for newOrder, a read and finalize."""
    order_url = f"{service.base_url}/acme/order/{order.order_id}"
    data = {
        "status": order.status,
        "expires": order.expires.isoformat() + 'Z',
        "identifiers": json.loads(order.identifiers),
        "authorizations": [
            f"{service.base_url}/acme/authz/{auth.authorization_id}"
            for auth in order.authorizations
        ],
        "finalize": f"{order_url}/finalize",
    }
    if order.not_before:
        data["notBefore"] = order.not_before.isoformat() + 'Z'
    if order.not_after:
        data["notAfter"] = order.not_after.isoformat() + 'Z'
    # RFC 9773 §5: an accepted replaces is reflected in every order object
    if order.replaces:
        data["replaces"] = order.replaces
    if order.profile:
        data["profile"] = order.profile
    if order.error and order.status == 'invalid':
        data["error"] = json.loads(order.error) if isinstance(order.error, str) else order.error
    if order.certificate_url:
        data["certificate"] = order.certificate_url
    return data


def _cabf_order_refusal(service, identifiers, not_before, not_after):
    """A CA in CA/Browser Forum mode refuses at newOrder the names and dates it would refuse at
    finalize: rejectedIdentifier per name (RFC 8555 6.7.1), malformed for the dates; None otherwise."""
    ca = service.order_issuing_ca(identifiers)
    if ca is None or not ca.cabf_mode:
        return None
    from services.cabf import names, schedule
    from services.cabf.issuance import SUBSCRIBER_NOT_BEFORE_WINDOW
    from utils.datetime_utils import utc_now
    subproblems = []
    for identifier in identifiers:
        found = names.identifier_violations(identifier)
        if found:
            subproblems.append(_identifier_subproblem(identifier, 'rejectedIdentifier', '; '.join(map(str, found))))
    if subproblems:
        if len(subproblems) == 1:
            return acme_error('rejectedIdentifier', subproblems[0]['detail'], subproblems=subproblems)
        return acme_error('compound', 'Identifiers are refused by the CA/Browser Forum mode of the issuing CA',
                          subproblems=subproblems)
    now = utc_now()
    if not_before is not None and abs(not_before - now) > SUBSCRIBER_NOT_BEFORE_WINDOW:
        return acme_error('malformed', 'BR 7.1.2.7: notBefore is within 48 hours of the signature')
    if not_after is not None:
        # Without notBefore the certificate starts backdated, as sign_csr signs it
        from utils.datetime_utils import CERT_NOT_BEFORE_SKEW
        limit = schedule.validity_excess(not_before or now - CERT_NOT_BEFORE_SKEW, not_after, now)
        if limit is not None:
            return acme_error('malformed', f'BR 6.3.2: a certificate issued today lasts at most {limit} days, '
                                           'notBefore and notAfter included')
    return None


def accepted_replaces(payload, account_id):
    """``(replaces, None)`` as the order records it, or ``(None, problem)`` (RFC 9773 §5)."""
    replaces = payload.get('replaces')
    if replaces is None:
        return None, None
    if not isinstance(replaces, str) or ari.parse_certid(replaces) is None:
        return None, acme_error('malformed', 'Malformed replacement certificate identifier')
    # The replaced certificate must be one this account holds. If the certid points at another
    # account's cert (or an unknown one), the order is processed as if `replaces` were omitted:
    # otherwise account A could flip the ARI window of account B's certificate to the past.
    # Dropping (vs hard 400) keeps interop with clients that cite a cert UCM can't link.
    if not ari.certid_is_owned_by_account(replaces, account_id):
        logger.info("ACME newOrder: ignoring 'replaces' certid not owned by account %s", account_id)
        return None, None
    if ari.has_valid_replacement(replaces):
        # A certificate may be replaced once
        return None, acme_error('alreadyReplaced',
                                'The certificate named by "replaces" has already been replaced', 409)
    return replaces, None


@acme_bp.route('/new-order', methods=['POST'])
def new_order():
    """Create new certificate order (RFC 8555 Section 7.4)
    
    Request payload:
        {
            "identifiers": [
                {"type": "dns", "value": "example.com"},
                {"type": "dns", "value": "*.example.com"}
            ],
            "notBefore": "2024-01-01T00:00:00Z",  # optional
            "notAfter": "2025-01-01T00:00:00Z"     # optional
        }
    """
    service = get_acme_service()
    
    try:
        jws_data = request.get_json(force=True, silent=True)
        
        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body must be JWS')
        
        # Verify JWS
        expected_url = f"{service.base_url}/acme/new-order"
        is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
        
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        # Extract account from protected header (need to re-decode for kid)
        protected_b64 = jws_data.get('protected', '')
        protected_b64 += '=' * (4 - len(protected_b64) % 4)
        protected_json = base64.urlsafe_b64decode(protected_b64).decode()
        protected = json.loads(protected_json)
        
        # Get account ID from kid (Key ID)
        kid = protected.get('kid', '')
        account_id = kid.split('/')[-1] if kid else None
        
        if not account_id:
            return acme_error('malformed', 'Account kid required in protected header')
        
        # Verify account exists
        account = service.get_account_by_kid(account_id)
        if not account:
            return acme_error('accountDoesNotExist', 'Account not found', 404)
        
        # Extract order details from payload
        identifiers = payload.get('identifiers', [])
        if not identifiers:
            return acme_error('malformed', 'At least one identifier required')
        
        if not isinstance(identifiers, list):
            return acme_error('malformed', 'Identifiers must be an array')
        if len(identifiers) > MAX_ORDER_IDENTIFIERS:
            return acme_error('malformed', TOO_MANY_IDENTIFIERS)

        if account.device_attestation:
            from api.acme.device_api import new_device_order
            return new_device_order(service, account, payload)

        # RFC 8555 §6.7.1: validate every identifier and report each
        # independent failure instead of stopping at the first one.
        identifier_errors = []
        for identifier in identifiers:
            ok, err_type, err_detail = validate_acme_identifier(identifier)
            if not ok:
                identifier_errors.append(_identifier_subproblem(
                    identifier, err_type, err_detail
                ))
        if identifier_errors:
            primary_type = (
                'compound' if len(identifier_errors) > 1
                else identifier_errors[0]['type'].rsplit(':', 1)[-1]
            )
            detail = (
                'Multiple identifiers could not be accepted'
                if len(identifier_errors) > 1
                else identifier_errors[0]['detail']
            )
            return acme_error(
                primary_type,
                detail,
                subproblems=identifier_errors,
            )

        wildcard_denied = domain_match.wildcard_refused(identifiers)
        if wildcard_denied:
            subproblems = [
                _identifier_subproblem({'type': 'dns', 'value': value}, 'rejectedIdentifier',
                                       'Wildcard certificates are not allowed for this domain')
                for value in wildcard_denied
            ]
            return acme_error(
                'rejectedIdentifier' if len(subproblems) == 1 else 'compound',
                subproblems[0]['detail'] if len(subproblems) == 1
                else 'Wildcard certificates are not allowed for these domains',
                subproblems=subproblems,
            )

        # EAB domain scope: every refused identifier is reported in one response.
        eab_cred = service.get_bound_eab_credential(account_id)
        if eab_cred is not None:
            refused = [i for i in identifiers if not eab_cred.allows_identifier(i)]
            if refused:
                values = [i.get('value') for i in refused]
                _audit_acme(
                    'acme.order.rejected_eab_domains',
                    resource_type='acme_account',
                    resource_id=account_id,
                    details=f"EAB kid={eab_cred.kid} rejected identifiers: {', '.join(values)}",
                    success=False,
                )
                subproblems = [
                    _identifier_subproblem(
                        i, 'rejectedIdentifier',
                        f"Identifier {i.get('value')} is not allowed by this account's "
                        "external account binding",
                    )
                    for i in refused
                ]
                if len(subproblems) == 1:
                    return acme_error('rejectedIdentifier', subproblems[0]['detail'],
                                      subproblems=subproblems)
                return acme_error(
                    'compound',
                    'Identifiers are not allowed by this account\'s external account binding',
                    subproblems=subproblems,
                )

        replaces, refused = accepted_replaces(payload, account_id)
        if refused is not None:
            return refused

        # RFC 9773 §5 allows (MAY) replacement orders to bypass rate limits; the
        # quotas of an EAB count every certificate issued, renewals included.

        # ACME Profiles Extension: an explicitly requested profile must be one
        # the directory advertises, else the order is refused (a silent
        # fallback would issue under a policy the client did not ask for).
        from services.acme import profiles as acme_profiles
        profile = payload.get('profile')
        if profile is not None:
            if not isinstance(profile, str) or not acme_profiles.is_known(profile):
                return acme_error(
                    'invalidProfile',
                    'The requested certificate profile is not offered by this server',
                )
        else:
            # The server selects the default profile and says so in the order
            # (draft-ietf-acme-profiles), so finalize no longer depends on
            # whatever the default is by then
            profile = acme_profiles.get_default_profile() or None

        # RFC 8555 §7.4: the requested dates are issued as asked, or refused
        from services.acme.requested_validity import (
            RequestedValidityError, parse_order_time, window_error,
        )
        try:
            not_before = parse_order_time(payload.get('notBefore'), 'notBefore')
            not_after = parse_order_time(payload.get('notAfter'), 'notAfter')
        except RequestedValidityError as e:
            return acme_error('malformed', str(e))
        refusal = window_error(not_before, not_after,
                               acme_profiles.issuance_params(profile)['validity_seconds'],
                               at_order=True)
        if refusal:
            return acme_error('malformed', refusal)
        refused = _cabf_order_refusal(service, identifiers, not_before, not_after)
        if refused is not None:
            return refused
        if eab_cred is not None:
            refused = _eab_order_refusal(service, eab_cred, identifiers, profile, account_id)
            if refused is not None:
                return refused

        # Create order
        order = service.create_order(
            account_id=account.account_id,
            identifiers=identifiers,
            not_before=not_before,
            not_after=not_after,
            replaces=replaces,
            profile=profile,
        )
        
        order_url = f"{service.base_url}/acme/order/{order.order_id}"
        response = acme_response(_order_wire_dict(service, order), 201)
        response.headers['Location'] = order_url

        _audit_acme(
            'acme.order.create',
            resource_type='acme_order',
            resource_id=order.order_id,
            details=f"account={account.account_id} identifiers={json.dumps(identifiers)}",
        )

        return response
        
    except Exception as e:
        logger.error(f"ACME new-order error: {e}")
        return acme_error('serverInternal', 'Internal server error', 500)


@acme_bp.route('/order/<order_id>', methods=['POST'])
def order_info(order_id: str):
    """Get order status (RFC 8555 Section 7.4) — POST-as-GET"""
    service = get_acme_service()
    
    # Verify JWS (POST-as-GET: empty payload)
    jws_data = request.get_json(force=True, silent=True)
    if not isinstance(jws_data, dict) or not jws_data:
        return acme_error('malformed', 'Request body must be JWS')

    expected_url = f"{service.base_url}/acme/order/{order_id}"
    is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
    if not is_valid:
        return acme_error('malformed', f'Invalid JWS: {error}')
    if payload or jws_data.get('payload') != '':
        return acme_error('malformed', 'POST-as-GET must have empty payload')

    request_account_id = _account_id_from_jws(jws_data)
    if not request_account_id:
        return acme_error('unauthorized', 'Account kid required', 403)
    
    order = service.get_order(order_id)
    
    if not order:
        return acme_error('malformed', 'Order not found', 404)
    
    # RFC 8555 §7.4: Server MUST verify the account owns the order
    if order.account_id != request_account_id:
        return acme_error('unauthorized', 'Order does not belong to this account', 403)

    service.expire_order_if_needed(order)
    from services.acme.approval import APPROVAL_RETRY_AFTER, held_by_approval
    held = held_by_approval(order)
    order_url = f"{service.base_url}/acme/order/{order.order_id}"
    response = acme_response(_order_wire_dict(service, order))
    response.headers['Location'] = order_url
    
    # Add Retry-After for pending/processing orders (RFC 8555 Section 7.4);
    # an order awaiting a human decision is read again less often
    if order.status in ('pending', 'processing'):
        response.headers['Retry-After'] = str(APPROVAL_RETRY_AFTER) if held else '3'
    
    return response


def rate_limited(detail: str, retry_after: int):
    """rateLimited with the seconds until the request may succeed (RFC 8555 §6.6)."""
    response = acme_error('rateLimited', detail, 429)
    response.headers['Retry-After'] = str(int(retry_after))
    return response


def _eab_order_refusal(service, cred, identifiers, profile, account_id):
    """The refusal of a new order by the account's EAB (#491): a validation type or a profile it
    does not allow is unauthorized (RFC 8555 §6.7), a quota already reached rateLimited (§6.6)."""
    from services.acme import eab_limits
    kind = eab_limits.order_validation_type(profile, service.order_issuing_ca(identifiers))
    detail = eab_limits.restriction_refusal(cred, profile, kind)
    if detail:
        _audit_acme('acme.order.rejected_eab_restriction', resource_type='acme_account',
                    resource_id=account_id, details=f'EAB kid={cred.kid}: {detail}', success=False)
        return acme_error('unauthorized', detail, 403)
    quota = eab_limits.quota_refusal(cred, kind)
    if quota is not None:
        _audit_acme('acme.order.rejected_eab_quota', resource_type='acme_account',
                    resource_id=account_id, details=f'EAB kid={cred.kid}: {quota.detail}', success=False)
        return rate_limited(quota.detail, quota.retry_after)
    return None


def _refuse_order(service, order, error_type: str, detail: str):
    """Answer a refusal of the order itself, which leaves it invalid (RFC 8555 §7.1.6)."""
    if not service.refuse_ready_order(order, error_type, detail):
        return acme_error('orderNotReady', f'Order status is {order.status}, must be ready', 403)
    _audit_acme('acme.order.finalize', resource_type='acme_order', resource_id=order.order_id,
                details=f'failed: {detail}', success=False)
    return acme_error(error_type, detail)


@acme_bp.route('/order/<order_id>/finalize', methods=['POST'])
def finalize_order(order_id: str):
    """Finalize order with CSR (RFC 8555 Section 7.4)"""
    service = get_acme_service()
    
    try:
        jws_data = request.get_json(force=True, silent=True)
        
        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body must be JWS')
        
        # Verify JWS
        expected_url = f"{service.base_url}/acme/order/{order_id}/finalize"
        is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
        
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        if not payload:
            return acme_error('malformed', 'Payload required for finalize')
        
        # Verify account ownership of the order — kid must match order's account
        request_account_id = _account_id_from_jws(jws_data)
        if not request_account_id:
            return acme_error('malformed', 'Account kid required')
        
        existing_order = service.get_order(order_id)
        if not existing_order:
            return acme_error('malformed', 'Order not found', 404)
        if existing_order.account_id != request_account_id:
            return acme_error('unauthorized', 'Order does not belong to this account', 403)
        
        # Extract CSR
        # Decode CSR (DER format in ACME), size-capped by the shared helper
        from cryptography.hazmat.primitives import serialization
        from utils.acme_csr import decode_csr_b64

        try:
            csr = decode_csr_b64(payload.get('csr', ''))
        except ValueError as exc:
            return acme_error('malformed', str(exc))
        csr_pem = csr.public_bytes(serialization.Encoding.PEM).decode()

        # RFC 8555 §7.4: an order or authorization past its expiry is not ready
        service.expire_order_if_needed(existing_order)
        if existing_order.status != 'ready':
            return acme_error(
                'orderNotReady',
                f'Order status is {existing_order.status}, must be ready',
                403,
            )

        # draft-ietf-acme-profiles: a profile withdrawn since newOrder is
        # refused, not silently replaced by the historical defaults; like any
        # refusal of the order itself, it leaves the order invalid
        from services.acme import profiles as acme_profiles
        if existing_order.profile and not acme_profiles.is_known(existing_order.profile):
            return _refuse_order(service, existing_order, 'invalidProfile',
                                 'The certificate profile of this order is no longer offered by this server')

        # RFC 8555 §7.4: what the CSR alone refuses answers badCSR and leaves
        # the order ready, judged before it is taken
        refusal = service.csr_refusal(existing_order, csr)
        if refusal:
            _audit_acme('acme.order.finalize', resource_type='acme_order', resource_id=order_id,
                        details=f'failed: {refusal}', success=False)
            return acme_error('badCSR', refusal)
        refusal = service.order_refusal(existing_order)
        if refusal:
            return _refuse_order(service, existing_order, 'rejectedIdentifier', refusal)

        # Persist the RFC 8555 processing transition before signing begins;
        # a concurrent finalize of the same order loses here
        if not service.begin_order_processing(existing_order):
            return acme_error(
                'orderNotReady',
                f'Order status is {existing_order.status}, must be ready',
                403,
            )
        service._finalizing_order_id = order_id
        try:
            success, error = service.finalize_order(order_id, csr_pem)
        except Exception as finalize_error:
            # RFC 8555 §7.1.6: an error once processing makes the order invalid; a CAA
            # denial is a refusal finalize_order returns, so an exception is the server's
            db.session.rollback()
            logger.exception("ACME finalize of order %s failed", order_id)
            service.invalidate_processing_order(order_id, 'serverInternal', SERVER_FAILURE_DETAIL)
            _audit_acme(
                'acme.order.finalize',
                resource_type='acme_order',
                resource_id=order_id,
                details=f'failed: {finalize_error}',
                success=False,
            )
            return acme_error('serverInternal', SERVER_FAILURE_DETAIL, 500)
        finally:
            service._finalizing_order_id = None

        if not success:
            # The refusal's type is the one finalize named (caa only from the CAA check),
            # never read from its text, which may name a `caa` domain label
            error_type = getattr(service, '_last_finalize_error_type', None) or 'badCSR'
            if error_type in ('badCSR', 'rateLimited'):
                # RFC 8555 §7.4: the client may finalize again with an amended CSR, or once the
                # EAB quota allows it (§6.6): nothing was issued
                service.reopen_order_after_bad_csr(order_id)
            else:
                # RFC 8555 §7.1.6; the cause of a server failure is for the
                # logs and the audit, not for the client
                service.invalidate_processing_order(
                    order_id, error_type, SERVER_FAILURE_DETAIL if error_type == 'serverInternal' else error)
            _audit_acme(
                'acme.order.finalize',
                resource_type='acme_order',
                resource_id=order_id,
                details=f"failed: {error}",
                success=False,
            )
            if error_type == 'serverInternal':
                return acme_error(error_type, SERVER_FAILURE_DETAIL, 500)
            if error_type == 'rateLimited':
                return rate_limited(error, getattr(service, '_last_finalize_retry_after', None) or 1)
            return acme_error(error_type, error, 403 if error_type == 'unauthorized' else 400)

        held = getattr(service, '_pending_approval', None)
        # Return updated order
        order = service.get_order(order_id)
        if held is not None:
            # RFC 8555 §7.4: the order stays processing while the approval is pending
            db.session.refresh(order)
        order_url = f"{service.base_url}/acme/order/{order.order_id}"

        _audit_acme(
            'acme.order.finalize',
            resource_type='acme_order',
            resource_id=order.order_id,
            details=f"status={order.status} cert={order.certificate_url or '(pending)'}",
        )
        
        response = acme_response(_order_wire_dict(service, order))
        response.headers['Location'] = order_url
        if held is not None:
            from services.acme.approval import APPROVAL_RETRY_AFTER
            response.headers['Retry-After'] = str(APPROVAL_RETRY_AFTER)
        
        return response
        
    except Exception as e:
        db.session.rollback()
        logger.exception("ACME finalize of order %s failed", order_id)
        _audit_acme('acme.order.finalize', resource_type='acme_order', resource_id=order_id,
                    details=f'failed: {e}', success=False)
        return acme_error('serverInternal', 'Internal server error', 500)


# ==================== Authorization & Challenge ====================

@acme_bp.route('/authz/<authorization_id>', methods=['POST'])
def authorization_info(authorization_id: str):
    """Get authorization status (RFC 8555 Section 7.5) — POST-as-GET, or
    deactivate it with {"status": "deactivated"} (Section 7.5.2)"""
    service = get_acme_service()
    
    # Verify JWS (POST-as-GET: empty payload)
    jws_data = request.get_json(force=True, silent=True)
    if not isinstance(jws_data, dict) or not jws_data:
        return acme_error('malformed', 'Request body must be JWS')

    expected_url = f"{service.base_url}/acme/authz/{authorization_id}"
    is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
    if not is_valid:
        return acme_error('malformed', f'Invalid JWS: {error}')
    deactivate = isinstance(payload, dict) and payload.get('status') == 'deactivated'
    if not deactivate and (payload or jws_data.get('payload') != ''):
        return acme_error('malformed', 'POST-as-GET must have empty payload')

    request_account_id = _account_id_from_jws(jws_data)
    if not request_account_id:
        return acme_error('unauthorized', 'Account kid required', 403)
    
    auth = AcmeAuthorization.query.filter_by(
        authorization_id=authorization_id
    ).first()
    
    if not auth:
        return acme_error('malformed', 'Authorization not found', 404)
    
    # RFC 8555 §7.5: verify account ownership (direct field or via parent order)
    auth_account = auth.account_id or (auth.order.account_id if auth.order else None)
    if auth_account != request_account_id:
        return acme_error('unauthorized', 'Authorization does not belong to this account', 403)

    service.expire_authorization_if_needed(auth)
    if deactivate:
        if auth.status not in ('pending', 'valid', 'deactivated'):
            return acme_error('malformed', f'Authorization is {auth.status}; only a '
                              'pending or valid authorization can be deactivated')
        service.deactivate_authorization(auth)

    # Build challenges list. On a valid authorization only the validated
    # challenge(s) are exposed (RFC 8555 §7.1.6; legacy rows may still carry
    # pending siblings created before deprovisioning existed) (#303).
    listed = auth.challenges
    if auth.status == 'valid':
        listed = [c for c in listed if c.status == 'valid']
    challenges = []
    for challenge in listed:
        challenges.append(_challenge_wire_dict(challenge, service, auth_account))
    
    response_data = {
        "status": auth.status,
        "identifier": auth.identifier_obj,
        "challenges": challenges,
        "expires": auth.expires.isoformat() + 'Z'
    }
    if auth.wildcard:
        response_data["wildcard"] = True
    
    response = acme_response(response_data)
    
    # Add Link header only when the authorization belongs to an order.
    if auth.order_id:
        order_url = f"{service.base_url}/acme/order/{auth.order_id}"
        response.headers.add('Link', f'<{order_url}>;rel="up"')
    
    return response


# dns-persist-01 (draft-ietf-acme-dns-persist-01) wire helper
def _challenge_wire_dict(challenge, service, account_id):
    """Serialize an AcmeChallenge for the wire.

    dns-persist-01 adds the account binding (``accounturi`` = this account's
    URL) and the issuer identities the DNS record may claim
    (``issuer-domain-names``).
    """
    data = {
        "type": challenge.type,
        "status": challenge.status,
        "url": challenge.url,
        "token": challenge.token,
    }
    if challenge.type == 'dns-persist-01':
        from services.acme import dns_persist
        from urllib.parse import urlparse
        data['accounturi'] = f"{service.base_url}/acme/acct/{account_id}"
        data['issuer-domain-names'] = dns_persist.get_issuer_domain_names(
            fallback_host=urlparse(service.base_url).hostname)
    if challenge.validated:
        data["validated"] = challenge.validated.isoformat() + 'Z'
    if challenge.error:
        data["error"] = json.loads(challenge.error)
    return data


@acme_bp.route('/challenge/<challenge_id>', methods=['POST'])
def respond_to_challenge(challenge_id: str):
    """Respond to challenge and trigger validation (RFC 8555 Section 7.5.1)"""
    service = get_acme_service()
    
    try:
        jws_data = request.get_json(force=True, silent=True)
        
        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body must be JWS')
        
        # Verify JWS
        # Challenge URLs use the challenge-specific URL, not a fixed pattern
        # Try to find the challenge first to get its URL for verification
        # % and _ of the path are characters, not LIKE wildcards (RFC 8555 7.5.1: the URL's resource)
        challenge = AcmeChallenge.query.filter(
            AcmeChallenge.url.endswith(f'/{challenge_id}', autoescape=True)
        ).first()
        if not challenge:
            challenge = AcmeChallenge.query.filter_by(challenge_id=challenge_id).first()
        
        if not challenge:
            return acme_error('malformed', 'Challenge not found', 404)
        
        expected_url = challenge.url or f"{service.base_url}/acme/challenge/{challenge_id}"
        is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
        
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        # Get account from KID
        protected_b64 = jws_data.get('protected', '')
        protected_b64 += '=' * (4 - len(protected_b64) % 4)
        protected_json = base64.urlsafe_b64decode(protected_b64).decode()
        protected = json.loads(protected_json)
        
        kid = protected.get('kid', '')
        account_id = kid.split('/')[-1] if kid else None
        
        account = service.get_account_by_kid(account_id)
        if not account:
            return acme_error('accountDoesNotExist', 'Account not found', 404)
        
        # Verify account owns this challenge (via authorization → order)
        challenge_account = None
        if challenge.authorization:
            challenge_account = challenge.authorization.account_id
            if not challenge_account and challenge.authorization.order:
                challenge_account = challenge.authorization.order.account_id
        if challenge_account and challenge_account != account.account_id:
            return acme_error('unauthorized', 'Challenge does not belong to this account', 403)

        # RFC 8555 §7.1.6: 'valid' and 'invalid' are terminal challenge states.
        # Re-POSTing to a settled challenge MUST NOT re-trigger validation —
        # otherwise an account could retry an 'invalid' challenge until it
        # passes, or force re-checks on an already-'valid' one. Return the
        # current state unchanged. Likewise refuse if the parent authorization
        # is no longer pending (expired / deactivated / revoked).
        # RFC 8555 §6.3, §7.5.1 (erratum 5729): an empty payload is a read; only a
        # response object asks for validation
        post_as_get = jws_data.get('payload') == ''

        authz = challenge.authorization
        # A lapsed pending authorization or order turns invalid before any validation (§7.1.6)
        if authz is not None:
            service.expire_authorization_if_needed(authz)
            if authz.order is not None:
                service.expire_order_if_needed(authz.order)
        if post_as_get or challenge.status in ('valid', 'invalid'):
            pass
        elif authz and authz.status != 'pending':
            return acme_error('malformed',
                              f'Authorization is {authz.status}, not pending', 403)
        # Trigger validation based on challenge type
        elif challenge.type == "http-01":
            service.validate_http01_challenge(challenge, account)
        elif challenge.type == "dns-01":
            service.validate_dns01_challenge(challenge, account)
        elif challenge.type == "dns-persist-01":
            service.validate_dns_persist01_challenge(challenge, account)
        elif challenge.type == "tls-alpn-01":
            service.validate_tls_alpn01_challenge(challenge, account)
        elif challenge.type == "device-attest-01":
            from api.acme.device_api import disabled_problem
            refused = disabled_problem()
            if refused is not None:
                return refused
            service.validate_device_attest01_challenge(challenge, account, (payload or {}).get('attObj'))
        else:
            return acme_error('malformed', f'Challenge type {challenge.type} not supported')

        # Audit only on terminal state transitions (avoids polling noise)
        if challenge.status in ('valid', 'invalid'):
            domain = challenge.authorization.identifier_value if challenge.authorization else '?'
            outcome = ''
            if challenge.type == 'device-attest-01':
                domain = loggable_identifier(domain)
                outcome = f" {json.loads(challenge.error)['detail']}" if challenge.error else ''
            _audit_acme(
                'acme.challenge.respond',
                resource_type='acme_challenge',
                resource_id=challenge.challenge_id,
                details=f"type={challenge.type} domain={domain} status={challenge.status} account={account.account_id}{outcome}",
                success=(challenge.status == 'valid'),
            )
        
        # Build response
        response_data = _challenge_wire_dict(challenge, service, account.account_id)
        
        response = acme_response(response_data)
        
        # Add Link header pointing to parent authorization (rel="up")
        authz_url = f"{service.base_url}/acme/authz/{challenge.authorization.authorization_id}"
        response.headers.add('Link', f'<{authz_url}>;rel="up"')
        
        return response
        
    except Exception as e:
        logger.error(f"ACME challenge error: {e}")
        return acme_error('serverInternal', 'Internal server error', 500)


# ==================== Certificate Download ====================

def _order_certificate_for_post_as_get(service, order_id, expected_url):
    """(Certificate, None) for an authenticated POST-as-GET on an order's certificate, else (None, error response)."""
    jws_data = request.get_json(force=True, silent=True)
    if not isinstance(jws_data, dict) or not jws_data:
        return None, acme_error('malformed', 'Request body must be JWS')

    is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
    if not is_valid:
        return None, acme_error('malformed', f'Invalid JWS: {error}')
    if payload or jws_data.get('payload') != '':
        return None, acme_error('malformed', 'POST-as-GET must have empty payload')

    request_account_id = _account_id_from_jws(jws_data)
    if not request_account_id:
        return None, acme_error('unauthorized', 'Account kid required', 403)

    order = service.get_order(order_id)
    if not order:
        return None, acme_error('malformed', 'Order not found', 404)
    if order.account_id != request_account_id:
        return None, acme_error('unauthorized', 'Certificate does not belong to this account', 403)
    if order.status != 'valid':
        return None, acme_error('orderNotReady', f'Order status is {order.status}, certificate not available', 403)
    if not order.certificate_id:
        return None, acme_error('serverInternal', 'Certificate not generated', 500)

    cert = db.session.get(Certificate, order.certificate_id)
    if not cert or not cert.crt:
        return None, acme_error('serverInternal', 'Certificate not found in database', 500)
    return cert, None


def _issuing_ca(cert):
    return CA.query.filter_by(refid=cert.caref).first() if cert.caref else None


def _certificate_chain_response(service, cert, variant, alternates=()):
    """The leaf and its issuing chain for *variant*; one Link rel="alternate" per other chain (RFC 8555 7.4.2)."""
    from utils.ca_chain import issuer_chain

    def wrapped(pem):
        pem = pem.decode('utf-8') if isinstance(pem, bytes) else pem
        if not pem.strip().startswith('-----BEGIN CERTIFICATE-----'):
            pem = f"-----BEGIN CERTIFICATE-----\n{pem}\n-----END CERTIFICATE-----"
        return pem.strip()

    chain_pems = [wrapped(base64.b64decode(cert.crt))]
    chain_pems += [wrapped(link.pem) for link in issuer_chain(_issuing_ca(cert), variant)]

    response = make_response('\n'.join(chain_pems) + '\n', 200)
    response.headers['Content-Type'] = 'application/pem-certificate-chain'
    response.headers['Replay-Nonce'] = service.generate_nonce()
    response.headers['Cache-Control'] = 'no-store'
    response.headers.add('Link', index_link(service))
    for alternate in alternates:
        response.headers.add('Link', f'<{alternate}>;rel="alternate"')
    return response


@acme_bp.route('/cert/<order_id>', methods=['POST'])
def download_certificate(order_id: str):
    """Download a certificate chain via authenticated POST-as-GET; the other chains are offered as alternates."""
    from utils.ca_chain import AUTO, chain_variants
    service = get_acme_service()
    cert, error = _order_certificate_for_post_as_get(service, order_id, f"{service.base_url}/acme/cert/{order_id}")
    if error:
        return error
    # Variant ids (primary, cross:<id>) are stable: they never depend on which chain is the default
    alternates = [f"{service.base_url}/acme/cert/{order_id}/alt/{v['id']}"
                  for v in chain_variants(_issuing_ca(cert)) if v['servable'] and not v['default']]
    return _certificate_chain_response(service, cert, AUTO, alternates)


@acme_bp.route('/cert/<order_id>/alt/<variant>', methods=['POST'])
def download_certificate_alternate(order_id: str, variant: str):
    """An alternate chain of an order's certificate (RFC 8555 7.4.2), same checks as the main route."""
    from utils.ca_chain import AUTO, ChainVariantError, chain_variants, parse_variant
    service = get_acme_service()
    cert, error = _order_certificate_for_post_as_get(
        service, order_id, f"{service.base_url}/acme/cert/{order_id}/alt/{variant}")
    if error:
        return error
    try:
        if parse_variant(variant) == AUTO:
            raise ChainVariantError('auto is not an alternate')
        offered = {v['id'] for v in chain_variants(_issuing_ca(cert)) if v['servable']}
        if variant not in offered:
            raise ChainVariantError('Chain variant not offered')
    except ChainVariantError:
        return acme_error('malformed', 'No such alternate chain', 404)
    return _certificate_chain_response(service, cert, variant)


# ==================== Certificate Revocation ====================

_JWS_CURVES = frozenset({'secp256r1', 'secp384r1', 'secp521r1'})


def _jws_incapable_key_label(cert_obj) -> Optional[str]:
    """Name of the certificate's key when it cannot sign an ACME JWS, None when it can."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from utils import key_algorithms
    try:
        key = cert_obj.public_key()
    except Exception:
        # A key type this build cannot load (SLH-DSA, ML-DSA without OpenSSL 3.5)
        oid = cert_obj.public_key_algorithm_oid
        info = key_algorithms.post_quantum_info(oid)
        return info.label if info is not None else oid.dotted_string
    if isinstance(key, rsa.RSAPublicKey):
        return None
    if isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name in _JWS_CURVES:
        return None
    label = key_algorithms.label_for_public_key(key) or key_algorithms.key_algo_for_public_key(key)
    return label if label != 'Unknown' else type(key).__name__


def _certificate_identifiers(cert_obj) -> set:
    """(type, value, wildcard) of every dNSName and iPAddress, and of a CN outside them."""
    import ipaddress
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    idents = set()

    def dns(value):
        value = value.lower().rstrip('.')
        wildcard = value.startswith('*.')
        idents.add(('dns', value[2:] if wildcard else value, wildcard))

    try:
        san = cert_obj.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        san = []
    for name in san:
        if isinstance(name, x509.DNSName):
            dns(name.value)
        elif isinstance(name, x509.IPAddress):
            idents.add(('ip', str(name.value), False))
    for attr in cert_obj.subject.get_attributes_for_oid(NameOID.COMMON_NAME):
        try:
            idents.add(('ip', str(ipaddress.ip_address(str(attr.value))), False))
        except ValueError:
            dns(str(attr.value))
    return idents


def _device_certificate_identifiers(cert_obj) -> set:
    """The permanent-identifier of a device certificate, when it carries it: its CN and other
    names are the administrator's, no ACME authorization proves them."""
    from cryptography import x509
    from services.acme.devices.identifier import TYPE, identifier_of
    try:
        san = cert_obj.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return set()
    return {(TYPE, value, False) for value in map(identifier_of, san) if value is not None}


def _is_device_certificate(cert) -> bool:
    from models.acme_device import HOLDER_PREFIX
    return (cert.subject_holder or '').startswith(HOLDER_PREFIX)


def _holds_authorizations_for(account_id: str, cert_obj, device: bool = False) -> bool:
    """Whether the account holds a valid, unexpired authorization for each identifier, each proven by
    a challenge: an auto-approved name proves no control."""
    wanted = _device_certificate_identifiers(cert_obj) if device else _certificate_identifiers(cert_obj)
    if not wanted:
        return False
    held = set()
    rows = AcmeAuthorization.query.outerjoin(
        AcmeOrder, AcmeAuthorization.order_id == AcmeOrder.order_id,
    ).filter(
        (AcmeAuthorization.account_id == account_id)
        | (AcmeAuthorization.account_id.is_(None) & (AcmeOrder.account_id == account_id)),
        AcmeAuthorization.status == 'valid',
        AcmeAuthorization.expires > utc_now(),
        AcmeAuthorization.proven(),
    ).all()
    for row in rows:
        ident = row.identifier_obj
        value = str(ident.get('value', ''))
        if ident.get('type') == 'dns':
            value = value.lower().rstrip('.')
        held.add((ident.get('type'), value, bool(row.wildcard)))
    return wanted <= held


@acme_bp.route('/revoke-cert', methods=['POST'])
def revoke_cert():
    """Revoke certificate (RFC 8555 Section 7.6).
    
    Authorization (RFC 8555 §7.6):
      - JWS signed by an account that issued the cert (kid path), OR
      - JWS signed by the cert's own private key (jwk path, embedded JWK
        must match the cert's public key — proof of possession).
      - JWS signed by an account holding valid authorizations for every
        identifier of the certificate.
    """
    service = get_acme_service()
    
    try:
        jws_data = request.get_json(force=True, silent=True)
        
        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body must be JWS')
        
        expected_url = f"{service.base_url}/acme/revoke-cert"
        is_valid, payload, jwk, error = verify_jws(jws_data, expected_url)
        
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        if not payload:
            return acme_error('malformed', 'Payload required')
        
        # Extract certificate DER
        cert_b64 = payload.get('certificate', '')
        if not cert_b64:
            return acme_error('malformed', 'Certificate required in payload')
        
        reason = payload.get('reason', 0)  # RFC 5280 CRLReason
        if (
            isinstance(reason, bool)
            or not isinstance(reason, int)
            or reason < 0
            or reason > 10
            or reason in (7, 8)
        ):
            # 7 is unassigned, 8 (removeFromCRL) belongs to delta CRLs only (RFC 5280 §5.3.1)
            return acme_error(
                'badRevocationReason',
                'Revocation reason must be an integer from 0 to 10, excluding 7 and 8',
                400,
            )

        # Decode certificate
        try:
            cert_der = base64.urlsafe_b64decode(cert_b64 + '==')
        except Exception:
            return acme_error('malformed', 'Invalid base64 in certificate')
        
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives import serialization
        try:
            cert_obj = x509.load_der_x509_certificate(cert_der, default_backend())
        except Exception:
            return acme_error('malformed', 'Invalid certificate DER')
        
        # The row must hold this very certificate: a serial is public, and a
        # forged certificate reusing it would otherwise speak for the stored one
        from services.cert import issued_lookup
        serial_hex_lower = format(cert_obj.serial_number, 'x')
        rows = issued_lookup.find_stored_rows(cert_obj)
        if not rows:
            return acme_error('malformed', 'Certificate not found', 404)
        # Stored twice (ACME row and an imported copy): the row an order names is the one revoked
        cert = issued_lookup.acme_ordered_first(rows)[0]
        
        # A hold may be made final (RFC 5280 §5.2.4); anything else revoked stays as it is
        from utils.revocation_reasons import REASON_BY_CODE, revocable
        if not revocable(cert, REASON_BY_CODE.get(reason, 'unspecified')):
            return acme_error('alreadyRevoked', 'Certificate already revoked', 400)
        
        # Authorization check (RFC 8555 §7.6)
        authorized = False
        request_account_id = _account_id_from_jws(jws_data)
        
        if request_account_id:
            # kid path — verify the account issued this cert via an order
            from models.acme_models import AcmeOrder
            owning_order = AcmeOrder.query.filter_by(
                certificate_id=cert.id,
                account_id=request_account_id,
            ).first()
            if owning_order:
                authorized = True
            # RFC 8555 §7.6: so is an account holding authorizations for every identifier,
            # for a certificate this ACME server issued
            elif ((cert.source == 'acme'
                   or AcmeOrder.query.filter_by(certificate_id=cert.id).first() is not None)
                  and _holds_authorizations_for(request_account_id, cert_obj, _is_device_certificate(cert))):
                authorized = True
        
        if not authorized and jwk:
            # jwk path — embedded JWK must match cert's public key (proof of possession)
            try:
                import josepy as jose
                kty = jwk.get('kty')
                if kty == 'RSA':
                    jwk_obj = jose.JWKRSA.json_loads(json.dumps(jwk))
                elif kty == 'EC':
                    jwk_obj = jose.JWKEC.json_loads(json.dumps(jwk))
                else:
                    jwk_obj = None
                
                if jwk_obj is not None:
                    jwk_pub_der = jwk_obj.key.public_bytes(
                        encoding=serialization.Encoding.DER,
                        format=serialization.PublicFormat.SubjectPublicKeyInfo,
                    )
                    cert_pub_der = cert_obj.public_key().public_bytes(
                        encoding=serialization.Encoding.DER,
                        format=serialization.PublicFormat.SubjectPublicKeyInfo,
                    )
                    if jwk_pub_der == cert_pub_der:
                        authorized = True
            except Exception as e:
                logger.warning(f"ACME revoke jwk-path verification error: {e}")
        
        if not authorized:
            _audit_acme(
                'acme.cert.revoke',
                resource_type='certificate',
                resource_id=cert.id,
                details=f"unauthorized serial={serial_hex_lower} requester_account={request_account_id or '(jwk)'}",
                success=False,
            )
            # A key that cannot sign a JWS, on an ACME-ordered certificate: say who can revoke it
            label = None if request_account_id else _jws_incapable_key_label(cert_obj)
            if label is not None:
                from models.acme_models import AcmeOrder
                if AcmeOrder.query.filter_by(certificate_id=cert.id).first() is not None:
                    return acme_error(
                        'unauthorized',
                        f"This certificate's key ({label}) cannot sign an ACME request "
                        '(RSA, EC P-256, P-384 and P-521 only); revoke it with the account '
                        'that ordered it', 403)
            return acme_error('unauthorized', 'Not authorized to revoke this certificate', 403)

        # RFC 8555 §7.6: a reason the issuing CA's CA/Browser Forum mode refuses (BR 7.2.2)
        from services.cabf.revocation import subscriber_reason_violations
        issuer = CA.query.filter_by(refid=cert.caref).first() if cert.caref else None
        refused = subscriber_reason_violations(issuer, REASON_BY_CODE.get(reason, 'unspecified'))
        if refused:
            return acme_error('badRevocationReason', '; '.join(str(v) for v in refused), 400)

        # A client cannot wait for a human decision: a revocation a policy
        # holds for approval is refused, and left to the CA operators
        try:
            from services.approval_gate import revocation_policy_for
            held_by = revocation_policy_for(cert)
        except Exception as e:
            logger.error(f"ACME revocation policy evaluation failed: {e}", exc_info=True)
            return acme_error('serverInternal', 'Revocation policy could not be evaluated', 500)
        if held_by is not None:
            _audit_acme(
                'acme.cert.revoke',
                resource_type='certificate',
                resource_id=cert.id,
                details=f"held serial={serial_hex_lower}: approval required by policy {held_by.name}",
                success=False)
            return acme_error('unauthorized',
                              f'Revoking this certificate requires approval per policy "{held_by.name}"; '
                              'ask the certificate authority operators to revoke it', 403)

        # Revoke certificate
        try:
            from services.cert_service import CertificateService
            # RFC 8555 §7.6 revokes the certificate presented, not its related one
            cert = CertificateService.revoke_certificate(
                cert_id=cert.id,
                reason=REASON_BY_CODE.get(reason, 'unspecified'),
                username='acme',
                revoke_related=False,
            )
        except Exception as e:
            logger.error(f"ACME revocation failed: {e}")
            # Before the audit: the revocation is staged in one transaction
            # and `_audit_acme` commits, so recording the refusal is what
            # revoked the certificate and published its serial.
            db.session.rollback()
            _audit_acme(
                'acme.cert.revoke',
                resource_type='certificate',
                resource_id=cert.id,
                details=f"failed serial={serial_hex_lower} reason={reason}: {e}",
                success=False,
            )
            return acme_error('serverInternal', 'Revocation failed', 500)

        # Obtained by UCM from an ACME CA: only that CA's answer reaches relying parties
        from services.acme.upstream_revocation import NOT_ACME, propagate_acme_revocation
        cert_id = cert.id
        upstream, _detail = propagate_acme_revocation(cert, REASON_BY_CODE.get(reason, 'unspecified'))
        _audit_acme(
            'acme.cert.revoke',
            resource_type='certificate',
            resource_id=cert_id,
            details=(f"serial={serial_hex_lower} reason={reason} account={request_account_id or '(jwk)'}"
                     + ('' if upstream == NOT_ACME else f' upstream={upstream}')),
        )

        # RFC 8555 §7.6: 200 without a body, hence no media type
        response = make_response('', 200)
        del response.headers['Content-Type']
        response.headers['Replay-Nonce'] = service.generate_nonce()
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Link'] = index_link(service)
        return response
        
    except Exception as e:
        logger.error(f"ACME revoke-cert error: {e}")
        return acme_error('serverInternal', 'Internal server error', 500)


# ==================== Key Change ====================

@acme_bp.route('/key-change', methods=['POST'])
def key_change():
    """Key change (RFC 8555 Section 7.3.5)"""
    service = get_acme_service()
    
    try:
        jws_data = request.get_json(force=True, silent=True)
        
        if not isinstance(jws_data, dict) or not jws_data:
            return acme_error('malformed', 'Request body must be JWS')
        
        expected_url = f"{service.base_url}/acme/key-change"
        # Outer JWS: signed with old key, identified by kid
        is_valid, outer_payload, _outer_jwk, error = verify_jws(jws_data, expected_url)
        
        if not is_valid:
            return acme_error('malformed', f'Invalid JWS: {error}')
        
        if not outer_payload or not isinstance(outer_payload, dict):
            return acme_error('malformed', 'Payload required (must be inner JWS)')
        
        # RFC 8555 §7.3.5: outer JWS payload IS an inner JWS object
        # {protected, payload, signature}, signed with the NEW key.
        if not all(k in outer_payload for k in ('protected', 'payload', 'signature')):
            return acme_error('malformed', 'Inner JWS missing required fields')
        
        # The outer JWS is verified, so its protected header is well-formed and
        # its url is one UCM answers on. Decode it once, here: the inner JWS is
        # tied to it, and the kid check further down needs it too.
        try:
            outer_protected = _decode_jws_protected(jws_data['protected'])
        except Exception as e:
            return acme_error('malformed', f'Invalid JWS protected header: {e}')
        outer_url = outer_protected.get('url')

        # Decode inner protected header to get the new JWK
        try:
            inner_protected_b64 = outer_payload['protected']
            inner_protected = _decode_jws_protected(inner_protected_b64)
        except Exception as e:
            return acme_error('malformed', f'Invalid inner JWS protected header: {e}')

        new_jwk = inner_protected.get('jwk')
        if not new_jwk:
            return acme_error('malformed', 'Inner JWS must contain jwk (new key)')

        # Inner JWS url must match outer (RFC 8555 §7.3.5). Comparing against
        # the outer's own url — not against the canonical one — is what ties
        # the two layers together: a client reaching UCM on the inbound origin
        # signs that origin in both layers, and the outer JWS already had to
        # be one of get_acme_expected_urls().
        if inner_protected.get('url') != outer_url:
            return acme_error('malformed', 'Inner JWS url does not match outer')

        # Verify the inner JWS through the same gate as every other JWS:
        # algorithm allowlist, RSA/EC keys only, real signature check. The
        # nonce is deliberately not re-validated — the outer JWS consumed it.
        inner_payload_b64 = outer_payload['payload']
        inner_error = _verify_jws_signature(
            inner_protected,
            f"{inner_protected_b64}.{inner_payload_b64}".encode('ascii'),
            outer_payload['signature'],
            new_jwk,
            [outer_url],
        )
        if inner_error:
            logger.error(f"key-change inner JWS verification failed: {inner_error}")
            return acme_error('malformed', f'Inner JWS verification failed: {inner_error}')

        # Decode inner payload — contains {"account": "...", "oldKey": {...}}
        try:
            inner_payload_b64_padded = inner_payload_b64 + '=' * (4 - len(inner_payload_b64) % 4)
            inner_payload = json.loads(base64.urlsafe_b64decode(inner_payload_b64_padded))
        except Exception as e:
            return acme_error('malformed', f'Invalid inner JWS payload: {e}')
        
        account_url = inner_payload.get('account', '')
        old_key = inner_payload.get('oldKey', {})
        
        account_id = account_url.rstrip('/').split('/')[-1] if account_url else None
        if not account_id:
            return acme_error('malformed', 'Inner payload missing account URL')
        
        # Verify the account in inner payload matches the kid in outer JWS
        outer_kid = outer_protected.get('kid', '')
        outer_account_id = outer_kid.rstrip('/').split('/')[-1] if outer_kid else None
        if outer_account_id != account_id:
            return acme_error('unauthorized', 'Account mismatch between outer kid and inner payload', 401)
        
        account = service.get_account_by_kid(account_id)
        if not account:
            return acme_error('accountDoesNotExist', 'Account not found', 404)
        
        # Verify oldKey matches account's current JWK
        current_jwk = json.loads(account.jwk) if isinstance(account.jwk, str) else account.jwk
        if not old_key or old_key != current_jwk:
            return acme_error('malformed', 'Old key does not match account key')
        
        # Verify new key differs from old key
        if new_jwk == current_jwk:
            return acme_error('malformed', 'New key must differ from old key')

        # RFC 8555 §7.3.5: reject if the new key already identifies another
        # account (keyConflict). Without this an attacker who compromised the
        # old key could collapse two accounts onto one key.
        new_thumbprint = service._compute_jwk_thumbprint(new_jwk)
        conflict = AcmeAccount.query.filter(
            AcmeAccount.jwk_thumbprint == new_thumbprint,
            AcmeAccount.account_id != account.account_id,
        ).first()
        if conflict:
            response = acme_error('malformed',
                                  'New key is already in use by another account', 409)
            # §7.3.5: the 409 SHOULD carry the URL of the account holding the key
            response.headers['Location'] = f"{service.base_url}/acme/acct/{conflict.account_id}"
            return response

        # Update account JWK
        try:
            account.jwk = json.dumps(new_jwk)
            account.jwk_thumbprint = new_thumbprint
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to update account key: {e}")
            _audit_acme(
                'acme.account.key_change',
                resource_type='acme_account',
                resource_id=account.account_id,
                details=f"failed: {e}",
                success=False,
            )
            return acme_error('serverInternal', 'Failed to update account key', 500)

        _audit_acme(
            'acme.account.key_change',
            resource_type='acme_account',
            resource_id=account.account_id,
            details='ACME account key rotated',
        )
        
        account_url_full = f"{service.base_url}/acme/acct/{account.account_id}"
        response_data = {
            "status": account.status,
            "contact": account.contact_list,
            "orders": f"{account_url_full}/orders"
        }
        
        response = acme_response(response_data)
        response.headers['Location'] = account_url_full
        return response
        
    except Exception as e:
        logger.error(f"ACME key-change error: {e}")
        return acme_error('serverInternal', 'Internal server error', 500)


# ==================== Health Check ====================

@acme_bp.route('/renewalInfo/<certid>', methods=['GET'])
def renewal_info(certid: str):
    """ACME Renewal Information (ARI) — RFC 9773 §4.2.

    Unauthenticated GET. Returns a suggestedWindow telling the client when
    to renew the certificate identified by ``certid``
    (base64url(AKI)."."base64url(serial)).
    """
    parsed = ari.parse_certid(certid)
    if parsed is None:
        return acme_error('malformed', 'Malformed certificate identifier', 400)

    aki_hex, serial_int = parsed
    rows = ari.find_certificates(aki_hex, serial_int)
    if not rows:
        return acme_error('malformed', 'Unknown certificate', 404)
    cert = ari.renewal_row(rows)

    data = ari.build_renewal_info(
        cert,
        ari.configured_renew_before_days(),
        replaced=ari.has_issued_replacement(certid),
    )
    response = make_response(jsonify(data), 200)
    response.headers['Content-Type'] = 'application/json'
    # ARI responses are cacheable (RFC 9773 §4.2); advise re-poll cadence.
    response.headers['Retry-After'] = str(ari.RETRY_AFTER_SECONDS)
    response.headers['Cache-Control'] = f'public, max-age={ari.RETRY_AFTER_SECONDS}'
    return response


@acme_bp.route('/health', methods=['GET'])
def health():
    """Health check endpoint (not part of ACME spec)"""
    return jsonify({
        "status": "healthy",
        "service": "ACME Server",
        "version": Config.APP_VERSION,
        "timestamp": utc_now().isoformat() + 'Z'
    })


# Export blueprint
__all__ = ['acme_bp']

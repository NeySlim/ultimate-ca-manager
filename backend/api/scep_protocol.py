"""
SCEP Protocol Routes
Implements RFC 8894 SCEP endpoints at /scep/pkiclient.exe
"""

import base64
import logging

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from flask import Blueprint, make_response, request
from sqlalchemy import or_

from fips_mode import FipsRestricted
from models import CA, SystemConfig, db
from services.scep.crypto_helpers import create_degenerate_pkcs7, create_signed_pkcs7
from services.scep.scep_service import SCEPService
from utils.signing_ca import chain_refusal
from utils.trusted_proxy import client_ip

logger = logging.getLogger(__name__)

bp = Blueprint('scep_protocol', __name__)

# Cap PKIOperation POST bodies. A real CSR + CMS envelope is comfortably under
# 32 KB; 1 MiB is a generous ceiling that still prevents trivial DoS by feeding
# us multi-megabyte garbage to ASN.1-parse.
MAX_PKI_BODY_BYTES = 1 * 1024 * 1024


def get_config(key, default=None):
    """Get config value from database"""
    config = SystemConfig.query.filter_by(key=key).first()
    return config.value if config else default


class Refusal(str):
    """A configuration-driven refusal, carrying the HTTP status the client gets."""
    status = 503

    def __new__(cls, reason, status=503):
        self = super().__new__(cls, reason)
        self.status = status
        return self


def _reject(reason):
    """Refuse to build a SCEP service, recording why.

    Every configuration-driven refusal below used to return silently, so a
    client whose request DID arrive and was turned away (CA offline, no private
    key, HSM-backed CA...) left no trace at all — indistinguishable in the log
    from a request that never reached the server. That ambiguity cost real
    troubleshooting time, so each refusal is now recorded with its reason.
    """
    logger.warning("SCEP request refused: %s", reason)
    return None, Refusal(reason, getattr(reason, 'status', 503))


def _resolve_profile(profile_slug):
    """Resolve a SCEP profile by URL slug. Returns (profile, error)."""
    from models import ScepProfile
    profile = ScepProfile.query.filter_by(url_slug=profile_slug).first()
    if not profile:
        return None, Refusal(f"Unknown SCEP profile {profile_slug!r}", 404)
    if not profile.enabled:
        return None, Refusal(f"SCEP profile {profile.name!r} is disabled", 503)
    return profile, None


def _profile_challenge_state(profile):
    """Per-profile challenge + expiry, using the global validity window."""
    challenge = profile.decrypted_challenge()
    if not challenge:
        return '', False
    try:
        validity_hours = int(get_config('scep_challenge_validity', '24'))
    except (TypeError, ValueError):
        validity_hours = 24
    generated_at = profile.challenge_generated_at
    if generated_at is None:
        return challenge, False
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    age_limit = generated_at + timedelta(hours=validity_hours)
    return challenge, utc_now() > age_limit


def get_scep_service(profile_slug=None, with_ra=False):
    """Get a configured SCEP service instance.

    Without ``profile_slug``: the global SystemConfig-based endpoint
    (unchanged pre-profiles behaviour). With a slug: the named profile's CA,
    challenge, approval policy and template (issue #228). *with_ra*: a profile
    with ``ra_enabled`` serves its RA certificate (#481), refused when none can.
    """
    # Get SCEP configuration
    enabled = get_config('scep_enabled', 'true') == 'true'
    if not enabled:
        return _reject("SCEP is disabled")

    profile = None
    if profile_slug is not None:
        profile, error = _resolve_profile(profile_slug)
        if error:
            return _reject(error)
        ca = CA.query.filter_by(refid=profile.ca_refid).first()
        if not ca:
            return _reject(
                f"CA for SCEP profile {profile.name!r} not found "
                f"(ca_refid={profile.ca_refid!r})"
            )
    else:
        ca_id = get_config('scep_ca_id')
        if not ca_id:
            return _reject("No CA configured for SCEP")

        # Find CA
        try:
            ca = db.session.get(CA, int(ca_id))
            if not ca:
                ca = CA.query.filter_by(refid=ca_id).first()
        except (ValueError, TypeError):
            ca = CA.query.filter_by(refid=ca_id).first()

        if not ca:
            return _reject(f"Configured CA not found (scep_ca_id={ca_id!r})")

    if not ca.has_private_key:
        return _reject(f"CA {ca.descr!r} has no private key")

    if not ca.crt:
        return _reject(f"CA {ca.descr!r} is awaiting its certificate")

    if ca.offline:
        return _reject(f"CA {ca.descr!r} is offline; restore it before using it for SCEP")

    refusal = chain_refusal(ca, f"CA {ca.descr!r} is revoked and can no longer sign")
    if refusal:
        return _reject(refusal)

    # SCEP enrollment decrypts the client's PKCS#7 envelope with the CA's
    # RSA private key (RFC 8894 §3.4). HSM-resident signing keys do not
    # expose decryption in the current providers, so SCEP is not supported
    # for HSM-backed CAs. Local CAs work normally.
    if ca.uses_hsm:
        return _reject(
            f"CA {ca.descr!r} is HSM-backed: SCEP requires RSA envelope "
            "decryption, which is not available for HSM-resident keys"
        )

    # Get challenge password and auto-approve setting. An expired challenge is
    # passed through with the expiry flag rather than blanked: dropping it would
    # make the request look like a "no challenge configured" enrollment, which
    # is a *weaker* check (it falls through to the manual-approval path) instead
    # of the outright refusal an expired secret must produce.
    template = None
    intune_client = None
    if profile is not None:
        challenge, challenge_expired = _profile_challenge_state(profile)
        auto_approve = profile.auto_approve
        if profile.template_id:
            from models import CertificateTemplate
            template = db.session.get(CertificateTemplate, profile.template_id)
            if not template:
                return _reject(
                    f"Template for SCEP profile {profile.name!r} not found "
                    f"(template_id={profile.template_id})"
                )
        if challenge_expired:
            logger.warning(
                "SCEP: challenge password for profile %r expired; regenerate "
                "it to allow enrollment", profile.name
            )

        if profile.intune_enabled:
            try:
                from services.scep import intune_client as intune
                intune_client = intune.client_for_profile(profile)
            except Exception as e:
                return _reject(
                    f"SCEP profile {profile.name!r} has Intune validation "
                    f"enabled but its Entra app config is invalid: {e}"
                )
    else:
        from api.v2.scep import challenge_age_state
        challenge, challenge_expired, _expires_at = challenge_age_state(ca.id)
        auto_approve = get_config('scep_auto_approve', 'false') == 'true'

        if challenge_expired:
            logger.warning(
                "SCEP: challenge password for CA %s expired; regenerate it to "
                "allow enrollment", ca.id
            )

    try:
        service = SCEPService(
            ca_refid=ca.refid,
            challenge_password=challenge,
            auto_approve=auto_approve,
            challenge_expired=challenge_expired,
            template=template,
            intune_client=intune_client,
            profile_id=profile.id if profile is not None else None,
        )
    except FipsRestricted as e:
        return _reject(str(e))
    except Exception as e:
        logger.error(f"SCEP service init failed: {e}")
        return None, "SCEP service initialization failed"
    # After the FIPS refusal, which names the key more precisely
    if not str(ca.key_type).startswith('RSA'):
        return _reject(f"CA {ca.descr!r} key is {ca.key_type}: SCEP clients encrypt their request to an RSA key")
    if with_ra and profile is not None and profile.ra_enabled:
        from services.scep.ra_cert import RaUnavailable
        try:
            service.serve_ra(profile)
        except RaUnavailable as e:
            # The cause (CA offline, issuance error) stays in the log, not in the client's answer
            logger.warning("SCEP: %s", e)
            return _reject(f"SCEP profile {profile.name!r} has no RA certificate available")
    return service, None


def _scep_can_decrypt(ca):
    """SCEP decrypts the client's envelope with a local RSA key (RFC 8894 §3.4)."""
    return not ca.uses_hsm and str(ca.key_type).startswith('RSA')


@bp.route('/scep/pkiclient.exe', methods=['GET', 'POST'])
@bp.route('/scep/<profile_slug>/pkiclient.exe', methods=['GET', 'POST'])
def scep_endpoint(profile_slug=None):
    """
    Main SCEP endpoint - handles all SCEP operations

    Operations (via 'operation' query parameter):
    - GetCACaps: Get CA capabilities
    - GetCACert: Get CA certificate
    - PKIOperation: Certificate enrollment (GET=poll, POST=enroll)
    """
    # The plain HTTP protocol port passes SCEP through; serve it only on opt-in
    from protocol_http_server import NOT_SERVED_MESSAGE, PLAIN_HTTP_ENVIRON_KEY
    if request.environ.get(PLAIN_HTTP_ENVIRON_KEY) and get_config('scep_plain_http', 'false') != 'true':
        return make_error_response(NOT_SERVED_MESSAGE.decode(), 404)

    operation = request.args.get('operation', '')

    # Log every inbound request. Only failures were logged before, so a silent
    # log was ambiguous: it could mean "the device never reached us" or "it
    # reached us and succeeded". That distinction is the first thing needed when
    # a network appliance reports a generic enrollment failure.
    logger.info(
        "SCEP request: operation=%s method=%s profile=%s from=%s ua=%r",
        operation or '(none)', request.method, profile_slug or '(default)',
        client_ip(), request.headers.get('User-Agent', '')[:120],
    )

    if not operation:
        # RFC 8894 §4.3: a POST can only be PKIOperation; a bare GET gets the capabilities
        if request.method == 'POST':
            return handle_pki_operation(profile_slug)
        return handle_get_ca_caps(profile_slug)
    elif operation == 'GetCACaps':
        return handle_get_ca_caps(profile_slug)
    elif operation == 'GetCACert':
        return handle_get_ca_cert(profile_slug)
    elif operation == 'GetNextCACert':
        return handle_get_next_ca_cert(profile_slug)
    elif operation == 'PKIOperation':
        return handle_pki_operation(profile_slug)
    else:
        logger.warning("SCEP: unknown operation %r from %s", operation, client_ip())
        return make_error_response(f"Unknown operation: {operation}", 400)


def handle_get_ca_caps(profile_slug=None):
    """Handle GetCACaps operation - return implemented RFC 8894 capabilities."""
    # Capabilities are static, but a switched-off or unconfigured endpoint
    # must not advertise them: the same refusals as every other operation.
    _service, error = get_scep_service(profile_slug)
    if error:
        return refusal_response(error)
    # RFC 8894 §3.5.2 defines "AES" specifically as AES128-CBC. There is no
    # registered AES-256 capability keyword; support is inferred from requests.
    response = make_response("\n".join(SCEPService.CAPABILITIES))
    response.headers['Content-Type'] = 'text/plain'
    return response


def handle_get_ca_cert(profile_slug=None):
    """Handle GetCACert operation - return CA certificate (RFC 8894 §3.2)"""
    service, error = get_scep_service(profile_slug, with_ra=True)

    if error:
        return refusal_response(error)

    try:
        # Apple clients fail on application/x-x509-ca-ra-cert with error
        # -67731 (they look for dedicated RA certs that don't exist here), so
        # the single-cert response is the default even for intermediate CAs —
        # matching pre-2.200 behaviour. Set scep_getcacert_chain=true to
        # return the full chain as a degenerate PKCS#7 (RFC 8894 §4.2.1).
        chain_enabled = False
        try:
            from models import SystemConfig
            row = SystemConfig.query.filter_by(key='scep_getcacert_chain').first()
            chain_enabled = bool(row and str(row.value).lower() == 'true')
        except Exception:
            pass

        if service.ra_cert is not None:
            # A profile's RA (#481): the RA, then the CA up to the root, whatever the setting
            ca_data = create_degenerate_pkcs7([service.ra_cert, *service.get_ca_chain()])
            content_type = 'application/x-x509-ca-ra-cert'
        elif service.ca.caref and chain_enabled:
            ca_data = create_degenerate_pkcs7(service.get_ca_chain())
            content_type = 'application/x-x509-ca-ra-cert'
        else:
            ca_data = service.get_ca_cert()
            content_type = 'application/x-x509-ca-cert'

        response = make_response(ca_data)
        response.headers['Content-Type'] = content_type
        return response

    except Exception as e:
        logger.error(f"SCEP GetCACert error: {e}")
        return make_error_response("SCEP server error", 500)


def handle_get_next_ca_cert(profile_slug=None):
    """Handle GetNextCACert operation (RFC 8894 §4.7)

    Returns the next CA certificate for CA rollover scenarios.
    If the CA has a pending renewal certificate, return it in PKCS#7 format.
    Otherwise return 404 (no rollover in progress).
    """
    service, error = get_scep_service(profile_slug)

    if error:
        return refusal_response(error)

    try:
        next_cert = _rollover_certificate(service.ca, service.ca_cert)
        if next_cert is None:
            return make_error_response("No rollover CA certificate available", 404)

        # RFC 8894 §4.7.1 requires an outer SignedData signed by the current
        # CA. Its content is a degenerate certificates-only SignedData carrying
        # the rollover certificate.
        rollover_certs = create_degenerate_pkcs7([next_cert])
        signed_response = create_signed_pkcs7(
            rollover_certs,
            service.ca_key,
            service.ca_cert,
        )

        response = make_response(signed_response)
        response.headers['Content-Type'] = 'application/x-x509-next-ca-cert'
        return response

    except Exception as e:
        logger.error(f"SCEP GetNextCACert error: {e}")
        return make_error_response("SCEP server error", 500)


def _rollover_certificate(ca, ca_cert):
    """The current CA's successor: same parent and subject DN, usable for
    SCEP issuance, and taking over before the current certificate expires."""
    same_parent = (CA.caref == ca.caref) if ca.caref else or_(CA.caref.is_(None), CA.caref == '')
    best = None
    for candidate in CA.query.filter(same_parent, CA.id != ca.id).all():
        if (not candidate.crt or candidate.offline or candidate.revoked_in_chain
                or not candidate.has_private_key or not _scep_can_decrypt(candidate)):
            continue
        try:
            cert = x509.load_pem_x509_certificate(base64.b64decode(candidate.crt), default_backend())
        except Exception as e:
            logger.warning(f"SCEP rollover candidate {candidate.id} is invalid: {e}")
            continue
        if (cert.subject != ca_cert.subject
                or cert.not_valid_after_utc <= ca_cert.not_valid_after_utc
                or cert.not_valid_before_utc > ca_cert.not_valid_after_utc):
            continue
        if best is None or cert.not_valid_after_utc > best.not_valid_after_utc:
            best = cert
    return best


def handle_pki_operation(profile_slug=None):
    """Handle PKIOperation - certificate enrollment"""
    service, error = get_scep_service(profile_slug, with_ra=True)

    if error:
        return refusal_response(error)

    try:
        # Get PKCS#7 message from request
        if request.method == 'POST':
            # Reject oversized bodies up-front to avoid spending cycles parsing
            # multi-megabyte garbage.
            content_length = request.content_length or 0
            if content_length > MAX_PKI_BODY_BYTES:
                return make_error_response(
                    f"PKIOperation body exceeds {MAX_PKI_BODY_BYTES} bytes", 413
                )
            pkcs7_data = request.get_data(cache=False)
            if len(pkcs7_data) > MAX_PKI_BODY_BYTES:
                return make_error_response(
                    f"PKIOperation body exceeds {MAX_PKI_BODY_BYTES} bytes", 413
                )
        else:
            # GET request - message is base64 encoded in 'message' parameter
            message_b64 = request.args.get('message', '')
            if not message_b64:
                return make_error_response("Missing 'message' parameter", 400)
            if len(message_b64) > MAX_PKI_BODY_BYTES:
                return make_error_response("PKIOperation body too large", 413)
            try:
                # An unencoded '+' reaches us as a space; base64 has no space of its own
                pkcs7_data = base64.b64decode(message_b64.replace(' ', '+'))
            except Exception:
                return make_error_response("Invalid base64 in 'message' parameter", 400)

        if not pkcs7_data:
            return make_error_response("Empty PKCS#7 message", 400)

        # Get client IP for logging (respects X-Forwarded-For only behind a trusted proxy)
        ip = client_ip() or 'unknown'

        # Process the SCEP request
        response_data, status = service.process_pkcs_req(pkcs7_data, ip)

        # Return PKCS#7 response
        response = make_response(response_data)
        response.headers['Content-Type'] = 'application/x-pki-message'
        return response

    except Exception as e:
        logger.error(f"SCEP PKIOperation error: {e}", exc_info=True)
        return make_error_response("SCEP processing error", 500)


def refusal_response(error):
    """503 (or the refusal's own status) for a known refusal, 500 for a failure."""
    return make_error_response(str(error), getattr(error, 'status', 500))


def make_error_response(message, status_code):
    """Create error response"""
    response = make_response(message)
    response.status_code = status_code
    response.headers['Content-Type'] = 'text/plain'
    return response


# Alternate URL for compatibility (Cisco, etc.)
@bp.route('/cgi-bin/pkiclient.exe', methods=['GET', 'POST'])
def scep_alternate():
    """Alternate SCEP URLs for compatibility"""
    return scep_endpoint()

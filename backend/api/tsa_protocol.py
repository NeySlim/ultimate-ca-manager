"""
RFC 3161 Time-Stamp Protocol (TSP) API Endpoint

Provides /tsa endpoint for timestamp requests.
"""
from flask import Blueprint, request, make_response
import logging

from models import CA
from services.audit_service import AuditService
from utils.trusted_proxy import client_ip

logger = logging.getLogger(__name__)

bp = Blueprint('tsa', __name__)

# RFC 3161 TimeStampReq is a small DER struct (~ a few hundred bytes for a
# SHA-512 digest + nonce + policy). 64 KB is generous and prevents DoS via
# multi-megabyte garbage being ASN.1-parsed.
MAX_TSA_BODY_BYTES = 64 * 1024

# RFC 3161 §3.4 query type, plus the generic type some clients send
ACCEPTED_MEDIA_TYPES = ('application/timestamp-query', 'application/octet-stream')


def _plain(text, status):
    response = make_response(text, status)
    response.headers['Content-Type'] = 'text/plain'
    return response


@bp.route('/tsa', methods=['POST'])
def timestamp_request():
    """RFC 3161 Timestamp Request endpoint
    
    Accepts: application/timestamp-query (DER-encoded TimeStampReq)
    Returns: application/timestamp-reply (DER-encoded TimeStampResp)
    """
    # Media types compare without case (RFC 9110 §8.3.1); mimetype is lowercased
    if request.mimetype not in ACCEPTED_MEDIA_TYPES:
        return _plain('Invalid content type', 400)

    # Cap body size up-front
    cl = request.content_length
    if cl is not None and cl > MAX_TSA_BODY_BYTES:
        return _plain('Request body too large', 413)

    tsp_request = request.get_data(cache=False)
    if len(tsp_request) > MAX_TSA_BODY_BYTES:
        return _plain('Request body too large', 413)
    if not tsp_request:
        return _plain('Empty request', 400)
    
    try:
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from services.tsa_service import (
            TSAConfigurationError, TSAService, certificate_validity_problem,
            load_configured_signer, tsa_is_enabled, tsa_requires_dedicated_signer,
            tsa_signer_key_problem,
        )
        from models import SystemConfig

        # tsa_enabled did not exist before 2.200: an install that configured a
        # TSA CA but never saved the TSA page again has no row — treat that as
        # enabled (grandfathered) instead of breaking timestamping on upgrade.
        # The dashboard widget shares this rule via tsa_is_enabled().
        if not tsa_is_enabled():
            logger.warning("TSA request refused: TSA is disabled")
            response = make_response('TSA temporarily unavailable', 503)
            response.headers['Content-Type'] = 'text/plain'
            return response

        # Dedicated end-entity signer (#312). When tsa_signer_cert_refid is set
        # it fully replaces the CA certificate as the timestamp signer. An
        # expired / revoked / undecryptable signer fails hard here: we never
        # fall back to the CA certificate silently. When unset, everything
        # below is the unchanged CA-certificate path.
        signer_chain = []
        try:
            configured_signer = load_configured_signer()
        except TSAConfigurationError as exc:
            logger.error("TSA request refused: dedicated signer unusable: %s", exc)
            response = make_response('TSA configuration invalid', 503)
            response.headers['Content-Type'] = 'text/plain'
            return response

        import base64
        tsa_policy_config = SystemConfig.query.filter_by(key='tsa_policy_oid').first()
        tsa_policy = tsa_policy_config.value if tsa_policy_config else '1.2.3.4.1'

        if configured_signer is not None:
            # A dedicated signer is self-contained: it carries its own key and
            # issuer chain and does not use the CA's private key, so the CA
            # cert / offline / pending-CSR gates below do not apply to it.
            signer_cert, signer_key, signer_chain = configured_signer
        else:
            # Get configured TSA CA. Timestamping is an explicit opt-in service:
            # without an admin-designated CA we do NOT silently fall back to an
            # arbitrary CA key (that would turn any deployment into an anonymous
            # signing service using the CA's private key).
            tsa_ca_config = SystemConfig.query.filter_by(key='tsa_ca_refid').first()
            tsa_ca_refid = tsa_ca_config.value if tsa_ca_config else ''
            if not tsa_ca_refid:
                logger.warning("TSA request refused: no CA configured for TSA")
                response = make_response('TSA not configured', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response
            # RFC 3161 §2.3: the CA key never signs a token unless the operator turned this off
            if tsa_requires_dedicated_signer():
                logger.warning("TSA request refused: no dedicated signer and "
                               "tsa_require_dedicated_cert is on")
                response = make_response('TSA configuration invalid', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response
            ca = CA.query.filter_by(refid=tsa_ca_refid).first()

            if not ca or not ca.crt or not ca.prv:
                logger.warning(
                    "TSA request refused: configured CA %r not found or missing cert/key",
                    tsa_ca_refid,
                )
                response = make_response('TSA not configured', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response

            # Pending external-CSR CAs have no certificate to sign with
            if not ca.crt:
                logger.warning(f"TSA request refused: CA '{ca.descr}' is awaiting its certificate")
                response = make_response('TSA temporarily unavailable', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response

            # Offline CAs must not sign (consistent with CSR/CRL signing paths)
            if ca.offline or ca.revoked_in_chain:
                logger.warning(
                    f"TSA request refused: CA '{ca.descr}' is "
                    f"{'offline' if ca.offline else ('on hold' if ca.chain_block() == 'hold' else 'revoked')}"
                )
                response = make_response('TSA temporarily unavailable', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response
            # BR 7.1.2.3: the key of a CA in the CA/Browser Forum mode signs no timestamp token
            if ca.cabf_mode:
                logger.error("TSA request refused: CA '%s' is in CA/Browser Forum mode", ca.descr)
                response = make_response('TSA configuration invalid', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response

            # Load CA cert and key; a certificate that cannot be read is a configuration fault
            try:
                signer_cert = x509.load_pem_x509_certificate(
                    base64.b64decode(ca.crt), default_backend()
                )
            except Exception:
                logger.error("TSA request refused: CA '%s' certificate cannot be read", ca.descr)
                response = make_response('TSA configuration invalid', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response
            # A token dated outside the signer's validity verifies nowhere
            validity = certificate_validity_problem(signer_cert)
            if validity:
                logger.error("TSA request refused: CA '%s' certificate %s", ca.descr, validity)
                response = make_response('TSA configuration invalid', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response
            key_problem = tsa_signer_key_problem(signer_cert.public_key())
            if key_problem:
                logger.error("TSA request refused: CA '%s': %s", ca.descr, key_problem)
                response = make_response('TSA configuration invalid', 503)
                response.headers['Content-Type'] = 'text/plain'
                return response

            # Decrypt private key (may be stored encrypted)
            try:
                from security.encryption import decrypt_private_key
                prv_decrypted = decrypt_private_key(ca.prv)
            except ImportError:
                prv_decrypted = ca.prv

            signer_key = load_pem_private_key(
                base64.b64decode(prv_decrypted), password=None, backend=default_backend()
            )

        # Process timestamp request
        try:
            service = TSAService(signer_cert, signer_key, tsa_policy,
                                 chain_certs=signer_chain)
        except TSAConfigurationError as exc:
            logger.error(f'Invalid TSA configuration: {exc}')
            response = make_response('TSA configuration invalid', 503)
            response.headers['Content-Type'] = 'text/plain'
            return response

        response_der, status_code = service.process_request(tsp_request)
        metadata = service.issued_token_metadata(response_der)
        if metadata is None and service.last_rejection is not None:
            fail_info, reason = service.last_rejection
            AuditService.log_action(
                action='tsa.timestamp_rejected',
                resource_type='tsa',
                resource_name=fail_info or 'rejection',
                details=(f"TSA timestamp rejected: fail={fail_info}; reason={reason}; "
                         f"ip={client_ip()}"),
                success=False,
            )
        if metadata is not None:
            ip_address = client_ip()
            AuditService.log_action(
                action='tsa.timestamp_issued',
                resource_type='tsa',
                resource_id=str(metadata['serial']),
                resource_name=metadata['policy_oid'],
                details=(
                    f"TSA timestamp issued: serial={metadata['serial']}; "
                    f"policy={metadata['policy_oid']}; ip={ip_address}"
                ),
                success=True,
            )

        response = make_response(response_der, status_code)
        response.headers['Content-Type'] = 'application/timestamp-reply'
        return response

    except ImportError as e:
        logger.error(f"TSA dependency missing: {e}")
        response = make_response('TSA not available', 503)
        response.headers['Content-Type'] = 'text/plain'
        return response
    except Exception as e:
        logger.error(f"TSA error: {e}", exc_info=True)
        response = make_response('Internal server error', 500)
        response.headers['Content-Type'] = 'text/plain'
        return response

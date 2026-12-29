"""
EST Protocol Implementation (RFC 7030)
Enrollment over Secure Transport for automated certificate enrollment.
"""
from flask import Blueprint, request, Response
from models import db, CA
from services import est_presented
from services.ad_connector import renewal_identity
from services.ca_service import CAService
from services.ca.ca_signing import AlreadySuperseded
from services.policy_service import PolicyViolation
from utils.request_names import RequestRejected
from services.audit_service import AuditService
from utils import key_algorithms
from utils.client_cert import trusted_client_cert
from utils.trusted_proxy import client_ip, is_request_from_trusted_proxy
from utils.db_transaction import safe_commit
from utils.est_cms import build_server_generated_key_cms
from utils.est_key_encryption import (
    UnsupportedCapabilities, choose_key_encryption, recipient_refusal, smime_capabilities,
)
from utils.csr_diagnostics import WEAK_CSR_HASH_ALGORITHMS, weak_csr_hash_algorithm
from utils.csr_extensions import csr_extensions, extensions_of
from utils.dn_parse import common_names
import base64
import hmac
import json
import logging
from cryptography import x509
from cryptography.hazmat.backends import default_backend
import re

from cryptography.hazmat.primitives import serialization as _crypto_serialization

logger = logging.getLogger(__name__)

bp = Blueprint('est', __name__, url_prefix='/.well-known/est')


def _labelled_route(rule, methods, endpoint):
    """Register an EST operation at both the default and labelled paths.

    RFC 7030 §3.2.2: ``/.well-known/est/<label>/<operation>`` selects a
    specific CA/policy, while ``/.well-known/est/<operation>`` keeps serving
    the default configured CA (unchanged behaviour for existing clients).
    """

    def decorator(view_func):
        bp.add_url_rule(
            rule,
            endpoint=endpoint,
            view_func=lambda **kw: view_func(label=None, **kw),
            methods=methods,
        )
        bp.add_url_rule(
            f'/<label>{rule}',
            endpoint=f'{endpoint}_labelled',
            view_func=view_func,
            methods=methods,
        )
        return view_func

    return decorator

# Hard upper bound on EST request bodies. A PKCS#10 CSR with a 4096-bit
# RSA key + EC SAN list rarely exceeds 4 KB; 64 KB is generous and
# still rules out resource exhaustion / accidental upload of a binary.
EST_MAX_BODY_BYTES = 64 * 1024


def _enforce_body_limit():
    """Return a 413 Response if the incoming request body exceeds
    EST_MAX_BODY_BYTES, else None. Called explicitly from each EST
    enrollment route — kept out of @before_request so /cacerts and
    /csrattrs (GET) are unaffected."""
    cl = request.content_length
    if cl is not None and cl > EST_MAX_BODY_BYTES:
        return Response('Request body too large', status=413)
    return None


def _read_est_body_text():
    """Read the EST request body as text, hard-capped at EST_MAX_BODY_BYTES.

    ``_enforce_body_limit`` only inspects Content-Length, which a chunked
    (Content-Length-less) request omits — so the cap must also be enforced at
    read time. Reads at most one byte past the cap from the request stream so a
    malicious unbounded/chunked body cannot be buffered into memory.

    Returns ``(text_or_None, error_response_or_None)``.
    """
    raw = request.stream.read(EST_MAX_BODY_BYTES + 1)
    if len(raw) > EST_MAX_BODY_BYTES:
        return None, Response('Request body too large', status=413)
    try:
        return raw.decode('utf-8'), None
    except UnicodeDecodeError:
        return None, Response('Invalid request body encoding', status=400)


@bp.after_request
def _plain_text_errors(response):
    """RFC 8951 §5: an EST error is a human-readable message, sent as text/plain."""
    if response.status_code >= 400 and response.mimetype == 'text/html':
        response.mimetype = 'text/plain'
    return response


@bp.before_request
def _enforce_est_enabled():
    """RFC 7030: when EST is administratively disabled, every endpoint
    under /.well-known/est MUST behave as if not configured. Returning
    503 also keeps clients from believing the service is silently
    available."""
    if not _est_enabled():
        return Response('EST disabled', status=503)


# Content types
PKCS7_MIME = 'application/pkcs7-mime'
PKCS7_CERTS_ONLY = f'{PKCS7_MIME}; smime-type=certs-only'
PKCS10_MIME = 'application/pkcs10'
MULTIPART_MIXED = 'multipart/mixed'

DECRYPT_KEY_IDENTIFIER_OID = '1.2.840.113549.1.9.16.2.37'
ASYMMETRIC_DECRYPT_KEY_IDENTIFIER_OID = '1.2.840.113549.1.9.16.2.54'


def _require_pkcs10_content_type():
    """Warn when the RFC 7030 PKCS#10 media type is missing, without
    refusing. Existing integrations post CSRs with curl's default
    Content-Type (or none at all); a 415 broke them on upgrade."""
    mimetype = (request.mimetype or '').lower()
    if mimetype != PKCS10_MIME:
        logger.warning(
            "EST request Content-Type is %r; RFC 7030 specifies "
            "application/pkcs10 (accepted for compatibility, deprecated)",
            mimetype or 'missing',
        )
    return None


def _b64_body(data):
    """Base64 for an EST response body (RFC 7030 Content-Transfer-Encoding:
    base64, RFC 2045): lines of 64 characters, under the 76-character limit
    of RFC 2045 section 6.8. One unbroken line is refused by decoders built on
    OpenSSL's base64 BIO, the FortiOS EST client among them."""
    text = base64.b64encode(data).decode('ascii')
    return ''.join(text[i:i + 64] + '\n' for i in range(0, len(text), 64))


def _decode_est_csr(csr_data):
    """Decode a PKCS#10 request: base64 DER per RFC 7030, with a PEM
    fallback for legacy clients that post the CSR as-is."""
    if isinstance(csr_data, bytes):
        csr_text = csr_data.decode('utf-8', errors='replace')
    else:
        csr_text = csr_data
    if '-----BEGIN' in csr_text:
        # PEM body: extract the base64 between the armor lines
        lines = [
            line.strip() for line in csr_text.splitlines()
            if line.strip() and not line.startswith('-----')
        ]
        logger.warning(
            "EST request posted a PEM CSR; RFC 7030 specifies base64 DER "
            "(accepted for compatibility, deprecated)"
        )
        return base64.b64decode(''.join(lines), validate=True)
    normalized = ''.join(csr_text.split())
    return base64.b64decode(normalized, validate=True)


def _load_est_csr(csr_data):
    """``(csr_der, csr, None)`` or ``(None, None, 400 response)`` naming what is wrong."""
    try:
        csr_der = _decode_est_csr(csr_data)
    except ValueError:
        return None, None, Response('Request body is not valid base64', status=400)
    try:
        return csr_der, x509.load_der_x509_csr(csr_der, default_backend()), None
    except ValueError:
        return None, None, Response('Request body is not a PKCS#10 CSR', status=400)


def _certs_only_base64(cert):
    """Serialize exactly one issued certificate as a certs-only response."""
    from cryptography.hazmat.primitives.serialization import pkcs7
    der = pkcs7.serialize_certificates(
        [cert], encoding=_crypto_serialization.Encoding.DER
    )
    return _b64_body(der)


def _certs_only_response(cert, ca=None):
    """RFC 7030 §4.2.3: the enroll response contains only the issued
    certificate. Legacy clients that built their TLS bundle from this
    response (without calling /cacerts) can opt back into receiving the CA
    chain with est_response_include_chain=true."""
    certs = [cert]
    if ca is not None:
        try:
            from models import SystemConfig
            row = SystemConfig.query.filter_by(
                key='est_response_include_chain'
            ).first()
            if row and str(row.value).lower() == 'true':
                from cryptography import x509 as _x509
                from services.ca_service import CAService
                for pem in CAService.get_certificate_chain(ca.refid) or []:
                    try:
                        chain_cert = _x509.load_pem_x509_certificate(
                            pem.encode() if isinstance(pem, str) else pem
                        )
                        if chain_cert.serial_number != cert.serial_number:
                            certs.append(chain_cert)
                    except Exception:
                        continue
        except Exception as exc:
            logger.warning("EST: failed to append CA chain to response: %s", exc)

    from cryptography.hazmat.primitives.serialization import pkcs7
    der = pkcs7.serialize_certificates(
        certs, encoding=_crypto_serialization.Encoding.DER
    )
    return Response(
        _b64_body(der),
        status=200,
        content_type=PKCS7_CERTS_ONLY,
        headers={'Content-Transfer-Encoding': 'base64'},
    )


def _subject_alt_name(cert_or_csr):
    from cryptography import x509
    try:
        return extensions_of(cert_or_csr).get_extension_for_class(
            x509.SubjectAlternativeName
        )
    except x509.ExtensionNotFound:
        return None


def _san_values(cert_or_csr):
    """SAN entries as a set of (type, value) pairs — order and the
    extension's critical flag are irrelevant to the identity match."""
    ext = _subject_alt_name(cert_or_csr)
    if ext is None:
        return None
    return {(type(name).__name__, str(getattr(name, 'value', name)))
            for name in ext.value}


def _reenroll_san_matches(client_cert_obj, csr):
    """RFC 7030 §4.2.2: re-enroll must keep the same identity. Compare SANs
    as sets (clients reorder entries and toggle criticality when regenerating
    CSRs); a CSR without SAN is accepted and renews the certificate's own SAN."""
    csr_sans = _san_values(csr)
    if csr_sans is None:
        return True
    cert_sans = _san_values(client_cert_obj) or set()
    return csr_sans == cert_sans


def _copy_csr_extensions(builder, csr):
    """Copy requested extensions while replacing the ignored CSR public key."""
    for extension in csr_extensions(csr):
        builder = builder.add_extension(extension.value, extension.critical)
    return builder


def _server_keygen_identifiers(csr):
    identifiers = {}
    for attribute in csr.attributes:
        oid = attribute.oid.dotted_string
        if oid in (
            DECRYPT_KEY_IDENTIFIER_OID,
            ASYMMETRIC_DECRYPT_KEY_IDENTIFIER_OID,
        ):
            identifiers[oid] = attribute.value
    if identifiers:
        logger.info(
            'EST serverkeygen: parsed key identifier attribute(s): %s',
            ', '.join(sorted(identifiers)),
        )
    else:
        logger.info(
            'EST serverkeygen: no decrypt key identifier supplied; '
            'the key is delivered in clear under TLS'
        )
    return identifiers


def _certificate_key_identifier(cert):
    from cryptography import x509
    try:
        return cert.extensions.get_extension_for_class(
            x509.SubjectKeyIdentifier
        ).value.digest
    except x509.ExtensionNotFound:
        return x509.SubjectKeyIdentifier.from_public_key(
            cert.public_key()
        ).digest


def _ca_certificate(ca):
    from services.ca.helpers import get_ca_cert_pem
    return x509.load_pem_x509_certificate(get_ca_cert_pem(ca))


# RFC 9908 §5.2: an OID asked for without a value stands on its own in CsrAttrs
# (keyUsage, subjectAltName, extKeyUsage). No challengePassword: tls-unique linking
# is optional (RFC 7030 §3.5), and FortiOS takes the OID as a request for it.
_CSRATTRS_DER = bytes.fromhex('300f' '0603551d0f' '0603551d11' '0603551d25')
# The RFC 7030 §4.5.2 example's shape, which RFC 9908 §5.2 calls incorrect: the
# OIDs as values of an extensionRequest. Served only with est_csrattrs_legacy_encoding.
_LEGACY_CSRATTRS_DER = bytes.fromhex(
    '301e' '301c06092a864886f70d01090e310f' '0603551d0f0603551d110603551d25'
)


def _build_csrattrs_der():
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key='est_csrattrs_legacy_encoding').first()
    legacy = bool(row and str(row.value).lower() == 'true')
    return _LEGACY_CSRATTRS_DER if legacy else _CSRATTRS_DER


def _est_enabled():
    """Return True iff EST protocol is enabled in SystemConfig."""
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key='est_enabled').first()
    return bool(row and (row.value or '').lower() == 'true')


_EST_LABELS_KEY = 'est_labels'
_LABEL_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')
# RFC 7030 §3.2.2: a CA label MUST NOT be an operation path segment
EST_OPERATIONS = frozenset({'cacerts', 'simpleenroll', 'simplereenroll', 'fullcmc',
                            'serverkeygen', 'csrattrs'})


def _est_label_map():
    """Return the configured {label: ca_refid} map, or {} when unset/invalid.

    RFC 7030 §3.2.2 lets a server distinguish CAs/policies with an arbitrary
    path label. Labels are **opt-in per deployment**: only CAs the operator
    explicitly lists here are reachable, so adding label support does not
    silently expose every CA in the system to EST enrollment.
    """
    from models import SystemConfig

    row = SystemConfig.query.filter_by(key=_EST_LABELS_KEY).first()
    if not row or not row.value:
        return {}
    try:
        parsed = json.loads(row.value)
    except (TypeError, ValueError) as e:
        logger.warning(f"Invalid {_EST_LABELS_KEY} configuration: {e}")
        return {}
    if not isinstance(parsed, dict):
        logger.warning(f"{_EST_LABELS_KEY} must be a JSON object")
        return {}
    return {
        label: refid for label, refid in parsed.items()
        if isinstance(label, str) and _LABEL_RE.match(label)
        and label.lower() not in EST_OPERATIONS
        and isinstance(refid, str) and refid
    }


def _get_est_ca(label=None):
    """Get the CA serving this EST request.

    With a label, resolve it through the configured label map; an unknown
    label yields None rather than falling back to the default CA, so a client
    can never be silently enrolled against a different authority than the one
    it addressed. Without a label, the single configured EST CA.
    """
    from models import SystemConfig

    if label is not None:
        ca_refid = _est_label_map().get(label)
        if not ca_refid:
            return None
        return CA.query.filter_by(refid=ca_refid).first()

    ca_refid = SystemConfig.query.filter_by(key='est_ca_refid').first()
    if not ca_refid:
        return None
    return CA.query.filter_by(refid=ca_refid.value).first()


def _resolve_est_ca(label=None):
    """Return ``(ca, error_response)`` for this request's CA.

    The two failure modes are distinct and must not be conflated: an unknown
    **label** is a wrong address (404 Not Found), whereas a missing default CA
    means the operator never configured EST (503, the historical response).

    Both used to return silently, so a client that reached this endpoint and
    was turned away left no trace — the same "did it even arrive" ambiguity
    SCEP had before its configuration-driven refusals were logged.
    """
    ca = _get_est_ca(label)
    if ca:
        return ca, None
    if label is not None:
        logger.warning("EST request refused: unknown label %r", label)
        return None, Response('Unknown EST label', status=404)
    logger.warning("EST request refused: EST not configured")
    return None, Response('EST not configured', status=503)


def _trusted_client_cert():
    """PEM of the trusted client certificate, or None (see ``utils.client_cert``)."""
    return trusted_client_cert(logger, 'EST')


def _client_certificate():
    """The trusted client certificate of the request, or None without one; ValueError when unreadable."""
    client_cert = _trusted_client_cert()
    if not client_cert:
        return None
    return x509.load_pem_x509_certificate(
        client_cert.encode() if isinstance(client_cert, str) else client_cert, default_backend())


def _deny(cert, reason, operation, asked=None):
    """The 403 of a request its client certificate does not allow, journalled with who asked and why."""
    logger.warning('EST %s refused: %s; %s', operation, reason, est_presented.described(cert))
    AuditService.log_action(
        action='est_serverkeygen_denied' if operation == 'serverkeygen' else 'est_enroll_denied',
        resource_type='est',
        resource_name=asked or cert.subject.rfc4514_string(),
        details=f'EST /{operation} refused: {reason}; {est_presented.described(cert)}, from {client_ip()}',
        success=False,
        username=est_presented.audit_name(cert),
    )
    return Response(reason, status=403)


def _presented_certificate_refusal(ca, operation='simpleenroll'):
    """A 403 when the certificate the TLS layer presented may no longer act:
    its account is disabled, ``ca`` signed it and no longer holds it as valid,
    another CA of this server revoked it or holds it as expired, or its key was
    revoked as compromised, whoever signed it. TLS only proved the key."""
    try:
        cert = _client_certificate()
    except Exception as exc:
        logger.warning('EST: presented client certificate unreadable: %s', exc)
        return Response('Invalid client certificate', status=400)
    if cert is None:
        return None
    from services.mtls_enrollment import account_refusal
    disabled = account_refusal(cert)
    if disabled:
        return _deny(cert, disabled, operation)
    from services.acme.compromised_keys import holds_compromised_key
    refused = _standing_refusal(ca, cert, operation)
    if refused is None and holds_compromised_key(cert):
        return _deny(cert, COMPROMISED_CLIENT, operation)
    return refused


COMPROMISED_CLIENT = 'The key of the client certificate was revoked as compromised'


def _standing_refusal(ca, cert, operation):
    """What the CA that signed ``cert`` says of it, as a 403; None when nothing opposes it."""
    from utils.cert_issuer import certificate_signed_by
    try:
        ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend())
        signed_here = certificate_signed_by(cert, ca_cert)
    except Exception:
        signed_here = False
    from services.cert.issued_lookup import (
        OK, REVOKED, EXPIRED, NOT_YET_VALID, SUPERSEDED, issued_certificate_status,
    )
    if signed_here:
        _row, status = issued_certificate_status(ca, cert)
    else:
        # RFC 7030 §3.3.2 → RFC 5280 §6.1.3: another CA of this server answers for
        # its own certificate's revocation and validity; an authority unknown here
        # (a manufacturer certificate for bootstrap) stays judged by the TLS layer
        from services.mtls_enrollment import issuing_ca_for
        issuer = issuing_ca_for(cert)
        if issuer is None:
            return None
        # §6.1.3(a)(3) holds for every certificate of the path, not the leaf alone
        if issuer.revoked_in_chain:
            return _deny(cert, 'Client certificate issuer has been revoked', operation)
        _row, status = issued_certificate_status(issuer, cert)
        if status not in (REVOKED, EXPIRED, NOT_YET_VALID):
            return None
    if status == OK:
        return None
    return _deny(cert, {
        REVOKED: 'Client certificate has been revoked',
        EXPIRED: 'Client certificate has expired',
        NOT_YET_VALID: 'Client certificate is not yet valid',
        SUPERSEDED: 'Client certificate has been superseded by a newer one',
    }.get(status, 'Client certificate is no longer recorded by this CA'), operation)


def _authenticate_est_client():
    """
    Authenticate EST client via mTLS or HTTP Basic Auth.
    Returns (authenticated: bool, username: str or None)
    """
    # Check for client certificate (mTLS) — only trust when verified
    if _trusted_client_cert():
        try:
            return True, est_presented.audit_name(_client_certificate())
        except Exception:  # refused as unreadable by _presented_certificate_refusal
            return True, 'mtls:unreadable'

    username = _basic_user()
    return username is not None, username


def _binding_certificate():
    """The client certificate that binds the names of the request, or None when none came, or when
    the EST password came with it: the password alone would obtain as much."""
    return _client_certificate() if _basic_user() is None else None


def _asked_by(cert, presented):
    """The client certificate of the request for the journal, and the password that freed its names."""
    return est_presented.described(cert) + ('' if presented is not None else ', with the EST password')


def _dotted(ekus):
    return [oid.dotted_string for oid in ekus] if ekus is not None else None


def _basic_user():
    """The user of valid HTTP Basic credentials, or None."""
    auth = request.authorization
    if auth:
        # Verify against EST credentials in config
        from models import SystemConfig
        est_username = SystemConfig.query.filter_by(key='est_username').first()
        est_password = SystemConfig.query.filter_by(key='est_password').first()
        allow_empty = SystemConfig.query.filter_by(key='est_allow_empty_username').first()
        # RFC 7030 §3.2.3: an empty username goes with a password tied to no name, opt-in
        usernames = [v for v in (est_username.value if est_username else None,) if v]
        if allow_empty and str(allow_empty.value).lower() == 'true':
            usernames.append('')

        if usernames and est_password and est_password.value:
            from utils.password_hash import HASH_PREFIXES, verify_password
            # auth.username/password may be None for malformed headers
            if auth.username is None or auth.password is None:
                return None
            username_match = any([hmac.compare_digest(auth.username.encode(), name.encode())
                                  for name in usernames])
            # Support both hashed and legacy plaintext passwords
            if est_password.value.startswith(HASH_PREFIXES):
                password_match = verify_password(est_password.value, auth.password)
            else:
                password_match = hmac.compare_digest(auth.password, est_password.value)
            if username_match and password_match:
                return auth.username or 'est-basic'
    return None


# Why a SHA-1 CSR fails is_signature_valid, and what to tell the client about
# it, is written once in utils/csr_diagnostics — WSTEP had the same copy.
_WEAK_CSR_HASH_ALGORITHMS = WEAK_CSR_HASH_ALGORITHMS
_weak_csr_hash_algorithm = weak_csr_hash_algorithm


# DER of the challengePassword attribute OID, 1.2.840.113549.1.9.7
_CHALLENGE_PASSWORD_OID_DER = bytes.fromhex('06092a864886f70d010907')


def _tls_unique_refusal(csr):
    """RFC 7030 §3.5: a challengePassword carries base64(tls-unique), which the
    server MUST verify; a 400 when it differs or this connection has none to
    compare (TLS 1.3, a proxy in front). est_ignore_challenge_password skips it."""
    from cryptography.x509.oid import AttributeOID
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key='est_ignore_challenge_password').first()
    if row and str(row.value).lower() == 'true':
        return None
    try:
        sent = csr.attributes.get_attribute_for_oid(AttributeOID.CHALLENGE_PASSWORD).value
    except x509.AttributeNotFound:
        return None
    except ValueError:  # pyca reads no attribute once one is multi-valued
        if _CHALLENGE_PASSWORD_OID_DER not in csr.public_bytes(_crypto_serialization.Encoding.DER):
            return None
        return Response('The CSR attributes cannot be read (an attribute holds several '
                        'values), so its challengePassword cannot be verified against '
                        'tls-unique (RFC 7030 §3.5)', status=400)
    binding = request.environ.get('ucm.tls_unique')
    if not binding:
        logger.warning('EST: challengePassword sent but no tls-unique on this connection')
        return Response(
            'The CSR challengePassword links identity and proof of possession through '
            'tls-unique (RFC 7030 §3.5), which this connection cannot verify (TLS 1.3 or '
            'a proxy in front): send the CSR without challengePassword', status=400)
    if not hmac.compare_digest(bytes(sent).strip(), base64.b64encode(binding)):
        logger.warning('EST: challengePassword does not match the tls-unique of this connection')
        if is_request_from_trusted_proxy():  # the binding is then the proxy's hop
            return Response('The CSR challengePassword does not match the tls-unique value of '
                            'this TLS connection, which comes from a trusted proxy: behind a '
                            'proxy the client value cannot be verified (RFC 7030 §3.5), send '
                            'the CSR without challengePassword', status=400)
        return Response('The CSR challengePassword does not match the tls-unique value of '
                        'this TLS connection (RFC 7030 §3.5)', status=400)
    return None


def _validate_est_csr(csr):
    """Common EST CSR validation.

    Returns ``(ok, response_or_None)``. Enforces:
      * Key policy (strength, FIPS) — checked first.
      * Proof of Possession — the CSR's self-signature MUST verify.
        Without this an attacker who stole a Basic-Auth credential could
        submit a CSR built around a public key they don't control and
        get a certificate that someone else owns.
      * Non-empty CommonName — refuse blank subjects so a compromised
        credential can't mint a wildcard / catch-all certificate by
        submitting an empty CSR.
    """
    # Key policy before proof of possession: a FIPS provider without ML-DSA
    # cannot verify such a request, whose refusal must name FIPS, not PoP.
    from utils.key_type import validate_enrollment_csr
    key_err = validate_enrollment_csr(csr)
    if key_err:
        logger.warning("EST: rejecting enrollment key: %s", key_err)
        return False, Response(key_err, status=400)
    try:
        signature_valid = csr.is_signature_valid
    except Exception as e:
        logger.warning("EST: CSR self-signature check raised: %s", e)
        return False, Response('CSR signature invalid', status=400)

    if not signature_valid:
        weak_algo = _weak_csr_hash_algorithm(csr)
        if weak_algo:
            logger.warning(
                "EST: CSR signed with weak hash algorithm %s (subject=%s)",
                weak_algo, csr.subject.rfc4514_string(),
            )
            return False, Response(
                f'CSR signed with an unsupported hash algorithm ({weak_algo}); '
                'use SHA-256 or stronger',
                status=400,
            )
        logger.warning(
            "EST: CSR self-signature invalid (subject=%s)",
            csr.subject.rfc4514_string(),
        )
        return False, Response(
            'CSR signature invalid (proof of possession failed)',
            status=400,
        )

    from cryptography.x509.oid import NameOID
    cn_attrs = csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if not cn_attrs or not str(cn_attrs[0].value).strip():
        return False, Response('CSR subject must include a non-empty CN', status=400)

    linking = _tls_unique_refusal(csr)
    if linking is not None:
        return False, linking

    from services.acme.compromised_keys import COMPROMISED_CSR, key_revoked_as_compromised
    try:
        request_key = csr.public_key()
    except Exception:  # an algorithm pyca cannot load: no record can hold it either
        request_key = None
    if request_key is not None and key_revoked_as_compromised(request_key):
        logger.warning("EST: CSR key was revoked as compromised (subject=%s)",
                       csr.subject.rfc4514_string())
        return False, Response(COMPROMISED_CSR, status=400)

    return True, None


# Seconds a client is asked to wait before sending a refused-for-now request again
EST_RETRY_AFTER_DEFAULT = 300


@_labelled_route('/cacerts', methods=['GET'], endpoint='get_ca_certs')
def get_ca_certs(label=None):
    """
    EST /cacerts - Get CA certificate chain.
    Returns PKCS#7 degenerate certs-only message.
    """
    ca, ca_error = _resolve_est_ca(label)
    if ca_error:
        return ca_error
    
    try:
        # Trust anchors: the primary chain plus any served cross-certificate, never a substitute
        from utils.ca_chain import anchor_chain
        chain = [link.pem.decode() for link in anchor_chain(ca)]

        # Create PKCS#7 certs-only
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import pkcs7
        from cryptography.hazmat.backends import default_backend
        
        certs = []
        for pem in chain:
            cert = x509.load_pem_x509_certificate(pem.encode(), default_backend())
            certs.append(cert)
        
        # Serialize as PKCS#7 degenerate (certs-only)
        p7_der = pkcs7.serialize_certificates(certs, encoding=_crypto_serialization.Encoding.DER)
        p7_b64 = _b64_body(p7_der)
        
        return Response(
            p7_b64,
            status=200,
            content_type=PKCS7_CERTS_ONLY,
            headers={
                'Content-Transfer-Encoding': 'base64'
            }
        )
    except Exception as e:
        logger.error(f"EST cacerts failed: {e}")
        return Response("Internal server error", status=500)


@_labelled_route('/simpleenroll', methods=['POST'], endpoint='simple_enroll')
def simple_enroll(label=None):
    """
    EST /simpleenroll - Enroll new certificate.
    Accepts PKCS#10 CSR, returns PKCS#7 certificate.
    """
    too_big = _enforce_body_limit()
    if too_big is not None:
        return too_big
    bad_content_type = _require_pkcs10_content_type()
    if bad_content_type is not None:
        return bad_content_type

    authenticated, username = _authenticate_est_client()
    if not authenticated:
        return Response(
            'Authentication required',
            status=401,
            headers={'WWW-Authenticate': 'Basic realm="EST"'}
        )
    
    ca, ca_error = _resolve_est_ca(label)
    if ca is not None:
        refused = _presented_certificate_refusal(ca)
        if refused is not None:
            return refused
    if ca_error:
        return ca_error
    
    try:
        # Get CSR from request body (base64 encoded PKCS#10), capped read
        csr_data, err = _read_est_body_text()
        if err is not None:
            return err

        _csr_der, csr, bad_csr = _load_est_csr(csr_data)
        if bad_csr is not None:
            return bad_csr

        ok, deny = _validate_est_csr(csr)
        if not ok:
            return deny

        # Get validity from config
        from models import SystemConfig
        validity_days = SystemConfig.query.filter_by(key='est_validity_days').first()
        days = int(validity_days.value) if validity_days else 365
        
        client_cert, presented = _client_certificate(), _binding_certificate()
        granted = est_presented.grant(csr, presented) if presented is not None else est_presented.Grant()
        # Sign the CSR
        cert_pem, serial = CAService.sign_csr_from_crypto(
            ca=ca,
            csr=csr,
            validity_days=days,
            source='est',
            cert_type='device_cert',
            override_san=granted.san,
            template_ekus=_dotted(granted.ekus),
        )
        
        # Create audit log
        from services.audit.staging import stage_audit_entry
        stage_audit_entry(
            action='certificate.issued',
            resource_type='certificate',
            resource_name=csr.subject.rfc4514_string(),
            username=username,
            details=f'EST enrollment from {client_ip()}' + (
                f' by {_asked_by(client_cert, presented)}' if client_cert is not None else ''),
        )
        ok, _err = safe_commit(logger, "EST enrollment commit failed")
        if not ok:
            return Response("EST enrollment commit failed", status=500)
        
        # RFC 7030 §4.2.3 requires only the newly issued certificate.
        cert = x509.load_pem_x509_certificate(cert_pem.encode(), default_backend())
        return _certs_only_response(cert, ca=ca)
        
    except est_presented.NotCarried as e:
        return _deny(presented, str(e), 'simpleenroll', csr.subject.rfc4514_string())
    except PolicyViolation as e:
        logger.warning(f"EST simpleenroll refused by policy: {e}")
        return Response(f"Policy violation: {e}", status=400)
    except RequestRejected as e:
        logger.warning(f"EST simpleenroll refused: {e}")
        return Response(str(e), status=400)
    except Exception as e:
        logger.error(f"EST simpleenroll failed: {e}")
        return Response("Enrollment failed", status=400)


@_labelled_route('/simplereenroll', methods=['POST'], endpoint='simple_reenroll')
def simple_reenroll(label=None):
    """
    EST /simplereenroll - Renew existing certificate (RFC 7030 §3.3.2).
    Requires mTLS — client MUST present a valid certificate.
    Does NOT accept HTTP Basic Auth (unlike simpleenroll).
    """
    too_big = _enforce_body_limit()
    if too_big is not None:
        return too_big
    bad_content_type = _require_pkcs10_content_type()
    if bad_content_type is not None:
        return bad_content_type

    # Re-enrollment requires mTLS only (RFC 7030 §3.3.2): no WWW-Authenticate,
    # which would offer a Basic scheme this route refuses (§3.2.3)
    client_cert = _trusted_client_cert()
    if not client_cert:
        return Response('Client certificate required for re-enrollment', status=403)
    
    ca, ca_error = _resolve_est_ca(label)
    if ca_error:
        return ca_error
    
    # Process enrollment directly (not delegating to simple_enroll which allows Basic auth)
    try:
        csr_data, err = _read_est_body_text()
        if err is not None:
            return err

        _csr_der, csr, bad_csr = _load_est_csr(csr_data)
        if bad_csr is not None:
            return bad_csr

        ok, deny = _validate_est_csr(csr)
        if not ok:
            return deny

        # Verify client cert subject matches CSR subject (RFC 7030 §3.3.2)
        try:
            client_cert_obj = x509.load_pem_x509_certificate(
                client_cert.encode() if isinstance(client_cert, str) else client_cert,
                default_backend()
            )
            asked = csr.subject.rfc4514_string()
            from services.mtls_enrollment import account_refusal
            disabled = account_refusal(client_cert_obj)
            if disabled:
                return _deny(client_cert_obj, disabled, 'simplereenroll', asked)
            if client_cert_obj.subject != csr.subject:
                return _deny(client_cert_obj, 'CSR subject does not match client certificate',
                             'simplereenroll', asked)
            if not _reenroll_san_matches(client_cert_obj, csr):
                return _deny(client_cert_obj, 'CSR SubjectAltName does not match client certificate',
                             'simplereenroll', asked)
            # The presented certificate must be one THIS CA issued and still
            # holds, not revoked, not expired: the TLS layer only proved the
            # client holds its key, not that the certificate may still act
            # (a revoked one, or one from another CA sharing the names,
            # used to be re-enrolled and even graced its EKUs and names)
            from services.cert.issued_lookup import (
                COMPROMISED_KEY, OK, REVOKED, EXPIRED, NOT_YET_VALID, SUPERSEDED, protocol_renewal_status,
            )
            renewed_row, status = protocol_renewal_status(ca, client_cert_obj)
            if status != OK:
                return _deny(client_cert_obj, {
                    REVOKED: 'Client certificate has been revoked',
                    EXPIRED: 'Client certificate has expired',
                    NOT_YET_VALID: 'Client certificate is not yet valid',
                    SUPERSEDED: 'Client certificate has been superseded by a newer one',
                    COMPROMISED_KEY: COMPROMISED_CLIENT,
                }.get(status, 'Client certificate was not issued by this CA'), 'simplereenroll', asked)
        except Exception as e:
            logger.error(f"EST reenroll: failed to parse client cert: {e}")
            return Response('Invalid client certificate', status=400)
        
        from models import SystemConfig
        validity_days = SystemConfig.query.filter_by(key='est_validity_days').first()
        days = int(validity_days.value) if validity_days else 365
        
        # A re-enrolment keeps the renewed certificate's SID extension, never the CSR's
        requester_sid = renewal_identity.renewal_requester_sid(
            client_cert_obj, x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend()), 'EST')
        cert_pem, serial = CAService.sign_csr_from_crypto(
            ca=ca, csr=csr, validity_days=days, source='est',
            renewal_of=client_cert_obj, cert_type='device_cert',
            supersedes=renewed_row, requester_sid=requester_sid,
            template_ekus=_dotted(est_presented.reenrolled_ekus(csr, client_cert_obj)),
        )

        from services.audit.staging import stage_audit_entry
        stage_audit_entry(
            action='certificate_renewed',
            resource_type='certificate',
            resource_name=csr.subject.rfc4514_string(),
            username=est_presented.audit_name(client_cert_obj),
            details=f'EST re-enrollment from {client_ip()} by {est_presented.described(client_cert_obj)}',
        )
        ok, _err = safe_commit(logger, "EST re-enrollment commit failed")
        if not ok:
            return Response("EST re-enrollment commit failed", status=500)
        
        cert = x509.load_pem_x509_certificate(cert_pem.encode(), default_backend())
        return _certs_only_response(cert, ca=ca)
        
    except est_presented.NotCarried as e:
        return _deny(client_cert_obj, str(e), 'simplereenroll', asked)
    except AlreadySuperseded:
        logger.warning('EST reenroll: client certificate superseded by a concurrent renewal')
        return Response('Client certificate has been superseded by a newer one', status=403)
    except renewal_identity.RenewalIdentityUnresolved as e:
        # A passing outage (RFC 9110 §15.6.4): the client may send the same request later
        return Response(str(e), status=503, headers={'Retry-After': str(EST_RETRY_AFTER_DEFAULT)})
    except PolicyViolation as e:
        logger.warning(f"EST simplereenroll refused by policy: {e}")
        return Response(f"Policy violation: {e}", status=400)
    except RequestRejected as e:
        logger.warning(f"EST simplereenroll refused: {e}")
        return Response(str(e), status=400)
    except Exception as e:
        logger.error(f"EST simplereenroll failed: {e}")
        return Response("Re-enrollment failed", status=400)


@_labelled_route('/fullcmc', methods=['POST'], endpoint='full_cmc')
def full_cmc(label=None):
    """RFC 7030 §3.2.2: Full CMC is optional and not offered."""
    return Response('Full CMC is not supported by this server', status=501)


@_labelled_route('/csrattrs', methods=['GET'], endpoint='get_csr_attrs')
def get_csr_attrs(label=None):
    """
    EST /csrattrs - Get CSR attributes (RFC 7030 §4.5.2).
    Returns suggested/required CSR attributes for enrollment as a
    DER-encoded CsrAttrs sequence, base64-encoded.
    """
    # RFC 7030 §4.5 recommends serving CSR attributes without requiring
    # client authentication. CsrAttrs ::= SEQUENCE SIZE (0..MAX) OF AttrOrOID.
    der_bytes = _build_csrattrs_der()
    b64_content = _b64_body(der_bytes)
    return Response(
        b64_content,
        status=200,
        mimetype='application/csrattrs',
        headers={'Content-Transfer-Encoding': 'base64'}
    )


@_labelled_route('/serverkeygen', methods=['POST'], endpoint='server_keygen')
def server_keygen(label=None):
    """
    EST /serverkeygen - Server-side key generation (RFC 7030 §3.4).
    Generates key pair and certificate on server. The key is PKCS#8 in clear
    under TLS, or, when the CSR names the mTLS certificate's key, an RFC 5958
    key package signed by the CA's EST key generator inside EnvelopedData (ktri for
    RSA, kari for EC), with algorithms from the CSR's SMIMECapabilities.
    """
    # Defensive: cap body size before parsing. RSA keygen is the most
    # CPU-intensive EST endpoint, so reject obviously-bogus payloads
    # early to limit the damage from a leaked Basic-Auth credential.
    too_big = _enforce_body_limit()
    if too_big is not None:
        return too_big
    bad_content_type = _require_pkcs10_content_type()
    if bad_content_type is not None:
        return bad_content_type

    authenticated, username = _authenticate_est_client()
    if not authenticated:
        return Response(
            'Authentication required',
            status=401,
            headers={'WWW-Authenticate': 'Basic realm="EST"'}
        )

    ca, ca_error = _resolve_est_ca(label)
    if ca is not None:
        refused = _presented_certificate_refusal(ca, 'serverkeygen')
        if refused is not None:
            return refused
    if ca_error:
        return ca_error

    # Capture remote IP for audit BEFORE any failure path so denials
    # are visible too.
    remote_ip = client_ip()
    auth_method = 'mtls' if _trusted_client_cert() else 'basic'

    try:
        csr_data, err = _read_est_body_text()
        if err is not None:
            return err
        if not csr_data:
            return Response('Invalid CSR', status=400)
        
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives.serialization import (
            Encoding, PrivateFormat, NoEncryption
        )
        
        # RFC 7030 §4.4.1 requires the request public key and signature to be
        # ignored. Only the requested subject, attributes, and extensions are
        # consumed before a fresh key pair is generated below.
        csr_der, csr, bad_csr = _load_est_csr(csr_data)
        if bad_csr is not None:
            return bad_csr
        # §4.4.1 treats this CSR as any enrolment's: a tls-unique sent is verified (§3.5)
        linking = _tls_unique_refusal(csr)
        if linking is not None:
            return linking
        key_identifiers = _server_keygen_identifiers(csr)
        mtls_cert_obj = None
        if auth_method == 'mtls':
            client_cert_pem = _trusted_client_cert()
            try:
                mtls_cert_obj = x509.load_pem_x509_certificate(
                    client_cert_pem.encode()
                    if isinstance(client_cert_pem, str)
                    else client_cert_pem,
                    default_backend(),
                )
            except Exception as e:
                logger.error(f"EST serverkeygen: bad client mTLS cert: {e}")
                return Response('Invalid client mTLS certificate', status=400)

        # RFC 7030 §4.4.1.1/§4.4.1.2: a requested key the server lacks ends the request
        if key_identifiers.get(DECRYPT_KEY_IDENTIFIER_OID) is not None:
            logger.warning(
                'EST serverkeygen: symmetric DecryptKeyIdentifier is unsupported'
            )
            return Response('Requested symmetric key is unavailable', status=400)
        asymmetric_id = key_identifiers.get(ASYMMETRIC_DECRYPT_KEY_IDENTIFIER_OID)
        recipient_cert = None
        if asymmetric_id is not None:
            if mtls_cert_obj is None or not hmac.compare_digest(
                    asymmetric_id, _certificate_key_identifier(mtls_cert_obj)):
                logger.warning(
                    'EST serverkeygen: AsymmetricDecryptKeyIdentifier does not '
                    'match the authenticated client certificate'
                    if mtls_cert_obj is not None else
                    'EST serverkeygen: AsymmetricDecryptKeyIdentifier sent with Basic '
                    'authentication, no client certificate to encrypt to'
                )
                return Response('Requested asymmetric key is unavailable', status=400)
            refusal = recipient_refusal(mtls_cert_obj)
            if refusal is not None:
                logger.warning(f'EST serverkeygen: {refusal}')
                return Response(refusal, status=400)
            # RFC 7030 §4.4.2: the key wrap is one the CSR's SMIMECapabilities list
            try:
                key_encryption = choose_key_encryption(
                    mtls_cert_obj.public_key(), smime_capabilities(csr_der))
            except UnsupportedCapabilities as e:
                logger.warning(f'EST serverkeygen: {e}')
                return Response(str(e), status=400)
            except ValueError as e:
                logger.warning(f'EST serverkeygen: malformed SMIMECapabilities: {e}')
                return Response('Malformed SMIMECapabilities attribute', status=400)
            recipient_cert = mtls_cert_obj

        # RFC 7030 implies the subject in the CSR identifies the
        # enrollee. We refuse empty / whitespace-only CNs so a
        # compromised credential can't mint a wildcard or CA-shaped
        # certificate by submitting a blank CSR.
        from cryptography.x509.oid import NameOID
        cn_attrs = csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if not cn_attrs or not str(cn_attrs[0].value).strip():
            AuditService.log_action(
                action='est_serverkeygen_denied',
                resource_type='est',
                details=(
                    f'EST /serverkeygen rejected empty subject CN '
                    f'(auth={auth_method}, user={username}, ip={remote_ip})'
                ),
                success=False,
                username=username,
            )
            return Response('CSR subject must include a non-empty CN', status=400)
        subject_cn = str(cn_attrs[0].value).strip()

        presented = _binding_certificate()
        granted = est_presented.grant(csr, presented) if presented is not None else est_presented.Grant()

        # Audit BEFORE issuing — keeps a record even if signing fails
        # mid-flight or the response is dropped on the wire.
        AuditService.log_action(
            action='est_serverkeygen_request',
            resource_type='est',
            resource_name=subject_cn,
            details=(
                f'EST /serverkeygen subject_cn={subject_cn} '
                f'auth={auth_method} user={username} ip={remote_ip}'
                + (f' by {_asked_by(mtls_cert_obj, presented)}' if mtls_cert_obj is not None else '')
            ),
            success=True,
            username=username,
        )
        
        # RFC 7030 §4.4 leaves the key to the server: the request key's family (its values
        # are ignored) else the CA's, at the CA's strength, bounded by the policies
        try:
            request_key = csr.public_key()
        except Exception:  # an algorithm pyca cannot read: no hint
            request_key = None
        from services.policy_service import PolicyEvaluationService
        from utils.issuance_defaults import digest_for_key, generated_key_algorithm
        from utils.signing_hash import HASH_BY_NAME
        from services.ca.helpers import get_ca_cert_pem
        policies = PolicyEvaluationService.applicable_policies(
            ca.id, None, common_names(csr.subject), [v for t, v in (_san_values(csr) or ()) if t == 'DNSName'])
        alg = generated_key_algorithm(
            x509.load_pem_x509_certificate(get_ca_cert_pem(ca)).public_key(), policies,
            ca_id=ca.id, request_public_key=request_key)
        key = key_algorithms.generate(alg.label)

        # Built before issuance: a package that cannot be signed leaves no certificate behind
        if recipient_cert is None:
            # RFC 7030 §4.4.2: without additional encryption, PrivateKeyInfo under TLS only
            key_der = key.private_bytes(
                encoding=Encoding.DER,
                format=PrivateFormat.PKCS8,
                encryption_algorithm=NoEncryption(),
            )
            key_content_type = 'application/pkcs8'
        else:
            try:
                from services.est_key_generator import key_generator
                ca_cert = _ca_certificate(ca)
                signer_key, signer_cert = key_generator(ca, ca_cert)
                key_der = build_server_generated_key_cms(
                    key, signer_key, signer_cert, recipient_cert, chain=(ca_cert,),
                    key_encryption=key_encryption,
                )
            except Exception as e:
                logger.error(f"EST serverkeygen: the key package could not be signed: {e}")
                return Response(
                    'Server key generation failed: the key package could not be signed',
                    status=500,
                )
            key_content_type = (
                'application/pkcs7-mime; smime-type=server-generated-key'
            )

        # Create a new CSR with the server-generated key while retaining the
        # subject and requested extensions (including SubjectAltName).
        new_csr_builder = x509.CertificateSigningRequestBuilder().subject_name(
            csr.subject
        )
        new_csr_builder = _copy_csr_extensions(new_csr_builder, csr)
        csr_digest = digest_for_key(key)
        new_csr = new_csr_builder.sign(key, HASH_BY_NAME[csr_digest]() if csr_digest else None,
                                       default_backend())
        
        from models import SystemConfig
        validity_days = SystemConfig.query.filter_by(key='est_validity_days').first()
        days = int(validity_days.value) if validity_days else 365
        
        cert_pem, serial = CAService.sign_csr_from_crypto(
            ca=ca, csr=new_csr, validity_days=days, source='est',
            cert_type='device_cert',
            override_san=granted.san, template_ekus=_dotted(granted.ekus),
        )
        
        cert = x509.load_pem_x509_certificate(cert_pem.encode(), default_backend())
        
        # The certificate part exactly matches /simpleenroll: one certificate.
        p7_b64 = _certs_only_base64(cert)

        key_b64 = _b64_body(key_der)
        # MIME parts are framed in CRLF (RFC 2046 4.1.1), their base64 lines too.
        p7_b64, key_b64 = (b.rstrip('\n').replace('\n', '\r\n') for b in (p7_b64, key_b64))

        # Create multipart response
        boundary = 'est-boundary-' + str(serial)[:8]
        body = f"""--{boundary}\r
Content-Type: {PKCS7_CERTS_ONLY}\r
Content-Transfer-Encoding: base64\r
\r
{p7_b64}\r
--{boundary}\r
Content-Type: {key_content_type}\r
Content-Transfer-Encoding: base64\r
\r
{key_b64}\r
--{boundary}--\r
"""
        
        return Response(
            body,
            status=200,
            content_type=f'{MULTIPART_MIXED}; boundary={boundary}'
        )
        
    except est_presented.NotCarried as e:
        return _deny(presented, str(e), 'serverkeygen', csr.subject.rfc4514_string())
    except PolicyViolation as e:
        logger.warning(f"EST serverkeygen refused by policy: {e}")
        return Response(f"Policy violation: {e}", status=400)
    except RequestRejected as e:
        logger.warning(f"EST serverkeygen refused: {e}")
        return Response(str(e), status=400)
    except Exception as e:
        logger.error(f"EST serverkeygen failed: {e}")
        return Response("Server key generation failed", status=400)

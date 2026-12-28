"""
SCEP Service - Simple Certificate Enrollment Protocol orchestration.
Implements RFC 8894 (SCEP).
"""
import base64
import hmac
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

import asn1crypto.cms
import asn1crypto.csr
import asn1crypto.x509
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtensionOID

from config.settings import Config
from fips_mode import FipsRestricted
from models import CA, Certificate, SCEPRequest, db
from services.crl_service import CRLService
from services.settings_registry import effective
from utils.dn_parse import common_names, most_specific_common_name
from utils.eku_validation import add_ocsp_nocheck_if_responder
from utils.leaf_key_usage import constrain_builder_key_usage
from utils.key_codec import refuse_eddsa_key
from utils.csr_extensions import csr_extensions, requested_extensions
from services.ca.ca_signing import IssuerWithdrawn
from utils.ca_serial_counter import next_ca_serial
from utils.pending_decision import lock_pending
from services.cert.unique_subject import SubjectTaken, refuse_taken_subject, successor_holder
from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, utc_now
from utils.signing_ca import chain_refusal
from utils.validity import MIN_VALIDITY_SECONDS, SECONDS_PER_DAY, stored_validity
from utils.file_naming import cert_cert_path

from services.scep.crypto_helpers import (
    AES128_CBC,
    DEFAULT_KEY_TRANSPORT,
    select_response_content_encryption_algorithm,
    select_response_key_transport,
)
from services.scep.message_parser import (
    UnsupportedScepAlgorithm,
    decrypt_for_recipients,
    extract_scep_attributes,
    extract_signer_certificate,
    request_digest_name,
    verify_cms_signature,
)
from services.scep.response_builder import (
    FAIL_BAD_ALG,       # noqa: F401  re-exported for callers
    FAIL_BAD_CERT_ID,   # noqa: F401
    FAIL_BAD_MESSAGE_CHECK,
    FAIL_BAD_REQUEST,
    FAIL_BAD_TIME,      # noqa: F401
    STATUS_FAILURE,     # noqa: F401
    STATUS_PENDING,     # noqa: F401
    STATUS_SUCCESS,     # noqa: F401
    build_cert_rep_pending,
    build_cert_rep_success,
    build_crl_rep_success,
    build_error_response,
)

logger = logging.getLogger(__name__)
DECIDED_MEANWHILE = 'The request was decided meanwhile; the certificate was not issued'


def notify_intune_failure(intune_client, transaction_id, csr_data, description):
    """Tell Intune a request it validated will not be issued; best effort, and never while an approver reads it."""
    from utils.signature_watch import rehearsing
    if intune_client is None or rehearsing():
        return
    try:
        intune_client.send_failure_notification(
            transaction_id, csr_data,
            hresult=0x80004005,  # E_FAIL: no finer-grained mapping available
            description=description[:255],
        )
    except Exception as notify_err:
        logger.error("SCEP: Intune failure notification also failed: %s", notify_err)


class SCEPRequestRefused(ValueError):
    """The CA refuses this request for good (revoked CA, revoked certificate
    being renewed): approving it again later cannot succeed."""


from utils.x509_aki import authority_key_identifier_from_issuer
from services.cert.issued_lookup import find_issued_rows, san_identity_matches
from utils.signing_hash import rsa_padding_for


def _scep_allow_no_challenge() -> bool:
    """Opt-in to allow SCEP auto-approval without a challenge password.

    Default-deny: only a truthy env override re-enables the RFC 8894 §2.4
    unauthenticated-authorisation behaviour, for deployments that gate SCEP
    another way (isolated network, mTLS front).
    """
    return os.environ.get('UCM_SCEP_ALLOW_NO_CHALLENGE', '').lower() in ('1', 'true', 'yes')


def _csr_challenge_password(csr_der: bytes):
    """The CSR's challengePassword, decoded by its DirectoryString type
    (RFC 2985 §5.4.1: every string type MUST be processed), or None."""
    try:
        info = asn1crypto.csr.CertificationRequest.load(csr_der)['certification_request_info']
        for attr in info['attributes']:
            if attr['type'].dotted == '1.2.840.113549.1.9.7' and len(attr['values']):
                return attr['values'][0].native
    except Exception as e:
        logger.debug(f"SCEP: Could not extract challenge from CSR: {e}")
    return None


def _csr_san_names(csr):
    """The CSR's SAN entries as sent, or None without the extension."""
    try:
        return list(requested_extensions(csr).get_extension_for_oid(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value)
    except x509.ExtensionNotFound:
        return None


class SCEPService:
    """SCEP Protocol Implementation (RFC 8894)."""

    # SCEP message types (RFC 8894 §3.2.1.2)
    MSG_TYPE_CERT_REP = 3
    MSG_TYPE_RENEWAL_REQ = 17
    MSG_TYPE_PKI_REQ = 19
    MSG_TYPE_GET_CERT_INITIAL = 20
    MSG_TYPE_GET_CERT = 21
    MSG_TYPE_GET_CRL = 22

    # RFC 8894 §2.4 leaves it to CA policy: a PKCSReq renewal still proves the
    # shared secret; False would let the signature alone suffice.
    PKCSREQ_RENEWAL_COMPARES_CHALLENGE = True

    CAPABILITIES = (
        "POSTPKIOperation",
        "SHA-256",
        "SHA-384",
        "SHA-512",
        "AES",
        "Renewal",
        "GetNextCACert",
        "SCEPStandard",
    )

    # SCEP status codes (mirrors response_builder constants for backward compat)
    STATUS_SUCCESS = STATUS_SUCCESS
    STATUS_FAILURE = STATUS_FAILURE
    STATUS_PENDING = STATUS_PENDING

    # Failure reasons
    FAIL_BAD_ALG = FAIL_BAD_ALG
    FAIL_BAD_MESSAGE_CHECK = FAIL_BAD_MESSAGE_CHECK
    FAIL_BAD_REQUEST = FAIL_BAD_REQUEST
    FAIL_BAD_TIME = FAIL_BAD_TIME
    FAIL_BAD_CERT_ID = FAIL_BAD_CERT_ID

    def __init__(
        self,
        ca_refid: str,
        challenge_password: Optional[str] = None,
        auto_approve: bool = False,
        challenge_expired: bool = False,
        template=None,
        intune_client=None,
        profile_id=None,
    ):
        """
        Initialize SCEP service for a specific CA.

        Args:
            ca_refid: Reference ID of the CA to use for SCEP
            challenge_password: Optional challenge password for enrollment
            auto_approve: If True, automatically approve enrollment requests
            challenge_expired: True when a challenge IS configured but has
                outlived ``scep_challenge_validity``. Kept separate from a
                blank challenge so expiry is an explicit refusal rather than a
                fallback to the weaker no-challenge path.
            template: Optional CertificateTemplate bound to the serving SCEP
                profile (issue #228). When set, its KU/EKU and validity govern
                issuance — the operator explicitly authorised this policy for
                the profile's endpoint — while SANs still come from the CSR.
            intune_client: Optional IntuneScepClient (issue #228 part 2).
                When set, this profile validates its SCEP challenge live
                against Microsoft Intune's API instead of comparing
                ``challenge_password`` locally — Intune issues a per-device
                encrypted+signed blob, not a static secret. The caller
                (get_scep_service) only sets this when the profile's own
                intune_enabled flag is on, and only for auto-approve profiles
                (Intune's flow is a synchronous validate-then-issue round
                trip; there's no human queue on Intune's side to poll).
        """
        self.ca_refid = ca_refid
        self.challenge_password = challenge_password
        self.auto_approve = auto_approve
        self.challenge_expired = challenge_expired
        self.template = template
        self.intune_client = intune_client
        # Recorded on every request this endpoint stores, so that a manual
        # approval later finds the profile (and its template) again
        self.profile_id = profile_id

        self.ca = CA.query.filter_by(refid=ca_refid).first()
        if not self.ca:
            raise ValueError(f"CA not found: {ca_refid}")

        if not self.ca.crt:
            raise ValueError(f"CA {ca_refid} is awaiting its certificate")

        self._config_cache = {}
        # Set per request from its envelope: the reply wraps its key the same way
        self._response_key_transport = DEFAULT_KEY_TRANSPORT
        self._request_digest = None

        self.ca_cert = x509.load_pem_x509_certificate(
            base64.b64decode(self.ca.crt), default_backend()
        )
        # The FIPS refusal of an EdDSA key at construction, read from the certificate: the key
        # itself is loaded on first use only (ca_key)
        if self.ca.prv:
            refuse_eddsa_key(base64.b64decode(self.ca.crt), f"CA '{self.ca.descr}'")
        self._ca_key = None
        # (key, certificate) signing CertRep: the request's recipient once decrypted, else the
        # current RA of a profile serving one, else the CA (None: its gated key, loaded on use)
        self._ra_profile = None
        self.ra_cert = None
        # 'ra' or 'ca': whom the request at hand was encrypted to, for its audit entry
        self._recipient_role = None
        self._default_responder = self._chosen_responder = None

    @property
    def ca_key(self):
        """The CA key as every issuance path loads it (a revoked CA refused, a CA in CA/B Forum mode
        gated), at its first use: GetCACaps, GetCACert and an approval closing a request need none."""
        if self._ca_key is None:
            from services.hsm.ca_key_loader import get_ca_signing_key
            self._ca_key = get_ca_signing_key(self.ca)
        return self._ca_key

    @property
    def _responder(self):
        return self._chosen_responder or (self.ca_key, self.ca_cert)

    @_responder.setter
    def _responder(self, pair):
        self._chosen_responder = pair

    def serve_ra(self, profile):
        """Serve the RA certificate of *profile*, issued or replaced as needed.
        Raises RaUnavailable when none can serve."""
        from services.scep.ra_cert import ra_for_profile
        key, cert = ra_for_profile(profile)
        self._ra_profile = profile
        self.ra_cert = cert
        self._default_responder = self._responder = (key, cert)

    def _recipients(self):
        """(candidates, fallback, refused) for decrypt_for_recipients: the CA alone without RA;
        with one, the profile's RAs in service then the CA. A rid naming another RA of this CA
        (out of service, of a profile without RA, or on the global endpoint) is never tried."""
        from services.scep.message_parser import Recipient
        from services.scep.ra_cert import SOURCE, decrypt_candidates
        if self._ra_profile is None:
            candidates = [Recipient(self.ca_key, self.ca_cert, 'ca')]
        else:
            candidates = decrypt_candidates(self._ra_profile, self.ca)
        held = {c.certificate.serial_number for c in candidates}
        refused = []
        for row in Certificate.query.filter_by(source=SOURCE, caref=self.ca.refid).all():
            try:
                cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
            except Exception:
                continue
            if cert.serial_number not in held:
                refused.append(cert)
        fallback = next((c for c in candidates if c.role == 'ca'), None)
        return candidates, fallback, refused

    # ------------------------------------------------------------------
    # Public protocol methods
    # ------------------------------------------------------------------

    def get_ca_caps(self) -> str:
        """Return the capabilities implemented by this RFC 8894 service."""
        return "\n".join(self.CAPABILITIES)

    def get_ca_cert(self) -> bytes:
        """Return CA certificate in DER format for SCEP GetCACert."""
        return self.ca_cert.public_bytes(serialization.Encoding.DER)

    def get_ca_chain(self) -> list[x509.Certificate]:
        """Return the configured CA followed by its parents up to the root."""
        from utils.ca_chain import walk_ca_chain

        chain = [self.ca_cert]
        for parent in walk_ca_chain(
            self.ca,
            include_start=False,
            on_cycle='raise',
            on_missing='raise',
            cycle_message="Cycle detected in SCEP CA chain",
            missing_message="SCEP CA chain is incomplete",
        ):
            chain.append(x509.load_pem_x509_certificate(
                base64.b64decode(parent.crt), default_backend()
            ))
        return chain

    def process_pkcs_req(self, pkcs7_data: bytes, client_ip: str) -> Tuple[bytes, int]:
        """
        Process a SCEP PKCSReq / RenewalReq / GetCertInitial request.

        Args:
            pkcs7_data: PKCS#7 signed data from client
            client_ip: Client IP address for logging

        Returns:
            Tuple of (PKCS#7 response bytes, HTTP status code)
        """
        # All SCEP error responses are returned with HTTP 200 — failures are
        # signalled inside the signed PKIMessage (RFC 8894 §3.3.2). HTTP-level
        # errors (4xx/5xx) are reserved for transport problems.
        transaction_id = ''
        sender_nonce = None
        challenge_pwd = None
        response_encryption_algorithm = AES128_CBC
        self._responder = self._default_responder
        try:
            content_info = asn1crypto.cms.ContentInfo.load(pkcs7_data)
            if content_info["content_type"].native != "signed_data":
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST, "Expected SignedData"
                ), 200

            signed_data = content_info["content"]
            self._request_digest = request_digest_name(signed_data)
            attrs = extract_scep_attributes(signed_data)
            transaction_id = attrs.get("transactionID") or ''
            message_type = attrs.get("messageType")
            sender_nonce = attrs.get("senderNonce")
            challenge_pwd = attrs.get("challengePassword")
            signing_time = attrs.get("signingTime")

            if signed_data["encap_content_info"]["content_type"].native != "data":
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "SignedData encapsulated content type must be data",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200

            # ---- 1. Outer CMS signature MUST verify (RFC 8894 §3.1) ----
            signer_cert = extract_signer_certificate(signed_data)
            if signer_cert is None:
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Missing signer certificate in SignedData",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200
            try:
                verify_cms_signature(signed_data, signer_cert)
            except InvalidSignature:
                logger.warning(
                    f"SCEP: CMS signature verification failed (client_ip={client_ip})"
                )
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "CMS signature verification failed",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200
            except ValueError as e:
                logger.warning(f"SCEP: CMS signature malformed: {e}")
                return self._create_error_response(
                    self.FAIL_BAD_ALG,
                    str(e) if isinstance(e, FipsRestricted) else "Unsupported or malformed CMS signature",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200

            # ---- 2. Validate mandatory transaction attributes ----
            if not transaction_id:
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST, "Missing transactionID",
                    recipient_nonce=sender_nonce,
                ), 200

            # RFC 8894 specifies a 16-byte senderNonce, but pre-RFC clients
            # (old IOS, embedded stacks, some jscep forks) omit it or send 8
            # bytes. Rejecting them broke enrolled fleets on upgrade — accept
            # with a warning instead (pre-2.200 behaviour).
            if isinstance(sender_nonce, (bytes, bytearray)):
                sender_nonce = bytes(sender_nonce)
                if len(sender_nonce) != 16:
                    logger.warning(
                        "SCEP senderNonce is %d bytes (RFC 8894 specifies 16); "
                        "accepting for compatibility", len(sender_nonce),
                    )
            else:
                if sender_nonce is not None:
                    logger.warning("SCEP senderNonce has unexpected type; ignoring")
                sender_nonce = None

            # signingTime is optional in CMS and RFC 8894 does not require it.
            # Devices without NTP (or with a dead RTC) legitimately drift —
            # enforce the skew only when scep_enforce_signing_time is enabled.
            enforce_signing_time = self._config_flag('scep_enforce_signing_time')
            if isinstance(signing_time, datetime):
                if signing_time.tzinfo is None:
                    signing_time = signing_time.replace(tzinfo=timezone.utc)
                skew_minutes = effective('scep_time_skew_minutes')
                time_skew = abs(datetime.now(timezone.utc) - signing_time)
                if time_skew > timedelta(minutes=skew_minutes):
                    if enforce_signing_time:
                        return self._create_error_response(
                            self.FAIL_BAD_TIME,
                            "signingTime outside the allowed clock skew",
                            transaction_id=transaction_id,
                            recipient_nonce=sender_nonce,
                        ), 200
                    logger.warning(
                        "SCEP signingTime is %s outside the %d-minute skew; "
                        "accepting (enable scep_enforce_signing_time to reject)",
                        time_skew, skew_minutes,
                    )
            elif enforce_signing_time:
                return self._create_error_response(
                    self.FAIL_BAD_TIME,
                    "Missing or invalid signingTime",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200

            logger.debug(
                f"SCEP: txn_id={transaction_id} msg_type={message_type} "
                f"client_ip={client_ip} ca={self.ca_refid}"
            )

            # ---- 3. Validate messageType ----
            supported_enveloped_types = (
                self.MSG_TYPE_PKI_REQ,
                self.MSG_TYPE_RENEWAL_REQ,
                self.MSG_TYPE_GET_CERT_INITIAL,
                self.MSG_TYPE_GET_CERT,
                self.MSG_TYPE_GET_CRL,
            )
            if message_type not in supported_enveloped_types:
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST,
                    f"Unsupported messageType: {message_type}",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            # ---- 4. Decrypt the inner EnvelopedData ----
            encap_content = signed_data["encap_content_info"]
            encrypted_content = encap_content["content"]
            encrypted_bytes = (
                encrypted_content.native
                if hasattr(encrypted_content, "native")
                else bytes(encrypted_content)
            )
            try:
                response_encryption_algorithm = (
                    select_response_content_encryption_algorithm(encrypted_bytes)
                )
                self._response_key_transport = select_response_key_transport(
                    encrypted_bytes
                )
                candidates, fallback, refused = self._recipients()
                message_data, recipient = decrypt_for_recipients(
                    encrypted_bytes, candidates, fallback=fallback, refused=refused)
                # CertRep is signed by whom the request was encrypted to; the CA signs through its gate
                self._responder = None if recipient.role == 'ca' else (recipient.key, recipient.certificate)
                self._recipient_role = recipient.role
                if self._ra_profile is not None and recipient.role == 'ca':
                    logger.warning("SCEP profile %r: client encrypted to the CA, not the RA "
                                   "(txn_id=%s)", self._ra_profile.name, transaction_id)
            except (FipsRestricted, UnsupportedScepAlgorithm) as e:
                return self._create_error_response(
                    self.FAIL_BAD_ALG, str(e),
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200
            except Exception as e:
                logger.error(f"SCEP: Failed to decrypt envelopedData: {e}")
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Failed to decrypt SCEP envelope",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            if message_type in {
                self.MSG_TYPE_GET_CERT_INITIAL,
                self.MSG_TYPE_GET_CERT,
                self.MSG_TYPE_GET_CRL,
            } and self._recipient_requires_password(
                signer_cert
            ) and not self._has_usable_challenge_password(challenge_pwd):
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "challengePassword required for signing-only recipient key",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200

            if message_type == self.MSG_TYPE_GET_CERT_INITIAL:
                return self._handle_get_cert_initial(
                    transaction_id,
                    sender_nonce,
                    signer_cert,
                    challenge_pwd,
                    response_encryption_algorithm,
                ), 200
            if message_type == self.MSG_TYPE_GET_CERT:
                return self._handle_get_cert(
                    message_data,
                    transaction_id,
                    sender_nonce,
                    signer_cert,
                    challenge_pwd,
                    response_encryption_algorithm,
                ), 200
            if message_type == self.MSG_TYPE_GET_CRL:
                return self._handle_get_crl(
                    message_data,
                    transaction_id,
                    sender_nonce,
                    signer_cert,
                    challenge_pwd,
                    response_encryption_algorithm,
                ), 200

            try:
                csr_data = message_data
                csr = x509.load_der_x509_csr(csr_data, default_backend())
            except Exception as e:
                logger.warning(f"SCEP: Malformed CSR: {e}")
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST, "Malformed CSR",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            # ---- 5. Key policy, then CSR self-signature (proof of possession) ----
            # A FIPS provider without ML-DSA cannot verify such a request: its refusal names FIPS.
            from utils.key_type import validate_enrollment_csr
            key_err = validate_enrollment_csr(csr)
            if key_err:
                logger.warning("SCEP: rejecting enrollment key: %s", key_err)
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST, key_err,
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200
            if not csr.is_signature_valid:
                logger.warning(
                    f"SCEP: CSR self-signature invalid "
                    f"(subject={csr.subject.rfc4514_string()})"
                )
                # A hash the server refuses is an unsupported algorithm: badAlg (RFC 8894 §3.2.1.4.5)
                from utils.csr_diagnostics import weak_csr_hash_error
                weak = weak_csr_hash_error(csr)
                return self._create_error_response(
                    self.FAIL_BAD_ALG if weak else self.FAIL_BAD_MESSAGE_CHECK,
                    weak or "CSR signature invalid (proof of possession failed)",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            logger.debug(f"SCEP: CSR parsed, subject={csr.subject.rfc4514_string()}")

            # ---- 6. Also check challengePassword in CSR attributes (scepclient) ----
            if not self._has_usable_challenge_password(challenge_pwd):
                challenge_pwd = _csr_challenge_password(csr_data)

            if self._recipient_requires_password(
                signer_cert
            ) and not self._has_usable_challenge_password(challenge_pwd):
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "challengePassword required for signing-only recipient key",
                    transaction_id=transaction_id,
                    recipient_nonce=sender_nonce,
                ), 200

            # A RenewalReq, or a PKCSReq signed by a certificate this endpoint issued
            issued_here = self._issued_through_this_endpoint(signer_cert)
            renewal = self._is_renewal(message_type, issued_here)

            # ---- 7. Validate challenge password (constant-time), or Intune ----
            # An expired challenge is refused outright: renewals stay allowed
            # because they authenticate with the existing certificate
            # (_validate_renewal), so an expired secret does not strand a fleet
            # that is already enrolled.
            if self.intune_client is not None:
                # Intune-bound profiles don't have a static secret to compare —
                # the "challenge" is a per-device blob only Intune's own API
                # can validate (issue #228 part 2). Renewals still go through
                # this too: Intune's SCEP profiles reissue via a fresh
                # challenge on renewal, same as an initial enrollment.
                try:
                    self.intune_client.validate_request(transaction_id, csr_data)
                except Exception as e:
                    logger.warning(
                        "SCEP: Intune challenge validation failed "
                        "(txn_id=%s client_ip=%s): %s",
                        transaction_id, client_ip, e,
                    )
                    return self._create_error_response(
                        self.FAIL_BAD_MESSAGE_CHECK, "Challenge validation failed",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200
            elif self.challenge_expired and not renewal:
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Challenge password has expired",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            # RFC 8894 §2.4: a RenewalReq signed by a certificate this endpoint
            # issued is authenticated by it (step 8), so its challenge is not
            # compared; any other signer, and a PKCSReq, still needs the secret.
            if (self.intune_client is None and self.challenge_password
                    and not (renewal and issued_here
                             and self._renewal_waives_challenge(message_type))):
                if not self._has_usable_challenge_password(
                    challenge_pwd
                ) or not hmac.compare_digest(
                    challenge_pwd.encode() if isinstance(challenge_pwd, str)
                    else challenge_pwd,
                    self.challenge_password.encode()
                    if isinstance(self.challenge_password, str)
                    else self.challenge_password,
                ):
                    return self._create_error_response(
                        self.FAIL_BAD_MESSAGE_CHECK, "Invalid challenge password",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200

            # ---- 7b. Fail closed: no challenge + auto-approve = anonymous cert ----
            # RFC 8894 §2.4 permits omitting the challengePassword, but then the
            # request "allows for unauthenticated authorisation" and the CA
            # should place it in manual approval mode or reject it. An initial
            # PKCSReq is signed by an ephemeral self-signed key, so with no
            # challenge configured AND auto-approve on, ANY anonymous client on
            # the public /pkiclient.exe endpoint would receive a CA-signed cert.
            # Refuse auto-issuance in that case (manual queue stays allowed, and
            # renewals are authenticated by the existing cert via _validate_renewal).
            # UCM_SCEP_ALLOW_NO_CHALLENGE=1 opts back in for a cloistered network.
            # Intune-bound profiles are exempt: self.intune_client being set
            # means this request already passed Intune's own ValidateRequest
            # above, a real per-device authenticated challenge — it's simply
            # not the local static challenge_password this guard checks for.
            if (
                not renewal
                and self.auto_approve
                and not self.challenge_password
                and self.intune_client is None
                and not _scep_allow_no_challenge()
            ):
                logger.warning(
                    "SCEP: refusing auto-approval with no challengePassword "
                    "configured (set a SCEP challenge or UCM_SCEP_ALLOW_NO_CHALLENGE=1)"
                )
                return self._create_error_response(
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Enrollment requires a challenge password",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            existing = SCEPRequest.query.filter_by(
                transaction_id=transaction_id, ca_refid=self.ca_refid
            ).first()
            # A resent renewal already served archived its signer: answer it from
            # the transaction; only an undelivered policy approval re-checks a revocation
            if (renewal and existing and self._same_key_as_existing(existing, csr)
                    and self._renews_signer(existing, signer_cert)):
                return self._status_for_existing(
                    existing, sender_nonce, signer_cert, challenge_pwd,
                    response_encryption_algorithm,
                ), 200

            # ---- 8. Renewal linkage validation (RFC 8894 §2.3) ----
            if renewal:
                err = self._validate_renewal(signer_cert, csr)
                if err is not None:
                    self._audit_renewal_refusal(signer_cert, err[1], client_ip)
                    return self._create_error_response(
                        err[0], err[1],
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200

            # ---- 8b. Policies, subject bounds and names, once the requester is authenticated ----
            # Before anything is stored: a manual approval must not queue what issuing refuses
            refusal = self._content_refusal(
                csr, signer_cert if renewal else None)
            if refusal:
                logger.warning("SCEP: request refused: %s", refusal)
                self._notify_intune_failure(transaction_id, csr_data, refusal)
                if renewal:
                    self._audit_renewal_refusal(signer_cert, refusal, client_ip)
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST, refusal,
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            # ---- 9. Idempotency (scoped to this CA) ----
            if existing:
                # The certificate issued for this transaction pairs with one
                # key only: another key is a new enrollment mislabelled, and
                # the device could never install what a replay would return.
                if not self._same_key_as_existing(existing, csr):
                    logger.warning(
                        "SCEP: transactionID %s already issued for another key "
                        "(ca=%s), refusing the replay", transaction_id, self.ca_refid,
                    )
                    if renewal:
                        self._audit_renewal_refusal(
                            signer_cert, "transactionID already used with a different key", client_ip)
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST,
                        "transactionID already used with a different key",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200
                return self._status_for_existing(
                    existing,
                    sender_nonce,
                    signer_cert,
                    challenge_pwd,
                    response_encryption_algorithm,
                ), 200

            # ---- 10. Persist new request ----
            scep_req = SCEPRequest(
                transaction_id=transaction_id,
                ca_refid=self.ca_refid,
                csr=base64.b64encode(csr_data).decode("utf-8"),
                status="pending",
                subject=csr.subject.rfc4514_string(),
                client_ip=client_ip,
                profile_id=self.profile_id,
                # A renewal keeps the certificate it was signed with, so
                # that a manual approval renews it (archives it) too
                renewal_of=(base64.b64encode(signer_cert.public_bytes(serialization.Encoding.PEM)).decode("utf-8")
                            if renewal and signer_cert is not None else None),
            )
            db.session.add(scep_req)

            # A policy requiring approval holds the request whatever the
            # profile's auto-approval: the approval queue then decides
            held, gate_error = self._approval_gate(scep_req, csr, renewal, signer_cert if renewal else None)
            if gate_error:
                if renewal:
                    # The gate rolled the request back already; nothing of it rides the entry's commit
                    db.session.rollback()
                    self._audit_renewal_refusal(signer_cert, gate_error, client_ip)
                from services.protocol_approval import NOT_COMBINED
                if gate_error.startswith(NOT_COMBINED):
                    self._notify_intune_failure(transaction_id, csr_data, gate_error)
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST,
                    gate_error if gate_error.startswith(NOT_COMBINED) else "Server error evaluating the request",
                    transaction_id=transaction_id, recipient_nonce=sender_nonce,
                ), 200

            if self.auto_approve and held is None:
                # Stored with its certificate: a row written now would keep the database during the signature
                db.session.rollback()
                scep_req.id = None
                try:
                    cert_refid = self._auto_approve_request(
                        scep_req, csr,
                        renewal_of=signer_cert if renewal else None,
                    )
                except Exception as e:
                    db.session.rollback()
                    logger.error(f"SCEP: auto-approve issuance failed: {e}")
                    # This request already passed Intune's ValidateRequest —
                    # Intune expects to hear about a subsequent failure too,
                    # not just silence. Best-effort: a failed notify here
                    # must not mask the real error back to the device.
                    self._notify_intune_failure(
                        transaction_id, csr_data, getattr(e, 'public_message', str(e)))
                    if renewal:
                        self._audit_renewal_refusal(signer_cert, getattr(e, 'audited', None) or str(e), client_ip)
                    # A refusal for the request's content is the device's to read (RFC 8894 §3.2.1.4)
                    from utils.request_names import RequestRejected
                    from utils.no_expiry import NoExpiryTemplate
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST,
                        str(e) if isinstance(e, (RequestRejected, SubjectTaken))
                        else e.public_message if isinstance(e, NoExpiryTemplate) else "Server error issuing certificate",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200

                db.session.add(scep_req)
                scep_req.status = "approved"
                scep_req.cert_refid = cert_refid
                scep_req.approved_by = "auto"
                scep_req.approved_at = utc_now()

                # Flush (not commit) so the cert row is queryable within this
                # transaction without being durable yet — Intune profiles
                # need the signed cert's real details to notify Intune
                # *before* anything is committed or returned to the device
                # (see scep_service.py's Intune ordering note above step 7,
                # and the plan for issue #228 part 2: Microsoft's own docs
                # only make sense if "issuance" means handing the cert to the
                # device, not the act of signing it).
                try:
                    db.session.flush()
                except Exception as e:
                    db.session.rollback()
                    logger.error(f"SCEP: DB flush failed during auto-approve: {e}")
                    if renewal:
                        self._audit_renewal_refusal(signer_cert, str(e), client_ip)
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST, "Server error persisting request",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200

                cert = Certificate.query.filter_by(refid=cert_refid).first()
                cert_obj = x509.load_pem_x509_certificate(
                    base64.b64decode(cert.crt), default_backend()
                )

                if self.intune_client is not None:
                    try:
                        self.intune_client.send_success_notification(
                            transaction_id, csr_data, cert_obj
                        )
                    except Exception as e:
                        db.session.rollback()
                        logger.error(
                            "SCEP: Intune success notification failed, not "
                            "issuing (txn_id=%s): %s", transaction_id, e,
                        )
                        if renewal:
                            self._audit_renewal_refusal(
                                signer_cert, f'Intune success notification failed: {e}', client_ip)
                        return self._create_error_response(
                            self.FAIL_BAD_REQUEST, "Server error persisting request",
                            transaction_id=transaction_id, recipient_nonce=sender_nonce,
                        ), 200

                try:
                    # Counted after the Intune notice: the count locks the CA row until the commit
                    self._count_issuance()
                    db.session.commit()
                except SubjectTaken as e:
                    # RFC 8894 §3.2.1.4: badRequest, "transaction not permitted"
                    self._notify_intune_failure(transaction_id, csr_data, str(e))
                    if renewal:
                        # The refused certificate must not ride the audit's commit
                        db.session.rollback()
                        self._audit_renewal_refusal(signer_cert, e.audited, client_ip)
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST, str(e),
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200
                except Exception as e:
                    db.session.rollback()
                    logger.error(f"SCEP: DB commit failed during auto-approve: {e}")
                    if isinstance(e, IssuerWithdrawn):
                        self._notify_intune_failure(transaction_id, csr_data, str(e))
                    if renewal:
                        self._audit_renewal_refusal(signer_cert, str(e), client_ip)
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST, "Server error persisting request",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200

                try:
                    from services.webhook_service import emit_cert_issued, emit_cert_renewed
                    if cert:
                        if renewal:
                            emit_cert_renewed(cert.to_dict(), ca_refid=cert.caref)
                        else:
                            emit_cert_issued(cert.to_dict(), ca_refid=cert.caref)
                except Exception as e:
                    logger.error(f"Webhook emit (SCEP issuance) failed: {e}")
                from services.binding_attention import emit_pending
                emit_pending()
                self._audit_issuance(cert, cert_obj, client_ip, signer_cert if renewal else None)
                logger.debug("SCEP: Returning SUCCESS response")
                return self._create_cert_rep_success(
                    cert_obj,
                    transaction_id,
                    sender_nonce,
                    signer_cert,
                    challenge_pwd,
                    response_encryption_algorithm,
                ), 200
            else:
                logger.debug("SCEP: auto_approve=False, returning PENDING")
                try:
                    db.session.commit()
                except Exception as e:
                    db.session.rollback()
                    logger.error(f"SCEP: DB commit failed: {e}")
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST, "Server error persisting request",
                        transaction_id=transaction_id, recipient_nonce=sender_nonce,
                    ), 200
                return self._create_cert_rep_pending(transaction_id, sender_nonce), 200

        except Exception as e:
            # Last-resort sanitized error — never leak str(e) to the wire.
            logger.error(f"SCEP PKCSReq error: {e}", exc_info=True)
            return self._create_error_response(
                self.FAIL_BAD_REQUEST,
                "Internal SCEP processing error",
                transaction_id=transaction_id,
                recipient_nonce=sender_nonce,
            ), 200

    def _handle_get_cert(
        self,
        message_data: bytes,
        transaction_id: str,
        sender_nonce: bytes,
        signer_cert: x509.Certificate,
        challenge_password,
        content_encryption_algorithm: str,
    ) -> bytes:
        """Return a certificate identified by issuer and serial (RFC 8894 §4.5)."""
        try:
            requested = asn1crypto.cms.IssuerAndSerialNumber.load(message_data)
            requested_serial = requested["serial_number"].native
            ca_asn1 = asn1crypto.x509.Certificate.load(self.get_ca_cert())
        except Exception as e:
            logger.warning(f"SCEP GetCert: malformed IssuerAndSerialNumber: {e}")
            return self._create_error_response(
                self.FAIL_BAD_REQUEST, "Malformed IssuerAndSerialNumber",
                transaction_id=transaction_id, recipient_nonce=sender_nonce,
            )

        if requested["issuer"].dump() != ca_asn1.subject.dump():
            return self._create_error_response(
                self.FAIL_BAD_CERT_ID, "Unknown certificate issuer",
                transaction_id=transaction_id, recipient_nonce=sender_nonce,
            )

        from utils.serial_format import canonical_serial
        cert_rows = Certificate.query.filter(
            Certificate.caref == self.ca_refid,
            Certificate.crt.isnot(None),
            Certificate.serial_number == canonical_serial(requested_serial),
        ).all()
        for cert_row in cert_rows:
            try:
                cert = x509.load_pem_x509_certificate(
                    base64.b64decode(cert_row.crt), default_backend()
                )
            except Exception as e:
                logger.error(
                    f"SCEP GetCert: stored certificate {cert_row.id} is invalid: {e}"
                )
                continue
            if (
                cert.serial_number == requested_serial
                and cert.issuer == self.ca_cert.subject
            ):
                return self._create_cert_rep_success(
                    cert,
                    transaction_id,
                    sender_nonce,
                    signer_cert,
                    challenge_password,
                    content_encryption_algorithm,
                )

        return self._create_error_response(
            self.FAIL_BAD_CERT_ID, "Unknown certificate serial number",
            transaction_id=transaction_id, recipient_nonce=sender_nonce,
        )

    def _handle_get_crl(
        self,
        message_data: bytes,
        transaction_id: str,
        sender_nonce: bytes,
        signer_cert: x509.Certificate,
        challenge_password,
        content_encryption_algorithm: str,
    ) -> bytes:
        """Return the configured CA's current CRL (RFC 8894 §4.6)."""
        try:
            requested = asn1crypto.cms.IssuerAndSerialNumber.load(message_data)
            ca_asn1 = asn1crypto.x509.Certificate.load(self.get_ca_cert())
            # RFC 8894 §4.6: the issuer name identifies the CA whose CRL is
            # requested; the serial is that of the certificate whose status is
            # being checked (NOT the CA's own serial). Match on the issuer DN
            # only — UCM serves the single CRL for that CA regardless of which
            # leaf serial the client cited.
            identifies_ca = (
                requested["issuer"].dump() == ca_asn1.subject.dump()
            )
        except Exception as e:
            logger.warning(f"SCEP GetCRL: malformed IssuerAndSerialNumber: {e}")
            return self._create_error_response(
                self.FAIL_BAD_REQUEST, "Malformed IssuerAndSerialNumber",
                transaction_id=transaction_id, recipient_nonce=sender_nonce,
            )

        if not identifies_ca:
            return self._create_error_response(
                self.FAIL_BAD_CERT_ID, "Unknown CA certificate",
                transaction_id=transaction_id, recipient_nonce=sender_nonce,
            )

        try:
            crl_meta = CRLService.get_latest_crl(self.ca.id)
            if crl_meta is None or crl_meta.is_stale or not crl_meta.crl_der:
                crl_meta = CRLService.generate_crl(self.ca.id, username="scep")
            if crl_meta is None or not crl_meta.crl_der:
                raise ValueError("CRL service returned no CRL")
            crl = x509.load_der_x509_crl(crl_meta.crl_der, default_backend())
        except Exception as e:
            logger.warning(f"SCEP GetCRL: current CRL unavailable: {e}")
            return self._create_error_response(
                self.FAIL_BAD_CERT_ID, "CRL is unavailable",
                transaction_id=transaction_id, recipient_nonce=sender_nonce,
            )
        return self._create_crl_rep_success(
            crl,
            transaction_id,
            sender_nonce,
            signer_cert,
            challenge_password,
            content_encryption_algorithm,
        )

    def _handle_get_cert_initial(
        self,
        transaction_id: str,
        sender_nonce,
        signer_cert: x509.Certificate,
        challenge_password,
        content_encryption_algorithm: str,
    ) -> bytes:
        """Polling request (RFC 8894 §3.3.2.2).

        The client re-sends the *same* transactionID it used for the original
        PKCSReq; we look it up scoped to this CA and return the current
        status. The IssuerAndSubject envelope is validated and decrypted by
        the caller, but transactionID is the scoped lookup key.
        """
        existing = SCEPRequest.query.filter_by(
            transaction_id=transaction_id, ca_refid=self.ca_refid
        ).first()
        if not existing:
            return self._create_error_response(
                self.FAIL_BAD_CERT_ID, "Unknown transactionID",
                transaction_id=transaction_id, recipient_nonce=sender_nonce,
            )
        # PENDING and FAILURE carry no encrypted payload. SUCCESS is encrypted
        # to the signer certificate carried by this polling request.
        return self._status_for_existing(
            existing, sender_nonce, signer_cert, challenge_password, content_encryption_algorithm)

    def approve_request(
        self,
        transaction_id: str,
        approved_by: str,
        validity_days: int = 365,
    ) -> Optional[str]:
        """
        Approve a pending SCEP request.

        Returns:
            Certificate refid if successful, None otherwise
        """
        scep_req = SCEPRequest.query.filter_by(
            transaction_id=transaction_id, ca_refid=self.ca_refid
        ).first()
        if not scep_req or scep_req.status != "pending":
            return None

        csr = x509.load_der_x509_csr(base64.b64decode(scep_req.csr), default_backend())
        renewal_of = None
        if scep_req.renewal_of:
            try:
                renewal_of = x509.load_pem_x509_certificate(
                    base64.b64decode(scep_req.renewal_of), default_backend())
            except Exception as e:
                logger.warning(f"SCEP approve_request: stored renewal certificate unreadable, "
                               f"approving as an initial enrolment: {e}")
        try:
            cert_refid = self._auto_approve_request(scep_req, csr, validity_days, renewal_of=renewal_of)
        except SubjectTaken as e:
            # Intune validated this request: it hears of the refusal; the request stays pending
            self._notify_intune_failure(transaction_id, base64.b64decode(scep_req.csr), str(e))
            raise

        # Taken once signed: a rejection or another approval decided during the signature stands
        scep_req = lock_pending(SCEPRequest, scep_req.id)
        if scep_req is None or scep_req.status != "pending":
            db.session.rollback()
            raise ValueError(DECIDED_MEANWHILE)
        scep_req.status = "approved"
        scep_req.cert_refid = cert_refid
        scep_req.approved_by = approved_by
        scep_req.approved_at = utc_now()
        if self.intune_client is not None:
            # As on auto-approval: Intune hears of the certificate before it is committed
            db.session.flush()
            cert = Certificate.query.filter_by(refid=cert_refid).first()
            try:
                self.intune_client.send_success_notification(
                    transaction_id, base64.b64decode(scep_req.csr),
                    x509.load_pem_x509_certificate(base64.b64decode(cert.crt), default_backend()))
            except Exception as e:
                db.session.rollback()
                logger.error("SCEP: Intune success notification failed, not issuing "
                             "(txn_id=%s): %s", transaction_id, e)
                raise ValueError('Intune could not be notified; the certificate was not issued') from e
        try:
            # Counted after the Intune notice: the count locks the CA row until the commit
            self._count_issuance()
            db.session.commit()
        except SubjectTaken as e:
            self._notify_intune_failure(transaction_id, base64.b64decode(scep_req.csr), str(e))
            raise
        except IssuerWithdrawn as e:
            db.session.rollback()
            self._notify_intune_failure(transaction_id, base64.b64decode(scep_req.csr), str(e))
            raise
        except Exception as e:
            db.session.rollback()
            logger.error(f"SCEP approve_request: DB commit failed: {e}")
            return None
        from services.binding_attention import emit_pending
        emit_pending()

        return cert_refid

    def reject_request(self, transaction_id: str, reason: str) -> bool:
        """
        Reject a pending SCEP request.

        Returns:
            True if successful
        """
        scep_req = SCEPRequest.query.filter_by(
            transaction_id=transaction_id, ca_refid=self.ca_refid
        ).first()
        if not scep_req or scep_req.status != "pending":
            return False
        scep_req = lock_pending(SCEPRequest, scep_req.id)
        if scep_req is None or scep_req.status != "pending":
            db.session.rollback()
            return False

        scep_req.status = "rejected"
        scep_req.rejection_reason = reason
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"SCEP reject_request: DB commit failed: {e}")
            return False
        return True

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _recipient_requires_password(signer_cert: x509.Certificate) -> bool:
        """Return whether the signer key cannot receive an RSA KTRI response."""
        return not isinstance(signer_cert.public_key(), rsa.RSAPublicKey)

    @staticmethod
    def _has_usable_challenge_password(challenge_password) -> bool:
        return (
            isinstance(challenge_password, (str, bytes))
            and len(challenge_password) > 0
        )

    def _issued_through_this_endpoint(self, signer_cert: x509.Certificate) -> bool:
        """True when a SCEP request of this profile (NULL: the global endpoint)
        produced the signer certificate."""
        from services.cert.issued_lookup import find_issued_rows
        try:
            refids = [r.refid for r in find_issued_rows(self.ca, signer_cert)]
        except Exception as e:
            logger.warning(f"SCEP renewal: signer lookup failed: {e}")
            return False
        if not refids:
            return False
        query = SCEPRequest.query.filter(SCEPRequest.cert_refid.in_(refids))
        query = query.filter(SCEPRequest.profile_id.is_(None) if self.profile_id is None
                             else SCEPRequest.profile_id == self.profile_id)
        return query.first() is not None

    def _is_renewal(self, message_type, issued_here: bool) -> bool:
        """The one rule: a RenewalReq, or a PKCSReq signed by a certificate this
        endpoint issued (RFC 8894 §2.3 case 2 sent as PKCSReq, §2.4 leaves it to
        CA policy). Intune validates every request itself: its PKCSReq stays an enrollment."""
        if message_type == self.MSG_TYPE_RENEWAL_REQ:
            return True
        return (message_type == self.MSG_TYPE_PKI_REQ and issued_here
                and self.intune_client is None)

    def _renewal_waives_challenge(self, message_type) -> bool:
        """Option A/B switch: whether a renewal's challenge goes uncompared."""
        return (message_type == self.MSG_TYPE_RENEWAL_REQ
                or not self.PKCSREQ_RENEWAL_COMPARES_CHALLENGE)

    def _content_refusal(self, csr, renewal_of):
        """Why issuance would refuse the request's key, hash, subject or names, else None."""
        from utils.request_names import RequestRejected, refuse_malformed_request
        try:
            requested_extensions(csr)  # an empty SAN, an extension that cannot be read
        except RequestRejected as e:
            return str(e)
        from services.compromised_keys import COMPROMISED_CSR, key_revoked_as_compromised
        if key_revoked_as_compromised(csr.public_key()):
            return COMPROMISED_CSR
        _, policy_violations = self._policy_signing_hash(csr)
        if policy_violations:
            return 'Policy violation: ' + '; '.join(policy_violations)
        try:
            refuse_malformed_request(csr.subject, _csr_san_names(csr), renewal_of)
        except RequestRejected as e:
            return str(e)
        return None

    def _notify_intune_failure(self, transaction_id, csr_data, description):
        """Tell Intune a request it validated was refused; best effort, the device still gets the reason."""
        notify_intune_failure(self.intune_client, transaction_id, csr_data, description)

    def _validate_renewal(self, signer_cert: x509.Certificate, csr) \
            -> Optional[Tuple[int, str]]:
        """Validate the signer certificate of a renewal (see _is_renewal).

        Returns ``(failInfo, message)`` if validation fails, ``None`` if OK.

        This is fail-CLOSED: any unexpected exception is treated as a
        validation failure rather than swallowed (the previous behaviour
        allowed renewal forgery if the verify code itself raised).
        """
        try:
            # The signer cert MUST have been issued by this CA.
            try:
                signer_cert.verify_directly_issued_by(self.ca_cert)
            except Exception:
                logger.warning(
                    f"SCEP renewal: signer cert not issued by this CA "
                    f"(subject={signer_cert.subject.rfc4514_string()}, "
                    f"ca={self.ca_refid})"
                )
                return (
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Renewal: signer certificate not issued by this CA",
                )

            # Subject must match the CSR (renewal of the same identity).
            if signer_cert.subject != csr.subject:
                logger.warning(
                    f"SCEP renewal: subject mismatch "
                    f"(signer={signer_cert.subject.rfc4514_string()}, "
                    f"csr={csr.subject.rfc4514_string()})"
                )
                return (
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Renewal: CSR subject must match existing certificate",
                )

            from services.cert.issued_lookup import (
                OK, REVOKED, EXPIRED, NOT_YET_VALID, SUPERSEDED, WINDOWS_PROFILE,
                protocol_renewal_status,
            )
            row, status = protocol_renewal_status(self.ca, signer_cert)
            # Before the validity window: a lapsed Windows certificate is refused, and audited, as one
            if status == WINDOWS_PROFILE:
                from services.windows_profiles import (
                    PROTOCOL_RENEWAL_REFUSED, audit_protocol_renewal_refusal,
                )
                logger.warning(
                    f"SCEP renewal: signer cert refused ({status}) "
                    f"(serial={signer_cert.serial_number}, ca={self.ca_refid})"
                )
                audit_protocol_renewal_refusal('SCEP', row, signer_cert.subject.rfc4514_string())
                return self.FAIL_BAD_MESSAGE_CHECK, f"Renewal: {PROTOCOL_RENEWAL_REFUSED}"

            # The signer cert must still be within its validity period — an
            # attacker who recovers an old/expired key MUST NOT be able to
            # bootstrap a new cert via renewal. RFC 8894 §3.3.2 implies the
            # renewal is performed by a currently-valid certificate.
            # nb/na below are timezone-aware; utc_now() is naive-UTC (project
            # convention), so make now aware too or the comparison raises
            # "can't compare offset-naive and offset-aware datetimes".
            now = utc_now().replace(tzinfo=timezone.utc)
            try:
                nb = signer_cert.not_valid_before_utc
                na = signer_cert.not_valid_after_utc
            except Exception:
                # Older cryptography fallback (naive datetimes)
                nb = signer_cert.not_valid_before.replace(tzinfo=timezone.utc)
                na = signer_cert.not_valid_after.replace(tzinfo=timezone.utc)
            if now < nb or now > na:
                logger.warning(
                    f"SCEP renewal: signer cert outside validity window "
                    f"(serial={signer_cert.serial_number}, nb={nb}, na={na})"
                )
                return (
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Renewal: signer certificate is expired or not yet valid",
                )

            # The signer must be a certificate this CA issued and still
            # holds, not revoked (row or persistent revocation record, the
            # serial column mixing decimal and hexadecimal forms), not
            # expired -- the one rule shared with EST and WSTEP.
            if status != OK:
                logger.warning(
                    f"SCEP renewal: signer cert refused ({status}) "
                    f"(serial={signer_cert.serial_number}, ca={self.ca_refid})"
                )
                return (
                    self.FAIL_BAD_MESSAGE_CHECK,
                    {
                        REVOKED: "Renewal: signer certificate has been revoked",
                        EXPIRED: "Renewal: signer certificate is expired",
                        NOT_YET_VALID: "Renewal: signer certificate is not yet valid",
                        SUPERSEDED: "Renewal: signer certificate has been superseded by a newer one",
                    }.get(status, "Renewal: signer certificate is not recognized"),
                )
            # UCM policy, not an RFC 8894 rule: a renewal keeps the identity,
            # SAN set as well as subject, as EST and WSTEP require
            if not san_identity_matches(signer_cert, csr):
                logger.warning(
                    f"SCEP renewal: SAN mismatch (serial={signer_cert.serial_number})"
                )
                return (
                    self.FAIL_BAD_MESSAGE_CHECK,
                    "Renewal: CSR SubjectAltName must match existing certificate",
                )

        except Exception as e:
            # Fail closed: never accept a renewal we couldn't fully validate.
            logger.error(f"SCEP renewal validation error: {e}", exc_info=True)
            return (
                self.FAIL_BAD_MESSAGE_CHECK,
                "Renewal validation failed",
            )

        return None

    @staticmethod
    def _same_key_as_existing(existing: SCEPRequest, csr) -> bool:
        """The stored CSR is what gets signed, whether the request is still
        pending or already issued: its key is the transaction's key."""
        try:
            stored = x509.load_der_x509_csr(
                base64.b64decode(existing.csr), default_backend()
            )
        except Exception:
            return True
        spki = serialization.PublicFormat.SubjectPublicKeyInfo
        der = serialization.Encoding.DER
        return stored.public_key().public_bytes(der, spki) == \
            csr.public_key().public_bytes(der, spki)

    @staticmethod
    def _renews_signer(existing: SCEPRequest, signer_cert: x509.Certificate) -> bool:
        """True when *existing* is the renewal of *signer_cert*."""
        if not existing.renewal_of:
            return False
        try:
            renewed = x509.load_pem_x509_certificate(
                base64.b64decode(existing.renewal_of), default_backend())
        except Exception:
            return False
        return renewed == signer_cert

    def _approval_gate(self, scep_req, csr, renewal, renewed=None):
        """``(approval, None)`` when a policy holds the request (it stays
        pending, linked to the approval), ``(None, None)`` otherwise,
        ``(None, error)`` when the policies cannot be read (nothing stored)."""
        from services import protocol_approval
        from services.approval_names import organization_of
        cn, dns = protocol_approval.csr_names(csr)
        try:
            db.session.flush()
            approval = protocol_approval.gate_protocol_issuance(
                'scep', ca=self.ca, template_id=getattr(self.template, 'id', None), cn=cn, san_list=dns,
                csr_pem=csr.public_bytes(serialization.Encoding.PEM).decode(),
                identity=f'transaction {scep_req.transaction_id}',
                protocol_ref=protocol_approval.make_ref('scep', scep_req.transaction_id, self.ca_refid),
                renewal=renewal, renewed=renewed, subject=csr.subject,
                extra={'scep_request_id': scep_req.id, 'transaction_id': scep_req.transaction_id,
                       'profile_id': self.profile_id, 'client_ip': scep_req.client_ip,
                       **organization_of(csr.subject)})
        except protocol_approval.ApprovalGateUnavailable as e:
            db.session.rollback()
            return None, str(e)
        if approval is not None:
            logger.info("SCEP: transaction %s held for approval #%s", scep_req.transaction_id, approval.id)
        return approval, None

    def _status_for_existing(
        self,
        existing: SCEPRequest,
        sender_nonce,
        signer_cert: x509.Certificate,
        challenge_password,
        content_encryption_algorithm: str,
    ) -> bytes:
        """Return an appropriate CertRep for an already-seen transaction ID."""
        from services.scep.approval import follow_approval
        follow_approval(existing)
        if existing.status == "approved":
            from services.scep.approval import approved_request
            approval = approved_request(existing)
            if approval is None:
                # Answered SUCCESS when issued (no approval held it): never judged again;
                # a certificate gone since is refused, not left PENDING for ever
                cert = (Certificate.query.filter_by(refid=existing.cert_refid).first()
                        if existing.cert_refid else None)
                if cert is None or not cert.crt:
                    from services import protocol_approval
                    return self._create_error_response(
                        self.FAIL_BAD_REQUEST, protocol_approval.CERTIFICATE_WITHDRAWN,
                        transaction_id=existing.transaction_id, recipient_nonce=sender_nonce)
                return self._create_cert_rep_success(
                    x509.load_pem_x509_certificate(base64.b64decode(cert.crt), default_backend()),
                    existing.transaction_id, sender_nonce, signer_cert, challenge_password,
                    content_encryption_algorithm,
                )
            cert_obj, undelivered = self._deliverable_certificate(existing, approval)
            if cert_obj is not None:
                response = self._create_cert_rep_success(
                    cert_obj,
                    existing.transaction_id,
                    sender_nonce,
                    signer_cert,
                    challenge_password,
                    content_encryption_algorithm,
                )
                if undelivered is not None:
                    from services import protocol_approval
                    protocol_approval.mark_delivered(undelivered)
                return response
            if existing.status == "approved":
                # Delivered before, its certificate gone since: refused, never judged again
                from services import protocol_approval
                return self._create_error_response(
                    self.FAIL_BAD_REQUEST,
                    protocol_approval.CERTIFICATE_WITHDRAWN,
                    transaction_id=existing.transaction_id,
                    recipient_nonce=sender_nonce,
                )

        if existing.status == "rejected":
            return self._create_error_response(
                self.FAIL_BAD_REQUEST,
                existing.rejection_reason or "Request rejected",
                transaction_id=existing.transaction_id,
                recipient_nonce=sender_nonce,
            )

        return self._create_cert_rep_pending(existing.transaction_id, sender_nonce)

    def _deliverable_certificate(self, existing: SCEPRequest, approval):
        """``(certificate, approval still to mark delivered)`` of a request
        *approval* approved, as EST and WSTEP deliver theirs. One delivered
        is never judged again; otherwise no certificate when its row went
        away or the certificate it renews was revoked, and the request (with
        its approval) is then closed."""
        from services import protocol_approval
        cert = Certificate.query.filter_by(refid=existing.cert_refid).first() if existing.cert_refid else None
        if protocol_approval.request_data(approval).get('delivered_at'):
            if cert is None or not cert.crt:
                return None, None
            return x509.load_pem_x509_certificate(base64.b64decode(cert.crt), default_backend()), None
        reason = None
        if cert is None or not cert.crt:
            reason = protocol_approval.CERTIFICATE_WITHDRAWN
        elif existing.renewal_of:
            # Only a revocation refuses it: expired or no longer on record still delivers
            from services.cert.issued_lookup import REVOKED, issued_certificate_status
            renewed = x509.load_pem_x509_certificate(base64.b64decode(existing.renewal_of), default_backend())
            if issued_certificate_status(self.ca, renewed)[1] == REVOKED:
                reason = protocol_approval.RENEWED_REVOKED
        if reason is None:
            return x509.load_pem_x509_certificate(base64.b64decode(cert.crt), default_backend()), approval
        existing.status = "rejected"
        existing.rejection_reason = reason
        db.session.commit()
        protocol_approval.close_withdrawn(approval, reason)
        protocol_approval.mark_delivered(approval)
        logger.warning("SCEP: transaction %s closed before delivery: %s", existing.transaction_id, reason)
        return None, None

    def _config_value(self, key: str):
        if key not in self._config_cache:
            try:
                from models import SystemConfig
                row = SystemConfig.query.filter_by(key=key).first()
                self._config_cache[key] = row.value if row else None
            except Exception:
                self._config_cache[key] = None
        return self._config_cache[key]

    def _config_flag(self, key: str) -> bool:
        return str(self._config_value(key) or '').lower() == 'true'

    def _policies_for(self, csr):
        """``(policies, dns names)`` of this CA and profile template for *csr*."""
        from services.policy_service import PolicyEvaluationService
        try:
            dns = csr_extensions(csr).get_extension_for_oid(
                ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value.get_values_for_type(x509.DNSName)
        except x509.ExtensionNotFound:
            dns = []
        policies = PolicyEvaluationService.applicable_policies(
            self.ca.id, self.template.id if self.template is not None else None,
            common_names(csr.subject), list(dns))
        return policies, list(dns)

    def _policy_signing_hash(self, csr):
        """``(hash to sign with, violations)`` under the issuance policies of
        this CA and profile template: key type, hash (#397) and name count."""
        from services.policy_service import PolicyEvaluationService, key_label_for_public_key
        policies, dns = self._policies_for(csr)
        context = {'operation': 'issuance', 'ca_id': self.ca.id,
                   'subject': most_specific_common_name(csr.subject)}
        from utils.issuance_defaults import template_digest
        digest = template_digest(self.template, self.ca_key)
        sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
            policies, self.ca_key, digest, explicit=False,
            key_type=key_label_for_public_key(csr.public_key()), context=context)
        limit_violations, _, _ = PolicyEvaluationService.enforce_rules(
            policies, dns_name_count=len(dns), context=context)
        return sign_hash, list(violations) + limit_violations + self._san_type_violations(csr)

    def _san_type_violations(self, csr):
        """The profile template's refusal of the CSR's SAN types, as a list."""
        from services.template_service import allowed_san_types, san_type_of, san_type_refusal
        allowed = allowed_san_types(self.template) if self.template is not None else None
        if allowed is None:
            return []
        try:
            names = csr_extensions(csr).get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        except x509.ExtensionNotFound:
            return []
        refusal = san_type_refusal(allowed, [san_type_of(n) for n in names], self.template.name)
        return [refusal] if refusal else []

    def _policy_validity(self, csr, validity_seconds):
        """*validity_seconds* under the policies' validity ceilings; a validity
        that ends past a key-type horizon of the policies is refused."""
        from services.policy_service import (
            PolicyEvaluationService, PolicyViolation, key_label_for_public_key)
        policies, _ = self._policies_for(csr)
        violations, capped, _ = PolicyEvaluationService.enforce_rules(
            policies, key_type=key_label_for_public_key(csr.public_key()),
            validity_seconds=validity_seconds)
        if violations:
            raise PolicyViolation('; '.join(violations))
        return capped

    def _count_issuance(self):
        """Count the issuance _auto_approve_request staged, under the CA row lock, then refuse it
        when its subject is taken (RFC 5280 §4.1.2.6, the CA's unique subject option)."""
        next_ca_serial(self.ca)
        issued, row, renews, sid = self._staged_issuance
        refuse_taken_subject(self.ca, issued, own=[row], renews=renews, requester_sid=sid,
                             source='scep')

    def _auto_approve_request(
        self,
        scep_req: SCEPRequest,
        csr: x509.CertificateSigningRequest,
        validity_days: int = 365,
        renewal_of: Optional[x509.Certificate] = None,
    ) -> str:
        """Issue a certificate for the given SCEP request. Returns the cert refid."""
        # Offline CAs must not sign (consistent with CSR/CRL/TSA signing paths)
        if self.ca.offline:
            raise ValueError(
                f"CA is offline: {self.ca.offline_reason or 'no reason provided'}"
            )
        refusal = chain_refusal(self.ca, "CA is revoked and can no longer sign")
        if refusal:
            raise SCEPRequestRefused(refusal)
        from utils.ca_signing_window import check_issuer_window
        check_issuer_window(self.ca_cert)
        if renewal_of is not None:
            # A manual approval may come after the renewed certificate was revoked
            from services.cert.issued_lookup import REVOKED, WINDOWS_PROFILE, protocol_renewal_status
            status = protocol_renewal_status(self.ca, renewal_of)[1]
            if status == REVOKED:
                raise SCEPRequestRefused('Signing certificate has been revoked')
            if status == WINDOWS_PROFILE:
                from services.windows_profiles import PROTOCOL_RENEWAL_REFUSED
                raise SCEPRequestRefused(PROTOCOL_RENEWAL_REFUSED)
        # A RenewalReq keeps the renewed certificate's SID extension, resolved at signing
        from services.ad_connector.renewal_identity import renewal_requester_sid
        requester_sid = renewal_requester_sid(renewal_of, self.ca_cert, 'SCEP') if renewal_of is not None else None

        # Re-checked here: a manual approval may come after the policies changed
        from services.policy_service import PolicyViolation
        sign_hash, policy_violations = self._policy_signing_hash(csr)
        if policy_violations:
            raise PolicyViolation('; '.join(policy_violations))

        cert_refid = str(uuid.uuid4())
        public_key = csr.public_key()

        _scep_sans = _csr_san_names(csr)
        # The bounds and name syntax every issuance path applies
        from utils.request_names import refuse_malformed_request
        refuse_malformed_request(csr.subject, _scep_sans, renewal_of)

        # Profile template (issue #228): its validity and KU/EKU govern
        # issuance for this endpoint — the operator bound this policy to the
        # profile explicitly. Parsed once here, applied below.
        tpl_ext = {}
        validity_seconds = int(validity_days) * SECONDS_PER_DAY
        if self.template is not None:
            # The template's exact duration (#477), else its days; never one without expiry (#497)
            from utils.no_expiry import protocol_seconds
            validity_seconds = protocol_seconds(self.template) or validity_seconds
            raw_ext = self.template.extensions_template
            try:
                for _ in range(2):  # tolerate double-encoded JSON
                    if isinstance(raw_ext, str):
                        import json as _json
                        raw_ext = _json.loads(raw_ext)
                if isinstance(raw_ext, dict):
                    tpl_ext = raw_ext
            except (ValueError, TypeError):
                tpl_ext = {}

        validity_seconds = self._policy_validity(csr, validity_seconds)
        # A CA in CA/Browser Forum mode: a configured duration capped under BR 6.3.2, the reserved
        # policy of its type, no subscriber SKI, digitalSignature alone for RSA
        from services.cabf import profile as cabf_profile
        cabf_leaf = cabf_profile.in_mode(self.ca_key)
        cabf_notices = []
        validity_seconds = cabf_profile.configured_duration(
            self.ca_key, validity_seconds, int(CERT_NOT_BEFORE_SKEW.total_seconds()), cabf_notices)
        for notice in cabf_notices:
            logger.info('SCEP: %s', notice)

        # Clamp validity to the CA's own expiry — issuing a leaf that outlives
        # its issuer is invalid per RFC 5280 §6.1 and breaks every chain
        # validator the moment the CA expires.
        now = utc_now()
        # Backdated as every other path (#207): the duration runs from now
        not_before = now - CERT_NOT_BEFORE_SKEW
        from utils.validity import bounded_end  # a stored duration applied now never overflows (#497)
        requested_not_after = bounded_end(now, validity_seconds)
        # not_valid_after_utc is timezone-aware; utc_now() is naive-UTC (project
        # convention). Drop the tzinfo so the comparisons below stay naive-vs-naive
        # — mixing the two raises "can't compare offset-naive and offset-aware".
        ca_not_after = self.ca_cert.not_valid_after_utc.replace(tzinfo=None)
        # Leave a small safety margin so we don't issue a cert valid up to the
        # exact second of CA expiry.
        max_not_after = ca_not_after - timedelta(minutes=1)
        if max_not_after <= now or (max_not_after < requested_not_after and
                                    (max_not_after - now).total_seconds() < MIN_VALIDITY_SECONDS):
            # CA already expired (or about to): no leaf issued dead on arrival
            raise ValueError("CA certificate has expired or is about to expire")
        not_after = min(requested_not_after, max_not_after)

        builder = (
            x509.CertificateBuilder()
            .subject_name(csr.subject)
            .issuer_name(self.ca_cert.subject)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(not_before)
            .not_valid_after(not_after)
        )

        # Copy SAN / Key Usage / Extended Key Usage from CSR.
        # CRITICAL: do NOT copy KU/EKU verbatim — a malicious SCEP client can
        # request keyCertSign/cRLSign or arbitrary EKUs in its CSR. Even
        # though we hardcode BasicConstraints(ca=False) below, downstream
        # validators that trust KeyUsage flags (or EKU like 1.3.6.1.5.5.7.3.X)
        # would accept the issued cert for purposes the operator never
        # authorised. Whitelist what an end-entity SCEP cert may legitimately
        # carry.
        # NB: OCSPSigning and timeStamping are deliberately EXCLUDED. A SCEP
        # client that only knows the challenge password must not be able to mint
        # an OCSP delegated-responder cert (which validators trust to sign OCSP
        # responses for the whole CA) or a trusted timestamping cert.
        _ALLOWED_EKU_OIDS = {
            x509.ExtendedKeyUsageOID.SERVER_AUTH,
            x509.ExtendedKeyUsageOID.CLIENT_AUTH,
            x509.ExtendedKeyUsageOID.EMAIL_PROTECTION,
            x509.ExtendedKeyUsageOID.CODE_SIGNING,
            x509.ExtendedKeyUsageOID.IPSEC_IKE,
        }
        # Renewal at par: EKUs the authenticated client's current certificate
        # already carries stay allowed — silently stripping them (e.g. a
        # delegated OCSP responder or TSA cert renewing over SCEP) breaks the
        # service downstream with no error anywhere.
        if renewal_of is not None:
            try:
                old_eku = renewal_of.extensions.get_extension_for_oid(
                    ExtensionOID.EXTENDED_KEY_USAGE
                )
                from utils.eku_validation import PROTOCOL_UNBINDABLE_EKU_OIDS
                extra = {
                    oid for oid in set(old_eku.value) - _ALLOWED_EKU_OIDS
                    # As on the CSR trunk: a delegated responder, a timestamp
                    # authority, an unrestricted or a logon certificate is
                    # never renewed by an enrollee over SCEP, whatever the
                    # previous certificate carried
                    if oid.dotted_string not in PROTOCOL_UNBINDABLE_EKU_OIDS
                }
                if extra:
                    logger.info(
                        "SCEP renewal: preserving existing EKUs %s",
                        [oid.dotted_string for oid in extra],
                    )
                    _ALLOWED_EKU_OIDS = _ALLOWED_EKU_OIDS | extra
            except x509.ExtensionNotFound:
                pass
        # Template-governed KU/EKU (issue #228): when the serving profile is
        # bound to a template, the template's extensions replace whatever the
        # CSR requested — operator policy wins over enrollee wishes, in both
        # directions (the template may also grant EKUs the generic allowlist
        # would strip, because the operator explicitly configured them).
        tpl_ku_names = tpl_ext.get('key_usage') if isinstance(tpl_ext.get('key_usage'), list) else None
        tpl_eku_names = (tpl_ext.get('extended_key_usage')
                         if isinstance(tpl_ext.get('extended_key_usage'), list) else None)
        if tpl_ku_names:
            _ku_flag_map = {
                'digitalsignature': 'digital_signature',
                'keyencipherment': 'key_encipherment',
                'contentcommitment': 'content_commitment',
                'nonrepudiation': 'content_commitment',
                'dataencipherment': 'data_encipherment',
                'keyagreement': 'key_agreement',
            }
            flags = dict(digital_signature=False, content_commitment=False,
                         key_encipherment=False, data_encipherment=False,
                         key_agreement=False, key_cert_sign=False,
                         crl_sign=False, encipher_only=False, decipher_only=False)
            for name in tpl_ku_names:
                attr = _ku_flag_map.get(str(name).lower())
                if attr:
                    flags[attr] = True
            if any(flags.values()):
                builder = builder.add_extension(x509.KeyUsage(**flags), critical=True)
        if tpl_eku_names:
            from utils.eku_validation import normalize_extra_ekus, to_object_identifiers
            tpl_oids, tpl_err = normalize_extra_ekus(tpl_eku_names)
            if tpl_err:
                raise ValueError(f"Invalid template EKUs: {tpl_err}")
            from utils.eku_validation import PROTOCOL_UNBINDABLE_EKU_OIDS
            # Smartcard Logon is the one purpose a SCEP profile may still
            # issue, when Intune validates the requester's identity (the
            # subject and names are then Intune's, not the enrollee's)
            tolerated = {'1.3.6.1.4.1.311.20.2.2'} if self.intune_client is not None else set()
            refused = [o for o in tpl_oids if o in PROTOCOL_UNBINDABLE_EKU_OIDS and o not in tolerated]
            if refused:
                # A binding saved before the rule existed: never issued to a
                # SCEP enrollee, whatever the template says (same as ACME)
                logger.warning(
                    "SCEP: template EKU(s) %s are not issuable to a SCEP "
                    "enrollee; dropped", refused,
                )
                tpl_oids = [o for o in tpl_oids if o not in refused]
            if tpl_oids:
                tpl_eku_oids = to_object_identifiers(tpl_oids)
                builder = builder.add_extension(
                    x509.ExtendedKeyUsage(tpl_eku_oids),
                    critical=False,
                )
                builder = add_ocsp_nocheck_if_responder(builder, tpl_eku_oids)

        try:
            for ext in csr_extensions(csr):
                if ext.oid == ExtensionOID.SUBJECT_ALTERNATIVE_NAME:
                    # RFC 5280 §4.2.1.6: critical when the subject is empty
                    builder = builder.add_extension(
                        ext.value, critical=(len(csr.subject) == 0)
                    )
                elif ext.oid == ExtensionOID.KEY_USAGE:
                    if tpl_ku_names:
                        continue  # template governs Key Usage
                    ku = ext.value
                    # Force-clear bits that would let the cert act as a CA or
                    # sign CRLs. Encipher-only / decipher-only are only valid
                    # when key_agreement is set.
                    safe_key_agreement = bool(ku.key_agreement)
                    safe_ku = x509.KeyUsage(
                        digital_signature=bool(ku.digital_signature),
                        content_commitment=bool(ku.content_commitment),
                        key_encipherment=bool(ku.key_encipherment),
                        data_encipherment=bool(ku.data_encipherment),
                        key_agreement=safe_key_agreement,
                        key_cert_sign=False,
                        crl_sign=False,
                        encipher_only=bool(ku.encipher_only) if safe_key_agreement else False,
                        decipher_only=bool(ku.decipher_only) if safe_key_agreement else False,
                    )
                    builder = builder.add_extension(safe_ku, critical=True)
                elif ext.oid == ExtensionOID.EXTENDED_KEY_USAGE:
                    if tpl_eku_names:
                        continue  # template governs Extended Key Usage
                    safe_ekus = [oid for oid in ext.value if oid in _ALLOWED_EKU_OIDS]
                    if not safe_ekus:
                        # Every EKU the CSR requested was refused. Emitting no
                        # ExtendedKeyUsage extension would hand back a certificate
                        # unrestricted for every purpose (RFC 5280 §4.2.1.12);
                        # fall back to a server/client device profile instead of
                        # silently dropping it (same reasoning as sign_csr).
                        safe_ekus = [
                            x509.ExtendedKeyUsageOID.SERVER_AUTH,
                            x509.ExtendedKeyUsageOID.CLIENT_AUTH,
                        ]
                        logger.warning(
                            "SCEP: all CSR-supplied EKUs were refused; issuing "
                            "with serverAuth+clientAuth instead of an "
                            "unrestricted certificate"
                        )
                    builder = builder.add_extension(
                        x509.ExtendedKeyUsage(safe_ekus), critical=False
                    )
                    builder = add_ocsp_nocheck_if_responder(builder, safe_ekus)
                # All other extensions (BasicConstraints, NameConstraints,
                # PolicyConstraints, AuthorityInfoAccess, custom OIDs, ...)
                # from the CSR are silently dropped — they MUST be set by us
                # below or not at all.
        except x509.ExtensionNotFound:
            pass

        # A CSR that asked for neither gets the same defaults as the CSR
        # trunk: a leaf without Key Usage is unrestricted (RFC 5280
        # §4.2.1.3) and one without EKU is usable for anything
        present = {e.oid for e in builder._extensions}
        if ExtensionOID.KEY_USAGE not in present:
            builder = builder.add_extension(
                x509.KeyUsage(
                    digital_signature=True, key_encipherment=not cabf_leaf,
                    content_commitment=False, data_encipherment=False,
                    key_agreement=False, key_cert_sign=False, crl_sign=False,
                    encipher_only=False, decipher_only=False,
                ),
                critical=True,
            )
        if ExtensionOID.EXTENDED_KEY_USAGE not in present:
            builder = builder.add_extension(
                x509.ExtendedKeyUsage([
                    x509.ExtendedKeyUsageOID.SERVER_AUTH,
                    x509.ExtendedKeyUsageOID.CLIENT_AUTH,
                ]),
                critical=False,
            )
        # The CA chain's NameConstraints (RFC 5280 §4.2.1.10), once the EKUs are
        # settled: they decide whether a dotted CN names a host, so a policy or
        # template EKU refusal comes first. renewal_of grants renewal at par.
        issued_ekus = next(e.value for e in builder._extensions
                           if e.oid == ExtensionOID.EXTENDED_KEY_USAGE)
        from services.trust_store.constraints_mixin import validate_name_constraints
        from utils.request_names import cert_type_for_ekus, cn_may_name_host
        cert_type = cert_type_for_ekus(issued_ekus)
        validate_name_constraints(self.ca_cert, csr.subject, _scep_sans, renewal_of=renewal_of,
                                  cn_may_name_host=cn_may_name_host(cert_type, list(issued_ekus)))

        # Whether the KeyUsage came from the template or the CSR, bits the
        # enrollee's key type cannot honour (keyEncipherment on an EC key)
        # are cleared here, as on every other leaf path (#327).
        builder = constrain_builder_key_usage(builder)

        builder = builder.add_extension(
            x509.BasicConstraints(ca=False, path_length=None), critical=True
        )
        if not cabf_leaf:
            builder = builder.add_extension(
                x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False
            )
        builder = builder.add_extension(
            authority_key_identifier_from_issuer(self.ca_cert),
            critical=False,
        )

        # CRL Distribution Points
        if self.ca.cdp_enabled:
            cdp_urls = [
                url.replace('{ca_refid}', self.ca.url_ref)
                for url in self.ca.get_cdp_urls()
            ]
            if cdp_urls:
                builder = builder.add_extension(
                    x509.CRLDistributionPoints([
                        x509.DistributionPoint(
                            full_name=[x509.UniformResourceIdentifier(url)],
                            relative_name=None,
                            reasons=None,
                            crl_issuer=None,
                        )
                        for url in cdp_urls
                    ]),
                    critical=False,
                )

        # Authority Information Access
        aia_descriptions = []
        if self.ca.ocsp_enabled:
            for uri in self.ca.get_ocsp_urls():
                aia_descriptions.append(
                    x509.AccessDescription(
                        x509.oid.AuthorityInformationAccessOID.OCSP,
                        x509.UniformResourceIdentifier(uri),
                    )
                )
        if self.ca.aia_ca_issuers_enabled:
            for url in self.ca.get_aia_urls():
                aia_descriptions.append(
                    x509.AccessDescription(
                        x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                        x509.UniformResourceIdentifier(
                            url.replace('{ca_refid}', self.ca.url_ref)
                        ),
                    )
                )
        if aia_descriptions:
            builder = builder.add_extension(
                x509.AuthorityInformationAccess(aia_descriptions), critical=False
            )

        # Certificate Policies / CPS
        from utils.qc_statements import (
            add_certificate_policies, add_qc_statements, template_policy_oids)
        policy_oids = template_policy_oids(tpl_ext)
        if cabf_leaf:
            policy_oids = cabf_profile.subscriber_policy_oids(self.ca.cabf_validation_type, policy_oids)
        builder = add_certificate_policies(
            builder, self.ca.cps_uri if self.ca.cps_enabled else None, self.ca.cps_oid, policy_oids)
        builder = add_qc_statements(builder, tpl_ext)
        from utils.custom_extensions import add_custom_extensions, template_custom_extensions
        builder = add_custom_extensions(builder, template_custom_extensions(self.template))
        if requester_sid:
            from services.trust_store.csr_operations_mixin import _ad_security_extension
            builder = builder.add_extension(_ad_security_extension(requester_sid), critical=False)

        # RFC 9608 on the window actually signed (#477)
        from utils.ca_pointer_extensions import apply_short_lived
        builder = apply_short_lived(builder, self.ca)
        cert = builder.sign(self.ca_key, sign_hash, default_backend(),
                            rsa_padding=rsa_padding_for(self.ca_key, sign_hash))
        rows = find_issued_rows(self.ca, renewal_of) if renewal_of is not None else []
        # Refused before the CT logs or Intune hear of it, again under the CA row lock
        refuse_taken_subject(self.ca, cert, renews=rows, requester_sid=requester_sid, source='scep',
                             locked=False)
        # Same CT policy as every other leaf path (a ValueError here is a
        # refusal the SCEP layer reports as a failure)
        # Decided meanwhile: no pre-certificate is left in the CT logs (approve_request decides under the lock)
        stored_id = getattr(scep_req, 'id', None)
        if stored_id is not None:
            decided = db.session.query(SCEPRequest.status).filter_by(id=stored_id).scalar() in ('approved', 'rejected')
        else:  # stored with its certificate: the same request, sent twice, may have been stored by the other
            decided = db.session.query(SCEPRequest.id).filter_by(
                transaction_id=getattr(scep_req, 'transaction_id', None), ca_refid=self.ca_refid).first() is not None
        if decided:
            raise ValueError(DECIDED_MEANWHILE)
        from utils.ct_client import apply_ct_policy
        cert, _ = apply_ct_policy(cert, self.ca_cert, self.ca_key)
        cert_pem = cert.public_bytes(serialization.Encoding.PEM)

        # Extract SANs
        san_dns_list, san_ip_list, san_email_list, san_uri_list = [], [], [], []
        try:
            ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name in ext.value:
                if isinstance(name, x509.DNSName):
                    san_dns_list.append(name.value)
                elif isinstance(name, x509.IPAddress):
                    san_ip_list.append(str(name.value))
                elif isinstance(name, x509.RFC822Name):
                    san_email_list.append(name.value)
                elif isinstance(name, x509.UniformResourceIdentifier):
                    san_uri_list.append(name.value)
        except x509.ExtensionNotFound:
            pass

        cn_value = most_specific_common_name(csr.subject)
        if not cn_value and san_dns_list:
            cn_value = san_dns_list[0]

        cert_obj = Certificate(
            refid=cert_refid,
            caref=self.ca_refid,
            template_id=self.template.id if self.template is not None else None,
            descr=f"SCEP: {csr.subject.rfc4514_string()}",
            crt=base64.b64encode(cert_pem).decode('utf-8'),
            prv=None,
            cert_type=cert_type,
            subject=csr.subject.rfc4514_string(),
            subject_cn=cn_value,
            issuer=cert.issuer.rfc4514_string(),
            serial_number=str(cert.serial_number),
            valid_from=cert.not_valid_before_utc,
            valid_to=cert.not_valid_after_utc,
            san_dns=json.dumps(san_dns_list) if san_dns_list else None,
            san_ip=json.dumps(san_ip_list) if san_ip_list else None,
            san_email=json.dumps(san_email_list) if san_email_list else None,
            san_uri=json.dumps(san_uri_list) if san_uri_list else None,
            source="scep",
            created_by="scep",
        )
        db.session.add(cert_obj)
        if renewal_of is not None:
            # Archived in the same transaction, and claimed once: the scheduler
            # does not renew it again, nor does a concurrent renewal
            from services.ca.ca_signing import RenewedRevoked, _claim_superseded, renewal_lost
            live = next((r for r in rows if not r.archived), None)
            if rows and (live is None or not _claim_superseded(live, renewal_of, cert_obj)):
                db.session.rollback()
                if isinstance(renewal_lost(rows[0], renewal_of), RenewedRevoked):
                    raise SCEPRequestRefused('Signing certificate has been revoked')
                raise ValueError('Signing certificate has been superseded by a newer one')
        cert_obj.subject_holder = successor_holder(None, rows)
        self._staged_issuance = (cert, cert_obj, rows, requester_sid)

        Config.CERT_DIR.mkdir(parents=True, exist_ok=True)
        with open(cert_cert_path(cert_obj), "wb") as f:
            f.write(cert_pem)

        return cert_refid

    # ------------------------------------------------------------------
    # Private wrappers — delegate to response_builder / crypto_helpers
    # ------------------------------------------------------------------

    def _served(self):
        """The profile and whom the request was encrypted to (RA or CA), as the audit names them."""
        from models.scep import ScepProfile
        profile = db.session.get(ScepProfile, self.profile_id) if self.profile_id else None
        return (f'profile {profile.name}' if profile is not None else 'global endpoint') + (
            f", encrypted to the {'CA' if self._recipient_role == 'ca' else 'RA'}" if self._recipient_role else '')

    def _audit_renewal_refusal(self, signer_cert, reason, client_ip):
        """As WSTEP's Certificate binding: a refusal audited only for a signer stored under this CA,
        its key proven, so anonymous refusals do not fill the log; a Windows one is audited apart."""
        from services.audit.staging import stage_audit_entry
        from services.windows_profiles import PROTOCOL_RENEWAL_REFUSED
        from utils.db_transaction import safe_commit
        if PROTOCOL_RENEWAL_REFUSED in reason or not find_issued_rows(self.ca, signer_cert):
            return
        stage_audit_entry(action='certificate.renewed', resource_type='certificate', username='scep',
                          resource_name=signer_cert.subject.rfc4514_string(), success=False,
                          details=(f'SCEP renewal refused from {client_ip}: {reason} '
                                   f'(old serial {signer_cert.serial_number}, {self._served()})'))
        safe_commit(logger, 'SCEP audit commit failed')

    def _audit_issuance(self, row, cert, client_ip, renewed=None):
        """The issuance entry, once the certificate is committed (as WSTEP's): the profile, and
        whether the request was encrypted to the RA or to the CA. Never fails the answer."""
        from services.audit.staging import stage_audit_entry
        from utils.db_transaction import safe_commit
        served = self._served()
        if renewed is not None:
            action, details = 'certificate.renewed', (
                f'SCEP renewal from {client_ip}: old serial {renewed.serial_number}, '
                f'new serial {cert.serial_number} ({served})')
        else:
            action = 'certificate.issued'
            details = f'SCEP enrollment from {client_ip}: serial {cert.serial_number} ({served})'
        stage_audit_entry(action=action, resource_type='certificate',
                          resource_id=str(row.id) if row is not None else None,
                          resource_name=cert.subject.rfc4514_string(), username='scep', details=details)
        safe_commit(logger, 'SCEP audit commit failed')

    def _create_cert_rep_success(
        self,
        cert: x509.Certificate,
        transaction_id: str,
        sender_nonce,
        recipient_cert: x509.Certificate,
        challenge_password=None,
        content_encryption_algorithm: str = AES128_CBC,
    ) -> bytes:
        return build_cert_rep_success(
            cert,
            transaction_id,
            sender_nonce,
            recipient_cert,
            self._responder[1],
            self._responder[0],
            challenge_password=challenge_password,
            content_encryption_algorithm=content_encryption_algorithm,
            key_transport=self._response_key_transport,
            request_digest=self._request_digest,
        )

    def _create_crl_rep_success(
        self,
        crl: x509.CertificateRevocationList,
        transaction_id: str,
        sender_nonce: bytes,
        recipient_cert: x509.Certificate,
        challenge_password=None,
        content_encryption_algorithm: str = AES128_CBC,
    ) -> bytes:
        return build_crl_rep_success(
            crl,
            transaction_id,
            sender_nonce,
            recipient_cert,
            self._responder[1],
            self._responder[0],
            challenge_password=challenge_password,
            content_encryption_algorithm=content_encryption_algorithm,
            key_transport=self._response_key_transport,
            request_digest=self._request_digest,
        )

    def _create_cert_rep_pending(
        self, transaction_id: str, sender_nonce
    ) -> bytes:
        return build_cert_rep_pending(
            transaction_id, sender_nonce, *self._responder,
            request_digest=self._request_digest,
        )

    def _create_error_response(
        self,
        fail_info: int,
        message: str,
        transaction_id: str = '',
        recipient_nonce=None,
    ) -> bytes:
        return build_error_response(
            fail_info, message, *self._responder,
            transaction_id=transaction_id,
            recipient_nonce=recipient_nonce,
            request_digest=self._request_digest,
        )

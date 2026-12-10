"""
mTLS Authentication Service
Handle client certificate authentication
"""
from typing import Optional, Tuple
from datetime import datetime, timezone
from models import db, User
from models.auth_certificate import AuthCertificate
from services.certificate_parser import CertificateParser
import base64
import logging
import threading
from time import monotonic
from utils.datetime_utils import utc_now
from utils.db_transaction import commit_or_rollback

logger = logging.getLogger(__name__)

# Set by the middleware around its per-request check: a refusal is logged at warning once per
# sign-in request (sign-in page detection, certificate login, unlock), not by every API call
QUIET_FLAG = '_mtls_refusals_quiet'


# A revoked certificate presented on the API warns once per enrolment (or issuer and serial)
# and per WARN_EVERY seconds, in this worker's memory: per worker and per node, never audited
WARN_EVERY = 15 * 60
WARNED_MAX = 1024
_WARNED = {}
_WARNED_LOCK = threading.Lock()


def _first_warning(key) -> bool:
    """True when ``key`` was not warned of within WARN_EVERY seconds, and records it now."""
    now = monotonic()
    with _WARNED_LOCK:
        for old in [k for k, at in _WARNED.items() if now - at >= WARN_EVERY]:
            del _WARNED[old]
        if key in _WARNED:
            return False
        while len(_WARNED) >= WARNED_MAX:
            del _WARNED[next(iter(_WARNED))]
        _WARNED[key] = now
        return True


def _refused(message, revoked_key=None):
    """A refusal is a warning on a sign-in request; on another request, debug, except a revoked
    certificate or issuer (``revoked_key``), a warning once per WARN_EVERY."""
    from flask import g, has_request_context
    in_request = has_request_context()
    quiet = in_request and g.get(QUIET_FLAG, False)
    if revoked_key is not None:
        # One warning per request at most: the middleware's check and the route's own
        warned_here = g.setdefault('_mtls_warned_keys', set()) if in_request else set()
        first = _first_warning(revoked_key)
        quiet = revoked_key in warned_here or (quiet and not first)
        if not quiet:
            warned_here.add(revoked_key)
    logger.log(logging.DEBUG if quiet else logging.WARNING, message)


class MTLSAuthService:
    """Service for mTLS (client certificate) authentication"""
    
    @staticmethod
    def authenticate_certificate(cert_info: dict) -> Tuple[Optional[User], Optional[AuthCertificate], str]:
        """
        Authenticate user by client certificate
        
        Args:
            cert_info: Dictionary with certificate information from parser
            
        Returns:
            Tuple of (User, AuthCertificate, error_message)
            Returns (None, None, error) if authentication fails
        """
        if not cert_info:
            return None, None, "No certificate information provided"
        
        serial = cert_info.get('serial')
        fingerprint = cert_info.get('fingerprint')
        
        if not serial:
            return None, None, "Certificate serial number not found"
        
        # By (issuer, serial) in any stored form, the fingerprint telling same-serial ones apart
        from services.mtls_enrollment import presented_enrolment
        auth_cert = presented_enrolment(cert_info)
        
        # If not found by serial, try fingerprint
        if not auth_cert and fingerprint:
            auth_cert = AuthCertificate.query.filter_by(cert_fingerprint=fingerprint).first()
        
        if not auth_cert:
            _refused(f"Certificate not enrolled: serial={serial}, fingerprint={fingerprint}")
            return None, None, "Certificate not enrolled"

        # The enrolment found by serial must be THIS certificate: another
        # certificate enrolled under the same serial number (a forged one
        # imported to squat it) must not open the enrolled account
        from services.mtls_enrollment import normalized_fingerprint
        presented = normalized_fingerprint(fingerprint)
        stored = normalized_fingerprint(auth_cert.cert_fingerprint)
        if presented and stored and presented[0] == stored[0] and presented[1] != stored[1]:
            _refused(f"Certificate fingerprint does not match enrolment: serial={serial}")
            return None, None, "Certificate not enrolled"
        if cert_info.get('cert_pem') and auth_cert.cert_pem:
            try:
                from cryptography import x509 as _x509
                from cryptography.hazmat.primitives import serialization as _ser
                presented_der = _x509.load_pem_x509_certificate(
                    cert_info['cert_pem'].encode('utf-8')).public_bytes(_ser.Encoding.DER)
                enrolled_der = _x509.load_pem_x509_certificate(
                    bytes(auth_cert.cert_pem)).public_bytes(_ser.Encoding.DER)
            except Exception:
                presented_der = enrolled_der = None
            if presented_der is not None and presented_der != enrolled_der:
                _refused(f"Certificate does not match enrolment: serial={serial}")
                return None, None, "Certificate not enrolled"
        
        # A revoked certificate opens no session, whatever the proxy checked:
        # the enrolment's own row (or its persistent revocation record)
        from services.mtls_enrollment import certificate_row_for, issuing_ca_for
        row = certificate_row_for(auth_cert)
        revoked = bool(row is not None and row.revoked)
        if not revoked:
            try:
                from cryptography import x509 as _x509
                from models import CA as _CA
                from services.cert.issued_lookup import REVOKED, issued_certificate_status
                enrolled = None
                if row is not None and row.crt:
                    enrolled = _x509.load_pem_x509_certificate(base64.b64decode(row.crt))
                elif auth_cert.cert_pem:
                    enrolled = _x509.load_pem_x509_certificate(bytes(auth_cert.cert_pem))
                issuer = None
                if row is not None and row.caref:
                    issuer = _CA.query.filter_by(refid=row.caref).first()
                if issuer is None and enrolled is not None:
                    issuer = issuing_ca_for(enrolled)
                # The name stands for the issuer only when no certificate can be read to check it
                if issuer is None and enrolled is None and auth_cert.cert_issuer:
                    from utils.cert_issuer import self_signed_first
                    issuer = next(iter(self_signed_first(
                        _CA.query.filter(_CA.subject == auth_cert.cert_issuer).order_by(_CA.id).all())), None)
                if issuer is None and row is None:
                    # RFC 5280 §6.3: neither issuer nor certificate record, no status to read; never
                    # taken for not revoked (a foreign certificate imported keeps its row's status)
                    _refused(f"Certificate issuer not found: serial={serial}, user_id={auth_cert.user_id}")
                    return None, None, "Certificate issuer not found"
                from utils.signing_ca import issuer_refusal
                refusal = issuer_refusal(issuer, 'Certificate') if issuer is not None else None
                if refusal:  # RFC 5280 §6.1.3(a)(3): the whole path
                    _refused(f"{refusal}: serial={serial}, user_id={auth_cert.user_id}",
                             revoked_key=('enrolment', auth_cert.id))
                    return None, None, refusal
                if issuer is not None and enrolled is not None:
                    # The row may be gone (certificate deleted after its
                    # revocation): the persistent revocation record remains
                    revoked = issued_certificate_status(issuer, enrolled)[1] == REVOKED
                elif issuer is not None:
                    from models import RevokedSerial as _RevokedSerial
                    from utils.serial_format import canonical_serial
                    # No PEM to tell the records of one name apart: any of them closes it
                    refids = [r for (r,) in _CA.query.filter(_CA.subject == issuer.subject).with_entities(_CA.refid)]
                    variants = set()
                    for base in (10, 16):
                        try:
                            variants.add(canonical_serial(int(str(auth_cert.cert_serial), base)))
                        except ValueError:
                            continue
                    revoked = bool(variants) and _RevokedSerial.query.filter(
                        _RevokedSerial.caref.in_(set(refids) | {issuer.refid}),
                        _RevokedSerial.serial_number.in_(variants),
                    ).first() is not None
            except Exception as exc:
                logger.warning(f"mTLS: revocation check skipped for serial={serial}: {exc}")
        if revoked:
            _refused(f"Certificate revoked: serial={serial}, user_id={auth_cert.user_id}",
                     revoked_key=('enrolment', auth_cert.id))
            return None, None, "Certificate has been revoked"

        # Check if certificate is enabled
        if not auth_cert.enabled:
            _refused(f"Certificate disabled: serial={serial}, user_id={auth_cert.user_id}")
            return None, None, "Certificate is disabled"
        
        # Check validity dates if available
        if cert_info.get('valid_until'):
            valid_until = cert_info['valid_until']
            now = datetime.now(timezone.utc) if valid_until.tzinfo else utc_now()
            if now > valid_until:
                _refused(f"Certificate expired: serial={serial}")
                return None, None, "Certificate has expired"
        
        if cert_info.get('valid_from'):
            valid_from = cert_info['valid_from']
            now = datetime.now(timezone.utc) if valid_from.tzinfo else utc_now()
            if now < valid_from:
                _refused(f"Certificate not yet valid: serial={serial}")
                return None, None, "Certificate is not yet valid"
        
        # Get associated user
        user = db.session.get(User, auth_cert.user_id)
        
        if not user:
            logger.error(f"User not found for certificate: user_id={auth_cert.user_id}")
            return None, None, "User not found"
        
        if not user.active:
            _refused(f"User account disabled: user_id={user.id}")
            return None, None, "User account is disabled"
        
        # Update last used timestamp
        auth_cert.last_used_at = utc_now()
        if not commit_or_rollback(logger, "Failed to update auth_cert.last_used_at"):
            # Non-critical telemetry — let auth proceed
            pass
        
        logger.info(f"Certificate authentication successful: user={user.username}, serial={serial}")
        return user, auth_cert, ""
    
    @staticmethod
    def enroll_certificate(user_id: int, cert_pem: str, name: Optional[str] = None) -> Tuple[bool, str, Optional[AuthCertificate]]:
        """
        Enroll a client certificate for a user
        
        Args:
            user_id: User ID to associate certificate with
            cert_pem: PEM-encoded certificate
            name: Optional friendly name for the certificate
            
        Returns:
            Tuple of (success, message, AuthCertificate)
        """
        # Parse certificate
        cert = CertificateParser.parse_pem_certificate(cert_pem)
        
        if not cert:
            return False, "Invalid certificate format", None
        
        cert_info = CertificateParser.extract_certificate_info(cert)
        
        # Check if certificate already enrolled
        from services.mtls_enrollment import enrolments_of
        if enrolments_of(cert.serial_number, cert.issuer):
            return False, "Certificate already enrolled", None
        
        # Check validity
        if not cert_info['is_valid']:
            return False, "Certificate is not valid (expired or not yet valid)", None
        
        # Create auth certificate record
        auth_cert = AuthCertificate(
            user_id=user_id,
            cert_serial=cert_info['serial'],
            cert_subject=cert_info['subject_dn'],
            cert_issuer=cert_info['issuer_dn'],
            cert_fingerprint=cert_info['fingerprint'],
            name=name or cert_info.get('common_name') or f"Certificate {cert_info['serial'][:8]}",
            valid_from=cert_info['valid_from'],
            valid_until=cert_info['valid_until'],
            enabled=True
        )
        
        db.session.add(auth_cert)
        if not commit_or_rollback(logger, f"Failed to enroll mTLS certificate for user_id={user_id}"):
            return False, "Failed to persist enrolled certificate", None
        
        logger.info(f"Certificate enrolled: user_id={user_id}, serial={cert_info['serial']}")
        return True, "Certificate enrolled successfully", auth_cert
    
    @staticmethod
    def revoke_certificate(cert_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
        """
        Revoke (disable) a client certificate
        
        Args:
            cert_id: AuthCertificate ID
            user_id: Optional user ID for authorization check
            
        Returns:
            Tuple of (success, message)
        """
        auth_cert = db.session.get(AuthCertificate, cert_id)
        
        if not auth_cert:
            return False, "Certificate not found"
        
        # Check authorization if user_id provided
        if user_id and auth_cert.user_id != user_id:
            user = db.session.get(User, user_id)
            if not user or user.role != 'admin':
                return False, "Not authorized to revoke this certificate"
        
        auth_cert.enabled = False
        if not commit_or_rollback(logger, f"Failed to revoke auth_cert id={cert_id}"):
            return False, "Failed to persist revocation"
        from auth.certificate_sessions import close_certificate_sessions
        close_certificate_sessions([auth_cert], 'enrolment disabled')
        
        logger.info(f"Certificate revoked: id={cert_id}, serial={auth_cert.cert_serial}")
        return True, "Certificate revoked successfully"
    
    @staticmethod
    def delete_certificate(cert_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
        """
        Delete a client certificate
        
        Args:
            cert_id: AuthCertificate ID
            user_id: Optional user ID for authorization check
            
        Returns:
            Tuple of (success, message)
        """
        auth_cert = db.session.get(AuthCertificate, cert_id)
        
        if not auth_cert:
            return False, "Certificate not found"
        
        # Check authorization
        if user_id and auth_cert.user_id != user_id:
            user = db.session.get(User, user_id)
            if not user or user.role != 'admin':
                return False, "Not authorized to delete this certificate"
        
        serial = auth_cert.cert_serial
        db.session.delete(auth_cert)
        if not commit_or_rollback(logger, f"Failed to delete auth_cert id={cert_id}"):
            return False, "Failed to delete certificate"
        
        logger.info(f"Certificate deleted: id={cert_id}, serial={serial}")
        return True, "Certificate deleted successfully"
    
    @staticmethod
    def is_mtls_enabled() -> bool:
        """
        Check if mTLS authentication is enabled globally

        Strict, like gunicorn_config and app.py: those configure the TLS
        socket, and reading `yes` as enabled here made the service believe a
        client certificate was required while the socket asked for none.

        Returns:
            True if mTLS is enabled
        """
        from services.settings_registry import effective

        return effective('mtls_enabled')
    
    @staticmethod
    def get_user_certificates(user_id: int) -> list:
        """
        Get all certificates for a user
        
        Args:
            user_id: User ID
            
        Returns:
            List of AuthCertificate objects
        """
        return AuthCertificate.query.filter_by(user_id=user_id).all()

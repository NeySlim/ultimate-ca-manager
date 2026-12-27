"""
Users mTLS Certificate Management Routes (Admin)
"""

from . import bp
from flask import request, g
import base64
import hashlib
import logging
import uuid

from cryptography import x509 as cx509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

from auth.unified import refuse_api_key_on_own_account, require_auth
from auth.session_reverify import confirm_account_holder
from utils.json_body import sent_json_object
from utils.response import success_response, error_response, created_response, no_content_response
from utils.db_transaction import safe_commit
from models import db, User, Certificate, CA
from services.audit_service import AuditService
from services.ca.ca_signing import IssuerWithdrawn
from utils.key_codec import load_pem_bytes
from utils.dn_parse import most_specific_common_name
from utils.certificate_readability import UnreadableCertificate, require_readable_extensions
from utils.issuance_defaults import browser_key_type
from utils.validity import days_rule, requested_seconds
from utils import notices as notices_mod
from services.mtls_enrollment import parse_validity_days, remove_enrolment

logger = logging.getLogger(__name__)


@bp.route('/api/v2/users/<int:user_id>/mtls/certificates', methods=['GET'])
@require_auth(['admin:users'])
def list_user_mtls_certificates(user_id):
    """List mTLS certificates for a specific user (admin only)."""
    from models.auth_certificate import AuthCertificate

    target_user = db.session.get(User, user_id)
    if not target_user:
        return error_response('User not found', 404)

    certs = AuthCertificate.query.filter_by(user_id=user_id).order_by(AuthCertificate.created_at.desc()).all()
    return success_response(data=[c.to_dict() for c in certs])


@bp.route('/api/v2/users/<int:user_id>/mtls/certificates', methods=['POST'])
@require_auth(['admin:users'])
def create_user_mtls_certificate(user_id):
    """Generate or import an mTLS certificate for a user (admin only)."""
    refused = refuse_api_key_on_own_account(user_id)
    if refused:
        return refused
    from models import Certificate, CA, SystemConfig
    from models.auth_certificate import AuthCertificate
    from services.cert_service import CertificateService

    target_user = db.session.get(User, user_id)
    if not target_user:
        return error_response('User not found', 404)

    data, refused = sent_json_object()
    if refused:
        return refused

    def holder_refused():
        # A certificate for yourself signs you in alone: prove the holder, as /api/v2/mtls
        # does, last before writing (an authenticator code is spent by the check)
        return confirm_account_holder(g.current_user, data) if user_id == g.current_user.id else None

    mode = data.get('mode', 'generate')  # 'generate' or 'import'

    if mode == 'import':
        pem_text = data.get('pem', '').strip()
        name = data.get('name', '').strip()
        if not pem_text:
            return error_response('PEM certificate data is required', 400)

        try:
            if not pem_text.startswith('-----BEGIN'):
                try:
                    pem_text = base64.b64decode(pem_text).decode('utf-8')
                except Exception:
                    return error_response('Invalid certificate format', 400)
            pem_bytes = pem_text.encode('utf-8')
            cert_obj = cx509.load_pem_x509_certificate(pem_bytes, default_backend())
        except Exception as e:
            return error_response('Invalid PEM certificate data', 400)
        try:
            require_readable_extensions(cert_obj)
        except UnreadableCertificate as e:
            return error_response(str(e), 400)

        serial = str(cert_obj.serial_number)
        subject_dn = cert_obj.subject.rfc4514_string()
        issuer_dn = cert_obj.issuer.rfc4514_string()
        fingerprint = hashlib.sha256(cert_obj.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
        valid_from = cert_obj.not_valid_before_utc if hasattr(cert_obj, 'not_valid_before_utc') else cert_obj.not_valid_before
        valid_until = cert_obj.not_valid_after_utc if hasattr(cert_obj, 'not_valid_after_utc') else cert_obj.not_valid_after

        from services.mtls_enrollment import enrolments_of
        if enrolments_of(cert_obj.serial_number, cert_obj.issuer):
            return error_response('This certificate is already enrolled', 409)

        cn = most_specific_common_name(cert_obj.subject) or ''

        cert_name = name or cn or f"Imported {serial[:8]}"

        # Create Certificate record if not exists (#85: match by serial+issuer+fingerprint)
        from services.smart_import.validator import find_existing_cert_by_identity
        existing_cert = find_existing_cert_by_identity(
            Certificate, serial, issuer_dn, pem_text
        )
        # Linked only to the CA whose key signed it, never to a namesake
        from services.mtls_enrollment import issuing_ca_for
        issuer_ca = issuing_ca_for(cert_obj)
        # Refused as the self-service route refuses it: by its row or by its CA's record
        from services.cert.issued_lookup import persisted_revocation
        if (existing_cert is not None and existing_cert.revoked) or (
                issuer_ca is not None and persisted_revocation(issuer_ca, cert_obj.serial_number) is not None):
            return error_response('This certificate has been revoked', 400)
        refused = holder_refused()
        if refused:
            return refused
        created = existing_cert is None
        if created:
            existing_cert = Certificate(
                refid=str(uuid.uuid4()),
                descr=cert_name,
                caref=issuer_ca.refid if issuer_ca else None,
                crt=base64.b64encode(pem_bytes).decode('utf-8'),
                cert_type='usr_cert',
                subject=subject_dn,
                subject_cn=cn,
                issuer=issuer_dn,
                serial_number=serial,
                valid_from=valid_from,
                valid_to=valid_until,
                created_by=target_user.username,
            )
            from services.cert.issued_lookup import apply_persisted_revocation
            apply_persisted_revocation(existing_cert)
            db.session.add(existing_cert)
            db.session.flush()

        auth_cert = AuthCertificate(
            user_id=user_id,
            cert_serial=serial,
            cert_subject=subject_dn,
            cert_issuer=issuer_dn,
            cert_fingerprint=fingerprint,
            cert_pem=pem_bytes,
            name=cert_name,
            valid_from=valid_from,
            valid_until=valid_until,
            enabled=True,
        )
        db.session.add(auth_cert)
        ok, _err = safe_commit(logger, "Failed to import mTLS certificate")
        if not ok:
            return _err

        AuditService.log_action(
            action='admin_mtls_import',
            resource_type='certificate',
            resource_name=auth_cert.name,
            details=f'Admin imported mTLS cert for user {target_user.username}',
            success=True,
        )
        if created:
            from services.webhook_service import emit_cert_imported
            emit_cert_imported(existing_cert.to_dict(), ca_refid=existing_cert.caref,
                               actor=g.current_user.username)
        return created_response(data=auth_cert.to_dict(), message='Certificate imported')

    else:
        # Generate mode
        name = data.get('name', '').strip() or f"{target_user.username}@mtls"
        ca_id = data.get('ca_id')
        validity_days = data.get('validity_days', 365)

        validity_days = parse_validity_days(validity_days)
        if validity_days is None:
            return error_response(f'validity_days must be an integer ({days_rule()})', 400)
        validity_seconds, validity_err = requested_seconds(data, validity_days)
        if validity_err:
            return error_response(validity_err, 400)

        # Find CA: a numeric id or a refid, never compared against the
        # wrong column type (PostgreSQL refuses a string against an integer)
        ca = None
        if ca_id:
            if isinstance(ca_id, int) or str(ca_id).isdecimal():
                ca = db.session.get(CA, int(ca_id))
            if ca is None:
                ca = CA.query.filter_by(refid=str(ca_id)).first()
        if not ca:
            config = SystemConfig.query.filter_by(key='mtls_trusted_ca_id').first()
            if config:
                ca = CA.query.filter_by(refid=config.value).first()
        if not ca:
            return error_response('No CA available for mTLS certificate generation', 400)
        refused = holder_refused()
        if refused:
            return refused

        issue_notices = []
        try:
            result = CertificateService.create_certificate(
                descr=f"mTLS certificate for {target_user.username}",
                caref=ca.refid,
                dn={'CN': name},
                cert_type='usr_cert',
                key_type=browser_key_type(ca, name),
                validity_seconds=validity_seconds,
                subject_holder=f'user:{target_user.id}',
                username=target_user.username,
                notices=issue_notices,
            )
        except IssuerWithdrawn as e:
            db.session.rollback()
            return error_response(str(e), 409)
        except ValueError as e:
            logger.warning(f"mTLS cert generation refused for user {user_id}: {e}")
            return error_response(str(e), 400)
        except Exception as e:
            logger.error(f"Failed to generate mTLS cert for user {user_id}: {e}")
            return error_response('Failed to generate certificate', 500)

        try:
            cert_pem = base64.b64decode(result.crt) if result.crt else b''
            cert_obj = cx509.load_pem_x509_certificate(cert_pem, default_backend())
            serial = str(cert_obj.serial_number)
            subject_dn = cert_obj.subject.rfc4514_string()
            issuer_dn = cert_obj.issuer.rfc4514_string()
            fingerprint = hashlib.sha256(cert_obj.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
            valid_from = cert_obj.not_valid_before_utc if hasattr(cert_obj, 'not_valid_before_utc') else cert_obj.not_valid_before
            valid_until = cert_obj.not_valid_after_utc if hasattr(cert_obj, 'not_valid_after_utc') else cert_obj.not_valid_after

            auth_cert = AuthCertificate(
                user_id=user_id,
                cert_serial=serial,
                cert_subject=subject_dn,
                cert_issuer=issuer_dn,
                cert_fingerprint=fingerprint,
                cert_pem=cert_pem,
                name=name,
                valid_from=valid_from,
                valid_until=valid_until,
                enabled=True,
            )
            db.session.add(auth_cert)
            ok, err = safe_commit(logger, "Assign mTLS certificate")
            if not ok:
                return err

            key_pem = load_pem_bytes(result.prv, context=f"mTLS cert for user {user_id}").decode('utf-8') if result.prv else ''

            AuditService.log_action(
                action='admin_mtls_generate',
                resource_type='certificate',
                resource_name=name,
                details=f'Admin generated mTLS cert for user {target_user.username}',
                success=True,
            )

            resp = auth_cert.to_dict()
            resp['certificate'] = cert_pem.decode('utf-8')
            resp['private_key'] = key_pem
            resp['cert_id'] = result.id
            return created_response(data=resp, message='Certificate generated',
                                    meta=notices_mod.meta_with_notices(issue_notices))

        except Exception as e:
            logger.error(f"Failed to generate mTLS cert for user {user_id}: {e}")
            return error_response('Failed to generate certificate', 500)


@bp.route('/api/v2/users/<int:user_id>/mtls/certificates/<int:cert_id>', methods=['DELETE'])
@require_auth(['admin:users'])
def delete_user_mtls_certificate(user_id, cert_id):
    """Delete an mTLS certificate for a user (admin only)."""
    refused = refuse_api_key_on_own_account(user_id)
    if refused:
        return refused
    from models.auth_certificate import AuthCertificate

    target_user = db.session.get(User, user_id)
    if not target_user:
        return error_response('User not found', 404)

    auth_cert = db.session.get(AuthCertificate, cert_id)
    if not auth_cert or auth_cert.user_id != user_id:
        return error_response('Certificate not found', 404)

    cert_name = auth_cert.name or f'Certificate #{cert_id}'
    removed, answer = remove_enrolment(
        auth_cert, username=getattr(g.current_user, 'username', 'system'),
        actor=g.current_user)
    if not removed:
        return answer

    AuditService.log_action(
        action='admin_mtls_delete',
        resource_type='certificate',
        resource_id=str(cert_id),
        resource_name=cert_name,
        details=f'Admin deleted mTLS cert {cert_name} for user {target_user.username}',
        success=True,
    )

    return success_response(**answer) if answer else no_content_response()

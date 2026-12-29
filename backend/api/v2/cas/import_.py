"""
CAs Import Operations
"""

from . import bp
from flask import request, g
import base64
import logging
import traceback
import uuid

from auth.ca_scope import read_scope_of
from auth.unified import has_permission, require_auth
from fips_mode import FipsRestricted
from utils.db_transaction import DEADLOCK_RETRY, is_deadlock, safe_commit
from utils.key_codec import MalformedKey
from utils.response import success_response, error_response, created_response, ALREADY_STORED, LATER_CERTIFICATE_HELD
from utils.file_validation import validate_upload, CERT_EXTENSIONS
from utils.cert_issuer import private_key_matches
from utils.key_type import weak_ca_key_refusal
from services.import_service import (
    KeyPasswordError, UnreadableCertificate, parse_certificate_file, extract_cert_info, resolve_ca_import_target, cross_mode_from, finish_cross_attach, AmbiguousImportTarget, CrossCertificateImport, ImportConflict, CertificateAlreadyHeld, refuse_compromised_ca_key, import_audit_prefix, update_ca_from_import,
    install_on_pending_ca, find_pending_csr_for_certificate,
    keyless_duplicate_warnings, ca_awaits_certificate, holds_certificate, holds_later_certificate,
    later_certificate_held_message, keep_held_certificate, LaterCertificateHeld, CAOffline,
    relink_parent_caref,
    serialize_cert_to_pem, serialize_key_to_pem
)
from security.encryption import encrypt_private_key
from services.audit_service import AuditService
from services.ca_service import CAService
from services.ca import labels as ca_labels, tags as ca_tags
from services.notification_service import NotificationService
from models import CA, db
from models.ca_parent_lock import PARENT_GONE, ParentGone

logger = logging.getLogger(__name__)


def _keep_held(ca, name, description, tag, username):
    """The very certificate *ca* holds: only the labels given apply, as keep_held_certificate does."""
    data, err = keep_held_certificate(ca, name=name or None, description=description, tag=tag,
                                      scope=read_scope_of('read:cas'), username=username)
    return err or success_response(data=data, message='CA certificate already installed')


@bp.route('/api/v2/cas/import', methods=['POST'])
@require_auth(['write:cas'])
def import_ca():
    """
    Import CA certificate from file OR pasted PEM content
    Supports: PEM, DER, PKCS12, PKCS7
    Auto-updates existing CA if duplicate found (same subject)

    Form data:
        file: Certificate file (optional if pem_content provided)
        pem_content: Pasted PEM content (optional if file provided)
        password: Password for PKCS12
        name: Optional display name (default: the certificate's CN; a re-import keeps the stored one)
        description: Optional free text (at most 1000 characters)
        tag: Optional tag (at most 64 characters), it only sorts CAs in lists
        import_key: Whether to import private key (default: true)
        update_existing: Whether to update if duplicate found (default: true)
        replace_key: Whether a CA certificate of another key may replace the key of the existing CA
            (default: false, 409); needs delete:cas when that CA has its key here or issued certificates
    """
    # Get file data from either file upload or pasted PEM content
    file_data = None
    filename = 'pasted.pem'

    if 'file' in request.files and request.files['file'].filename:
        file = request.files['file']
        try:
            file_data, filename = validate_upload(file, CERT_EXTENSIONS)
        except ValueError as e:
            logger.warning(f"CA upload validation error: {e}")
            return error_response('Invalid file upload', 400)
    elif request.form.get('pem_content'):
        pem_content = request.form.get('pem_content')
        file_data = pem_content.encode('utf-8')
        filename = 'pasted.pem'
    else:
        return error_response('No file or PEM content provided', 400)

    password = request.form.get('password')
    name = request.form.get('name', '')
    description = request.form.get('description') or None
    label_error = (name.strip() and ca_labels.name_error(name)) or ca_labels.description_error(description)
    tag, tag_error = ca_tags.to_store(request.form.get('tag'))
    if label_error or tag_error:
        return error_response(label_error or tag_error, 400)
    name = name.strip()
    description = ca_labels.stored_description(description)
    import_key = request.form.get('import_key', 'true').lower() == 'true'
    update_existing = request.form.get('update_existing', 'true').lower() == 'true'
    replace_key = request.form.get('replace_key', 'false').lower() == 'true'
    cross_mode = cross_mode_from(request.form.get('cross_mode'))
    if cross_mode is None:
        return error_response('cross_mode must be auto, attach, replace or refuse', 400)

    try:
        # Parse certificate using shared service
        cert, private_key, format_detected = parse_certificate_file(
            file_data, filename, password, import_key
        )

        # A key that is not this certificate's must not be stored next to it:
        # it would sign nothing anyone can verify (#347 review)
        if private_key is not None and not private_key_matches(private_key, cert):
            return error_response('Private key does not match the certificate', 400)

        # A CA that would sign must clear the RSA floor; without its key it is only read
        weak = import_key and private_key is not None and weak_ca_key_refusal(private_key)
        if weak:
            return error_response(weak, 400)

        # Extract certificate info
        cert_info = extract_cert_info(cert)

        # Serialize to PEM
        cert_pem = serialize_cert_to_pem(cert)
        key_pem = serialize_key_to_pem(private_key) if import_key else None
        # Encrypt private key at rest (matches CA creation code path).
        encrypted_prv = (
            encrypt_private_key(base64.b64encode(key_pem).decode('utf-8'))
            if key_pem else None
        )

        # Check for existing CA with same subject
        username = getattr(getattr(g, 'current_user', None), 'username', None) or 'system'
        try:
            existing_ca, attached = resolve_ca_import_target(cert_info, cert, cross_mode, username)
        except AmbiguousImportTarget as e:
            return error_response(str(e), 409, e.details)
        except ImportConflict as e:
            db.session.rollback()
            return error_response(str(e), 409, e.details, problem_type=e.problem_type)
        if attached:
            data = finish_cross_attach(existing_ca, attached, username)
            return created_response(data=data, message=f'Cross-certificate attached to CA "{existing_ca.descr}"')

        if existing_ca:
            if not update_existing:
                return error_response(
                    (f'CA "{existing_ca.descr}" (ID: {existing_ca.id}) is waiting for this certificate'
                    if ca_awaits_certificate(existing_ca, cert) else
                    f'CA with subject "{cert_info["cn"]}" already exists (ID: {existing_ca.id})'),
                    409, ALREADY_STORED
                )

            # The very certificate again changes nothing but the labels given; a key only joins a keyless CA
            if holds_certificate(existing_ca, cert) and (existing_ca.has_private_key or not key_pem):
                data, err = keep_held_certificate(existing_ca, name=name or None, description=description,
                                                  tag=tag, scope=read_scope_of('read:cas'), username=username)
                return err or success_response(data=data, message='CA certificate already installed')

            # Held, then offline, then the date rule: the order decided again under the lock
            if existing_ca.offline:
                refused = CAOffline()
                return error_response(str(refused), 409, refused.details)

            # Only a strictly later certificate of the key the CA holds replaces it, request or not
            if holds_later_certificate(existing_ca, cert, replace_cross=cross_mode == 'replace'):
                return error_response(later_certificate_held_message(existing_ca), 409, LATER_CERTIFICATE_HELD)

            # The held certificate with the key of a keyless CA updates it below, its request kept
            if (existing_ca.is_pending or existing_ca.csr) and not holds_certificate(existing_ca, cert):
                # A CA still waiting for its certificate, or holding a renewal
                # request, is completed the way the dedicated upload completes
                # it (key match, chain, request fulfilled), not patched in place
                username = getattr(getattr(g, 'current_user', None), 'username', None) or 'system'
                try:
                    ca_dict, warnings, superseded = install_on_pending_ca(
                        existing_ca, cert_pem, username, encrypted_prv=encrypted_prv, name=name or None,
                        description=description, tag=tag, replace_cross=cross_mode == 'replace', refuse_earlier=True)
                except CertificateAlreadyHeld:
                    # Installed meanwhile by another request: the sequential answer, labels only
                    db.session.rollback()
                    return _keep_held(existing_ca, name, description, tag, username)
                except LaterCertificateHeld as e:
                    db.session.rollback()
                    return error_response(str(e), 409, LATER_CERTIFICATE_HELD)
                except ImportConflict as e:
                    db.session.rollback()
                    return error_response(str(e), 409, e.details, problem_type=e.problem_type)
                except CrossCertificateImport as e:
                    db.session.rollback()
                    return error_response(str(e), 409, e.details)
                except FipsRestricted:
                    raise  # rolled back by the outer handler, answered with its problem type
                except ValueError as e:
                    db.session.rollback()
                    return error_response(str(e), 400)
                duplicates, duplicate_details = keyless_duplicate_warnings(existing_ca, read_scope_of('read:cas'))
                warnings = warnings + duplicates
                message = f'CA "{ca_dict["descr"]}" certificate installed'
                if warnings:
                    message += '; ' + '; '.join(warnings)
                data = {**ca_dict, 'warnings': warnings, 'warning_details': duplicate_details}
                if superseded:
                    data['superseded_serial'] = superseded['serial']
                    data['superseded_valid_to'] = superseded['valid_to']
                return success_response(data=data, message=message)

            old_labels = (existing_ca.descr, existing_ca.description, existing_ca.tag)
            from auth.certificate_sessions import blocked_before
            was_blocked = blocked_before(existing_ca)
            try:
                key_dropped = update_ca_from_import(
                    existing_ca, cert, cert_pem, cert_info,
                    key_pem=key_pem, encrypted_prv=encrypted_prv, name=name, replace_cross=cross_mode == 'replace',
                    username=username, replace_key=replace_key,
                    may_delete=has_permission('delete:cas', g.permissions))
                if description:
                    existing_ca.description = description
                if tag:
                    existing_ca.tag = tag
            except CertificateAlreadyHeld:
                db.session.rollback()
                return _keep_held(existing_ca, name, description, tag, username)
            except LaterCertificateHeld as e:
                db.session.rollback()
                return error_response(str(e), 409, LATER_CERTIFICATE_HELD)
            except ImportConflict as e:
                db.session.rollback()
                return error_response(str(e), e.status, e.details, problem_type=e.problem_type)

            ok, err = safe_commit(logger, "Failed to update CA", deadlock_retry=True)
            if not ok:
                return err
            AuditService.log_action(
                action='ca_updated',
                resource_type='ca',
                resource_id=existing_ca.id,
                resource_name=existing_ca.descr,
                details=ca_labels.audit_details(import_audit_prefix(existing_ca),
                                                ca_labels.changes(*old_labels, existing_ca)),
                success=True
            )
            from services.ca import parent_confirmation
            parent_confirmation.audit_dropped(existing_ca)
            # A renewal its issuer revoked or held (served CRL, parent's record) ends the sessions under the CA
            from auth.certificate_sessions import close_if_now_blocked
            close_if_now_blocked(existing_ca, was_blocked, f'their CA {existing_ca.descr} was revoked or put on hold '
                                 'by its issuer when its certificate was imported', username=username)
            from services.webhook_service import emit_ca_updated
            emit_ca_updated(existing_ca.to_dict(), actor=username, changes={'certificate': 'imported'})

            message = f'CA "{existing_ca.descr}" updated (already existed)'
            if key_dropped:
                message += '; the stored key did not match the new certificate and was unbound'
            return success_response(data=existing_ca.to_dict(), message=message)

        # Create new CA record
        refid = str(uuid.uuid4())
        # A CA certificate issued elsewhere for a request pending in the
        # certificates table (an intermediate requested here, signed outside):
        # the request's key becomes the CA's and the request is fulfilled
        pending_request = find_pending_csr_for_certificate(cert)
        if pending_request is not None and not encrypted_prv and pending_request.prv:
            # The request's key is the certificate's (matched by SPKI): same RSA floor as a key in the file
            weak = weak_ca_key_refusal(cert.public_key())
            if weak:
                return error_response(weak, 400)
            encrypted_prv = pending_request.prv
        ca = CA(
            refid=refid,
            descr=name or cert_info['cn'] or filename,
            description=description,
            tag=tag,
            crt=base64.b64encode(cert_pem).decode('utf-8'),
            prv=encrypted_prv,
            serial=0,
            subject=cert_info['subject'],
            issuer=cert_info['issuer'],
            ski=cert_info.get('ski'),
            serial_number=str(cert.serial_number),
            valid_from=cert_info['valid_from'],
            valid_to=cert_info['valid_to'],
            caref=relink_parent_caref(cert, None),
            imported_from='manual'
        )
        # Deleted after its revocation and imported again: still revoked (#343)
        if not CAService.apply_persisted_revocation(ca):
            refuse_compromised_ca_key(cert)
        # BR 1.1: a TLS subordinate of a CA in the mode is in it, published as a creation is
        from services.cabf import activation as cabf_activation
        cabf_activation.flow_down_linked([ca])

        fulfilled = None
        if pending_request is not None:
            fulfilled = pending_request.descr or f'request {pending_request.id}'
            db.session.delete(pending_request)
        db.session.add(ca)
        ok, err = safe_commit(logger, "Failed to import CA", deadlock_retry=True)
        if not ok:
            return err
        AuditService.log_action(
            action='ca_imported',
            resource_type='ca',
            resource_id=ca.id,
            resource_name=ca.descr,
            details=f'Imported CA: {ca.descr}',
            success=True
        )

        # Single lifecycle event — bus fans out to webhook + email + WebSocket.
        # Snapshot before emit: subscribers may commit and expire the instance.
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'
        from auth.certificate_sessions import close_under_new_cas
        close_under_new_cas([ca.id], username=username)
        ca_dict = ca.to_dict()
        ca_descr = ca.descr
        from services.webhook_service import emit_ca_created
        emit_ca_created(ca_dict, actor=username)

        message = f'CA "{ca_descr}" imported successfully'
        if fulfilled:
            message += f'; pending request "{fulfilled}" fulfilled, its key is now the CA\'s'
        return created_response(data=ca_dict, message=message)

    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with the FIPS problem type
    except ImportConflict as e:
        db.session.rollback()
        return error_response(str(e), 409, e.details, problem_type=e.problem_type)
    except (MalformedKey, KeyPasswordError, UnreadableCertificate) as e:
        db.session.rollback()
        return error_response(str(e), 400)
    except ParentGone:
        db.session.rollback()
        return error_response(PARENT_GONE, 409)
    except ValueError as e:
        db.session.rollback()
        logger.warning(f"CA import validation error: {e}")
        return error_response('Invalid CA data', 400)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"CA Import Error: {e}")
        logger.error(traceback.format_exc())
        return error_response('Import failed', 500)

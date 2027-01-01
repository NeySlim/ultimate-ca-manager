"""
mTLS API
Manage client certificates and mTLS configuration
"""
import base64
import hashlib
import logging
import re
import uuid
from datetime import datetime, timezone
from utils.cert_status import current_condition
from utils.datetime_utils import utc_isoformat

from flask import Blueprint, request, g, Response
from cryptography import x509 as cx509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from utils.pkcs12_export import pkcs12_encryption
from utils.algorithm_refusal import refuse_unexportable_key
from utils.issuance_defaults import browser_key_type

from auth.session_reverify import confirm_account_holder
from auth.unified import require_auth, has_permission
from models import User, Certificate, CA, SystemConfig, db
from models.auth_certificate import AuthCertificate
from services.audit_service import AuditService
from services.ca.ca_signing import IssuerWithdrawn
from services.cert_service import CertificateService
from services.certificate_parser import CertificateParser
from utils import trusted_proxy
from utils.key_codec import load_pem_bytes
from utils.kept_keys import not_kept, refuse_kept_key
from utils.dn_parse import most_specific_common_name
from utils.certificate_readability import UnreadableCertificate, require_readable_extensions
from utils.signing_ca import issuer_refusal
from utils.validity import days_rule, requested_seconds
from utils import notices as notices_mod
from utils import request_fields as fields
from services.mtls_enrollment import (
    certificate_row_for, enrolments_of, issuing_ca_for, made_for_account, normalized_fingerprint,
    enrolment_revoked, parse_validity_days, remove_enrolment, signs_in_under,
)
from utils.json_body import optional_json_object, sent_json_object
from utils.response import success_response, error_response, created_response
from utils.export_password import validate_export_password
from utils.db_transaction import safe_commit
from utils.sanitize import content_disposition
from utils.export_options import BOOL, FORMAT, PASSWORD, read_export_options

logger = logging.getLogger(__name__)

bp = Blueprint('mtls', __name__, url_prefix='/api/v2/mtls')


def _get_mtls_config(key, default=None):
    config = SystemConfig.query.filter_by(key=key).first()
    return config.value if config else default


def _set_mtls_config(key, value):
    config = SystemConfig.query.filter_by(key=key).first()
    if config:
        config.value = str(value) if value is not None else None
    else:
        config = SystemConfig(key=key, value=str(value) if value is not None else None)
        db.session.add(config)


@bp.route('/settings', methods=['GET'])
@require_auth(['read:settings'])
def get_mtls_settings():
    """Get mTLS configuration"""
    enabled = _get_mtls_config('mtls_enabled', 'false') == 'true'
    required = _get_mtls_config('mtls_required', 'false') == 'true'
    ca_id = _get_mtls_config('mtls_trusted_ca_id')

    ca_info = None
    if ca_id:
        ca = CA.query.filter_by(refid=ca_id).first()
        if ca:
            ca_info = {
                'refid': ca.refid,
                'name': ca.descr,
                'valid_to': utc_isoformat(ca.valid_to),
                'has_private_key': ca.has_private_key,
            }

    return success_response(data={
        'enabled': enabled,
        'required': required,
        'trusted_ca_id': ca_id or None,
        'trusted_ca': ca_info,
    })


@bp.route('/settings', methods=['PUT'])
@require_auth(['admin:system'])
@fields.accepts(fields.Body({
    'enabled': fields.nullable(fields.BOOL), 'required': fields.nullable(fields.BOOL), 'trusted_ca_id': fields.CHECKED,
}, read_only=('trusted_ca', 'needs_restart', 'restart_message', 'listener_reload')))
def update_mtls_settings():
    """Update mTLS configuration. The TLS listener reloads to apply it (HA: a rolling restart)."""
    data, refused = optional_json_object()
    if refused:
        return refused
    if not data:
        return error_response('No data provided', 400)

    enabled = data.get('enabled')
    required = data.get('required')
    # A CA sent empty or null clears the setting, one left out keeps it
    ca_sent = 'trusted_ca_id' in data
    ca_id = data.get('trusted_ca_id')
    if ca_id is not None and not isinstance(ca_id, str):
        return error_response('trusted_ca_id must be a CA refid', 400)
    ca_id = ca_id or ''

    stored_ca = _get_mtls_config('mtls_trusted_ca_id') or ''
    final_ca = ca_id if ca_sent else stored_ca
    final_enabled = enabled if enabled is not None else _get_mtls_config('mtls_enabled', 'false') == 'true'

    if ca_id and (enabled or ca_id != stored_ca):
        if not CA.query.filter_by(refid=ca_id).first():
            return error_response('Trusted CA not found', 404)

    # Required closes the listener to anyone without a certificate: the admin asking must hold
    # one the handshake takes (enabled, valid, unrevoked, issued under the mTLS CA), or is locked
    # out. Judged on the state the request leaves, whichever field it changes
    final_required = required if required is not None else _get_mtls_config('mtls_required', 'false') == 'true'
    if final_required and final_enabled:
        anchor = CA.query.filter_by(refid=final_ca).first() if final_ca else None
        own = AuthCertificate.query.filter_by(user_id=g.current_user.id).all()
        if not any(signs_in_under(cert, anchor) for cert in own):
            return error_response(
                'Cannot require mTLS: your account has no valid client certificate issued under the '
                'mTLS CA, by it or by a CA below it (enrolled, enabled, not revoked, not expired, '
                'no CA of its chain revoked or expired). Enroll one first.',
                400
            )

    was_enabled = _get_mtls_config('mtls_enabled', 'false') == 'true'
    changes = []
    if enabled is not None:
        _set_mtls_config('mtls_enabled', 'true' if enabled else 'false')
        changes.append(f"enabled={'true' if enabled else 'false'}")
    if required is not None:
        _set_mtls_config('mtls_required', 'true' if required else 'false')
        changes.append(f"required={'true' if required else 'false'}")
    if ca_sent:
        _set_mtls_config('mtls_trusted_ca_id', ca_id)
        changes.append(f"trusted_ca_id={ca_id or 'none'}")

    # SSL context needs reload; HA: the restart is queued with the settings, or neither is saved
    from utils.ha import ha_enabled
    needs_restart = enabled is not None or required is not None or ca_sent
    rolling = needs_restart and ha_enabled()
    if rolling:
        from services.cluster_commands import RESTART, emit
        emit(RESTART)

    ok, _err = safe_commit(logger, "Failed to update mTLS settings")
    if not ok:
        return _err

    AuditService.log_action(
        action='mtls_settings_update',
        resource_type='settings',
        resource_name='mTLS',
        details=f'Updated mTLS settings: {", ".join(changes)}',
        success=True
    )
    # Off means off: the sessions a certificate opened or unlocked end, the caller's included
    if was_enabled and enabled is False:
        from auth.certificate_sessions import close_all_certificate_sessions
        close_all_certificate_sessions('mTLS turned off', username=g.current_user.username)

    restart_message = listener_reload = None
    if rolling:
        from services.cluster_commands import ROLLING_RESTART_MESSAGE
        from utils.listener_tls import ROLLING
        restart_message, listener_reload = ROLLING_RESTART_MESSAGE, ROLLING
    elif needs_restart:
        # The trust and the client certificate request are read by the listener at its (re)load
        from utils.listener_tls import RELOADING, RESTARTING, reload_or_restart
        listener_reload, msg = reload_or_restart()
        restart_message = {
            RELOADING: 'The TLS listener reloads to apply mTLS changes.',
            RESTARTING: 'Service restart initiated to apply mTLS changes.',
        }.get(listener_reload, f'The TLS listener was not reloaded: {msg}')

    return success_response(
        data={
            'enabled': _get_mtls_config('mtls_enabled', 'false') == 'true',
            'required': _get_mtls_config('mtls_required', 'false') == 'true',
            'trusted_ca_id': _get_mtls_config('mtls_trusted_ca_id') or None,
            'needs_restart': needs_restart,
            'restart_message': restart_message,
            'listener_reload': listener_reload,
        },
        message='mTLS settings updated'
    )


@bp.route('/certificates', methods=['GET'])
@require_auth(session_only=True)
def list_mtls_certificates():
    """List user's mTLS certificates (enrolled in auth_certificates)"""
    user = g.current_user

    certs = AuthCertificate.query.filter_by(user_id=user.id).order_by(
        AuthCertificate.created_at.desc()
    ).all()

    def holds_key(enrolment):
        row = certificate_row_for(enrolment)
        return bool(row and row.prv)

    return success_response(data=[
        dict(c.to_dict(), revoked=enrolment_revoked(c), has_private_key=holds_key(c)) for c in certs])


@bp.route('/certificates', methods=['POST'])
@require_auth(['write:user_certificates'], session_only=True)
def create_mtls_certificate():
    """Issue a new mTLS client certificate and auto-enroll it

    Requires an issuance scope: this makes a CA sign a certificate, which is
    not a read-only operation. Previously guarded by a bare @require_auth(), so
    any authenticated principal — including the read-only viewer and auditor
    roles — could obtain a CA-signed client certificate.
    """

    user = g.current_user
    data, refused = sent_json_object()
    if refused:
        return refused

    # Resolve CA — prefer request ca_id, else the configured mTLS CA.
    # There is deliberately no "first CA in the table" fallback: that could
    # silently sign with the root CA when no mTLS CA has been configured.
    trusted_refid = _get_mtls_config('mtls_trusted_ca_id')
    ca_id = data.get('ca_id')
    ca = None
    if ca_id:
        # A numeric id or a refid, never a string compared against the
        # integer column (PostgreSQL refuses it)
        if isinstance(ca_id, int) or str(ca_id).isdecimal():
            ca = db.session.get(CA, int(ca_id))
        if ca is None:
            ca = CA.query.filter_by(refid=str(ca_id)).first()
        # An explicit ca_id may name ANY CA row — the root included — yet the
        # route only requires write:user_certificates, a self-service scope
        # every operator holds and that groups may grant to any user.
        # Overriding the configured mTLS CA is a CA-level decision, so any
        # other target additionally requires a CA-level scope.
        if ca and ca.refid != trusted_refid \
                and not has_permission('write:cas', g.permissions):
            return error_response(
                'Issuing from a CA other than the configured mTLS CA '
                'requires write:cas',
                403,
            )
    if not ca:
        if trusted_refid:
            ca = CA.query.filter_by(refid=trusted_refid).first()
    if not ca:
        return error_response(
            'No mTLS CA configured: set the mTLS trusted CA or pass an explicit ca_id',
            400,
        )

    validity_days = parse_validity_days(data.get('validity_days'))
    if validity_days is None:
        return error_response(f'validity_days must be an integer ({days_rule()})', 400)
    validity_seconds, validity_err = requested_seconds(data, validity_days)
    if validity_err:
        return error_response(validity_err, 400)
    cert_name = data.get('name', f'{user.username} mTLS')

    # Sanitize organization field
    org = data.get('organization', 'UCM Users')
    if not re.match(r'^[a-zA-Z0-9\s\-\.]{1,64}$', org):
        return error_response('Invalid organization name', 400)

    # A certificate enrolled here signs in alone: the session proves the account holder.
    # Last before issuing: an authenticator code is spent by the check.
    refused = confirm_account_holder(user, data)
    if refused:
        return refused

    issue_notices = []
    try:
        cert_obj = CertificateService.create_certificate(
            descr=cert_name,
            caref=ca.refid,
            dn={
                'CN': f'{user.username}@mtls',
                'O': org,
                'OU': 'mTLS Clients',
            },
            cert_type='usr_cert',
            key_type=browser_key_type(ca, f'{user.username}@mtls'),
            validity_seconds=validity_seconds,
            subject_holder=f'user:{user.id}',
            username=user.username,
            notices=issue_notices,
        )
    except IssuerWithdrawn as e:
        db.session.rollback()
        return error_response(str(e), 409)
    except ValueError as e:
        # A refusal by the issuance service (CA offline, expired, without a
        # key...) is the caller's to act on, not a server fault
        logger.warning(f'mTLS cert creation refused: {e}')
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f'mTLS cert creation error: {e}', exc_info=True)
        return error_response('Failed to create certificate', 500)

    try:
        cert_pem = base64.b64decode(cert_obj.crt).decode('utf-8') if cert_obj.crt else ''
        key_pem = load_pem_bytes(
            cert_obj.prv, context=f"mTLS certificate {cert_obj.id}"
        ).decode('utf-8') if cert_obj.prv else ''

        # Enroll in auth_certificates for auto-login, keeping the certificate
        # itself so the export is bound to it (see certificate_row_for)
        auth_cert = AuthCertificate(
            user_id=user.id,
            cert_serial=cert_obj.serial_number or '',
            cert_subject=cert_obj.subject or '',
            cert_issuer=cert_obj.issuer or '',
            cert_fingerprint=hashlib.sha256(
                cx509.load_pem_x509_certificate(cert_pem.encode(), default_backend())
                .public_bytes(serialization.Encoding.DER)
            ).hexdigest().upper() if cert_pem else '',
            cert_pem=cert_pem.encode('utf-8') if cert_pem else None,
            name=cert_name,
            valid_from=cert_obj.valid_from,
            valid_until=cert_obj.valid_to,
            enabled=True,
        )
        db.session.add(auth_cert)
        ok, _err = safe_commit(logger, "Failed to import mTLS certificate")
        if not ok:
            return _err

        AuditService.log_action(
            action='mtls_cert_create',
            resource_type='certificate',
            resource_id=str(cert_obj.id),
            resource_name=cert_name,
            details=f'Created mTLS certificate for user: {user.username}',
            success=True,
        )

        return created_response(data={
            # AuthCertificate id — used by list/download/export in Mon compte → mTLS
            'id': auth_cert.id,
            'certificate_id': cert_obj.id,
            'name': cert_name,
            'serial': cert_obj.serial_number or '',
            'certificate': cert_pem,
            'private_key': key_pem,
            'created_at': utc_isoformat(cert_obj.valid_from) or '',
            'expires_at': utc_isoformat(cert_obj.valid_to) or '',
            'status': 'valid',
        }, message='mTLS certificate created', meta=notices_mod.meta_with_notices(issue_notices))

    except Exception as e:
        logger.error(f'mTLS cert creation error: {e}', exc_info=True)
        return error_response('Failed to create certificate', 500)


@bp.route('/certificates/<int:cert_id>', methods=['DELETE'])
@require_auth(session_only=True)
def delete_mtls_certificate(cert_id):
    """Delete an enrolled mTLS certificate"""
    user = g.current_user

    auth_cert = db.session.get(AuthCertificate, cert_id)
    if not auth_cert:
        return error_response('Certificate not found', 404)

    if auth_cert.user_id != user.id and getattr(user, 'role', '') != 'admin':
        return error_response('Not authorized', 403)

    serial = auth_cert.cert_serial
    cert_name = auth_cert.name or serial
    removed, answer = remove_enrolment(
        auth_cert, username=getattr(user, 'username', 'system'), actor=user)
    if not removed:
        return answer

    AuditService.log_action(
        action='mtls_cert_delete',
        resource_type='certificate',
        resource_id=str(cert_id),
        resource_name=cert_name,
        details=f'Deleted mTLS certificate for user: {user.username}',
        success=True,
    )

    return success_response(**(answer or {'message': 'Certificate deleted'}))


DOWNLOAD_FORMATS = ('pem', 'pkcs12', 'p12', 'pfx')
DOWNLOAD_OPTIONS = {
    'format': FORMAT, 'password': PASSWORD, 'include_chain': BOOL, 'include_root': BOOL,
    'legacy': BOOL, 'require_chain': BOOL,
}


@bp.route('/certificates/<int:cert_id>/download', methods=['GET', 'POST'])
@require_auth(session_only=True)
def download_mtls_certificate(cert_id):
    """Download mTLS certificate as PEM or PKCS12"""

    user = g.current_user
    opts, refused = read_export_options(DOWNLOAD_OPTIONS, DOWNLOAD_FORMATS, 'mTLS certificate')
    if refused:
        return refused
    fmt = opts.get('format', 'pem')
    if fmt in ('p12', 'pfx'):
        fmt = 'pkcs12'
    password = opts.get('password', '')
    include_chain = opts.get('include_chain', True)
    legacy = opts.get('legacy', False)  # 3DES/SHA-1 profile (#331)
    chain_sent = 'include_chain' in opts or 'include_root' in opts or opts.get('require_chain', False)
    # A PKCS#12 needs the password only a JSON body carries
    if request.method != 'POST' and fmt == 'pkcs12':
        return error_response('PKCS12 export requires POST with JSON body (format, password)', 400)

    # Authorize via auth_certificates ownership (not string match on subject)
    auth_cert = AuthCertificate.query.filter_by(id=cert_id, user_id=user.id).first()
    if not auth_cert and getattr(user, 'role', '') != 'admin':
        return error_response('Certificate not found or not authorized', 404)
    if not auth_cert:
        auth_cert = db.session.get(AuthCertificate, cert_id)
    if not auth_cert:
        return error_response('Certificate not found', 404)

    # The row must be the certificate that was enrolled, not merely one
    # sharing its serial (see certificate_row_for)
    cert = certificate_row_for(auth_cert)
    if not cert or not cert.crt:
        return error_response('Certificate data not available', 404)

    cert_pem = base64.b64decode(cert.crt)
    # A PEM is the leaf alone unless the caller sent a chain option, a PKCS#12 carries the chain
    from api.v2.certificates.export import _split_pem_certs, certificate_chain
    chain, chain_err = certificate_chain(cert, opts, include_chain and (chain_sent or fmt == 'pkcs12'))
    if chain_err:
        return chain_err

    if fmt in ('p12', 'pkcs12'):
        pw_err = validate_export_password(password)
        if pw_err:
            return error_response(pw_err, 400)
        if not cert.prv:
            return error_response('Private key not available for PKCS12 export', 400)
        kept = refuse_kept_key(cert)
        if kept:
            return kept

        try:
            key_pem = load_pem_bytes(cert.prv, context=f"mTLS certificate {cert.id} for user {user.id}")
            private_key = serialization.load_pem_private_key(key_pem, password=None, backend=default_backend())
        except ValueError as e:
            logger.error(f"PKCS12 export: unusable private key for mTLS certificate {cert.id}: {e}")
            return error_response('Stored private key is unusable for PKCS12 export', 500)
        refuse_unexportable_key(private_key, 'pkcs12', hint=None)  # PEM serves the certificate only
        x509_cert = cx509.load_pem_x509_certificate(cert_pem, default_backend())

        p12_bytes = pkcs12.serialize_key_and_certificates(
            name=f'{user.username}-mtls'.encode(),
            key=private_key,
            cert=x509_cert,
            cas=chain.certs or None,
            encryption_algorithm=pkcs12_encryption(password, legacy, caref=cert.caref),
        )

        AuditService.log_action(
            action='mtls_cert_download',
            resource_type='certificate',
            resource_id=str(cert_id),
            resource_name=auth_cert.name or str(cert_id),
            details=f'Downloaded certificate as PKCS12 by user: {user.username}',
            success=True,
        )

        return chain.tell(Response(
            p12_bytes,
            mimetype='application/x-pkcs12',
            headers={'Content-Disposition': content_disposition(user.username, '-mtls.p12', fallback=f'user-{user.id}')},
        ))

    # Default: PEM. The leaf alone (a stored import may carry its chain), plus the issuers only when asked
    stored = _split_pem_certs(cert_pem)
    if stored:
        cert_pem = stored[0].public_bytes(serialization.Encoding.PEM)
    if chain.certs:
        cert_pem = cert_pem.rstrip(b'\n') + b'\n' + b''.join(
            c.public_bytes(serialization.Encoding.PEM) for c in chain.certs)

    AuditService.log_action(
        action='mtls_cert_download',
        resource_type='certificate',
        resource_id=str(cert_id),
        resource_name=auth_cert.name or str(cert_id),
        details=f'Downloaded certificate as PEM by user: {user.username}',
        success=True,
    )

    return chain.tell(Response(
        cert_pem,
        mimetype='application/x-pem-file',
        headers={'Content-Disposition': content_disposition(user.username, '-mtls.pem', fallback=f'user-{user.id}')},
    ))


@bp.route('/enroll', methods=['POST'])
@require_auth(session_only=True)
def enroll_presented_certificate():
    """Enroll a client certificate already presented via mTLS.
    Used when user has a valid cert signed by the trusted CA but not yet enrolled."""

    user = g.current_user
    cert_info = None

    # Try to get the cert from the current TLS connection
    try:
        peercert = request.environ.get('peercert')
        if peercert:
            cert_info = CertificateParser.extract_from_flask_native(peercert)
    except Exception as e:
        logger.error(f"Error extracting peer cert for enrollment: {e}")

    # Also try proxy headers — only when the immediate peer is trusted
    # (same gate as login_mtls in auth_methods.py).
    if not cert_info:
        # Case-insensitive mapping — do NOT dict() it (see login_mtls).
        headers = request.headers
        spoof_attempt = (
            'X-SSL-Client-Verify' in headers
            or 'X-SSL-Client-S-DN' in headers
            or 'X-SSL-Client-Cert' in headers
        )
        if spoof_attempt and not trusted_proxy.is_request_from_trusted_proxy():
            logger.warning(
                "mTLS enroll: ignoring proxy cert headers from untrusted peer %s",
                trusted_proxy.immediate_peer_addr(),
            )
        elif 'X-SSL-Client-Verify' in headers:
            cert_info = CertificateParser.extract_from_nginx_headers(headers)
        elif 'X-SSL-Client-S-DN' in headers:
            cert_info = CertificateParser.extract_from_apache_headers(headers)

    if not cert_info:
        return error_response('No client certificate detected in this request', 400)

    # Validate certificate is not expired and not not-yet-valid
    valid_until = cert_info.get('valid_until')
    if valid_until:
        if isinstance(valid_until, str):
            valid_until = datetime.fromisoformat(valid_until.replace('Z', '+00:00'))
        if hasattr(valid_until, 'timestamp') and valid_until < datetime.now(timezone.utc):
            return error_response('Cannot enroll expired certificate', 400)

    valid_from = cert_info.get('valid_from')
    if valid_from:
        if isinstance(valid_from, str):
            valid_from = datetime.fromisoformat(valid_from.replace('Z', '+00:00'))
        if hasattr(valid_from, 'timestamp') and valid_from > datetime.now(timezone.utc):
            return error_response('Cannot enroll certificate that is not yet valid', 400)

    # A revoked certificate is refused here as by /enroll-import: it could never log in
    if cert_info.get('cert_pem'):
        from services.cert.issued_lookup import REVOKED, issued_certificate_status
        from services.mtls_enrollment import issuing_ca_for
        presented = cx509.load_pem_x509_certificate(cert_info['cert_pem'].encode())
        issuer = issuing_ca_for(presented)
        refusal = issuer_refusal(issuer, 'This certificate') if issuer is not None else None
        if refusal:  # RFC 5280 §6.1.3: the whole path
            return error_response(refusal, 400)
        if issuer is not None and issued_certificate_status(issuer, presented)[1] == REVOKED:
            return error_response('This certificate has been revoked', 400)

    # Check if already enrolled
    from services.mtls_enrollment import dn_attributes, presented_identity
    presented_serial, presented_issuer = presented_identity(cert_info)
    if presented_serial is None:
        return error_response('The client certificate serial number cannot be read', 400)
    # A serial is unique per issuer only (RFC 5280 §4.1.2.2): an enrolment needs both
    if not str(presented_issuer or '').strip():
        return error_response('The client certificate issuer is missing: the proxy must '
                              'forward X-SSL-Client-I-DN or X-SSL-Client-Cert', 400)
    if dn_attributes(presented_issuer) is None:
        return error_response('The client certificate issuer cannot be read: forward '
                              'X-SSL-Client-I-DN in RFC 4514 or legacy form, or forward X-SSL-Client-Cert', 400)
    if enrolments_of(presented_serial, presented_issuer):
        return error_response('This certificate is already enrolled', 409)

    # A certificate enrolled here signs in alone: the session proves the account holder.
    # Last before writing: an authenticator code is spent by the check.
    refused = confirm_account_holder(user, request.get_json(silent=True))
    if refused:
        return refused

    data = request.get_json() or {}
    auth_cert = AuthCertificate(
        user_id=user.id,
        cert_serial=cert_info['serial'],
        cert_subject=cert_info.get('subject_dn', ''),
        cert_issuer=cert_info.get('issuer_dn', ''),
        cert_fingerprint=cert_info.get('fingerprint', ''),
        cert_pem=cert_info['cert_pem'].encode('utf-8') if cert_info.get('cert_pem') else None,
        name=data.get('name') or cert_info.get('common_name') or f"Certificate {cert_info['serial'][:8]}",
        valid_from=cert_info.get('valid_from'),
        valid_until=cert_info.get('valid_until'),
        enabled=True,
    )
    db.session.add(auth_cert)
    ok, _err = safe_commit(logger, "Failed to enroll mTLS certificate")
    if not ok:
        return _err

    AuditService.log_action(
        action='mtls_cert_enroll',
        resource_type='certificate',
        resource_name=auth_cert.name,
        details=f'Enrolled presented certificate for user: {user.username}',
        success=True,
    )

    return success_response(data=auth_cert.to_dict(), message='Certificate enrolled')


@bp.route('/enroll-import', methods=['POST'])
@require_auth(session_only=True)
def enroll_import_certificate():
    """Import a PEM certificate: create Certificate record + AuthCertificate enrollment."""

    user = g.current_user
    data, refused = sent_json_object()
    if refused:
        return refused
    pem_text = data.get('pem', '').strip()
    name = data.get('name', '').strip()
    target_user_id = data.get('user_id')  # Admin can import for another user

    if not pem_text:
        return error_response('PEM certificate data is required', 400)

    try:
        if pem_text.startswith('BASE64:'):
            # A binary .cer/.crt, as the account page sends it: the DER bytes in base64
            raw = base64.b64decode(pem_text[len('BASE64:'):], validate=True)
            try:
                cert_obj = cx509.load_der_x509_certificate(raw, default_backend())
                pem_bytes = cert_obj.public_bytes(serialization.Encoding.PEM)
            except ValueError:
                pem_bytes = raw
                cert_obj = cx509.load_pem_x509_certificate(raw, default_backend())
        else:
            if not pem_text.startswith('-----BEGIN'):
                try:
                    pem_text = base64.b64decode(pem_text).decode('utf-8')
                except Exception:
                    return error_response('Invalid certificate format. Expected PEM data.', 400)
            pem_bytes = pem_text.encode('utf-8')
            cert_obj = cx509.load_pem_x509_certificate(pem_bytes, default_backend())
    except Exception as e:
        logger.error(f"Failed to parse imported certificate: {e}")
        return error_response('Invalid PEM certificate data', 400)
    try:
        require_readable_extensions(cert_obj)
    except UnreadableCertificate as e:
        return error_response(str(e), 400)

    issuing_ca = issuing_ca_for(cert_obj)
    if issuing_ca is None:
        return error_response(
            'Certificate was not issued by a CA of this server and cannot be enrolled',
            400,
        )
    refusal = issuer_refusal(issuing_ca, 'This certificate')
    if refusal:  # RFC 5280 §6.1.3(a)(3): the whole path, as /enroll
        return error_response(refusal, 400)

    serial = str(cert_obj.serial_number)
    subject_dn = cert_obj.subject.rfc4514_string()
    issuer_dn = cert_obj.issuer.rfc4514_string()
    fingerprint = hashlib.sha256(cert_obj.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
    valid_from = cert_obj.not_valid_before_utc if hasattr(cert_obj, 'not_valid_before_utc') else cert_obj.not_valid_before
    valid_until = cert_obj.not_valid_after_utc if hasattr(cert_obj, 'not_valid_after_utc') else cert_obj.not_valid_after

    now = datetime.now(timezone.utc)
    if hasattr(valid_until, 'timestamp') and valid_until < now:
        return error_response('Cannot enroll expired certificate', 400)

    # Check duplicate (#85: match by serial+issuer+fingerprint, not just serial)
    from services.smart_import.validator import find_existing_cert_by_identity
    pem_str = cert_obj.public_bytes(serialization.Encoding.PEM).decode('utf-8')
    issuer_dn = cert_obj.issuer.rfc4514_string()
    existing_cert = find_existing_cert_by_identity(
        Certificate, serial, issuer_dn, pem_str
    )
    # The serial may be stored decimal (this route, assign) or hexadecimal
    # (/enroll from a proxy): the same certificate is one enrolment
    existing_auth = next(iter(enrolments_of(cert_obj.serial_number, cert_obj.issuer)), None)
    if existing_auth:
        if existing_auth.user_id == user.id:
            return error_response('This certificate is already enrolled to your account', 409)
        return error_response('This certificate is already enrolled to another user', 409)

    # A public certificate proves nothing about who holds its key. Binding
    # it to an account maps its holder's TLS logins onto that account and
    # blocks the real holder from enrolling it: only the record's creator,
    # or an administrator, may enrol it, whether or not UCM holds the key
    # (possession is proven through /enroll, over TLS). A certificate this
    # server issued but no longer records is an administrator's call.
    if existing_cert is not None and existing_cert.revoked:
        return error_response('This certificate has been revoked', 400)
    # A certificate revoked and then deleted keeps its persistent record
    from services.cert.issued_lookup import REVOKED, issued_certificate_status
    if issued_certificate_status(issuing_ca, cert_obj)[1] == REVOKED:
        return error_response('This certificate has been revoked', 400)
    if user.role != 'admin':
        if existing_cert is None:
            return error_response(
                'This certificate is not recorded on this server; ask an administrator to enroll it',
                403,
            )
        if not made_for_account(existing_cert, user) or existing_cert.cert_type != 'usr_cert':
            return error_response(
                'This certificate belongs to another record; ask an administrator to assign it',
                403,
            )

    cn = most_specific_common_name(cert_obj.subject) or ''

    cert_name = name or cn or f"Imported {serial[:8]}"

    # Determine target user
    enroll_user_id = user.id
    enroll_username = user.username
    if target_user_id and user.role == 'admin':
        target = db.session.get(User, target_user_id)
        if target:
            enroll_user_id = target.id
            enroll_username = target.username

    # A certificate enrolled here signs in alone: the session proves the account holder.
    # Last before writing: an authenticator code is spent by the check.
    refused = confirm_account_holder(user, request.get_json(silent=True))
    if refused:
        return refused

    # Create Certificate record if not exists
    created = existing_cert is None
    if created:
        # The CA resolved by signature above (never a namesake by DN)
        ca_ref = issuing_ca.refid

        existing_cert = Certificate(
            refid=str(uuid.uuid4()),
            descr=cert_name,
            caref=ca_ref,
            crt=base64.b64encode(pem_bytes).decode('utf-8'),
            cert_type='usr_cert',
            subject=subject_dn,
            subject_cn=cn,
            issuer=issuer_dn,
            serial_number=serial,
            valid_from=valid_from,
            valid_to=valid_until,
            created_by=enroll_username,
        )
        db.session.add(existing_cert)
        db.session.flush()

    # Create AuthCertificate
    auth_cert = AuthCertificate(
        user_id=enroll_user_id,
        cert_serial=serial,
        cert_subject=subject_dn,
        cert_issuer=issuer_dn,
        cert_fingerprint=fingerprint,
        cert_pem=pem_str.encode('utf-8'),  # LargeBinary column
        name=cert_name,
        valid_from=valid_from,
        valid_until=valid_until,
        enabled=True,
    )
    db.session.add(auth_cert)
    ok, _err = safe_commit(logger, "Failed to issue mTLS certificate")
    if not ok:
        return _err

    AuditService.log_action(
        action='mtls_cert_import',
        resource_type='certificate',
        resource_name=cert_name,
        details=f'Imported PEM certificate for user: {enroll_username}',
        success=True,
    )
    if created:
        from services.webhook_service import emit_cert_imported
        emit_cert_imported(existing_cert.to_dict(), ca_refid=existing_cert.caref, actor=user.username)

    resp = auth_cert.to_dict()
    resp['cert_id'] = existing_cert.id
    return created_response(data=resp, message='Certificate imported successfully')


@bp.route('/available-certificates', methods=['GET'])
@require_auth(session_only=True)
def list_available_certificates():
    """List usr_cert certificates not yet assigned to any user via auth_certificates.
    Regular users see only their own certs; admins see all."""

    user = g.current_user

    # Unassigned usr_cert: no enrolment may be of that (issuer, serial), by the rule of the other routes
    from utils.serial_format import serial_to_int
    pool = {}
    for enrolment in AuthCertificate.query.all():
        pool.setdefault(enrolment.cert_serial, []).append(enrolment)
    query = Certificate.query.filter(
        Certificate.cert_type == 'usr_cert',
        Certificate.revoked == False,
        current_condition(),
        not_kept(),
    )

    # Non-admin: only own certs (the rule `assign` enforces)
    if user.role != 'admin':
        query = query.filter(Certificate.created_by == user.username)

    certs = [c for c in query.order_by(Certificate.id.desc()).all()
             if (user.role == 'admin' or made_for_account(c, user))
             and (serial_to_int(c.serial_number) is None
                  or not enrolments_of(serial_to_int(c.serial_number), c.issuer, pool=pool))]

    results = []
    for c in certs:
        results.append({
            'id': c.id,
            'refid': c.refid,
            'name': c.descr or c.subject_cn or f'Certificate #{c.id}',
            'subject': c.subject,
            'issuer': c.issuer,
            'serial_number': c.serial_number,
            'valid_from': utc_isoformat(c.valid_from),
            'valid_to': utc_isoformat(c.valid_to),
            'created_by': c.created_by,
            'has_private_key': bool(c.prv),
        })

    return success_response(data=results)


@bp.route('/assign', methods=['POST'])
@require_auth(session_only=True)
def assign_certificate():
    """Assign an existing certificate to the current user's mTLS account.
    Admin can assign to another user via user_id param."""

    user = g.current_user
    data, refused = sent_json_object()
    if refused:
        return refused
    cert_id = data.get('cert_id')
    target_user_id = data.get('user_id')

    if not cert_id:
        return error_response('cert_id is required', 400)

    certificate = db.session.get(Certificate, cert_id)
    if not certificate:
        return error_response('Certificate not found', 404)

    if certificate.cert_type != 'usr_cert':
        return error_response('Only user certificates can be assigned for mTLS', 400)
    kept = refuse_kept_key(certificate)  # the PKCS#12 download of an enrolment carries its key
    if kept:
        return kept
    from services.cert.issued_lookup import row_revoked
    if row_revoked(certificate):  # by its row or by the record of its serial
        return error_response('This certificate has been revoked', 400)

    # Security: non-admin can only assign their own certs
    enroll_user_id = user.id
    enroll_username = user.username
    if target_user_id and user.role == 'admin':
        target = db.session.get(User, target_user_id)
        if not target:
            return error_response('Target user not found', 404)
        enroll_user_id = target.id
        enroll_username = target.username
    elif user.role != 'admin':
        if not made_for_account(certificate, user):
            return error_response('Not authorized to assign this certificate', 403)

    # Check duplicate enrollment
    serial = certificate.serial_number
    from utils.serial_format import serial_to_int
    try:
        held = cx509.load_pem_x509_certificate(base64.b64decode(certificate.crt), default_backend())
        number, issuer = held.serial_number, held.issuer
    except Exception:
        number, issuer = serial_to_int(serial), certificate.issuer
    existing = next(iter(enrolments_of(number, issuer)), None) if number is not None else None
    if existing:
        if existing.user_id == enroll_user_id:
            return error_response('This certificate is already assigned to this account', 409)
        return error_response('This certificate is already assigned to another user', 409)

    # Parse cert for enrollment data
    try:
        cert_pem = base64.b64decode(certificate.crt)
        cert_obj = cx509.load_pem_x509_certificate(cert_pem, default_backend())
        fingerprint = hashlib.sha256(cert_obj.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
        valid_from = cert_obj.not_valid_before_utc if hasattr(cert_obj, 'not_valid_before_utc') else cert_obj.not_valid_before
        valid_until = cert_obj.not_valid_after_utc if hasattr(cert_obj, 'not_valid_after_utc') else cert_obj.not_valid_after
        subject_dn = cert_obj.subject.rfc4514_string()
        issuer_dn = cert_obj.issuer.rfc4514_string()
    except Exception as e:
        logger.error(f"Failed to parse certificate {cert_id}: {e}")
        return error_response('Failed to parse certificate', 500)

    # A certificate enrolled here signs in alone: the session proves the account holder.
    # Last before writing: an authenticator code is spent by the check.
    refused = confirm_account_holder(user, request.get_json(silent=True))
    if refused:
        return refused

    auth_cert = AuthCertificate(
        user_id=enroll_user_id,
        cert_serial=serial,
        cert_subject=subject_dn,
        cert_issuer=issuer_dn,
        cert_fingerprint=fingerprint,
        cert_pem=cert_pem,
        name=data.get('name') or certificate.descr or certificate.subject_cn or f"Certificate {serial[:8]}",
        valid_from=valid_from,
        valid_until=valid_until,
        enabled=True,
    )
    db.session.add(auth_cert)
    ok, _err = safe_commit(logger, "Failed to assign mTLS certificate")
    if not ok:
        return _err

    AuditService.log_action(
        action='mtls_cert_assign',
        resource_type='certificate',
        resource_id=str(cert_id),
        resource_name=auth_cert.name,
        details=f'Assigned certificate to user: {enroll_username}',
        success=True,
    )

    resp = auth_cert.to_dict()
    resp['cert_id'] = certificate.id
    return created_response(data=resp, message='Certificate assigned successfully')

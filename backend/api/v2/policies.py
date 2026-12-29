"""
Certificate Policy API - UCM
Manages certificate policies and approval workflows.
"""
from flask import Blueprint, request, g
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from utils import key_algorithms, notices as notices_mod
from models import db, CA, Certificate, User
from models.policy import CertificatePolicy, ApprovalRequest, OPERATIONS, legacy_operations
from models.certificate_template import CertificateTemplate
from datetime import datetime, timedelta
import json
import logging
import base64
import uuid
import fips_mode
from utils.datetime_utils import cert_not_before, utc_now
from services import approval_terms
from utils import signature_watch
from utils.pending_decision import busy_answers_503, lock_pending
from utils.leaf_key_usage import key_usage_for_key, key_usage_notice
from utils.revocation_reasons import revocable
from services.audit_service import AuditService
from services.policy_notifications import validated_emails
from security.encryption import encrypt_private_key
from services.template_service import compute_template_overrides
from utils.key_codec import private_key_to_pem
from utils.san_parse import general_names_from_buckets
from utils.eku_validation import (add_ocsp_nocheck_if_responder, normalize_extra_ekus,
                                  to_object_identifiers, merge_eku_lists)
from utils.cert_profiles import profile_for

logger = logging.getLogger(__name__)

bp = Blueprint('policies_pro', __name__)




from utils.x509_aki import authority_key_identifier_from_issuer
from utils.signing_hash import rsa_padding_for


def _user_can_act_on_approval(user, approval):
    """RBAC + group-membership check for approve/reject.

    If the request's policy pins an approval_group_id, the acting user MUST
    be a member of that group (admins keep their override). Without this
    check, any user with write:approvals can vote on any request, defeating
    the whole point of approval_group_id.

    Returns (allowed: bool, reason: Optional[str]).
    """
    if user is None:
        return False, "Authentication required"
    # Admin can always act
    if getattr(user, 'role', None) == 'admin':
        return True, None
    policy = approval.policy
    if policy is None or not policy.approval_group_id:
        # No group restriction → write:approvals already enforced by decorator
        return True, None
    try:
        from models.group import GroupMember
        is_member = db.session.query(GroupMember.id).filter_by(
            group_id=policy.approval_group_id,
            user_id=user.id,
        ).first() is not None
    except Exception as e:
        logger.error(f"Group membership check failed for user={user.id} approval={approval.id}: {e}")
        return False, "Authorization check failed"
    if not is_member:
        return False, "You are not a member of the required approval group"
    return True, None


def _approval_is_expired(approval):
    """True if the request is past its deadline (its expires_at, else the
    standard lifetime from its creation)."""
    from services.approval_gate import approval_is_expired
    return approval_is_expired(approval)


def _link_approval(approval, certificate_id):
    """Link the approval to the certificate it produced. Only the request
    that finds the sentinel still empty keeps its certificate."""
    claimed = db.session.query(ApprovalRequest).filter(
        ApprovalRequest.id == approval.id,
        ApprovalRequest.certificate_id.is_(None),
    ).update({ApprovalRequest.certificate_id: certificate_id}, synchronize_session=False)
    if claimed != 1:
        db.session.rollback()
        raise RuntimeError('A certificate was already issued for this approval')
    approval.certificate_id = certificate_id
    ok, _err = safe_commit(logger, "Failed to link approval to certificate")
    if not ok:
        raise RuntimeError('Failed to link approval to certificate')


def _close_duplicate_requests(approval, key, target_id):
    """The other pending requests for the same target (another operator
    queued the same signing or renewal) are approved along with this one,
    by this approver (one past its deadline is closed as expired instead).
    They ride the issuance transaction, so a failed issuance leaves them
    pending, and are linked to the certificate by ``_link_duplicates`` once
    it exists. Returns the ids of the approved ones."""
    if signature_watch.rehearsing():
        return []
    from services.approval_gate import resolve_moot_requests
    user = getattr(g, 'current_user', None)
    duplicates = resolve_moot_requests(
        approval.request_type, key, target_id, outcome='approved',
        username=getattr(user, 'username', None) or 'system', user_id=getattr(user, 'id', None),
        reason=f'Approved with request #{approval.id}', commit=False)
    for duplicate in duplicates:  # what was issued is this request's certificate, not the one they asked for
        approval_terms.keep(duplicate, approval_terms.stored(approval))
    return [dup.id for dup in duplicates]


def _link_duplicates(duplicate_ids, certificate_id):
    """Link the duplicate requests closed with an approval to the
    certificate it produced; committed with the approval's own link."""
    if not duplicate_ids:
        return
    db.session.query(ApprovalRequest).filter(
        ApprovalRequest.id.in_(duplicate_ids),
        ApprovalRequest.certificate_id.is_(None),
    ).update({ApprovalRequest.certificate_id: certificate_id}, synchronize_session=False)


def _row(model, ref):
    """The row ``ref`` names, None when absent or not an id."""
    from utils.row_id import row_of
    return row_of(model, ref)


def _ca_for_request(data):
    """The signing CA a stored request names, by id or reference."""
    ca_ref = data.get('ca_id')
    if ca_ref is None:
        return None
    if isinstance(ca_ref, int) or str(ca_ref).isdecimal():
        return _row(CA, ca_ref)
    return CA.query.filter_by(refid=str(ca_ref)).first()


def _approval_target_gone(approval):
    """The reason nothing can satisfy a stored-request approval any more
    (its request row, certificate or signing CA is gone, or the certificate
    to revoke was replaced since the request), else None."""
    from services.policy_service import PolicyEvaluationService
    if approval.request_type not in ('csr', 'renewal', 'revocation', 'ca_revocation', 'cross_revocation'):
        return None
    data = PolicyEvaluationService.get_request_data(approval) or {}
    if approval.request_type == 'csr':
        cert = _row(Certificate, data.get('csr_id'))
        if cert is None or not cert.csr:
            return 'The request to sign no longer exists'
        if _ca_for_request(data) is None:
            return 'The signing CA no longer exists'
        return None
    if approval.request_type == 'cross_revocation':
        from models.ca_cross_certificate import CACrossCertificate
        row = _row(CACrossCertificate, data.get('cross_certificate_id'))
        if row is None:
            return 'The cross-certificate to revoke no longer exists'
        if row.serial_number != data.get('serial_number'):
            return 'The cross-certificate changed since the request; request its revocation again'
        return None
    if approval.request_type == 'ca_revocation':
        from services.approval_gate import ca_certificate_serial
        ca = _row(CA, data.get('target_ca_id'))
        if ca is None:
            return 'The CA to revoke no longer exists'
        if ca_certificate_serial(ca) != data.get('serial_number'):
            return 'The CA certificate changed since the request; request its revocation again'
        return None
    cert = _row(Certificate, data.get('certificate_id'))
    if cert is None or not cert.crt:
        return ('The certificate to revoke no longer exists' if approval.request_type == 'revocation'
                else 'The certificate to renew no longer exists')
    if approval.request_type == 'revocation' and cert.serial_number != data.get('serial_number'):
        return 'The certificate was renewed since the request; request its revocation again'
    return None


def _close_request_target_gone(approval, reason, user_id, username):
    """Close a request nothing can satisfy any more as rejected by the
    approver who found out, with the reason; webhooks are told as for a
    rejection. Whatever the number of approvals required, the first vote
    that finds the target gone closes the request."""
    approval.add_approval(user_id=user_id, username=username, action='reject', comment=reason)
    approval.status = 'rejected'
    approval.resolved_at = utc_now()
    ok, _err = safe_commit(logger, "Failed to close approval request")
    if not ok:
        return _err
    AuditService.log_action(
        action='approval_closed',
        resource_type='approval',
        resource_id=str(approval.id),
        resource_name=f'Approval #{approval.id}',
        details=f'Closed by {username}: {reason}',
        success=True,
    )
    result = approval.to_dict()
    from services.webhook_service import emit_csr_rejected
    emit_csr_rejected(result, reason=reason, actor=username)
    result['certificate_issued'] = False
    result['request_closed'] = True
    result['issue_error'] = reason
    return success_response(data=result, message="Request closed")


def _issue_approved_csr(approval, data):
    """Sign the stored request an approved 'csr' request names, exactly as
    the Sign CSR route would have."""
    from services.cert_service import CertificateService
    from utils.datetime_utils import utc_isoformat
    cert = _row(Certificate, data.get('csr_id'))
    if cert is None or not cert.csr:
        raise ValueError('The request to sign no longer exists')
    if cert.crt:
        # Signed meanwhile (directly, or through another approval): the
        # approval is closed on the certificate that exists
        _link_approval(approval, cert.id)
        return {'id': cert.id, 'cn': data.get('cn'), 'serial_number': cert.serial_number,
                'valid_from': utc_isoformat(cert.valid_from), 'valid_to': utc_isoformat(cert.valid_to),
                'already_issued': True}
    ca = _ca_for_request(data)
    if ca is None:
        raise ValueError('The signing CA no longer exists')
    template_id = data.get('template_id') or None
    if template_id is not None:
        from utils.row_id import row_id
        # The policies scoped to it could not be told to apply
        template_id = row_id(template_id)
        if template_id is None:
            raise ValueError('The template this request names is not one: reject the request, and have it made again')
    duplicate_ids = _close_duplicate_requests(approval, 'csr_id', cert.id)
    sign_notices = []
    signed = CertificateService.sign_csr(
        cert_id=cert.id, caref=ca.refid,
        validity_days=approval_terms.days_of(data.get('validity_days') or 365),
        cert_type=data.get('cert_type') or 'server_cert',
        extra_ekus=data.get('extra_ekus'),
        allow_sensitive_ekus=True,
        username=approval.requester.username if approval.requester else 'system',
        extra_san=general_names_from_buckets(data['extra_san']) if data.get('extra_san') else None,
        policy_template_id=template_id,
        notices=sign_notices,
        custom_extensions=data.get('custom_extensions'),
    )
    if isinstance(signed, CA):
        # An intermediate CA request: the result lives in the CA table, the
        # approval keeps no certificate link
        logger.info(f"CSR {cert.id} signed as CA {signed.id} via approval #{approval.id}")
        return {'id': None, 'ca_id': signed.id, 'cn': data.get('cn'),
                'serial_number': signed.serial_number if hasattr(signed, 'serial_number') else None,
                'notices': notices_mod.collect(data.get('validity_notice'), sign_notices)}
    _link_duplicates(duplicate_ids, signed.id)
    _link_approval(approval, signed.id)
    logger.info(f"CSR {cert.id} signed via approval #{approval.id}")
    return {
        'id': signed.id,
        'cn': data.get('cn'),
        'serial_number': signed.serial_number,
        'valid_from': utc_isoformat(signed.valid_from),
        'valid_to': utc_isoformat(signed.valid_to),
        'notices': notices_mod.collect(data.get('validity_notice'), sign_notices),
    }


def approved_renewal(approval, data):
    """``(certificate, options)`` the renewal of *data* is performed with; the certificate None once
    renewed meanwhile."""
    cert = _row(Certificate, data.get('certificate_id'))
    if cert is None or not cert.crt:
        raise ValueError('The certificate to renew no longer exists')
    # A renewal the scheduler queued is performed as the scheduler would
    # have: the held key pair re-signed, recorded as an automatic renewal
    scheduled = data.get('trigger') == 'auto'
    renewed = cert.renewed_at and approval.created_at and cert.renewed_at > approval.created_at
    return None if renewed else cert, {'rekey': not scheduled, 'trigger': 'auto' if scheduled else 'manual',
                                       'validity_days': data.get('validity_days')}


def _issue_approved_renewal(approval, data):
    """Renew the certificate an approved 'renewal' request names, exactly as
    the renew route would have."""
    from services.cert.renewal import renew_certificate_in_place
    from utils.datetime_utils import utc_isoformat
    renewable, options = approved_renewal(approval, data)
    cert = renewable or _row(Certificate, data.get('certificate_id'))
    if renewable is None:
        # Renewed meanwhile: the approval is closed on the renewed certificate
        _link_approval(approval, cert.id)
        return {'id': cert.id, 'cn': data.get('cn'), 'serial_number': cert.serial_number,
                'valid_from': utc_isoformat(cert.valid_from), 'valid_to': utc_isoformat(cert.valid_to),
                'already_issued': True}
    duplicate_ids = _close_duplicate_requests(approval, 'certificate_id', cert.id)
    outcome = renew_certificate_in_place(
        cert,
        username=_requester_name(approval, data),
        actor_user_id=approval.requester_id,
        regenerate_crl=True, **options,
    )
    _link_duplicates(duplicate_ids, cert.id)
    _link_approval(approval, cert.id)
    logger.info(f"Certificate {cert.id} renewed via approval #{approval.id}")
    return {
        'id': cert.id,
        'cn': data.get('cn'),
        'serial_number': cert.serial_number,
        'valid_from': utc_isoformat(cert.valid_from),
        'valid_to': utc_isoformat(cert.valid_to),
        'notices': outcome.get('notices') or [],
    }


def _requester_name(approval, data):
    """Who asked: the requester, the scheduler for its own requests."""
    if approval.requester:
        return approval.requester.username
    return data.get('requested_by') or 'system'


def _approved_revocation_params(data):
    """``(reason, invalidity_at)`` stored with a revocation request, checked again."""
    from utils.revocation_reasons import normalize_revocation_reason
    reason = normalize_revocation_reason(data.get('reason') or 'unspecified')
    if reason is None:
        raise ValueError('The revocation reason stored with the request is not valid')
    invalidity_at = None
    if data.get('invalidity_at'):
        from utils.datetime_utils import to_naive_utc
        invalidity_at = to_naive_utc(datetime.fromisoformat(
            str(data['invalidity_at']).replace('Z', '+00:00')))
    return reason, invalidity_at


def _revoke_approved_certificate(approval, data):
    """Revoke the certificate an approved 'revocation' request names, with
    the stored reason, exactly as the revoke route would have."""
    from services.cert_service import CertificateService
    cert = _row(Certificate, data.get('certificate_id'))
    if cert is None or not cert.crt:
        raise ValueError('The certificate to revoke no longer exists')
    if cert.serial_number != data.get('serial_number'):
        raise ValueError('The certificate was renewed since the request; request its revocation again')
    reason, invalidity_at = _approved_revocation_params(data)
    # On hold, a definitive reason makes the hold final (RFC 5280 §5.2.4)
    if not revocable(cert, reason):
        # Revoked meanwhile: the approval is closed on the revoked certificate
        _link_approval(approval, cert.id)
        return {'id': cert.id, 'cn': data.get('cn'), 'serial_number': cert.serial_number,
                'revoked': True, 'already_revoked': True}
    duplicate_ids = _close_duplicate_requests(approval, 'certificate_id', cert.id)
    cert = CertificateService.revoke_certificate(
        cert_id=cert.id, reason=reason, username=_requester_name(approval, data),
        invalidity_at=invalidity_at)
    cert_id, serial, msca = cert.id, cert.serial_number, cert.source == 'msca'
    msca_local_only, enrolment = False, None
    if msca:
        from services.msca.propagation import propagate_revocation, PROPAGATED
        msca_local_only = propagate_revocation(cert, reason)[0] != PROPAGATED
    if data.get('auth_certificate_id'):
        # Revoked from the user certificates page: the enrolment is disabled too
        from models import AuthCertificate
        auth_cert = db.session.get(AuthCertificate, data['auth_certificate_id'])
        if auth_cert is not None:
            auth_cert.enabled = False
            enrolment = (auth_cert.id, auth_cert.name or data.get('cn'))
    _link_duplicates(duplicate_ids, cert_id)
    _link_approval(approval, cert_id)
    logger.info(f"Certificate {cert_id} revoked via approval #{approval.id}")
    result = {'id': cert_id, 'cn': data.get('cn'), 'serial_number': serial,
              'revoked': True, 'reason': reason, 'msca_local_only': msca_local_only}
    if enrolment:
        # The direct route's entry, recorded by approve_request after its commit
        result['_audit'] = [dict(
            action='user_certificate_revoked', resource_type='user_certificate',
            resource_id=enrolment[0], resource_name=enrolment[1],
            details=f'Revoked user certificate: {enrolment[1]} (reason: {reason}, '
                    f'approval #{approval.id})',
            success=True)]
    return result


def _revoke_approved_ca(approval, data):
    """Revoke the intermediate CA an approved 'ca_revocation' request names."""
    from services.ca_service import CAService
    from api.v2.cas.crud import announce_ca_revoked
    # The CA row is read afresh and locked (PostgreSQL): two approvals of
    # the same revocation meet here, and the second finds it revoked
    ca_ref = data.get('target_ca_id')
    ca = (db.session.get(CA, int(ca_ref), populate_existing=True, with_for_update=True)
          if ca_ref is not None and str(ca_ref).isdecimal() else None)
    if ca is None:
        raise ValueError('The CA to revoke no longer exists')
    if ca.is_revoked:
        return {'id': None, 'ca_id': ca.id, 'cn': data.get('cn'),
                'revoked': True, 'already_revoked': True}
    reason, invalidity_at = _approved_revocation_params(data)
    _close_duplicate_requests(approval, 'target_ca_id', ca.id)
    username = _requester_name(approval, data)
    ca, warnings = CAService.revoke_ca(ca.id, reason=reason, username=username,
                                       invalidity_at=invalidity_at)
    ca_id = ca.id
    announce_ca_revoked(ca, username, reason)
    logger.info(f"CA {ca_id} revoked via approval #{approval.id}")
    return {'id': None, 'ca_id': ca_id, 'cn': data.get('cn'), 'revoked': True,
            'reason': reason, 'warnings': warnings}


def _revoke_approved_cross_certificate(approval, data):
    """Revoke the cross-certificate an approved 'cross_revocation' request names."""
    from models.ca_cross_certificate import CACrossCertificate
    from services.ca import cross_certs
    row = _row(CACrossCertificate, data.get('cross_certificate_id'))
    if row is None:
        raise ValueError('The cross-certificate to revoke no longer exists')
    if row.revoked:
        return {'id': None, 'ca_id': row.ca_id, 'cn': data.get('cn'), 'revoked': True, 'already_revoked': True}
    reason, invalidity_at = _approved_revocation_params(data)
    _close_duplicate_requests(approval, 'cross_certificate_id', row.id)
    username = _requester_name(approval, data)
    try:
        warnings = cross_certs.revoke(row, reason, username, invalidity_at)
    except cross_certs.CrossCertError as e:
        raise ValueError(e.message) from e
    cross_certs.announce(row.ca, 'revoked', row, username, {'reason': reason})
    return {'id': None, 'ca_id': row.ca_id, 'cn': data.get('cn'), 'revoked': True,
            'reason': reason, 'warnings': warnings}


def _issue_approved_certificate(approval):
    """Issue a certificate from an approved request's stored data.
    
    Re-invokes the certificate creation logic using the original request data.
    Returns the certificate dict on success, raises on failure.
    """
    from services.policy_service import PolicyEvaluationService
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from utils import key_algorithms
    from cryptography.hazmat.backends import default_backend
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID, ExtensionOID
    from utils.datetime_utils import utc_now

    data = PolicyEvaluationService.get_request_data(approval)
    if not data:
        raise ValueError("No request data stored in approval")
    if approval.request_type == 'csr':
        return _issue_approved_csr(approval, data)
    if approval.request_type == 'renewal':
        return _issue_approved_renewal(approval, data)
    if approval.request_type == 'revocation':
        return _revoke_approved_certificate(approval, data)
    if approval.request_type == 'ca_revocation':
        return _revoke_approved_ca(approval, data)
    if approval.request_type == 'cross_revocation':
        return _revoke_approved_cross_certificate(approval, data)

    # The fields the approver read, the names as the issue form reads them
    from services.approval_names import shown_fields
    from utils.san_parse import _coerce_san_list
    data = shown_fields(approval.request_type, data)
    for field in ('san_dns', 'san_ip', 'san_email', 'san_uri', 'san_upn'):
        data[field] = _coerce_san_list(data.get(field))

    # Resolve the template the request was made against (issue #226 semantics:
    # templates govern issuance — KU/EKU, digest, and the defaults for key
    # type / validity). Without this, approved requests silently degraded to
    # the legacy hardcoded profile and produced certs that were NOT what the
    # template promised.
    template = None
    if data.get('template_id'):
        template = _row(CertificateTemplate, data['template_id'])
        if not template:
            raise ValueError(f"Template {data['template_id']} not found")
        if not template.is_active:
            raise ValueError(f"Template '{template.name}' is disabled")
        from services.template_service import bucket_san_refusal
        san_refusal = bucket_san_refusal(template, data)
        if san_refusal:
            from services.policy_service import PolicyViolation
            raise PolicyViolation(san_refusal)
    # As a number: the policies scoped to the template are found by it
    data['template_id'] = template.id if template else None

    # Re-clamp validity at issuance time:
    #   0) template default when the request didn't pick one (digest behaves
    #      the same way — the template's digest is imposed at signing)
    #   1) the cap of the approving policy (services/approval_terms.py, shared with what the approver reads)
    from services.approval_terms import form_key, form_validity
    requested_validity, validity_days = form_validity(data, template, approval.policy)
    shortened = validity_days < requested_validity
    data['validity_days'] = validity_days  # propagate clamp to the rest of the function
    
    ca = _ca_for_request(data)
    if not ca:
        raise ValueError(f"CA {data.get('ca_id')} not found")
    data['ca_id'] = ca.id
    if not ca.has_private_key:
        raise ValueError("CA private key not available")
    if not ca.crt:
        raise ValueError("CA is awaiting its certificate")
    if ca.offline:
        raise ValueError("CA is offline; restore it before issuing")
    if ca.revoked_in_chain:
        raise ValueError("CA is revoked and can no longer issue certificates")

    # Load CA cert and key
    ca_cert_pem = base64.b64decode(ca.crt)
    ca_cert = x509.load_pem_x509_certificate(ca_cert_pem, default_backend())
    from utils.ca_signing_window import check_issuer_window
    check_issuer_window(ca_cert)
    from services.hsm.ca_key_loader import get_ca_signing_key
    ca_key = get_ca_signing_key(ca)
    
    # Generate key pair. The stored request is the raw payload (the approval is
    # created before cert_create fills key params), so this path has to run the
    # same template fill and key parse the direct route does. Without it an EC
    # template with a blank key_size silently fell back to SECP256R1 via the old
    # curve_map default (#226, #318).
    normalized_key = form_key(data, template)

    # Policy Rules (#335), re-checked at issuance time against every policy in
    # scope (the approving policy included): key type, DNS SAN cap, validity cap.
    from services.policy_service import PolicyViolation
    from utils.san_parse import auto_san_buckets_from_cn as _implicit_sans
    _requested_dns = list(data.get('san_dns') or [])
    from services.template_service import allowed_implicit_buckets
    _implicit_dns = allowed_implicit_buckets(template, _implicit_sans(
        data.get('cn') or '', data.get('cert_type', 'server'),
        subject_email=data.get('email'),
    )).get('san_dns') or []
    _policies = PolicyEvaluationService.applicable_policies(
        data['ca_id'], data.get('template_id'), data.get('cn'), _requested_dns)
    _rule_context = {'operation': 'issuance', 'subject': data.get('cn'), 'ca_id': data['ca_id'],
                     'requester': _requester_name(approval, data)}
    _advisories = []
    _violations, validity_days, _capped_by = PolicyEvaluationService.enforce_rules(
        _policies, key_type=normalized_key,
        dns_name_count=len(set(_requested_dns) | set(_implicit_dns)),
        validity_days=validity_days, context=_rule_context, notices=_advisories,
    )
    from utils.issuance_defaults import digest_replaced_notice, template_digest
    _preferred_digest = template_digest(template, ca_key)
    _sign_hash, _digest_violations = PolicyEvaluationService.checked_signing_hash(
        _policies, ca_key, _preferred_digest, explicit=False,
        context=_rule_context, notices=_advisories)
    _violations += _digest_violations
    if _violations:
        raise PolicyViolation('; '.join(_violations))
    data['validity_days'] = validity_days
    # Reported to the approver like the issue form reports it to the requester
    _notices = []
    _capper = _capped_by or (approval.policy.name if approval.policy and shortened else None)
    if _capper and validity_days < requested_validity:
        _notices.append(notices_mod.validity_shortened(
            requested_validity, validity_days,
            notices_mod.policy_validity_reason(_capper, validity_days)))
    _notices += notices_mod.collect(digest_replaced_notice(_policies, _preferred_digest, _sign_hash))
    _notices += _advisories
    new_key = key_algorithms.generate(normalized_key)
    
    # Build subject
    subject_attrs = [x509.NameAttribute(NameOID.COMMON_NAME, data['cn'])]
    for field, oid in [('organization', NameOID.ORGANIZATION_NAME), ('organizational_unit', NameOID.ORGANIZATIONAL_UNIT_NAME),
                       ('country', NameOID.COUNTRY_NAME), ('state', NameOID.STATE_OR_PROVINCE_NAME), ('locality', NameOID.LOCALITY_NAME),
                       ('email', NameOID.EMAIL_ADDRESS)]:
        if data.get(field):
            val = data[field].upper() if field == 'country' else data[field]
            subject_attrs.append(x509.NameAttribute(oid, val))
    
    subject = x509.Name(subject_attrs)
    # validity_days already clamped + propagated above
    validity_days = data['validity_days']
    now = utc_now()

    # CA-chain sanity: validity must not extend past the CA's own certificate
    ca_not_after = ca_cert.not_valid_after_utc.replace(tzinfo=None)
    if now + timedelta(days=validity_days) > ca_not_after:
        raise ValueError(
            f"validity_days exceeds CA expiration ({ca_not_after.isoformat()})")
    
    builder = x509.CertificateBuilder()
    builder = builder.subject_name(subject)
    builder = builder.issuer_name(ca_cert.subject)
    builder = builder.public_key(new_key.public_key())
    builder = builder.serial_number(x509.random_serial_number())
    builder = builder.not_valid_before(cert_not_before(now))
    builder = builder.not_valid_after(now + timedelta(days=validity_days))
    
    builder = builder.add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    
    # Key Usage / Extended Key Usage.
    # A template's extensions_template is the source of truth for KU/EKU
    # (issue #226); without a template the legacy cert_type profile applies.
    cert_type = data.get('cert_type', 'server')
    tpl_ext = {}
    if template and template.extensions_template:
        try:
            tpl_ext = template.extensions_template
            # tolerate double-encoded JSON from older/import payloads
            for _ in range(2):
                if isinstance(tpl_ext, str):
                    tpl_ext = json.loads(tpl_ext)
            if not isinstance(tpl_ext, dict):
                tpl_ext = {}
        except (ValueError, TypeError):
            tpl_ext = {}

    ku_name_to_flag = {
        'digitalsignature': 'digital_signature',
        'keyencipherment': 'key_encipherment',
        'contentcommitment': 'content_commitment',
        'nonrepudiation': 'content_commitment',
        'dataencipherment': 'data_encipherment',
        'keyagreement': 'key_agreement',
        # keyCertSign / cRLSign are CA bits: never taken from a template
        # onto a leaf (the CSR trunk and SCEP never did)
    }

    # The same profiles as the direct issue path, so an approved request
    # yields the certificate the requester asked for (self-review of #347)
    profile = profile_for(cert_type)
    ku_flags = profile['ku']
    base_ekus = profile['eku']

    tpl_ku = tpl_ext.get('key_usage')
    if isinstance(tpl_ku, list) and tpl_ku:
        mapped = dict.fromkeys(ku_flags, False)
        for name in tpl_ku:
            flag = ku_name_to_flag.get(str(name).lower())
            if flag:
                mapped[flag] = True
        if any(mapped.values()):
            ku_flags = mapped

    tpl_eku = tpl_ext.get('extended_key_usage')
    if isinstance(tpl_eku, list) and tpl_eku:
        tpl_oid_strs, tpl_err = normalize_extra_ekus(tpl_eku)
        if tpl_err:
            raise ValueError(f'Invalid template EKUs: {tpl_err}')
        base_ekus = to_object_identifiers(tpl_oid_strs)

    # extra_ekus of the request, merged on top like the direct path does
    extra_oid_strs, extra_err = normalize_extra_ekus(data.get('extra_ekus'))
    if extra_err:
        raise ValueError(f'Invalid extra_ekus: {extra_err}')
    base_ekus = merge_eku_lists(base_ekus, to_object_identifiers(extra_oid_strs))
    if ExtendedKeyUsageOID.TIME_STAMPING in base_ekus:
        _tsa_violations = PolicyEvaluationService.tsa_signer_violations(data['ca_id'], new_key.public_key())
        if _tsa_violations:
            raise PolicyViolation('; '.join(_tsa_violations))

    # Same key-type clamp as the direct issue path (#327): no keyEncipherment
    # on an EC key, keyAgreement instead for an S/MIME one.
    asked_ku = x509.KeyUsage(**ku_flags)
    granted_ku = key_usage_for_key(new_key.public_key(), asked_ku, base_ekus)
    builder = builder.add_extension(granted_ku, critical=True)
    # The template asked for these bits: dropping one is said, the profile's is not
    if ku_flags is not profile['ku']:
        _notices = notices_mod.collect(_notices, key_usage_notice(new_key.public_key(), asked_ku, granted_ku))
    if base_ekus:
        builder = builder.add_extension(x509.ExtendedKeyUsage(base_ekus), critical=False)
        builder = add_ocsp_nocheck_if_responder(builder, base_ekus)
    
    # SANs
    from ipaddress import ip_address
    san_list = []
    for dns in data.get('san_dns', []):
        san_list.append(x509.DNSName(dns))
    for ip in data.get('san_ip', []):
        san_list.append(x509.IPAddress(ip_address(ip)))
    for email in data.get('san_email', []):
        san_list.append(x509.RFC822Name(email))
    for uri in data.get('san_uri', []) or []:
        san_list.append(x509.UniformResourceIdentifier(uri))
    if data.get('san_upn'):
        from utils.upn_san import build_upn_other_name, is_valid_upn
        for upn in data['san_upn']:
            if not is_valid_upn(upn):
                raise ValueError(f'Invalid UPN format: {upn}')
            san_list.append(build_upn_other_name(upn))
    
    cn = data['cn']
    from utils.san_parse import auto_san_buckets_from_cn

    implicit = allowed_implicit_buckets(
        template, auto_san_buckets_from_cn(cn, cert_type, subject_email=data.get('email')))
    for dns in implicit.get('san_dns') or []:
        if dns not in data.get('san_dns', []):
            san_list.insert(0, x509.DNSName(dns))
    for ip in implicit.get('san_ip') or []:
        if ip not in data.get('san_ip', []):
            san_list.insert(0, x509.IPAddress(ip_address(ip)))
    for email in implicit.get('san_email') or []:
        if email not in data.get('san_email', []):
            san_list.insert(0, x509.RFC822Name(email))
    
    if san_list:
        builder = builder.add_extension(x509.SubjectAlternativeName(san_list), critical=False)
    if data.get('ocsp_must_staple'):
        builder = builder.add_extension(
            x509.TLSFeature([x509.TLSFeatureType.status_request]), critical=False,
        )

    # Enforce the CA chain's NameConstraints (RFC 5280 §4.2.1.10) on the
    # approved subject + SANs before signing.
    from services.trust_store.constraints_mixin import validate_name_constraints
    from utils.request_names import cn_may_name_host
    validate_name_constraints(ca_cert, subject, san_list or None,
                              cn_may_name_host=cn_may_name_host(cert_type, base_ekus))

    # SKI/AKI
    builder = builder.add_extension(x509.SubjectKeyIdentifier.from_public_key(new_key.public_key()), critical=False)
    builder = builder.add_extension(authority_key_identifier_from_issuer(ca_cert), critical=False)
    
    # CDP/OCSP/CPS
    if ca.cdp_enabled:
        cdp_urls = [url.replace('{ca_refid}', ca.url_ref) for url in ca.get_cdp_urls()]
        if cdp_urls:
            builder = builder.add_extension(x509.CRLDistributionPoints([
                x509.DistributionPoint(full_name=[x509.UniformResourceIdentifier(url)], relative_name=None, reasons=None, crl_issuer=None)
                for url in cdp_urls
            ]), critical=False)
    aia_descs = []
    if ca.ocsp_enabled:
        for uri in ca.get_ocsp_urls():
            aia_descs.append(x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.OCSP, x509.UniformResourceIdentifier(uri)))
    if ca.aia_ca_issuers_enabled:
        for url in ca.get_aia_urls():
            aia_descs.append(x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(url.replace('{ca_refid}', ca.url_ref))))
    if aia_descs:
        builder = builder.add_extension(x509.AuthorityInformationAccess(aia_descs), critical=False)
    from utils.qc_statements import add_certificate_policies, add_qc_statements, template_policy_oids
    builder = add_certificate_policies(
        builder, ca.cps_uri if ca.cps_enabled else None, ca.cps_oid, template_policy_oids(tpl_ext))
    builder = add_qc_statements(builder, tpl_ext)
    from utils.custom_extensions import add_custom_extensions, issuance_custom_extensions
    builder = add_custom_extensions(
        builder, issuance_custom_extensions(template, data.get('custom_extensions')))
    
    # Sign with the digest resolved against the policies above
    new_cert = builder.sign(ca_key, _sign_hash, default_backend(),
                            rsa_padding=rsa_padding_for(ca_key, _sign_hash))
    # Same CT policy as the direct issue form (raises ValueError when
    # ct_required cannot be met: the approval stays pending with the reason)
    from utils.ct_client import apply_ct_policy
    new_cert, _ = apply_ct_policy(new_cert, ca_cert, ca_key)
    cert_pem = new_cert.public_bytes(serialization.Encoding.PEM).decode('utf-8')
    key_pem = private_key_to_pem(new_key).decode('utf-8')
    
    # Extract SKI/AKI
    cert_ski, cert_aki = None, None
    try:
        ext = new_cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
        cert_ski = ext.value.key_identifier.hex(':').upper()
    except Exception:
        pass
    try:
        ext = new_cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
        if ext.value.key_identifier:
            cert_aki = ext.value.key_identifier.hex(':').upper()
    except Exception:
        pass
    
    # Save to DB — encrypt private key at rest (matches CertificateService.sign_csr), keep the
    # template link and record the issued divergences from its defaults (#258).
    prv_encoded = encrypt_private_key(base64.b64encode(key_pem.encode()).decode())

    # normalized_key is what was actually generated (RSA size or OpenSSL curve
    # name), so it reflects a `curve` override too; compute_template_overrides
    # normalizes it to the template's label form for the divergence check.
    template_overrides = compute_template_overrides(
        template, key_type=normalized_key, validity_days=validity_days,
        digest=template.digest if template else None,
    ) if template else None
    db_cert = Certificate(
        refid=str(uuid.uuid4())[:8],
        descr=data.get('description', data['cn']),
        caref=ca.refid,
        crt=base64.b64encode(cert_pem.encode()).decode(),
        prv=prv_encoded,
        cert_type=cert_type,
        subject=new_cert.subject.rfc4514_string(),
        issuer=new_cert.issuer.rfc4514_string(),
        serial_number=format(new_cert.serial_number, 'x'),
        aki=cert_aki,
        ski=cert_ski,
        valid_from=now,
        valid_to=now + timedelta(days=validity_days),
        san_dns=json.dumps(data.get('san_dns', [])),
        san_ip=json.dumps(data.get('san_ip', [])),
        san_email=json.dumps(data.get('san_email', [])),
        san_uri=json.dumps(data.get('san_uri', []) or []),
        san_upn=json.dumps(data.get('san_upn', []) or []),
        ocsp_must_staple=bool(data.get('ocsp_must_staple')),
        source='approval',
        template_id=template.id if template else None,
        template_overrides=template_overrides,
        created_by=approval.requester.username if approval.requester else 'system'
    )
    db.session.add(db_cert)
    
    # Link approval to issued cert: the id exists only once flushed. Only the
    # request that finds the sentinel still empty may link (and keep) its
    # certificate: two approvers racing on SQLite, which serialises writes
    # but not read-check-write, would otherwise both issue
    db.session.flush()
    claimed = db.session.query(ApprovalRequest).filter(
        ApprovalRequest.id == approval.id,
        ApprovalRequest.certificate_id.is_(None),
    ).update({ApprovalRequest.certificate_id: db_cert.id}, synchronize_session=False)
    if claimed != 1:
        db.session.rollback()
        raise RuntimeError('A certificate was already issued for this approval')
    approval.certificate_id = db_cert.id
    ok, _err = safe_commit(logger, "Failed to link approval to certificate")
    if not ok:
        # The caller (approve_request) treats any exception as a failed
        # issuance; returning the Flask error tuple here used to land it in
        # the JSON response as `certificate`
        raise RuntimeError('Failed to link approval to certificate')
    
    logger.info(f"Certificate CN={data['cn']} issued via approval #{approval.id}")
    
    return {
        'id': db_cert.id,
        'cn': data['cn'],
        'serial_number': db_cert.serial_number,
        'valid_from': now.isoformat(),
        'valid_to': (now + timedelta(days=validity_days)).isoformat(),
        'notices': _notices,
    }


# ============ Policy Management ============

_ADVISORY_RULE_KEYS = ('allowed_key_types', 'allowed_digests', 'allowed_signature_schemes',
                       'key_type_horizons', 'key_type_issue_until', 'tsa_signer_key_types',
                       'hsm_certifications')


def _validated_key_labels(rules, key):
    """Normalise the list *key* of *rules* in place; an error message or None."""
    from services.template_service import _normalize_key_type_label
    values = rules.get(key)
    if values is None:
        return None
    if not isinstance(values, list):
        return f'{key} must be a list'
    labels = [_normalize_key_type_label(k) if isinstance(k, (str, int)) else None for k in values]
    if None in labels:
        return f'Unknown key type in {key}: {values[labels.index(None)]}'
    rules[key] = list(dict.fromkeys(labels))
    return None


def _validated_dates(rules, key):
    """Normalise the ``{label: YYYY-MM-DD}`` rule *key* in place; an error message or None."""
    from services.policy_service import parse_rule_date
    from services.template_service import _normalize_key_type_label
    mapping = rules.get(key)
    if mapping is None:
        return None
    if not isinstance(mapping, dict):
        return f'{key} must be an object of key type to YYYY-MM-DD date'
    out = {}
    for label, when in mapping.items():
        norm = _normalize_key_type_label(label) if isinstance(label, str) else None
        if norm is None:
            return f'Unknown key type in {key}: {label}'
        if parse_rule_date(when) is None:
            return f'{key} date for {label} must be YYYY-MM-DD'
        out[norm] = when
    rules[key] = out
    return None


def _validated_certifications(rules, key):
    """Check the ``{certification: YYYY-MM-DD or null}`` rule *key*; an error message or None."""
    from models.hsm import HsmProvider
    from services.policy_service import parse_rule_date
    mapping = rules.get(key)
    if mapping is None:
        return None
    if not isinstance(mapping, dict):
        return f'{key} must be an object of HSM certification to YYYY-MM-DD date or null'
    for code, when in mapping.items():
        if code not in HsmProvider.CERTIFICATIONS:
            return (f'Unknown certification in {key}: {code} '
                    f'(one of: {", ".join(HsmProvider.CERTIFICATIONS)})')
        if when is not None and parse_rule_date(when) is None:
            return f'{key} date for {code} must be YYYY-MM-DD or null'
    return None


def _validated_algorithm_rules(rules, *, fips_check=True):
    """Check and normalise the key, hash, scheme and date rules of *rules* in
    place; an error message or None."""
    from services.policy_service import SIGNATURE_SCHEMES, normalize_digest
    for key in ('allowed_key_types', 'tsa_signer_key_types'):
        error = _validated_key_labels(rules, key)
        if error:
            return error
    if fips_check:
        refused = [label for label in rules.get('allowed_key_types') or []
                   if not key_algorithms.fips_approved(label)]
        if refused:
            fips_mode.refuse(f'{refused[0]} keys')
    digests = rules.get('allowed_digests')
    if digests is not None:
        if not isinstance(digests, list):
            return 'allowed_digests must be a list'
        names = [normalize_digest(d) if isinstance(d, str) else None for d in digests]
        if None in names:
            return f'Unknown digest in allowed_digests: {digests[names.index(None)]}'
        rules['allowed_digests'] = list(dict.fromkeys(names))
    schemes = rules.get('allowed_signature_schemes')
    if schemes is not None:
        if not isinstance(schemes, list):
            return 'allowed_signature_schemes must be a list'
        bad = [x for x in schemes if not isinstance(x, str) or x not in SIGNATURE_SCHEMES]
        if bad:
            return (f'Unknown signature scheme in allowed_signature_schemes: {bad[0]} '
                    f'(one of: {", ".join(SIGNATURE_SCHEMES)})')
        rules['allowed_signature_schemes'] = list(dict.fromkeys(schemes))
    for key in ('key_type_horizons', 'key_type_issue_until'):
        error = _validated_dates(rules, key)
        if error:
            return error
    return _validated_certifications(rules, 'hsm_certifications')


def _validated_dns_pattern(rules):
    # One pattern per policy: a list would match no name and silently skip the policy
    san = rules.get('san_restrictions')
    if san is None:
        return None
    if not isinstance(san, dict):
        return 'san_restrictions must be an object'
    pattern = san.get('dns_pattern')
    if pattern is None:
        return None
    if not isinstance(pattern, str):
        return 'dns_pattern must be a string'
    if ',' in pattern or any(c.isspace() for c in pattern.strip()):
        return 'dns_pattern holds a single pattern: create one policy per domain'
    return None


def _validated_rules(rules):
    """``(rules, error)``: key-type, digest, scheme and date rules normalised,
    unknown values refused."""
    from services.policy_service import strip_dead_rules
    if not isinstance(rules, dict):
        return None, 'rules must be an object'
    rules = strip_dead_rules(rules)
    error = _validated_algorithm_rules(rules) or _validated_dns_pattern(rules)
    for key in ('require_hsm_ca_key', 'pq_standalone'):
        if error is None and key in rules and not isinstance(rules[key], bool):
            error = f'{key} must be true or false'
    advisories = rules.get('advisories')
    if error is None and advisories is not None:
        if not isinstance(advisories, dict):
            error = 'advisories must be an object'
        else:
            extra = [k for k in advisories if k not in _ADVISORY_RULE_KEYS]
            if extra:
                error = f'advisories cannot hold {extra[0]} (one of: {", ".join(_ADVISORY_RULE_KEYS)})'
            else:
                advisories = dict(advisories)
                error = _validated_algorithm_rules(advisories, fips_check=False)
                rules['advisories'] = advisories
    if error:
        return None, error
    return rules, None


def _validated_operations(data):
    """``(operations, error)`` from ``operations``, else from the legacy
    ``policy_type``; operations None when the body names neither."""
    if 'operations' in data:
        ops = data['operations']
        if (not isinstance(ops, list) or not ops
                or any(not isinstance(op, str) or op not in OPERATIONS for op in ops)):
            return None, f'operations must be a non-empty list of: {", ".join(OPERATIONS)}'
        return ops, None
    if 'policy_type' in data:
        if data['policy_type'] not in OPERATIONS:
            return None, f'policy_type must be one of: {", ".join(OPERATIONS)}'
        return [data['policy_type']], None
    return None, None


@bp.route('/api/v2/policies/effective', methods=['GET'])
@require_auth(key_scopes=['read:policies', 'write:certificates', 'write:csrs'])
def effective_policy_algorithms():
    """Key types, digests, signature schemes and date horizons the active policies
    leave for a CA and template, so a form offers only what issuance will accept
    (null = unrestricted)."""
    from services.policy_service import PolicyEvaluationService
    from utils.row_id import row_id
    ca_id = row_id(request.args.get('ca_id'))
    template_id = row_id(request.args.get('template_id'))
    key_types, digests = PolicyEvaluationService.effective_algorithms(ca_id, template_id)
    data = {'allowed_key_types': key_types, 'allowed_digests': digests,
            **PolicyEvaluationService.effective_signature_rules(ca_id, template_id),
            'ml_dsa': key_algorithms.mldsa_supported()}  # whether this build can use ML-DSA keys
    if fips_mode.enabled():
        data['fips'] = True  # the FIPS system policy is part of the result
    return success_response(data=data)

@bp.route('/api/v2/policies', methods=['GET'])
@require_auth(['read:policies'])
def list_policies():
    """List all certificate policies"""
    policies = CertificatePolicy.query.order_by(CertificatePolicy.priority).all()
    return success_response(data=[p.to_dict() for p in policies])


@bp.route('/api/v2/policies/<int:policy_id>', methods=['GET'])
@require_auth(['read:policies'])
def get_policy(policy_id):
    """Get policy details"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    return success_response(data=policy.to_dict())


def _scope_refusal(data):
    """The refusal of a ``ca_id`` or a ``template_id`` that names nothing, else None; each becomes the row's own id."""
    for field, model, label in (('ca_id', CA, 'CA'), ('template_id', CertificateTemplate, 'Template')):
        if data.get(field) in (None, ''):
            if field in data:
                data[field] = None
            continue
        row = _row(model, data[field])
        if row is None:
            return f'{label} not found'
        data[field] = row.id
    return None


@bp.route('/api/v2/policies', methods=['POST'])
@require_auth(['write:policies'])
def create_policy():
    """Create new certificate policy"""
    data = request.get_json()
    
    if not data.get('name'):
        return error_response("Policy name is required", 400)
    
    # Check uniqueness
    if CertificatePolicy.query.filter_by(name=data['name']).first():
        return error_response("Policy name already exists", 400)
    
    operations, operations_error = _validated_operations(data)
    if operations_error:
        return error_response(operations_error, 400)
    emails, emails_error = validated_emails(data.get('notification_emails'))
    if emails_error:
        return error_response(emails_error, 400)
    scope_error = _scope_refusal(data)
    if scope_error:
        return error_response(scope_error, 400)

    policy = CertificatePolicy(
        name=data['name'],
        description=data.get('description'),
        ca_id=data.get('ca_id'),
        template_id=data.get('template_id'),
        requires_approval=data.get('requires_approval', False),
        approval_group_id=data.get('approval_group_id'),
        min_approvers=data.get('min_approvers', 1),
        notify_on_violation=bool(data.get('notify_on_violation', True)),
        is_active=data.get('is_active', True),
        priority=data.get('priority', 100),
        created_by=g.current_user.username if hasattr(g, 'current_user') and g.current_user else None
    )
    
    if data.get('rules'):
        rules, rules_error = _validated_rules(data['rules'])
        if rules_error:
            return error_response(rules_error, 400)
        policy.set_rules(rules)
    policy.set_operations(operations or legacy_operations('issuance'))
    
    if emails:
        policy.notification_emails = json.dumps(emails)
    
    db.session.add(policy)
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to create policy: {e}")
        return error_response('Failed to create policy', 500)
    
    AuditService.log_action(
        action='create',
        resource_type='policy',
        resource_id=policy.id,
        resource_name=policy.name,
        details=f'Created policy: {policy.name}',
        success=True
    )
    
    return success_response(data=policy.to_dict(), message="Policy created")


@bp.route('/api/v2/policies/<int:policy_id>', methods=['PUT'])
@require_auth(['write:policies'])
def update_policy(policy_id):
    """Update certificate policy"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    data = request.get_json()
    if 'rules' in data:
        rules, rules_error = _validated_rules(data['rules'] or {})
        if rules_error:
            return error_response(rules_error, 400)
    operations, operations_error = _validated_operations(data)
    if operations_error:
        return error_response(operations_error, 400)
    emails, emails_error = validated_emails(data.get('notification_emails'))
    if emails_error:
        return error_response(emails_error, 400)
    scope_error = _scope_refusal(data)
    if scope_error:
        return error_response(scope_error, 400)

    # Update fields
    if 'name' in data:
        existing = CertificatePolicy.query.filter_by(name=data['name']).first()
        if existing and existing.id != policy_id:
            return error_response("Policy name already exists", 400)
        policy.name = data['name']
    
    if 'description' in data:
        policy.description = data['description']
    if operations is not None:
        policy.set_operations(operations)
    if 'ca_id' in data:
        policy.ca_id = data['ca_id']
    if 'template_id' in data:
        policy.template_id = data['template_id']
    if 'requires_approval' in data:
        policy.requires_approval = data['requires_approval']
    if 'approval_group_id' in data:
        policy.approval_group_id = data['approval_group_id']
    if 'min_approvers' in data:
        policy.min_approvers = data['min_approvers']
    if 'notify_on_violation' in data:
        policy.notify_on_violation = bool(data['notify_on_violation'])
    if 'is_active' in data:
        policy.is_active = data['is_active']
    if 'priority' in data:
        policy.priority = data['priority']
    if 'rules' in data:
        policy.set_rules(rules)
    if 'notification_emails' in data:
        policy.notification_emails = json.dumps(emails) if emails else None
    
    ok, _err = safe_commit(logger, "Failed to update policy")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='update',
        resource_type='policy',
        resource_id=policy.id,
        resource_name=policy.name,
        details=f'Updated policy: {policy.name}',
        success=True
    )
    
    return success_response(data=policy.to_dict(), message="Policy updated")


@bp.route('/api/v2/policies/<int:policy_id>', methods=['DELETE'])
@require_auth(['delete:policies'])
def delete_policy(policy_id):
    """Delete certificate policy"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    
    # Check for pending requests (one past its expiry does not count)
    from services.approval_gate import expire_stale_requests
    expire_stale_requests()
    pending = ApprovalRequest.query.filter_by(
        policy_id=policy_id,
        status='pending'
    ).count()
    
    if pending > 0:
        return error_response(f"Cannot delete policy with {pending} pending approval requests", 400)
    
    try:
        # Clean up completed/rejected approval requests
        ApprovalRequest.query.filter_by(policy_id=policy_id).delete()
        
        policy_name = policy.name
        db.session.delete(policy)
        db.session.commit()
        
        AuditService.log_action(
            action='delete',
            resource_type='policy',
            resource_id=policy_id,
            resource_name=policy_name,
            details=f'Deleted policy: {policy_name}',
            success=True
        )
        
        return success_response(message="Policy deleted")
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete policy {policy_id}: {e}")
        return error_response('Failed to delete policy', 500)


@bp.route('/api/v2/policies/<int:policy_id>/toggle', methods=['POST'])
@require_auth(['write:policies'])
def toggle_policy(policy_id):
    """Enable/disable policy"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    policy.is_active = not policy.is_active
    try:
        db.session.commit()
        status = "enabled" if policy.is_active else "disabled"
        return success_response(data=policy.to_dict(), message=f"Policy {status}")
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to toggle policy {policy_id}: {e}")
        return error_response('Failed to update policy', 500)


# ============ Approval Requests ============

@bp.route('/api/v2/approvals', methods=['GET'])
@require_auth(['read:approvals'])
def list_approvals():
    """List approval requests"""
    status = request.args.get('status', 'pending')

    # A request past its expiry is listed as expired, not pending
    from services.approval_gate import expire_stale_requests
    expire_stale_requests()

    query = ApprovalRequest.query.options(
        db.joinedload(ApprovalRequest.policy), db.joinedload(ApprovalRequest.requester))
    if status != 'all':
        query = query.filter_by(status=status)
    
    requests = query.order_by(ApprovalRequest.created_at.desc()).all()
    named = ApprovalRequest.templates_named(requests)  # held until the answer is written: each is read once  # noqa: F841
    return success_response(data=[r.to_dict() for r in requests])


@bp.route('/api/v2/approvals/<int:request_id>', methods=['GET'])
@require_auth(['read:approvals'])
def get_approval(request_id):
    """Get approval request details"""
    approval = db.get_or_404(ApprovalRequest, request_id)
    if approval.status == 'pending' and _approval_is_expired(approval):
        approval.status = 'expired'
        approval.resolved_at = utc_now()
        safe_commit(logger, "Failed to expire request")
    outcome = approval_terms.rehearse(approval) if approval.status == 'pending' else None
    return success_response(data=approval.to_dict(outcome, alone=True))


def _has_voted(approval, user_id, digest=None):
    """Whether *user_id*'s vote still counts: an approval of other terms than *digest* may be given again."""
    from services.approval_votes import void_reason
    return approval is not None and user_id is not None and any(
        v.get('user_id') == user_id and not approval.outdated(v, digest) and not void_reason(approval, v)
        for v in approval.get_approvals())


def _voter_refusal(user, approval):
    """``(message, status)`` when the current user may not vote on *approval*, read under its lock."""
    if user is not None and getattr(user, 'id', None) is not None and not db.session.query(
            User.id).filter(User.id == user.id, User.active.is_(True)).first():
        return 'Your account is disabled', 403
    allowed, reason = _user_can_act_on_approval(user, approval)
    return None if allowed else (reason or 'Not authorized to act on this request', 403)


def refused_as_not_read(outcome, certificate, kind, request_id, label, action, username):
    """The answer to an approval whose *certificate*, never signed, was not the one read; logged and audited."""
    differing = approval_terms.differing(outcome, certificate)
    logger.warning('%s: not signed, what it issues is not what was read (%s)', label,
                   ', '.join(differing) or outcome.error or 'nothing could be read')
    AuditService.log_action(
        action=action, resource_type=kind, resource_id=str(request_id), resource_name=label,
        details=f"Approval vote by {username} not kept: what it issues is not what was read"
                f"{' (' + ', '.join(differing) + ')' if differing else ''}", success=False)
    if not outcome.terms:
        return error_response('What this request would issue could not be told'
                              f"{': ' + outcome.error if outcome.error else ''}", 409,
                              problem_type=approval_terms.CHANGED_PROBLEM)
    return terms_changed(differing)


def _outcome_of(request_id):
    approval = db.session.get(ApprovalRequest, request_id)
    if approval is None or approval.status != 'pending':
        return approval_terms.Outcome()
    return approval_terms.rehearse(approval)


def terms_changed(changes):
    return error_response(
        'What this request would issue changed since you read it: read it again, then decide', 409,
        details={'changes': changes}, problem_type=approval_terms.CHANGED_PROBLEM)


ISSUE_FAILED = 'Certificate issuance failed. Check server logs.'


def issue_error_text(e) -> str:
    """What an approver is told of an issuance that raised *e*."""
    from services.hsm.base_provider import HsmCredentialsRefused
    from services.cert.renewal import RenewalError
    from services.policy_service import PolicyViolation
    from utils.custom_extensions import TemplateConfigError
    if isinstance(e, PolicyViolation):
        return f'Policy violation: {e}'
    if isinstance(e, RenewalError):
        return e.message
    if isinstance(e, (TemplateConfigError, HsmCredentialsRefused)):
        return str(e)
    if isinstance(e, RuntimeError) and 'already issued' in str(e):
        return 'A certificate was already issued for this request by another approver; reload it'
    if isinstance(e, ValueError) and not any(
            marker in str(e) for marker in ('signing key', 'KEY_ENCRYPTION_KEY', 'HSM')):
        # The issuance service's own refusals (CA offline, validity past the CA, template gone...): the
        # approver needs the reason to know what to fix before retrying. Key-material failures stay
        # generic, as on the direct route.
        return str(e)
    return ISSUE_FAILED


@bp.route('/api/v2/approvals/<int:request_id>/approve', methods=['POST'])
@require_auth(['write:approvals'])
@busy_answers_503
def approve_request(request_id):
    """Approve a request — triggers certificate issuance if fully approved.

    Race-safe: the pending row is taken by a write (``lock_pending``) held until
    the commit on both engines, so a concurrent vote or rejection waits, then
    reads this one. Also enforces:
      * one vote per user (idempotency for double-clicks / multiple tabs)
      * single issuance via approval.certificate_id sentinel
      * nothing issued but the terms read (``services.approval_terms``)
    """
    data = request.get_json() or {}
    as_read = data.get('terms_digest')
    if as_read is not None and not isinstance(as_read, str):
        return error_response('terms_digest must be a string', 400)
    user = g.current_user if hasattr(g, 'current_user') else None
    user_id = getattr(user, 'id', None)
    username = getattr(user, 'username', None) or 'system'

    db.session.expire_all()
    # Read before the row is locked, and compared with what is signed once it is
    outcome = _outcome_of(request_id)
    db.session.expire_all()
    try:
        return _approve_locked(request_id, data.get('comment'), user, user_id, username, outcome, as_read)
    except signature_watch.NotAsRead as e:
        # Changed between the reading and the signature: nothing was signed, no vote is kept
        db.session.rollback()
        return refused_as_not_read(outcome, e.certificate, 'approval', request_id, f'Approval #{request_id}',
                                   'approval_issue_failed', username)


def _approve_locked(request_id, comment, user, user_id, username, outcome, as_read):
    approval = lock_pending(ApprovalRequest, request_id)
    if approval is None:
        return error_response('Approval request not found', 404)

    if approval.status != 'pending':
        return error_response(f"Request is already {approval.status}", 400)

    # Auto-expire if past expiry
    if _approval_is_expired(approval):
        approval.status = 'expired'
        approval.resolved_at = utc_now()
        safe_commit(logger, "Failed to expire request")
        return error_response("Request has expired", 410)

    # Group-membership gate: enforce policy.approval_group_id
    refusal = _voter_refusal(user, approval)
    if refusal:
        return error_response(*refusal)

    # Prevent self-approval
    if user_id and approval.requester_id == user_id:
        return error_response("Cannot approve your own request", 403)

    # Idempotency: same user must not vote twice (covers double-click,
    # multiple tabs, replay). Anonymous/system votes (user_id is None)
    # bypass this check — these only happen for backfill/automation.
    if _has_voted(approval, user_id, outcome.digest):
        return error_response('You have already voted on this request', 409)

    if approval.unreadable():
        return error_response('What this request asks for cannot be read, so it cannot be approved: '
                              'reject it, and have it made again', 409)

    if approval.requester is not None and not approval.requester.active:
        return error_response('The account that made this request is disabled: the request waits until the '
                              'account is enabled, or can be rejected', 409)

    gone = _approval_target_gone(approval)
    if gone:
        # Nothing will ever satisfy the request (its target or CA is gone):
        # closed by this vote rather than left pending until it expires
        return _close_request_target_gone(approval, gone, user_id, username)

    asked = approval_terms.stored(approval)
    if outcome.digest and (as_read if as_read is not None else (asked or outcome.terms)['digest']) != outcome.digest:
        db.session.rollback()
        return terms_changed(approval_terms.changes(asked, outcome.terms))

    approval.add_approval(
        user_id=user_id,
        username=username,
        action='approve',
        comment=comment,
        terms=outcome.digest,
    )
    if approval.status == 'approved':
        approval_terms.keep(approval, outcome.terms)

    # Issue the certificate inside the SAME transaction so the row
    # lock is held until certificate_id is set. A concurrent approver
    # blocked on the lock will re-read status='approved' and bail.
    issued_cert = None
    issue_error = None
    if approval.status == 'approved' and approval.request_data and approval.certificate_id is None:
        try:
            with approval_terms.signing_only(outcome):
                issued_cert = _issue_approved_certificate(approval)
            if issued_cert:
                logger.info(f"Certificate issued for approval #{approval.id}")
        except Exception as e:
            logger.error(f"Failed to issue certificate for approval #{approval.id}: {e}",
                         exc_info=True)
            issue_error = issue_error_text(e)
            db.session.rollback()
            # The rollback discarded the vote along with the failed
            # issuance, and that is the point: the request stays pending so
            # the approver can approve again once the cause (CA offline, HSM
            # unreachable, policy rule) is dealt with. Re-recording the vote
            # used to flip the request to `approved` with no certificate and
            # no way to ever issue it.
            approval = lock_pending(ApprovalRequest, request_id)
            if approval is None:
                return error_response('Approval request not found', 404)
            if approval.status != 'pending':
                # Closed by someone else while the issuance was attempted
                AuditService.log_action(
                    action='approval_issue_failed',
                    resource_type='approval',
                    resource_id=str(request_id),
                    resource_name=f'Approval #{request_id}',
                    details=f'Approval vote by {username} not kept: request already {approval.status}',
                    success=False,
                )
                return error_response(f"Request is already {approval.status}", 400)
            if isinstance(e, ValueError) and 'no longer exists' in str(e):
                # The target went away during the vote: closed now rather
                # than left pending until it expires
                return _close_request_target_gone(approval, issue_error, user_id, username)

    ok, _err = safe_commit(logger, "Failed to approve request")
    if not ok:
        return _err
    for entry in (issued_cert or {}).pop('_audit', []):
        AuditService.log_action(**entry)

    AuditService.log_action(
        action='approval_issue_failed' if issue_error else 'approval_approved',
        resource_type='approval',
        resource_id=str(request_id),
        resource_name=f'Approval #{request_id}',
        details=(f'Approval vote by {username} not kept: {issue_error}' if issue_error
                 else f'Approved by {username} (status: {approval.status})'),
        success=not issue_error,
    )

    # Snapshot before emitting: bus subscribers may commit and expire the
    # ORM instance, so re-reading approval afterwards could raise.
    result = approval.to_dict()
    if approval.status == 'approved' and not issue_error:
        from services.webhook_service import emit_csr_approved
        emit_csr_approved(result)

    if issued_cert is not None:
        result['certificate'] = issued_cert
        result['certificate_issued'] = True
        if issued_cert.get('already_issued'):
            # Closed on a certificate that already existed (signed or
            # renewed directly meanwhile)
            result['already_issued'] = True
    elif issue_error is not None:
        result['certificate_issued'] = False
        result['issue_error'] = issue_error

    return success_response(
        data=result, message="Approval recorded",
        meta=notices_mod.meta_with_notices((issued_cert or {}).get('notices')))


@bp.route('/api/v2/approvals/<int:request_id>/reject', methods=['POST'])
@require_auth(['write:approvals'])
@busy_answers_503
def reject_request(request_id):
    """Reject a request (race-safe, single vote per user)"""
    data = request.get_json() or {}
    user = g.current_user if hasattr(g, 'current_user') else None
    user_id = getattr(user, 'id', None)
    username = getattr(user, 'username', None) or 'system'

    if not data.get('comment'):
        return error_response("Rejection reason is required", 400)

    db.session.expire_all()
    # A rejection issues nothing: only whether the approval its author gave still counts is read
    voted = _has_voted(db.session.get(ApprovalRequest, request_id), user_id)
    outcome = _outcome_of(request_id) if voted else approval_terms.Outcome()
    db.session.expire_all()
    approval = lock_pending(ApprovalRequest, request_id)
    if approval is None:
        return error_response('Approval request not found', 404)

    if approval.status != 'pending':
        return error_response(f"Request is already {approval.status}", 400)

    if _approval_is_expired(approval):
        approval.status = 'expired'
        approval.resolved_at = utc_now()
        safe_commit(logger, "Failed to expire request")
        return error_response("Request has expired", 410)

    refusal = _voter_refusal(user, approval)
    if refusal:
        return error_response(*refusal)

    if _has_voted(approval, user_id, outcome.digest):
        return error_response('You have already voted on this request', 409)

    approval.add_approval(
        user_id=user_id,
        username=username,
        action='reject',
        comment=data.get('comment'),
        terms=outcome.digest,
    )

    ok, _err = safe_commit(logger, "Failed to reject request")
    if not ok:
        return _err

    result = approval.to_dict()
    if approval.status == 'rejected':
        from services.webhook_service import emit_csr_rejected
        emit_csr_rejected(result, reason=data.get('comment'), actor=username)

    return success_response(data=result, message="Request rejected")


@bp.route('/api/v2/approvals/stats', methods=['GET'])
@require_auth(['read:approvals'])
def approval_stats():
    """Get approval statistics"""
    from services.approval_gate import expire_stale_requests
    expire_stale_requests()
    counts = dict(db.session.query(ApprovalRequest.status, db.func.count(ApprovalRequest.id))
                  .group_by(ApprovalRequest.status).all())
    stats = {status: counts.get(status, 0)
             for status in ('pending', 'approved', 'rejected', 'expired', 'cancelled')}
    # The "all" list shows every request, whatever its status
    stats['total'] = sum(counts.values())
    return success_response(data=stats)

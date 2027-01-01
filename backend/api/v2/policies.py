"""
Certificate Policy API - UCM
Manages certificate policies and approval workflows.
"""
from flask import Blueprint, request, g
from auth import ca_scope
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from utils import issuance_defaults, key_algorithms, notices as notices_mod
from models import db, CA, Certificate, User
from models.policy import CertificatePolicy, ApprovalRequest, OPERATIONS, RELATED_REFUSED, legacy_operations
from models.certificate_template import CertificateTemplate
from datetime import datetime, timedelta
import json
import logging
import base64
import uuid
import fips_mode
from utils.datetime_utils import cert_not_before, utc_isoformat, utc_now
from utils.json_body import optional_json_text
from utils.leaf_key_usage import (key_usage_for_key, key_usage_notice, requested_key_usage,
                                  template_key_usage_flags)
from utils.request_fields import BOOL, CHECKED, OBJECT, Body, nullable, number, text, whole_number
from utils.revocation_reasons import normalize_revocation_reason, revocable
from utils.serial_format import names_certificate
from services.approval_gate import audit_entry, earlier_asked, record_cancellations, revocation_answered
from services.audit.changes import changes, content, policy_state
from services.audit.on_behalf import carrying_out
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


from services import approval_terms
from services.ca import ca_approval
from services.cert import same_key, versions
from services.code_signing import journal
from utils import signature_watch
from utils.pending_decision import lock_pending
from utils.signing_ca import chain_refusal
from utils.validity import (SECONDS_PER_DAY as _DAY, coerce_validity_seconds, seconds_before_no_expiry,
                            seconds_rule, stored_validity, validity_seconds_in_range)


def _stored_request_seconds(data, template=None):
    """The duration in seconds an approval request stored (#477): its ``validity_seconds``,
    else its days, else the template's, else 365 days; a value out of bounds counts as absent."""
    seconds = coerce_validity_seconds(data.get('validity_seconds'))
    if seconds is not None and validity_seconds_in_range(seconds):
        return seconds
    try:
        days = int(data.get('validity_days') or 0)
    except (TypeError, ValueError):
        days = 0
    if days > 0:
        return days * _DAY
    return (stored_validity(template) if template is not None else None) or 365 * _DAY


from utils.x509_aki import authority_key_identifier_from_issuer
from utils.signing_hash import rsa_padding_for


def _user_can_act_on_approval(user, approval, member_of=None):
    """RBAC + group-membership check for approve/reject.

    If the request's policy pins an approval_group_id, the acting user MUST
    be a member of that group (admins keep their override). Without this
    check, any user with write:approvals can vote on any request, defeating
    the whole point of approval_group_id. ``member_of``, when given, is a
    callable telling whether the user belongs to a group id (a list reads it once).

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
        if member_of is not None:
            is_member = member_of(policy.approval_group_id)
        else:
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


def _expire_request(approval, notify=True):
    """Close a request found past its deadline; its protocol (if any) follows
    (a read route passes *notify* False: no Intune call from a GET). One decided since it was
    read keeps its decision."""
    if (lock_pending(ApprovalRequest, approval.id) or approval).status != 'pending':
        db.session.commit()
        return
    from services.approval_gate import close_unvoted
    close_unvoted(approval, 'expired')
    ok, _err = safe_commit(logger, "Failed to expire request")
    if ok:
        record_cancellations()
        from services.protocol_approval import propagate_closed
        propagate_closed([approval], notify=notify)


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


def _close_duplicate_requests(approval, key, target_id, naming=None):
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
        reason=f'Approved with request #{approval.id}', commit=False, naming=naming)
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
    """The signing CA a stored request names (by refid when recorded), None when gone."""
    from services.approval_gate import stored_ca
    return stored_ca(data)


def _approval_target_gone(approval):
    """The reason nothing can satisfy a stored-request approval any more
    (its request row, certificate or signing CA is gone, or the certificate
    to revoke was replaced since the request), else None."""
    from services.policy_service import PolicyEvaluationService
    from services import protocol_approval
    if protocol_approval.is_protocol_request(approval):
        return protocol_approval.target_gone(approval)
    if approval.request_type not in ('certificate', 'csr', 'renewal', 'revocation', 'ca_revocation',
                                     'cross_revocation', *ca_approval.REQUEST_TYPES):
        return None
    data = PolicyEvaluationService.get_request_data(approval) or {}
    if approval.request_type in ca_approval.REQUEST_TYPES:
        return ca_approval.target_gone(approval.request_type, data)
    if approval.request_type == 'certificate':
        names_ca = data.get('ca_id') is not None or data.get('ca_refid')
        return 'The signing CA no longer exists' if names_ca and _ca_for_request(data) is None else None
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
        # The other certificates of its key are named by fingerprint, whatever it holds now
        if data.get('others_only') is not True and ca_certificate_serial(ca) != data.get('serial_number'):
            return 'The CA certificate changed since the request; request its revocation again'
        return None
    cert = _row(Certificate, data.get('certificate_id'))
    if cert is None or not cert.crt:
        return ('The certificate to revoke no longer exists' if approval.request_type == 'revocation'
                else 'The certificate to renew no longer exists')
    if approval.request_type == 'revocation' and _certificate_to_revoke(approval, data, cert) is None:
        return RENEWED_SINCE
    return None


RENEWED_SINCE = 'The certificate was renewed since the request; request its revocation again'


def _certificate_to_revoke(approval, data, cert):
    """The certificate a revocation request names: *cert*, or the earlier one it holds since a renewal; None
    when neither carries the serial, or when the compromised key went on to the renewed certificate."""
    if names_certificate(data.get('serial_number'), cert, approval.created_at):
        return cert
    named = versions.holding(cert.id, data.get('serial_number'))
    if named is None or (normalize_revocation_reason(data.get('reason') or '') == 'keyCompromise'
                         and versions.same_key(named, cert)):
        return None
    return named


# Carried out in the requester's name: refused once the requester no longer holds
# write:certificates on the request's CA, a scope taken back meanwhile (Q8, #464)
_DONE_FOR_REQUESTER = ('certificate', 'csr', 'renewal', 'revocation')
REQUESTER_OUT_OF_SCOPE = 'The requester no longer holds write:certificates on this CA'
REQUESTER_MANAGES_NO_CA = 'The requester no longer holds write:cas'


def _requester_out_of_scope(approval):
    """REQUESTER_OUT_OF_SCOPE when the requester lost the right to the operation on its CA, else None."""
    if approval.request_type not in (*_DONE_FOR_REQUESTER, *ca_approval.REQUEST_TYPES) or approval.requester is None:
        return None
    from services.policy_service import PolicyEvaluationService
    data = PolicyEvaluationService.get_request_data(approval) or {}
    makes_a_ca = approval.request_type in ca_approval.REQUEST_TYPES
    if makes_a_ca or (approval.request_type == 'csr' and data.get('cert_type') == 'intermediate_ca'):
        from auth.permissions import get_access
        from auth.unified import has_permission
        if not has_permission('write:cas', get_access(approval.requester).global_perms):
            return REQUESTER_MANAGES_NO_CA
        if makes_a_ca:
            return None
    if data.get('auth_certificate_id'):
        return None  # asked from the user certificates page, under write:user_certificates
    from auth.permissions import get_access
    from auth.unified import has_permission
    access = get_access(approval.requester)
    if has_permission('write:certificates', access.global_perms):
        return None
    if approval.ca_id is not None and approval.ca_id in access.scoped.get('write:certificates', ()):
        return None
    return REQUESTER_OUT_OF_SCOPE


def _requested_template(data):
    """The template a stored request names, by the id its policies are found by; raises when it is not usable."""
    from services.template_service import requested_template
    named = data.get('template_id')
    template, refused = requested_template(data)
    if refused:
        raise ValueError(refused if template is not None else f'Template {named} not found')
    return template


class UnissuableRequest(ValueError):
    """The stored request itself is invalid: the vote that completes the approvals closes it as rejected."""


def _close_request_target_gone(approval, reason, user_id, username):
    """Close a request nothing can satisfy any more as rejected by the
    approver who found out, with the reason; webhooks are told as for a
    rejection. Whatever the number of approvals required, the first vote
    that finds the target gone closes the request."""
    from services.protocol_approval import close_request
    result = close_request(approval, reason, user_id=user_id, username=username)
    if result is None:
        return error_response("Failed to close approval request", 500)
    result['certificate_issued'] = False
    result['request_closed'] = True
    result['issue_error'] = reason
    return success_response(data=_without_hidden_ca(result), message="Request closed")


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
    _requested_template(data)
    duplicate_ids = _close_duplicate_requests(approval, 'csr_id', cert.id)
    sign_notices = []
    from cryptography.x509 import load_pem_x509_certificate
    from utils import no_expiry as no_expiry_mod
    no_expiry = data.get('no_expiry') is True  # checked before it was queued (#497), again here
    if no_expiry:
        # A sub-CA is refused as one: BR 6.3.2 covers subscriber certificates only
        what = 'parent CA' if data.get('cert_type') == 'intermediate_ca' else 'issuing CA'
        refusal = no_expiry_mod.issuer_refusal(
            load_pem_x509_certificate(base64.b64decode(ca.crt)).not_valid_after_utc, ca, what)
        if refusal:
            raise ValueError(refusal)
    from services.cabf.context import requested_validity
    with requested_validity(data.get('validity_explicit') is True):
        signed = CertificateService.sign_csr(
            cert_id=cert.id, caref=ca.refid,
            validity_days=int(data.get('validity_days') or 365),
            validity_seconds=_stored_request_seconds(data) if data.get('validity_seconds') else None,
            not_after=no_expiry_mod.NO_EXPIRY_NOT_AFTER if no_expiry else None,
            no_expiry=no_expiry,
            cert_type=data.get('cert_type') or 'server_cert',
            extra_ekus=data.get('extra_ekus'),
            allow_sensitive_ekus=True,
            username=approval.requester_name() or 'system',
            extra_san=general_names_from_buckets(data['extra_san']) if data.get('extra_san') else None,
            policy_template_id=data.get('template_id'),
            notices=sign_notices,
            custom_extensions=data.get('custom_extensions'),
            override_unique_subject=data.get('override_unique_subject') is True,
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
    """``(certificate, scope, options)`` the renewal of *data* is performed with, inside *scope*();
    the certificate None once renewed meanwhile."""
    from services.cabf.context import requested_validity
    cert = _row(Certificate, data.get('certificate_id'))
    if cert is None or not cert.crt:
        raise ValueError('The certificate to renew no longer exists')
    # A renewal the scheduler queued is performed as the scheduler would
    # have: the held key pair re-signed, recorded as an automatic renewal
    scheduled = data.get('trigger') == 'auto'
    # A duration the requester typed is refused beyond the CA/Browser Forum maximum, as the renew route does
    typed = not scheduled and (data.get('validity_days') is not None or data.get('validity_seconds') is not None)
    options = {'rekey': not scheduled, 'trigger': 'auto' if scheduled else 'manual',
               'validity_days': data.get('validity_days'), 'validity_seconds': data.get('validity_seconds'),
               # A request older than the choice revokes nothing: no setting changes what was read
               'old_certificate': versions.parse_choice(data) or versions.Choice(versions.KEEP)}
    renewed = cert.renewed_at and approval.created_at and cert.renewed_at > approval.created_at
    return None if renewed else cert, lambda: requested_validity(typed), options


def _issue_approved_renewal(approval, data):
    """Renew the certificate an approved 'renewal' request names, exactly as
    the renew route would have."""
    from services.cert.renewal import renew_certificate_in_place
    from utils.datetime_utils import utc_isoformat
    renewable, scope, options = approved_renewal(approval, data)
    cert = renewable or _row(Certificate, data.get('certificate_id'))
    if renewable is None:
        # Renewed meanwhile: the approval is closed on the renewed certificate
        _link_approval(approval, cert.id)
        return {'id': cert.id, 'cn': data.get('cn'), 'serial_number': cert.serial_number,
                'valid_from': utc_isoformat(cert.valid_from), 'valid_to': utc_isoformat(cert.valid_to),
                'already_issued': True}
    duplicate_ids = _close_duplicate_requests(approval, 'certificate_id', cert.id)
    with scope():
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


def _issue_approved_protocol_request(approval, data):
    """Issue an approved protocol request through its protocol's own path
    (same source, extensions and protocol state as a direct issuance); a
    deferred one (server-generated key) is issued at the client's next request."""
    from services import protocol_approval
    outcome = protocol_approval.issue_approved(approval, data)
    # EST and WSTEP link in the commit that stores the certificate
    if outcome.get('id') is not None and approval.certificate_id != outcome['id']:
        _link_approval(approval, outcome['id'])
    logger.info(f"{approval.request_type} request issued via approval #{approval.id}")
    return outcome


def _requester_name(approval, data):
    """Who asked: the requester, the scheduler for its own requests."""
    if approval.requester_name():
        return approval.requester_name()
    from services.approval_names import shown_fields  # the issue form's body names nobody
    return shown_fields(approval.request_type, data).get('requested_by') or 'system'


def _approved_revocation_params(data):
    """``(reason, invalidity_at)`` stored with a revocation request, checked again."""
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
    reason, invalidity_at = _approved_revocation_params(data)
    cert = _certificate_to_revoke(approval, data, cert)
    if cert is None:
        raise ValueError(RENEWED_SINCE)
    # The earlier certificates the request named, and no other: the approvers read these
    earlier = {row.id: (row.version_of_id if related else None) or cert.id
               for row, related in earlier_asked(data) if revocable(row, reason)}
    # On hold, a definitive reason makes the hold final (RFC 5280 §5.2.4)
    already = not revocable(cert, reason)
    if already and not earlier:
        # Revoked meanwhile: the approval is closed on the revoked certificate
        _link_approval(approval, cert.id)
        return {'id': cert.id, 'cn': data.get('cn'), 'serial_number': cert.serial_number,
                'revoked': True, 'already_revoked': True}
    duplicate_ids = _close_duplicate_requests(approval, 'certificate_id', data.get('certificate_id'),
                                              naming=revocation_answered(cert, lambda row: row.id in earlier))
    related_acme, previous_outcome, username = [], [], _requester_name(approval, data)
    cert_id = cert.id
    if not already:
        CertificateService.revoke_certificate(
            cert_id=cert_id, reason=reason, username=username,
            invalidity_at=invalidity_at, related_acme=related_acme, revoke_previous=False)
    else:  # the vote is kept first: one of the earlier that fails is planned again, the request stays decided
        _link_duplicates(duplicate_ids, cert_id)
        _link_approval(approval, cert_id)
    for row_id, with_id in earlier.items():  # each with the member of the pair it was replaced on
        CertificateService.revoke_earlier(with_id, [_row(Certificate, row_id)], reason, username, invalidity_at,
                                          previous_outcome)
    previous = {**versions.outcome_fields(previous_outcome), 'same_key_certificates': same_key.still_valid([cert_id]) or None,
                'code_signatures': journal.reach([cert_id, *(vid for vid, _serial, done in previous_outcome if done)])}
    cert = _row(Certificate, cert_id)
    if already:
        return {'id': cert_id, 'cn': data.get('cn'), 'serial_number': cert.serial_number, 'revoked': True,
                'already_revoked': True, **previous}
    serial, msca = cert.serial_number, cert.source == 'msca'
    msca_local_only, acme_local_only, enrolment = False, False, None
    acme_pending, acme_message, related_local_only, related_pending = False, None, None, False
    if msca:
        from services.msca.propagation import propagate_revocation, PROPAGATED
        msca_local_only = propagate_revocation(cert, reason)[0] != PROPAGATED
    else:
        from services.acme.upstream_revocation import (
            NOT_ACME, OWED, REVOKED, REVOKED_MESSAGE, local_only_message, propagate_acme_revocation,
            related_untold, with_related_answer)
        acme_outcome, acme_detail = propagate_acme_revocation(cert, reason)
        acme_local_only = acme_outcome not in (NOT_ACME, REVOKED)
        # The single route's warning, owed or local only, for the approver to read
        acme_pending, acme_message = acme_outcome == OWED, local_only_message(acme_outcome, acme_detail)
        if related_untold(related_acme):
            # The other member of the pair, which the CA was not told of: named apart
            related_local_only = related_untold(related_acme)[0][0]
            related_pending = any(e[1] == OWED for e in related_untold(related_acme))
            acme_message = with_related_answer(
                {'message': acme_message or REVOKED_MESSAGE}, related_acme)['message']
    if data.get('auth_certificate_id'):
        # Revoked from the user certificates page: the enrolment is disabled too
        from models import AuthCertificate
        auth_cert = db.session.get(AuthCertificate, data['auth_certificate_id'])
        # Only the enrolment of the certificate revoked: a number can name another one
        from services.mtls_enrollment import certificate_row_for
        if auth_cert is not None and getattr(certificate_row_for(auth_cert), 'id', None) == cert_id:
            auth_cert.enabled = False
            enrolment = (auth_cert.id, auth_cert.name or data.get('cn'))
    _link_duplicates(duplicate_ids, cert_id)
    _link_approval(approval, cert_id)
    logger.info(f"Certificate {cert_id} revoked via approval #{approval.id}")
    result = {'id': cert_id, 'cn': data.get('cn'), 'serial_number': serial,
              'revoked': True, 'reason': reason, 'msca_local_only': msca_local_only,
              'acme_local_only': acme_local_only, 'related_acme_local_only': related_local_only,
              'acme_upstream_pending': acme_pending, 'related_acme_upstream_pending': related_pending,
              'acme_message': acme_message, **previous,
              'revocation_publication': _publication_data('publication_of_certificate', _row(Certificate, cert_id))}
    if enrolment:
        # The direct route's entry, recorded by approve_request after its commit
        result['_audit'] = [dict(
            action='user_certificate_revoked', resource_type='user_certificate',
            resource_id=enrolment[0], resource_name=enrolment[1],
            details=f'Revoked user certificate: {enrolment[1]} (reason: {reason}, '
                    f'approval #{approval.id})',
            success=True)]
    return result


def _publication_data(kind, holder):
    """Where an approved revocation stands for clients, as the direct route answers it."""
    from services import revocation_publication
    return None if holder is None else revocation_publication.as_data(getattr(revocation_publication, kind)(holder))


def _revoke_approved_ca(approval, data):
    """Revoke the intermediate CA an approved 'ca_revocation' request names, and the other certificates of
    its key asked with it; those no longer held are left out."""
    from services.approval_gate import nothing_left_to_revoke
    from services.ca import key_certificates
    from services.ca_service import CAService
    from api.v2.cas.crud import announce_ca_revoked
    # The CA row is read afresh and locked (PostgreSQL): two approvals of
    # the same revocation meet here, and the second finds it revoked
    ca_ref = data.get('target_ca_id')
    ca = (db.session.get(CA, int(ca_ref), populate_existing=True, with_for_update=True)
          if ca_ref is not None and str(ca_ref).isdecimal() else None)
    if ca is None:
        raise ValueError('The CA to revoke no longer exists')
    if ca.revoked and data.get('reason_only'):
        reason, _ = _approved_revocation_params(data)
        ca = CAService.give_revocation_reason(ca.id, reason, username=_requester_name(approval, data))
        return {'id': None, 'ca_id': ca.id, 'cn': data.get('cn'), 'revoked': True, 'reason': reason}
    reason, invalidity_at = _approved_revocation_params(data)
    certificates = data.get('certificates')
    username = _requester_name(approval, data)
    others_only = data.get('others_only') is True
    if others_only or ca.is_revoked:
        # Revoked meanwhile: what the request asked beside it is still revoked
        if certificates is None:
            certificates = [entry.get('fingerprint_sha256') for entry in data.get('other_certificates') or []]
        chosen, left = key_certificates.choose(ca, reason, certificates, tolerant=True)
        if not chosen and not key_certificates.missing_reasons(ca, reason, certificates):
            return {'id': None, 'ca_id': ca.id, 'cn': data.get('cn'),
                    'revoked': True, 'already_revoked': True}
        _close_duplicate_requests(approval, 'target_ca_id', ca.id,
                                  naming=nothing_left_to_revoke(left, ca_revoked=ca.is_revoked))
        ca, warnings = CAService.revoke_key_certificates(ca.id, certificates, reason, username, invalidity_at,
                                                         tolerant=True)
        logger.info(f"Certificates of the key of CA {ca.id} revoked via approval #{approval.id}")
        return {'id': None, 'ca_id': ca.id, 'cn': data.get('cn'), 'revoked': True, 'reason': reason,
                'warnings': warnings, 'key_certificates': ca.key_certificates}
    _chosen, left = key_certificates.choose(ca, reason, certificates, tolerant=True)
    _close_duplicate_requests(approval, 'target_ca_id', ca.id, naming=nothing_left_to_revoke(left))
    ca, warnings = CAService.revoke_ca(ca.id, reason=reason, username=username,
                                       invalidity_at=invalidity_at, certificates=certificates, tolerant=True)
    ca_id, outcome = ca.id, ca.key_certificates
    announce_ca_revoked(ca, username, reason)
    logger.info(f"CA {ca_id} revoked via approval #{approval.id}")
    return {'id': None, 'ca_id': ca_id, 'cn': data.get('cn'), 'revoked': True,
            'reason': reason, 'warnings': warnings, 'key_certificates': outcome,
            'revocation_publication': _publication_data('publication_of_ca', ca)}


def _revoke_approved_cross_certificate(approval, data):
    """Revoke the cross-certificate an approved 'cross_revocation' request names."""
    from models.ca_cross_certificate import CACrossCertificate
    from services.ca import cross_certs
    row = _row(CACrossCertificate, data.get('cross_certificate_id'))
    if row is None:
        raise ValueError('The cross-certificate to revoke no longer exists')
    if row.revoked and data.get('reason_only'):
        reason, _ = _approved_revocation_params(data)
        username = _requester_name(approval, data)
        try:
            warnings = cross_certs.give_reason(row, reason, username)
        except cross_certs.CrossCertError as e:
            raise ValueError(e.message) from e
        cross_certs.announce(row.ca, 'revocation_reason_set', row, username, {'reason': reason})
        return {'id': None, 'ca_id': row.ca_id, 'cn': data.get('cn'), 'revoked': True, 'reason': reason,
                'warnings': warnings}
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
            'reason': reason, 'warnings': warnings,
            'revocation_publication': _publication_data('publication_of_cross_certificate', row)}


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
    if approval.request_type in ca_approval.REQUEST_TYPES:
        return ca_approval.issue_approved(approval.request_type, data, _requester_name(approval, data))
    if approval.request_type == 'ca_revocation':
        return _revoke_approved_ca(approval, data)
    if approval.request_type == 'cross_revocation':
        return _revoke_approved_cross_certificate(approval, data)
    from services import protocol_approval
    if protocol_approval.is_protocol_request(approval):
        return _issue_approved_protocol_request(approval, data)

    # As the issue form reads them: a field left null, or an empty text kept by 3.12, names nothing
    from utils.san_parse import SAN_FIELDS, coerce_san_list
    for field in SAN_FIELDS:
        data[field] = coerce_san_list(data.get(field))

    # Resolve the template the request was made against (issue #226 semantics:
    # templates govern issuance — KU/EKU, digest, and the defaults for key
    # type / validity). Without this, approved requests silently degraded to
    # the legacy hardcoded profile and produced certs that were NOT what the
    # template promised.
    template = _requested_template(data)
    if template is not None:
        from services.template_service import bucket_san_refusal
        san_refusal = bucket_san_refusal(template, data)
        if san_refusal:
            from services.policy_service import PolicyViolation
            raise PolicyViolation(san_refusal)

    # Re-clamp validity at issuance time:
    #   0) template default when the request didn't pick one (digest behaves
    #      the same way — the template's digest is imposed at signing)
    #      In seconds (#477): the exact duration stored with the request, else its days
    requested_validity = _stored_request_seconds(data, template)
    no_expiry = data.get('no_expiry') is True  # checked by the issue route before it was queued (#497)
    # One reading of the clock: a second between two would read as a policy cap
    longest = seconds_before_no_expiry() - 1
    if no_expiry:
        requested_validity = longest
    effective_max = longest
    try:
        if approval.policy and approval.policy.is_active:
            policy_rules = approval.policy.get_rules() or {}
            for key, unit in (('max_validity_days', _DAY), ('max_validity_seconds', 1)):
                policy_max = policy_rules.get(key)
                if isinstance(policy_max, int) and not isinstance(policy_max, bool) and policy_max > 0:
                    effective_max = min(effective_max, policy_max * unit)
    except Exception as e:
        logger.warning(f"Could not re-evaluate policy at issuance for approval {approval.id}: {e}")
    validity_seconds = min(requested_validity, effective_max)
    
    ca = _ca_for_request(data)
    if not ca:
        raise ValueError(f"CA {data.get('ca_id')} not found")
    # The policies and key defaults below read the CA the request was made for
    data['ca_id'] = ca.id
    if not ca.has_private_key:
        raise ValueError("CA private key not available")
    if not ca.crt:
        raise ValueError("CA is awaiting its certificate")
    if ca.offline:
        raise ValueError("CA is offline; restore it before issuing")
    refusal = chain_refusal(ca, "CA is revoked and can no longer issue certificates")
    if refusal:
        raise ValueError(refusal)

    # Load CA cert and key
    ca_cert_pem = base64.b64decode(ca.crt)
    ca_cert = x509.load_pem_x509_certificate(ca_cert_pem, default_backend())
    from utils.ca_signing_window import check_issuer_window
    check_issuer_window(ca_cert)
    if no_expiry:
        from utils.no_expiry import issuer_refusal
        refusal = issuer_refusal(ca_cert.not_valid_after_utc, ca)
        if refusal:
            raise ValueError(refusal)
    from services.hsm.ca_key_loader import get_ca_signing_key
    ca_key = get_ca_signing_key(ca)
    
    # Generate key pair. The stored request is the raw payload (the approval is
    # created before cert_create fills key params), so this path has to run the
    # same template fill and key parse the direct route does. Without it an EC
    # template with a blank key_size silently fell back to SECP256R1 via the old
    # curve_map default (#226, #318).
    from utils.key_type import parse_issue_key_type, fill_key_params_from_template

    key_type = data.get('key_type') or data.get('keyType')
    key_size = data.get('key_size') or data.get('keySize')
    if template:
        key_type, key_size = fill_key_params_from_template(
            key_type, key_size, template.key_type)
    from utils.issuance_defaults import complete_issue_key
    key_type, key_size = complete_issue_key(
        key_type, key_size, ca.id, template.id if template else None, curve=data.get('curve'))

    normalized_key = parse_issue_key_type(key_type, key_size, curve=data.get('curve'))

    # Policy Rules (#335), re-checked at issuance time against every policy in
    # scope (the approving policy included): key type, DNS SAN cap, validity cap.
    from services.policy_service import PolicyViolation
    from utils.san_parse import auto_san_buckets_from_cn as _implicit_sans, gives_sans
    _requested_dns = list(data.get('san_dns') or [])
    from services.template_service import allowed_implicit_buckets
    _implicit_dns = allowed_implicit_buckets(template, _implicit_sans(
        data.get('cn') or '', data.get('cert_type', 'server'),
        subject_email=data.get('email'), sans_given=gives_sans(data),
    )).get('san_dns') or []
    _policies = PolicyEvaluationService.applicable_policies(
        data['ca_id'], data.get('template_id'), data.get('cn'), _requested_dns)
    _rule_context = {'operation': 'issuance', 'subject': data.get('cn'), 'ca_id': data['ca_id'],
                     'requester': _requester_name(approval, data)}
    _advisories = []
    _violations, validity_seconds, _capped_by = PolicyEvaluationService.enforce_rules(
        _policies, key_type=normalized_key,
        dns_name_count=len(set(_requested_dns) | set(_implicit_dns)),
        validity_seconds=validity_seconds, context=_rule_context, notices=_advisories,
    )
    from utils.issuance_defaults import digest_replaced_notice, template_digest
    _preferred_digest = template_digest(template, ca_key)
    _sign_hash, _digest_violations = PolicyEvaluationService.checked_signing_hash(
        _policies, ca_key, _preferred_digest, explicit=False,
        context=_rule_context, notices=_advisories)
    _violations += _digest_violations
    if _violations:
        raise PolicyViolation('; '.join(_violations))
    # Reported to the approver like the issue form reports it to the requester
    _notices = []
    _capper = _capped_by or (approval.policy.name if approval.policy and effective_max < requested_validity else None)
    if no_expiry and _capper:
        from utils.no_expiry import policy_refusal
        raise PolicyViolation(policy_refusal(_capper))
    if _capper and validity_seconds < requested_validity:
        _notices.append(notices_mod.duration_shortened(
            requested_validity, validity_seconds,
            notices_mod.policy_duration_reason(_capper, validity_seconds)))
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
    # Queued before the IA5 check: no vote can ever issue it
    from utils.request_names import subject_encoding_error
    subject_err = subject_encoding_error(subject)
    if subject_err:
        raise UnissuableRequest(f'The stored request cannot be issued: {subject_err}')
    # A URI SAN queued before the ASCII check: refused here, not by UniformResourceIdentifier
    from utils.san_parse import validate_uri_san
    for uri in data.get('san_uri', []) or []:
        uri_err = validate_uri_san(uri)
        if uri_err:
            raise UnissuableRequest(f'The stored request cannot be issued: {uri_err}')
    now = utc_now()
    from utils.validity import NO_EXPIRY_NOT_AFTER
    from utils.validity import end_after  # stored, checked when queued: refused if it now reaches 9999
    not_after = NO_EXPIRY_NOT_AFTER if no_expiry else end_after(now, validity_seconds)

    # CA-chain sanity: validity must not extend past the CA's own certificate
    ca_not_after = ca_cert.not_valid_after_utc.replace(tzinfo=None)
    if not_after > ca_not_after:
        raise ValueError(
            f"validity_days exceeds CA expiration ({ca_not_after.isoformat()})")
    
    builder = x509.CertificateBuilder()
    builder = builder.subject_name(subject)
    builder = builder.issuer_name(ca_cert.subject)
    builder = builder.public_key(new_key.public_key())
    builder = builder.serial_number(x509.random_serial_number())
    builder = builder.not_valid_before(cert_not_before(now))  # one clock: the span is exact
    builder = builder.not_valid_after(not_after)
    
    builder = builder.add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    
    # Key Usage / Extended Key Usage.
    # A template's extensions_template overrides the cert_type profile for KU/EKU
    # (#226); a requested key_usage overrides both (#474).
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

    # The same profiles as the direct issue path, so an approved request
    # yields the certificate the requester asked for (self-review of #347);
    # the requested bits, checked when the request was made, win (#474)
    profile = profile_for(cert_type)
    base_ekus = profile['eku']
    inherited_ku = template_key_usage_flags(profile['ku'], tpl_ext)
    try:
        requested_ku = requested_key_usage(data.get('key_usage'))
    except ValueError as e:
        # Queued before key_usage was checked: no vote can ever issue it
        raise UnissuableRequest(f'The stored request cannot be issued: {e}') from e
    ku_flags = requested_ku or inherited_ku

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

    # Same clamp as the direct issue path: drops the bits the key cannot honour
    # (#327, RFC 3279 §2.3.1), keyAgreement instead for an S/MIME EC key.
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
    from utils.san_parse import auto_san_buckets_from_cn, gives_sans

    implicit = allowed_implicit_buckets(
        template, auto_san_buckets_from_cn(cn, cert_type, subject_email=data.get('email'),
                                           sans_given=gives_sans(data)))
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
    
    # RFC 9608 on the window actually signed (#477); a refused Must-Staple leaves it pending
    from utils.ca_pointer_extensions import apply_short_lived
    builder = apply_short_lived(builder, ca)

    # Sign with the digest resolved against the policies above; the key is one UCM generated (BR 6.1.1.3)
    from services.cabf import ucm_generated_keys
    with ucm_generated_keys(new_key.public_key()):
        new_cert = builder.sign(ca_key, _sign_hash, default_backend(),
                                rsa_padding=rsa_padding_for(ca_key, _sign_hash))
    # Same CT policy as the direct issue form (raises ValueError when
    # ct_required cannot be met: the approval stays pending with the reason)
    from utils.ct_client import apply_ct_policy
    from services.cert.unique_subject import refuse_taken_subject
    if data.get('override_unique_subject') is not True:  # before the CT logs, again under the lock
        refuse_taken_subject(ca, new_cert, source='approval', locked=False,
                             requester=approval.requester_name() or 'system')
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
        template, key_type=normalized_key, validity_seconds=None if no_expiry else validity_seconds,
        digest=template.digest if template else None,
        key_usage=requested_ku, inherited_key_usage=inherited_ku,
        public_key=new_key.public_key(), ekus=base_ekus,
    ) if template else None
    db_cert = Certificate(
        refid=str(uuid.uuid4())[:8],
        descr=data.get('description') or data['cn'],
        caref=ca.refid,
        crt=base64.b64encode(cert_pem.encode()).decode(),
        prv=prv_encoded,
        cert_type=cert_type,
        subject=new_cert.subject.rfc4514_string(),
        issuer=new_cert.issuer.rfc4514_string(),
        serial_number=new_cert.serial_number,
        aki=cert_aki,
        ski=cert_ski,
        valid_from=cert_not_before(now),
        valid_to=not_after,
        # Those signed, the names the CN and the e-mail bring included, as the issue form stores them
        san_dns=json.dumps([s.value for s in san_list if isinstance(s, x509.DNSName)]),
        san_ip=json.dumps([str(s.value) for s in san_list if isinstance(s, x509.IPAddress)]),
        san_email=json.dumps([s.value for s in san_list if isinstance(s, x509.RFC822Name)]),
        san_uri=json.dumps([s.value for s in san_list if isinstance(s, x509.UniformResourceIdentifier)]),
        san_upn=json.dumps(data['san_upn']) if data['san_upn'] else None,
        ocsp_must_staple=bool(data.get('ocsp_must_staple')),
        source='approval',
        template_id=template.id if template else None,
        template_overrides=template_overrides,
        created_by=approval.requester_name() or 'system'
    )
    db.session.add(db_cert)
    # Counted in the same transaction: a lost claim below rolls the count back too
    from utils.ca_serial_counter import next_ca_serial
    next_ca_serial(ca)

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
    from services.cert.unique_subject import audit_override
    overridden = refuse_taken_subject(
        ca, new_cert, own=[db_cert], override=data.get('override_unique_subject') is True,
        source='approval', requester=db_cert.created_by)
    approval.certificate_id = db_cert.id
    ok, _err = safe_commit(logger, "Failed to link approval to certificate")
    if not ok:
        # The caller (approve_request) treats any exception as a failed
        # issuance; returning the Flask error tuple here used to land it in
        # the JSON response as `certificate`
        raise RuntimeError('Failed to link approval to certificate')

    if overridden is not None:
        audit_override(ca, db_cert, overridden, db_cert.created_by)
    AuditService.log_created(db_cert, ca, data['cn'])
    # The event the issue form fires, once the row is committed
    from services.webhook_service import emit_cert_issued
    emit_cert_issued(db_cert.to_dict(), ca_refid=ca.refid, actor=db_cert.created_by)

    logger.info(f"Certificate CN={data['cn']} issued via approval #{approval.id}")
    
    return {
        'id': db_cert.id,
        'cn': data['cn'],
        'serial_number': db_cert.serial_number,
        'valid_from': utc_isoformat(cert_not_before(now)),
        'valid_to': utc_isoformat(not_after),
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
                   if not key_algorithms.fips_approved_key_label(label)]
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
    if not pattern.isascii():
        # Stored as certificates write it, whatever form a request uses
        from utils.request_names import a_labels
        plain = a_labels(pattern.strip())
        if not plain.isascii():
            return f'dns_pattern {pattern!r} is not a domain name'
        rules['san_restrictions'] = {**san, 'dns_pattern': plain}
    return None


def _validated_max_seconds(rules):
    """An error unless ``max_validity_seconds`` (#477), when set, is a whole number of seconds
    within the issuance bounds."""
    value = rules.get('max_validity_seconds')
    if value is None:
        rules.pop('max_validity_seconds', None)
        return None
    seconds = coerce_validity_seconds(value)
    if seconds is None or not validity_seconds_in_range(seconds):
        return f'max_validity_seconds must be an integer ({seconds_rule()})'
    rules['max_validity_seconds'] = seconds
    return None


def _validated_rules(rules, stored=None):
    """``(rules, refusal)``: key-type, digest, scheme and date rules normalised; unknown rules and
    values refused (400), except an unknown rule the policy already *stored*, dropped."""
    from services.policy_service import rules_refusal, strip_dead_rules, without_unknown_rules
    rules = without_unknown_rules(strip_dead_rules(rules), stored)
    refused = rules_refusal(rules)
    if refused:
        return None, error_response(refused[0], 400, details=refused[1])
    # 60.0 is a whole number, stored as the evaluation reads it
    if rules.get('max_validity_days') is not None:
        rules['max_validity_days'] = whole_number(rules['max_validity_days'])
    if (rules.get('san_restrictions') or {}).get('max_dns_names') is not None:
        rules['san_restrictions']['max_dns_names'] = whole_number(rules['san_restrictions']['max_dns_names'])
    error = (_validated_algorithm_rules(rules) or _validated_dns_pattern(rules)
             or _validated_max_seconds(rules))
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
        return None, error_response(error, 400)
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
    from services.policy_service import PolicyEvaluationService, PolicyViolation
    from utils.row_id import row_id
    ca_id, template_id = row_id(request.args.get('ca_id')), row_id(request.args.get('template_id'))
    key_types, digests = PolicyEvaluationService.effective_algorithms(ca_id, template_id)
    data = {'allowed_key_types': key_types, 'allowed_digests': digests,
            **PolicyEvaluationService.effective_signature_rules(ca_id, template_id),
            'ml_dsa': key_algorithms.mldsa_supported()}  # whether this build can use ML-DSA keys
    if fips_mode.enabled():
        data['fips'] = True  # the FIPS system policy is part of the result
        # What the loaded module approves, so forms offer EdDSA and ML-DSA only where it does
        data['fips_key_types'] = list(key_algorithms.fips_approved_labels())
    # The key issued when neither the request nor the template names one
    data['baseline_key_type'] = issuance_defaults.BASELINE_ISSUE_KEY
    try:
        data['default_key_type'] = issuance_defaults.default_issue_key_type(ca_id, template_id=template_id)
    except PolicyViolation as exc:
        data['default_key_type'] = None
        data['default_key_error'] = str(exc)
    return success_response(data=data)

# The approval, scope and rule fields keep their own checks, and their own reasons
_POLICY_BODY = Body({
    'name': text(100), 'description': nullable(text()), 'rules': nullable(OBJECT),
    'notify_on_violation': BOOL, 'is_active': BOOL, 'priority': number(0, 1000000),
    **{key: CHECKED for key in (
        'policy_type', 'operations', 'ca_id', 'template_id', 'requires_approval', 'approval_group_id',
        'min_approvers', 'acme_renewal_without_approval', 'notification_emails')},
}, read_only=('id', 'ca_name', 'approval_group_name', 'eligible_approvers', 'created_at', 'created_by',
              'updated_at', 'warnings'))
MIN_APPROVERS_BOUNDS = (1, 10)
# The fields that decide whether a policy can be approved at all
_APPROVAL_STATE = ('requires_approval', 'min_approvers', 'approval_group_id', 'is_active', 'ca_id')


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _as_stored(data, policy, field):
    """Whether *data* sends *field* back as *policy* stores it (same type, same value)."""
    if policy is None or field not in data:
        return False
    stored = getattr(policy, field)
    return type(data[field]) is type(stored) and data[field] == stored


def _refusal(message, reason, field, **extra):
    return error_response(message, 400, details={'reason': reason, 'field': field, **extra})


def _approval_fields_refusal(data, policy=None):
    """400 for a malformed approval field the request names; a value sent back as stored passes (R0)."""
    for flag in ('requires_approval', 'acme_renewal_without_approval'):
        if flag in data and not isinstance(data[flag], bool) and not _as_stored(data, policy, flag):
            return _refusal(f'{flag} must be true or false', f'{flag}_invalid', flag)
    if 'min_approvers' in data and not _as_stored(data, policy, 'min_approvers'):
        low, high = MIN_APPROVERS_BOUNDS
        value = data['min_approvers']
        if not (_is_int(value) and low <= value <= high):
            return _refusal(f'min_approvers must be a whole number between {low} and {high}',
                            'min_approvers_invalid', 'min_approvers')
    group_id = data.get('approval_group_id')
    if group_id is not None and not _as_stored(data, policy, 'approval_group_id'):
        from models.group import Group
        if not _is_int(group_id) or db.session.get(Group, group_id) is None:
            return _refusal('Approval group not found', 'approval_group_not_found', 'approval_group_id')
    return None


def _scope_refusal_of(data, policy=None):
    """400 for a ``ca_id`` or a ``template_id`` that names nothing, else None; each becomes the row's own id."""
    for field, model, label in (('ca_id', CA, 'CA'), ('template_id', CertificateTemplate, 'Template')):
        if data.get(field) in (None, ''):
            if field in data:
                data[field] = None
        elif not _as_stored(data, policy, field):
            row = _row(model, data[field])
            if row is None:
                return _refusal(f'{label} not found', f"{field.removesuffix('_id')}_not_found", field)
            data[field] = row.id
    return None


def _approval_feasibility(state, policy=None, data=None):
    """``(refusal, warnings, pool)`` for the approval state a save leaves: refused when an active policy
    needs more approvals than users can give; checked only when the save changes one of
    _APPROVAL_STATE (R0, a stored state is not refused for itself). *pool*: the approver_pool() read,
    None when none was, for the to_dict() of the answer."""
    if policy is not None and data is not None and not any(
            f in data and not _as_stored(data, policy, f) for f in _APPROVAL_STATE):
        return None, [], None
    if not (state['requires_approval'] and state['is_active']):
        return None, [], None
    from services.policy_notifications import approver_pool, eligible_approvers
    pool = approver_pool()
    eligible = eligible_approvers(state['ca_id'], state['approval_group_id'], pool)
    needed = state['min_approvers'] or 1  # the count a request is given (policy_service)
    if eligible < needed:
        return _refusal(f'This policy needs {needed} approvals but only {eligible} user(s) can approve its '
                        'requests: add approvers or lower the number.', 'not_enough_approvers', 'min_approvers',
                        eligible=eligible, min_approvers=needed), [], pool
    # Nobody approves their own request: one of them asking leaves one vote short
    return None, (['approver_may_be_requester'] if eligible == needed else []), pool


def _approval_state(data, policy=None):
    """The approval fields a save leaves: those *data* names, else the stored or default ones."""
    defaults = {'requires_approval': False, 'min_approvers': 1, 'approval_group_id': None,
                'is_active': True, 'ca_id': None}
    return {f: data[f] if f in data else (getattr(policy, f) if policy is not None else defaults[f])
            for f in _APPROVAL_STATE}


@bp.route('/api/v2/policies', methods=['GET'])
@require_auth(['read:policies'])
def list_policies():
    """List all certificate policies"""
    from services.policy_notifications import approver_pool
    policies = CertificatePolicy.query.order_by(CertificatePolicy.priority).all()
    # The voters are read once for the whole list
    pool = approver_pool() if any(p.requires_approval for p in policies) else []
    return success_response(data=[p.to_dict(pool) for p in policies])


@bp.route('/api/v2/policies/<int:policy_id>', methods=['GET'])
@require_auth(['read:policies'])
def get_policy(policy_id):
    """Get policy details"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    return success_response(data=policy.to_dict())


@bp.route('/api/v2/policies', methods=['POST'])
@require_auth(['write:policies'])
def create_policy():
    """Create new certificate policy"""
    data = request.get_json()
    if not isinstance(data, dict):
        return error_response('Request body must be a JSON object', 400)
    refused = _POLICY_BODY.refuse(data)
    if refused:
        return refused
    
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
    refused = _approval_fields_refusal(data) or _scope_refusal_of(data)
    if refused:
        return refused
    refused, warnings, pool = _approval_feasibility(_approval_state(data))
    if refused:
        return refused

    policy = CertificatePolicy(
        name=data['name'],
        description=data.get('description'),
        ca_id=data.get('ca_id'),
        template_id=data.get('template_id'),
        requires_approval=data.get('requires_approval', False),
        approval_group_id=data.get('approval_group_id'),
        min_approvers=data.get('min_approvers', 1),
        acme_renewal_without_approval=data.get('acme_renewal_without_approval', False),
        notify_on_violation=data.get('notify_on_violation', True),
        is_active=data.get('is_active', True),
        priority=whole_number(data.get('priority', 100)),
        created_by=g.current_user.username if hasattr(g, 'current_user') and g.current_user else None
    )
    
    if data.get('rules'):
        rules, refused = _validated_rules(data['rules'])
        if refused:
            return refused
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
        details=f'Created policy: {policy.name}; {content(policy_state(policy))}',
        success=True
    )
    
    return success_response(data={**policy.to_dict(pool), 'warnings': warnings}, message="Policy created")


@bp.route('/api/v2/policies/<int:policy_id>', methods=['PUT'])
@require_auth(['write:policies'])
def update_policy(policy_id):
    """Update certificate policy"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    data = request.get_json()
    if not isinstance(data, dict):
        return error_response('Request body must be a JSON object', 400)
    # A value sent back as stored passes: the save of another field is not blocked by it
    refused = _POLICY_BODY.refuse({
        k: v for k, v in data.items() if k not in _POLICY_BODY.fields or not _as_stored(data, policy, k)})
    if refused:
        return refused
    if 'rules' in data:
        rules, refused = _validated_rules(data['rules'] or {}, policy.get_rules())
        if refused:
            return refused
    operations, operations_error = _validated_operations(data)
    if operations_error:
        return error_response(operations_error, 400)
    emails, emails_error = validated_emails(data.get('notification_emails'))
    if emails_error:
        return error_response(emails_error, 400)
    refused = _approval_fields_refusal(data, policy) or _scope_refusal_of(data, policy)
    if refused:
        return refused
    refused, warnings, pool = _approval_feasibility(_approval_state(data, policy), policy, data)
    if refused:
        return refused
    before = policy_state(policy)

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
    if 'acme_renewal_without_approval' in data:
        policy.acme_renewal_without_approval = data['acme_renewal_without_approval']
    if 'notify_on_violation' in data:
        policy.notify_on_violation = data['notify_on_violation']
    if 'is_active' in data:
        policy.is_active = data['is_active']
    if 'priority' in data:
        policy.priority = whole_number(data['priority'])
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
        details=f'Updated policy: {policy.name}; {changes(before, policy_state(policy))}',
        success=True
    )
    
    return success_response(data={**policy.to_dict(pool), 'warnings': warnings}, message="Policy updated")


@bp.route('/api/v2/policies/<int:policy_id>', methods=['DELETE'])
@require_auth(['delete:policies'])
def delete_policy(policy_id):
    """Delete certificate policy"""
    policy = db.get_or_404(CertificatePolicy, policy_id)
    
    # Check for pending requests (one past its expiry does not count); the
    # outside notices still owed (Intune) are sent before they are deleted below
    from services.approval_gate import expire_stale_requests
    from services.protocol_approval import send_pending_notices
    expire_stale_requests()
    send_pending_notices()
    pending = ApprovalRequest.query.filter_by(
        policy_id=policy_id,
        status='pending'
    ).count()
    
    if pending > 0:
        return error_response(f"Cannot delete policy with {pending} pending approval requests", 400)
    # An approved EST, SCEP or WSTEP request still owed to its client is found by its row
    # only; an ACME order carries its own state once approved, so it never holds a policy
    from services.protocol_approval import PROTOCOL_REQUEST_TYPES, request_data
    owed_types = tuple(v for k, v in PROTOCOL_REQUEST_TYPES.items() if k != 'acme')
    undelivered = sum(1 for r in ApprovalRequest.query.filter(
        ApprovalRequest.policy_id == policy_id,
        ApprovalRequest.status == 'approved',
        ApprovalRequest.request_type.in_(owed_types)).all()
        if not request_data(r).get('delivered_at'))
    if undelivered > 0:
        return error_response(
            f"Cannot delete policy with {undelivered} approved requests not yet delivered", 400)
    
    try:
        # Its decided requests stay, under its name
        from services.approval_evidence import release_policy
        release_policy(policy)
        if ApprovalRequest.query.filter_by(policy_id=policy_id).count():
            db.session.rollback()  # queued since the count above, before the write lock was taken
            return error_response("Cannot delete policy with pending approval requests", 400)

        policy_name, state = policy.name, policy_state(policy)
        db.session.delete(policy)
        db.session.commit()
        
        AuditService.log_action(
            action='delete',
            resource_type='policy',
            resource_id=policy_id,
            resource_name=policy_name,
            details=f'Deleted policy: {policy_name}; {content(state)}',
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
    refused, warnings, pool = _approval_feasibility(
        {**_approval_state({}, policy), 'is_active': not policy.is_active}, policy, {'is_active': not policy.is_active})
    if refused:
        return refused
    policy.is_active = not policy.is_active
    try:
        db.session.commit()
        status = "enabled" if policy.is_active else "disabled"
        AuditService.log_action(
            action='update', resource_type='policy', resource_id=policy.id, resource_name=policy.name,
            details=f"{status.capitalize()} policy: {policy.name}; "
                    f"{changes({'active': not policy.is_active}, {'active': bool(policy.is_active)})}")
        return success_response(data={**policy.to_dict(pool), 'warnings': warnings}, message=f"Policy {status}")
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to toggle policy {policy_id}: {e}")
        return error_response('Failed to update policy', 500)


# ============ Approval Requests ============

def _approvals_seen(perm='read:approvals'):
    """Condition on ApprovalRequest: its CA is in the caller's scope of *perm*. A request that
    names no CA is for the holders on every CA only (#464)."""
    from sqlalchemy import false, true
    scope = ca_scope.scope_of(perm)
    if scope is ca_scope.ALL:
        return true()
    if not scope:
        return false()
    return ApprovalRequest.ca_id.in_(sorted(scope))


def _covers_approval(approval, perm) -> bool:
    return ca_scope.covers(ca_scope.scope_of(perm), approval.ca_id)


def _scope_refusal(approval):
    """404 for a request the caller can neither read nor decide, 403 when it may read it but not
    decide it, else None (#464)."""
    if not (_covers_approval(approval, 'read:approvals') or _covers_approval(approval, 'write:approvals')):
        return error_response('Approval request not found', 404)
    if not _covers_approval(approval, 'write:approvals'):
        return error_response(ca_scope.NOT_IN_SCOPE, 403)
    return None


def _has_voted(approval, user_id, digest=None):
    """Whether *user_id*'s vote still counts: an approval of other terms than *digest* may be given again."""
    from services.approval_votes import void_reason
    return approval is not None and user_id is not None and any(
        v.get('user_id') == user_id and not approval.outdated(v, digest) and not void_reason(approval, v)
        for v in approval.get_approvals())


def _requester_disabled(approval) -> bool:
    """A request waits while the account that made it is disabled: nothing is carried out for it."""
    return approval.requester is not None and not approval.requester.active


def _decision_rights(user, approval, member_of=None, digest=None):
    """What approve and reject would refuse the current user, in their order: None when allowed.
    *digest*: the terms approving would issue now, when known."""
    deciding = ca_scope.scope_of('write:approvals')
    if not deciding:
        # Not held on any CA: a lack of the right, not of scope
        return {'approve': 'no_permission', 'reject': 'no_permission'}
    if not ca_scope.covers(deciding, approval.ca_id):
        return {'approve': 'not_in_scope', 'reject': 'not_in_scope'}
    allowed, _ = _user_can_act_on_approval(user, approval, member_of)
    if not allowed:
        return {'approve': 'not_in_group', 'reject': 'not_in_group'}
    user_id = getattr(user, 'id', None)
    if _has_voted(approval, user_id, digest):
        return {'approve': 'already_voted', 'reject': 'already_voted'}
    # A requester may withdraw (reject) their request, never approve it
    own = user_id is not None and approval.requester_id == user_id
    held = 'requester_disabled' if _requester_disabled(approval) else None
    return {'approve': 'own_request' if own else held, 'reject': None}


def _issuers_of_second(approval, related, live) -> set:
    """The ids of the CAs of what an answer may tell of the second certificate of a pair: its names kept in the
    request, its kept terms, and with *live* the pair as it is now, which may name another since. None: no CA."""
    from services.policy_service import PolicyEvaluationService
    found, kept = {related[0]} if related else set(), (approval_terms.stored(approval) or {}).get('related') or {}
    if kept.get('ca_refid'):
        found.add(db.session.query(CA.id).filter_by(refid=kept['ca_refid']).scalar())
        live = live and approval.status == 'pending'
    if live and approval.request_type == 'renewal':
        cert = _row(Certificate, (PolicyEvaluationService.get_request_data(approval) or {}).get('certificate_id'))
        second = db.session.get(Certificate, cert.related_certificate_id) if cert and cert.related_certificate_id else None
        if second is not None and second.caref != cert.caref:
            found.add(db.session.query(CA.id).filter_by(refid=second.caref).scalar() if second.caref else None)
    # One of the CA of the request is told with it
    return found - ({approval.ca_id} if approval.ca_id is not None else set())


def _reads_second(approval, related, live=True):
    """Whether the caller may read all that is told of the second certificate of a pair, *related* being what the
    request kept of it. *live*: the pair as it is now is told too."""
    scope = ca_scope.scope_of('read:certificates')
    return scope is ca_scope.ALL or all(ca_scope.covers(scope, ca_id) for ca_id in _issuers_of_second(approval, related, live))


def _without_hidden_ca(data) -> dict:
    """A request as its reader may know it: the CA to cross-sign is named by its certificate alone, never by the
    name and number UCM gives it, to who may not read that CA."""
    summary = data.get('request_summary') or {}
    if data.get('request_type') == ca_approval.CROSS_SIGNING and not ca_scope.covers(
            ca_scope.read_scope_of('read:cas'), summary.get('target_ca_id')):
        summary.update(description=None, target_ca_id=None)
        if data.get('certificate'):
            data['certificate'] = {**data['certificate'], 'ca_id': None}
    return data


def _told_of_second(approval, text):
    """*text*, about the second certificate of a pair, for a caller who may read it; else that it is refused."""
    if approval is None or _reads_second(approval, approval.related_names()):
        return text
    return RELATED_REFUSED


def _with_rights(approval, member_of=None, outcome=None, alone=False):
    """*alone*: one request read by itself, with *outcome*, what approving it would issue now."""
    user = getattr(g, 'current_user', None)
    related = approval.related_names()
    readable = _reads_second(approval, related, live=alone or bool((approval_terms.stored(approval) or {}).get('related')))
    data = approval.to_dict(outcome, related=readable, alone=alone)
    if related and data.get('request_summary') and readable:
        data['request_summary']['related_certificate'] = related[1]
    rights = _decision_rights(user, approval, member_of, outcome.digest if outcome is not None else None)
    if (data.get('request_summary') or {}).get('unreadable'):
        rights = {**rights, 'approve': rights['approve'] or 'unreadable'}
    return {**_without_hidden_ca(data), 'decision_rights': rights}


def _group_membership_of(user):
    """A ``member_of`` for a list: the user's group ids are read once, on the first question."""
    groups = None

    def member_of(group_id):
        nonlocal groups
        if groups is None:
            from models.group import GroupMember
            groups = {gid for (gid,) in db.session.query(GroupMember.group_id).filter_by(user_id=user.id)}
        return group_id in groups
    return member_of


def decidable_approvals() -> set:
    """Ids of the pending requests the caller sees and approve would accept from it: its work left, not all it reads."""
    if not ca_scope.scope_of('write:approvals'):
        return set()
    user = getattr(g, 'current_user', None)
    member_of = _group_membership_of(user)
    pending = (ApprovalRequest.query.options(db.joinedload(ApprovalRequest.policy))
               .filter(ApprovalRequest.status == 'pending', _approvals_seen(), _approvals_seen('write:approvals')))
    return {req.id for req in pending
            if _decision_rights(user, req, member_of)['approve'] is None and not req.unreadable()}


@bp.route('/api/v2/approvals', methods=['GET'])
@require_auth(['read:approvals'], ca_scoped=True)
def list_approvals():
    """List approval requests"""
    status = request.args.get('status', 'pending')

    # A request past its expiry is listed as expired, not pending
    from services.approval_gate import expire_stale_requests
    expire_stale_requests()

    query = ApprovalRequest.query.options(
        db.joinedload(ApprovalRequest.policy), db.joinedload(ApprovalRequest.requester)).filter(_approvals_seen())
    if status != 'all':
        query = query.filter_by(status=status)
    
    requests = query.order_by(ApprovalRequest.created_at.desc()).all()
    user = getattr(g, 'current_user', None)
    member_of = _group_membership_of(user) if user is not None else None
    named = ApprovalRequest.templates_named(requests)  # held until the answer is written: each is read once  # noqa: F841
    return success_response(data=[_with_rights(r, member_of) for r in requests])


@bp.route('/api/v2/approvals/<int:request_id>', methods=['GET'])
@require_auth(['read:approvals'], ca_scoped=True)
def get_approval(request_id):
    """Get approval request details"""
    approval = db.session.get(ApprovalRequest, request_id)
    if approval is None or not _covers_approval(approval, 'read:approvals'):
        return error_response('Approval request not found', 404)
    if approval.status == 'pending' and _approval_is_expired(approval):
        _expire_request(approval, notify=False)
    outcome = approval_terms.rehearse(approval) if approval.status == 'pending' else None
    return success_response(data=_with_rights(approval, outcome=outcome, alone=True))


@bp.route('/api/v2/approvals/<int:request_id>/approve', methods=['POST'])
@require_auth(['write:approvals'], ca_scoped=True)
def approve_request(request_id):
    """Approve a request — triggers certificate issuance if fully approved."""
    comment, refused = optional_json_text('comment')
    if refused:
        return refused
    as_read, refused = optional_json_text('terms_digest', absent=None)
    return refused or approve_approval_request(request_id, comment or None, as_read)


def approve_approval_request(request_id, comment=None, as_read=None):
    """Record the current user's approval of a request (also reached from
    the SCEP queue for a request a policy holds). *as_read*: the digest of the terms
    the approver read; without it, those of the request must still be those issued now.

    Race-safe: the pending row is taken by a write (``lock_pending``) before
    anything is decided, held until the commit on both engines, so a
    concurrent vote or rejection waits, then reads this one. Also enforces:
      * one vote per user (idempotency for double-clicks / multiple tabs)
      * single issuance via approval.certificate_id sentinel
      * nothing issued but the terms read (``services.approval_terms``)
    """
    user = g.current_user if hasattr(g, 'current_user') else None
    user_id = getattr(user, 'id', None)
    username = getattr(user, 'username', None) or 'system'

    db.session.expire_all()
    from services.protocol_approval import directory_asked
    # The directory may take seconds: it answers before the row is locked, and the state is read again under the lock
    with directory_asked(_issued_by_this_vote(user, request_id), lambda: _outcome_of(request_id)) as outcome:
        def decide():
            try:
                return _approve_locked(request_id, comment, user, user_id, username, outcome, as_read)
            except signature_watch.NotAsRead as e:
                # Changed between the reading and the signature: nothing was signed, no vote is kept
                db.session.rollback()
                told = outcome
                if outcome.of_related:
                    logger.warning('Approval #%s: %s', request_id, outcome.error)
                    told = outcome._replace(error=_told_of_second(db.session.get(ApprovalRequest, request_id), outcome.error))
                return refused_as_not_read(told, e.certificate, 'approval', request_id, f'Approval #{request_id}',
                                           'approval_issue_failed', username)
        return ca_approval.key_made_first(decide)


def refused_as_not_read(outcome, certificate, kind, request_id, label, action, username):
    """The answer to an approval whose *certificate*, never signed, was not the one read; logged and audited."""
    differing = approval_terms.differing(outcome, certificate) if certificate is not None else []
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
    if approval is None or approval.status != 'pending' or _scope_refusal(approval):
        return approval_terms.Outcome()
    return approval_terms.rehearse(approval)


def terms_changed(changes):
    return error_response(
        ca_approval.with_key_advice('What this request would issue changed since you read it: read it again, then decide'), 409,
        details={'changes': changes}, problem_type=approval_terms.CHANGED_PROBLEM)


def _issued_by_this_vote(user, request_id):
    """The request when the caller's approval would issue it, as far as is known before it is locked; else None."""
    approval = db.session.get(ApprovalRequest, request_id)
    if approval is None or approval.status != 'pending' or _decision_rights(user, approval)['approve']:
        return None
    votes = sum(1 for v in approval.votes_now() if v.get('action') == 'approve' and not v.get('void'))
    return approval if votes + 1 >= (approval.required_approvals or 1) else None


def issue_error_text(e) -> str:
    """What an approver is told of an issuance that raised *e*."""
    from services.cert.renewal import RenewalError
    from services import compromised_keys
    from services.cert.unique_subject import SubjectTaken
    from services.policy_service import PolicyViolation
    from services.protocol_approval import GENERIC_ISSUE_ERROR, is_key_material_error
    from utils.custom_extensions import TemplateConfigError
    from services.hsm import provider_guard
    from services.hsm.base_provider import HsmError
    if isinstance(e, HsmError):
        return provider_guard.sentence(e)
    if isinstance(e, ca_approval.NewKeyLeft):
        return str(e)
    if isinstance(e, compromised_keys.CompromisedKey):
        return compromised_keys.told(e)
    if isinstance(e, SubjectTaken):
        return e.audited[:1].upper() + e.audited[1:]  # the approver may know the serial
    if isinstance(e, PolicyViolation):
        return str(e) if str(e).startswith('Policy violation:') else f'Policy violation: {e}'
    if isinstance(e, RenewalError):
        return e.message
    if isinstance(e, TemplateConfigError):
        return str(e)
    if isinstance(e, RuntimeError) and 'already issued' in str(e):
        return 'A certificate was already issued for this request by another approver; reload it'
    if isinstance(e, ValueError) and not is_key_material_error(e):
        # The issuance service's own refusals (CA offline, validity past the CA, template gone...): the
        # approver needs the reason to know what to fix before retrying. Key-material failures stay
        # generic, as on the direct route.
        return str(e)
    # A service may have wrapped what the HSM of the CA answered: named then as on the direct route
    failure = provider_guard.noted_failure()
    return provider_guard.sentence(failure) if failure is not None else GENERIC_ISSUE_ERROR


def _vote_refused(approval, message, status):
    """Refuse a vote, audited: nothing of it is kept, and the row is released."""
    entry = audit_entry(approval, 'approval_vote_refused', f'Vote refused: {message}', success=False)
    db.session.rollback()
    AuditService.log_action(**entry)
    return error_response(ca_approval.with_key_advice(message), status)


def _voter_refusal(user, approval):
    """``(message, status)`` when the current user may not vote on *approval*, read under its lock."""
    if user is not None and getattr(user, 'id', None) is not None:
        from services.approval_votes import may_decide
        user_id = user.id
        db.session.expire_all()  # its rights were read before the lock was waited for, or a key made
        user = User.query.filter(User.id == user_id, User.active.is_(True)).first()
        if user is None:
            return 'Your account is disabled', 403
        if not may_decide(user, approval):
            return 'Your account no longer has the right to decide this request', 403
    allowed, reason = _user_can_act_on_approval(user, approval)
    return None if allowed else (reason or 'Not authorized to act on this request', 403)


def _approve_locked(request_id, comment, user, user_id, username, outcome, as_read):
    approval = lock_pending(ApprovalRequest, request_id)
    if approval is None:
        return error_response('Approval request not found', 404)
    refused = _scope_refusal(approval)
    if refused:
        return refused if refused[1] == 404 else _vote_refused(approval, ca_scope.NOT_IN_SCOPE, 403)

    if approval.status != 'pending':
        return error_response(f"Request is already {approval.status}", 400)

    # Auto-expire if past expiry
    if _approval_is_expired(approval):
        _expire_request(approval)
        return error_response("Request has expired", 410)

    refusal = _voter_refusal(user, approval)
    if refusal:
        return _vote_refused(approval, *refusal)

    # Prevent self-approval
    if user_id and approval.requester_id == user_id:
        return _vote_refused(approval, "Cannot approve your own request", 403)

    # Idempotency: same user must not vote twice (covers double-click,
    # multiple tabs, replay). Anonymous/system votes (user_id is None)
    # bypass this check — these only happen for backfill/automation.
    if _has_voted(approval, user_id, outcome.digest):
        return _vote_refused(approval, 'You have already voted on this request', 409)

    if approval.unreadable():
        return _vote_refused(approval, 'What this request asks for cannot be read, so it cannot be approved: '
                                       'reject it, and have it made again', 409)

    if _requester_disabled(approval):
        return _vote_refused(approval, 'The account that made this request is disabled: the request waits '
                                       'until the account is enabled, or can be rejected', 409)

    gone = _approval_target_gone(approval) or _requester_out_of_scope(approval)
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
    issue_refusal = None
    of_second = False  # the refusal is the one of the second certificate of a pair
    if approval.status == 'approved' and approval.request_data and approval.certificate_id is None:
        try:
            with approval_terms.signing_only(outcome), carrying_out(approval):
                issued_cert = _issue_approved_certificate(approval)
                if (issued_cert or {}).get('deferred') and not outcome.terms:
                    raise signature_watch.NotAsRead(None)  # issued later: by then nothing would say what was read
            if issued_cert:
                logger.info(f"Certificate issued for approval #{approval.id}")
        except Exception as e:
            from services.policy_service import PolicyViolation
            from services.cert.renewal import RenewalError
            from services.cert.related_pair import RelatedCertificateRefused
            from services.cert.unique_subject import SubjectTaken
            from services import compromised_keys
            from services.compromised_keys import CompromisedKey
            from services.cabf.errors import CabfRefused, PROBLEM_TYPE as CABF_PROBLEM
            if isinstance(e, (RelatedCertificateRefused, SubjectTaken, UnissuableRequest, CabfRefused,
                              CompromisedKey)) or (
                    isinstance(e, RenewalError) and e.status < 500):
                # A refusal the approver is told about, not a failure
                logger.warning(f"Certificate for approval #{approval.id} refused: {e}")
            else:
                logger.error(f"Failed to issue certificate for approval #{approval.id}: {e}",
                             exc_info=True)
            if isinstance(e, CabfRefused):
                # Each violation as the direct route's problem names it (#483)
                issue_refusal = {'type': CABF_PROBLEM, 'details': e.as_details()}
            elif isinstance(e, CompromisedKey):
                issue_refusal = {'type': compromised_keys.PROBLEM_TYPE, 'details': compromised_keys.named(e)}
            issue_error = issue_error_text(e)
            of_second = getattr(e, 'of_related', False)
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
            from services.protocol_approval import ProtocolRequestGone, record_refusal
            if isinstance(e, (ProtocolRequestGone, UnissuableRequest)) or (
                    isinstance(e, ValueError) and 'no longer exists' in str(e)):
                # The target went away, its protocol refused it or the stored request is invalid: closed now
                record_refusal(approval, e)
                return _close_request_target_gone(approval, issue_error, user_id, username)
            issue_error = ca_approval.with_key_advice(issue_error, e)

    ok, _err = safe_commit(logger, "Failed to approve request")
    if not ok:
        return _err
    for entry in (issued_cert or {}).pop('_audit', []):
        AuditService.log_action(**entry)
    # What the protocol's own issuance entry would add (the WSTEP hour floor)
    audit_details = (issued_cert or {}).pop('_audit_details', '')

    AuditService.log_action(**audit_entry(
        approval, 'approval_issue_failed' if issue_error else 'approval_approved',
        f'Approval vote by {username} not kept: {issue_error}' if issue_error
        else f"Approved by {username} (status: {approval.status}){audit_details}"
             f"{f', comment: {comment}' if comment else ''}",
        success=not issue_error))
    record_cancellations()  # the requests this one closed with it

    # Snapshot before emitting: bus subscribers may commit and expire the
    # ORM instance, so re-reading approval afterwards could raise.
    result = approval.to_dict()
    if approval.status == 'approved' and not issue_error:
        from services.webhook_service import emit_csr_approved
        emit_csr_approved(result)

    if issued_cert is not None and issued_cert.get('deferred'):
        # Approved only: the protocol issues when its client comes back
        result['certificate_issued'] = False
        result['deferred'] = True
    elif issued_cert is not None:
        result['certificate'] = issued_cert
        result['certificate_issued'] = True
        if issued_cert.get('already_issued'):
            # Closed on a certificate that already existed (signed or
            # renewed directly meanwhile)
            result['already_issued'] = True
    elif issue_error is not None:
        result['certificate_issued'] = False
        result['issue_error'] = _told_of_second(approval, issue_error) if of_second else issue_error
        if issue_refusal:
            result['issue_refusal'] = issue_refusal

    return success_response(
        data=_without_hidden_ca(result), message="Approval recorded",
        meta=notices_mod.meta_with_notices((issued_cert or {}).get('notices')))


@bp.route('/api/v2/approvals/<int:request_id>/reject', methods=['POST'])
@require_auth(['write:approvals'], ca_scoped=True)
def reject_request(request_id):
    """Reject a request (race-safe, single vote per user)"""
    comment, refused = optional_json_text('comment')
    return refused or reject_approval_request(request_id, comment)


def reject_approval_request(request_id, comment):
    """Record the current user's rejection of a request, with its reason."""
    user = g.current_user if hasattr(g, 'current_user') else None
    user_id = getattr(user, 'id', None)
    username = getattr(user, 'username', None) or 'system'

    if not comment:
        return error_response("Rejection reason is required", 400)

    db.session.expire_all()
    from services.protocol_approval import directory_asked
    # A rejection issues nothing: only whether the approval its author gave still counts is read
    voted = _has_voted(db.session.get(ApprovalRequest, request_id), user_id)
    with directory_asked(None, lambda: _outcome_of(request_id) if voted else approval_terms.Outcome()) as outcome:
        return _reject_locked(request_id, comment, user, user_id, username, outcome)


def _reject_locked(request_id, comment, user, user_id, username, outcome):
    approval = lock_pending(ApprovalRequest, request_id)
    if approval is None:
        return error_response('Approval request not found', 404)
    refused = _scope_refusal(approval)
    if refused:
        return refused if refused[1] == 404 else _vote_refused(approval, ca_scope.NOT_IN_SCOPE, 403)

    if approval.status != 'pending':
        return error_response(f"Request is already {approval.status}", 400)

    if _approval_is_expired(approval):
        _expire_request(approval)
        return error_response("Request has expired", 410)

    refusal = _voter_refusal(user, approval)
    if refusal:
        return _vote_refused(approval, *refusal)

    if _has_voted(approval, user_id, outcome.digest):
        return _vote_refused(approval, 'You have already voted on this request', 409)

    approval.add_approval(
        user_id=user_id,
        username=username,
        action='reject',
        comment=comment,
        terms=outcome.digest,
    )

    ok, _err = safe_commit(logger, "Failed to reject request")
    if not ok:
        return _err
    AuditService.log_action(**audit_entry(approval, 'approval_rejected', f'Rejected by {username}: {comment}'))

    result = approval.to_dict()
    if approval.status == 'rejected':
        from services.protocol_approval import propagate_closed
        propagate_closed([approval])
        from services.webhook_service import emit_csr_rejected
        emit_csr_rejected(result, reason=comment, actor=username)

    return success_response(data=_without_hidden_ca(result), message="Request rejected")


@bp.route('/api/v2/approvals/stats', methods=['GET'])
@require_auth(['read:approvals'], ca_scoped=True)
def approval_stats():
    """Requests per status in the caller's scope; ``decidable``: the pending ones it may approve itself."""
    from services.approval_gate import expire_stale_requests
    expire_stale_requests()
    counts = dict(db.session.query(ApprovalRequest.status, db.func.count(ApprovalRequest.id))
                  .filter(_approvals_seen()).group_by(ApprovalRequest.status).all())
    stats = {status: counts.get(status, 0)
             for status in ('pending', 'approved', 'rejected', 'expired', 'cancelled')}
    # The "all" list shows every request, whatever its status
    stats['total'] = sum(counts.values())
    stats['decidable'] = len(decidable_approvals()) if stats['pending'] else 0
    return success_response(data=stats)

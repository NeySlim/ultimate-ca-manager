"""Certificate renewal route"""
import logging
from flask import request, g
from auth.ca_scope import RELATED_OUT_OF_SCOPE, certificate_for, covers_certificate, with_readable_related
from auth.unified import require_auth
from utils.json_body import optional_json_object
from utils.response import success_response, error_response
from models import db, Certificate
from services.approval_gate import PairApprovalConflict, RevocationHeld, renewal_choice
from services.approval_names import comment_error
from services.audit_service import AuditService
from services.cert import versions
from services.cert.renewal import RenewalError, renew_certificate_in_place, check_renewable
from utils import notices as notices_mod
from utils.validity import coerce_validity_days, days_rule, requested_seconds, validity_days_in_range
from . import bp
from fips_mode import FipsRestricted

logger = logging.getLogger(__name__)


def _requested_validity(data):
    """``(days or None, error)``: an absent or null value keeps the original duration."""
    raw = (data or {}).get('validity_days')
    if raw is None or raw == '':
        return None, None
    days = coerce_validity_days(raw)
    if days is None or not validity_days_in_range(days):
        return None, f'validity_days must be an integer ({days_rule()})'
    return days, None


def _requested_duration(data):
    """``(days, seconds, error)``: *seconds* only for an exact ``validity_seconds`` (#477),
    which must agree with the days given beside it; both None keep the original duration."""
    days, error = _requested_validity(data)
    if error or (data or {}).get('validity_seconds') in (None, ''):
        return days, None, error
    seconds, error = requested_seconds(data, days)
    return days, seconds, error


def _approval_for_renewal(user, cert, data, validity_days=None, validity_seconds=None, old_certificate=None):
    """Queue the renewal for approval when a policy requires it: ``(policy,
    approval)`` or ``(None, None)``. Raises on evaluation error."""
    from services.approval_gate import queue_renewal
    from services.cert.renewal import renewal_partner
    return queue_renewal(user, cert, validity_days=validity_days, validity_seconds=validity_seconds,
                         comment=(data or {}).get('approval_comment'), partner=renewal_partner(cert),
                         old_certificate=old_certificate)


@bp.route('/api/v2/certificates/<int:cert_id>/renew', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def renew_certificate(cert_id):
    """Renew a certificate in place."""
    # Get original certificate
    cert = certificate_for(cert_id, 'write:certificates')

    if not cert.crt:
        return error_response('Certificate data not available', 400)

    data, refused = optional_json_object()
    if refused:
        return refused
    refused = comment_error(data)
    if refused:
        return error_response(refused, 400)
    validity_days, validity_seconds, validity_error = _requested_duration(data)
    if validity_error:
        return error_response(validity_error, 400)
    try:
        old_certificate = versions.parse_choice(data)
    except ValueError as e:
        return error_response(str(e), 400)

    # Certificates issued by a Microsoft AD CS connection can't be re-signed
    # locally (the issuing CA's key lives on the Windows CA) — resubmit the
    # original CSR through the connector instead.
    if cert.source == 'msca':
        if validity_days is not None or validity_seconds is not None:
            return error_response('The Microsoft CA sets the duration of a certificate it renews', 400)
        if old_certificate is not None and old_certificate.policy != versions.KEEP:
            return error_response('A certificate renewed by a Microsoft CA stays valid until its end or until '
                                  'you revoke it: old_certificate accepts "keep" only', 400)
        return _renew_msca_certificate(cert)
    # Refused outright when no renewal could honour the request; only then
    # a policy that requires approval for renewals queues it (administrators
    # bypass). Fail closed on any error.
    try:
        check_renewable(cert)
    except RenewalError as refusal:
        return error_response(refusal.message, refusal.status, problem_type=refusal.problem_type)
    # A pair renews together: across two CAs, only when the caller may renew both
    from services.cert.renewal import renewal_partner
    try:
        partner = renewal_partner(cert)
    except RenewalError as refusal:  # the pair could not be read
        return error_response(refusal.message, refusal.status, problem_type=refusal.problem_type)
    if partner is not None and not covers_certificate(partner, 'write:certificates'):
        return error_response(RELATED_OUT_OF_SCOPE, 403)
    try:
        old_certificate, _held = renewal_choice(g.current_user, cert, old_certificate, partner)
        policy, approval = _approval_for_renewal(g.current_user, cert, data, validity_days, validity_seconds,
                                                 old_certificate)
    except RevocationHeld as e:
        return error_response(str(e), 403)
    except PairApprovalConflict as e:
        return error_response(str(e), 409)
    except RenewalError as refusal:  # the pair could not be read
        return error_response(refusal.message, refusal.status, problem_type=refusal.problem_type)
    except Exception as e:
        logger.error(f"Policy evaluation failed for renewal of {cert_id}: {e}", exc_info=True)
        return error_response('Policy evaluation failed; the certificate was not renewed', 500)
    if approval is not None:
        from services.approval_gate import approval_payload
        return success_response(data=approval_payload(policy, approval),
                                message='Certificate renewal submitted for approval')

    username, actor_user_id = _actor()
    try:
        # A duration the operator typed is refused beyond the CA/Browser Forum maximum, not capped
        from services.cabf.context import requested_validity
        with requested_validity(validity_days is not None or validity_seconds is not None):
            outcome = renew_certificate_in_place(
                cert, username=username, actor_user_id=actor_user_id, rekey=True,
                regenerate_crl=True, trigger='manual', validity_days=validity_days,
                validity_seconds=validity_seconds, old_certificate=old_certificate)
    except RenewalError as refusal:
        db.session.rollback()
        return error_response(refusal.message, refusal.status, problem_type=refusal.problem_type)
    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with its problem type and, for the CA/Browser Forum mode, each violation
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to renew certificate {cert_id}: {e}", exc_info=True)
        return error_response('Failed to renew certificate', 500)

    renewed_row = db.session.get(Certificate, outcome['cert_id'])
    renewed = with_readable_related(renewed_row, renewed_row.to_dict())
    previous = db.session.get(Certificate, outcome['previous_id'])
    renewed['previous_version'] = versions.describe(previous) if previous is not None else None
    if outcome.get('related'):
        renewed['related_renewed'] = [r['cert_id'] for r in outcome['related']]
    return success_response(data=renewed, message='Certificate renewed successfully',
                            meta=notices_mod.meta_with_notices(outcome.get('notices')))


def _actor():
    """``(username, user id)`` of the caller: ``('system', None)`` without a user."""
    user = getattr(g, 'current_user', None)
    if user is None:
        return 'system', None
    return getattr(user, 'username', None) or 'system', getattr(user, 'id', None)


def _renew_msca_certificate(cert):
    """Renew a Microsoft-CA-issued certificate through its AD CS connection."""
    from api.v2.msca import kerberos_error_response, renew_via_msca  # deferred: avoids circular import
    from services.msca.kerberos import MSCAKerberosError

    username = g.current_user.username if hasattr(g, 'current_user') else 'system'
    cert_id = cert.id

    try:
        result = renew_via_msca(cert, username=username)
    except RenewalError as refusal:
        return error_response(refusal.message, refusal.status, problem_type=refusal.problem_type)
    except PermissionError as e:
        return error_response(str(e), 403)
    except MSCAKerberosError as e:
        # nothing is pending here: a rekey was already restored and committed
        return kerberos_error_response(e)
    except ValueError as e:
        logger.error(f"Cannot renew certificate {cert_id} via Microsoft CA: {e}")
        return error_response(str(e), 400)
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to renew certificate {cert_id} via Microsoft CA: {e}", exc_info=True)
        return error_response('Failed to renew certificate via Microsoft CA', 500)

    if result.get('status') == 'pending':
        return success_response(
            data=with_readable_related(cert, cert.to_dict()),
            message='Renewal submitted to Microsoft CA: pending CA manager approval',
            meta={'msca_status': 'pending'}
        )

    # Issued: the certificate row was updated in place by the import
    try:
        AuditService.log_action(
            action='certificate_renewed',
            resource_type='certificate',
            resource_id=str(cert_id),
            resource_name=cert.subject,
            details=f"Renewed via Microsoft CA until {cert.valid_to.isoformat() if cert.valid_to else 'unknown'}",
            user_id=g.current_user.id if hasattr(g, 'current_user') else None
        )
    except Exception:
        pass

    # certificate.renewed was fired by the import, after its commit
    return success_response(
        data=with_readable_related(cert, cert.to_dict()),
        message='Certificate renewed by Microsoft CA',
        meta={'msca_status': 'issued'}
    )

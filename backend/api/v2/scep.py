"""
SCEP Management Routes v2.0
/api/scep/* - SCEP configuration and requests
"""

from services.cert.unique_subject import SubjectTaken
from utils.signing_ca import scep_ca_problem
from flask import Blueprint, request, g
from auth.unified import require_auth
from utils.response import success_response, error_response, test_passed_response, test_verdict_response
from utils.db_transaction import safe_commit
from utils.pending_decision import lock_pending
from utils.json_body import optional_json_text
from utils.signature_watch import NotAsRead
from utils.secret_target import SECRET_TARGET_MESSAGE, keeps_saved_secret, retarget_error
from utils.encryption import SecretUnreadable, decrypt_required
from models import db, SCEPRequest, SystemConfig, CA
from models.scep import auto_approve_blocked
from services.audit_service import AuditService
from services.settings_registry import SETTINGS, effective, stored_id
from utils.request_fields import (
    BOOL, OPTIONAL_ID, Body, accepts, nullable, text, whole_number)
from services.protocol_activity import protocol_activity
from services.policy_service import PolicyViolation
from services.ad_connector.renewal_identity import RenewalAccountGone, RenewalIdentityUnresolved
from datetime import datetime, timedelta, timezone
import secrets
import logging

logger = logging.getLogger(__name__)

bp = Blueprint('scep_v2', __name__)


def get_config(key, default=None):
    """Get config value from database"""
    config = SystemConfig.query.filter_by(key=key).first()
    return config.value if config else default


def set_config(key, value):
    """Set config value in database"""
    config = SystemConfig.query.filter_by(key=key).first()
    if config:
        config.value = str(value) if value is not None else None
    else:
        config = SystemConfig(key=key, value=str(value) if value is not None else None)
        db.session.add(config)


# Challenge validity bounds in hours (1 hour .. 30 days); the UI reads them from GET.
# Beyond 30 days it is no one-time enrollment secret any more
CHALLENGE_VALIDITY_HOURS = (SETTINGS['scep_challenge_validity'].minimum, SETTINGS['scep_challenge_validity'].maximum)


def _saved_scep_ca_id():
    """The numeric id of the saved SCEP CA; older installs may hold its refid."""
    value = get_config('scep_ca_id', '') or ''
    if value.isdigit():
        return stored_id(value)
    ca = CA.query.filter_by(refid=value).first() if value else None
    return ca.id if ca else None


CHALLENGE_REQUIRED = 'scep_challenge_required'


def _default_auto_approve_refusal(data):
    """400 when auto-approval turns on, or moves to another CA, where the CA has no challenge;
    an expired challenge is not checked here (it depends on the time, its state is shown)."""
    saved_auto = get_config('scep_auto_approve', 'false') == 'true'
    auto = bool(data['auto_approve']) if 'auto_approve' in data else saved_auto
    saved_ca = _saved_scep_ca_id()
    ca_id = saved_ca
    if 'ca_id' in data:
        try:
            ca_id = int(data['ca_id']) if data['ca_id'] else None
        except (TypeError, ValueError):
            return None  # refused below as an invalid ca_id
    if not auto or not ca_id or (saved_auto and ca_id == saved_ca):
        return None
    ca = db.session.get(CA, ca_id)
    if ca is None or not auto_approve_blocked(True, False, bool(get_config(f'scep_challenge_{ca_id}'))):
        return None
    return error_response(
        f'Auto-approval needs a challenge for the CA {ca.descr}: generate one under '
        'SCEP and MDM > Settings > Server Settings first.',
        400, details={'reason': CHALLENGE_REQUIRED, 'field': 'auto_approve', 'ca_id': ca_id})


def _profile_auto_approve_refusal(data, profile=None):
    """400 when a profile is created, or its auto-approval, Intune or challenge changed, into
    auto-approval with no challenge and no Intune; a profile already so stays saveable."""
    def resulting(key, saved):
        return bool(data[key]) if key in data else saved
    auto = resulting('auto_approve', bool(profile and profile.auto_approve))
    intune = resulting('intune_enabled', bool(profile and profile.intune_enabled))
    saved_challenge = bool(profile and profile.challenge_password)
    challenge = (bool((data.get('challenge_password') or '').strip()) if 'challenge_password' in data
                 else saved_challenge)
    changed = (profile is None or auto != bool(profile.auto_approve)
               or intune != bool(profile.intune_enabled) or challenge != saved_challenge)
    if not changed or not auto_approve_blocked(auto, intune, challenge):
        return None
    return error_response(
        'Auto-approval needs a challenge password: set one, or turn auto-approval off so that '
        'requests wait for manual approval.', 400,
        details={'reason': CHALLENGE_REQUIRED, 'field': 'challenge_password'})


@bp.route('/api/v2/scep/config', methods=['GET'])
@require_auth(['read:scep'])
def get_scep_config():
    """Get SCEP configuration from database"""
    from services.scep.scep_service import _scep_allow_no_challenge
    ca_id = _saved_scep_ca_id()
    ca = db.session.get(CA, ca_id) if ca_id else None
    auto_approve = get_config('scep_auto_approve', 'false') == 'true'
    return success_response(data={
        'enabled': get_config('scep_enabled', 'true') == 'true',
        'ca_id': ca_id,
        'ca_name': ca and (ca.descr or ca.common_name),
        'auto_approve': auto_approve,
        # Saved before the check (or restored): every new enrollment is refused, shown not rewritten
        'auto_approve_blocked': bool(ca_id) and auto_approve_blocked(
            auto_approve, False, bool(get_config(f'scep_challenge_{ca_id}'))),
        'no_challenge_allowed': _scep_allow_no_challenge(),
        'challenge_validity': effective('scep_challenge_validity'),
        'challenge_validity_range': list(CHALLENGE_VALIDITY_HOURS),
        'enforce_signing_time': get_config('scep_enforce_signing_time', 'false') == 'true',
        'time_skew_minutes': effective('scep_time_skew_minutes'),
        'getcacert_chain': get_config('scep_getcacert_chain', 'false') == 'true',
        'plain_http': get_config('scep_plain_http', 'false') == 'true',
    })


@bp.route('/api/v2/scep/config', methods=['PATCH'])
@require_auth(['write:scep'])
@accepts(Body({
    **{key: BOOL for key in ('enabled', 'auto_approve', 'enforce_signing_time', 'getcacert_chain', 'plain_http')},
    'ca_id': OPTIONAL_ID, 'challenge_validity': SETTINGS['scep_challenge_validity'].written_as(),
    'time_skew_minutes': SETTINGS['scep_time_skew_minutes'].written_as(),
}, read_only=('ca_name', 'auto_approve_blocked', 'no_challenge_allowed', 'challenge_validity_range')))
def update_scep_config():
    """Update SCEP configuration in database"""
    data = request.json or {}
    refused = _default_auto_approve_refusal(data)
    if refused:
        return refused

    if 'enabled' in data:
        set_config('scep_enabled', 'true' if data['enabled'] else 'false')
    if 'ca_id' in data:
        # Validate CA exists if a non-empty ID was provided
        if data['ca_id']:
            try:
                ca_id_int = int(data['ca_id'])
            except (TypeError, ValueError):
                return error_response('Invalid ca_id', 400)
            ca = db.session.get(CA, ca_id_int)
            if not ca:
                return error_response('CA not found', 404)
            # The saved CA stays saveable so the other settings never hinge on it (#426)
            if get_config('scep_ca_id', '') not in (str(ca_id_int), ca.refid):
                problem = scep_ca_problem(ca)
                if problem:
                    return error_response(problem, 400)
            set_config('scep_ca_id', str(ca_id_int))
        else:
            set_config('scep_ca_id', '')
    if 'auto_approve' in data:
        set_config('scep_auto_approve', 'true' if data['auto_approve'] else 'false')
    if 'challenge_validity' in data:
        set_config('scep_challenge_validity', str(whole_number(data['challenge_validity'])))
    if 'enforce_signing_time' in data:
        set_config('scep_enforce_signing_time',
                   'true' if data['enforce_signing_time'] else 'false')
    if 'time_skew_minutes' in data:
        set_config('scep_time_skew_minutes', str(whole_number(data['time_skew_minutes'])))
    if 'getcacert_chain' in data:
        set_config('scep_getcacert_chain',
                   'true' if data['getcacert_chain'] else 'false')
    if 'plain_http' in data:
        set_config('scep_plain_http', 'true' if data['plain_http'] else 'false')
    
    ok, _err = safe_commit(logger, "Failed to update SCEP configuration")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='scep_config_update',
        resource_type='scep',
        resource_name='SCEP Configuration',
        details='Updated SCEP configuration',
        success=True
    )
    
    return success_response(message='SCEP configuration saved')


@bp.route('/api/v2/scep/requests', methods=['GET'])
@require_auth(['read:scep'])
def list_scep_requests():
    """List SCEP certificate requests, newest first by default, paged and sorted."""
    from utils.pagination import parse_request_pagination, paginate, parse_request_sort, rank_of
    page, per_page = parse_request_pagination(default_per_page=50)
    sort = parse_request_sort({
        'created_at': SCEPRequest.created_at,
        'status': rank_of(SCEPRequest.status, ('pending', 'approved', 'rejected')),
        'subject': SCEPRequest.subject,
        'transaction_id': SCEPRequest.transaction_id,
        'client_ip': SCEPRequest.client_ip,
    }, ('created_at', 'desc'), tiebreak=SCEPRequest.id)
    from utils.cert_status import (
        SCEP_REQUEST_STATUS_FILTERS, normalize_status_filters, unknown_status_message)
    statuses, unknown = normalize_status_filters(
        [v for v in request.args.getlist('status') if v], SCEP_REQUEST_STATUS_FILTERS)
    if unknown:
        return error_response(unknown_status_message(unknown, SCEP_REQUEST_STATUS_FILTERS), 400)
    search = request.args.get('search', '').strip()
    query = SCEPRequest.query

    if statuses:
        query = query.filter(SCEPRequest.status.in_(statuses))
    if search:
        safe = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        pattern = f'%{safe}%'
        query = query.filter(db.or_(
            SCEPRequest.subject.ilike(pattern, escape='\\'),
            SCEPRequest.transaction_id.ilike(pattern, escape='\\'),
            SCEPRequest.client_ip.ilike(pattern, escape='\\')))

    query = query.order_by(*sort.clauses)
    result = paginate(query, page, per_page)
    return success_response(data=_as_shown(result['items']), meta=result['meta'])


@bp.route('/api/v2/scep/requests/<int:request_id>', methods=['GET'])
@require_auth(['read:scep'])
def get_scep_request(request_id):
    """One SCEP request, whatever its age (the list holds only the latest), with the terms of the certificate
    approving it would issue while it waits; one a policy holds has them on its approval request."""
    scep_req = db.session.get(SCEPRequest, request_id)
    if not scep_req:
        return error_response('Request not found', 404)
    outcome = _terms_read(request_id) if _held_by_policy(scep_req) is None else None
    scep_req = db.session.get(SCEPRequest, request_id)
    if scep_req is None:
        return error_response('Request not found', 404)
    return success_response(data={**_as_shown([scep_req])[0], 'terms': outcome.terms if outcome else None,
                                  'terms_error': outcome.error if outcome else None})


def _terms_read(request_id):
    """What approving the request would issue now (``services.approval_terms``), None once decided."""
    from services import approval_terms

    def issue():
        scep_req = db.session.get(SCEPRequest, request_id)
        try:
            _issuing_service(scep_req).approve_request(scep_req.transaction_id, 'reading')
        except (LookupError, RenewalAccountGone) as e:
            raise ValueError(str(e)) from e
    scep_req = db.session.get(SCEPRequest, request_id)
    if scep_req is None or scep_req.status != 'pending':
        return None
    return approval_terms.rehearse_issuance(
        f'SCEP request {request_id}', lambda: CA.query.filter_by(refid=scep_req.ca_refid).first(), issue, given_key=True)


def _as_shown(rows):
    """*rows* serialized with every name they ask for and, while one is held, the policy that holds it."""
    from services.approval_names import request_names
    from services.scep.approval import holding_approvals
    held = holding_approvals(rows)
    return [{**row.to_dict(), 'names': request_names(row.csr), 'held_by': held.get(row.id)} for row in rows]


def _issuing_service(scep_req):
    """The service that issues for a stored request: with the template of
    the profile the request came through (its validity and key usages
    govern, as on auto-approval), the CA defaults for the global endpoint.
    A profile disabled meanwhile still governs the requests it received:
    the operator approving is the authority here. Raises LookupError when
    that profile or its template no longer exists."""
    from services.scep.scep_service import SCEPService
    template = None
    if scep_req.profile_id:
        from models.scep import ScepProfile
        profile = db.session.get(ScepProfile, scep_req.profile_id)
        if profile is None:
            raise LookupError('The SCEP profile this request came through no longer exists')
        if profile.template_id:
            from models import CertificateTemplate
            template = db.session.get(CertificateTemplate, profile.template_id)
            if template is None:
                raise LookupError('The template bound to the SCEP profile no longer exists')
    return SCEPService(ca_refid=scep_req.ca_refid, template=template, profile_id=scep_req.profile_id)


def _held_by_policy(scep_req):
    """The pending approval request a policy holds *scep_req* with, else None."""
    from services.scep.approval import linked_approval
    return linked_approval(scep_req)


def _vote_on_held(approval, vote):
    """A request a policy holds is decided in the approval queue: a vote cast
    here is recorded there, under the same rules (group, own request, one
    vote per approver), so the two queues never disagree."""
    from auth.unified import has_permission
    if not has_permission('write:approvals', getattr(g, 'permissions', None) or []):
        return error_response(
            f'This request is held for approval by policy (request #{approval.id}): '
            'deciding it requires the write:approvals permission', 403)
    return vote()


def _close_refused(request_id, username, reason):
    # Read again after the rollback: the request may be gone or decided meanwhile
    scep_req = lock_pending(SCEPRequest, request_id)
    if scep_req is None:
        return error_response('SCEP request not found', 404)
    if scep_req.status != 'pending':
        return error_response('SCEP request is no longer pending', 400)
    scep_req.status = 'rejected'
    scep_req.rejection_reason = reason[:255]
    scep_req.approved_by = username
    scep_req.approved_at = datetime.now(timezone.utc)
    ok, _err = safe_commit(logger, "Failed to close SCEP request")
    if not ok:
        return _err
    AuditService.log_action(
        action='scep_reject', resource_type='scep_request', resource_id=str(request_id),
        resource_name=f'SCEP request {request_id}',
        details=f'SCEP request {request_id} closed on approval: {reason}', success=False)
    return error_response(reason, 400)


@bp.route('/api/v2/scep/<int:request_id>/approve', methods=['POST'])
@require_auth(['write:scep'])
def approve_scep_request(request_id):
    """Approve SCEP request. ``terms_digest`` (optional): the terms the approver read, empty when they could
    not be told; the CA signs nothing but what its reading here gives"""
    scep_req = db.session.get(SCEPRequest, request_id)
    if not scep_req:
        return error_response('Request not found', 404)
        
    if scep_req.status != 'pending':
        return error_response(f'Request is already {scep_req.status}', 400)

    # Use the authenticated user's identity. Never default to 'admin' — that
    # silently impersonates the superuser in audit if the auth context is
    # somehow missing.
    if not (hasattr(g, 'current_user') and g.current_user):
        return error_response('Authentication context required', 401)
    username = g.current_user.username
    comment, refused = optional_json_text('comment')
    if refused:
        return refused
    as_read, refused = optional_json_text('terms_digest', absent=None)
    if refused:
        return refused
    held = _held_by_policy(scep_req)
    if held is not None:
        from api.v2.policies import approve_approval_request
        return _vote_on_held(held, lambda: approve_approval_request(held.id, comment or None, as_read))
    from services.protocol_approval import directory_asked
    # As for an approval, the directory answers before the request is held
    with directory_asked(None, lambda: _terms_read(request_id)) as outcome:
        return _issue_as_read(request_id, username, outcome, as_read)


def _issue_as_read(request_id, username, outcome, as_read):
    from api.v2.policies import refused_as_not_read, terms_changed
    from services import approval_terms
    outcome = outcome or approval_terms.Outcome()
    if as_read is not None and outcome.digest and as_read != outcome.digest:
        return terms_changed([])
    scep_req = db.session.get(SCEPRequest, request_id)
    if scep_req is None or scep_req.status != 'pending':
        return error_response('SCEP request is no longer pending', 400)
    # Approving means issuing: the client polls for the certificate, and a
    # request flipped to "approved" without one stayed PENDING for it forever
    try:
        with approval_terms.signing_only(outcome):
            cert_refid = _issuing_service(scep_req).approve_request(
                scep_req.transaction_id, username,
            )
    except NotAsRead as e:
        db.session.rollback()
        return refused_as_not_read(outcome, e.certificate, 'scep_request', request_id, f'SCEP request {request_id}',
                                   'scep_approve', username)
    except LookupError as e:
        # The profile or template the request was made under is gone
        db.session.rollback()
        logger.warning(f"SCEP approve: request {request_id} cannot be issued: {e}")
        return error_response(str(e), 409)
    except PolicyViolation as e:
        db.session.rollback()
        return error_response(f'Policy violation: {e}', 400)
    except SubjectTaken as e:
        # The approver reads the serial; the request stays pending until rejected
        return error_response(f'{e.audited[:1].upper()}{e.audited[1:]}, issued by this CA to another entity', 409)
    except RenewalIdentityUnresolved as e:
        # The directory did not answer: the same approval may pass later
        db.session.rollback()
        return error_response(str(e), 503)
    except RenewalAccountGone as e:
        # The renewed certificate's account is gone for good: closed, as from the approvals queue
        db.session.rollback()
        return _close_refused(request_id, username, str(e))
    except ValueError as e:
        # The CA refused (offline, revoked, outside its signing window, name
        # constraints...): the approver needs the reason
        db.session.rollback()
        logger.warning(f"SCEP approve: issuance refused for request {request_id}: {e}")
        from services.cabf.errors import CabfRefused, PROBLEM_TYPE as CABF_PROBLEM
        if isinstance(e, CabfRefused):
            # Each violation, as the direct routes name them (#483)
            return error_response(str(e), 409, details=e.as_details(), problem_type=CABF_PROBLEM)
        from services import compromised_keys
        if isinstance(e, compromised_keys.CompromisedKey):
            return error_response(compromised_keys.told(e), 409, details=compromised_keys.named(e),
                                  problem_type=compromised_keys.PROBLEM_TYPE)
        return error_response(str(e), 409)
    except Exception as e:
        logger.error(f"SCEP approve: issuance failed for request {request_id}: {e}", exc_info=True)
        db.session.rollback()
        return error_response(outcome.error or 'Failed to issue the certificate for this request', 500)
    if not cert_refid:
        db.session.rollback()
        return error_response('Failed to issue the certificate for this request', 500)
    db.session.refresh(scep_req)
    try:
        from models import Certificate as _Certificate
        from services.webhook_service import emit_cert_issued, emit_cert_renewed
        issued = _Certificate.query.filter_by(refid=cert_refid).first()
        if issued is not None:
            # A RenewalReq is a renewal, as on auto-approval
            emit = emit_cert_renewed if scep_req.renewal_of else emit_cert_issued
            emit(issued.to_dict(), ca_refid=issued.caref)
    except Exception as e:
        logger.error(f"Webhook emit (SCEP approval) failed: {e}")
    
    AuditService.log_action(
        action='scep_approve',
        resource_type='scep_request',
        resource_id=str(request_id),
        resource_name=f'SCEP request {request_id}',
        details=f'Approved SCEP request {request_id}',
        success=True
    )
    
    return success_response(
        data=scep_req.to_dict(),
        message='SCEP request approved'
    )


@bp.route('/api/v2/scep/<int:request_id>/reject', methods=['POST'])
@require_auth(['write:scep'])
def reject_scep_request(request_id):
    """Reject SCEP request"""
    reason, refused = optional_json_text('reason')
    if refused:
        return refused
    reason = reason or 'Rejected by admin'

    scep_req = db.session.get(SCEPRequest, request_id)
    if not scep_req:
        return error_response('Request not found', 404)
        
    if scep_req.status != 'pending':
        return error_response(f'Request is already {scep_req.status}', 400)

    if not (hasattr(g, 'current_user') and g.current_user):
        return error_response('Authentication context required', 401)
    username = g.current_user.username
    held = _held_by_policy(scep_req)
    if held is not None:
        from api.v2.policies import reject_approval_request
        return _vote_on_held(held, lambda: reject_approval_request(held.id, reason))

    scep_req = lock_pending(SCEPRequest, request_id)
    if scep_req is None or scep_req.status != 'pending':
        return error_response('SCEP request is no longer pending', 409)
    scep_req.status = 'rejected'
    scep_req.rejection_reason = reason
    scep_req.approved_by = username
    scep_req.approved_at = datetime.now(timezone.utc)
    
    ok, _err = safe_commit(logger, "Failed to reject SCEP request")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='scep_reject',
        resource_type='scep_request',
        resource_id=str(request_id),
        resource_name=f'SCEP request {request_id}',
        details=f'Rejected SCEP request {request_id}: {reason}',
        success=True
    )
    
    return success_response(
        data=scep_req.to_dict(),
        message='SCEP request rejected'
    )


@bp.route('/api/v2/scep/stats', methods=['GET'])
@require_auth(['read:scep'])
def get_scep_stats():
    """Get SCEP statistics"""
    total = SCEPRequest.query.count()
    pending = SCEPRequest.query.filter_by(status='pending').count()
    approved = SCEPRequest.query.filter_by(status='approved').count()
    rejected = SCEPRequest.query.filter_by(status='rejected').count()
    
    return success_response(data={
        'total': total,
        'pending': pending,
        'approved': approved,
        'rejected': rejected,
        **protocol_activity('scep'),
    })


def _challenge_validity_hours():
    return effective('scep_challenge_validity')


def _parse_stamp(raw):
    """The UTC generation time of a challenge, or None when it has no readable stamp."""
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def challenge_age_state(ca_id):
    """Return ``(challenge, expired, expires_at)`` for a CA's SCEP challenge.

    ``scep_challenge_validity`` (hours) bounds how long a generated challenge
    stays usable. Challenges created before this was enforced carry no
    timestamp: they are stamped on first inspection rather than expired on the
    spot, so upgrading does not lock out an already-deployed fleet — they then
    expire normally one validity window later.
    """
    challenge = get_config(f'scep_challenge_{ca_id}')
    if not challenge:
        return None, False, None

    validity_hours = _challenge_validity_hours()
    stamp_key = f'scep_challenge_{ca_id}_generated_at'
    generated_at = _parse_stamp(get_config(stamp_key))

    if generated_at is None:
        # Legacy challenge: adopt it now instead of failing every enrollment.
        generated_at = datetime.now(timezone.utc)
        set_config(stamp_key, generated_at.isoformat())
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()

    expires_at = generated_at + timedelta(hours=validity_hours)
    return challenge, datetime.now(timezone.utc) >= expires_at, expires_at


@bp.route('/api/v2/scep/challenges', methods=['GET'])
@require_auth(['read:scep'])
def list_challenge_states():
    """The state of each CA's challenge: set or not, generated and expiry times.

    Never the secret, so no audited read; a challenge without its stamp is
    listed as it is (no age) rather than stamped by a read-only listing.
    """
    ca_ids = [row.id for row in db.session.query(CA.id).order_by(CA.id).all()]
    keys = [f'scep_challenge_{i}' for i in ca_ids] + [f'scep_challenge_{i}_generated_at' for i in ca_ids]
    stored = {}
    for start in range(0, len(keys), 500):
        for row in SystemConfig.query.filter(SystemConfig.key.in_(keys[start:start + 500])).all():
            stored[row.key] = row.value
    validity = timedelta(hours=_challenge_validity_hours())
    now = datetime.now(timezone.utc)
    states = []
    for ca_id in ca_ids:
        configured = bool(stored.get(f'scep_challenge_{ca_id}'))
        generated_at = _parse_stamp(stored.get(f'scep_challenge_{ca_id}_generated_at')) if configured else None
        expires_at = generated_at + validity if generated_at else None
        states.append({
            'ca_id': ca_id,
            'configured': configured,
            'expired': bool(expires_at and now >= expires_at),
            'generated_at': generated_at.isoformat() if generated_at else None,
            'expires_at': expires_at.isoformat() if expires_at else None,
        })
    return success_response(data=states)


@bp.route('/api/v2/scep/challenge/<int:ca_id>', methods=['GET'])
@require_auth(['write:scep'])
def get_challenge_password(ca_id):
    """Get challenge password for a CA.

    The challenge password is a shared secret that grants the ability to
    enroll certificates against this CA via SCEP. Possessing it is
    operationally equivalent to write access — viewers MUST NOT be able to
    read it. Gated behind ``write:scep`` and audited as a sensitive read.
    """
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    challenge, expired, expires_at = challenge_age_state(ca_id)

    AuditService.log_action(
        action='scep_challenge_read',
        resource_type='scep',
        resource_id=str(ca_id),
        resource_name=ca.descr,
        details=f'Read SCEP challenge password for CA: {ca.descr}',
        success=True,
    )

    return success_response(data={
        'ca_id': ca_id,
        'challenge': challenge or 'Not configured',
        'expired': expired,
        'expires_at': expires_at.isoformat() if expires_at else None,
    })


@bp.route('/api/v2/scep/challenge/<int:ca_id>/regenerate', methods=['POST'])
@require_auth(['write:scep'])
def regenerate_challenge_password(ca_id):
    """Regenerate challenge password for a CA"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    
    # Generate a secure random challenge password
    new_challenge = secrets.token_urlsafe(24)
    set_config(f'scep_challenge_{ca_id}', new_challenge)
    # Stamp the generation time so `scep_challenge_validity` can expire it.
    set_config(f'scep_challenge_{ca_id}_generated_at',
               datetime.now(timezone.utc).isoformat())
    ok, _err = safe_commit(logger, "Failed to regenerate SCEP challenge")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='scep_challenge_regenerate',
        resource_type='scep',
        resource_id=str(ca_id),
        resource_name=ca.descr,
        details=f'Regenerated SCEP challenge password for CA: {ca.descr}',
        success=True
    )
    
    return success_response(
        data={'challenge': new_challenge},
        message='Challenge password regenerated'
    )



# ============ SCEP Profiles (issue #228) ============

import re as _re

_SLUG_REGEX = _re.compile(r'^[a-z0-9][a-z0-9-]{0,62}[a-z0-9]$|^[a-z0-9]$')


def _slugify(name):
    slug = _re.sub(r'[^a-z0-9-]+', '-', (name or '').lower()).strip('-')
    return slug[:64].rstrip('-')


def _validate_profile_payload(data, *, partial=False, profile_id=None):
    """Validate/normalize a profile payload. Returns (ok, err)."""
    from models import ScepProfile, CertificateTemplate

    if not partial or 'name' in data:
        name = (data.get('name') or '').strip()
        if not name:
            return False, 'Profile name is required'
        if len(name) > 100:
            return False, 'Profile name too long (max 100)'
        clash = ScepProfile.query.filter_by(name=name).first()
        if clash and clash.id != profile_id:
            return False, 'Profile name already exists'
        data['name'] = name

    if 'url_slug' in data or not partial:
        slug = (data.get('url_slug') or '').strip().lower()
        if not slug:
            slug = _slugify(data.get('name', ''))
        if not slug or not _SLUG_REGEX.match(slug):
            return False, ('url_slug must be 1-64 lowercase letters, digits '
                           'or hyphens (no leading/trailing hyphen)')
        clash = ScepProfile.query.filter_by(url_slug=slug).first()
        if clash and clash.id != profile_id:
            return False, 'url_slug already in use'
        data['url_slug'] = slug

    if not partial or 'ca_id' in data or 'ca_refid' in data:
        ca = None
        if data.get('ca_refid'):
            ca = CA.query.filter_by(refid=str(data['ca_refid'])).first()
        elif data.get('ca_id'):
            ca = db.session.get(CA, data['ca_id'])
        if not ca:
            return False, 'CA not found'
        saved = db.session.get(ScepProfile, profile_id) if profile_id else None
        # The CA a profile is already bound to stays saveable, as for the default CA (#426)
        if not (saved is not None and saved.ca_refid == ca.refid):
            problem = scep_ca_problem(ca)
            if problem:
                return False, problem
        data['ca_refid'] = ca.refid

    template_ref = data.get('template_id') if 'template_id' in data else None
    if 'template_id' not in data and partial and profile_id and 'intune_enabled' in data:
        # Turning Intune validation off re-validates the bound template
        # (Smartcard Logon is only tolerated with it)
        saved_profile = db.session.get(ScepProfile, profile_id)
        template_ref = saved_profile.template_id if saved_profile else None
    if template_ref:
        tpl = db.session.get(CertificateTemplate, template_ref)
        if not tpl:
            return False, 'Template not found'
        if tpl.template_type == 'ca':
            return False, 'CA templates cannot be used for SCEP profiles'
        from utils.no_expiry import protocol_template_refusal
        if protocol_template_refusal(tpl):
            return False, protocol_template_refusal(tpl)
        # A disabled template cannot be newly bound; an existing binding stays
        saved_tpl = getattr(db.session.get(ScepProfile, profile_id), 'template_id', None) if profile_id else None
        if not tpl.is_active and 'template_id' in data and tpl.id != saved_tpl:
            return False, f"Template '{tpl.name}' is disabled"
        # Same rule as ACME profiles: a template must not hand a SCEP
        # enrollee (a challenge password, at most an Intune check) an EKU
        # that grants authority over the PKI or an identity of its choosing
        from services.template_service import template_extensions
        from utils.eku_validation import PROTOCOL_UNBINDABLE_EKU_OIDS, normalize_extra_ekus
        ekus = template_extensions(tpl).get('extended_key_usage')
        if isinstance(ekus, list) and ekus:
            oids, err = normalize_extra_ekus(ekus)
            if err:
                return False, f'Template has invalid EKUs: {err}'
            # Smartcard Logon is tolerated when Intune validates the
            # requester (resulting state of the profile)
            saved = db.session.get(ScepProfile, profile_id) if (partial and profile_id) else None
            intune_on = (bool(data.get('intune_enabled')) if 'intune_enabled' in data
                         else bool(saved and saved.intune_enabled))
            tolerated = {'1.3.6.1.4.1.311.20.2.2'} if intune_on else set()
            refused = sorted((set(oids) & PROTOCOL_UNBINDABLE_EKU_OIDS) - tolerated)
            if refused:
                return False, (
                    f"Template EKU {', '.join(refused)} cannot be issued over SCEP"
                    + ('' if intune_on else ' (Smartcard Logon requires Intune validation)')
                )

    saved = db.session.get(ScepProfile, profile_id) if profile_id else None
    bound = saved.intune_app if saved is not None else None
    if bound is not None and 'intune_app_id' not in data and _moves_bound_secret(data, bound):
        return False, SECRET_TARGET_MESSAGE

    # Intune SCEP challenge validation (issue #228 part 2): validate against
    # the RESULTING state, not just what this payload touches — a partial
    # PATCH that only flips intune_enabled=True must still be checked against
    # whatever auto_approve/tenant/client already exist on the row.
    if 'intune_enabled' in data or 'auto_approve' in data or not partial:
        existing = db.session.get(ScepProfile, profile_id) if (partial and profile_id) else None
        resulting_intune_enabled = (
            bool(data['intune_enabled']) if 'intune_enabled' in data
            else bool(existing.intune_enabled) if existing else False
        )
        resulting_auto_approve = (
            bool(data['auto_approve']) if 'auto_approve' in data
            else bool(existing.auto_approve) if existing else bool(data.get('auto_approve', False))
        )
        if resulting_intune_enabled and not resulting_auto_approve:
            return False, ('Intune SCEP challenge validation requires auto-approve. '
                            'Intune expects a synchronous validate-then-issue '
                            'response, not a manual approval queue')
        if resulting_intune_enabled:
            try:
                app, err = _intune_app_for(data, existing, dry_run=True)
            except IntuneAppConflict as conflict:
                return False, (str(conflict), 409)
            if err:
                return False, err

    return True, None


class IntuneAppConflict(Exception):
    """The pre-092 trio names credentials that clash with a registration on
    file: answered 409, never a silent overwrite nor a duplicate."""


def _moves_bound_secret(data, bound):
    """True when the pre-092 trio moves the bound app's saved secret to another tenant or client."""
    tenant = (data.get('intune_tenant_id') or '').strip() or bound.tenant_id
    client = (data.get('intune_client_id') or '').strip() or bound.client_id
    return bool(retarget_error({'tenant_id': bound.tenant_id, 'client_id': bound.client_id},
                               {'tenant_id': tenant, 'client_id': client},
                               keeps_saved_secret(data, 'intune_client_secret', bound.client_secret)))


def _intune_app_for(data, existing, dry_run=False):
    """The app registration a profile payload names: `intune_app_id`, or the
    pre-092 trio (tenant, client, secret) which finds or creates an app named
    after the profile. Returns (app, error); `dry_run` only validates. Raises
    IntuneAppConflict when the trio contradicts a registration on file."""
    from models import IntuneApp
    if 'intune_app_id' in data:
        app_id = data.get('intune_app_id')
        if not app_id:
            return None, 'Intune SCEP challenge validation requires an app registration'
        app = db.session.get(IntuneApp, app_id)
        if app is None:
            return None, 'Intune app registration not found'
        return app, None
    tenant = (data.get('intune_tenant_id') or '').strip()
    client = (data.get('intune_client_id') or '').strip()
    secret = (data.get('intune_client_secret') or '').strip()
    bound = existing.intune_app if existing is not None else None
    if not any((tenant, client, secret)):
        if bound is not None:
            return bound, None
        return None, 'Intune SCEP challenge validation requires an app registration'
    if bound is not None:
        # The pre-092 PATCH edited the profile's own credentials: it now edits
        # the app the profile is bound to, fields left out keep their value
        tenant, client = tenant or bound.tenant_id, client or bound.client_id
        if dry_run:
            return bound, None
        from utils.encryption import encrypt_value
        bound.tenant_id, bound.client_id = tenant, client
        if secret:
            bound.client_secret = encrypt_value(secret)
        return bound, None
    if not tenant or not client:
        return None, 'Intune SCEP challenge validation requires a tenant ID and client ID'
    candidates = IntuneApp.query.filter_by(tenant_id=tenant, client_id=client).all()
    if secret:
        app = next((c for c in candidates if c.decrypted_secret() == secret), None)
        if app is None and candidates:
            raise IntuneAppConflict(
                f"An app registration for this tenant and client ID already exists "
                f"({candidates[0].name}) with a different secret: pick it with "
                f"intune_app_id, or update its secret under SCEP > Intune app registrations")
    elif len(candidates) > 1:
        raise IntuneAppConflict(
            "Several app registrations exist for this tenant and client ID: pick one "
            "with intune_app_id")
    else:
        app = candidates[0] if candidates else None
    if app is None and not secret:
        return None, 'Intune SCEP challenge validation requires a client secret'
    if dry_run:
        return app, None
    if app is None:
        from utils.encryption import encrypt_value
        wanted = (data.get('name') or (existing.name if existing else None) or 'Intune')[:100]
        name, n = wanted, 2
        while IntuneApp.query.filter_by(name=name).first() is not None:
            suffix = f' ({n})'
            name, n = wanted[:100 - len(suffix)] + suffix, n + 1
        app = IntuneApp(name=name, tenant_id=tenant, client_id=client,
                        client_secret=encrypt_value(secret),
                        created_by=getattr(g.current_user, 'username', None))
        db.session.add(app)
        db.session.flush()
    elif secret:
        from utils.encryption import encrypt_value
        app.client_secret = encrypt_value(secret)
    return app, None


def _profile_error(err):
    """A validation error is a message, or (message, status) for a 409."""
    if isinstance(err, tuple):
        return error_response(err[0], err[1])
    return error_response(err, 400)


# The first version whose nodes serve the RA: an older node in HA answers without it
RA_FROM = '3.7-dev'


def _ra_refused_by_cluster():
    """409 while another node older than 3.7 beats (it would ignore ra_enabled), else None."""
    from auth.api_key_networks import nodes_not_enforcing
    behind = nodes_not_enforcing(RA_FROM)
    if not behind:
        return None
    return error_response(
        'The RA certificate can be turned on only once every node runs 3.7 or later; still on an '
        f'older version: {", ".join(behind)}. Turn it on once the upgrade is complete.', 409,
        {'nodes': behind})


def _ra_refused_by_mode(ca_refid):
    """400 when the profile's CA is in CA/Browser Forum mode, which issues no RA certificate, else None."""
    ca = CA.query.filter_by(refid=ca_refid).first() if ca_refid else None
    if ca is None or not ca.cabf_mode:
        return None
    return error_response(
        f'BR 7.1.2: {ca.descr} is in CA/Browser Forum mode, and an RA certificate (Certificate Request Agent '
        'EKU) is no certificate profile of the Baseline Requirements: serve this profile without RA, or '
        'from a CA outside the mode', 400)


def _ra_unavailable(error):
    logger.warning(f'SCEP RA certificate not issued: {error}')
    # The cause alone: RaUnavailable already says the RA could not be issued
    return error_response(f'The RA certificate could not be issued: {error.__cause__ or error}', 503)


def _ra_certificate(profile, role):
    """What the profile's detail shows of its RA in *role*, or None. The pointer's serial must
    match: SQLite hands a deleted row's id to the next certificate."""
    from models import Certificate
    from models.scep_ra_cert import ScepRaCert
    from services.cert.issued_lookup import row_revoked
    from services.scep.ra_cert import SOURCE
    from utils.datetime_utils import utc_now, utc_isoformat
    link = ScepRaCert.query.filter_by(profile_id=profile.id, role=role).first()
    row = db.session.get(Certificate, link.certificate_id) if link is not None else None
    if row is None or row.source != SOURCE or row.serial_number != link.serial_number:
        return None
    status = ('revoked' if row_revoked(row)
              else 'expired' if row.valid_to is not None and row.valid_to <= utc_now() else 'valid')
    return {
        'id': row.id,
        'serial_number': row.serial_number,
        'subject': row.subject,
        'thumbprint_sha256': row.thumbprint_sha256,
        'thumbprint_sha1': row.thumbprint_sha1,
        'valid_from': utc_isoformat(row.valid_from),
        'valid_to': utc_isoformat(row.valid_to),
        'status': status,
    }


def _profile_dict(profile):
    """A profile as the API answers it: its fields, then its current and previous RA."""
    from models.scep_ra_cert import CURRENT, PREVIOUS
    data = profile.to_dict()
    data['ra_certificate'] = _ra_certificate(profile, CURRENT)
    data['previous_ra_certificate'] = _ra_certificate(profile, PREVIOUS)
    return data


def _apply_challenge(profile, raw_challenge):
    """Encrypt and store a challenge; blank clears it."""
    from utils.datetime_utils import utc_now
    if raw_challenge:
        try:
            from security.encryption import encrypt_text
            profile.challenge_password = encrypt_text(raw_challenge)
        except Exception:
            profile.challenge_password = raw_challenge
        profile.challenge_generated_at = utc_now()
    else:
        profile.challenge_password = None
        profile.challenge_generated_at = None


@bp.route('/api/v2/scep/profiles', methods=['GET'])
@require_auth(['read:scep'])
def list_scep_profiles():
    """List SCEP profiles (challenge secrets are never returned)."""
    from models import ScepProfile, CertificateTemplate
    profiles = ScepProfile.query.order_by(ScepProfile.name).all()
    ca_names = {c.refid: (c.descr or c.common_name) for c in CA.query.all()}
    tpl_names = {t.id: t.name for t in CertificateTemplate.query.all()}
    data = []
    for p in profiles:
        d = _profile_dict(p)
        d['ca_name'] = ca_names.get(p.ca_refid)
        d['template_name'] = tpl_names.get(p.template_id)
        data.append(d)
    return success_response(data=data)


_PROFILE_BODY = Body({
    'name': text(), 'url_slug': nullable(text()), 'description': nullable(text()), 'enabled': BOOL,
    'ca_id': OPTIONAL_ID, 'ca_refid': nullable(text()), 'template_id': OPTIONAL_ID, 'auto_approve': BOOL,
    'challenge_password': nullable(text(secret=True)), 'intune_enabled': BOOL, 'intune_app_id': OPTIONAL_ID,
    'intune_tenant_id': nullable(text()), 'intune_client_id': nullable(text()),
    'intune_client_secret': nullable(text(secret=True)), 'ra_enabled': BOOL,
}, read_only=(
    'id', 'challenge_set', 'challenge_generated_at', 'enrollment_blocked', 'intune_app_name',
    'intune_client_secret_set', 'intune_last_test_at', 'intune_last_test_result', 'created_at', 'created_by',
    'updated_at', 'updated_by', 'ra_certificate', 'previous_ra_certificate', 'ca_name', 'template_name'))


@bp.route('/api/v2/scep/profiles', methods=['POST'])
@require_auth(['write:scep'])
@accepts(_PROFILE_BODY)
def create_scep_profile():
    """Create a SCEP profile served at /scep/<url_slug>/pkiclient.exe."""
    from models import ScepProfile
    data = request.json or {}
    ok, err = _validate_profile_payload(data)
    if not ok:
        return _profile_error(err)
    refused = _profile_auto_approve_refusal(data)
    if refused:
        return refused
    with_ra = data.get('ra_enabled') is True
    if with_ra:
        refused = _ra_refused_by_mode(data.get('ca_refid')) or _ra_refused_by_cluster()
        if refused:
            return refused

    profile = ScepProfile(
        name=data['name'],
        url_slug=data['url_slug'],
        description=(data.get('description') or '')[:255],
        enabled=bool(data.get('enabled', True)),
        ca_refid=data['ca_refid'],
        template_id=data.get('template_id') or None,
        auto_approve=bool(data.get('auto_approve', False)),
        intune_enabled=bool(data.get('intune_enabled', False)),
        created_by=getattr(g.current_user, 'username', None),
    )
    _apply_challenge(profile, (data.get('challenge_password') or '').strip())
    new_app = None
    if profile.intune_enabled or data.get('intune_app_id'):
        try:
            known, _ = _intune_app_for(data, None, dry_run=True)
            app, err = _intune_app_for(data, None)
        except IntuneAppConflict as conflict:
            return error_response(str(conflict), 409)
        if err:
            return error_response(err, 400)
        profile.intune_app = app
        new_app = app.id if app is not None and known is None else None
    db.session.add(profile)
    ok, _err = safe_commit(logger, "Failed to create SCEP profile")
    if not ok:
        return _err

    if with_ra:
        # Issued before the profile is announced: an RA that cannot be issued leaves no profile
        from services.scep.ra_cert import RaUnavailable, ra_for_profile
        try:
            ra_for_profile(profile)
        except RaUnavailable as e:
            db.session.rollback()
            db.session.delete(db.session.get(ScepProfile, profile.id))
            if new_app is not None:  # created for this profile alone
                from models import IntuneApp
                db.session.delete(db.session.get(IntuneApp, new_app))
            safe_commit(logger, "Failed to drop the SCEP profile whose RA was not issued")
            return _ra_unavailable(e)
        profile.ra_enabled = True
        ok, _err = safe_commit(logger, "Failed to turn the RA certificate on")
        if not ok:
            return _err

    AuditService.log_action(
        action='scep_profile_create',
        resource_type='scep',
        resource_id=str(profile.id),
        resource_name=profile.name,
        details=f'Created SCEP profile {profile.name} (/scep/{profile.url_slug}/)'
                + (', RA certificate on' if with_ra else ''),
        success=True,
    )
    return success_response(data=_profile_dict(profile),
                            message='SCEP profile created')


def _patched_intune_app(data, profile, dry_run=False):
    """(whether the update sets the profile's app, error response or None, the app). Before the
    payload is applied, *dry_run* reads the Intune switch the update will leave."""
    intune_enabled = profile.intune_enabled
    if dry_run and 'intune_enabled' in data:
        intune_enabled = bool(data['intune_enabled'])
    names_app = any(key in data for key in (
        'intune_app_id', 'intune_tenant_id', 'intune_client_id', 'intune_client_secret'))
    if not (names_app or (intune_enabled and profile.intune_app is None)):
        return False, None, None
    if 'intune_app_id' in data and not data.get('intune_app_id') and not intune_enabled:
        return True, None, None
    try:
        app, err = _intune_app_for(data, profile, dry_run=dry_run)
    except IntuneAppConflict as conflict:
        return False, error_response(str(conflict), 409), None
    if err:
        return False, error_response(err, 400), None
    return True, None, app


@bp.route('/api/v2/scep/profiles/<int:profile_id>', methods=['PUT', 'PATCH'])
@require_auth(['write:scep'])
@accepts(_PROFILE_BODY)
def update_scep_profile(profile_id):
    from models import ScepProfile
    profile = db.session.get(ScepProfile, profile_id)
    if not profile:
        return error_response('Profile not found', 404)

    data = request.json or {}
    ok, err = _validate_profile_payload(data, partial=True, profile_id=profile_id)
    if not ok:
        return _profile_error(err)
    refused = _profile_auto_approve_refusal(data, profile)
    if refused:
        return refused

    ra_change = None
    if 'ra_enabled' in data and data['ra_enabled'] != bool(profile.ra_enabled):
        ra_change = 'on' if data['ra_enabled'] else 'off'
    if data.get('ra_enabled', profile.ra_enabled) is True:  # an RA the profile keeps or turns on
        refused = _ra_refused_by_mode(data.get('ca_refid', profile.ca_refid))
        if refused:
            return refused
    if ra_change == 'on':
        refused = _ra_refused_by_cluster()
        if refused:
            return refused
        # Issued once the rest is known to pass, for the name and CA the profile will have
        refused = _patched_intune_app(data, profile, dry_run=True)[1]
        if refused:
            return refused
        from types import SimpleNamespace
        from services.scep.ra_cert import RaUnavailable, ra_for_profile
        try:
            ra_for_profile(SimpleNamespace(id=profile.id, name=data.get('name', profile.name),
                                           ca_refid=data.get('ca_refid', profile.ca_refid)))
        except RaUnavailable as e:
            db.session.rollback()
            return _ra_unavailable(e)

    if 'name' in data:
        profile.name = data['name']
    if 'url_slug' in data:
        profile.url_slug = data['url_slug']
    if 'description' in data:
        profile.description = (data.get('description') or '')[:255]
    if 'enabled' in data:
        profile.enabled = bool(data['enabled'])
    if 'ca_refid' in data:
        profile.ca_refid = data['ca_refid']
    if 'template_id' in data:
        profile.template_id = data.get('template_id') or None
    if 'auto_approve' in data:
        profile.auto_approve = bool(data['auto_approve'])
    if 'challenge_password' in data:
        _apply_challenge(profile, (data.get('challenge_password') or '').strip())
    if 'intune_enabled' in data:
        profile.intune_enabled = bool(data['intune_enabled'])
    if ra_change:
        profile.ra_enabled = ra_change == 'on'
    changed, refused, app = _patched_intune_app(data, profile)
    if refused:
        return refused
    if changed:
        profile.intune_app = app
    profile.updated_by = getattr(g.current_user, 'username', None)

    ok, _err = safe_commit(logger, "Failed to update SCEP profile")
    if not ok:
        return _err

    AuditService.log_action(
        action='scep_profile_update',
        resource_type='scep',
        resource_id=str(profile.id),
        resource_name=profile.name,
        details=f'Updated SCEP profile {profile.name}'
                + (f', RA certificate turned {ra_change}' if ra_change else ''),
        success=True,
    )
    return success_response(data=_profile_dict(profile),
                            message='SCEP profile updated')


# ---- Intune app registrations (issue #358): defined once, picked per profile

def _test_intune_credentials(tenant_id, client_id, client_secret):
    """Token acquisition and service discovery only: no device, no CSR, no
    Intune challenge spent."""
    from services.scep.intune_client import IntuneScepClient
    try:
        IntuneScepClient(tenant_id=tenant_id, client_id=client_id,
                         client_secret=client_secret).test_connection()
        return {'success': True, 'message': 'Connected to Intune successfully'}
    except Exception as e:
        return {'success': False, 'message': str(e)}


def _record_intune_test(app, result):
    from utils.datetime_utils import utc_now
    app.last_test_at = utc_now()
    app.last_test_result = 'success' if result['success'] else f"failed: {result['message']}"
    safe_commit(logger, 'Failed to record Intune connection test result')


def _audit_intune_app(action, app, details):
    AuditService.log_action(
        action=action, resource_type='scep', resource_id=str(app.id),
        resource_name=app.name, details=details, success=True)


@bp.route('/api/v2/scep/intune-apps', methods=['GET'])
@require_auth(['read:scep'])
def list_intune_apps():
    """Every app registration, secrets never returned."""
    from models import IntuneApp
    apps = IntuneApp.query.order_by(IntuneApp.name).all()
    return success_response(data=[a.to_dict() for a in apps])


def _intune_app_payload(data, existing=None):
    name = (data.get('name') or (existing.name if existing else '')).strip()
    tenant = (data.get('tenant_id') if 'tenant_id' in data
              else (existing.tenant_id if existing else '')) or ''
    client = (data.get('client_id') if 'client_id' in data
              else (existing.client_id if existing else '')) or ''
    tenant, client = tenant.strip(), client.strip()
    if not name:
        return None, 'Name is required'
    if not tenant or not client:
        return None, 'Tenant ID and client ID are required'
    return {'name': name[:100], 'tenant_id': tenant[:255], 'client_id': client[:255]}, None


_INTUNE_APP_BODY = Body({
    'name': text(), 'tenant_id': text(), 'client_id': text(), 'client_secret': nullable(text(secret=True)),
}, read_only=(
    'id', 'client_secret_set', 'last_test_at', 'last_test_result', 'profile_count', 'profile_names',
    'created_at', 'created_by', 'updated_at', 'updated_by'))


@bp.route('/api/v2/scep/intune-apps', methods=['POST'])
@require_auth(['write:scep'])
@accepts(_INTUNE_APP_BODY)
def create_intune_app():
    from models import IntuneApp
    from utils.encryption import encrypt_value
    data = request.json or {}
    fields, err = _intune_app_payload(data)
    if err:
        return error_response(err, 400)
    secret = (data.get('client_secret') or '').strip()
    if not secret:
        return error_response('Client secret is required', 400)
    if IntuneApp.query.filter_by(name=fields['name']).first():
        return error_response('An app registration with this name already exists', 409)
    twin = IntuneApp.query.filter_by(tenant_id=fields['tenant_id'],
                                     client_id=fields['client_id']).first()
    if twin:
        return error_response(
            f'An app registration for this tenant and client ID already exists: {twin.name}', 409)
    app = IntuneApp(**fields, client_secret=encrypt_value(secret),
                    created_by=getattr(g.current_user, 'username', None))
    db.session.add(app)
    ok, _err = safe_commit(logger, 'Failed to create Intune app registration')
    if not ok:
        return _err
    _audit_intune_app('intune_app_create', app,
                      f'Created Intune app registration {app.name} (tenant {app.tenant_id})')
    return success_response(data=app.to_dict(), message='Intune app registration created')


@bp.route('/api/v2/scep/intune-apps/<int:app_id>', methods=['PUT', 'PATCH'])
@require_auth(['write:scep'])
@accepts(_INTUNE_APP_BODY)
def update_intune_app(app_id):
    from models import IntuneApp
    from utils.encryption import encrypt_value
    app = db.session.get(IntuneApp, app_id)
    if not app:
        return error_response('Intune app registration not found', 404)
    data = request.json or {}
    fields, err = _intune_app_payload(data, app)
    if err:
        return error_response(err, 400)
    clash = IntuneApp.query.filter(IntuneApp.name == fields['name'], IntuneApp.id != app.id).first()
    if clash:
        return error_response('An app registration with this name already exists', 409)
    twin = IntuneApp.query.filter(IntuneApp.tenant_id == fields['tenant_id'],
                                  IntuneApp.client_id == fields['client_id'],
                                  IntuneApp.id != app.id).first()
    if twin and (fields['tenant_id'], fields['client_id']) != (app.tenant_id, app.client_id):
        return error_response(
            f'An app registration for this tenant and client ID already exists: {twin.name}', 409)
    err = retarget_error({'tenant_id': app.tenant_id, 'client_id': app.client_id}, fields,
                         keeps_saved_secret(data, 'client_secret', app.client_secret))
    if err:
        return err
    changed = [key for key, value in fields.items() if getattr(app, key) != value]
    for key, value in fields.items():
        setattr(app, key, value)
    # A blank secret leaves the stored one alone: the masked field never
    # round-trips the real value back to the form
    secret = (data.get('client_secret') or '').strip()
    if secret:
        app.client_secret = encrypt_value(secret)
        changed.append('client_secret')
    app.updated_by = getattr(g.current_user, 'username', None)
    ok, _err = safe_commit(logger, 'Failed to update Intune app registration')
    if not ok:
        return _err
    _audit_intune_app('intune_app_update', app,
                      f"Updated Intune app registration {app.name}; changed fields: "
                      f"{', '.join(changed) if changed else 'none'}")
    return success_response(data=app.to_dict(), message='Intune app registration updated')


@bp.route('/api/v2/scep/intune-apps/<int:app_id>', methods=['DELETE'])
@require_auth(['write:scep'])
def delete_intune_app(app_id):
    from models import IntuneApp
    from services.deletion_blockers import first_blocker, intune_app_deletion_blockers
    app = db.session.get(IntuneApp, app_id)
    if not app:
        return error_response('Intune app registration not found', 404)
    blocker = first_blocker(intune_app_deletion_blockers(app))
    if blocker:
        return error_response(blocker.message, blocker.status)
    name = app.name
    try:
        db.session.delete(app)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to delete Intune app registration: {e}')
        return error_response('Failed to delete Intune app registration', 500)
    AuditService.log_action(
        action='intune_app_delete', resource_type='scep', resource_id=str(app_id),
        resource_name=name, details=f'Deleted Intune app registration {name}', success=True)
    return success_response(message='Intune app registration deleted')


def _saved_intune_secret(app, tenant, client):
    """The stored secret, only for the tenant and client it was stored with. One this
    node's key does not open raises SecretUnreadable naming it, never reads as blank."""
    if app and tenant == (app.tenant_id or '').strip() and client == (app.client_id or '').strip():
        return decrypt_required(app.client_secret, f'Intune app {app.id} client secret') or ''
    return ''


@bp.route('/api/v2/scep/intune-apps/test', methods=['POST'])
@require_auth(['write:scep'])
def test_intune_app():
    """Test an app registration: unsaved form values, or a saved app by
    `app_id` whose stored secret is used when the field was left blank."""
    from models import IntuneApp
    data = request.json or {}
    app = db.session.get(IntuneApp, data.get('app_id')) if data.get('app_id') else None
    if data.get('app_id') and app is None:
        return error_response('Intune app registration not found', 404)
    tenant = (data.get('tenant_id') or (app.tenant_id if app else '')).strip()
    client = (data.get('client_id') or (app.client_id if app else '')).strip()
    try:
        secret = (data.get('client_secret') or '').strip() or _saved_intune_secret(app, tenant, client)
    except SecretUnreadable as e:
        return test_verdict_response(str(e), reason='secret_unreadable')
    if not tenant or not client or not secret:
        return error_response('Tenant ID, client ID and client secret are all required', 400)
    result = _test_intune_credentials(tenant, client, secret)
    if app:
        _record_intune_test(app, result)
        _audit_intune_app('intune_app_test', app,
                          f"Tested Intune app registration {app.name}: {app.last_test_result}")
    if result['success']:
        return test_passed_response(result['message'], data=result)
    return test_verdict_response(result['message'], data=result)


@bp.route('/api/v2/scep/profiles/test-intune-connection', methods=['POST'])
@require_auth(['write:scep'])
def test_intune_connection():
    """Pre-092 shape, kept for one release: the profile's app, or the trio."""
    from models import IntuneApp, ScepProfile
    data = request.json or {}
    profile = db.session.get(ScepProfile, data.get('profile_id')) if data.get('profile_id') else None
    app = profile.intune_app if profile else None
    if data.get('intune_app_id'):
        app = db.session.get(IntuneApp, data['intune_app_id'])
    tenant = (data.get('intune_tenant_id') or (app.tenant_id if app else '')).strip()
    client = (data.get('intune_client_id') or (app.client_id if app else '')).strip()
    try:
        secret = (data.get('intune_client_secret') or '').strip() or _saved_intune_secret(app, tenant, client)
    except SecretUnreadable as e:
        return test_verdict_response(str(e), reason='secret_unreadable')
    if not tenant or not client or not secret:
        return error_response('Tenant ID, client ID and client secret are all required', 400)
    result = _test_intune_credentials(tenant, client, secret)
    if app and tenant == app.tenant_id and client == app.client_id:
        _record_intune_test(app, result)
    if result['success']:
        return test_passed_response(result['message'], data=result)
    return test_verdict_response(result['message'], data=result)


@bp.route('/api/v2/scep/profiles/<int:profile_id>', methods=['DELETE'])
@require_auth(['write:scep'])
def delete_scep_profile(profile_id):
    from models import ScepProfile
    profile = db.session.get(ScepProfile, profile_id)
    if not profile:
        return error_response('Profile not found', 404)

    # A pending request is approved with its profile's template: the
    # profile stays until those requests are decided
    pending = SCEPRequest.query.filter_by(profile_id=profile_id, status='pending').count()
    if pending:
        return error_response(
            f'Cannot delete: {pending} pending request(s) came through this profile; '
            f'approve or reject them first', 409)

    # Its RA certificates stop serving with it (RFC 5280 §5.3.1); a failure keeps the profile
    from services.scep.ra_cert import revoke_for_removal
    try:
        revoke_for_removal(profile, getattr(g.current_user, 'username', None) or 'system')
    except Exception as e:
        db.session.rollback()
        logger.error(f'SCEP profile {profile_id}: an RA certificate was not revoked: {e}')
        return error_response('The RA certificate of this profile could not be revoked, so the '
                              'profile was not deleted. Check that its CA can sign, then try again', 500)

    profile = db.session.get(ScepProfile, profile_id)
    name = profile.name
    try:
        db.session.delete(profile)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to delete SCEP profile: {e}')
        return error_response('Failed to delete SCEP profile', 500)

    AuditService.log_action(
        action='scep_profile_delete',
        resource_type='scep',
        resource_id=str(profile_id),
        resource_name=name,
        details=f'Deleted SCEP profile {name}',
        success=True,
    )
    return success_response(message='SCEP profile deleted')


@bp.route('/api/v2/scep/profiles/<int:profile_id>/challenge/regenerate', methods=['POST'])
@require_auth(['write:scep'])
def regenerate_scep_profile_challenge(profile_id):
    """Generate a fresh challenge for the profile; returned once."""
    from models import ScepProfile
    profile = db.session.get(ScepProfile, profile_id)
    if not profile:
        return error_response('Profile not found', 404)

    new_challenge = secrets.token_urlsafe(24)
    _apply_challenge(profile, new_challenge)
    profile.updated_by = getattr(g.current_user, 'username', None)
    ok, _err = safe_commit(logger, "Failed to regenerate profile challenge")
    if not ok:
        return _err

    AuditService.log_action(
        action='scep_profile_challenge_regenerate',
        resource_type='scep',
        resource_id=str(profile.id),
        resource_name=profile.name,
        details=f'Regenerated challenge for SCEP profile {profile.name}',
        success=True,
    )
    return success_response(data={'challenge': new_challenge},
                            message='Challenge password regenerated')


@bp.route('/api/v2/scep/profiles/<int:profile_id>/ra/rotate', methods=['POST'])
@require_auth(['write:scep'])
def rotate_scep_profile_ra(profile_id):
    """Replace the profile's RA certificate now, with a new key; the former one stays the
    previous RA, accepted for decryption until it expires. Audited as scep_ra.rotate_now."""
    from models import ScepProfile
    from services.scep.ra_cert import RaUnavailable, ra_for_profile
    profile = db.session.get(ScepProfile, profile_id)
    if not profile:
        return error_response('Profile not found', 404)
    if not profile.ra_enabled:
        return error_response('This profile does not use an RA certificate: turn it on first', 409)
    try:
        ra_for_profile(profile, force=True, username=getattr(g.current_user, 'username', None))
    except RaUnavailable as e:
        db.session.rollback()
        return _ra_unavailable(e)
    return success_response(data=_profile_dict(profile), message='RA certificate renewed')

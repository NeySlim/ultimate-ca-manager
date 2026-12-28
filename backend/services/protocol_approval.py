"""The approval gate of the enrolment protocols (ACME, EST, SCEP, WSTEP).

A policy with ``requires_approval`` whose scope covers a protocol request
holds it in the approval queue: one ``ApprovalRequest`` per protocol request,
typed after the protocol and found again by its ``protocol_ref``. Each
protocol registers how an approved request is issued and how a closed one
reaches its own state (order, SCEP request), so the approval routes never
learn the protocols' internals.
"""
import contextlib
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Callable, NamedTuple, Optional

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import db
from models.policy import ApprovalRequest
from services import approval_names
from services.approval_evidence import DELETED_CERTIFICATE
from utils.dn_parse import common_names
from utils.datetime_utils import utc_isoformat, utc_now
from utils.pending_decision import lock_pending

logger = logging.getLogger(__name__)

PROTOCOL_REQUEST_TYPES = {
    'acme': 'acme_order',
    'est': 'est_enroll',
    'scep': 'scep_request',
    'wstep': 'wstep_request',
}
REQUEST_TYPE_PROTOCOLS = {v: k for k, v in PROTOCOL_REQUEST_TYPES.items()}
_LABELS = {'acme': 'ACME', 'est': 'EST', 'scep': 'SCEP', 'wstep': 'WSTEP'}

# The statuses a protocol client is answered from; expired and cancelled
# requests are forgotten (the client's next request starts a new one)
_ANSWERING = ('pending', 'approved', 'rejected')


# Failures of the server's own key material: their text stays in the logs
_KEY_MATERIAL_MARKERS = ('signing key', 'KEY_ENCRYPTION_KEY', 'HSM')
GENERIC_ISSUE_ERROR = 'Certificate issuance failed. Check server logs.'
CERTIFICATE_WITHDRAWN = 'Certificate withdrawn'
RENEWED_REVOKED = 'Renewed certificate revoked'
RENEWED_COMPROMISED = 'Key of the renewed certificate compromised'
REFUSED_AT_ISSUANCE = 'Refused at issuance'


def is_key_material_error(text) -> bool:
    return any(marker in str(text or '') for marker in _KEY_MATERIAL_MARKERS)


class AlreadyIssued(RuntimeError):
    """Another issuance linked its certificate to the approval first: the
    protocols let it through so the approver reads this cause."""


class ApprovalGateUnavailable(Exception):
    """The policies could not be evaluated: the caller must not issue."""


# Said to the client as is: the policies are named in the log only
NOT_COMBINED = 'The names of this request need approvals that cannot be combined'


class ApprovalsNotCombined(ApprovalGateUnavailable):
    """No approval can ever cover the names of the request: a final refusal, not a failure of UCM."""


class NamesChanged(Exception):
    """An approved request would be issued with other names than its approver read."""


# What EST and WSTEP record when their issuance refuses an approved request
ISSUANCE_REFUSAL = {'reason': REFUSED_AT_ISSUANCE}


class ProtocolRequestGone(ValueError):
    """The protocol request an approval names can no longer be issued
    (order finalized or invalidated, SCEP request closed elsewhere).
    *refusal* is what the protocol tells its client once the request is closed."""

    def __init__(self, message, refusal: dict = None):
        super().__init__(message)
        self.refusal = refusal


@dataclass
class _Handler:
    issue: Callable  # (approval, data) -> dict with 'id' (certificate id, None when deferred)
    closed: Optional[Callable] = None  # (approval, data) after a rejection or an expiry -> notice owed
    gone: Optional[Callable] = None  # (approval, data) -> reason or None
    notice: Optional[Callable] = None  # (approval, data): the closure told outside (Intune)
    ask: Optional[Callable] = None  # (approval, data): asks the directory all the issuance will read of it
    rehearse: Optional[Callable] = None  # (approval, data): the signature alone, when ``issue`` needs more than it
    dates_asked: Optional[Callable] = None  # (data) -> which ends the client asked for by date
    given_key: Optional[Callable] = None  # (data) -> whether the key certified is the one of the request


_HANDLERS = {}


def register(request_type: str, issue: Callable, closed: Callable = None, gone: Callable = None,
             notice: Callable = None, ask: Callable = None, rehearse: Callable = None,
             dates_asked: Callable = None, given_key: Callable = None):
    """Declare how a protocol issues its approved requests and follows closed ones."""
    _HANDLERS[request_type] = _Handler(issue=issue, closed=closed, gone=gone, notice=notice, ask=ask,
                                       rehearse=rehearse, dates_asked=dates_asked, given_key=given_key)


def _handler(request_type):
    if request_type not in REQUEST_TYPE_PROTOCOLS:
        return None
    if request_type not in _HANDLERS:
        # Each protocol registers on import; the approval route may run first
        _import_protocols()
    return _HANDLERS.get(request_type)


# The modules that register a protocol's handlers
_PROTOCOL_MODULES = ('services.acme.approval', 'services.est_approval', 'services.scep.approval',
                     'services.wstep.approval')


def _import_protocols():
    import importlib
    for name in _PROTOCOL_MODULES:
        importlib.import_module(name)


def is_protocol_request(approval) -> bool:
    return getattr(approval, 'request_type', None) in REQUEST_TYPE_PROTOCOLS


def make_ref(*parts) -> str:
    """A stable identifier of a protocol request from its parts."""
    return hashlib.sha256('\x1f'.join(str(p) for p in parts).encode()).hexdigest()


def csr_ref(csr) -> str:
    """SHA-256 of the request's DER, the part of a ref that names the CSR."""
    return hashlib.sha256(csr.public_bytes(serialization.Encoding.DER)).hexdigest()


def csr_names(csr):
    """``(common_names, dns_names)`` a policy scopes a request by."""
    from utils.csr_extensions import csr_extensions
    try:
        dns = list(csr_extensions(csr).get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName))
    except Exception:
        dns = []
    return common_names(csr.subject), dns


class IssuedNames(NamedTuple):
    """The names of the certificate a request is issued as: what its policies judge and its approvers read."""
    cn: list
    dns: list
    shown: list
    organization: dict
    subject: x509.Name


def issued_names(csr, cert_type, *, override_subject=None, override_san=None, renewal_of=None,
                 san_template=None) -> IssuedNames:
    """The names the signature gives *csr* (the arguments of ``sign_csr``), by the signature's own rule;
    all those known of a request it would refuse."""
    from services.trust_store.csr_operations_mixin import certificate_names
    try:
        subject, sans, *_ = certificate_names(
            csr, cert_type, override_subject=override_subject, override_san=override_san, renewal_of=renewal_of,
            san_template=san_template)
    except Exception as e:  # noqa: BLE001 - refused at issuance: until then, judged by every name it carries
        logger.debug('Names of a request the signature refuses: %s', e)
        subject = override_subject if override_subject is not None else csr.subject
        sans = [*(override_san or ()), *(approval_names.sans_of(csr) if override_san is None else ()),
                *(approval_names.sans_of(renewal_of) if renewal_of is not None else ())]
    return IssuedNames(common_names(subject), [n.value for n in sans if isinstance(n, x509.DNSName)],
                       approval_names.names_of(subject, sans), approval_names.organization_of(subject), subject)


def request_data(approval) -> dict:
    try:
        data = json.loads(approval.request_data or '{}')
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def find_protocol_request(protocol: str, protocol_ref: str) -> Optional[ApprovalRequest]:
    """The latest request of *protocol* for *protocol_ref* the client is
    still to hear about (pending, or decided and not yet delivered); one
    past its deadline is closed as expired on the way (and forgotten)."""
    request_type = PROTOCOL_REQUEST_TYPES[protocol]
    candidates = ApprovalRequest.query.filter(
        ApprovalRequest.request_type == request_type,
        ApprovalRequest.status.in_(_ANSWERING),
        ApprovalRequest.request_data.like(f'%"{protocol_ref}"%'),
    ).order_by(ApprovalRequest.id.desc()).all()
    for approval in candidates:
        data = request_data(approval)
        if data.get('protocol_ref') != protocol_ref or data.get('delivered_at') or data.get(DELETED_CERTIFICATE):
            continue  # its certificate deleted: the next request of the client is a new one
        if approval.status == 'pending' and expire_if_stale(approval):
            return None
        return approval
    return None


def expire_if_stale(approval) -> bool:
    """Close *approval* as expired when it is pending past its deadline,
    and let its protocol follow; True when it did."""
    from services.approval_gate import approval_is_expired, close_unvoted, record_cancellations
    if approval.status != 'pending' or not approval_is_expired(approval):
        return False
    if (lock_pending(ApprovalRequest, approval.id) or approval).status != 'pending':
        db.session.commit()  # decided since it was read: that decision stands
        return False
    close_unvoted(approval, 'expired')
    db.session.commit()
    record_cancellations()
    propagate_closed([approval])
    return True


def gate_protocol_issuance(protocol: str, *, ca, template_id=None, cn=None, san_list=(),
                           csr_pem: str, identity: str, protocol_ref: str,
                           renewal: bool = False, extra: dict = None,
                           former_refs=(), still_holding: Callable = None, names: list = None, renewed=None,
                           issued: list = None, subject=None) -> Optional[ApprovalRequest]:
    """``None`` when the request may be issued now, else the
    ``ApprovalRequest`` holding it: the one already open for *protocol_ref*
    (pending, or decided and not yet delivered), or a new one when a policy
    requires approval. *cn* is one common name or all those of the subject, the most
    specific first: each scopes the policies. *names*: what the approvers read
    (``approval_names``), those of the CSR when UCM sets none. *former_refs*: earlier
    forms of the same reference, still recognised for requests held under them. *still_holding*: which of the policies
    requiring approval still hold a new request, all of them when it fails. *renewed*: the certificate the
    protocol verified the request renews, or what returns it when asked; valid, of this
    CA and holding every name and attribute of *subject* asked for already, it is never refused for them; *issued*: these names when *names* does not write them whole. Raises
    :class:`ApprovalsNotCombined` when its names need approvals no request can carry together,
    :class:`ApprovalGateUnavailable` when the policies cannot be evaluated."""
    from services.approval_gate import NamesApprovalConflict
    from services.policy_service import RENEWAL_OPERATIONS, PolicyEvaluationService
    for ref in (protocol_ref, *former_refs):
        existing = find_protocol_request(protocol, ref)
        # A former form may name another CA by now: it is this request on the same CA only
        if existing is not None and (ref == protocol_ref or request_data(existing).get('ca_refid')
                                     in (None, getattr(ca, 'refid', None))):
            return existing
    policy = None
    cns = [cn] if isinstance(cn, str) else list(cn or [])
    if names is None:
        names = approval_names.csr_names(csr_pem, cns, san_list or ())

    def no_new_name():
        from services.cert.issued_lookup import OK, issued_certificate_status
        certificate = renewed() if callable(renewed) else renewed
        return (certificate is not None and issued_certificate_status(ca, certificate)[1] == OK
                and approval_names.no_new_name(issued or names, subject, certificate))
    others = approval_names.others_of(names)
    try:
        scope = dict(ca_id=ca.id, template_id=template_id, cn=cn, san_list=list(san_list or []),
                     operation=RENEWAL_OPERATIONS if renewal else 'issuance')
        try:
            policy = PolicyEvaluationService.check_approval_required(
                **scope, others=others, no_new_name=no_new_name)
        except NamesApprovalConflict as e:
            if still_holding is None:
                raise
            policy = e.policy  # judged below, among the policies that still hold the request
        if policy is not None and still_holding is not None:
            policies = _still_holding(PolicyEvaluationService.approval_policies(**scope), still_holding, protocol)
            policy = PolicyEvaluationService.governing_policy(policies, cn, scope['san_list'], others, no_new_name)
    except NamesApprovalConflict as e:
        logger.warning("%s: request refused: %s", _LABELS[protocol], e)
        raise ApprovalsNotCombined(e.for_client(NOT_COMBINED)) from e
    except Exception as e:
        # Fail closed: a policy that cannot be read never lets a request through
        logger.error("%s: policy evaluation failed, refusing to issue: %s",
                     _LABELS[protocol], e, exc_info=True)
        raise ApprovalGateUnavailable('Policy evaluation failed') from e
    if policy is None:
        return None
    data = dict(extra or {}, names=names, protocol=protocol, protocol_ref=protocol_ref, ca_id=ca.id, ca_refid=ca.refid,
                template_id=template_id, cn=cns[0] if cns else None, san=list(san_list or []), csr=csr_pem,
                identity=identity, requested_by=f'{protocol}:{identity}', renewal=renewal)
    try:
        return PolicyEvaluationService.create_approval_request(
            policy=policy, request_data=data, requester_id=None, request_type=PROTOCOL_REQUEST_TYPES[protocol],
            title=f"{_LABELS[protocol]} {'renewal' if renewal else 'enrolment'} request")
    except Exception as e:
        raise ApprovalGateUnavailable('The request could not be queued for approval') from e


def _still_holding(policies, narrow, protocol) -> list:
    """*narrow* applied to *policies*; its failure leaves them all holding the request."""
    try:
        return narrow(policies)
    except Exception as e:  # noqa: BLE001 - in doubt, the request waits for an approver
        db.session.rollback()
        logger.error("%s: exemption not evaluated, the request is held: %s", _LABELS[protocol], e, exc_info=True)
        return policies


def linker(approval):
    """The ``on_stored`` hook of an approved issuance: the certificate is
    linked in the commit that stores it, never seen approved without it.
    Compare-and-set: only the issuance finding the link empty stores its certificate."""
    def link(row):
        claimed = db.session.query(ApprovalRequest).filter(
            ApprovalRequest.id == approval.id,
            ApprovalRequest.certificate_id.is_(None),
        ).update({ApprovalRequest.certificate_id: row.id}, synchronize_session=False)
        if claimed != 1:
            raise AlreadyIssued('A certificate was already issued for this approval')
        approval.certificate_id = row.id
    return link


def mark_delivered(approval) -> None:
    """Record that the client heard the decision: its next request is a new one."""
    data = request_data(approval)
    data['delivered_at'] = utc_isoformat(utc_now())
    approval.request_data = json.dumps(data)
    db.session.commit()


def claim_delivery(approval) -> bool:
    """Lock *approval*'s row, read it again and mark it delivered: True for
    the one caller that does, False when another delivered it first. Committed
    before anything is issued, so two retries never issue twice. A write takes
    the lock: SELECT ... FOR UPDATE locks nothing on SQLite."""
    db.session.query(ApprovalRequest).filter(ApprovalRequest.id == approval.id).update(
        {ApprovalRequest.status: ApprovalRequest.status}, synchronize_session=False)
    row = (ApprovalRequest.query.populate_existing()
           .filter_by(id=approval.id).first())
    if row is None or row.status != 'approved' or request_data(row).get('delivered_at'):
        db.session.rollback()
        return False
    mark_delivered(row)
    return True


def release_delivery(approval) -> None:
    """Undo :func:`claim_delivery` when nothing reached the client."""
    db.session.rollback()
    data = request_data(approval)
    data.pop('delivered_at', None)
    approval.request_data = json.dumps(data)
    db.session.commit()


def record_refusal(approval, error) -> None:
    """Keep the protocol's own refusal on *approval* for its closed handler."""
    refusal = getattr(error, 'refusal', None)
    if refusal:
        data = request_data(approval)
        data['refusal'] = refusal
        approval.request_data = json.dumps(data)


def close_request(approval, reason: str, *, user_id=None, username: str = 'system') -> Optional[dict]:
    """The one way a request nothing can satisfy any more is closed: a
    rejecting vote with *reason*, its protocol's echo, an audit entry and the
    rejection webhook. The request's snapshot, None when it could not be stored."""
    from services.audit_service import AuditService
    from services.webhook_service import emit_csr_rejected
    from utils.db_transaction import safe_commit
    approval.add_approval(user_id=user_id, username=username, action='reject', comment=reason)
    approval.status = 'rejected'
    approval.resolved_at = utc_now()
    ok, _err = safe_commit(logger, "Failed to close approval request")
    if not ok:
        return None
    propagate_closed([approval])
    AuditService.log_action(
        action='approval_closed',
        resource_type='approval',
        resource_id=str(approval.id),
        resource_name=f'Approval #{approval.id}',
        details=f'Closed by {username}: {reason}',
        success=True,
    )
    result = approval.to_dict()
    emit_csr_rejected(result, reason=reason, actor=username)
    return result


def close_withdrawn(approval, reason: str = CERTIFICATE_WITHDRAWN) -> None:
    """Close an approved request that can no longer be delivered (its
    certificate went away, ``renewal_withdrawal``): rejected,
    so the client hears *reason*, a fixed text."""
    data = request_data(approval)
    data['closed_reason'] = reason
    approval.request_data = json.dumps(data)
    logger.warning("Approval #%s closed before delivery: %s", approval.id, reason)
    close_request(approval, reason)


def renewal_withdrawal(ca, renewed):
    """The fixed text that closes an approved renewal of *renewed* before its delivery, or None."""
    from services.cert.issued_lookup import COMPROMISED_KEY, REVOKED, renewal_withdrawn
    return {REVOKED: RENEWED_REVOKED, COMPROMISED_KEY: RENEWED_COMPROMISED}.get(renewal_withdrawn(ca, renewed))


def decision_reason(approval) -> str:
    """What the client is told about a request that will not be issued: a
    fixed text, the approver's comment stays server side (vote, audit, webhook)."""
    data = request_data(approval)
    closed_reason = data.get('closed_reason')
    if closed_reason in (CERTIFICATE_WITHDRAWN, RENEWED_REVOKED, RENEWED_COMPROMISED, REFUSED_AT_ISSUANCE):
        return closed_reason
    if data.get('refusal'):
        # Closed by the issuance itself, whose own text stays server side
        return REFUSED_AT_ISSUANCE
    if approval.status == 'expired':
        return 'Approval request expired'
    return 'Rejected by an approver'


def issue_approved(approval, data: dict) -> dict:
    """Issue an approved protocol request through its protocol's own path."""
    handler = _handler(approval.request_type)
    if handler is None:
        raise ValueError(f'No issuer for {approval.request_type} requests')
    from services.cert.unique_subject import SubjectTaken
    try:
        return handler.issue(approval, data)
    except SubjectTaken as e:
        # Checked again at approval (RFC 5280 §4.1.2.6): the request is closed, its client refused
        raise ProtocolRequestGone(f'The request can no longer be issued: {e.audited}',
                                  refusal=ISSUANCE_REFUSAL) from e


def rehearsed_issuance(approval, data) -> Callable:
    """What ``approval_terms`` runs up to its signature: the protocol's own issuance."""
    handler = _handler(approval.request_type)
    if handler is None:
        raise ValueError(f'No issuer for {approval.request_type} requests')
    return lambda: (handler.rehearse or handler.issue)(approval, data)


def how_issued(approval, data) -> dict:
    """What a protocol request fixes of its certificate: ``fixed_start`` and ``fixed_end``, dates it gave, and
    ``given_key``, its own key."""
    handler = _handler(approval.request_type)
    dates = handler.dates_asked(data) if handler is not None and handler.dates_asked is not None else {}
    return {**dates, 'given_key': handler is None or handler.given_key is None or handler.given_key(data)}


@contextlib.contextmanager
def directory_asked(approval, meanwhile: Callable = None):
    """The directory asked, before any row is locked, all the issuance of *approval* will read of it (None:
    nothing to issue). Within, the issuance has these answers; anything else is unreachable and to be tried again.
    Yields what *meanwhile* returns, called while the directory may still be asked."""
    from services.ad_connector import lookup
    with lookup.answers_kept() as answers:
        handler = _handler(approval.request_type) if approval is not None else None
        if handler is not None and handler.ask is not None:
            try:
                handler.ask(approval, request_data(approval))
            except Exception as e:  # noqa: BLE001 - the issuance meets it again, and says it
                logger.info('Approval #%s: the directory was not asked in advance: %s', approval.id, e)
            finally:
                db.session.rollback()
        found = meanwhile() if meanwhile is not None else None
        answers.sealed = True
        yield found


def target_gone(approval) -> Optional[str]:
    """Why an approved protocol request can no longer be issued, else None."""
    handler = _handler(approval.request_type)
    if handler is None or handler.gone is None:
        return None
    return handler.gone(approval, request_data(approval))


_NOTICE_PENDING = 'notice_pending'


def propagate_closed(approvals, *, notify: bool = True) -> None:
    """Carry rejections and expiries to the protocols' own state. Never
    raises: the decision is recorded whatever happens to its echo, and the
    protocol reads it again at the client's next request. A read route
    passes ``notify=False``: the outside notice (Intune) is then owed to
    :func:`send_pending_notices`, run by the scheduled expiry."""
    for approval in approvals:
        handler = _handler(approval.request_type)
        if handler is None or handler.closed is None:
            continue
        try:
            owed = handler.closed(approval, request_data(approval))
            if owed and handler.notice is not None:
                if notify:
                    handler.notice(approval, request_data(approval))
                else:
                    data = request_data(approval)
                    data[_NOTICE_PENDING] = True
                    approval.request_data = json.dumps(data)
                    db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.warning("Approval #%s: protocol state not updated: %s", approval.id, e)


def send_pending_notices() -> int:
    """Send the outside notices read routes left owed; each is sent once."""
    sent = 0
    for approval in ApprovalRequest.query.filter(
            ApprovalRequest.request_type.in_(tuple(REQUEST_TYPE_PROTOCOLS)),
            ApprovalRequest.request_data.like(f'%"{_NOTICE_PENDING}": true%')).all():
        read = approval.request_data
        data = request_data(approval)
        if not data.pop(_NOTICE_PENDING, False):
            continue
        # Compare-and-set: only the sender still finding the row as it read it clears and sends
        cleared = db.session.query(ApprovalRequest).filter(
            ApprovalRequest.id == approval.id, ApprovalRequest.request_data == read,
        ).update({ApprovalRequest.request_data: json.dumps(data)}, synchronize_session=False)
        db.session.commit()
        if cleared != 1:
            continue
        handler = _handler(approval.request_type)
        if handler is not None and handler.notice is not None:
            try:
                handler.notice(approval, data)
                sent += 1
            except Exception as e:
                logger.warning("Approval #%s: outside notice not sent: %s", approval.id, e)
    return sent

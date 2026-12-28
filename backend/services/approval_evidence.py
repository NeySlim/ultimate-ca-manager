"""A decided approval request, its votes and its names outlive the account, the policy and the
certificate they name: a deletion unlinks them, in the caller's transaction, and deletes none."""
import json

from models import Certificate, db
from models.policy import ApprovalRequest

REQUESTER_DELETED = 'The account that made this request was deleted'
# In the stored request once the certificate it produced is deleted: no protocol answers with it again
DELETED_CERTIFICATE = 'deleted_certificate'


def release_account(user, actor, actor_id=None) -> int:
    """Unlink the requests of *user*, about to be deleted; those still open are cancelled, with the
    reason. Returns how many were cancelled."""
    from services.approval_gate import approval_is_expired, close_unvoted
    from utils.pending_decision import lock_pending
    cancelled = 0
    pending = db.session.query(ApprovalRequest.id).filter_by(requester_id=user.id, status='pending').all()
    for (request_id,) in pending:
        approval = lock_pending(ApprovalRequest, request_id)
        if approval is None or approval.status != 'pending':
            continue  # decided since it was read
        if approval_is_expired(approval):
            close_unvoted(approval, 'expired')
            continue
        close_unvoted(approval, 'cancelled', reason=REQUESTER_DELETED, actor=actor, actor_id=actor_id)
        cancelled += 1
    db.session.flush()
    own = db.session.query(ApprovalRequest).filter(ApprovalRequest.requester_id == user.id)
    own.filter(ApprovalRequest.requester_username.is_(None)).update(
        {ApprovalRequest.requester_username: user.username}, synchronize_session='fetch')
    own.update({ApprovalRequest.requester_id: None}, synchronize_session='fetch')
    return cancelled


def release_policy(policy) -> None:
    """Unlink the decided requests of *policy*, about to be deleted; a pending one still holds it."""
    decided = db.session.query(ApprovalRequest).filter(
        ApprovalRequest.policy_id == policy.id, ApprovalRequest.status != 'pending')
    decided.filter(ApprovalRequest.policy_name.is_(None)).update(
        {ApprovalRequest.policy_name: policy.name}, synchronize_session='fetch')
    decided.update({ApprovalRequest.policy_id: None}, synchronize_session='fetch')


def release_certificates(certificate_ids) -> int:
    """Unlink the requests that issued, renewed or revoked certificates about to be deleted; each keeps
    which one it was, and is never delivered again. Returns how many."""
    from services.protocol_approval import request_data
    released = 0
    for approval, serial, name in db.session.query(
            ApprovalRequest, Certificate.serial_number, Certificate.descr).join(
            Certificate, Certificate.id == ApprovalRequest.certificate_id).filter(Certificate.id.in_(certificate_ids)).all():
        data = request_data(approval)
        data[DELETED_CERTIFICATE] = {'serial_number': serial, 'name': name}
        approval.request_data = json.dumps(data)
        approval.certificate_id = None
        released += 1
    return released

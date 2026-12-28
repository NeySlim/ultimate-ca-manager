"""The approval request an action is carried out for, named by every audit entry it writes."""
import contextlib
import json
from contextvars import ContextVar

_CARRIED_OUT = ContextVar('ucm_approval_carried_out', default=None)


@contextlib.contextmanager
def carrying_out(approval):
    """The audit entries written inside name *approval*, its requester and its approvers."""
    if approval is None:
        yield
        return
    summary = approval.naming()
    requester = summary['requester_username'] or 'system'
    approvers = [v.get('username') or 'system' for v in approval.get_approvals() if approval.counts(v)]
    token = _CARRIED_OUT.set({'approval': approval.id, 'requester': requester, 'approvers': approvers})
    try:
        yield
    finally:
        _CARRIED_OUT.reset(token)


def with_approval(details, username):
    """``(details, username)`` of an entry, the approval it was carried out for added."""
    done = _CARRIED_OUT.get()
    if done is None:
        return details, username
    username = username or done['requester']
    try:
        stored = json.loads(details) if isinstance(details, str) else None
    except ValueError:
        stored = None
    if isinstance(stored, dict):
        return json.dumps({**stored, 'approval': done}), username
    text = (f"approval #{done['approval']}, requested by {done['requester']}, "
            f"approved by {', '.join(done['approvers']) or 'nobody'}")
    return f'{details}; {text}' if details else text, username

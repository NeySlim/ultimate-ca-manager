"""Which approvals of a pending request still count.

A vote is worth what its author may do when the request is decided: an account disabled, deleted, or
that lost the right or the approval group since no longer counts. Enabling the account again does not
give its earlier votes back: they are marked (``void``) when its state changes.
"""
import json
from datetime import datetime

from models import User, db
from utils.datetime_utils import to_naive_utc

ACCOUNT_DELETED, ACCOUNT_DISABLED = 'account_deleted', 'account_disabled'
NO_PERMISSION, NOT_IN_GROUP = 'no_permission', 'not_in_group'


def _given_at(vote):
    try:
        return to_naive_utc(datetime.fromisoformat(str(vote.get('timestamp')).replace('Z', '+00:00')))
    except ValueError:
        return None


def voter(vote):
    """The account that gave *vote*, None once deleted. Neither its number nor its name is enough: SQLite
    hands a number out again, and a restore on another installation keeps it as written."""
    name = vote.get('username')
    user = db.session.get(User, vote['user_id']) if isinstance(vote.get('user_id'), int) else None
    if user is None or user.username != name:
        user = User.query.filter_by(username=name).first() if name else None
    given = _given_at(vote)
    # An account made since under the same name is another one
    return None if user is None or (given and user.created_at and to_naive_utc(user.created_at) > given) else user


def void_reason(approval, vote):
    """Why the approval *vote* of the pending *approval* no longer counts, else None."""
    if vote.get('void'):
        return vote['void']
    if vote.get('action') != 'approve' or vote.get('user_id') is None:
        return None
    user = voter(vote)
    if user is None:
        return ACCOUNT_DELETED
    if not user.active:
        return ACCOUNT_DISABLED
    from auth.permissions import get_effective_permissions
    from auth.unified import has_permission
    if not has_permission('write:approvals', get_effective_permissions(user)):
        return NO_PERMISSION
    from api.v2.policies import _user_can_act_on_approval
    return None if _user_can_act_on_approval(user, approval)[0] else NOT_IN_GROUP


def votes_now(approval) -> list:
    """The votes of *approval*; while it is pending, each approval that no longer counts says why (``void``)."""
    votes = approval.get_approvals()
    if approval.status != 'pending':
        return votes
    return [{**v, 'void': reason} if (reason := void_reason(approval, v)) else v for v in votes]


def _given(vote):
    return vote.get('username'), vote.get('timestamp')


def void_votes() -> dict:
    """The votes that no longer count here, each with its reason: read before a restore writes."""
    from models.policy import ApprovalRequest
    return {_given(v): v['void'] for approval in ApprovalRequest.query for v in votes_now(approval) if v.get('void')}


def keep_void(void) -> None:
    """*void*, as ``void_votes`` read them, stay so in the requests a restore wrote: its archive may be older
    than what took them away. The caller commits."""
    from models.policy import ApprovalRequest
    for approval in ApprovalRequest.query if void else ():
        votes = approval.get_approvals()
        if any(_given(v) in void and not v.get('void') for v in votes):
            approval.approvals = json.dumps([{'void': void[_given(v)], **v} if _given(v) in void else v for v in votes])


def void_votes_of(user) -> None:
    """Mark the approvals *user* gave to the pending requests: its account is being disabled or enabled,
    and neither leaves an earlier vote. The caller commits, with the state of the account."""
    from models.policy import ApprovalRequest
    from utils.pending_decision import lock_pending

    def given_by_user(vote):
        author = voter(vote) if vote.get('action') == 'approve' and not vote.get('void') else None
        return author is not None and author.id == user.id
    with db.session.no_autoflush:
        pending = ApprovalRequest.query.filter_by(status='pending').order_by(ApprovalRequest.id)
        for request_id in [r.id for r in pending if any(map(given_by_user, r.get_approvals()))]:
            approval = lock_pending(ApprovalRequest, request_id)
            if approval is not None and approval.status == 'pending':
                approval.approvals = json.dumps([
                    {**v, 'void': ACCOUNT_DISABLED} if given_by_user(v) else v for v in approval.get_approvals()])

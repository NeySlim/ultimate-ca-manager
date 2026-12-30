"""Which approvals of a pending request still count.

A vote is worth what its author may do when the request is decided: an account disabled, deleted, or
that lost the right or the approval group since no longer counts. Enabling the account again does not
give its earlier votes back (``User.approvals_void_before``).
"""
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
    """The account that gave *vote*, None once deleted. Its number is not enough: a restore on another
    installation keeps it as written, where it names someone else."""
    user = db.session.get(User, vote['user_id']) if isinstance(vote.get('user_id'), int) else None
    if user is not None and user.username == vote.get('username'):
        return user
    user = User.query.filter_by(username=vote.get('username')).first() if vote.get('username') else None
    given = _given_at(vote)
    # An account made since under the same name is another one
    return None if user is None or (given and user.created_at and user.created_at > given) else user


def may_decide(user, approval) -> bool:
    """Whether the rights of *user*, as they are now, let it decide *approval*."""
    from auth.ca_scope import ALL, covers
    from auth.permissions import get_access
    from auth.unified import has_permission
    access = get_access(user)
    held = (ALL if has_permission('write:approvals', access.global_perms)
            else access.scoped.get('write:approvals', frozenset()))
    return covers(held, approval.ca_id)


def void_reason(approval, vote):
    """Why the approval *vote* of the pending *approval* no longer counts, else None."""
    if vote.get('void'):
        return vote['void']
    if vote.get('action') != 'approve' or vote.get('user_id') is None:
        return None
    user = voter(vote)
    if user is None:
        return ACCOUNT_DELETED
    given = _given_at(vote)
    if not user.active or (user.approvals_void_before is not None
                           and (given is None or given <= user.approvals_void_before)):
        return ACCOUNT_DISABLED
    if not may_decide(user, approval):
        return NO_PERMISSION
    from api.v2.policies import _user_can_act_on_approval
    return None if _user_can_act_on_approval(user, approval)[0] else NOT_IN_GROUP


def votes_now(approval) -> list:
    """The votes of *approval*; while it is pending, each approval that no longer counts says why (``void``)."""
    votes = approval.get_approvals()
    if approval.status != 'pending':
        return votes
    return [{**v, 'void': reason} if isinstance(v, dict) and (reason := void_reason(approval, v)) else v
            for v in votes]

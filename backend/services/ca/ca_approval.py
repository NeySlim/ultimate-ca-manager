"""The CA certificates a CA of the instance signs: an intermediate CA created here, a cross-certificate.

Both are issuances of the CA that signs, held by its issuance policies like any other. This version cannot
queue them: where a policy requires approval, only an administrator performs them. A root signs itself and
depends on no issuer: no policy holds it.
"""
import logging

from services.approval_gate import PairApprovalConflict
from services.approval_names import others_of
from services.policy_service import PolicyEvaluationService
from utils.dn_parse import common_names
from utils.response import error_response

logger = logging.getLogger(__name__)


def refusal(user, issuer, what: str, asked):
    """The answer to *user* asking *issuer* for a CA certificate (*what*), None when nothing holds it.
    *asked()* gives its subject and its names (``approval_names``). What cannot be evaluated is refused."""
    if getattr(user, 'role', None) == 'admin':
        return None
    try:
        subject, names = asked()
        policy = PolicyEvaluationService.check_approval_required(
            ca_id=issuer.id, cn=common_names(subject), san_list=[n[4:] for n in names if n.startswith('DNS:')],
            others=others_of(names))
    except PairApprovalConflict as e:
        return error_response(str(e), 403)
    except Exception as e:  # noqa: BLE001 - never issued under a policy that could not be evaluated
        logger.error('Policy evaluation failed for %s under CA %s: %s', what, issuer.id, e, exc_info=True)
        return error_response(f'Policy evaluation failed: {what} was refused', 500)
    if policy is None:
        return None
    return error_response(
        f'Policy "{policy.name}" requires approval for what this CA signs, and this version cannot hold '
        f'{what} for approval: an administrator can perform it', 403)

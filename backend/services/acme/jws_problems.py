"""Registered ACME problem types for verify_jws failures (RFC 8555 §6.7)."""
from services.acme.account_requests import CLOSED_ACCOUNT
from utils.acme_jwk import PRIVATE_MEMBER, accepted_algs

UNKNOWN_ACCOUNT = "No account matches the JWS kid"
# Boulder's wording: acme.sh retries on this text, not on the problem type
BAD_NONCE = "JWS has an invalid anti-replay nonce"
_NOT_PERMITTED = 'is not permitted (RFC 8555 §6.2)'
_EAB_ERROR = 'Invalid external account binding'
_BAD_KEY_MARKERS = ('Invalid JWK:', 'Unsupported key type:', 'Key is not a dict')


def algorithm_error(alg):
    """Why a JWS signed with *alg* is refused, or None."""
    if isinstance(alg, str) and alg in accepted_algs():
        return None
    return f"Algorithm {str(alg)[:40]!r} {_NOT_PERMITTED}"


def problem_members(error_type: str) -> dict:
    """What a problem of this type carries besides its detail: what UCM accepts (RFC 8555 §6.2)."""
    return {'algorithms': list(accepted_algs())} if error_type == 'badSignatureAlgorithm' else {}


def jws_problem(error_type: str, detail: str, status: int):
    """(type, status) for a problem, refining the 'malformed' verify_jws reports."""
    if error_type == 'malformed' and (detail or '').startswith(f'{_EAB_ERROR}: {PRIVATE_MEMBER}'):
        return 'badPublicKey', status
    # Any other EAB error describes the inner JWS, never the request's own nonce or key
    if error_type != 'malformed' or not detail or detail.startswith(_EAB_ERROR):
        return error_type, status
    if detail.endswith(_NOT_PERMITTED):
        return 'badSignatureAlgorithm', 400
    if detail.endswith(BAD_NONCE):
        return 'badNonce', status
    if any(marker in detail for marker in _BAD_KEY_MARKERS):
        return 'badPublicKey', status
    if CLOSED_ACCOUNT in detail:
        return 'unauthorized', 401
    if detail.endswith(UNKNOWN_ACCOUNT):
        return 'accountDoesNotExist', status
    return error_type, status

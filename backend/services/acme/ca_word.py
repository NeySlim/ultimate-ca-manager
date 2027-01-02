"""What an answer says of an order held at a CA. Only the CA may end one: by an order object (RFC 8555
§7.1.3) or an ACME problem (§6.7). Any other answer, a 404 or a JSON 200 of a firewall or a maintenance
page, says nothing, and no order is closed, removed or purged, nor the key of a request dropped, for it."""
from datetime import timedelta

from services.scheduler_leader import cluster_utc_now

PROBLEM = 'urn:ietf:params:acme:error:'
# Problems that say nothing of what was asked about
_NO_VERDICT = tuple(f'{PROBLEM}{kind}' for kind in ('rateLimited', 'badNonce', 'serverInternal'))
_STATUSES = ('pending', 'ready', 'processing', 'valid', 'invalid')  # §7.1.6
# An order whose expiry is unknown, and that holds no request, is over after this
PENDING_KEPT = timedelta(days=7)


class NoWord(RuntimeError):
    """Someone answered, not the CA: nothing is known of the order."""


def body_of(resp) -> dict:
    """The JSON object of an answer, {} without one."""
    try:
        body = resp.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def member(resp, name) -> str:
    value = body_of(resp).get(name)
    return value if isinstance(value, str) else ''


def gives_account(resp) -> bool:
    """Whether the answer to a newAccount gives an account: its address, and no status but ``valid``. Some CAs
    (acme2certifier) leave the object of §7.3 out for an account they have."""
    return (resp.status_code in (200, 201) and bool(resp.headers.get('Location'))
            and body_of(resp).get('status') in (None, 'valid'))


def refused(resp) -> bool:
    """Whether the answer is a refusal by the CA itself, of the request and not of the moment."""
    kind = member(resp, 'type')
    return (400 <= resp.status_code < 500 and resp.status_code not in (408, 429)
            and kind.startswith(PROBLEM) and kind not in _NO_VERDICT)


def order_of(resp) -> dict:
    """The order object of an answer, {} when it is not one: a status of an order, and a member that only an
    order has."""
    body = body_of(resp) if resp.status_code in (200, 201) else {}
    formed = (isinstance(body.get('identifiers'), list) or isinstance(body.get('authorizations'), list)
              or isinstance(body.get('finalize'), str))
    return body if formed and body.get('status') in _STATUSES else {}


def authorization_of(resp) -> dict:
    """The same for an authorization (§7.1.4)."""
    body = body_of(resp) if resp.status_code == 200 else {}
    formed = isinstance(body.get('identifier'), dict) or isinstance(body.get('challenges'), list)
    return body if formed and isinstance(body.get('status'), str) else {}


def word_on(order, resp):
    """(status, order object) the CA gives of *order* by this answer; 'gone' when it has it no more. NoWord
    when someone else answered, unless the order is over and nothing can be lost of it; RuntimeError for an
    outage or a refusal."""
    told = order_of(resp)
    if told:
        return told['status'], told
    if resp.status_code not in (200, 404, 410):
        raise RuntimeError(f'Status of order {order.id} unavailable: HTTP {resp.status_code}')
    if (resp.status_code != 200 and refused(resp)) or _over_without_request(order):
        return 'gone', {}
    raise NoWord(f'The answer about order {order.id} is not one of an ACME CA (HTTP {resp.status_code})')


def _over_without_request(order) -> bool:
    """Past the expiry the CA gave (§7.1.3), with no request sent: no certificate can come."""
    ends = order.expires_at or (order.created_at and order.created_at + PENDING_KEPT)
    return not order.awaits_certificate and ends is not None and ends < cluster_utc_now()

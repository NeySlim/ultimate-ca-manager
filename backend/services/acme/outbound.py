"""What both ACME clients do to talk to a CA they did not choose.

UCM speaks ACME as a client twice: ``acme_client_service`` orders its own
certificates, and ``acme_proxy_service`` relays a local client's order upstream.
The two grew the same pieces separately and ended up with one each:

- the outbound URL guard was written twice, byte for byte;
- the nonce reserve and the badNonce retry (RFC 8555 §6.5) existed only on the
  proxy side, so a badNonce was a hard failure for the client;
- the newNonce backoff existed only on the client side, so one slow upstream
  HEAD failed a proxied request outright;
- and each fetched its nonce on a hard-coded timeout -- 30 on one side, 15 on
  the other -- while the operator's configured HTTP timeout sat unused.

The pieces live here so both callers get all of them.
"""

import logging
import threading
import time
from typing import Dict, List, Optional, Tuple

from config.settings import Config
from services.acme.dns_selfcheck import acme_allow_loopback_upstream
from utils import ssrf_protection

logger = logging.getLogger(__name__)

BAD_NONCE = 'urn:ietf:params:acme:error:badNonce'
# RFC 8555 §6.1: name and version of the ACME software, sent on every request
USER_AGENT = f'UCM-ACME-Client/{Config.APP_VERSION}'

# A pooled nonce is single-use and short-lived: spending a stale one costs the
# badNonce round-trip the pool exists to avoid.
NONCE_POOL_MAX = 8
NONCE_POOL_TTL_SEC = 60

# How many times a newNonce HEAD is attempted. Some CAs (ZeroSSL has been the
# case in practice) answer slowly or intermittently, and a single transient
# timeout would otherwise fail challenge submission, polling and finalization.
NONCE_FETCH_ATTEMPTS = 3

# Fresh-nonce retries after a badNonce answer (RFC 8555 §6.5); some CAs refuse two in a row.
BAD_NONCE_RETRIES = 3

_pool_lock = threading.Lock()
# directory URL -> [(nonce, monotonic deposit time)], oldest first; guarded by _pool_lock.
_nonce_pool: Dict[str, List[Tuple[str, float]]] = {}


def _now() -> float:
    """Monotonic clock for nonce age (patched by tests)."""
    return time.monotonic()


def validate_outbound_acme_url(url: str) -> None:
    """Block loopback/cloud-metadata targets for ACME sub-URLs.

    The sub-URLs come out of the directory JSON, which is upstream-controlled.
    Loopback is allowed only when the operator opts in for a colocated upstream
    (see acme_allow_loopback_upstream); metadata stays blocked either way.
    """
    try:
        ssrf_protection.validate_url_not_cloud_metadata(
            url, allow_loopback=acme_allow_loopback_upstream())
    except ValueError as exc:
        raise ValueError(f'ACME outbound URL blocked: {exc}') from exc


class UpstreamUrlRefused(ValueError):
    """An upstream directory URL refused before any request; `reason` is the API's details.reason
    (not_https, loopback_blocked, forbidden_target, unresolvable, invalid)."""

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


def upstream_refusal_reason(exc: ssrf_protection.ForbiddenTarget) -> str:
    """Loopback is refused only while the setting is off; metadata always."""
    return 'loopback_blocked' if exc.is_loopback else 'forbidden_target'


def validate_upstream_directory_url(url: str, label: str = 'Directory URL',
                                    allow_loopback: Optional[bool] = None) -> None:
    """The one door to an upstream ACME directory: https (RFC 8555 §6.1), then the SSRF guard
    with loopback as `acme.client.allow_loopback_upstream` says, the rule the transport follows,
    or as *allow_loopback* says for a request that also sets it."""
    if allow_loopback is None:
        allow_loopback = acme_allow_loopback_upstream()
    if not (url or '').startswith('https://'):
        raise UpstreamUrlRefused(f'{label} must use HTTPS', 'not_https')
    try:
        ssrf_protection.validate_url_not_cloud_metadata(
            url, allow_loopback=allow_loopback)
    except ssrf_protection.HostUnresolvable as exc:
        raise UpstreamUrlRefused(f'{label} cannot be resolved: {exc}', 'unresolvable') from exc
    except ssrf_protection.ForbiddenTarget as exc:
        reason = upstream_refusal_reason(exc)
        if reason == 'loopback_blocked':
            raise UpstreamUrlRefused(
                f'{label} is on this machine ({exc}): turn on allow_loopback_upstream in the '
                'ACME client settings to use a CA hosted here', reason) from exc
        raise UpstreamUrlRefused(f'{label} cannot target a cloud metadata endpoint ({exc})', reason) from exc
    except ValueError as exc:
        # A URL without a host: nothing to reach, refused as it is
        raise UpstreamUrlRefused(
            f'{label} is not usable: {str(exc).removeprefix("URL is not usable: ")}', 'invalid') from exc


def nonce_pool_pop(directory_url: str) -> Optional[str]:
    """Newest first, and anything older than NONCE_POOL_TTL_SEC is discarded
    rather than spent."""
    now = _now()
    with _pool_lock:
        entries = _nonce_pool.get(directory_url)
        nonce = None
        while entries:
            candidate, deposited = entries.pop()
            if now - deposited <= NONCE_POOL_TTL_SEC:
                nonce = candidate
                break
        if not entries:
            _nonce_pool.pop(directory_url, None)
        return nonce


def nonce_pool_push(directory_url: str, nonce: Optional[str]) -> None:
    """Keep a received nonce for *directory_url*; the oldest go beyond NONCE_POOL_MAX."""
    if not directory_url or not nonce:
        return
    now = _now()
    with _pool_lock:
        entries = _nonce_pool.setdefault(directory_url, [])
        if any(existing == nonce for existing, _ in entries):
            return
        entries.append((nonce, now))
        if len(entries) > NONCE_POOL_MAX:
            del entries[:len(entries) - NONCE_POOL_MAX]


def reset_nonce_pool() -> None:
    """Drop every pooled nonce (process-level cache, so also test-level)."""
    with _pool_lock:
        _nonce_pool.clear()


def fetch_nonce(nonce_url: str, *, timeout: int, verify: bool,
                headers: Optional[dict] = None,
                attempts: int = NONCE_FETCH_ATTEMPTS) -> str:
    """HEAD newNonce, retried with backoff, and return the Replay-Nonce.

    Raises the last exception when every attempt failed. The wait happens
    between attempts only -- sleeping after the last one delayed the failure
    without ever retrying it.
    """
    validate_outbound_acme_url(nonce_url)
    last_exc: Optional[Exception] = None
    for attempt in range(attempts):
        try:
            resp = ssrf_protection.safe_request_head(
                nonce_url,
                allow_loopback=acme_allow_loopback_upstream(),
                keep_https=True,
                timeout=timeout,
                verify=verify,
                headers=dict(headers) if headers else None,
            )
            resp.raise_for_status()
            return resp.headers['Replay-Nonce']
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning(
                f'newNonce fetch failed (attempt {attempt + 1}/{attempts}): {exc}')
            if attempt + 1 < attempts:
                time.sleep(2 * (attempt + 1))
    raise last_exc  # type: ignore[misc]


def bad_nonce_retry_value(resp) -> Optional[str]:
    """The fresh nonce to retry with when *resp* is a badNonce error, else None.

    RFC 8555 §6.5: a badNonce answer MUST carry a fresh nonce in Replay-Nonce,
    and the client SHOULD retry the request with it.
    """
    if getattr(resp, 'status_code', None) != 400:
        return None
    try:
        problem = resp.json()
    except Exception:  # noqa: BLE001 - any body that is not JSON
        return None
    if not isinstance(problem, dict) or problem.get('type') != BAD_NONCE:
        return None
    return resp.headers.get('Replay-Nonce') or None


def post_with_bad_nonce_retries(send, url: str, nonce: Optional[str] = None):
    """``send(nonce)`` once, then again with the Replay-Nonce of each badNonce
    answer (RFC 8555 §6.5), at most BAD_NONCE_RETRIES times."""
    resp = send(nonce)
    for _attempt in range(BAD_NONCE_RETRIES):
        fresh_nonce = bad_nonce_retry_value(resp)
        if not fresh_nonce:
            break
        logger.warning(f'Upstream rejected nonce on {url}, retrying with fresh nonce')
        resp = send(fresh_nonce)
    return resp

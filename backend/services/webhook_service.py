"""
Webhook Service - UCM
Sends HTTP notifications for certificate lifecycle events.
"""
import base64
from datetime import datetime, timedelta
from functools import partial
from models import db, SystemConfig, WebhookDelivery
from utils.encryption import SecretUnreadable, decrypt_required
import requests
import json
import hmac
import logging

import fips_mode
from services.delivery_outcomes import DeliveryOutcomes, clock_from
from services.scheduler_leader import cluster_utc_now
from utils.datetime_utils import utc_now, utc_isoformat, utc_iso_text
from utils.sqlite_wait import is_locked

logger = logging.getLogger(__name__)


def _json_default(value):
    """A datetime in a webhook body is UTC with its zone named ('Z'); anything else as text."""
    if isinstance(value, datetime):
        return utc_isoformat(value)
    return str(value)


# Headers that the operator-supplied custom_headers MUST NOT override
# (defence in depth — the API layer already filters these on write).
_RESERVED_HEADER_KEYS = {
    'content-type', 'user-agent', 'host', 'authorization',
    'cookie', 'content-length',
}
_RESERVED_HEADER_PREFIXES = ('x-ucm-',)


def _safe_custom_headers(custom: dict) -> dict:
    """Strip any reserved/security-critical headers from operator input."""
    if not isinstance(custom, dict):
        return {}
    out = {}
    for k, v in custom.items():
        if not isinstance(k, str):
            continue
        kl = k.lower()
        if kl in _RESERVED_HEADER_KEYS:
            continue
        if any(kl.startswith(p) for p in _RESERVED_HEADER_PREFIXES):
            continue
        out[k] = v
    return out


class WebhookEndpoint(db.Model):
    """Webhook endpoint configuration"""
    __tablename__ = 'webhook_endpoints'
    # Unique since migration 124: a restore tells endpoints apart by name.
    __table_args__ = (db.Index('uq_webhook_endpoints_name', 'name', unique=True),)

    VALID_AUTH_TYPES = ('none', 'bearer', 'basic', 'api_key', 'custom')

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    url = db.Column(db.String(500), nullable=False)
    secret = db.Column(db.String(255))  # For HMAC signature

    # Events to send
    events = db.Column(db.Text, default='[]')  # JSON array of event types

    # Filtering
    ca_filter = db.Column(db.String(100))  # Only for specific CA refid

    # Status
    enabled = db.Column(db.Boolean, default=True)
    last_success = db.Column(db.DateTime)
    last_failure = db.Column(db.DateTime)
    failure_count = db.Column(db.Integer, default=0)

    # Headers (JSON)
    custom_headers = db.Column(db.Text, default='{}')

    created_at = db.Column(db.DateTime, default=utc_now)

    # Auth fields (migration 036)
    auth_type = db.Column(db.String(20), nullable=False, default='none')
    _auth_token = db.Column(db.Text, nullable=True)
    auth_username = db.Column(db.String(255), nullable=True)
    auth_header_name = db.Column(db.String(100), nullable=True)

    # The body to send instead of the default one (#526, services/webhook_payload.py)
    payload_template = db.Column(db.Text, nullable=True)

    @property
    def auth_token(self):
        if not self._auth_token:
            return None
        try:
            from utils.encryption import decrypt_if_needed
            return decrypt_if_needed(self._auth_token)
        except Exception:
            logger.error(f"Failed to decrypt auth_token for webhook {self.id}")
            return self._auth_token

    @auth_token.setter
    def auth_token(self, value):
        if not value:
            self._auth_token = None
            return
        try:
            from utils.encryption import encrypt_if_needed
            self._auth_token = encrypt_if_needed(value)
        except Exception:
            logger.error(f"Failed to encrypt auth_token for webhook {self.id}")
            self._auth_token = value

    def get_events(self):
        try:
            return json.loads(self.events) if self.events else []
        except Exception:
            return []

    def get_headers(self):
        try:
            return json.loads(self.custom_headers) if self.custom_headers else {}
        except Exception:
            return {}

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'url': self.url,
            'events': self.get_events(),
            'ca_filter': self.ca_filter,
            'enabled': self.enabled,
            'last_success': utc_isoformat(self.last_success),
            'last_failure': utc_isoformat(self.last_failure),
            'failure_count': self.failure_count,
            'created_at': utc_isoformat(self.created_at),
            # Auth fields — token is NEVER included, only the boolean sentinel
            'auth_type': self.auth_type or 'none',
            'auth_token_set': bool(self._auth_token),
            'auth_username': self.auth_username,
            'auth_header_name': self.auth_header_name,
            # Header values may carry credentials: only whether some are set
            'custom_headers_set': bool(self.get_headers()),
            'payload_template': self.payload_template or None,
        }


_MAX_AUTH_TOKEN_BYTES = 8192


def _build_auth_header(webhook) -> dict:
    """Return dict of headers to merge into the outbound request.

    Returns {} for auth_type='none' or any misconfiguration (fail open
    from a transport perspective — the receiver will reject the request
    if auth is required, making the misconfiguration visible in logs).
    Never logs header *values*.
    """
    auth_type = (webhook.auth_type or 'none').strip().lower()

    if auth_type == 'none':
        return {}

    if auth_type not in WebhookEndpoint.VALID_AUTH_TYPES:
        logger.error(f"Webhook {getattr(webhook, 'id', '?')}: unknown auth_type '{auth_type}'")
        return {}

    token = webhook.auth_token
    if token and len(token.encode('utf-8')) > _MAX_AUTH_TOKEN_BYTES:
        logger.error(
            f"Webhook {getattr(webhook, 'id', '?')}: auth_token exceeds "
            f"{_MAX_AUTH_TOKEN_BYTES}-byte cap: dropping auth header"
        )
        return {}

    if auth_type == 'bearer':
        if not token:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: bearer auth_type but no token stored"
            )
            return {}
        return {'Authorization': f'Bearer {token}'}

    if auth_type == 'basic':
        username = webhook.auth_username or ''
        if not username:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: basic auth_type but auth_username is empty"
            )
            return {}
        if ':' in username:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: basic auth_username contains ':', invalid"
            )
            return {}
        if not token:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: basic auth_type but no token (password) stored"
            )
            return {}
        encoded = base64.b64encode(f'{username}:{token}'.encode('utf-8')).decode('ascii')
        return {'Authorization': f'Basic {encoded}'}

    if auth_type == 'api_key':
        header_name = webhook.auth_header_name or ''
        if not header_name:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: api_key auth_type but auth_header_name is empty"
            )
            return {}
        if header_name.lower() == 'authorization':
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: api_key auth_header_name must not be 'Authorization'"
            )
            return {}
        if not token:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: api_key auth_type but no token stored"
            )
            return {}
        return {header_name: token}

    if auth_type == 'custom':
        header_name = webhook.auth_header_name or ''
        if not header_name:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: custom auth_type but auth_header_name is empty"
            )
            return {}
        if not token:
            logger.error(
                f"Webhook {getattr(webhook, 'id', '?')}: custom auth_type but no token stored"
            )
            return {}
        return {header_name: token}

    # Unreachable given the membership check above, but defensive
    logger.error(f"Webhook {getattr(webhook, 'id', '?')}: unhandled auth_type '{auth_type}'")
    return {}


class WebhookService:
    """Service for sending webhook notifications"""
    
    # Event types — certificate lifecycle
    CERT_ISSUED = 'certificate.issued'
    CERT_REVOKED = 'certificate.revoked'
    CERT_UNHELD = 'certificate.unheld'
    CERT_RENEWED = 'certificate.renewed'
    CERT_EXPIRING = 'certificate.expiring'
    CERT_EXPIRED = 'certificate.expired'
    CERT_IMPORTED = 'certificate.imported'
    CERT_DELETED = 'certificate.deleted'
    # Scheduled auto-renewal could not renew it: once per failure, not per pass
    CERT_AUTO_RENEWAL_FAILED = 'certificate.auto_renewal_failed'
    # A renewal left a binding on the previous certificate (services.binding_attention)
    CERT_BINDING_LEFT_BEHIND = 'certificate.binding_left_behind'
    # A certificate or a CRL that did not reach its server, once UCM stops trying
    DEPLOYMENT_FAILED = 'deployment.failed'
    # CA lifecycle
    CA_CREATED = 'ca.created'
    CA_UPDATED = 'ca.updated'
    CA_DELETED = 'ca.deleted'
    # Its end, at the thresholds of services/ca/expiry_alerts.py
    CA_EXPIRING = 'ca.expiring'
    CA_EXPIRED = 'ca.expired'
    # CSR / approval workflow
    CSR_SUBMITTED = 'csr.submitted'
    CSR_APPROVED = 'csr.approved'
    CSR_REJECTED = 'csr.rejected'
    # Templates
    TEMPLATE_CREATED = 'template.created'
    TEMPLATE_UPDATED = 'template.updated'
    # ACME client
    ACME_PREFLIGHT = 'acme.preflight'
    ACME_RENEWAL_FAILED = 'acme_order.renewal_failed'
    ACME_REVOCATION_FAILED = 'acme_order.revocation_failed'
    # System updates (#301)
    UPDATE_AVAILABLE = 'system.update_available'
    # Trigger written, watcher will install on restart (#301 review R-01)
    UPDATE_INITIATED = 'system.update_initiated'
    # Emitted only after the watcher's durable result confirms the install
    UPDATE_INSTALLED = 'system.update_installed'
    UPDATE_FAILED = 'system.update_failed'

    ALL_EVENTS = [
        CERT_ISSUED, CERT_REVOKED, CERT_UNHELD, CERT_RENEWED, CERT_EXPIRING,
        CERT_EXPIRED, CERT_IMPORTED, CERT_DELETED, CERT_BINDING_LEFT_BEHIND, CERT_AUTO_RENEWAL_FAILED,
        DEPLOYMENT_FAILED,
        CA_CREATED, CA_UPDATED, CA_DELETED, CA_EXPIRING, CA_EXPIRED,
        CSR_SUBMITTED, CSR_APPROVED, CSR_REJECTED,
        TEMPLATE_CREATED, TEMPLATE_UPDATED,
        ACME_PREFLIGHT, ACME_RENEWAL_FAILED, ACME_REVOCATION_FAILED,
        UPDATE_AVAILABLE, UPDATE_INITIATED, UPDATE_INSTALLED, UPDATE_FAILED,
    ]

    # Retry policy for asynchronous delivery
    DEFAULT_MAX_ATTEMPTS = 5
    _BACKOFF_BASE_SECONDS = 60      # 1st retry ~1 min
    _BACKOFF_CAP_SECONDS = 3600     # capped at 1 h
    # How long a delivery POST may take. Named rather than inline so a test
    # can exercise an unreachable endpoint without waiting it out.
    DELIVERY_TIMEOUT_SECONDS = 10
    # The whole sending: name, every address, redirects, answer
    SEND_SECONDS = 30
    _CLAIM_LEASE_SECONDS = 120      # delivery lease; longer than SEND_SECONDS
                                    # so a crashed claim is reclaimed, not lost (#139)

    @staticmethod
    def send_event(event_type: str, payload: dict, ca_refid: str = None, meta: dict = None):
        """Publish a lifecycle event on the bus (never raises).

        The webhook subscriber turns it into durable, asynchronously-delivered
        WebhookDelivery rows — the triggering operation is never blocked on HTTP.
        """
        from services.events import event_bus
        event_bus.emit(event_type, payload, ca_refid, meta or {})

    @staticmethod
    def enqueue_deliveries(event_type: str, payload: dict, ca_refid: str = None, meta: dict = None):
        """Bus subscriber: queue one delivery per matching, enabled endpoint."""
        try:
            endpoints = WebhookEndpoint.query.filter_by(enabled=True).all()
        except Exception as e:
            logger.error(f"Webhook enqueue skipped ({event_type}): {e}")
            return

        if ca_refid is None:  # as the WebSocket rooms read it: a certificate names its CA
            ca_refid = (payload.get('certificate') or {}).get('caref')
        now = cluster_utc_now()  # next_attempt_at is a lease: one clock for every node
        payload_json = json.dumps(payload, default=_json_default)
        ts = utc_isoformat(now)
        queued = 0
        for endpoint in endpoints:
            subscribed = endpoint.get_events()
            if event_type not in subscribed and '*' not in subscribed:
                continue
            # An event of no known CA may be another client's: a filtered endpoint never gets it
            if endpoint.ca_filter and endpoint.ca_filter != ca_refid:
                continue
            db.session.add(WebhookDelivery(
                endpoint_id=endpoint.id,
                event_type=event_type,
                payload=payload_json,
                event_timestamp=ts,
                status=WebhookDelivery.STATUS_PENDING,
                next_attempt_at=now,
                max_attempts=WebhookService.DEFAULT_MAX_ATTEMPTS,
            ))
            queued += 1
        if not queued:
            return
        # This subscriber runs synchronously inside the originating request
        # (e.g. certificate issuance). Committing here must NOT expire the
        # caller's ORM instances, otherwise a freshly-created Certificate/CA
        # the caller still holds would be invalidated on next access and raise
        # ObjectDeletedError. Suspend expire-on-commit just for this commit
        # (on the underlying Session — the scoped_session proxy doesn't expose
        # the attribute).
        session = db.session()
        prev_expire = session.expire_on_commit
        try:
            session.expire_on_commit = False
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to queue webhook deliveries for {event_type}: {e}")
        finally:
            session.expire_on_commit = prev_expire

    @staticmethod
    def _build_body_json(event_type: str, payload: dict, timestamp: str) -> str:
        # A delivery queued before the times named their zone holds naive UTC
        return json.dumps({'event': event_type, 'timestamp': utc_iso_text(timestamp), 'data': payload},
                          default=_json_default)

    @staticmethod
    def _body_of(endpoint: WebhookEndpoint, event_type: str, payload: dict, timestamp: str) -> str:
        """The body *endpoint* receives, by its template as it is now; ValueError when it gives no JSON."""
        template = endpoint.payload_template
        if not (template or '').strip():
            return WebhookService._build_body_json(event_type, payload, timestamp)
        from services import webhook_payload
        try:
            return webhook_payload.render(template, event_type, utc_iso_text(timestamp), payload)
        except Exception as e:  # this delivery fails and says why, the others go on
            raise ValueError(f'Payload template not rendered: {e}') from e

    @staticmethod
    def _deliver(endpoint: WebhookEndpoint, event_type: str, payload: dict, timestamp: str):
        """Render and POST. Returns (ok, status_code, error)."""
        try:
            body = WebhookService._body_of(endpoint, event_type, payload, timestamp)
        except ValueError as e:
            logger.error(f'Webhook {endpoint.id}: {e}')
            return False, None, str(e)
        return WebhookService._perform_delivery(endpoint, event_type, body)

    @staticmethod
    def _open_secrets(endpoint: WebhookEndpoint):
        """The signing secret in plaintext; raises SecretUnreadable for any stored secret not opened."""
        secret_plain = decrypt_required(endpoint.secret, f'webhook {endpoint.id} secret')
        if endpoint._auth_token and (endpoint.auth_type or 'none').strip().lower() != 'none':
            decrypt_required(endpoint._auth_token, f'webhook {endpoint.id} auth token')
        return secret_plain

    @staticmethod
    def _perform_delivery(endpoint: WebhookEndpoint, event_type: str, body_json: str):
        """Build headers, sign, and POST. Returns (ok, status_code, error)."""
        # A stored secret this node cannot open stops the delivery: never sent unsigned or unauthenticated
        try:
            secret_plain = WebhookService._open_secrets(endpoint)
        except SecretUnreadable as e:
            logger.error(str(e))
            return False, None, str(e)
        body = body_json.encode('utf-8')  # the bytes signed are the bytes sent
        headers = {}
        headers.update(_safe_custom_headers(endpoint.get_headers()))
        headers.update(_build_auth_header(endpoint))
        headers.update({
            'Content-Type': 'application/json',
            'User-Agent': 'UCM-Webhook/2.0',
            'X-UCM-Event': event_type,
        })
        if secret_plain:
            # A secret saved before the switch may be short: FIPS refuses it on every module
            try:
                fips_mode.refuse_short_hmac_key(secret_plain.encode(), 'Webhook secret')
            except fips_mode.FipsRestricted as e:
                return False, None, str(e)
            # The one-shot call: on the 3.5 module the only one its HMAC key check sees
            signature = hmac.digest(secret_plain.encode(), body, 'sha256').hex()
            headers['X-UCM-Signature'] = f'sha256={signature}'

        from utils.ssrf_protection import Overdue, safe_request_post, within
        url = endpoint.url

        def send(limit):
            response = safe_request_post(url, data=body, headers=headers, stream=True,
                                         timeout=WebhookService.DELIVERY_TIMEOUT_SECONDS)
            response.close()  # the status is the answer, the body is not read
            if limit.fired:  # a connection cut in the headers can read as their end
                raise Overdue
            return response
        try:
            response = within(WebhookService.SEND_SECONDS, send)
            return bool(response.ok), response.status_code, (None if response.ok else f"HTTP {response.status_code}")
        except Overdue:
            return False, None, f"No answer in {WebhookService.SEND_SECONDS} s"
        except requests.RequestException as e:
            return False, None, str(e)
        except ValueError as e:  # SSRF / DNS rejection from safe_request_post
            return False, None, f"URL rejected: {e}"
        except Exception as e:
            return False, None, str(e)

    @staticmethod
    def _backoff_seconds(attempts: int) -> int:
        return min(WebhookService._BACKOFF_BASE_SECONDS * (2 ** max(attempts - 1, 0)),
                   WebhookService._BACKOFF_CAP_SECONDS)

    # Sent, not yet recorded: written before the next pass sends anything
    _outcomes = DeliveryOutcomes(WebhookDelivery, 'Webhook delivery')

    @staticmethod
    def process_pending_deliveries(limit: int = 50) -> dict:
        """Scheduler task: deliver due pending webhook deliveries with backoff.
        Raises, nothing sent, while the database is busy with another write."""
        WebhookService._outcomes.flush()
        now = cluster_utc_now()
        result = {'attempted': 0, 'delivered': 0, 'retry': 0, 'failed': 0}
        try:
            due = (WebhookDelivery.query
                   .filter(WebhookDelivery.status == WebhookDelivery.STATUS_PENDING,
                           WebhookDelivery.next_attempt_at <= now)
                   .order_by(WebhookDelivery.next_attempt_at.asc())
                   .limit(limit).all())
        except Exception as e:
            if is_locked(e):
                raise
            logger.error(f"Webhook delivery query failed: {e}")
            return result

        for d in due:
            # Atomic claim (#139): only one scheduler/worker may send a row.
            # Bump attempts + push next_attempt_at forward (a lease) in a single
            # conditional UPDATE; if another process already claimed it the
            # rowcount is 0 and we skip — one sender per attempt even
            # when the scheduler runs in multiple workers. A crashed claim is
            # reclaimed once the lease (next_attempt_at) elapses.
            from sqlalchemy import update as _sa_update
            claimed_at = cluster_utc_now()  # not the start of the pass: the ones before took their time
            ended = clock_from(claimed_at)
            lease = claimed_at + timedelta(seconds=WebhookService._CLAIM_LEASE_SECONDS)
            claimed = db.session.execute(
                _sa_update(WebhookDelivery)
                .where(WebhookDelivery.id == d.id,
                       WebhookDelivery.status == WebhookDelivery.STATUS_PENDING,
                       WebhookDelivery.next_attempt_at <= now)
                .values(attempts=(WebhookDelivery.attempts + 1),
                        next_attempt_at=lease)
            ).rowcount
            db.session.commit()
            if not claimed:
                continue  # already claimed by a concurrent scheduler
            db.session.refresh(d)

            result['attempted'] += 1
            endpoint = db.session.get(WebhookEndpoint, d.endpoint_id)
            if not endpoint or not endpoint.enabled:
                def refuse(row):
                    row.status = WebhookDelivery.STATUS_FAILED
                    row.last_error = 'Endpoint missing or disabled'
                result['failed'] += 1
                WebhookService._outcomes.settle(d.id, lease, refuse)
                continue

            ok, code, err = WebhookService._deliver(endpoint, d.event_type, json.loads(d.payload), d.event_timestamp)
            last = d.attempts >= (d.max_attempts or WebhookService.DEFAULT_MAX_ATTEMPTS)
            result['delivered' if ok else 'failed' if last else 'retry'] += 1
            WebhookService._outcomes.settle(d.id, lease, partial(
                WebhookService._write_outcome, ok=ok, code=code, err=err, last=last, now=ended()))
        if result['attempted']:
            logger.info(f"Webhook deliveries processed: {result}")
        return result
    
    @staticmethod
    def _write_outcome(row, ok, code, err, last, now):
        """What one attempt leaves on its delivery and on the endpoint."""
        row.last_response_code, row.last_error = code, err
        if ok:
            row.status, row.delivered_at = WebhookDelivery.STATUS_DELIVERED, now
        elif last:
            row.status = WebhookDelivery.STATUS_FAILED
        else:
            row.next_attempt_at = now + timedelta(seconds=WebhookService._backoff_seconds(row.attempts))
        endpoint = db.session.get(WebhookEndpoint, row.endpoint_id)
        if endpoint is None:
            return
        if ok:
            endpoint.last_success, endpoint.failure_count = now, 0
        else:
            endpoint.last_failure, endpoint.failure_count = now, (endpoint.failure_count or 0) + 1

    @staticmethod
    def test_endpoint(endpoint_id: int) -> tuple:
        """Test webhook endpoint with a test event: (success, message)."""
        return WebhookService.run_test(endpoint_id)[:2]

    @staticmethod
    def run_test(endpoint_id: int) -> tuple:
        """(success, message, reason): reason is the details.reason of a failed test."""
        endpoint = db.session.get(WebhookEndpoint, endpoint_id)
        if not endpoint:
            return False, "Endpoint not found", 'failed'
        # A secret this node cannot open is named before anything is sent
        try:
            WebhookService._open_secrets(endpoint)
        except SecretUnreadable as e:
            return False, str(e), 'secret_unreadable'
        
        test_payload = {
            'message': 'This is a test webhook from UCM',
            'endpoint_name': endpoint.name,
            'test_timestamp': utc_isoformat(utc_now())
        }
        # Test sends synchronously for immediate operator feedback (unlike real
        # lifecycle events, which are queued and delivered asynchronously).
        ok, code, err = WebhookService._deliver(endpoint, 'test', test_payload, utc_isoformat(utc_now()))
        if ok:
            return True, f"Success: {code}", None
        return False, f"Failed: {err or code}", 'failed'


# ---------------------------------------------------------------------------
# Lifecycle emit helpers — call these from business logic. Each is wrapped so
# a webhook problem can never propagate into (and abort) the operation that
# triggered it. send_event() is already non-raising; the extra guard here is
# belt-and-braces for payload construction.
# ---------------------------------------------------------------------------
def _emit(event_type: str, payload: dict, ca_refid: str = None, meta: dict = None):
    try:
        from services.events import event_bus
        event_bus.emit(event_type, payload, ca_refid, meta or {})
    except Exception as e:  # pragma: no cover - defensive
        logger.error(f"Event emit failed for {event_type}: {e}")


def _meta(actor=None, **extra):
    m = {k: v for k, v in extra.items() if v is not None}
    if actor is not None:
        m['actor'] = actor
    return m


def emit_cert_issued(cert: dict, ca_refid: str = None, actor: str = None):
    _emit(WebhookService.CERT_ISSUED, {'certificate': cert}, ca_refid, _meta(actor))


def emit_cert_revoked(cert: dict, reason: str = None, ca_refid: str = None, actor: str = None):
    _emit(WebhookService.CERT_REVOKED, {'certificate': cert, 'reason': reason}, ca_refid, _meta(actor, reason=reason))


def emit_cert_unheld(cert: dict, ca_refid: str = None, actor: str = None):
    _emit(WebhookService.CERT_UNHELD, {'certificate': cert}, ca_refid, _meta(actor))


def emit_cert_renewed(cert: dict, ca_refid: str = None, actor: str = None):
    _emit(WebhookService.CERT_RENEWED, {'certificate': cert}, ca_refid, _meta(actor))


def emit_cert_stored(cert: dict, old_serial, new_serial, first_event: str = None,
                     ca_refid: str = None, actor: str = None):
    """For a row that now holds a certificate: certificate.renewed when it held another
    one, *first_event* (default certificate.issued) when it held none readable, nothing
    when it held this one. Serials are compared as integers."""
    if old_serial is None:
        _emit(first_event or WebhookService.CERT_ISSUED, {'certificate': cert}, ca_refid, _meta(actor))
    elif int(old_serial) != int(new_serial):
        emit_cert_renewed(cert, ca_refid=ca_refid, actor=actor)


def emit_cert_expiring(cert: dict, days_left: int = None, ca_refid: str = None):
    _emit(WebhookService.CERT_EXPIRING, {'certificate': cert, 'days_left': days_left}, ca_refid)


def emit_cert_expired(cert: dict, ca_refid: str = None):
    _emit(WebhookService.CERT_EXPIRED, {'certificate': cert}, ca_refid)


def emit_cert_imported(cert: dict, ca_refid: str = None, actor: str = None):
    _emit(WebhookService.CERT_IMPORTED, {'certificate': cert}, ca_refid, _meta(actor))


def emit_cert_deleted(cert: dict, ca_refid: str = None, actor: str = None):
    _emit(WebhookService.CERT_DELETED, {'certificate': cert}, ca_refid, _meta(actor))


def emit_ca_created(ca: dict, actor: str = None):
    refid = ca.get('refid') if isinstance(ca, dict) else None
    _emit(WebhookService.CA_CREATED, {'ca': ca}, refid, _meta(actor))


def emit_ca_updated(ca: dict, actor: str = None, changes: dict = None):
    refid = ca.get('refid') if isinstance(ca, dict) else None
    _emit(WebhookService.CA_UPDATED, {'ca': ca}, refid, _meta(actor, changes=changes))


def emit_ca_deleted(ca: dict, actor: str = None):
    refid = ca.get('refid') if isinstance(ca, dict) else None
    _emit(WebhookService.CA_DELETED, {'ca': ca}, refid, _meta(actor))


def emit_cert_auto_renewal_failed(cert: dict, error: str, ca_refid: str = None):
    _emit(WebhookService.CERT_AUTO_RENEWAL_FAILED, {'certificate': cert, 'error': error}, ca_refid)


def emit_deployment_failed(failure: dict, ca_refid: str = None):
    """``failure``: certificate or ca, target, delivery_id, attempts, error (services/deploy/failures.py)."""
    _emit(WebhookService.DEPLOYMENT_FAILED, failure, ca_refid)


def emit_ca_expiring(ca: dict, days_left: int, threshold_days: int):
    _emit(WebhookService.CA_EXPIRING, {'ca': ca, 'days_left': days_left, 'threshold_days': threshold_days},
          ca.get('refid'))


def emit_ca_expired(ca: dict):
    _emit(WebhookService.CA_EXPIRED, {'ca': ca}, ca.get('refid'))


def _ca_refid_of(read, *args):
    """The refid *read* finds, None when it cannot: an event is announced even then."""
    try:
        # A savepoint: a failed lookup must not leave the caller's transaction aborted (PostgreSQL)
        with db.session.begin_nested():
            return read(*args)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"CA of a webhook event not read: {e}")
        return None


def _certificate_ca_refid(certificate_id):
    from models import Certificate
    row = db.session.get(Certificate, certificate_id) if certificate_id else None
    return row.caref if row else None


def _request_ca_refid(request: dict):
    """The CA an approval request is about, as its approvers are scoped: the one it names (by refid
    even once deleted), the CA to revoke, else the CA of its certificate."""
    from models import ApprovalRequest, CA
    from services.approval_gate import stored_ca
    from utils.row_id import row_of
    row = row_of(ApprovalRequest, request.get('id'))
    data = (row._stored() if row else None) or {}
    if data.get('ca_refid'):
        return str(data['ca_refid'])
    ca = row_of(CA, data.get('target_ca_id')) or stored_ca(data)
    return ca.refid if ca else _certificate_ca_refid(row.certificate_id if row else None)


def emit_csr_submitted(csr: dict, actor: str = None):
    _emit(WebhookService.CSR_SUBMITTED, {'csr': csr}, csr.get('caref'), _meta(actor))


def emit_csr_approved(csr: dict, actor: str = None):
    _emit(WebhookService.CSR_APPROVED, {'csr': csr}, _ca_refid_of(_request_ca_refid, csr), _meta(actor))


def emit_csr_rejected(csr: dict, reason: str = None, actor: str = None):
    _emit(WebhookService.CSR_REJECTED, {'csr': csr, 'reason': reason}, _ca_refid_of(_request_ca_refid, csr),
          _meta(actor, reason=reason))


def emit_template_created(template: dict, actor: str = None):
    _emit(WebhookService.TEMPLATE_CREATED, {'template': template}, None, _meta(actor))


def emit_template_updated(template: dict, actor: str = None):
    _emit(WebhookService.TEMPLATE_UPDATED, {'template': template}, None, _meta(actor))


def emit_acme_preflight(
    domains: list,
    ok: bool,
    mode: str,
    steps: list,
    actor: str = None,
):
    _emit(
        WebhookService.ACME_PREFLIGHT,
        {
            'domains': domains,
            'ok': ok,
            'mode': mode,
            'steps': steps,
        },
        None,
        _meta(actor),
    )


def emit_acme_renewal_failed(order: dict, failures: int, error: str, retry_daily: bool):
    _emit(
        WebhookService.ACME_RENEWAL_FAILED,
        {'order': order, 'renewal_failures': failures, 'error': error, 'retry_daily': retry_daily},
        _ca_refid_of(_certificate_ca_refid, order.get('certificate_id')),
        _meta('system'),
    )


def emit_acme_revocation_failed(order: dict, serial: str, error: str, attempts: int):
    _emit(
        WebhookService.ACME_REVOCATION_FAILED,
        {'order': order, 'serial_number': serial, 'error': error, 'attempts': attempts},
        _ca_refid_of(_certificate_ca_refid, order.get('certificate_id')),
        _meta('system'),
    )


def emit_update_available(update: dict):
    _emit(WebhookService.UPDATE_AVAILABLE, {'update': update}, None, _meta())


def emit_update_initiated(update: dict, actor: str = None):
    _emit(WebhookService.UPDATE_INITIATED, {'update': update}, None, _meta(actor))


def emit_update_installed(update: dict, actor: str = None):
    _emit(WebhookService.UPDATE_INSTALLED, {'update': update}, None, _meta(actor))


def emit_update_failed(update: dict, actor: str = None):
    _emit(WebhookService.UPDATE_FAILED, {'update': update}, None, _meta(actor))


# Backward-compatible aliases (previous names)
trigger_cert_issued = emit_cert_issued
trigger_cert_revoked = emit_cert_revoked


# Register the webhook delivery handler on the event bus exactly once. Importing
# this module (which the lifecycle emit_* helpers all do) wires the subscriber,
# so any bus event is turned into durable, async WebhookDelivery rows.
def _register_bus_subscriber():
    from services.events import event_bus, ALL
    if not getattr(_register_bus_subscriber, '_done', False):
        event_bus.subscribe(ALL, WebhookService.enqueue_deliveries)
        _register_bus_subscriber._done = True


_register_bus_subscriber()

"""The sending of a webhook ends before the lease of its claim does, whatever the receiver does, and one
that answers byte by byte does not hold the queue."""
import time
import uuid
from datetime import timedelta

import pytest

import utils.ssrf_protection as ssrf
from models import WebhookDelivery, db
from services import webhook_service as webhook_module
from services.webhook_service import WebhookEndpoint, WebhookService
from tests.test_deploy_push_time_limit import slow_api  # noqa: F401 (fixture)
from utils.datetime_utils import utc_now


@pytest.fixture
def receiver(app):
    with app.app_context():
        WebhookDelivery.query.delete()
        endpoint = WebhookEndpoint(name=f'slow-{uuid.uuid4().hex[:8]}', url='http://hook.example.test/x',
                                   events='["*"]', enabled=True)
        db.session.add(endpoint)
        db.session.commit()
        yield endpoint
        db.session.rollback()
        WebhookDelivery.query.delete()
        WebhookEndpoint.query.filter_by(id=endpoint.id).delete()
        db.session.commit()


def _queue(endpoint):
    row = WebhookDelivery(endpoint_id=endpoint.id, event_type='certificate.issued', payload='{"id": 1}',
                          event_timestamp='2027-01-01T00:00:00Z', next_attempt_at=utc_now())
    db.session.add(row)
    db.session.commit()
    return row


def test_the_limit_leaves_time_to_record_the_outcome_under_the_lease():
    assert 0 < WebhookService.SEND_SECONDS <= WebhookService._CLAIM_LEASE_SECONDS - 30


@pytest.mark.parametrize('path, delivered', [('headers', False), ('body', True)])
def test_a_receiver_that_answers_byte_by_byte(receiver, slow_api, monkeypatch, path, delivered):  # noqa: F811
    """Its status is the answer: the body is not waited for."""
    monkeypatch.setattr(ssrf, '_resolve_and_validate', lambda url, *a, **k: ('hook.example.test', ['127.0.0.1']))
    monkeypatch.setattr(WebhookService, 'SEND_SECONDS', 1)
    receiver.url = f'http://hook.example.test:{slow_api.port}/{path}'
    row = _queue(receiver)
    started = time.monotonic()
    WebhookService.process_pending_deliveries()
    assert time.monotonic() - started < 4
    assert len(slow_api.requests) == 1
    assert (row.status, row.last_response_code) == (('delivered', 200) if delivered else ('pending', None))
    assert row.last_error == (None if delivered else 'No answer in 1 s')


def test_each_delivery_of_a_pass_has_a_whole_lease(receiver, monkeypatch):
    clock = [utc_now() + timedelta(seconds=5)]
    monkeypatch.setattr(webhook_module, 'cluster_utc_now', lambda: clock[0])
    leases = []

    def perform(endpoint, event_type, body):
        row = WebhookDelivery.query.filter_by(attempts=1, status='pending').one()
        leases.append((row.next_attempt_at - clock[0]).total_seconds())
        clock[0] += timedelta(seconds=30)
        return True, 200, None
    monkeypatch.setattr(WebhookService, '_perform_delivery', staticmethod(perform))
    for _ in range(3):
        _queue(receiver)
    WebhookService.process_pending_deliveries()
    assert leases == [WebhookService._CLAIM_LEASE_SECONDS] * 3


def test_the_wait_before_a_retry_starts_at_the_end_of_the_sending(receiver, monkeypatch):
    ended = []

    def perform(endpoint, event_type, body):
        time.sleep(1.5)
        ended.append(utc_now())
        return False, 503, 'HTTP 503'
    monkeypatch.setattr(WebhookService, '_perform_delivery', staticmethod(perform))
    row = _queue(receiver)
    WebhookService.process_pending_deliveries()
    wait = (row.next_attempt_at - ended[0]).total_seconds()
    assert WebhookService._BACKOFF_BASE_SECONDS - 0.1 < wait < WebhookService._BACKOFF_BASE_SECONDS + 5

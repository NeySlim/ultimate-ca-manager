"""Every time a webhook sends names its zone: a receiver reads '2026-12-01T10:00:00' as its own
local time (tests/iso_dates.py). The bodies are captured at the HTTP post, after real events."""
import json
import uuid
from datetime import datetime, timedelta

import pytest

from models import db, WebhookDelivery
from services.webhook_service import WebhookEndpoint, WebhookService, _emit
from tests.iso_dates import naive_times
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


class _Ok:
    ok = True
    status_code = 200

    def close(self):
        pass


@pytest.fixture
def sent(app, monkeypatch):
    """The JSON bodies POSTed to an endpoint subscribed to every event."""
    bodies = []

    def _post(url, data=None, **kwargs):
        bodies.append(json.loads(data))
        return _Ok()
    monkeypatch.setattr('utils.ssrf_protection.safe_request_post', _post)
    with app.app_context():
        db.session.rollback()
        WebhookDelivery.query.delete()
        ep = WebhookEndpoint(name=f'zone-{uuid.uuid4().hex[:8]}', url='https://example.invalid/zone',
                             events=json.dumps(['*']), enabled=True)
        db.session.add(ep)
        db.session.commit()
        ep_id = ep.id
    yield bodies
    with app.app_context():
        WebhookDelivery.query.delete()
        db.session.delete(db.session.get(WebhookEndpoint, ep_id))
        db.session.commit()


def _deliver(app):
    with app.app_context():
        WebhookService.process_pending_deliveries(limit=500)


def test_lifecycle_events_send_times_with_a_zone(app, auth_client, create_ca, create_cert, sent):
    from models import Certificate
    from services.expiry_alert_service import _emit_expiry_webhooks
    ca = create_ca(cn='Zone Webhook CA')
    cert = create_cert(cn='zone-webhook.example.com', ca_id=ca['id'])
    expiring = create_cert(cn='zone-expiring.example.com', ca_id=ca['id'])
    r = auth_client.post(f"/api/v2/certificates/{cert['id']}/revoke",
                         data=json.dumps({'reason': 'superseded'}), content_type='application/json')
    assert r.status_code == 200, r.data
    with app.app_context():
        db.session.get(Certificate, expiring['id']).valid_to = utc_now() + timedelta(days=5)
        db.session.commit()
        _emit_expiry_webhooks(expiring=True)
        queued = [d.event_timestamp for d in WebhookDelivery.query.all()]
    assert queued and naive_times(queued) == []
    _deliver(app)

    events = {b['event'] for b in sent}
    assert {'ca.created', 'certificate.issued', 'certificate.revoked', 'certificate.expiring'} <= events, events
    assert [p for b in sent for p in naive_times(b)] == []


def test_a_datetime_in_a_payload_is_sent_as_utc_with_z(app, sent):
    with app.app_context():
        _emit('certificate.issued', {'certificate': {'id': 0, 'seen_at': datetime(2026, 12, 1, 10, 0, 0)}})
    _deliver(app)
    body = next(b for b in sent if b['data']['certificate'].get('id') == 0)
    assert body['data']['certificate']['seen_at'] == '2026-12-01T10:00:00Z'
    assert naive_times(body) == []


def test_a_delivery_queued_with_a_naive_time_is_sent_with_its_zone(app, sent):
    """A delivery queued before the upgrade holds a naive UTC time: it leaves with 'Z'."""
    with app.app_context():
        ep_id = WebhookEndpoint.query.filter(WebhookEndpoint.name.like('zone-%')).first().id
        db.session.add(WebhookDelivery(endpoint_id=ep_id, event_type='ca.updated', payload='{"ca": {"id": 0}}',
                                       event_timestamp='2026-12-01T10:00:00.123456', status='pending',
                                       next_attempt_at=utc_now(), max_attempts=5))
        db.session.commit()
    _deliver(app)
    body = next(b for b in sent if b['event'] == 'ca.updated')
    assert body['timestamp'] == '2026-12-01T10:00:00.123456Z'


def test_the_test_event_sends_times_with_a_zone(app, sent):
    with app.app_context():
        ep_id = WebhookEndpoint.query.filter(WebhookEndpoint.name.like('zone-%')).first().id
        ok, _ = WebhookService.test_endpoint(ep_id)
    assert ok
    assert len(sent) == 1 and sent[0]['event'] == 'test'
    assert naive_times(sent[0]) == []

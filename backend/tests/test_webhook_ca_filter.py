"""A webhook limited to one CA receives the events of that CA and no other: an event whose CA is
another one, or is not known, never reaches it."""
import json

import pytest

from models import CA, ApprovalRequest, Certificate, WebhookDelivery, db
from services import webhook_service as ws
from services.webhook_service import WebhookEndpoint
from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def two_clients(app, create_ca):
    """Two CAs, and a webhook filtered on the first; ``got()`` empties and names what it was sent."""
    north, south = (create_ca(cn=f'Webhook {side} CA') for side in ('North', 'South'))
    with app.app_context():
        refids = [db.session.get(CA, ca['id']).refid for ca in (north, south)]
        endpoint = WebhookEndpoint(name='north-only', url='https://example.invalid/h', events='["*"]',
                                   enabled=True, ca_filter=refids[0])
        db.session.add(endpoint)
        db.session.commit()
        eid = endpoint.id

        def got():
            rows = WebhookDelivery.query.filter_by(endpoint_id=eid).order_by(WebhookDelivery.id).all()
            seen = [r.event_type for r in rows]
            WebhookDelivery.query.filter_by(endpoint_id=eid).delete()
            db.session.commit()
            return seen
        yield north['id'], south['id'], refids, got
        db.session.rollback()
        WebhookDelivery.query.filter_by(endpoint_id=eid).delete()
        WebhookEndpoint.query.filter_by(id=eid).delete()
        ApprovalRequest.query.filter(ApprovalRequest.requester_comment == 'webhook-ca-filter').delete()
        db.session.commit()


def _request(kind, data, certificate_id=None):
    row = ApprovalRequest(request_type=kind, request_data=json.dumps(data), certificate_id=certificate_id,
                          status='rejected', requester_comment='webhook-ca-filter')
    db.session.add(row)
    db.session.commit()
    return row.to_dict()


def test_an_event_of_no_known_ca_is_left_out(two_clients):
    _north, _south, _refids, got = two_clients
    ws.emit_csr_submitted({'id': 1, 'caref': None})
    ws.emit_cert_imported({'id': 1, 'caref': None}, ca_refid=None)
    ws.emit_template_created({'id': 1})
    ws.emit_acme_preflight(['other.example'], True, 'dry', [])
    ws.emit_acme_renewal_failed({'id': 1, 'certificate_id': None}, 1, 'x', False)
    ws.emit_acme_revocation_failed({'id': 1}, '01', 'x', 1)
    ws.emit_update_available({'latest_version': '9'})
    ws.emit_csr_rejected({'id': 999999})
    assert got() == []


def test_requests_follow_the_ca_they_name(two_clients):
    north, south, refids, got = two_clients
    for i, expected in ((0, ['csr.approved', 'csr.rejected']), (1, [])):
        ca_id, refid = (north, south)[i], refids[i]
        cert = Certificate(refid=f'webhook-filter-{i}', descr='x', caref=refid, serial_number=str(77000 + i))
        db.session.add(cert)
        db.session.commit()
        for request in (
                _request('certificate', {'ca_refid': refid, 'cn': 'a'}),
                _request('certificate', {'ca_id': ca_id, 'cn': 'a'}),
                _request('acme_order', {'ca_refid': refid}),
                _request('renewal', {'cn': 'a'}, certificate_id=cert.id),
                _request('revocation', {'reason': 'superseded'}, certificate_id=cert.id),
                _request('ca_revocation', {'target_ca_id': ca_id, 'ca_id': (south, north)[i]})):
            ws.emit_csr_approved(request)
            ws.emit_csr_rejected(request, reason='no', actor='admin')
            assert got() == expected, (request['request_type'], i)


def test_a_request_of_a_deleted_ca_still_names_it(two_clients):
    """Its requests are closed with the CA: the refid stored in them is what the filter holds."""
    _north, _south, refids, got = two_clients
    request = _request('certificate', {'ca_refid': refids[0], 'cn': 'a'})
    with db.session.no_autoflush:
        ws.emit_csr_rejected(request, reason='CA deleted')
    assert got() == ['csr.rejected']


def test_certificates_and_orders_follow_their_ca(two_clients):
    _north, _south, refids, got = two_clients
    for refid, expected in ((refids[0], 1), (refids[1], 0)):
        cert = Certificate(refid=f'webhook-order-{expected}', descr='x', caref=refid, serial_number=str(78000 + expected))
        db.session.add(cert)
        db.session.commit()
        order = {'id': 1, 'certificate_id': cert.id}
        ws.emit_acme_renewal_failed(order, 1, 'x', False)
        ws.emit_acme_revocation_failed(order, '01', 'x', 1)
        ws.emit_cert_issued(cert.to_dict())  # the certificate names its CA when the caller does not
        ws.emit_csr_submitted(cert.to_dict())
        ws.emit_ca_updated({'refid': refid})
        assert got() == ['acme_order.renewal_failed', 'acme_order.revocation_failed', 'certificate.issued',
                         'csr.submitted', 'ca.updated'] * expected


def test_a_csr_deposited_for_nobody_is_not_told_to_a_filtered_webhook(auth_client, two_clients):
    """The case reported: the request of another client, through the API."""
    _north, _south, _refids, got = two_clients
    r = auth_client.post('/api/v2/csrs', json={'cn': 'secret-merger.south.example', 'key_type': 'EC-P256'})
    assert r.status_code in (200, 201), r.data
    assert got() == []


def test_a_filter_names_a_ca(auth_client, two_clients):
    north, south, refids, _got = two_clients
    body = {'name': 'filter-names-a-ca', 'url': 'https://example.com/h', 'events': ['*']}
    for wrong in ('2', 'Webhook North CA', [north, south], 999999, 10 ** 30, True, {'id': 1}):
        r = auth_client.post('/api/v2/webhooks', json={**body, 'ca_filter': wrong})
        assert r.status_code == 400 and get_json(r)['details']['field'] == 'ca_filter', (wrong, r.data)
    r = auth_client.post('/api/v2/webhooks', json={**body, 'ca_filter': north})
    assert r.status_code == 201, r.data
    hook = get_json(r)['data']
    try:
        assert hook['ca_filter'] == refids[0]
        url = f"/api/v2/webhooks/{hook['id']}"
        assert get_json(auth_client.put(url, json={'ca_filter': refids[1]}))['data']['ca_filter'] == refids[1]
        assert auth_client.put(url, json={'ca_filter': 'nothing'}).status_code == 400
        assert get_json(auth_client.get(url))['data']['ca_filter'] == refids[1]
        # A CA deleted since: the form sends the filter back as it is
        WebhookEndpoint.query.filter_by(id=hook['id']).update({'ca_filter': 'gone-ca'})
        db.session.commit()
        r = auth_client.put(url, json={'ca_filter': 'gone-ca', 'enabled': False})
        assert r.status_code == 200 and get_json(r)['data']['ca_filter'] == 'gone-ca'
        assert get_json(auth_client.put(url, json={'ca_filter': ''}))['data']['ca_filter'] is None
    finally:
        auth_client.delete(f"/api/v2/webhooks/{hook['id']}")

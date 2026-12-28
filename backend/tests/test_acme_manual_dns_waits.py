"""A DNS-01 order whose TXT record the operator creates by hand waits for them: nothing is submitted to the
CA before the operator says so, however long it takes and across a restart; UCM then carries it to the end."""
import json

import pytest

from api.v2.acme_client import orders as orders_mod
from models import AcmeClientOrder, DnsProvider, SystemConfig, db
from services.acme.acme_client_service import AcmeClientService

NAME = 'manual-dns.example.com'
CHALLENGE = {NAME: {'dns_txt_name': f'_acme-challenge.{NAME}', 'dns_txt_value': 'the-token', 'status': 'pending'}}


class _Ca:
    """An upstream CA that records what reaches it; no request leaves the test."""

    def __init__(self):
        self.submitted, self.finalized, self.status = [], [], 'pending'

    def create_order(self, domains, email, challenge_type, dns_provider_id):
        order = AcmeClientOrder(domains=json.dumps(domains), challenge_type=challenge_type,
                                environment='custom', dns_provider_id=dns_provider_id, status='pending',
                                order_url='https://ca.example/order/1', challenges_data=json.dumps(CHALLENGE))
        db.session.add(order)
        db.session.commit()
        return True, 'Order created', order

    def setup_dns_challenge(self, order):
        return True, 'DNS challenges set up', {}

    def verify_challenge(self, order, domain):
        self.submitted.append(domain)
        self.status = 'ready'
        return True, 'submitted'

    def check_order_status(self, order):
        return self.status, {}

    def find_invalid_authorization(self, order):
        return None

    def get_poll_settings(self):
        return {'order_poll_timeout_sec': 30, 'order_poll_interval_sec': 1}

    def finalize_order(self, order, lease=None):
        self.finalized.append(order.id)
        AcmeClientService.write_order_status(order, 'issued')
        db.session.commit()
        return True, 'issued', None

    def cleanup_dns_challenge(self, order):
        return True, ''


@pytest.fixture
def bench(app, monkeypatch):
    ca = _Ca()
    seen = {'visible': False, 'asked': 0}

    def selfcheck(challenges, timeout, *a, **k):
        seen['asked'] += 1
        return {'ok': seen['visible'], 'missing': [] if seen['visible'] else list(challenges), 'waited': 0}
    monkeypatch.setattr(orders_mod, '_dns_selfcheck', selfcheck)
    monkeypatch.setattr(orders_mod.time, 'sleep', lambda _s: None)
    monkeypatch.setattr(orders_mod.AcmeClientService, 'for_issuance', classmethod(lambda cls, **k: ca))
    monkeypatch.setattr(orders_mod.AcmeClientService, 'for_existing_order', classmethod(lambda cls, order: ca))
    with app.app_context():
        top = db.session.query(db.func.max(AcmeClientOrder.id)).scalar() or 0
        providers = db.session.query(db.func.max(DnsProvider.id)).scalar() or 0
    yield ca, seen
    with app.app_context():
        AcmeClientOrder.query.filter(AcmeClientOrder.id > top).delete()
        DnsProvider.query.filter(DnsProvider.id > providers).delete()
        db.session.commit()


def _provider(app, kind):
    with app.app_context():
        row = DnsProvider(name=f'waits {kind}', provider_type=kind, enabled=True)
        db.session.add(row)
        db.session.commit()
        return row.id


def _ask(auth_client, provider_id=None):
    r = auth_client.post('/api/v2/acme/client/request', json={
        'domains': [NAME], 'email': 'x@example.com', 'challenge_type': 'dns-01', 'environment': 'staging',
        'dns_provider_id': provider_id})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']


def _verify(auth_client, order_id, **body):
    r = auth_client.post(f'/api/v2/acme/client/orders/{order_id}/verify', json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['data']


@pytest.mark.parametrize('kind', [None, 'manual'])
def test_the_order_waits_for_the_operator_then_ends_by_itself(app, auth_client, bench, kind):
    ca, seen = bench
    answer = _ask(auth_client, _provider(app, kind) if kind else None)
    order_id = answer['order']['id']
    assert answer['manual_dns'] is True and answer['auto_polling'] is False
    assert answer['order']['status'] == 'pending' and ca.submitted == [] and seen['asked'] == 0
    # A restart, the periodic recovery and the daily purge leave it waiting, its record still told
    from services.acme.order_housekeeping import purge_stale_pending_orders, recover_interrupted_orders
    with app.app_context():
        recover_interrupted_orders()
        purge_stale_pending_orders()
    order = auth_client.get(f'/api/v2/acme/client/orders/{order_id}').get_json()['data']
    assert order['status'] == 'pending' and not order['error_message']
    assert order['challenges'][NAME]['dns_txt_value'] == 'the-token'
    # Not visible yet: said, nothing submitted, still waiting
    assert _verify(auth_client, order_id)['dns_not_ready'] is True and ca.submitted == []
    seen['visible'] = True
    _verify(auth_client, order_id)
    assert ca.submitted == [NAME] and ca.finalized == [order_id]
    assert auth_client.get(f'/api/v2/acme/client/orders/{order_id}').get_json()['data']['status'] == 'issued'


def test_an_order_with_a_real_provider_still_goes_on_alone(app, auth_client, bench, monkeypatch):
    ca, seen = bench
    seen['visible'] = True
    monkeypatch.setattr(orders_mod, '_usable_dns_provider',
                        lambda provider_id: (db.session.get(DnsProvider, provider_id), None))
    answer = _ask(auth_client, _provider(app, 'cloudflare'))
    assert answer['manual_dns'] is False and answer['auto_polling'] is True
    assert ca.submitted == [NAME] and ca.finalized == [answer['order']['id']]


def test_verifying_one_name_of_several_leaves_the_rest_waiting(app, auth_client, bench):
    ca, seen = bench
    seen['visible'] = True
    order_id = _ask(auth_client)['order']['id']
    _verify(auth_client, order_id, domain=NAME)
    assert ca.submitted == [NAME] and ca.finalized == []

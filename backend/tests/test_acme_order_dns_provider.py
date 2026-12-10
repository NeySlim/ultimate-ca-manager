"""Changing the DNS provider of an existing ACME client order, one at a time and in bulk (#495)."""
import json
from datetime import datetime
import uuid
from unittest.mock import MagicMock, patch

import pytest

from models import AuditLog, DnsProvider, db
from models.acme_models import AcmeClientOrder
from services import acme_renewal_service as renew_mod


@pytest.fixture
def make(app):
    made = {'orders': [], 'providers': []}

    def provider(ptype='gandi', **fields):
        row = DnsProvider(name=f'p495-{uuid.uuid4().hex[:8]}', provider_type=ptype, credentials='{}', **fields)
        db.session.add(row)
        db.session.commit()
        made['providers'].append(row.id)
        return row

    def order(**fields):
        values = dict(domains=json.dumps([f'{uuid.uuid4().hex[:8]}.example.com']), environment='production',
                      challenge_type='dns-01', status='issued', renewal_enabled=True, key_type='EC-P256')
        values.update(fields)
        row = AcmeClientOrder(**values)
        db.session.add(row)
        db.session.commit()
        made['orders'].append(row.id)
        return row

    with app.app_context():
        yield type('Make', (), {'provider': staticmethod(provider), 'order': staticmethod(order)})
        db.session.rollback()
        AcmeClientOrder.query.filter(AcmeClientOrder.id.in_(made['orders'])).delete(synchronize_session=False)
        DnsProvider.query.filter(DnsProvider.id.in_(made['providers'])).delete(synchronize_session=False)
        db.session.commit()


def _patch(client, order_id, body):
    return client.patch(f'/api/v2/acme/client/orders/{order_id}', data=json.dumps(body),
                        content_type='application/json')


def _bulk(client, body):
    return client.post('/api/v2/acme/client/orders/bulk/dns-provider', data=json.dumps(body),
                       content_type='application/json')


def _provider_of(order_id):
    db.session.expire_all()
    return db.session.get(AcmeClientOrder, order_id).dns_provider_id


def test_a_manual_order_moves_to_an_automatic_provider_and_is_audited(make, auth_client):
    manual, auto = make.provider('manual'), make.provider('gandi')
    order = make.order(dns_provider_id=manual.id)
    r = _patch(auth_client, order.id, {'dns_provider_id': auto.id})
    assert r.status_code == 200 and r.get_json()['data']['dns_provider_id'] == auto.id
    assert _provider_of(order.id) == auto.id
    entry = (AuditLog.query.filter_by(action='acme_order_update', resource_id=str(order.id))
             .order_by(AuditLog.id.desc()).first())
    assert manual.name in entry.details and auto.name in entry.details
    assert entry.username == 'admin' and entry.entry_hash


def test_the_next_renewal_uses_the_new_provider(make, auth_client):
    manual, auto = make.provider('manual'), make.provider('gandi')
    order = make.order(dns_provider_id=manual.id)
    client = MagicMock()
    client.create_order.return_value = (False, 'stop here', None)
    with pytest.raises(renew_mod.RenewalBlocked):
        renew_mod._renew_with_new_order(client, order, None, None, None)
    assert _patch(auth_client, order.id, {'dns_provider_id': auto.id}).status_code == 200
    order = db.session.get(AcmeClientOrder, order.id)
    with patch.object(renew_mod.dns_providers, 'create_provider'), \
            patch.object(renew_mod.dns_providers, 'saved_credentials', return_value={}):
        with pytest.raises(Exception) as exc:
            renew_mod._renew_with_new_order(client, order, None, None, None)
    assert not isinstance(exc.value, renew_mod.RenewalBlocked)
    assert client.create_order.call_args.kwargs['dns_provider_id'] == auto.id


def test_going_back_to_manual_is_allowed(make, auth_client):
    manual, auto = make.provider('manual'), make.provider('gandi')
    order = make.order(dns_provider_id=auto.id)
    assert _patch(auth_client, order.id, {'dns_provider_id': manual.id}).status_code == 200
    assert _provider_of(order.id) == manual.id


def test_null_goes_back_to_manual_dns_like_an_order_placed_without_provider(make, auth_client):
    auto = make.provider('gandi')
    order = make.order()
    assert _patch(auth_client, order.id, {'dns_provider_id': auto.id}).status_code == 200
    r = _patch(auth_client, order.id, {'dns_provider_id': None})
    assert r.status_code == 200 and r.get_json()['data']['dns_provider_id'] is None
    assert _provider_of(order.id) is None
    entry = (AuditLog.query.filter_by(action='acme_order_update', resource_id=str(order.id))
             .order_by(AuditLog.id.desc()).first())
    assert auto.name in entry.details and 'manual DNS' in entry.details


@pytest.mark.parametrize('fields, code', [({'challenge_type': 'http-01'}, 400), ({'is_proxy_order': True}, 409),
                                          ({'status': 'pending'}, 409)])
def test_null_keeps_the_order_checks(make, auth_client, fields, code):
    auto = make.provider('gandi')
    order = make.order(dns_provider_id=auto.id, **fields)
    assert _patch(auth_client, order.id, {'dns_provider_id': None}).status_code == code
    assert _provider_of(order.id) == auto.id


def test_provider_and_renewal_flag_together(make, auth_client):
    auto = make.provider('gandi')
    order = make.order(renewal_enabled=True)
    r = _patch(auth_client, order.id, {'dns_provider_id': auto.id, 'renewal_enabled': False})
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['dns_provider_id'] == auto.id and data['renewal_enabled'] is False


def test_a_disabled_provider_is_refused(make, auth_client):
    off = make.provider('gandi', enabled=False)
    order = make.order()
    assert _patch(auth_client, order.id, {'dns_provider_id': off.id}).status_code == 400
    assert _provider_of(order.id) is None


def test_an_unknown_provider_is_refused(make, auth_client):
    order = make.order()
    assert _patch(auth_client, order.id, {'dns_provider_id': 99999999}).status_code == 404


@pytest.mark.parametrize('value', ['3', True, 1.5])
def test_a_provider_id_that_is_not_an_integer_is_refused(make, auth_client, value):
    order = make.order()
    assert _patch(auth_client, order.id, {'dns_provider_id': value}).status_code == 400


def test_an_http01_order_is_refused(make, auth_client):
    auto = make.provider('gandi')
    order = make.order(challenge_type='http-01')
    assert _patch(auth_client, order.id, {'dns_provider_id': auto.id}).status_code == 400


def test_a_proxy_order_is_refused(make, auth_client):
    auto = make.provider('gandi')
    order = make.order(is_proxy_order=True)
    assert _patch(auth_client, order.id, {'dns_provider_id': auto.id}).status_code == 409


def test_the_renewal_of_another_order_is_refused(make, auth_client):
    auto = make.provider('gandi')
    parent = make.order()
    child = make.order(renewal_of_order_id=parent.id)
    assert _patch(auth_client, child.id, {'dns_provider_id': auto.id}).status_code == 409


def test_an_apex_and_wildcard_order_is_refused_like_at_creation(make, auth_client):
    auto = make.provider('gandi')
    order = make.order(domains=json.dumps(['example.org', '*.example.org']))
    with patch('api.v2.acme_client.orders.AcmeClientService.single_txt_value_refusal',
               return_value='one TXT value only') as refusal:
        r = _patch(auth_client, order.id, {'dns_provider_id': auto.id})
    assert r.status_code == 400 and 'one TXT value' in r.get_json()['message']
    refusal.assert_called_once()
    assert _provider_of(order.id) is None


@pytest.mark.parametrize('body', [{}, {'status': 'issued'}, {'renewal_enabled': True, 'status': 'x'}])
def test_unknown_keys_are_still_refused(make, auth_client, body):
    order = make.order()
    assert _patch(auth_client, order.id, body).status_code == 400


def test_renewal_flag_alone_is_unchanged(make, auth_client):
    order = make.order()
    r = _patch(auth_client, order.id, {'renewal_enabled': False})
    assert r.status_code == 200 and r.get_json()['data']['renewal_enabled'] is False


def test_bulk_moves_two_and_reports_the_refused_one(make, auth_client):
    manual, auto = make.provider('manual'), make.provider('gandi')
    a, b = make.order(dns_provider_id=manual.id), make.order(dns_provider_id=manual.id)
    proxy = make.order(is_proxy_order=True)
    r = _bulk(auth_client, {'ids': [a.id, proxy.id, b.id, 99999999], 'dns_provider_id': auto.id})
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['success'] == [a.id, b.id]
    assert {f['id'] for f in data['failed']} == {proxy.id, 99999999}
    assert 'proxy' in next(f for f in data['failed'] if f['id'] == proxy.id)['error']
    assert _provider_of(a.id) == auto.id and _provider_of(b.id) == auto.id
    assert _provider_of(proxy.id) is None


def test_bulk_moves_orders_back_to_manual_dns(make, auth_client):
    auto = make.provider('gandi')
    a, b = make.order(dns_provider_id=auto.id), make.order(dns_provider_id=auto.id, challenge_type='http-01')
    data = _bulk(auth_client, {'ids': [a.id, b.id], 'dns_provider_id': None}).get_json()['data']
    assert data['success'] == [a.id] and [f['id'] for f in data['failed']] == [b.id]
    assert _provider_of(a.id) is None and _provider_of(b.id) == auto.id


def test_bulk_refuses_a_disabled_provider_and_bad_bodies(make, auth_client):
    off = make.provider('gandi', enabled=False)
    order = make.order()
    assert _bulk(auth_client, {'ids': [order.id], 'dns_provider_id': off.id}).status_code == 400
    assert _bulk(auth_client, {'ids': [order.id], 'dns_provider_id': 99999999}).status_code == 404
    assert _bulk(auth_client, {'ids': [order.id]}).status_code == 400
    assert _bulk(auth_client, {'dns_provider_id': off.id}).status_code == 400
    assert _bulk(auth_client, {'ids': list(range(101)), 'dns_provider_id': off.id}).status_code == 400


def test_a_failed_audit_write_does_not_undo_the_provider_change(make, auth_client):
    a, b = make.provider('manual'), make.provider('gandi')
    single, bulked = make.order(dns_provider_id=a.id), make.order(dns_provider_id=a.id)
    with patch('services.audit.core.append_entry', side_effect=RuntimeError('ledger down')):
        assert _patch(auth_client, single.id, {'dns_provider_id': b.id}).status_code == 200
        data = _bulk(auth_client, {'ids': [bulked.id], 'dns_provider_id': b.id}).get_json()['data']
    assert _provider_of(single.id) == b.id
    assert data['success'] == [bulked.id] and _provider_of(bulked.id) == b.id


@pytest.mark.parametrize('status', ['pending', 'validating', 'processing', 'valid'])
def test_an_order_in_flight_keeps_its_provider(make, auth_client, status):
    a, b = make.provider('manual'), make.provider('gandi')
    order = make.order(dns_provider_id=a.id, status=status)
    r = _patch(auth_client, order.id, {'dns_provider_id': b.id})
    assert r.status_code == 409 and _provider_of(order.id) == a.id
    data = _bulk(auth_client, {'ids': [order.id], 'dns_provider_id': b.id}).get_json()['data']
    assert data['success'] == [] and _provider_of(order.id) == a.id


@pytest.mark.parametrize('status', ['issued', 'invalid', 'expired'])
def test_a_settled_order_moves(make, auth_client, status):
    a, b = make.provider('manual'), make.provider('gandi')
    order = make.order(dns_provider_id=a.id, status=status)
    assert _patch(auth_client, order.id, {'dns_provider_id': b.id}).status_code == 200


def test_an_order_whose_lease_is_held_keeps_its_provider(make, auth_client):
    from services.acme.order_lease import OrderLease
    a, b = make.provider('manual'), make.provider('gandi')
    order = make.order(dns_provider_id=a.id)
    assert OrderLease.take(order.id) is not None
    assert _patch(auth_client, order.id, {'dns_provider_id': b.id}).status_code == 409
    assert _provider_of(order.id) == a.id


def test_bulk_does_not_take_a_boolean_for_an_order_id(make, auth_client):
    manual, auto = make.provider('manual'), make.provider('gandi')
    order = db.session.get(AcmeClientOrder, 1) or make.order(id=1)
    original = order.dns_provider_id  # order 1 may belong to another test: put it back
    order.dns_provider_id = manual.id
    db.session.commit()
    try:
        data = _bulk(auth_client, {'ids': [True], 'dns_provider_id': auto.id}).get_json()['data']
        assert data['success'] == [] and data['failed'][0]['error'] == 'Order not found'
        assert _provider_of(1) == manual.id
    finally:
        db.session.rollback()
        db.session.get(AcmeClientOrder, 1).dns_provider_id = original
        db.session.commit()


def test_bulk_treats_a_repeated_id_once(make, auth_client):
    manual, auto = make.provider('manual'), make.provider('gandi')
    a, b = make.order(dns_provider_id=manual.id), make.order(dns_provider_id=manual.id)
    before = AuditLog.query.filter_by(action='acme_order_update', resource_id=str(a.id)).count()
    data = _bulk(auth_client, {'ids': [a.id, b.id, a.id], 'dns_provider_id': auto.id}).get_json()['data']
    assert data['success'] == [a.id, b.id] and data['failed'] == []
    assert AuditLog.query.filter_by(action='acme_order_update', resource_id=str(a.id)).count() == before + 1


def test_the_same_provider_writes_and_audits_nothing(make, auth_client):
    auto = make.provider('gandi')
    order = make.order(dns_provider_id=auto.id)
    count = lambda: AuditLog.query.filter_by(action='acme_order_update', resource_id=str(order.id)).count()  # noqa: E731
    before = count()
    r = _patch(auth_client, order.id, {'dns_provider_id': auto.id})
    assert r.status_code == 200 and r.get_json()['data']['id'] == order.id
    data = _bulk(auth_client, {'ids': [order.id], 'dns_provider_id': auto.id}).get_json()['data']
    assert data['success'] == [order.id]
    assert count() == before


def test_a_provider_change_clears_the_renewal_failure_state(make, auth_client):
    auto = make.provider('gandi')
    msg = 'No automatic DNS provider is set for this order'
    order = make.order(dns_provider_id=None, renewal_failures=6, error_message=msg,
                       last_error_at=datetime.utcnow())
    assert order.renewal_retry_daily
    assert _patch(auth_client, order.id, {'dns_provider_id': auto.id}).status_code == 200
    db.session.expire_all()
    row = db.session.get(AcmeClientOrder, order.id)
    assert (row.renewal_failures, row.error_message, row.last_error_at) == (0, None, None)
    assert not row.renewal_retry_daily


def test_a_provider_change_keeps_the_issuance_error_of_an_order_without_renewal_failures(make, auth_client):
    auto = make.provider('gandi')
    order = make.order(status='invalid', error_message='challenge failed', renewal_failures=0)
    assert _patch(auth_client, order.id, {'dns_provider_id': auto.id}).status_code == 200
    db.session.expire_all()
    assert db.session.get(AcmeClientOrder, order.id).error_message == 'challenge failed'

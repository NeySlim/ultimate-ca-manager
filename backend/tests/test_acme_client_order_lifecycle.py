"""ACME client orders: a compromised CSR stops before the CA, a failed manual renewal is counted,
an order the CA no longer has stops being polled."""
import json
import uuid
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from models import Certificate, WebhookDelivery, db
from models.acme_models import AcmeClientOrder
from models.audit_log import AuditLog
from services import acme_renewal_service as renew_mod
from services.acme.acme_client_service import ORDER_GONE, ORDER_NOT_FOUND_KEPT
from services.compromised_keys import COMPROMISED_CSR, COMPROMISED_RENEWAL, CompromisedKey
from services.acme.order_lease import OrderLease
from services.cert_service import CertificateService
from services.webhook_service import WebhookEndpoint
from tests.acme_fake_ca import key_pem
from tests.test_acme_renewal_in_place import Bench, _restore_config, _set_config


@pytest.fixture
def bench(app):
    with app.app_context():
        email = _set_config('acme.client.email', 'lifecycle@example.com')
        b = Bench(f'lifecycle-{uuid.uuid4().hex[:8]}.example.com')
        yield b
        b.cleanup()
        _restore_config('acme.client.email', email)


@pytest.fixture
def endpoint(app):
    row = WebhookEndpoint(name=f'lifecycle-{uuid.uuid4().hex[:8]}', url='https://hooks.example/x',
                          events=json.dumps(['acme_order.renewal_failed']), enabled=True)
    db.session.add(row)
    db.session.commit()
    yield row
    db.session.rollback()
    WebhookDelivery.query.filter_by(endpoint_id=row.id).delete()
    db.session.delete(db.session.get(WebhookEndpoint, row.id))
    db.session.commit()


@contextmanager
def _routed(bench):
    """The routes reach the bench's CA and DNS, as Bench.renew does."""
    dns = MagicMock()
    dns.create_txt_record.return_value = (True, 'ok')
    with patch('services.acme.dns_providers.create_provider', return_value=dns), \
            patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client), \
            patch('services.acme.acme_client_service.time.sleep', return_value=None), \
            patch.object(renew_mod, 'wait_for_challenges', return_value={'ok': True, 'missing': [], 'waited': 0}):
        yield dns


def _csr(key, name):
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())


def _compromised_twin(bench):
    """Another row holding the bench key, revoked as compromised."""
    pem = bench.ca.issue(bench.key.public_key(), [bench.name])
    leaf_pem = pem.split('-----END CERTIFICATE-----\n', 1)[0] + '-----END CERTIFICATE-----\n'
    row = CertificateService.import_certificate(descr=bench.name, cert_pem=leaf_pem,
                                                key_pem=key_pem(bench.key), username='system',
                                                source='acme_client')
    row.revoked, row.revoke_reason = True, 'keyCompromise'
    db.session.commit()
    bench.extra_certs.append(row.id)
    return row


def _csr_parent(bench):
    parent = bench.parent()
    parent.key_source, parent.csr_pem = 'csr', _csr(bench.key, bench.name)
    db.session.commit()
    return parent


# ---- a compromised CSR never reaches the CA ----------------------------------------------

def test_a_request_with_a_compromised_csr_is_refused_before_any_order(app, auth_client, bench):
    _compromised_twin(bench)
    client = MagicMock()
    with patch('services.acme.acme_client_service.AcmeClientService.for_issuance', return_value=client):
        answer = auth_client.post('/api/v2/acme/client/request', json={
            'domains': [bench.name], 'email': 'x@example.com', 'challenge_type': 'http-01',
            'key_source': 'csr', 'csr_pem': _csr(bench.key, bench.name)})
    assert answer.status_code == 409 and answer.get_json()['message'].startswith(COMPROMISED_CSR)
    client.create_order.assert_not_called()


def test_a_renewal_with_a_compromised_csr_opens_no_order(bench):
    _csr_parent(bench)
    _compromised_twin(bench)
    with pytest.raises(CompromisedKey):
        bench.renew()
    bench.client.create_order.assert_not_called()


def test_a_manual_renewal_with_a_compromised_csr_answers_409_and_counts(app, auth_client, bench):
    _csr_parent(bench)
    _compromised_twin(bench)
    with _routed(bench):
        answer = auth_client.post(f'/api/v2/acme/client/orders/{bench.parent_id}/renew')
    assert answer.status_code == 409 and answer.get_json()['message'] == COMPROMISED_RENEWAL
    db.session.expire_all()
    assert bench.parent().renewal_failures == 1 and bench.parent().error_message == COMPROMISED_RENEWAL


# ---- a failed manual renewal is counted, audited and announced --------------------------

def test_a_failed_manual_renewal_answers_422_with_the_reason_and_counts(app, auth_client, bench, endpoint):
    bench.client.create_order = MagicMock(return_value=(False, 'rate limited by the CA', None))
    before = AcmeClientOrder.query.count()
    with _routed(bench):
        answer = auth_client.post(f'/api/v2/acme/client/orders/{bench.parent_id}/renew')
    assert answer.status_code == 422
    assert answer.get_json()['message'] == 'Order creation failed: rate limited by the CA'
    db.session.expire_all()
    parent = bench.parent()
    assert parent.renewal_failures == 1 and parent.last_error_at is not None
    assert 'rate limited' in parent.error_message
    entry = AuditLog.query.filter_by(action='acme_renew', resource_name=bench.name).one()
    assert entry.success is False and 'rate limited' in entry.details and entry.username != 'system'
    delivery = WebhookDelivery.query.filter_by(endpoint_id=endpoint.id).one()
    assert json.loads(delivery.payload)['renewal_failures'] == 1
    assert AcmeClientOrder.query.count() == before  # nothing left pending


def test_a_failed_renewal_that_opened_an_order_leaves_none(app, auth_client, bench):
    bench.client.verify_challenge = lambda *_a: (True, 'ok')
    bench.client.wait_for_order = lambda _order: ('invalid', {'error': {'detail': 'TXT not found'}})
    with _routed(bench):
        answer = auth_client.post(f'/api/v2/acme/client/orders/{bench.parent_id}/renew')
    assert answer.status_code == 422 and 'TXT not found' in answer.get_json()['message']
    assert bench.client.create_order.call_count == 1
    assert AcmeClientOrder.query.filter(AcmeClientOrder.id.in_(bench.extra_orders)).count() == 0


def test_a_renewal_refused_for_a_running_one_is_not_a_failure(app, auth_client, bench):
    OrderLease.take(bench.parent_id)
    assert auth_client.post(f'/api/v2/acme/client/orders/{bench.parent_id}/renew').status_code == 409
    db.session.expire_all()
    assert bench.parent().renewal_failures == 0


def test_a_database_error_is_not_quoted(bench):
    from sqlalchemy.exc import OperationalError
    error = OperationalError('UPDATE certificates SET prv=?', {'prv': 'secret'}, Exception('locked'))
    assert renew_mod.record_renewal_failure(bench.parent(), error, manual=True) == 'Database error during renewal'


# ---- an order the CA no longer has ------------------------------------------------------

def _gone_on_creation(bench):
    def create(**_kwargs):
        child = bench.child(status='pending')
        bench.ca.orders[child.order_url]['status'] = 'gone'
        return True, 'ok', child
    bench.client.create_order = MagicMock(side_effect=create)


def test_a_renewal_stops_at_the_first_404_on_its_order(bench):
    _gone_on_creation(bench)
    with patch('services.acme.acme_client_service.AcmeClientService._sleep_before_next_poll',
               side_effect=AssertionError('polled on')):
        with pytest.raises(Exception, match='gone at the CA; the next pass opens a new one'):
            bench.renew()
    assert AcmeClientOrder.query.filter(AcmeClientOrder.id.in_(bench.extra_orders)).count() == 0


def test_a_finalization_stops_when_the_order_disappears(bench):
    order = bench.child(status='ready', renewal_enabled=True)
    bench.ca.finalize_status = 'processing'
    bench.ca.on_finalize = lambda url: bench.ca.orders[url].update(status='gone')
    sleeps = []
    with patch('services.acme.acme_client_service.time.sleep', side_effect=sleeps.append):
        ok, message, _cert = bench.client.finalize_order(order)
    # The request was taken: the key it carried stays, whatever this 404 means
    assert not ok and message == ORDER_NOT_FOUND_KEPT and len(sleeps) == 1
    db.session.expire_all()
    order = db.session.get(AcmeClientOrder, order.id)
    assert order.status == 'error' and order.error_message == ORDER_NOT_FOUND_KEPT and order.pending_key


def test_the_automatic_path_stops_when_the_order_disappears(app, bench, monkeypatch):
    from api.v2.acme_client import orders as orders_module
    monkeypatch.setattr(orders_module, '_dns_propagation_timeout', lambda: 0)
    sleeps = []
    monkeypatch.setattr(orders_module.time, 'sleep', sleeps.append)
    order = bench.child(status='processing', renewal_enabled=True)
    bench.ca.orders[order.order_url]['status'] = 'gone'
    bench.client.find_invalid_authorization = lambda _order: None
    result = orders_module._auto_poll_and_finalize(bench.client, order)
    assert result['error'] == ORDER_GONE and len(sleeps) == 1
    db.session.expire_all()
    order = db.session.get(AcmeClientOrder, order.id)
    assert order.status == 'invalid' and order.error_message == ORDER_GONE


def test_a_status_check_of_a_gone_order_says_invalid(app, auth_client, bench):
    order = bench.child(status='pending', renewal_enabled=True)
    bench.ca.orders[order.order_url]['status'] = 'gone'
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        data = auth_client.get(f'/api/v2/acme/client/orders/{order.id}/status').get_json()['data']
    assert data['status'] == 'invalid' and data['order']['error_message'] == ORDER_GONE


def test_an_issued_order_stays_issued_when_the_ca_forgot_its_order(app, bench):
    bench.ca.orders[bench.old_url]['status'] = 'gone'
    status, _data = bench.client.check_order_status(bench.parent())
    db.session.expire_all()
    assert status == 'gone' and bench.parent().status == 'issued' and bench.parent().error_message is None


def test_a_second_finalize_or_renew_answers_409_while_one_runs(app, auth_client, bench):
    # The lease of the order (services/acme/order_lease.py) is the guard: each names the other
    order = bench.child(renewal_enabled=True)
    OrderLease.take(order.id)
    OrderLease.take(bench.parent_id)
    for url in (f'/api/v2/acme/client/orders/{order.id}/finalize',
                f'/api/v2/acme/client/orders/{bench.parent_id}/renew'):
        answer = auth_client.post(url)
        assert answer.status_code == 409 and 'already running' in answer.get_json()['message']
    assert Certificate.query.filter_by(descr=bench.name).count() == 1


def test_a_verification_of_a_gone_order_leaves_it_invalid(app, auth_client, bench):
    order = bench.child(status='pending', renewal_enabled=True)
    bench.ca.orders[order.order_url]['status'] = 'gone'
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        answer = auth_client.post(f'/api/v2/acme/client/orders/{order.id}/verify', json={'force': True})
    assert answer.status_code == 200
    db.session.expire_all()
    order = db.session.get(AcmeClientOrder, order.id)
    assert order.status == 'invalid' and order.error_message == ORDER_GONE


# ---- orders left behind: a restart, a pending order nobody finished --------------------

from datetime import timedelta  # noqa: E402

from services.acme import order_housekeeping as housekeeping  # noqa: E402
from utils.datetime_utils import utc_now  # noqa: E402


def test_a_restart_sets_an_interrupted_auto_poll_back_to_pending(bench):
    plain = bench.child(status='processing', renewal_enabled=True)
    finalizing = bench.child(status='processing', renewal_enabled=True)
    finalizing.pending_key = key_pem(bench.key)
    renewal = bench.child(status='processing', renewal_of_order_id=bench.parent_id)
    proxy = bench.child(status='processing', is_proxy_order=True)
    leased = bench.child(status='processing', renewal_enabled=True)
    db.session.commit()
    OrderLease.take(leased.id)
    stale_lease = bench.child(status='processing', renewal_enabled=True,
                              renewal_claimed_at=utc_now() - timedelta(hours=1))
    _idle(*bench.extra_orders)
    housekeeping.recover_interrupted_orders()
    db.session.expire_all()
    status = {o.id: (o.status, o.error_message) for o in AcmeClientOrder.query.filter(
        AcmeClientOrder.id.in_(bench.extra_orders))}
    assert status[plain.id] == ('pending', housekeeping.INTERRUPTED)
    assert status[stale_lease.id] == ('pending', housekeeping.INTERRUPTED)
    for kept in (finalizing, renewal, proxy, leased):
        assert status[kept.id] == ('processing', None)


def _idle(*order_ids, minutes=16):
    AcmeClientOrder.query.filter(AcmeClientOrder.id.in_(order_ids)).update(
        {'updated_at': utc_now() - timedelta(minutes=minutes)}, synchronize_session=False)
    db.session.commit()


def test_a_restart_leaves_a_processing_order_another_instance_works_on(bench):
    fresh = bench.child(status='processing', renewal_enabled=True)
    idle = bench.child(status='processing', renewal_enabled=True)
    db.session.commit()
    _idle(fresh.id, minutes=14)
    _idle(idle.id)
    housekeeping.recover_interrupted_orders()
    db.session.expire_all()
    assert db.session.get(AcmeClientOrder, fresh.id).status == 'processing'
    assert db.session.get(AcmeClientOrder, idle.id).status == 'pending'


def test_an_order_left_fresh_by_a_restart_is_recovered_by_the_frequent_task(bench):
    order = bench.child(status='processing', renewal_enabled=True)
    db.session.commit()
    _idle(order.id, minutes=0)  # the restart came during the DNS wait
    housekeeping.recover_interrupted_orders()
    db.session.expire_all()
    assert db.session.get(AcmeClientOrder, order.id).status == 'processing'
    _idle(order.id)
    outcome = housekeeping.scheduled_order_recovery()
    assert outcome['status'] == 'ok' and outcome['recovered'] >= 1
    db.session.expire_all()
    row = db.session.get(AcmeClientOrder, order.id)
    assert (row.status, row.error_message) == ('pending', housekeeping.INTERRUPTED)
    assert housekeeping.scheduled_order_recovery() == {'status': 'skipped', 'reason': 'no_interrupted_order'}


def _keep_the_global_scheduler(monkeypatch):
    # create_app binds the process-wide scheduler to its app, whose tmp_path database goes with the test
    from services import scheduler_service
    monkeypatch.setattr(scheduler_service, '_scheduler', scheduler_service._scheduler)


def test_the_recovery_task_runs_every_15_minutes(monkeypatch, tmp_path):
    monkeypatch.setenv('UCM_DATABASE_PATH', str(tmp_path / 'boot.db'))
    _keep_the_global_scheduler(monkeypatch)
    from app import create_app
    from services.scheduler_service import get_scheduler
    create_app('testing')
    task = get_scheduler().get_task_status('acme_order_recovery')
    assert task is not None and task['interval'] == 900


def test_the_dns_wait_of_an_auto_poll_keeps_the_order_fresh(bench, monkeypatch):
    from api.v2.acme_client import orders as orders_module
    order = bench.child(status='processing', renewal_enabled=True)
    order.set_challenges_dict({'a.example.com': {'dns_txt_name': '_acme-challenge.a.example.com',
                                                  'dns_txt_value': 'v'}})
    db.session.commit()
    seen = []

    def selfcheck(challenges, timeout, delay=None, on_tick=None):
        _idle(order.id, minutes=60)  # as after a long wait
        on_tick()
        db.session.expire_all()
        seen.append(db.session.get(AcmeClientOrder, order.id).updated_at)
        raise RuntimeError('stop after the wait')

    monkeypatch.setattr(orders_module, '_dns_propagation_timeout', lambda: 60)
    monkeypatch.setattr(orders_module, '_dns_selfcheck', selfcheck)
    orders_module._auto_poll_and_finalize(bench.client, order)
    assert seen and seen[0] > utc_now() - timedelta(minutes=1)


def test_the_app_recovers_interrupted_orders_at_startup(monkeypatch, tmp_path):
    monkeypatch.setenv('UCM_DATABASE_PATH', str(tmp_path / 'boot.db'))
    _keep_the_global_scheduler(monkeypatch)
    from app import create_app
    with patch.object(housekeeping, 'recover_interrupted_orders') as recover:
        create_app('testing')
    recover.assert_called_once_with()


def _aged(order, days, expires_in_days=-1):
    order.created_at = utc_now() - timedelta(days=days)
    order.expires_at = utc_now() + timedelta(days=expires_in_days)
    db.session.commit()
    return order.id


def test_an_order_pending_for_more_than_a_week_is_removed_with_its_txt(bench):
    stale = _aged(bench.child(status='pending', renewal_enabled=True), 8)
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge') as cleanup:
        assert housekeeping.purge_stale_pending_orders() >= 1
    assert db.session.get(AcmeClientOrder, stale) is None
    assert stale in [c.args[0].id for c in cleanup.call_args_list]
    entry = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(stale)).order_by(
        AuditLog.id.desc()).first()
    assert entry is not None and '7 days' in entry.details


@pytest.mark.parametrize('days, expires_in, fields', [
    (6, -1, {}),                          # younger than a week
    (8, 2, {}),                           # the CA still holds it open
    (8, -1, {'is_proxy_order': True}),    # its ACME client drives it
    (8, -1, {'status': 'invalid'}),
])
def test_an_order_still_of_use_is_not_purged(bench, days, expires_in, fields):
    kept = _aged(bench.child(**{'status': 'pending', 'renewal_enabled': True, **fields}), days, expires_in)
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge'):
        housekeeping.purge_stale_pending_orders()
    assert db.session.get(AcmeClientOrder, kept) is not None


def test_the_renewal_task_purges(bench):
    stale = _aged(bench.child(status='pending', renewal_enabled=True), 8)
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge'), \
            patch.object(renew_mod, '_order_is_due', return_value=False):
        renew_mod.scheduled_acme_renewal()
    assert db.session.get(AcmeClientOrder, stale) is None


def test_the_list_pages_and_an_old_issued_order_is_still_listed(app, auth_client, bench):
    old = bench.parent()
    old.created_at = utc_now() - timedelta(days=3650)
    db.session.commit()
    for _ in range(101):
        bench.child(status='pending')
    first = auth_client.get('/api/v2/acme/client/orders').get_json()
    assert len(first['data']) == 100 and first['meta']['total'] >= 102
    pages = first['meta']['total_pages']
    seen = [o['id'] for p in range(1, pages + 1)
            for o in auth_client.get(f'/api/v2/acme/client/orders?page={p}').get_json()['data']]
    assert bench.parent_id in seen and len(seen) == first['meta']['total']
    small = auth_client.get('/api/v2/acme/client/orders?per_page=2&status=issued').get_json()
    assert len(small['data']) == 2 or small['meta']['total'] < 2


# ---- the TXT records of a failed auto-poll ------------------------------------------------

@pytest.mark.parametrize('ca_status, cleaned', [('invalid', True), ('gone', True), ('pending', False)])
def test_a_failed_auto_poll_removes_its_txt_unless_the_order_waits_for_verify(app, bench, monkeypatch,
                                                                            ca_status, cleaned):
    from api.v2.acme_client import orders as orders_module
    monkeypatch.setattr(orders_module, '_dns_propagation_timeout', lambda: 0)
    monkeypatch.setattr(orders_module.time, 'sleep', lambda _s: None)
    bench.client.get_poll_settings = lambda: {'order_poll_timeout_sec': 2, 'order_poll_interval_sec': 1}
    bench.client.find_invalid_authorization = lambda _order: None
    order = bench.child(status='processing', renewal_enabled=True)
    bench.ca.orders[order.order_url]['status'] = ca_status
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge') as cleanup:
        orders_module._auto_poll_and_finalize(bench.client, order)
    assert cleanup.called is cleaned
    db.session.expire_all()
    assert db.session.get(AcmeClientOrder, order.id).status == ('pending' if not cleaned else 'invalid')


def test_a_failed_auto_finalization_removes_its_txt(app, bench, monkeypatch):
    from api.v2.acme_client import orders as orders_module
    monkeypatch.setattr(orders_module, '_dns_propagation_timeout', lambda: 0)
    monkeypatch.setattr(orders_module.time, 'sleep', lambda _s: None)
    bench.client.find_invalid_authorization = lambda _order: None
    order = bench.child(status='processing', renewal_enabled=True)
    bench.ca.orders[order.order_url]['status'] = 'ready'
    bench.client.finalize_order = lambda *_a, **_k: (False, 'refused', None)
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge') as cleanup:
        result = orders_module._auto_poll_and_finalize(bench.client, order)
    assert result['error'] == 'refused' and cleanup.called


# ---- what the renewal no longer does on its own -------------------------------------------

from services.cert.mixins.lifecycle import REVOKED_THEN_DELETED  # noqa: E402


def test_a_certificate_revoked_then_deleted_turns_its_renewal_off(bench):
    CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    assert CertificateService.delete_certificate(bench.cert_id, username='admin')
    db.session.expire_all()
    parent = bench.parent()
    assert parent.renewal_enabled is False and parent.certificate_id is None
    assert parent.error_message == REVOKED_THEN_DELETED.format(id=bench.cert_id)
    with patch.object(renew_mod, 'renew_certificate') as renewed, \
            patch.object(renew_mod, '_order_is_due', return_value=True):
        renew_mod.scheduled_acme_renewal()
    assert bench.parent_id not in [c.args[0].id for c in renewed.call_args_list]


def test_an_expired_certificate_deleted_keeps_its_renewal(bench):
    row = bench.row()
    row.valid_to = utc_now() - timedelta(days=1)  # deletable without a revocation
    db.session.commit()
    assert CertificateService.delete_certificate(bench.cert_id, username='admin')
    db.session.expire_all()
    assert bench.parent().renewal_enabled is True and bench.parent().error_message is None


def test_a_disabled_dns_provider_blocks_the_renewal_before_the_ca(bench):
    bench.provider.enabled = False
    db.session.commit()
    with pytest.raises(renew_mod.RenewalBlocked, match='is disabled'):
        bench.renew()
    bench.client.create_order.assert_not_called()


@pytest.mark.parametrize('source', ['none', pytest.param('dangling', marks=pytest.mark.sqlite_only(
    reason='an id naming no certificate is refused by the foreign key'))])
def test_a_reuse_whose_key_holder_is_gone_is_blocked_not_given_a_new_key(bench, source):
    parent = bench.parent()
    parent.key_source = 'reuse'
    parent.certificate_id = None if source == 'none' else 987654321
    parent.source_certificate_id = None
    db.session.commit()
    with pytest.raises(renew_mod.RenewalBlocked, match='reuses was deleted'):
        bench.renew()
    bench.client.create_order.assert_not_called()


@pytest.mark.sqlite_only(reason='an id naming no certificate is refused by the foreign key')
def test_a_reuse_falls_back_on_its_first_source(bench):
    parent = bench.parent()
    parent.key_source, parent.source_certificate_id, parent.certificate_id = 'reuse', bench.cert_id, 987654321
    db.session.commit()
    ok, _message = bench.renew()
    assert ok


def test_a_renewal_that_cannot_reach_the_ca_names_no_host(app, auth_client, bench):
    import requests
    bench.client.create_order = MagicMock(side_effect=requests.ConnectionError(
        "HTTPSConnectionPool(host='ca.internal.example', port=443): Max retries exceeded"))
    with _routed(bench):
        answer = auth_client.post(f'/api/v2/acme/client/orders/{bench.parent_id}/renew')
    assert answer.status_code == 422
    assert answer.get_json()['message'] == 'Renewal failed: the CA could not be reached'
    db.session.expire_all()
    assert bench.parent().renewal_failures == 1


def test_deleting_an_order_with_revocations_owed_says_so(app, auth_client, bench):
    order = bench.child(status='issued', renewal_enabled=True)
    order.upstream_revocations_list = [{'serial': '1'}, {'serial': '2'}]
    db.session.commit()
    assert auth_client.delete(f'/api/v2/acme/client/orders/{order.id}').status_code == 200
    entry = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(order.id)).order_by(
        AuditLog.id.desc()).first()
    assert '2 upstream revocation(s) abandoned' in entry.details


def test_a_purge_records_txt_records_it_could_not_remove(bench):
    stale = _aged(bench.child(status='pending', renewal_enabled=True), 8)
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge',
               return_value=(False, 'zone API refused')):
        housekeeping.purge_stale_pending_orders()
    entry = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(stale)).order_by(
        AuditLog.id.desc()).first()
    assert 'TXT records not removed: zone API refused' in entry.details

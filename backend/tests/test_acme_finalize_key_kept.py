"""The key of a certificate the CA may have issued is never lost: a finalize request that fails
keeps its key, except on a certain refusal of the request (RFC 8555 §7.4) with the order still ready."""
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import Certificate, db
from models.acme_models import AcmeClientOrder
from services import acme_renewal_service as renew_mod
from services.acme import order_housekeeping as housekeeping
from services.acme.acme_client_service import (
    ORDER_NOT_FOUND_KEPT, RENEWAL_NOT_FOUND_KEPT, SUPERSEDED, SUPERSEDED_NO_KEY)
from services.acme.order_lease import OrderLease
from tests.acme_fake_ca import key_pem, leaf_of, problem
from tests.test_acme_client_order_lifecycle import _aged
from tests.test_acme_renewal_in_place import Bench, _pub, _restore_config, _set_config
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def bench(app):
    with app.app_context():
        email = _set_config('acme.client.email', 'kept@example.com')
        b = Bench(f'kept-{uuid.uuid4().hex[:8]}.example.com')
        yield b
        b.cleanup()
        _restore_config('acme.client.email', email)


def _unreadable():
    raise ValueError('not JSON')


LOST = ConnectionError('connection reset')
OUTAGE = SimpleNamespace(status_code=503, headers={'Retry-After': '30'}, json=_unreadable, text='<html>')
CUT_SHORT = SimpleNamespace(status_code=200, headers={}, json=_unreadable, text='{"status": "proc')
BAD_CSR = problem(400, 'badCSR')
# What ZeroSSL answered to the CSR of a P-521 key, word for word
ZEROSSL = SimpleNamespace(status_code=400, headers={}, text='', json=lambda: {
    'type': 'urn:ietf:params:acme:error:malformed', 'status': 400,
    'detail': "The CSR's public key uses an unsupported key size or curve"})

# (answer to the finalize request, what the CA then says of the order)
KEPT = {
    'response lost': (LOST, 'ready'),
    'response cut short': (CUT_SHORT, 'ready'),
    'outage page': (OUTAGE, 'ready'),
    'server error': (problem(500, 'serverInternal'), 'ready'),
    'badCSR sent as a server error': (problem(500, 'badCSR'), 'ready'),
    'rate limited': (problem(429, 'rateLimited'), 'ready'),
    'badCSR sent as a rate limit': (problem(429, 'badCSR'), 'ready'),
    'order not ready': (problem(403, 'orderNotReady'), 'processing'),
    'account key refused, order read too': (problem(400, 'badPublicKey'), 400),
    'badPublicKey, order processing': (problem(400, 'badPublicKey'), 'processing'),
    'unauthorized': (problem(403, 'unauthorized'), 'ready'),
    'malformed, order processing': (ZEROSSL, 'processing'),
    'malformed, order valid': (ZEROSSL, 'valid'),
    'malformed, order pending': (ZEROSSL, 'pending'),
    'malformed, order unreadable': (ZEROSSL, 500),
    'malformed, order read lost': (ZEROSSL, LOST),
    'malformed sent as a server error': (problem(500, 'malformed'), 'ready'),
    'malformed sent as a rate limit': (problem(429, 'malformed'), 'ready'),
    'malformed of another namespace': (problem(400, 'urn:example:error:malformed'), 'ready'),
    'rejected identifier': (problem(400, 'rejectedIdentifier'), 'ready'),
    'nonce refused': (problem(400, 'badNonce'), 'ready'),
    'user action required': (problem(403, 'userActionRequired'), 'ready'),
    'CAA': (problem(403, 'caa'), 'ready'),
    'compound': (problem(400, 'compound', subproblems=[{'type': 'urn:ietf:params:acme:error:badCSR'}]), 'ready'),
    'badCSR of another namespace': (problem(400, 'urn:example:error:badCSR'), 'ready'),
    'no problem document': (SimpleNamespace(status_code=400, headers={}, json=_unreadable, text=''), 'ready'),
    'badCSR, order processing': (BAD_CSR, 'processing'),
    'badCSR, order valid': (BAD_CSR, 'valid'),
    'badCSR, order invalid': (BAD_CSR, 'invalid'),
    'badCSR, order pending': (BAD_CSR, 'pending'),
    'badCSR, order gone': (BAD_CSR, 'gone'),
    'badCSR, order unreadable': (BAD_CSR, 500),
    'badCSR, order read lost': (BAD_CSR, LOST),
}
DROPPED = {
    'badCSR 400': problem(400, 'badCSR'),
    'badCSR 403': problem(403, 'badCSR'),
}
# Refused for certain too, but maybe not for the key: it stays until another one is chosen
REFUSED_KEPT = {
    'malformed, as ZeroSSL answers': ZEROSSL,
    # Not the account key: it signed the read of the order that follows
    'badPublicKey': problem(400, 'badPublicKey'),
}


def _answers(bench, answer, state):
    """The CA answers the next finalize requests so; the public keys it was sent."""
    sent = []

    def answered(order_url, csr):
        sent.append(csr.public_key())
        held = bench.ca.orders[order_url]
        if state == 'valid':
            held['pem'] = bench.ca.issue(csr.public_key(), held['names'])
        held['status'] = state
        if isinstance(answer, Exception):
            raise answer
        return answer

    bench.ca.on_finalize_request = answered
    return sent


def _spki(key):
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _held_key(order_id):
    db.session.rollback()
    db.session.expire_all()
    order = db.session.get(AcmeClientOrder, order_id)
    assert order is not None, 'the order holding the key is gone'
    return serialization.load_pem_private_key(order.pending_key.encode(), None) if order.pending_key else None


@pytest.mark.parametrize('case', KEPT)
def test_a_first_issuance_keeps_its_key(bench, case):
    order = bench.child()
    sent = _answers(bench, *KEPT[case])
    ok, _message, _cert = bench.client.finalize_order(order, lease=OrderLease.take(order.id))
    assert not ok and len(sent) == 1
    kept = _held_key(order.id)
    assert kept is not None and _pub(kept) == _spki(sent[0])


@pytest.mark.parametrize('case', KEPT)
def test_a_renewal_keeps_its_order_and_its_key(bench, case):
    sent = _answers(bench, *KEPT[case])
    with pytest.raises(Exception):
        bench.renew()
    assert len(sent) == 1
    if case == 'badCSR, order invalid':  # RFC 8555 §7.4: "The certificate will not be issued"
        return
    kept = _held_key(bench.extra_orders[-1])
    assert kept is not None and _pub(kept) == _spki(sent[0])


@pytest.mark.parametrize('case', DROPPED)
def test_a_csr_certainly_refused_gives_its_key_up(bench, case):
    order = bench.child()
    sent = _answers(bench, DROPPED[case], 'ready')
    ok, _message, _cert = bench.client.finalize_order(order, lease=OrderLease.take(order.id))
    assert not ok and len(sent) == 1
    assert _held_key(order.id) is None


@pytest.mark.parametrize('case', REFUSED_KEPT)
def test_a_request_refused_maybe_not_for_its_key_can_be_sent_again_or_changed(bench, case):
    order = bench.child()
    sent = _answers(bench, REFUSED_KEPT[case], 'ready')
    ok, _message, _cert = bench.client.finalize_order(order, lease=OrderLease.take(order.id))
    assert not ok and _pub(_held_key(order.id)) == _spki(sent[0])
    order = db.session.get(AcmeClientOrder, order.id)
    assert order.csr_refused and order.can_change_key and not order.holds_sent_key


def test_a_lease_lost_while_the_ca_refuses_keeps_the_key(bench):
    order = bench.child()
    lease = OrderLease.take(order.id)
    sent = _answers(bench, BAD_CSR, 'ready')
    refuse = bench.ca.on_finalize_request

    def refuse_after_a_takeover(order_url, csr):
        AcmeClientOrder.query.filter_by(id=order.id).update({'renewal_claimed_at': None})
        db.session.commit()
        assert OrderLease.take(order.id) is not None  # another holder
        return refuse(order_url, csr)

    bench.ca.on_finalize_request = refuse_after_a_takeover
    ok, message, _cert = bench.client.finalize_order(order, lease=lease)
    assert not ok and message == renew_mod.LEASE_LOST
    assert _pub(_held_key(order.id)) == _spki(sent[0])


def test_a_renewal_whose_answer_was_lost_is_finished_with_the_same_key(bench):
    sent = _answers(bench, LOST, 'valid')  # issued, and UCM never heard of it
    with pytest.raises(Exception):
        bench.renew()
    bench.client.create_order.reset_mock()
    ok, _message = bench.renew()
    assert ok and len(sent) == 1
    bench.client.create_order.assert_not_called()
    assert bench.row().serial_number != bench.old_serial


def test_a_renewal_after_an_outage_sends_the_same_key_again(bench):
    sent = _answers(bench, OUTAGE, 'ready')
    with pytest.raises(Exception):
        bench.renew()
    bench.ca.on_finalize_request = lambda _url, csr: sent.append(csr.public_key())
    ok, _message = bench.renew()
    assert ok and len(sent) == 2 and _spki(sent[0]) == _spki(sent[1])


def test_an_expired_pending_order_that_holds_a_key_is_not_purged(bench):
    order = bench.child(status='pending', renewal_enabled=True)
    order.pending_key = key_pem(ec.generate_private_key(ec.SECP256R1()))
    db.session.commit()
    kept = _aged(order, 8)
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge'):
        housekeeping.purge_stale_pending_orders()
    assert _held_key(kept) is not None


# ---- a 404 is no proof: the order is kept, read again, and another one opened beside it -----

def _gone_once_taken(bench):
    """Case A: the CA takes the request, then answers 404 to the poll. The keys it was sent."""
    sent = []

    def taken(order_url, csr):
        sent.append(csr.public_key())
        bench.ca.finalize_status = 'processing'
        bench.ca.on_finalize = lambda url: bench.ca.orders[url].update(status='gone')

    bench.ca.on_finalize_request = taken
    return sent


def _answer_again(bench):
    bench.ca.finalize_status, bench.ca.on_finalize, bench.ca.on_finalize_request = 'valid', None, None


def _reads(bench, order_id, state):
    bench.ca.orders[db.session.get(AcmeClientOrder, order_id).order_url]['status'] = state


def _left_behind(bench, case):
    """A renewal, a day ago, whose order holds the key of a certificate the CA issued, and answers 404."""
    sent = _gone_once_taken(bench) if case == 'A' else _answers(bench, LOST, 'valid')
    with pytest.raises(Exception):
        bench.renew()
    child_id = bench.extra_orders[-1]
    _reads(bench, child_id, 'gone')
    assert _pub(_held_key(child_id)) == _spki(sent[0])
    _read_order(child_id).created_at -= timedelta(days=1)
    db.session.commit()
    return child_id


@pytest.mark.parametrize('case', ['A', 'B'])
def test_a_renewal_whose_order_disappeared_says_what_comes_next(bench, case):
    _gone_once_taken(bench) if case == 'A' else _answers(bench, LOST, 'gone')
    with pytest.raises(Exception) as failed:
        bench.renew()
    child = _read_order(bench.extra_orders[-1])
    if case == 'A':
        assert str(failed.value) == child.error_message == RENEWAL_NOT_FOUND_KEPT
    assert child.pending_key


@pytest.mark.parametrize('case', ['A', 'B'])
def test_a_passing_404_does_not_lose_the_certificate_issued(bench, case):
    child_id = _left_behind(bench, case)
    issued = bench.ca.orders[db.session.get(AcmeClientOrder, child_id).order_url]['pem']
    _reads(bench, child_id, 'valid')
    bench.client.create_order.reset_mock()
    _answer_again(bench)
    ok, _message = bench.renew()
    assert ok
    bench.client.create_order.assert_not_called()
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


@pytest.mark.parametrize('case', ['A', 'B'])
def test_another_order_renews_beside_the_one_the_ca_does_not_find(bench, case):
    child_id = _left_behind(bench, case)
    _answer_again(bench)
    ok, _message = bench.renew()
    assert ok and bench.row().serial_number != bench.old_serial
    assert _held_key(child_id) is not None


@pytest.mark.parametrize('case', ['A', 'B'])
def test_an_order_that_completes_after_another_renewed_is_not_imported_over_it(bench, case):
    child_id = _left_behind(bench, case)
    _answer_again(bench)
    bench.renew()
    serial, rows = bench.row().serial_number, Certificate.query.count()
    _reads(bench, child_id, 'valid')
    bench.client.create_order.reset_mock()
    bench.renew()  # the next renewal: a certificate of its own, not the old one
    bench.client.create_order.assert_called_once()
    old = str(leaf_of(bench.ca.orders[db.session.get(AcmeClientOrder, child_id).order_url]['pem']).serial_number)
    assert bench.row().serial_number not in (serial, old) and _held_key(child_id) is not None
    assert Certificate.query.filter_by(serial_number=old).count() == 0
    assert Certificate.query.count() == rows + 1  # the version replaced, nothing else


def test_an_order_the_ca_reads_invalid_goes_with_its_key(bench):
    child_id = _left_behind(bench, 'B')
    _reads(bench, child_id, 'invalid')  # RFC 8555 §7.4: "The certificate will not be issued"
    _answer_again(bench)
    bench.renew()
    assert _read_order(child_id) is None


def test_the_certificate_already_issued_is_taken_before_another_request_is_sent(bench):
    first = _left_behind(bench, 'B')
    _reads(bench, first, 'gone')
    second = _left_behind(bench, 'B')
    assert first != second
    _reads(bench, first, 'valid')
    _reads(bench, second, 'ready')
    issued = bench.ca.orders[_read_order(first).order_url]['pem']
    _answer_again(bench)
    bench.renew()
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


def _read_order(order_id):
    db.session.rollback()
    db.session.expire_all()
    return db.session.get(AcmeClientOrder, order_id)


def test_the_orders_opened_beside_are_bounded(bench):
    """Three, then a slower pace: a CA that forgets its orders does not get one per pass."""
    children = [_left_behind(bench, 'B') for _ in range(renew_mod.KEPT_BESIDE)]
    assert len(set(children)) == renew_mod.KEPT_BESIDE
    bench.client.create_order.reset_mock()
    with pytest.raises(renew_mod.RenewalBlocked, match='may have issued'):
        bench.renew()
    bench.client.create_order.assert_not_called()
    for child_id in children:
        _aged(_read_order(child_id), 8)
    _answer_again(bench)
    ok, _message = bench.renew()
    assert ok and all(_held_key(child_id) for child_id in children)


@pytest.mark.parametrize('expired_for, kept', [(29, True), (31, False)])
def test_a_kept_order_goes_a_month_after_the_ca_stops_taking_it(bench, expired_for, kept):
    child_id = _left_behind(bench, 'B')
    order = _read_order(child_id)
    order.created_at = utc_now() - timedelta(days=60)
    order.expires_at = utc_now() - timedelta(days=expired_for)
    db.session.commit()
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        housekeeping.purge_stale_pending_orders()
    assert (_read_order(child_id) is not None) is kept


@pytest.mark.parametrize('days, kept', [(119, True), (121, False)])
def test_a_kept_order_of_unknown_expiry_goes_after_the_longest_one_known(bench, days, kept):
    child_id = _left_behind(bench, 'B')
    order = _read_order(child_id)
    order.created_at, order.expires_at = utc_now() - timedelta(days=days), None
    db.session.commit()
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        housekeeping.purge_stale_pending_orders()
    assert (_read_order(child_id) is not None) is kept


def test_the_purge_leaves_the_orders_of_a_renewal_under_way(bench):
    child_id = _left_behind(bench, 'B')
    order = _read_order(child_id)
    order.created_at, order.expires_at = utc_now() - timedelta(days=60), utc_now() - timedelta(days=31)
    db.session.commit()
    OrderLease.take(bench.parent_id)  # a renewal may be finishing this very order
    housekeeping.purge_stale_pending_orders()
    assert _read_order(child_id) is not None


@pytest.mark.parametrize('path', ['finalize', 'status', 'verify'])
def test_a_404_on_an_order_that_holds_a_key_does_not_make_it_invalid(auth_client, bench, path):
    order = bench.child(status='processing', renewal_enabled=True)
    order.pending_key = key_pem(ec.generate_private_key(ec.SECP256R1()))
    db.session.commit()
    order_id = order.id
    _reads(bench, order_id, 'gone')
    url = f'/api/v2/acme/client/orders/{order_id}/{path}'
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        answer = auth_client.get(url) if path == 'status' else auth_client.post(url, json={'force': True} if path == 'verify' else {})
    assert answer.status_code == (400 if path == 'finalize' else 200)
    order = _read_order(order_id)
    assert order.status == 'error' and order.error_message == ORDER_NOT_FOUND_KEPT and order.pending_key


# ---- at the bound, the CA is read once more before the key goes ------------------------------------

def _purge_at(bench, child_id, expired_for, state='gone', superseded=False):
    order = _read_order(child_id)
    order.created_at, order.expires_at = utc_now() - timedelta(days=100), utc_now() - timedelta(days=expired_for)
    if superseded:
        bench.parent().last_renewal_at = utc_now() - timedelta(days=50)
    db.session.commit()
    _reads(bench, child_id, state)
    before = len(bench.ca.posts)
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client), \
            patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge'):
        housekeeping.purge_stale_pending_orders()
    return _read_order(child_id) is not None, len(bench.ca.posts) - before


@pytest.mark.parametrize('state, kept', [
    ('valid', True), ('processing', True), (503, True), (LOST, True),
    ('gone', False), ('invalid', False), ('ready', False), ('pending', False)])
def test_an_order_is_read_once_more_before_its_key_goes(bench, state, kept):
    child_id = _left_behind(bench, 'B')
    assert _purge_at(bench, child_id, 31, state) == (kept, 1)


@pytest.mark.parametrize('state', ['valid', 'processing', LOST])
def test_the_key_goes_at_the_last_bound_whatever_the_ca_says(bench, state):
    child_id = _left_behind(bench, 'B')
    assert _purge_at(bench, child_id, 59, state)[0]
    assert _purge_at(bench, child_id, 61, state) == (False, 0)


def test_an_order_another_one_replaced_goes_without_being_read(bench):
    child_id = _left_behind(bench, 'B')
    assert _purge_at(bench, child_id, 31, 'valid', superseded=True) == (False, 0)


def test_a_certificate_found_at_the_last_reading_is_imported_by_the_pass(bench):
    child_id = _left_behind(bench, 'B')
    issued = bench.ca.orders[_read_order(child_id).order_url]['pem']
    assert _purge_at(bench, child_id, 31, 'valid')[0]
    with patch.object(renew_mod, '_order_is_due', side_effect=lambda o, *_a: o.id == bench.parent_id):
        bench.renew(call=renew_mod.scheduled_acme_renewal)
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


def test_a_ca_that_is_down_is_read_once_for_all_its_orders(bench):
    children = [_left_behind(bench, 'B') for _ in range(2)]
    order = _read_order(children[0])
    order.created_at, order.expires_at = utc_now() - timedelta(days=100), utc_now() - timedelta(days=31)
    db.session.commit()
    _reads(bench, children[0], LOST)
    assert _purge_at(bench, children[1], 31, LOST) == (True, 1)


# ---- what an order says once another one has renewed the certificate -------------------------------

def test_an_order_replaced_by_another_no_longer_says_it_will_be_read_again(auth_client, bench):
    child_id = _left_behind(bench, 'B')
    _answer_again(bench)
    bench.renew()
    child = _read_order(child_id)
    assert child.error_message == SUPERSEDED and child.pending_key
    child.error_message = None
    db.session.commit()
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        answer = auth_client.get(f'/api/v2/acme/client/orders/{child_id}/status')
    assert answer.get_json()['data']['order']['error_message'] == SUPERSEDED
    assert _read_order(child_id).status == 'error'


def test_an_order_not_replaced_yet_says_it_is_read_again(auth_client, bench):
    child_id = _left_behind(bench, 'B')
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client):
        auth_client.get(f'/api/v2/acme/client/orders/{child_id}/status')
    assert _read_order(child_id).error_message == RENEWAL_NOT_FOUND_KEPT


def test_an_order_refused_then_replaced_says_so_without_a_key_to_keep(bench):
    parent = bench.parent()
    child = bench.child(renewal_enabled=False, renewal_of_order_id=bench.parent_id, error_message='sent again once a day')
    child.finalize_problem = {'type': 'urn:ietf:params:acme:error:malformed', 'csr_refused': True}
    db.session.commit()
    other = bench.child(renewal_enabled=False, renewal_of_order_id=bench.parent_id)
    assert bench.client.finalize_order(other, renews=parent)[0]
    assert _read_order(child.id).error_message == SUPERSEDED_NO_KEY

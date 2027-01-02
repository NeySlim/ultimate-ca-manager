"""An order is closed, removed or purged, and the key of a request dropped, only on the word of the CA: an
order object (RFC 8555 §7.1.3) or an ACME problem (§6.7). A 404, a 410 or a JSON 200 of anyone else, a
firewall or a maintenance page, says nothing; time alone ends what such a CA leaves."""
import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from models import db
from models.acme_client_account import AcmeClientAccount
from models.acme_models import AcmeClientOrder
from services import acme_renewal_service as renew_mod
from services.acme import account_key_change, order_housekeeping as housekeeping
from services.acme.acme_client_service import ORDER_GONE
from services.acme.order_lease import OrderLease
from tests.acme_fake_ca import leaf_of, problem
from tests.test_acme_finalize_key_kept import (  # noqa: F401
    LOST, _answer_again, _answers, _held_key, _left_behind, _purge_at, _read_order, _reads, bench)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _answer(status, body=None):
    def read():
        if body is None:
            raise ValueError('not JSON')
        return body
    return SimpleNamespace(status_code=status, headers={}, json=read, text='' if body is None else json.dumps(body))


ANYONE = {
    'page 404': _answer(404),
    'json 404': _answer(404, {'error': 'no route'}),
    'problem 404 of another namespace': _answer(404, {'type': 'about:blank', 'detail': 'Not Found'}),
    'page 410': _answer(410),
    'json without status': _answer(200, {'maintenance': True}),
    'json with a status of its own': _answer(200, {'status': 'ok'}),
    'json invalid': _answer(200, {'status': 'invalid'}),
    'json ready': _answer(200, {'status': 'ready'}),
    'json list': _answer(200, ['down']),
}
anyone = pytest.mark.parametrize('said', ANYONE.values(), ids=list(ANYONE))


def _ca(bench):  # noqa: F811
    return patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client)


def _status(auth_client, bench, order_id):  # noqa: F811
    with _ca(bench):
        answer = auth_client.get(f'/api/v2/acme/client/orders/{order_id}/status')
    assert answer.status_code == 200, answer.get_json()
    return answer.get_json()['data']


# ---- the purge -------------------------------------------------------------------------------------

@anyone
def test_the_purge_keeps_the_key_of_a_certificate_the_ca_issued(bench, said):  # noqa: F811
    """A firewall answers for the CA on the day of the last reading; the certificate is there the day after."""
    child_id = _left_behind(bench, 'B')
    issued = bench.ca.orders[_read_order(child_id).order_url]['pem']
    assert _purge_at(bench, child_id, 31, said) == (True, 1)
    assert _held_key(child_id) is not None
    _reads(bench, child_id, 'valid')
    with patch.object(renew_mod, '_order_is_due', side_effect=lambda o, *_a: o.id == bench.parent_id):
        bench.renew(call=renew_mod.scheduled_acme_renewal)
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


@anyone
def test_the_purge_ends_what_no_ca_speaks_of(bench, said):  # noqa: F811
    child_id = _left_behind(bench, 'B')
    assert _purge_at(bench, child_id, 59, said)[0]
    assert _purge_at(bench, child_id, 61, said) == (False, 0)


def test_an_order_no_ca_speaks_of_does_not_put_off_the_purge_of_the_others(bench):  # noqa: F811
    first, second = (_left_behind(bench, 'B') for _ in range(2))
    order = _read_order(first)
    order.created_at, order.expires_at = utc_now() - timedelta(days=100), utc_now() - timedelta(days=31)
    db.session.commit()
    _reads(bench, first, ANYONE['page 404'])
    assert _purge_at(bench, second, 31, 'gone') == (False, 2)
    assert _held_key(first) is not None


# ---- a renewal ------------------------------------------------------------------------------------

@anyone
def test_a_renewal_drops_no_order_whose_request_was_sent(bench, said):  # noqa: F811
    child_id = _left_behind(bench, 'B')
    _reads(bench, child_id, said)
    _answer_again(bench)
    assert bench.renew()[0] and bench.row().serial_number != bench.old_serial  # by another order
    assert _held_key(child_id) is not None


def _unsent(bench, status='ready', age=timedelta(0), **fields):  # noqa: F811
    child = bench.child(status=status, renewal_enabled=False, renewal_of_order_id=bench.parent_id, **fields)
    child.created_at = utc_now() - age
    db.session.commit()
    return child.id


@anyone
def test_an_order_without_a_request_is_waited_for_a_day_then_left_beside(bench, said):  # noqa: F811
    child_id = _unsent(bench, expires_at=utc_now() + timedelta(days=6))
    _reads(bench, child_id, said)
    with patch.object(renew_mod, '_order_is_due', side_effect=lambda o, *_a: o.id == bench.parent_id):
        bench.renew(call=renew_mod.scheduled_acme_renewal)
        assert bench.row().serial_number == bench.old_serial and _read_order(child_id) is not None
        _read_order(child_id).created_at -= timedelta(days=1)
        db.session.commit()
        bench.renew(call=renew_mod.scheduled_acme_renewal)
    assert bench.row().serial_number != bench.old_serial and _read_order(child_id) is not None


@anyone
@pytest.mark.parametrize('validating', [False, True])
def test_an_expired_order_without_a_request_goes(bench, said, validating):  # noqa: F811
    child_id = _unsent(bench, age=timedelta(hours=2), expires_at=utc_now() - timedelta(hours=1),
                       last_error_at=utc_now() if validating else None)
    _reads(bench, child_id, said)
    assert bench.renew()[0] and bench.client.create_order.call_count == 1
    assert _read_order(child_id) is None


def test_a_renewal_polls_on_through_a_passing_404(bench):  # noqa: F811
    def create(**_kwargs):
        child = bench.child(status='pending')
        _reads(bench, child.id, ANYONE['page 404'])
        return True, 'ok', child
    bench.client.create_order.side_effect = create

    def passes(*_a):
        _reads(bench, bench.extra_orders[-1], 'ready')
        return True
    with patch('services.acme.acme_client_service.AcmeClientService._sleep_before_next_poll', side_effect=passes):
        assert bench.renew()[0]
    assert len(bench.extra_orders) == 1 and bench.row().serial_number != bench.old_serial


# ---- a first issuance -----------------------------------------------------------------------------

@anyone
def test_a_status_check_closes_nothing(auth_client, bench, said):  # noqa: F811
    for status in ('pending', 'validating', 'ready'):
        order_id = bench.child(status=status, renewal_enabled=True).id
        _reads(bench, order_id, said)
        data = _status(auth_client, bench, order_id)
        assert (data['status'], data['order']['error_message'], data['acme_data']) == (status, None, {})


@anyone
def test_a_lost_answer_is_still_imported_after_it(auth_client, bench, said):  # noqa: F811
    order = bench.child(renewal_enabled=True)
    _answers(bench, LOST, 'valid')
    assert not bench.client.finalize_order(order, lease=OrderLease.take(order.id))[0]
    order_id, before = order.id, _read_order(order.id).status
    OrderLease.take(order_id)
    AcmeClientOrder.query.filter_by(id=order_id).update({'renewal_claimed_at': None})
    db.session.commit()
    _reads(bench, order_id, said)
    assert _status(auth_client, bench, order_id)['status'] == before and _held_key(order_id) is not None
    _reads(bench, order_id, 'valid')
    assert _status(auth_client, bench, order_id)['status'] == 'issued'
    bench.extra_certs.append(_read_order(order_id).certificate_id)


@anyone
def test_a_finalization_reads_on_to_its_certificate(bench, said):  # noqa: F811
    """After the request, and in the answer to the request itself."""
    for answers_itself in (False, True):
        order = bench.child(renewal_enabled=True)

        def taken(order_url, csr):
            held = bench.ca.orders[order_url]
            held['pem'], held['status'] = bench.ca.issue(csr.public_key(), held['names']), said
            return said if answers_itself and said.status_code == 200 else _answer(200, {
                'status': 'processing', 'identifiers': [], 'authorizations': [], 'finalize': f'{order_url}/finalize'})
        bench.ca.on_finalize_request = taken

        def passes(*_a):
            _reads(bench, order.id, 'valid')
            return True
        bench.client._sleep_before_next_poll = passes
        ok, message, cert_id = bench.client.finalize_order(order)
        assert ok, message
        bench.extra_certs.append(cert_id)


@pytest.mark.parametrize('renewed', [False, True])
def test_a_request_answered_invalid_by_anyone_then_silence_loses_nothing(bench, renewed):  # noqa: F811
    """The CA issued, and its certificate is found once it answers."""
    once = [True]
    bench.client._sleep_before_next_poll = lambda *_a: bool(once) and once.pop()

    def taken(order_url, csr):
        held = bench.ca.orders[order_url]
        held['pem'], held['status'] = bench.ca.issue(csr.public_key(), held['names']), LOST
        return ANYONE['json invalid']
    bench.ca.on_finalize_request = taken
    if renewed:
        with pytest.raises(Exception):
            bench.renew()
        order_id = bench.extra_orders[-1]
    else:
        order_id = bench.child(renewal_enabled=True).id
        assert not bench.client.finalize_order(_read_order(order_id))[0]
    order = _read_order(order_id)
    assert order is not None and order.status != 'invalid' and order.pending_key
    _reads(bench, order_id, 'valid')
    if renewed:
        assert bench.renew()[0] and bench.row().serial_number != bench.old_serial
        assert len(bench.extra_orders) == 1
    else:
        ok, message, cert_id = bench.client.finalize_order(_read_order(order_id))
        assert ok, message
        bench.extra_certs.append(cert_id)


def test_a_refused_request_keeps_its_key_unless_the_ca_says_ready(bench):  # noqa: F811
    order = bench.child(renewal_enabled=True)
    sent = _answers(bench, problem(400, 'badCSR'), ANYONE['json ready'])
    assert not bench.client.finalize_order(order)[0]
    assert sent and _held_key(order.id) is not None


@pytest.mark.parametrize('said, status', [(ANYONE['json invalid'], 'validating'), ('gone', 'invalid')])
def test_a_verification_closes_an_order_on_the_word_of_the_ca(auth_client, bench, said, status):  # noqa: F811
    order_id = bench.child(status='pending', renewal_enabled=True).id
    _reads(bench, order_id, said)
    with _ca(bench), patch('api.v2.acme_client.orders._run_auto_poll_background'):
        answer = auth_client.post(f'/api/v2/acme/client/orders/{order_id}/verify', json={'force': True})
    assert answer.status_code == 200 and _read_order(order_id).status == status


def test_the_automatic_path_reads_on_through_a_passing_404(bench, monkeypatch):  # noqa: F811
    from api.v2.acme_client import orders as orders_module
    monkeypatch.setattr(orders_module, '_dns_propagation_timeout', lambda: 0)
    order = bench.child(status='processing', renewal_enabled=True)
    _reads(bench, order.id, ANYONE['page 404'])
    slept = []

    def sleep(_seconds):
        slept.append(1)
        if len(slept) == 3:
            _reads(bench, order.id, 'ready')
    monkeypatch.setattr(orders_module.time, 'sleep', sleep)
    bench.client.find_invalid_authorization = lambda _order: None
    result = orders_module._auto_poll_and_finalize(bench.client, order)
    assert result['finalized'] and len(slept) == 3, result
    bench.extra_certs.append(result['certificate_id'])


# ---- the authorizations of an order ----------------------------------------------------------------

@pytest.mark.parametrize('body, found', [
    ({'status': 'invalid'}, False),
    ({'status': 'invalid', 'identifier': {'type': 'dns', 'value': 'x'}, 'challenges': []}, True)])
def test_an_authorization_is_invalid_on_the_word_of_the_ca(bench, body, found):  # noqa: F811
    order = bench.child(status='pending')
    order.set_challenges_dict({bench.name: {'authz_url': f'{bench.ca.base}/authz/1', 'url': f'{bench.ca.base}/chall/1'}})
    db.session.commit()
    bench.client._post = lambda *_a: _answer(200, body)
    assert (bench.client.find_invalid_authorization(order) is not None) is found


@pytest.mark.parametrize('answer, closed', [
    (_answer(403, {'detail': 'Invalid host header'}), False),
    (problem(400, 'malformed', 'authorization is invalid'), True)])
def test_a_challenge_refused_by_anyone_does_not_close_the_order(auth_client, bench, answer, closed):  # noqa: F811
    order = bench.child(status='pending', renewal_enabled=True)
    order.set_challenges_dict({bench.name: {'url': f'{bench.ca.base}/chall/1'}})
    db.session.commit()
    order_id, post = order.id, bench.ca.post
    del bench.client.verify_challenge
    bench.client._post = lambda url, *a, **k: answer if '/chall/' in url else post(url, *a, **k)
    with _ca(bench):
        auth_client.post(f'/api/v2/acme/client/orders/{order_id}/verify', json={'force': True})
    assert _read_order(order_id).status == ('invalid' if closed else 'pending')


# ---- time ends what nothing can be lost of ----------------------------------------------------------

@anyone
@pytest.mark.parametrize('age, expires, over', [
    (timedelta(days=1), timedelta(hours=1), False), (timedelta(days=1), -timedelta(hours=1), True),
    (timedelta(days=6), None, False), (timedelta(days=8), None, True)],
    ids=['not expired', 'expired', 'no expiry, a week', 'no expiry, over a week'])
def test_an_order_without_a_request_ends_with_time(auth_client, bench, said, age, expires, over):  # noqa: F811
    order = bench.child(status='validating', renewal_enabled=True, expires_at=expires and utc_now() + expires)
    order.created_at = utc_now() - age
    db.session.commit()
    _reads(bench, order.id, said)
    data = _status(auth_client, bench, order.id)
    assert (data['status'], data['order']['error_message']) == (('invalid', ORDER_GONE) if over else ('validating', None))


@pytest.mark.parametrize('said', [500, 403, LOST], ids=['500', '403', 'no answer'])
def test_time_does_not_speak_for_a_ca_that_is_down(auth_client, bench, said):  # noqa: F811
    order_id = bench.child(status='validating', renewal_enabled=True, expires_at=utc_now() - timedelta(days=1)).id
    _reads(bench, order_id, said)
    assert _status(auth_client, bench, order_id)['status'] == 'validating'


@anyone
def test_time_never_ends_an_order_whose_request_was_sent(auth_client, bench, said):  # noqa: F811
    child_id = _left_behind(bench, 'B')
    order = _read_order(child_id)
    before, order.expires_at, order.created_at = order.status, utc_now() - timedelta(days=29), utc_now() - timedelta(days=40)
    db.session.commit()
    _reads(bench, child_id, said)
    assert _status(auth_client, bench, child_id)['status'] == before and _held_key(child_id) is not None


@pytest.mark.parametrize('days, awaiting', [(6, 1), (8, 0)])
def test_an_order_of_unknown_expiry_does_not_hold_a_key_change_for_ever(bench, days, awaiting):  # noqa: F811
    account = AcmeClientAccount(label=f'word-{uuid.uuid4().hex[:8]}', directory_url=f'{bench.ca.base}/dir',
                                email='word@example.com')
    db.session.add(account)
    db.session.commit()
    order = bench.child(status='pending', acme_client_account_id=account.id)
    order.created_at = utc_now() - timedelta(days=days)
    db.session.commit()
    _reads(bench, order.id, ANYONE['page 404'])
    try:
        assert account_key_change._awaiting(bench.client, [account])[0] == awaiting
    finally:
        db.session.rollback()
        AcmeClientOrder.query.filter_by(id=order.id).delete()
        AcmeClientAccount.query.filter_by(id=account.id).delete()
        db.session.commit()

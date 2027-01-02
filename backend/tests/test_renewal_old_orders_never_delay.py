"""INVARIANT. While the CA is healthy, an old order never delays a renewal by more than a day, whatever error
the CA answers about it and while it validates it; one the CA says it is processing, by a week at most.
Neither by more than a third of the time the certificate had left, nor at the last passes before its end: no
wait outlasts the certificate. The orders opened for one certificate stay bounded, whatever the answers: three, then one
every third of that time (34 hours at least, a week at most), and never more than five in seven days.

The matrix crosses the state of the order at the CA, the answer to its request and the passes, with a key
UCM generated, one it reuses and an external CSR. Orders the CA reads invalid are not counted: they have no
certificate to come, and the ordinary pace of failed renewals applies to them."""
import uuid
from datetime import datetime, timedelta
from itertools import count as counting
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import db
from models.acme_models import AcmeClientOrder, DnsProvider
from models.api_key import APIKey
from services import acme_renewal_service as renew_mod
from services.acme import http01 as http01_mod
from services.acme.acme_client_service import AcmeClientService
from services.acme.order_lease import OrderLease
from tests.acme_fake_ca import key_pem, leaf_of, problem
from tests.test_acme_finalize_key_kept import LOST, OUTAGE, _read_order
from tests.test_acme_renewal_in_place import (  # noqa: F401
    Bench, _csr_for, _restore_config, _set_config, revoke_on_renewal)
from utils.datetime_utils import utc_isoformat, utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

PASS = timedelta(seconds=renew_mod.RENEWAL_PASS_SECONDS)
PASSES_IN_A_DAY = timedelta(days=1) // PASS
PASSES_IN_A_WEEK = 7 * PASSES_IN_A_DAY


def _longest(case):
    """The passes an order may delay the renewal of the bench's certificate, which has 30 days left."""
    return PASSES_IN_A_WEEK if 'processing' in case else PASSES_IN_A_DAY


# Answers that are not the CA's: a firewall, a maintenance page
PAGE_404 = SimpleNamespace(status_code=404, headers={}, text='<html>', json=lambda: {})
MAINTENANCE = SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {'status': 'down'})
TAKEN = SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {'status': 'processing'})

# (answer to the finalize request, what the CA says of the order from then on)
ANSWERS = {
    'unauthorized': (problem(403, 'unauthorized'), 'ready'),
    'rejectedIdentifier': (problem(400, 'rejectedIdentifier'), 'ready'),
    'orderNotReady': (problem(403, 'orderNotReady'), 'ready'),
    'userActionRequired': (problem(403, 'userActionRequired'), 'ready'),
    'caa': (problem(403, 'caa'), 'ready'),
    'rateLimited': (problem(429, 'rateLimited'), 'ready'),
    'serverInternal': (problem(500, 'serverInternal'), 'ready'),
    'outage page': (OUTAGE, 'ready'),
    'no answer': (LOST, 'ready'),
    'malformed': (problem(400, 'malformed'), 'ready'),
    'badPublicKey': (problem(400, 'badPublicKey'), 'ready'),
    'refused, then pending': (problem(403, 'unauthorized'), 'pending'),
    'refused, then unreadable': (problem(400, 'malformed'), 403),
    'taken, processing for ever': (TAKEN, 'processing'),
    'taken, then 404': (TAKEN, 'gone'),
    'taken, then 403': (TAKEN, 403),
    'taken, then 500': (TAKEN, 500),
    'taken, then no answer': (TAKEN, LOST),
    'no answer, then 404': (LOST, 'gone'),
    'taken, then page 404': (TAKEN, PAGE_404),
    'taken, then maintenance': (TAKEN, MAINTENANCE),
}
# What the CA says of an order whose request was sent by a renewal that was killed
STATES = {'processing': 'processing', 'pending': 'pending', '404': 'gone', '400': 400, '403': 403, '500': 500,
          'no answer': LOST, 'invalid': 'invalid', 'page 404': PAGE_404, 'maintenance': MAINTENANCE}


@pytest.fixture
def bench(app):
    with app.app_context():
        email = _set_config('acme.client.email', 'old@example.com')
        b = Bench(f'old-{uuid.uuid4().hex[:8]}.example.com')
        b.client._order_poll_limits = lambda: ([True], 1)  # each request is followed by one read, without a wait
        b.client._sleep_before_next_poll = lambda once, _interval: bool(once) and once.pop()
        yield b
        b.cleanup()
        _restore_config('acme.client.email', email)


@pytest.fixture(params=['generate', 'reuse', 'csr'])
def source(request, bench):
    parent = bench.parent()
    parent.key_source = request.param
    if request.param == 'csr':
        parent.csr_pem = _csr_for(bench.key, bench.name).public_bytes(serialization.Encoding.PEM).decode()
    db.session.commit()
    return request.param


def _answer(bench, answer, state, only_first=False):
    """The CA answers so to every order, or to the first one asked only. The URLs it was sent a request for."""
    asked = []

    def answered(url, csr):
        asked.append(url)
        if only_first and url != asked[0]:
            return None  # healthy: certified
        held = bench.ca.orders[url]
        held['status'] = state
        if isinstance(answer, Exception):
            raise answer
        return answer

    bench.ca.on_finalize_request = answered
    return asked


def _elapse(bench, span):
    """``span`` goes by: every date of the bench's orders is that much older."""
    db.session.rollback()
    for order in AcmeClientOrder.query.filter(AcmeClientOrder.id.in_([bench.parent_id, *bench.extra_orders])):
        for column in ('created_at', 'last_error_at', 'expires_at', 'last_renewal_at'):
            if getattr(order, column):
                setattr(order, column, getattr(order, column) - span)
        told = order.finalize_problem
        if told and told.get('at'):
            at = datetime.fromisoformat(told['at'].rstrip('Z'))
            order.finalize_problem = {**told, 'at': utc_isoformat(at - span)}
    db.session.commit()


def _passes(bench, count, until_renewed=False):
    """``count`` scheduled passes, one every PASS; the number run when the certificate changed, or None."""
    with patch.object(renew_mod, '_order_is_due', side_effect=lambda o, *_a: o.id == bench.parent_id):
        for number in range(count):
            if number:
                _elapse(bench, PASS)
            bench.renew(call=renew_mod.scheduled_acme_renewal)
            if until_renewed and bench.row().serial_number != bench.old_serial:
                return number
    return None


def _left(bench, state='ready', **fields):
    """An order a killed renewal left, its request sent; the CA says ``state`` of it."""
    parent = bench.parent()
    key = ec.generate_private_key(ec.SECP256R1()) if parent.key_source == 'generate' else bench.key
    order = bench.child(renewal_enabled=False, renewal_of_order_id=bench.parent_id, key_source=parent.key_source,
                        csr_pem=parent.csr_pem, **fields)
    if parent.key_source == 'reuse':
        order.source_certificate_id = bench.cert_id
    if parent.key_source == 'generate':
        order.pending_key = key_pem(key)
    order.sent_csr = _csr_for(key, bench.name).public_bytes(serialization.Encoding.PEM).decode()
    db.session.commit()
    bench.ca.orders[order.order_url]['status'] = state
    return order, key


# ---- a healthy CA: renewed within a day --------------------------------------------------------

@pytest.mark.parametrize('failures', [0, 3, 4, 9])
@pytest.mark.parametrize('case', ANSWERS)
def test_a_request_never_answered_well_delays_the_renewal_by_a_day_at_most(bench, source, case, failures):
    bench.parent().renewal_failures = failures
    db.session.commit()
    _answer(bench, *ANSWERS[case], only_first=True)
    passed = _passes(bench, 30, until_renewed=True)
    assert passed in range(1, PASSES_IN_A_DAY + 1) if _longest(case) == PASSES_IN_A_DAY else passed == _longest(case)


@pytest.mark.parametrize('failures', [0, 3, 4, 9])
@pytest.mark.parametrize('state', STATES)
def test_an_order_left_in_any_state_delays_the_renewal_by_a_day_at_most(bench, source, state, failures):
    bench.parent().renewal_failures = failures
    db.session.commit()
    _left(bench, STATES[state])
    assert _passes(bench, 30, until_renewed=True) in range(_longest(state) + 1)


@pytest.mark.parametrize('state', STATES)
def test_an_order_already_old_does_not_delay_the_renewal_at_all(bench, source, state):
    _left(bench, STATES[state])
    _elapse(bench, timedelta(days=8))
    assert _passes(bench, 1, until_renewed=True) == 0


def test_an_order_is_waited_for_before_another_is_opened(bench):
    """A CA may take hours to issue: no second certificate is asked for in the meantime."""
    order, key = _left(bench, 'processing')
    _passes(bench, 3)
    bench.client.create_order.assert_not_called()
    issued = bench.ca.issue(key.public_key(), [bench.name])
    bench.ca.orders[order.order_url].update(status='valid', pem=issued)
    assert _passes(bench, 1, until_renewed=True) == 0
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


@pytest.mark.parametrize('state', ['processing', 403])
def test_no_request_is_sent_for_another_order_while_a_recent_one_is_waited_for(bench, state):
    old, _key = _left(bench, 'ready')
    _elapse(bench, timedelta(days=3))
    _left(bench, state)
    asked = _answer(bench, None, 'valid')
    _passes(bench, 1)
    assert not asked and _read_order(old.id) is not None


# ---- the certificate's life sets the waits ---------------------------------------------------------

def _runs(bench, left, heals, answer, state, days):
    """Scheduled passes for ``days``, the certificate ending ``left`` from the first: the time of the pass that
    renewed it (None: never), and when each order was first sent a request. Healthy from ``heals`` on, the CA
    still says ``state`` of the orders it took before."""
    parent = bench.parent()
    parent.expires_at = utc_now() + left
    db.session.commit()
    clock, sent = [timedelta(0)], {}

    def answered(url, csr):
        if url not in sent:
            sent[url] = clock[0]
            if heals is not None and clock[0] >= heals:
                return None
        bench.ca.orders[url]['status'] = state
        if isinstance(answer, Exception):
            raise answer
        return answer

    bench.ca.on_finalize_request = answered
    for number in counting():
        clock[0] = number * PASS
        if clock[0] > timedelta(days=days):
            return None, sorted(sent.values())
        if number:
            _elapse(bench, PASS)
        if _passes(bench, 1, until_renewed=True) == 0:
            return clock[0], sorted(sent.values())


@pytest.mark.parametrize('state', ['page 404', 'processing', '403'])
@pytest.mark.parametrize('left, hours', [(9, 0), (18, 6), (30, 10), (48, 16), (72, 21), (720, 21)])
def test_an_order_without_a_request_is_waited_for_a_third_of_the_time_left_a_day_at_most(bench, left, hours, state):
    """Nothing can be lost of it. The last passes before the end of the certificate wait for nothing."""
    order = bench.child(renewal_enabled=False, renewal_of_order_id=bench.parent_id)
    bench.ca.orders[order.order_url]['status'] = STATES[state]
    order.last_error_at = utc_now()     # submitted, and not read validated
    bench.parent().expires_at = utc_now() + timedelta(hours=left)
    db.session.commit()
    if hours:
        _elapse(bench, timedelta(hours=hours) - timedelta(minutes=30))
        assert _passes(bench, 1, until_renewed=True) is None
        _elapse(bench, timedelta(hours=1))
    assert _passes(bench, 1, until_renewed=True) == 0


def _most_in_a_week(times):
    return max(sum(start <= t < start + timedelta(days=7) for t in times) for start in times)


STUCK = ['taken, processing for ever', 'taken, then 403', 'taken, then 404', 'taken, then page 404', 'no answer']


@pytest.mark.parametrize('case', STUCK)
@pytest.mark.parametrize('life', [1, 6, 47, 90])
@pytest.mark.parametrize('share', [0, 0.25, 0.5, 0.75])
def test_the_certificate_is_renewed_before_its_end_whenever_the_ca_heals(bench, life, share, case):
    left = timedelta(days=life) / 3
    renewed, sent = _runs(bench, left, left * share, *ANSWERS[case], days=life)
    assert renewed is not None and renewed < left
    assert _most_in_a_week(sent) <= 5


@pytest.mark.parametrize('case', STUCK)
@pytest.mark.parametrize('left', [-1, 2, 16, 30])
def test_a_ca_that_never_answers_well_issues_five_certificates_a_week_at_most(bench, left, case):
    _renewed, sent = _runs(bench, timedelta(days=left), None, *ANSWERS[case], days=21)
    assert _most_in_a_week(sent) <= 5
    gaps = [later - sooner for sooner, later in zip(sent[2:], sent[3:])]
    # One more is opened at the last passes before the end of the certificate, whatever the pace
    assert gaps and sum(gap < timedelta(hours=34) for gap in gaps) <= (left in (2, 16))
    if left < 0:  # nothing in service any more: never a week without a try
        assert max(gaps) <= timedelta(days=2)


@pytest.mark.parametrize('left, hours', [(-1, 34), (3, 34), (9, 72), (30, 168)])
def test_past_three_orders_another_opens_after_a_third_of_the_time_left(bench, left, hours):
    for _ in range(renew_mod.KEPT_BESIDE):
        _left(bench, 403)
    _elapse(bench, timedelta(hours=hours) - timedelta(minutes=30))
    bench.parent().expires_at = utc_now() - timedelta(hours=hours) + timedelta(days=left, minutes=30)
    db.session.commit()
    assert _passes(bench, 1, until_renewed=True) is None
    _elapse(bench, timedelta(hours=1))
    assert _passes(bench, 1, until_renewed=True) == 0


@pytest.mark.parametrize('failures', [1, 9])
@pytest.mark.parametrize('left, hours', [(-1, 21), (2, 16), (9, 72), (30, 168)])
def test_an_order_the_ca_is_processing_is_waited_for_a_third_of_the_time_left(bench, left, hours, failures):
    order, _key = _left(bench, 'processing')
    order.status = 'processing'
    parent = bench.parent()
    parent.expires_at = utc_now() + timedelta(days=left)
    parent.renewal_failures = failures
    db.session.commit()
    _elapse(bench, timedelta(hours=hours) - timedelta(minutes=30))
    bench.parent().last_error_at = None
    db.session.commit()
    assert _passes(bench, 1, until_renewed=True) is None
    bench.client.create_order.assert_not_called()
    _elapse(bench, timedelta(hours=1))
    assert _passes(bench, 1, until_renewed=True) == 0


@pytest.mark.parametrize('failures', [1, 9])
def test_the_pass_that_may_open_another_order_is_not_held_back_by_the_daily_pace(bench, failures):
    for _ in range(renew_mod.KEPT_BESIDE):
        _left(bench, 403)
    _elapse(bench, timedelta(hours=33))
    parent = bench.parent()
    # Over before they were opened: 34 hours
    parent.expires_at, parent.renewal_failures = utc_now() - timedelta(days=2), failures
    parent.last_error_at = utc_now()
    db.session.commit()
    _elapse(bench, timedelta(hours=2))
    assert _passes(bench, 1, until_renewed=True) == 0


def test_one_request_only_is_sent_in_a_pass_when_the_ca_takes_it(bench):
    """Two old orders ready: the CA takes the first request, and may issue for it."""
    first, second = _left(bench)[0].id, _left(bench)[0].id
    _elapse(bench, timedelta(days=8))
    asked = _answer(bench, TAKEN, 'processing')
    _passes(bench, 1)
    assert len(asked) == 1
    bench.client.create_order.assert_not_called()
    assert 'still working on the certificate request' in _read_order(bench.parent_id).error_message
    assert {_read_order(first).status, _read_order(second).status} != {'processing'}


@pytest.mark.parametrize('state', ['processing', 'valid'])
def test_an_order_whose_key_is_not_held_is_not_waited_for(bench, state):
    order, _key = _left(bench, state)
    order.pending_key = None
    db.session.commit()
    assert _passes(bench, 1, until_renewed=True) == 0


def test_an_order_replaced_since_does_not_quicken_the_daily_pace(bench):
    _left(bench, 403)
    _elapse(bench, timedelta(hours=20))
    parent = bench.parent()
    parent.last_renewal_at = parent.last_error_at = utc_now()
    parent.renewal_failures = 9
    db.session.commit()
    _elapse(bench, timedelta(hours=2))
    _passes(bench, 1)
    bench.client.create_order.assert_not_called()


def test_a_wait_ended_before_the_last_failure_does_not_quicken_the_daily_pace(bench):
    """A third of 48 hours is 16: the failure at 18 hours came after it, and the next attempt a day later."""
    _left(bench, 403)
    bench.parent().expires_at = utc_now() + timedelta(hours=48)
    db.session.commit()
    _elapse(bench, timedelta(hours=18))
    parent = bench.parent()
    parent.renewal_failures, parent.last_error_at = 9, utc_now()
    db.session.commit()
    _elapse(bench, timedelta(hours=4))
    _passes(bench, 1)
    bench.client.create_order.assert_not_called()


# ---- the orders stay bounded -----------------------------------------------------------------------

@pytest.mark.parametrize('case', ANSWERS)
def test_a_ca_that_never_issues_is_not_asked_for_one_order_per_pass(bench, source, case):
    asked = _answer(bench, *ANSWERS[case])
    _passes(bench, 6 * PASSES_IN_A_DAY)
    assert bench.client.create_order.call_count == (renew_mod.KEPT_BESIDE if _longest(case) == PASSES_IN_A_DAY else 1)
    _passes(bench, 8 * PASSES_IN_A_DAY)
    # A request refused with the order still ready issued nothing: its order goes after a week
    may_be_certified = case not in ('malformed', 'badPublicKey')
    assert bench.client.create_order.call_count <= renew_mod.KEPT_BESIDE + (1 if may_be_certified else 3)
    assert len(set(asked)) == bench.client.create_order.call_count


def test_a_certificate_for_another_key_each_time_is_bounded_too(bench):
    def swapped(url, csr):
        stray = ec.generate_private_key(ec.SECP256R1()).public_key()
        bench.ca.orders[url].update(status='valid', pem=bench.ca.issue(stray, [bench.name]))
        return TAKEN

    bench.ca.on_finalize_request = swapped
    _passes(bench, 6 * PASSES_IN_A_DAY)
    assert bench.client.create_order.call_count == renew_mod.KEPT_BESIDE


@pytest.mark.parametrize('down', ['directory', 'newOrder 503', 'newOrder lost'])
def test_a_ca_that_is_down_is_not_asked_for_another_order(bench, down):
    _left(bench, 503)
    _elapse(bench, timedelta(days=3))
    tried = []

    def directory():
        if down == 'directory':
            raise LOST
        return {'newOrder': f'{bench.ca.base}/new-order'}

    post = bench.ca.post

    def answer(url, payload, use_jwk=False):
        if not url.endswith('/new-order'):
            return post(url, payload, use_jwk)
        tried.append(url)
        if down == 'newOrder lost':
            raise LOST
        return OUTAGE

    bench.client._post, bench.client._fetch_directory = answer, directory
    bench.client.ensure_account = lambda _email: (True, 'ok')
    bench.client.create_order = lambda **kwargs: AcmeClientService.create_order(bench.client, **kwargs)
    count = AcmeClientOrder.query.count()
    _passes(bench, 3)
    assert AcmeClientOrder.query.count() == count and bool(tried) is (down != 'directory')
    assert 'Order creation failed' in _read_order(bench.parent_id).error_message


def test_an_order_kept_after_the_ca_refused_its_request_is_finished_with_its_key(bench):
    """Put aside, not given up: once the CA takes its request, its certificate is the one imported."""
    _answer(bench, *ANSWERS['unauthorized'])
    _passes(bench, PASSES_IN_A_DAY + 1)
    first, second = bench.extra_orders
    bench.ca.on_finalize_request = None
    _elapse(bench, timedelta(days=2))
    assert _passes(bench, 1, until_renewed=True) == 0
    assert bench.client.create_order.call_count == 2
    assert (_read_order(first) is None) is not (_read_order(second) is None)


# ---- only a certificate that lasts longer replaces the one in place ------------------------------

@pytest.mark.parametrize('days', [-1, 20, 30])
def test_a_certificate_that_ends_no_later_than_the_one_in_place_is_not_imported(bench, revoke_on_renewal, days):  # noqa: F811
    order, key = _left(bench)
    old = bench.ca.issue(key.public_key(), [bench.name], days=days)
    bench.ca.orders[order.order_url].update(status='valid', pem=old)
    if days == 30:  # to the second
        bench.row().valid_to = leaf_of(old).not_valid_after_utc.replace(tzinfo=None)
        db.session.commit()
    bench.client.create_order.side_effect = lambda **_kw: (False, 'down', None)
    _passes(bench, 1)
    bench.client.create_order.assert_called_once()
    assert bench.row().serial_number == bench.old_serial and not bench.row().revoked
    bench.client.revoke_certificate.assert_not_called()
    assert _read_order(order.id).pending_key  # left as it is
    bench.client.create_order.side_effect = bench._create_order
    assert _passes(bench, 1, until_renewed=True) == 0
    assert bench.row().serial_number != str(leaf_of(old).serial_number)


def test_a_new_certificate_shorter_than_the_one_in_place_is_imported(bench):
    """A CA that shortens its certificates, or asks for a replacement before a revocation (RFC 9773)."""
    issue = bench.ca.issue
    bench.ca.issue = lambda key, names, days=6: issue(key, names, days=days)
    assert _passes(bench, 1, until_renewed=True) == 0


def test_a_certificate_already_over_is_never_imported(bench):
    issue = bench.ca.issue
    bench.ca.issue = lambda key, names, days=-1: issue(key, names, days=days)
    _passes(bench, 1)
    assert bench.row().serial_number == bench.old_serial
    assert _read_order(bench.extra_orders[-1]).pending_key


def test_over_a_revoked_certificate_any_one_still_valid_is_imported(bench):
    order, key = _left(bench)
    bench.ca.orders[order.order_url].update(status='valid', pem=bench.ca.issue(key.public_key(), [bench.name], days=20))
    row = bench.row()
    row.revoked = True
    db.session.commit()
    _passes(bench, 1)
    assert bench.parent().certificate_id != bench.cert_id and _read_order(order.id) is None
    bench.client.create_order.assert_not_called()


def test_the_dates_of_the_bench_move_together(bench):
    """The clock of these tests: a pass sees an order as old as the time gone by."""
    order, _key = _left(bench)
    _elapse(bench, timedelta(hours=5))
    assert timedelta(hours=5) <= utc_now() - _read_order(order.id).created_at < timedelta(hours=6)


# ---- the clock of the wait -----------------------------------------------------------------------------

@pytest.mark.parametrize('failures', [1, 9])
@pytest.mark.parametrize('age, waited', [(timedelta(hours=20, minutes=50), True), (timedelta(hours=23, minutes=50), False)])
def test_the_pass_a_day_later_no_longer_waits_for_an_order_opened_during_the_first(bench, age, waited, failures):
    """The order is a few minutes younger than the pass that opened it, and older than its failure."""
    _left(bench, 403)
    parent = bench.parent()
    parent.renewal_failures, parent.last_error_at = failures, utc_now()
    db.session.commit()
    _elapse(bench, age)
    assert (_passes(bench, 1, until_renewed=True) is None) is waited


def test_an_order_left_beside_does_not_quicken_a_renewal_slowed_to_once_a_day(bench):
    _left(bench, 403)
    _elapse(bench, timedelta(days=3))
    bench.parent().renewal_failures = 9
    db.session.commit()
    bench.client.create_order.side_effect = lambda **_kw: (False, 'down', None)
    _passes(bench, 2 * PASSES_IN_A_DAY)
    assert bench.client.create_order.call_count == 2


def test_an_order_whose_key_is_held_elsewhere_is_found_whatever_its_status_here(bench):
    parent = bench.parent()
    parent.key_source = 'reuse'
    db.session.commit()
    order, key = _left(bench)
    order.status = 'pending'
    db.session.commit()
    issued = bench.ca.issue(key.public_key(), [bench.name])
    bench.ca.orders[order.order_url].update(status='valid', pem=issued)
    assert _passes(bench, 1, until_renewed=True) == 0
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


# ---- HTTP-01: the pending order a renewal takes up again ----------------------------------------------

@pytest.fixture
def http01(bench, monkeypatch):
    parent = bench.parent()
    parent.challenge_type = 'http-01'
    db.session.commit()
    monkeypatch.setattr(renew_mod, 'wait_for_http01', lambda *_a: {'ok': True})

    def pending(**fields):
        order = bench.child(status='pending', renewal_enabled=False, **fields)
        order.challenge_type = 'http-01'
        order.set_challenges_dict({bench.name: {'token': 't', 'key_authorization': 't.k'}})
        db.session.commit()
        return order
    return pending


@pytest.mark.parametrize('failures', [0, 4, 9])
@pytest.mark.parametrize('state', ['pending', 'processing', 400, 403, 500, LOST, 'gone', 'invalid'])
def test_a_pending_order_taken_up_again_delays_the_renewal_by_a_day_at_most(bench, http01, state, failures):
    bench.parent().renewal_failures = failures
    db.session.commit()
    bench.ca.orders[http01().order_url]['status'] = state
    assert _passes(bench, 12, until_renewed=True) in range(PASSES_IN_A_DAY + 1)


@pytest.mark.parametrize('state', ['pending', 403])
def test_a_pending_order_whose_request_was_sent_is_not_taken_up_again(bench, http01, state):
    order = http01(renewal_of_order_id=bench.parent_id)
    order.pending_key = key_pem(ec.generate_private_key(ec.SECP256R1()))
    db.session.commit()
    bench.ca.orders[order.order_url]['status'] = state
    _elapse(bench, timedelta(days=3))
    assert _passes(bench, 1, until_renewed=True) == 0
    assert _read_order(order.id).pending_key


@pytest.mark.parametrize('state', ['pending', 'processing', 403, LOST, 'gone', 'invalid'])
def test_a_pending_order_already_old_does_not_delay_the_renewal_at_all(bench, http01, state):
    bench.ca.orders[http01().order_url]['status'] = state
    _elapse(bench, timedelta(days=3))
    assert _passes(bench, 1, until_renewed=True) == 0


def test_an_order_taken_up_again_whose_request_was_sent_is_waited_for(bench, http01):
    bench.ca.orders[http01().order_url]['status'] = 'ready'
    _elapse(bench, timedelta(days=3))
    _answer(bench, *ANSWERS['taken, processing for ever'])
    _passes(bench, 1)
    bench.client.create_order.assert_not_called()


def test_a_pending_order_never_submitted_is_taken_up_again_whatever_its_age(bench, http01, monkeypatch):
    """Its file is not reachable: the CA was not asked, and one order is enough."""
    order = http01()
    monkeypatch.setattr(renew_mod, 'wait_for_http01', lambda *_a: {'ok': False, 'reasons': {bench.name: 'timeout'}})
    _passes(bench, 3 * PASSES_IN_A_DAY)
    bench.client.create_order.assert_not_called()
    monkeypatch.setattr(renew_mod, 'wait_for_http01', lambda *_a: {'ok': True})
    bench.ca.orders[order.order_url]['status'] = 'ready'
    _elapse(bench, timedelta(days=1, minutes=5))
    assert _passes(bench, 1, until_renewed=True) == 0
    bench.client.create_order.assert_not_called()


# ---- a CA that validates slower than UCM polls ----------------------------------------------------------

class Zone:
    """The TXT values in place at the DNS provider."""

    def __init__(self):
        self.values = set()

    def create_txt_record(self, domain, record_name, record_value, ttl=300):
        self.values.add(record_value)
        return True, 'ok'

    def delete_txt_record(self, domain, record_name, record_value=None):
        self.values.discard(record_value)
        return True, 'ok'


@pytest.fixture(params=['dns-01', 'http-01'])
def slow(request, bench, monkeypatch):
    """Orders a renewal opens are pending at the CA; ``proofs()`` are the tokens still in place."""
    bench.dns, tokens = Zone(), []
    monkeypatch.setattr('services.acme.acme_client_service.create_provider', lambda *_a: bench.dns)
    monkeypatch.setattr(renew_mod, 'wait_for_http01', lambda *_a: {'ok': True})
    bench.parent().challenge_type = request.param
    db.session.commit()

    def create(**_kwargs):
        token = f'token{len(tokens)}{uuid.uuid4().hex[:6]}'
        tokens.append(token)
        order = bench.child(status='pending')
        order.challenge_type = request.param
        order.set_challenges_dict({bench.name: {
            'token': token, 'key_authorization': f'{token}.k', 'dns_txt_value': token,
            'dns_txt_name': f'_acme-challenge.{bench.name}'}})
        db.session.commit()
        return True, 'ok', order

    def proofs():
        if request.param == 'dns-01':
            return [t for t in tokens if t in bench.dns.values]
        return [t for t in tokens if http01_mod.key_authorization_for_token(t)]

    bench.client.create_order.side_effect = create
    return SimpleNamespace(tokens=tokens, proofs=proofs)


def _states_from(bench, state_of):
    """Before each pass, the CA says ``state_of(age, position)`` of each order never finalized."""
    for position, order_id in enumerate(bench.extra_orders):
        order = _read_order(order_id)
        if order is not None and not order.sent_csr:
            bench.ca.orders[order.order_url]['status'] = state_of(utc_now() - order.created_at, position)


@pytest.mark.parametrize('failures', [0, 9])
@pytest.mark.parametrize('hours', [6, 12, 20, 30, 50, 72, 100])
def test_an_order_validated_in_hours_renews_the_certificate(bench, slow, hours, failures):
    bench.parent().renewal_failures = failures
    db.session.commit()
    for number in range(40):
        if number:
            _elapse(bench, PASS)
        assert len(slow.proofs()) == len(slow.tokens)  # each one stays while it may be validated
        _states_from(bench, lambda age, _n: 'ready' if age >= timedelta(hours=hours) else 'pending')
        if _passes(bench, 1, until_renewed=True) == 0:
            break
    # Slowed to a pass a day, it is read at the next one
    assert number * PASS <= timedelta(hours=hours) + (timedelta(days=1) if number > 5 or failures else PASS)
    assert len(slow.tokens) <= renew_mod.KEPT_BESIDE
    assert slow.proofs() == []
    assert not [i for i in bench.extra_orders if _read_order(i)]


@pytest.mark.parametrize('failures', [0, 4, 9])
@pytest.mark.parametrize('state', ['pending', 'processing', 400, 403, 500, LOST])
def test_an_order_never_validated_delays_the_renewal_by_a_day_at_most(bench, slow, state, failures):
    bench.parent().renewal_failures = failures
    db.session.commit()
    create = bench.client.create_order.side_effect

    def opened(**kwargs):
        done = create(**kwargs)
        bench.ca.orders[done[2].order_url]['status'] = state if len(slow.tokens) == 1 else 'ready'
        return done

    bench.client.create_order.side_effect = opened
    assert _passes(bench, 12, until_renewed=True) in range(1, PASSES_IN_A_DAY + 1)
    assert slow.proofs() == []


@pytest.mark.parametrize('failures', [0, 4])
@pytest.mark.parametrize('life', [1, 6, 90])
@pytest.mark.parametrize('share', [0, 0.25, 0.5, 0.75])
def test_a_page_read_for_an_order_never_lets_the_certificate_end(bench, slow, life, share, failures):
    """A firewall answers about the orders opened before ``share`` of the time left; the CA about the others."""
    left = timedelta(days=life) / 3
    bench.parent().expires_at, bench.parent().renewal_failures = utc_now() + left, failures
    db.session.commit()
    create, clock, times = bench.client.create_order.side_effect, [timedelta(0)], []

    def opened(**kwargs):
        done = create(**kwargs)
        times.append(clock[0])
        bench.ca.orders[done[2].order_url]['status'] = 'ready' if clock[0] >= left * share else PAGE_404
        return done
    bench.client.create_order.side_effect = opened
    while _passes(bench, 1, until_renewed=True) is None:
        clock[0] += PASS
        assert clock[0] < left, 'the certificate ended'
        _elapse(bench, PASS)
    assert _most_in_a_week(times) <= renew_mod.KEPT_PER_WEEK


def test_a_pending_order_taken_up_again_at_the_last_pass_gives_way_at_once(bench, http01):
    bench.ca.orders[http01().order_url]['status'] = PAGE_404
    bench.parent().expires_at = utc_now() + timedelta(hours=8)
    db.session.commit()
    assert _passes(bench, 1, until_renewed=True) == 0


def test_orders_never_validated_are_bounded(bench, slow):
    _passes(bench, 6 * PASSES_IN_A_DAY)
    assert len(slow.tokens) == renew_mod.KEPT_BESIDE == len(slow.proofs())
    assert 'validating' in _read_order(bench.parent_id).error_message


@pytest.mark.parametrize('state', ['invalid', 'gone'])
def test_an_order_the_ca_fails_to_validate_goes_with_its_proof(bench, slow, state):
    _passes(bench, 1)
    (first,), (token,) = bench.extra_orders, slow.tokens
    assert slow.proofs() == [token]
    bench.ca.orders[_read_order(first).order_url]['status'] = state
    _passes(bench, 1)
    assert _read_order(first) is None and token not in slow.proofs()
    assert len(slow.tokens) == 2  # another one, in the same pass


def test_the_proof_is_submitted_again_while_the_order_is_waited_for(bench, slow):
    """RFC 8555 §8.2: a client asks for a retry by sending its response again."""
    submitted = []
    bench.client.verify_challenge = lambda order, _domain: submitted.append(order.id) or (True, 'submitted')
    _passes(bench, 2)
    assert submitted == bench.extra_orders * 2


def test_an_order_whose_proof_the_ca_did_not_take_is_not_kept(bench, slow):
    bench.client.verify_challenge = lambda *_a: (False, 'refused')
    _passes(bench, 1)
    assert _read_order(bench.extra_orders[0]) is None and slow.proofs() == []


def test_a_request_the_ca_took_is_waited_for_before_an_order_validated_late(bench, slow):
    _passes(bench, 1)
    late = _read_order(bench.extra_orders[0])
    taken, _key = _left(bench, 'processing')
    bench.ca.orders[late.order_url]['status'] = 'ready'
    asked = _answer(bench, None, 'valid')
    _passes(bench, 1)
    assert not asked and _read_order(taken.id) is not None


def test_an_order_validated_late_goes_before_one_that_is_not(bench, slow):
    _passes(bench, 1)
    _elapse(bench, timedelta(days=1))
    _passes(bench, 1)
    late, recent = bench.extra_orders
    bench.ca.orders[_read_order(late).order_url]['status'] = 'ready'
    assert _passes(bench, 1, until_renewed=True) == 0
    assert _read_order(recent) is None and slow.proofs() == []


def test_an_order_left_beside_is_read_only(bench, slow):
    submitted = []
    bench.client.verify_challenge = lambda order, _domain: submitted.append(order.id) or (True, 'submitted')
    _passes(bench, 1)
    first = bench.extra_orders[0]
    _elapse(bench, timedelta(days=1))
    _passes(bench, 1)
    assert submitted.count(first) == 1 and len(bench.extra_orders) == 2


def test_the_records_of_an_order_are_removed_once(bench, slow, monkeypatch):
    """Validated, then its request refused: nothing of its validation is left to undo."""
    removed = []
    clean = AcmeClientService.cleanup_dns_challenge
    monkeypatch.setattr(renew_mod.AcmeClientService, 'cleanup_dns_challenge',
                        staticmethod(lambda order: removed.append(order.id) or clean(order)))
    _passes(bench, 1)
    first = bench.extra_orders[0]
    bench.ca.orders[_read_order(first).order_url]['status'] = 'ready'
    _answer(bench, *ANSWERS['malformed'])
    _passes(bench, 2 * PASSES_IN_A_DAY)
    assert removed.count(first) == 1


def test_an_order_taken_up_again_keeps_the_key_it_sent_once_another_renews(bench, http01):
    first = http01().id
    bench.ca.orders[_read_order(first).order_url]['status'] = 'ready'
    _answer(bench, *ANSWERS['taken, then 403'], only_first=True)
    assert _passes(bench, 30, until_renewed=True) == PASSES_IN_A_DAY
    assert _read_order(first).pending_key


@pytest.mark.parametrize('failures', [1, 9])
def test_orders_being_validated_count_in_the_pace_too(bench, slow, failures):
    _passes(bench, 2 * PASSES_IN_A_DAY + 1)
    assert len(slow.tokens) == renew_mod.KEPT_BESIDE
    newest = _read_order(bench.extra_orders[-1])
    parent = bench.parent()
    parent.expires_at = newest.created_at  # over: 34 hours
    db.session.commit()
    _elapse(bench, timedelta(hours=33))
    bench.parent().renewal_failures, bench.parent().last_error_at = failures, utc_now()
    db.session.commit()
    _elapse(bench, timedelta(hours=2))
    _passes(bench, 1)
    assert len(slow.tokens) == renew_mod.KEPT_BESIDE + 1


# ---- a renewal somebody asks for always goes --------------------------------------------------------------

@pytest.fixture(params=['session', 'API key'])
def click(request, app, bench, auth_client):
    """POST .../renew against the bench's CA, by the administrator's session or a key of their own."""
    client, headers = auth_client, {}
    if request.param == 'API key':
        minted = auth_client.post('/api/v2/account/apikeys', json={
            'name': bench.name, 'permissions': ['read:acme', 'write:acme'], 'password': 'changeme123'})
        assert minted.status_code == 201, minted.get_json()
        client, headers = app.test_client(), {'X-API-Key': minted.get_json()['data']['key']}
    yield lambda: bench.renew(call=lambda: client.post(
        f'/api/v2/acme/client/orders/{bench.parent_id}/renew', json={}, headers=headers))
    db.session.rollback()
    APIKey.query.filter_by(name=bench.name).delete()  # ten a user at most
    db.session.commit()


def _renewed(bench, answer, opened):
    assert answer.status_code == 200, answer.get_json()
    assert bench.row().serial_number != bench.old_serial
    assert bench.client.create_order.call_count == opened


@pytest.mark.parametrize('state', ['gone', 403, 500, LOST, 'processing', 'pending'])
def test_a_renewal_asked_for_does_not_wait_for_the_order_of_another(bench, click, state):
    order, _key = _left(bench, state)
    _renewed(bench, click(), opened=1)
    assert _read_order(order.id).pending_key


@pytest.mark.parametrize('failures', [0, 9])
@pytest.mark.parametrize('state', ['gone', 403, 'processing', 'pending'])
def test_a_renewal_asked_for_knows_no_bound(bench, click, state, failures):
    for _ in range(renew_mod.KEPT_PER_WEEK):
        _left(bench, state)
    bench.parent().renewal_failures = failures
    db.session.commit()
    _elapse(bench, timedelta(days=1))
    assert _passes(bench, 1, until_renewed=True) is None  # the scheduled one waits
    bench.client.create_order.assert_not_called()
    _renewed(bench, click(), opened=1)


@pytest.mark.parametrize('orders', [1, 3])
def test_a_renewal_asked_for_does_not_wait_for_a_validation(bench, slow, click, orders):
    for _ in range(orders):
        _passes(bench, 1)
        _elapse(bench, timedelta(days=1))
    assert len(slow.tokens) == orders
    _elapse(bench, -timedelta(hours=20))  # the newest is four hours old
    create = bench.client.create_order.side_effect

    def ready(**kwargs):
        done = create(**kwargs)
        bench.ca.orders[done[2].order_url]['status'] = 'ready'
        return done

    bench.client.create_order.side_effect = ready
    _renewed(bench, click(), opened=orders + 1)
    assert slow.proofs() == []


def test_a_renewal_asked_for_finishes_the_order_of_another_first(bench, click):
    _left(bench, 403)
    order, key = _left(bench, 'processing')
    issued = bench.ca.issue(key.public_key(), [bench.name])
    bench.ca.orders[order.order_url].update(status='valid', pem=issued)
    _renewed(bench, click(), opened=0)
    assert bench.row().serial_number == str(leaf_of(issued).serial_number)


def test_a_renewal_asked_for_opens_another_when_the_old_order_is_still_refused(bench, click):
    _left(bench, 'ready')
    _answer(bench, *ANSWERS['unauthorized'], only_first=True)
    _renewed(bench, click(), opened=1)


def test_a_renewal_asked_for_sends_no_second_request_once_the_ca_took_one(bench, click):
    _left(bench, 'ready')
    asked = _answer(bench, TAKEN, 'processing')
    answer = click()
    assert answer.status_code == 422 and 'still working on the certificate request' in answer.get_json()['message']
    assert len(asked) == 1
    bench.client.create_order.assert_not_called()


def test_what_the_ca_refuses_to_a_renewal_asked_for_is_told_as_it_is(bench, click):
    _left(bench, 403)
    refusal = 'Order creation failed: too many certificates already issued for this exact set of identifiers'
    bench.client.create_order.side_effect = lambda **_kw: (False, refusal.split(': ')[1], None)
    answer = click()
    assert (answer.status_code, answer.get_json()['message']) == (422, refusal)


def test_a_key_the_ca_has_just_refused_again_is_not_sent_in_another_order(bench, click):
    _left(bench, 'ready')
    asked = _answer(bench, *ANSWERS['malformed'])
    assert click().status_code == 409
    assert len(asked) == 1
    bench.client.create_order.assert_not_called()


def test_two_renewals_asked_for_at_once_are_still_one(bench, click):
    _left(bench, 403)
    lease = OrderLease.take(bench.parent_id)
    assert click().status_code == 409
    bench.client.create_order.assert_not_called()
    lease.release()
    _renewed(bench, click(), opened=1)


# ---- a DNS provider that holds one value a name -------------------------------------------------------------

class OneValueZone(Zone):
    SINGLE_TXT_VALUE = True

    @staticmethod
    def single_value_key(record_name):
        return record_name

    def create_txt_record(self, domain, record_name, record_value, ttl=300):
        self.values = {record_value}
        return True, 'ok'

    def delete_txt_record(self, domain, record_name, record_value=None):
        self.values.clear()
        return True, 'ok'


@pytest.fixture
def one_value(bench, slow):
    """The renewals prove by DNS-01 at DuckDNS."""
    if bench.parent().challenge_type != 'dns-01':
        pytest.skip('no TXT value')
    bench.provider.provider_type, bench.dns = 'duckdns', OneValueZone()
    db.session.commit()
    return slow


def _slowly_validated(bench, slow, hours, days):
    """Passes for ``days``; the CA validates an order whose value stayed in place for ``hours``."""
    seen = {}
    for number in range(days * PASSES_IN_A_DAY + 1):
        if number:
            _elapse(bench, PASS)
        in_place = slow.proofs()
        seen = {token: seen.get(token, 0) + 1 for token in in_place}
        for order_id, token in zip(bench.extra_orders, slow.tokens):
            order = _read_order(order_id)
            if order is not None and seen.get(token, 0) * PASS >= timedelta(hours=hours):
                bench.ca.orders[order.order_url]['status'] = 'ready'
        if _passes(bench, 1, until_renewed=True) == 0:
            return number * PASS
    return None


@pytest.mark.parametrize('failures', [0, 9])
@pytest.mark.parametrize('hours', [12, 30, 60, 120])
def test_a_ca_slower_than_a_day_validates_the_one_value_in_place(bench, one_value, hours, failures):
    bench.parent().renewal_failures = failures
    db.session.commit()
    renewed = _slowly_validated(bench, one_value, hours, days=9)
    assert renewed is not None and renewed <= timedelta(hours=hours) + timedelta(days=1)
    assert len(one_value.tokens) == 1 and one_value.proofs() == []


@pytest.mark.parametrize('left, passes', [(2, 3), (9, 12), (30, 28)])
def test_the_one_value_of_an_order_is_left_in_place_a_third_of_the_time_left(bench, one_value, left, passes):
    bench.parent().expires_at = utc_now() + timedelta(days=left)
    db.session.commit()
    _passes(bench, passes)
    assert len(one_value.tokens) == 1
    _elapse(bench, PASS)
    _passes(bench, 1)
    assert len(one_value.tokens) == 2 and one_value.proofs() == one_value.tokens[1:]


@pytest.mark.parametrize('case', ['request sent', 'another provider'])
def test_the_long_wait_is_for_a_value_another_order_would_overwrite(bench, one_value, case):
    _passes(bench, 1)
    order = _read_order(bench.extra_orders[0])
    if case == 'request sent':
        order.pending_key = key_pem(ec.generate_private_key(ec.SECP256R1()))
        bench.ca.orders[order.order_url]['status'] = 403
    else:
        other = DnsProvider(name=bench.name, provider_type='gandi', credentials='{}')
        db.session.add(other)
        db.session.flush()
        bench.parent().dns_provider_id = other.id
    db.session.commit()
    _elapse(bench, timedelta(days=1))
    _passes(bench, 1)
    opened = len(one_value.tokens)
    bench.parent().dns_provider_id = bench.provider.id
    db.session.commit()
    DnsProvider.query.filter_by(name=bench.name).delete()
    db.session.commit()
    assert opened == 2


def test_a_renewal_asked_for_takes_the_one_value_at_once(bench, one_value, click):
    _passes(bench, 1)
    click()
    assert len(one_value.tokens) == 2 and one_value.proofs() == one_value.tokens[1:]

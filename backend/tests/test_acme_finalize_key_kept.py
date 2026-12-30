"""The key of a certificate the CA may have issued is never lost: a finalize request that fails
keeps its key, except on a certain refusal of the request (RFC 8555 §7.4) with the order still ready."""
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import db
from models.acme_models import AcmeClientOrder
from services import acme_renewal_service as renew_mod
from services.acme import order_housekeeping as housekeeping
from services.acme.order_lease import OrderLease
from tests.acme_fake_ca import key_pem, problem
from tests.test_acme_client_order_lifecycle import _aged
from tests.test_acme_renewal_in_place import Bench, _pub, _restore_config, _set_config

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

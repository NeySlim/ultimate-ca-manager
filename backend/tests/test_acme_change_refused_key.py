"""A CSR the CA refused: written on the order by every path, never sent again by itself, and the same
order finalized with another key the operator chooses, without answering its challenges again."""
import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from api.v2.acme_client import orders as orders_module
from models import Certificate, db
from models.acme_models import AcmeClientOrder
from models.audit_log import AuditLog
from models.email_notification import NotificationLog
from services import acme_renewal_service as renew_mod
from services.acme import order_key
from services.acme.order_lease import OrderLease
from tests.acme_fake_ca import key_pem, problem
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)
from tests.test_acme_client_order_lifecycle import _compromised_twin, _csr
from tests.test_renewal_old_orders_never_delay import _elapse
from tests.test_acme_renewal_in_place import Bench, _restore_config, _set_config, _stored_key
from tests.test_ca_expiry_alerts import mails  # noqa: F401 (fixture)
from tests.test_email_refused_recipients import relay  # noqa: F401 (fixture)
from tests.test_expiry_alert_thresholds import expiry_config  # noqa: F401 (fixture)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')

DETAIL = "The CSR's public key uses an unsupported key size or curve"
BAD_CSR = 'urn:ietf:params:acme:error:badCSR'
ORDERS = '/api/v2/acme/client/orders'


@pytest.fixture
def bench(app):
    with app.app_context():
        email = _set_config('acme.client.email', 'refused@example.com')
        b = Bench(f'refused-{uuid.uuid4().hex[:8]}.example.com')
        b.sent = []
        b.ca.on_finalize_request = lambda _url, csr: _only_p384(b, csr)
        yield b
        b.cleanup()
        _restore_config('acme.client.email', email)


def _only_p384(bench, csr):
    """The CA certifies P-384 keys alone, as ZeroSSL refuses the types it does not take."""
    key = csr.public_key()
    bench.sent.append(key)
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP384R1):
        return problem(400, 'badCSR', DETAIL)


def _read(order_id):
    db.session.rollback()
    db.session.expire_all()
    return db.session.get(AcmeClientOrder, order_id)


@pytest.fixture
def client(bench, auth_client):
    with patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client), \
            patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge'):
        yield auth_client


def _finalize(client, order_id, **body):
    return client.post(f'{ORDERS}/{order_id}/finalize', **({'json': body} if body else {}))


def _refused(client, bench, **fields):
    order_id = bench.child(renewal_enabled=True, **fields).id
    assert _finalize(client, order_id).status_code == 400
    return order_id


def _assert_told(order, key_type='EC-P256', kind='badCSR'):
    problem_told = dict(order.finalize_problem)
    assert problem_told.pop('at').endswith('Z')
    assert problem_told == {'type': f'urn:ietf:params:acme:error:{kind}', 'detail': DETAIL, 'status': 400, 'csr_refused': True,
                            'key_type': key_type}
    assert DETAIL in order.error_message and f'{kind}, ECDSA P-256 key' in order.error_message


# ---- the refusal, on every path ----------------------------------------------------------

def test_the_button_writes_the_refusal_on_the_order_and_answers_it(client, bench):
    order_id = _refused(client, bench)
    order = _read(order_id)
    _assert_told(order)
    assert order.status == 'ready' and order.pending_key is None and order.can_change_key


def test_the_automatic_finalization_writes_it_and_leaves_the_order_ready(bench, monkeypatch):
    monkeypatch.setattr(orders_module, '_dns_propagation_timeout', lambda: 0)
    monkeypatch.setattr(orders_module.time, 'sleep', lambda _s: None)
    bench.client.find_invalid_authorization = lambda _order: None
    order = bench.child(status='processing', renewal_enabled=True)
    bench.ca.orders[order.order_url]['status'] = 'ready'
    order_id = order.id
    with patch('services.acme.acme_client_service.AcmeClientService.cleanup_dns_challenge'):
        orders_module._auto_poll_and_finalize(bench.client, order)
        assert _read(order_id).status == 'ready'
        orders_module._auto_poll_and_finalize(bench.client, _read(order_id), submitted=True)
    _assert_told(_read(order_id))
    assert _read(order_id).status == 'ready' and len(bench.sent) == 1


def test_another_refusal_is_written_too_and_keeps_the_key(client, bench):
    bench.ca.on_finalize_request = lambda *_a: problem(429, 'rateLimited', 'Too many certificates')
    order = _read(_refused(client, bench))
    assert order.finalize_problem['type'].endswith(':rateLimited') and not order.csr_refused
    assert order.error_message == 'Finalization failed: Too many certificates (rateLimited, ECDSA P-256 key)'
    assert order.pending_key and not order.can_change_key


@pytest.mark.parametrize('kind', ['badCSR', 'malformed', 'badPublicKey'])
@pytest.mark.parametrize('renewed', [False, True])
def test_an_order_the_ca_made_invalid_for_its_csr_says_why(bench, renewed, kind):
    """The CA takes the request, then refuses the CSR through the order's error (RFC 8555 §7.1.3)."""
    real_post = bench.client._post

    def taken_then_invalid(url, payload, use_jwk=False):
        answer = real_post(url, payload)
        if url in bench.ca.orders and bench.ca.orders[url]['status'] == 'invalid':
            body = {'status': 'invalid', 'identifiers': [], 'error': {'type': f'urn:ietf:params:acme:error:{kind}', 'detail': DETAIL}}
            answer.json = lambda: body
        return answer

    def take(order_url, csr):
        bench.sent.append(csr.public_key())
        bench.ca.finalize_status = 'processing'
        bench.ca.on_finalize = lambda url: None
        return None

    bench.client._post = taken_then_invalid
    bench.ca.on_finalize_request = take

    def then_invalid(*_a):
        for held in bench.ca.orders.values():
            held['status'] = 'invalid' if held['status'] == 'processing' else held['status']

    with patch('services.acme.acme_client_service.time.sleep', side_effect=then_invalid):
        if renewed:
            with pytest.raises(renew_mod.RenewalBlocked):
                _renew_without_patching_sleep(bench)
        else:
            order = bench.child()
            ok, message, _cert = bench.client.finalize_order(order, lease=OrderLease.take(order.id))
            assert not ok and DETAIL in message and 'request a new certificate' in message
    if renewed:
        assert _read(bench.extra_orders[-1]) is None  # an invalid order holds no certificate to come
        assert _read(bench.parent_id).can_change_key
    else:
        done = _read(bench.extra_orders[-1])
        assert done.status == 'invalid' and done.finalize_problem['type'].endswith(f':{kind}') and not done.can_change_key


def _renew_without_patching_sleep(bench):
    from unittest.mock import MagicMock
    dns = MagicMock()
    dns.create_txt_record.return_value = dns.delete_txt_record.return_value = (True, 'ok')
    with patch('services.acme.dns_providers.create_provider', return_value=dns), \
            patch('services.acme.acme_client_service.AcmeClientService.for_order', return_value=bench.client), \
            patch.object(renew_mod, 'wait_for_challenges', return_value={'ok': True, 'missing': [], 'waited': 0}):
        return renew_mod.renew_certificate(bench.parent())


# ---- another key for the same order --------------------------------------------------------

def test_the_same_order_is_finalized_with_another_key_type(client, bench):
    order_id = _refused(client, bench)
    url = _read(order_id).order_url
    answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 200, answer.get_json()
    done = _read(order_id)
    bench.extra_certs.append(done.certificate_id)
    assert (done.status, done.order_url, done.key_type) == ('issued', url, 'EC-P384')
    assert done.finalize_problem is None and done.error_message is None and done.pending_key is None
    assert isinstance(_stored_key(db.session.get(Certificate, done.certificate_id)).curve, ec.SECP384R1)
    entry = AuditLog.query.filter_by(action='acme_order_update', resource_id=str(order_id)).one()
    assert 'EC-P384' in entry.details and entry.username != 'system'


def test_the_answer_of_zerossl_lets_another_type_finish_the_order(client, bench):
    """#534: the CA says malformed, not badCSR, and names the key in its detail alone."""
    only_p384 = bench.ca.on_finalize_request
    bench.ca.on_finalize_request = lambda url, csr: only_p384(url, csr) and problem(400, 'malformed', DETAIL)
    order_id = _refused(client, bench)
    _assert_told(_read(order_id), kind='malformed')
    answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 200, answer.get_json()
    bench.extra_certs.append(_read(order_id).certificate_id)
    assert _read(order_id).status == 'issued'


@pytest.mark.parametrize('label, name', [
    ('RSA-2048', 'RSA 2048'), ('EC-P384', 'ECDSA P-384'), ('EC-BP384', 'Brainpool P384r1'), ('ML-DSA-65', 'ML-DSA-65')])
def test_the_message_names_the_key_as_the_list_of_types_does(label, name):
    from services.acme.acme_client_service import _told_problem
    assert _told_problem({'detail': 'no', 'type': BAD_CSR, 'key_type': label}) == f'no (badCSR, {name} key)'


def test_finalize_alone_does_not_ask_the_ca_again(client, bench):
    order_id = _refused(client, bench)
    before = len(bench.ca.posts)
    answer = _finalize(client, order_id)
    assert answer.status_code == 400 and 'another key type' in answer.get_json()['message']
    assert len(bench.ca.posts) == before and len(bench.sent) == 1


@pytest.mark.parametrize('body, status, word', [
    ({'key_type': 'DSA-1024'}, 400, 'Invalid key type'),
    ({'key_type': None}, 400, 'key_type'),
    ({'csr_pem': 'x'}, 400, 'key_type'),
    ({'key_type': 'EC-P384', 'csr_pem': 'x'}, 400, 'not both'),
])
def test_a_key_choice_is_checked_as_at_creation(client, bench, body, status, word):
    order_id = _refused(client, bench)
    answer = _finalize(client, order_id, **body)
    assert answer.status_code == status and word in answer.get_json()['message']
    assert len(bench.sent) == 1 and _read(order_id).key_type == 'EC-P256' and _read(order_id).csr_refused


def test_fips_mode_refuses_the_key_types_it_refuses_at_creation(client, bench, monkeypatch):
    import fips_mode
    order_id = _refused(client, bench)
    monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
    answer = _finalize(client, order_id, key_type='EC-BP256')
    assert answer.status_code == 400 and 'FIPS' in answer.get_json()['message']


@pytest.mark.parametrize('state', ['never sent', 'key held', 'rate limited'])
def test_the_key_does_not_change_outside_a_refusal_of_the_csr(client, bench, state):
    order = bench.child(renewal_enabled=True)
    order_id = order.id
    if state == 'key held':
        order.pending_key = key_pem(ec.generate_private_key(ec.SECP256R1()))
        db.session.commit()
    if state == 'rate limited':
        bench.ca.on_finalize_request = lambda *_a: problem(429, 'rateLimited')
        _finalize(client, order_id)
    held = _read(order_id).pending_key
    answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 409 and answer.get_json()['message'] == (
        order_key.NOT_REFUSED if state == 'never sent' else order_key.MAY_BE_CERTIFIED)
    assert _read(order_id).key_type == 'EC-P256' and _read(order_id).pending_key == held


def test_a_reader_reads_the_csr_and_cannot_change_the_key(client, bench, scoped, viewer_client):  # noqa: F811
    order_id = _refused(client, bench)
    reader = scoped.client(scoped=(), permissions=('read:acme',))
    assert reader.get(f'{ORDERS}/{order_id}').get_json()['data']['csr']['pem']
    assert _finalize(reader, order_id, key_type='EC-P384').status_code == 403
    assert reader.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}).status_code == 403
    assert viewer_client.get(f'{ORDERS}/{order_id}').status_code == 403  # no read:acme


def test_a_second_node_cannot_change_the_key_during_a_finalization(client, bench):
    order_id = _refused(client, bench)
    OrderLease.take(order_id)  # the other node
    assert _finalize(client, order_id, key_type='EC-P384').status_code == 409
    assert _read(order_id).csr_refused and len(bench.sent) == 1


def test_a_choice_the_other_node_already_made_is_not_made_again(client, bench):
    """Both operators saw the refusal: the second finds the key of the first, sent and maybe certified."""
    order_id = _refused(client, bench)
    real = OrderLease.take

    def after_the_other_node(oid):
        db.session.execute(db.text(
            f'UPDATE {AcmeClientOrder.__tablename__} SET finalize_problem = NULL, key_type = :k, pending_key = :p '
            'WHERE id = :i'), {'k': 'RSA-2048', 'p': 'held', 'i': oid})
        db.session.commit()
        return real(oid)

    with patch.object(orders_module.OrderLease, 'take', side_effect=after_the_other_node):
        answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 409 and answer.get_json()['message'] == order_key.MAY_BE_CERTIFIED
    assert _read(order_id).key_type == 'RSA-2048' and _read(order_id)._pending_key == 'held'


def test_a_refused_reused_key_is_replaced_by_a_generated_one(client, bench):
    order_id = _refused(client, bench, key_source='reuse', source_certificate_id=bench.cert_id)
    assert _finalize(client, order_id, key_type='EC-P384').status_code == 200
    done = _read(order_id)
    bench.extra_certs.append(done.certificate_id)
    assert (done.key_source, done.source_certificate_id) == ('generate', None)


# ---- an order placed with a CSR ------------------------------------------------------------

def test_an_order_with_a_csr_takes_another_csr(client, bench):
    order_id = _refused(client, bench, key_source='csr', csr_pem=_csr(bench.key, bench.name))
    _assert_told(_read(order_id))
    assert _finalize(client, order_id, key_type='EC-P384').get_json()['message'] == order_key.WANTS_CSR
    key = ec.generate_private_key(ec.SECP384R1())
    other_name = _finalize(client, order_id, csr_pem=_csr(key, 'other.example.com'))
    assert other_name.status_code == 400 and "don't match" in other_name.get_json()['message']
    answer = _finalize(client, order_id, csr_pem=_csr(key, bench.name))
    assert answer.status_code == 200, answer.get_json()
    bench.extra_certs.append(_read(order_id).certificate_id)
    assert _read(order_id).status == 'issued'


def test_a_csr_of_a_compromised_key_is_refused_as_at_creation(client, bench):
    order_id = _refused(client, bench, key_source='csr', csr_pem=_csr(ec.generate_private_key(ec.SECP256R1()),
                                                                     bench.name))
    _compromised_twin(bench)
    answer = _finalize(client, order_id, csr_pem=_csr(bench.key, bench.name))
    assert answer.status_code == 409 and len(bench.sent) == 1


# ---- renewals ------------------------------------------------------------------------------

def _refused_renewal(bench):
    with pytest.raises(renew_mod.RenewalBlocked) as blocked:
        bench.renew()
    renew_mod.record_renewal_failure(bench.parent(), blocked.value)
    return bench.extra_orders[-1]


def test_a_refused_renewal_is_told_on_both_orders_and_not_tried_again(bench):
    child_id = _refused_renewal(bench)
    parent, child = _read(bench.parent_id), _read(child_id)
    _assert_told(parent)
    _assert_told(child)
    assert parent.can_change_key and not child.can_change_key and child.status == 'ready'
    # The CSR shown is the one refused, not that of the certificate in place
    assert parent.csr_for_api() == child.csr_for_api() and parent.csr_for_api()['key_type'] == 'EC-P256'
    bench.client.create_order.reset_mock()
    before = len(bench.ca.posts)
    for _pass in range(3):
        with pytest.raises(renew_mod.RenewalBlocked, match='another key type'):
            bench.renew()
    assert len(bench.ca.posts) == before and len(bench.sent) == 1
    bench.client.create_order.assert_not_called()


def test_the_scheduler_stops_at_a_refused_csr(bench):
    with patch.object(renew_mod, '_order_is_due', side_effect=lambda o, *_a: o.id == bench.parent_id):
        for _pass in range(3):
            bench.renew(call=renew_mod.scheduled_acme_renewal)
    parent = _read(bench.parent_id)
    assert len(bench.sent) == 1 and parent.renewal_failures == 3
    _assert_told(parent)


def test_a_renewal_takes_another_key_type_on_the_order_already_validated(client, bench):
    child_id = _refused_renewal(bench)
    url = _read(child_id).order_url
    bench.client.create_order.reset_mock()
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}))
    assert answer.status_code == 200, answer.get_json()
    bench.client.create_order.assert_not_called()  # no challenge answered again
    parent = _read(bench.parent_id)
    assert (parent.order_url, parent.key_type, parent.renewal_failures) == (url, 'EC-P384', 0)
    assert parent.finalize_problem is None and parent.error_message is None and _read(child_id) is None
    assert isinstance(_stored_key(bench.row()).curve, ec.SECP384R1)
    assert 'BEGIN CERTIFICATE REQUEST' in parent.sent_csr
    # The renewals that follow keep the type chosen
    bench.renew()
    assert isinstance(_stored_key(bench.row()).curve, ec.SECP384R1)


def test_a_new_order_takes_the_type_chosen_when_the_refused_one_expired(client, bench):
    child_id = _refused_renewal(bench)
    bench.ca.orders[_read(child_id).order_url]['status'] = 'gone'
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}))
    assert answer.status_code == 200, answer.get_json()
    assert _read(child_id) is None and isinstance(_stored_key(bench.row()).curve, ec.SECP384R1)


def test_a_renewal_that_reused_its_key_generates_the_one_chosen(client, bench):
    parent = bench.parent()
    parent.key_source = 'reuse'
    db.session.commit()
    _refused_renewal(bench)
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}))
    assert answer.status_code == 200, answer.get_json()
    assert _read(bench.parent_id).key_source == 'generate'


def test_the_schedule_resumes_with_the_type_chosen_when_the_ca_was_down(client, bench):
    """The choice is a fresh start: an order slowed to once a day is not left so, and keeps the type."""
    _refused_renewal(bench)
    parent = _read(bench.parent_id)
    parent.renewal_failures = 9
    db.session.commit()
    bench.ca.on_finalize_request = lambda *_a: problem(503, 'serverInternal', 'down')
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}))
    assert answer.status_code == 422, answer.get_json()
    parent = _read(bench.parent_id)
    assert (parent.renewal_failures, parent.key_type, parent.csr_refused) == (1, 'EC-P384', False)
    bench.ca.on_finalize_request = lambda _url, csr: _only_p384(bench, csr)
    bench.renew()
    assert _read(bench.parent_id).status == 'issued' and isinstance(_stored_key(bench.row()).curve, ec.SECP384R1)


def test_a_renewal_does_not_change_its_key_outside_a_refusal(client, bench):
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}))
    assert answer.status_code == 409 and answer.get_json()['message'] == order_key.NOT_REFUSED
    parent = _read(bench.parent_id)
    assert parent.key_type == 'EC-P256' and parent.renewal_failures == 0 and not bench.sent


def test_a_parent_restored_without_the_refusal_learns_it_in_one_attempt(bench):
    """A merge brought back a parent that knows nothing of it, beside its refused renewal order."""
    child_id = _refused_renewal(bench)
    _read(bench.parent_id).finalize_problem = None
    db.session.commit()
    for _pass in range(2):
        with pytest.raises(renew_mod.RenewalBlocked):
            bench.renew()
    assert len(bench.sent) == 2 and _read(bench.parent_id).can_change_key and _read(child_id).csr_refused


@pytest.mark.parametrize('key_here', [False, True])
def test_a_renewal_placed_with_a_csr_takes_another_csr(client, bench, key_here):
    parent = bench.parent()
    parent.key_source, parent.key_type, parent.csr_pem = 'csr', None, _csr(bench.key, bench.name)
    db.session.commit()
    _refused_renewal(bench)
    renew = lambda pem: bench.renew(  # noqa: E731
        call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'csr_pem': pem}))
    foreign = renew(_csr(ec.generate_private_key(ec.SECP384R1()), 'other.example.com'))
    assert foreign.status_code == 400 and _read(bench.parent_id).renewal_failures == 1
    other_key = _csr(ec.generate_private_key(ec.SECP384R1()), bench.name)
    if key_here:  # the certificate would lose its key: refused, and the choice stays open
        answer = renew(other_key)
        assert answer.status_code == 409 and 'another key' in answer.get_json()['message']
        assert _read(bench.parent_id).can_change_key and _read(bench.parent_id).csr_pem != other_key
        return
    bench.row().prv = None
    db.session.commit()
    answer = renew(other_key)
    assert answer.status_code == 200, answer.get_json()
    assert _read(bench.parent_id).finalize_problem is None


def test_an_order_refused_and_expired_at_the_ca_is_removed_after_a_week(client, bench):
    from datetime import timedelta
    from services.acme import order_housekeeping
    from utils.datetime_utils import utc_now
    refused, validated = _refused(client, bench), bench.child().id
    parent = _read(bench.parent_id)
    parent.status, parent.finalize_problem = 'ready', {'csr_refused': True}
    for order in (parent, *(db.session.get(AcmeClientOrder, i) for i in (refused, validated))):
        order.created_at, order.expires_at = utc_now() - timedelta(days=8), utc_now() - timedelta(days=1)
    db.session.commit()
    order_housekeeping.purge_stale_pending_orders()
    assert _read(refused) is None and _read(validated) is not None and _read(bench.parent_id) is not None


# ---- a refusal whose cause may not be the key ------------------------------------------------

def _says(bench, kind, times=1):
    """The CA refuses the next requests with *kind*, *times* times, then certifies what it is sent."""
    left = [times]

    def answer(_url, csr):
        bench.sent.append(csr.public_key())
        if left[0] > 0:
            left[0] -= 1
            return problem(400, kind, DETAIL)

    bench.ca.on_finalize_request = answer


def _same(a, b):
    spki = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return a.public_bytes(*spki) == b.public_bytes(*spki)


def _refused_ago(order_id, **ago):
    from datetime import timedelta
    from utils.datetime_utils import utc_isoformat, utc_now
    order = _read(order_id)
    order.finalize_problem = {**order.finalize_problem, 'at': utc_isoformat(utc_now() - timedelta(**ago))}
    db.session.commit()


UNSURE = pytest.mark.parametrize('kind', ['malformed', 'badPublicKey'])


@UNSURE
def test_the_same_request_is_sent_again_when_asked(client, bench, kind):
    _says(bench, kind)
    order_id = _refused(client, bench)
    order = _read(order_id)
    assert order.csr_refused and order.can_change_key and order.can_send_again and order.pending_key
    answer = _finalize(client, order_id)
    assert answer.status_code == 200, answer.get_json()
    bench.extra_certs.append(_read(order_id).certificate_id)
    assert len(bench.sent) == 2 and _same(*bench.sent)


@UNSURE
def test_another_key_replaces_the_one_refused_at_once(client, bench, kind):
    _says(bench, kind)
    order_id = _refused(client, bench)
    answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 200, answer.get_json()
    bench.extra_certs.append(_read(order_id).certificate_id)
    assert isinstance(bench.sent[1].curve, ec.SECP384R1)


def test_a_badcsr_offers_no_same_request(client, bench):
    order = _read(_refused(client, bench))
    assert order.can_change_key and not order.can_send_again and order.pending_key is None


@UNSURE
def test_the_automatic_path_sends_it_again_once_a_day_at_most(client, bench, kind):
    _says(bench, kind)
    order_id = _refused(client, bench)
    for hours, sent in ((23, 1), (25, 2)):
        _refused_ago(order_id, hours=hours)
        ok, _message, cert_id = bench.client.finalize_order(_read(order_id), lease=OrderLease.take(order_id))
        OrderLease(order_id, _read(order_id).renewal_claimed_at).release()
        assert len(bench.sent) == sent and ok is (sent == 2)
    bench.extra_certs.append(cert_id)


@UNSURE
def test_a_renewal_refused_in_passing_goes_on_the_next_day_with_the_same_key(bench, kind):
    _says(bench, kind)
    run = lambda: bench.renew(call=renew_mod.scheduled_acme_renewal)  # noqa: E731
    with patch.object(renew_mod, '_order_is_due', side_effect=lambda o, *_a: o.id == bench.parent_id):
        for _pass in range(3):
            run()
        parent = _read(bench.parent_id)
        # Nothing was tried in between: nothing more has failed
        assert len(bench.sent) == 1 and parent.renewal_failures == 1 and parent.can_change_key and parent.can_send_again
        for order_id in (bench.parent_id, bench.extra_orders[-1]):
            _refused_ago(order_id, hours=25)
        run()
    parent = _read(bench.parent_id)
    assert len(bench.sent) == 2 and _same(*bench.sent)
    assert parent.finalize_problem is None and parent.renewal_failures == 0
    assert bench.row().serial_number != bench.old_serial


def test_the_user_renews_with_the_same_request_without_waiting(client, bench):
    _says(bench, 'malformed')
    _refused_renewal(bench)
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew'))
    assert answer.status_code == 200, answer.get_json()
    assert len(bench.sent) == 2 and _same(*bench.sent)


def test_a_renewal_that_reuses_its_key_keeps_it_through_a_passing_refusal(client, bench):
    parent = bench.parent()
    parent.key_source = 'reuse'
    db.session.commit()
    _says(bench, 'malformed')
    _refused_renewal(bench)
    assert bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew')).status_code == 200
    assert _same(bench.sent[1], bench.key.public_key()) and _read(bench.parent_id).key_source == 'reuse'


def test_a_renewal_refused_for_an_unsure_reason_takes_another_key(client, bench):
    _says(bench, 'malformed')
    child_id = _refused_renewal(bench)
    assert _read(child_id).pending_key
    answer = bench.renew(call=lambda: client.post(f'{ORDERS}/{bench.parent_id}/renew', json={'key_type': 'EC-P384'}))
    assert answer.status_code == 200, answer.get_json()
    assert isinstance(_stored_key(bench.row()).curve, ec.SECP384R1)


def test_a_same_request_whose_answer_is_lost_holds_its_key_again(client, bench):
    _says(bench, 'malformed')
    order_id = _refused(client, bench)
    bench.ca.on_finalize_request = lambda *_a: problem(503, 'serverInternal', 'down')
    assert _finalize(client, order_id).status_code == 400
    order = _read(order_id)
    assert order.holds_sent_key and not order.can_change_key and not order.can_send_again


def test_an_order_refused_for_an_unsure_reason_is_removed_after_a_week_too(client, bench):
    from services.acme import order_housekeeping
    _says(bench, 'malformed', times=9)
    refused, held = _refused(client, bench), _refused(client, bench)
    _read(held).finalize_problem = {'type': None, 'detail': 'outage', 'csr_refused': False}
    for order_id in (refused, held):
        order = db.session.get(AcmeClientOrder, order_id)
        order.created_at, order.expires_at = utc_now() - timedelta(days=8), utc_now() - timedelta(days=1)
    db.session.commit()
    order_housekeeping.purge_stale_pending_orders()
    assert _read(refused) is None and _read(held).pending_key


# ---- the key that was sent, whoever sent it --------------------------------------------------

def test_a_key_sent_since_the_refusal_is_neither_refused_nor_replaced(client, bench):
    """A node of an earlier release, or a merged archive, put another key beside the recorded refusal."""
    order_id = _refused(client, bench)
    held = ec.generate_private_key(ec.SECP256R1())
    _read(order_id).pending_key = key_pem(held)
    db.session.commit()
    answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 409 and answer.get_json()['message'] == order_key.MAY_BE_CERTIFIED
    shown = client.get(f'{ORDERS}/{order_id}').get_json()['data']
    assert (shown['key_type'], shown['can_change_key'], shown['holds_sent_key']) == ('EC-P256', False, True)
    assert shown['finalize_problem']['csr_refused'] is False
    bench.ca.on_finalize_request = lambda _url, csr: bench.sent.append(csr.public_key())
    assert _finalize(client, order_id).status_code == 200  # goes on with the key it holds
    bench.extra_certs.append(_read(order_id).certificate_id)
    assert _same(bench.sent[-1], held.public_key())


def test_an_order_over_at_the_ca_says_so_when_asked_for_another_key(client, bench):
    order_id = _refused(client, bench)
    _read(order_id).status = 'invalid'
    db.session.commit()
    answer = _finalize(client, order_id, key_type='EC-P384')
    assert answer.status_code == 409 and answer.get_json()['message'] == order_key.ORDER_OVER


@pytest.mark.parametrize('refused', [False, True])
def test_deleting_an_order_that_holds_a_sent_key_is_told_in_the_audit(client, bench, refused):
    _says(bench, 'malformed' if refused else 'rateLimited')
    order_id = _refused(client, bench)
    assert client.get(f'{ORDERS}/{order_id}').get_json()['data']['holds_sent_key'] is not refused
    assert client.delete(f'{ORDERS}/{order_id}').status_code == 200
    entry = AuditLog.query.filter_by(action='acme_order_cancel', resource_id=str(order_id)).one()
    assert ('key sent to the CA' in entry.details) is not refused


# ---- the CSR in the detail ------------------------------------------------------------------

def test_the_detail_shows_the_csr_sent_and_the_lists_do_not(client, bench):
    order_id = _refused(client, bench)
    detail = client.get(f'{ORDERS}/{order_id}')
    csr = detail.get_json()['data']['csr']
    assert csr['key_type'] == 'EC-P256' and csr['pem'].startswith('-----BEGIN CERTIFICATE REQUEST-----')
    from cryptography import x509
    spki = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert (x509.load_pem_x509_csr(csr['pem'].encode()).public_key().public_bytes(*spki)
            == bench.sent[0].public_bytes(*spki))
    assert 'PRIVATE KEY' not in detail.get_data(as_text=True)
    listed = client.get(ORDERS).get_data(as_text=True)
    assert 'CERTIFICATE REQUEST' not in listed and json.loads(listed)['data']


def test_an_order_from_before_has_no_csr_to_show(client, bench):
    before = client.get(f'{ORDERS}/{bench.parent_id}').get_json()['data']
    assert before['csr'] is None and before['finalize_problem'] is None and before['can_change_key'] is False


def test_an_order_with_a_csr_shows_it_before_it_is_sent(client, bench):
    pem = _csr(bench.key, bench.name)
    own = bench.child(key_source='csr', csr_pem=pem).id
    assert client.get(f'{ORDERS}/{own}').get_json()['data']['csr'] == {'pem': pem, 'key_type': 'EC-P256'}


def test_a_local_order_shows_its_clients_csr_in_the_detail_only(app, auth_client, bench):
    from models.acme_models import AcmeOrder
    from tests.seeded_rows import ensure_acme_account
    ensure_acme_account('acct-csr-view')
    pem = _csr(bench.key, bench.name)
    order = AcmeOrder(account_id='acct-csr-view', csr=pem, status='valid',
                      identifiers=json.dumps([{'type': 'dns', 'value': bench.name}]))
    db.session.add(order)
    db.session.commit()
    try:
        detail = auth_client.get(f'/api/v2/acme/orders/{order.id}').get_json()['data']
        assert detail['csr'] == {'pem': pem, 'key_type': 'EC-P256'}
        listed = auth_client.get(f'/api/v2/acme/orders?domain={bench.name}')
        assert listed.get_json()['data']['meta']['total'] == 1 and b'CERTIFICATE REQUEST' not in listed.data
    finally:
        db.session.delete(order)
        db.session.commit()


def test_an_unreadable_csr_is_shown_without_its_key(bench):
    from utils.acme_csr import csr_view
    assert csr_view('-----BEGIN CERTIFICATE REQUEST-----\nAAAA\n-----END CERTIFICATE REQUEST-----\n')['key_type'] is None
    assert csr_view(None) is None


def test_a_key_chosen_and_never_sent_leaves_nothing_to_wait_for(client, bench):
    """The request refused before is no longer the order's: gone at the CA, the order has no certificate to come."""
    order_id = _refused(client, bench)
    bench.ca.orders[_read(order_id).order_url]['status'] = 'gone'
    assert _finalize(client, order_id, key_type='EC-P384').status_code == 400
    order = _read(order_id)
    assert (order.status, order.csr_for_api()) == ('invalid', None) and len(bench.sent) == 1


# ---- the refusal is told once by e-mail, at the first failure -----------------------------------------

@pytest.fixture
def announced(bench, monkeypatch):
    """The renewal events, one per failure."""
    seen = []
    monkeypatch.setattr(renew_mod, 'emit_acme_renewal_failed', lambda order, *_a: seen.append(order['id']))
    monkeypatch.setattr(renew_mod, '_order_is_due', lambda order, *_a: order.id == bench.parent_id)
    NotificationLog.query.filter_by(resource_type='acme_order').delete()
    db.session.commit()
    return seen


def _later(bench, span):
    _elapse(bench, span)
    for told in NotificationLog.query.filter_by(resource_type='acme_order'):
        told.sent_at -= span
    db.session.commit()


def _daily_passes(bench, count):
    for number in range(count):
        if number:
            _later(bench, timedelta(days=1, minutes=5))
        bench.renew(call=renew_mod.scheduled_acme_renewal)


@pytest.mark.parametrize('kind', ['badCSR', 'malformed', 'badPublicKey'])
def test_the_first_refusal_is_mailed_and_the_next_ones_are_not(bench, announced, relay, mails, expiry_config, kind):  # noqa: F811
    _says(bench, kind, times=99)
    _daily_passes(bench, 1)
    assert len(mails) == 1 and 'unsupported key size or curve' in mails[0][2]
    assert bench.name in mails[0][2]
    _later(bench, timedelta(days=1, minutes=5))
    _daily_passes(bench, 7)  # past the failures that slow a renewal, told by a mail of their own otherwise
    assert len(mails) == 1 and announced == [bench.parent_id] * 8


def test_a_refusal_the_mail_server_did_not_take_is_mailed_at_the_next_one(bench, announced, relay, mails, expiry_config):  # noqa: F811
    relay.refusing = {'ops@example.com'}
    _daily_passes(bench, 1)
    assert not [m for m in mails if m[0]]
    relay.refusing = set()
    _later(bench, timedelta(days=1, minutes=5))
    _daily_passes(bench, 2)
    assert len([m for m in mails if m[0]]) == 1


def test_a_refusal_after_a_renewal_that_succeeded_is_mailed_again(bench, announced, relay, mails, expiry_config):  # noqa: F811
    _says(bench, 'malformed')
    _daily_passes(bench, 1)
    _later(bench, timedelta(days=2))
    _daily_passes(bench, 1)
    assert bench.row().serial_number != bench.old_serial and len(mails) == 1
    _later(bench, timedelta(days=60))
    _says(bench, 'malformed')
    _daily_passes(bench, 1)
    assert len(mails) == 2


def test_another_failure_is_not_mailed_at_once(bench, announced, relay, mails, expiry_config):  # noqa: F811
    _says(bench, 'unauthorized', times=99)
    _daily_passes(bench, 1)
    assert announced and not mails


def test_the_record_of_the_mail_stays_until_the_certificate_is_renewed(bench, announced, relay, mails, expiry_config):  # noqa: F811
    from services.delivery_retention import purge_delivery_history
    _daily_passes(bench, 1)
    told = NotificationLog.query.filter_by(resource_type='acme_order', resource_id=str(bench.parent_id))
    told.update({'sent_at': utc_now() - timedelta(days=400)})
    bench.parent().created_at = utc_now() - timedelta(days=500)
    db.session.commit()
    purge_delivery_history()
    assert told.count() == 1
    bench.parent().last_renewal_at = utc_now()
    db.session.commit()
    purge_delivery_history()
    assert told.count() == 0

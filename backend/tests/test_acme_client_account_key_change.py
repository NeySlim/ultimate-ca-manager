"""The key of an ACME account UCM holds at a CA is replaced (RFC 8555 §7.3.5), against a CA that verifies
every signature. Whatever is cut, and whenever, the account still works at its next use."""
import json
import logging
import uuid
from datetime import timedelta

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from models import AcmeClientAccount, AcmeClientOrder, AuditLog, db
from services.acme import account_key_change
from services.acme.acme_client_service import AcmeClientService
from tests.acme_jose_support import ERROR, AccountKey, Answer, StrictCa
from tests.seeded_rows import acme_client_state_kept
from tests.test_acme_mldsa_client import master_key  # noqa: F401  (fixture)
from tests.test_acme_mldsa_server import fips  # noqa: F401  (fixture)
from utils import key_algorithms
from utils.datetime_utils import utc_now

ACCOUNTS = '/api/v2/acme/client/accounts'
KEY_CHANGE = f'{StrictCa.BASE}/keyChange'
needs_mldsa = pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')


@pytest.fixture(autouse=True)
def _rows_leave(app):
    with acme_client_state_kept(app, StrictCa.BASE):
        yield


def test_the_rows_of_these_tests_leave_even_when_one_fails(app):
    """A setting left behind sent the proxy of the next file to the CA made up here."""
    from models import SystemConfig
    from models.generated_key import GeneratedKeyRecord, remember_generated_key

    def state():
        with app.app_context():
            return ({(a.id, a.is_default) for a in AcmeClientAccount.query}, GeneratedKeyRecord.query.count(),
                    {(c.key, c.value) for c in SystemConfig.query.filter(SystemConfig.key.like('acme%'))})

    def fill(name):
        with app.app_context():
            AcmeClientAccount.query.update({'is_default': False})
            db.session.add(AcmeClientAccount(directory_url=f'{StrictCa.BASE}/{name}', label=name,
                                             email='ops@example.com', is_default=True))
            row = SystemConfig.query.filter_by(key='acme.proxy.upstream_url').first()
            if row is None:
                row = SystemConfig(key='acme.proxy.upstream_url')
                db.session.add(row)
            row.value = f'{StrictCa.BASE}/{name}'
            db.session.add(SystemConfig(key=f'acme.test.{name}', value=name))
            remember_generated_key(key_algorithms.generate('ec-p256').public_key())
            db.session.commit()
    fill('before')
    before = state()
    with pytest.raises(ZeroDivisionError), acme_client_state_kept(app, StrictCa.BASE):
        fill('during')
        with app.app_context():
            SystemConfig.query.filter_by(key='acme.test.before').delete()
            db.session.commit()
        assert state() != before
        raise ZeroDivisionError
    assert state() == before


class Ca(StrictCa):
    """A CA whose answer to a key change can be lost, late or wrong."""
    how = None          # what happens to the next key changes
    late = None

    def post(self, url, jws):
        if self.how == 'away':
            raise requests.exceptions.ConnectionError('no route to the CA')
        if url != KEY_CHANGE or self.how is None:
            return super().post(url, jws)
        how, asked = self.how, lambda: super(Ca, self).post(url, jws)
        if how == 'not received':
            self.how = 'away'
            raise requests.exceptions.ConnectionError('cut before the CA')
        if how == 'answer lost':
            assert asked().status_code == 200
            self.how = 'away'
            raise requests.exceptions.ReadTimeout('cut after the CA')
        if how == 'late':
            self.late, self.how = asked, None
            raise requests.exceptions.ReadTimeout('the CA is slow')
        return how


@pytest.fixture
def ca(monkeypatch):
    return Ca(algs=('ES256', 'ES384', 'RS256', 'ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87')).install(monkeypatch)


@pytest.fixture
def account(app, ca):
    """Makes a registered account with a key of the type asked; its id."""
    def _make(alg='ES256', **fields):
        with app.app_context():
            row = AcmeClientAccount(directory_url=f'{ca.BASE}/directory', label=f'kc {uuid.uuid4().hex[:8]}',
                                    email='ops@example.com', account_key_algorithm=alg, **fields)
            db.session.add(row)
            db.session.commit()
            ok, message, _url = AcmeClientService(account=row).register_account('ops@example.com')
            assert ok, message
            return row.id
    return _make


def _row(account_id):
    db.session.expire_all()
    return db.session.get(AcmeClientAccount, account_id)


def _plain(value):
    from security.encryption import decrypt_text
    return decrypt_text(value) if value else None


def _jwk(pem):
    from utils.acme_jwk import public_jwk
    return public_jwk(serialization.load_pem_private_key(pem.encode(), password=None).public_key())


def _keys(account_id):
    """(present, next) public keys stored."""
    row = _row(account_id)
    return tuple(_jwk(_plain(v)) if v else None for v in (row.account_key, row.next_account_key))


def _change(auth_client, account_id, alg=None):
    return auth_client.post(f'{ACCOUNTS}/{account_id}/change-key', json={'account_key_algorithm': alg} if alg else {})


def _orders(account_id, domain='next.example.com'):
    return AcmeClientService(account=_row(account_id)).create_order([domain], 'ops@example.com',
                                                                    challenge_type='http-01')


def _order_row(account_id, ca, **fields):
    """An order of the account, pending at the CA unless said otherwise."""
    state = fields.pop('at_ca', 'pending')
    ident = uuid.uuid4().hex
    ca.orders[ident] = {'status': state, 'identifiers': [{'type': 'dns', 'value': 'w.example.com'}]}
    order = AcmeClientOrder(domains='["w.example.com"]', **{
        'status': 'pending', 'acme_client_account_id': account_id, 'order_url': f'{ca.BASE}/order/{ident}',
        'environment': 'custom', **fields})
    db.session.add(order)
    db.session.commit()
    return order.id


def _next_pass(account_id):
    """The scheduled task goes by, once nobody is taken for sending a change any more."""
    late = utc_now() - account_key_change.LEASE_DURATION - timedelta(seconds=1)
    for asked in (AcmeClientAccount.key_change_at, AcmeClientAccount.key_change_refused_at):
        AcmeClientAccount.query.filter(AcmeClientAccount.id == account_id, asked > late).update({asked: late})
    db.session.commit()
    account_key_change.finish_left_changes()


def _works_with_one_key(account_id, ca):
    """The next pass ends the change; an order opens, its proof is made from the key the CA holds."""
    _next_pass(account_id)
    ok, message, order = _orders(account_id)
    assert ok, message
    row = _row(account_id)
    held = ca.accounts[row.account_url].jwk
    assert _keys(account_id) == (held, None)
    thumbprint = AccountKey(row.held_key_algorithm(), serialization.load_pem_private_key(
        _plain(row.account_key).encode(), password=None)).thumbprint
    assert order.challenges_dict['next.example.com']['key_authorization'].endswith(f'.{thumbprint}')


# ------------------------------------------------------------------ a change that goes well

@pytest.mark.parametrize('old, new', [
    ('ES256', 'RS256'), ('RS256', 'ES384'), ('ES384', 'ES256'),
    pytest.param('ES256', 'ML-DSA-44', marks=needs_mldsa), pytest.param('ML-DSA-87', 'RS256', marks=needs_mldsa),
    pytest.param('ML-DSA-44', 'ML-DSA-65', marks=needs_mldsa)])
def test_the_key_is_replaced_and_the_account_stays_the_same(
        app, auth_client, ca, account, master_key, old, new):  # noqa: F811
    account_id = account(old)
    with app.app_context():
        url, (before, _) = _row(account_id).account_url, _keys(account_id)
    r = _change(auth_client, account_id, new)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()['data']
    assert (data['account_key_algorithm'], data['key_change_pending'], data['account_url']) == (new, None, url)
    with app.app_context():
        from security.encryption import key_encryption
        row = _row(account_id)
        assert key_encryption.is_string_encrypted(row.account_key)
        assert row.account_key_algorithm == new and ca.accounts[url].jwk != before
        ca.seen.clear()
        _works_with_one_key(account_id, ca)
        assert {(alg, by) for alg, by, _ in ca.seen} == {(new, 'kid')}
        assert list(ca.accounts) == [url]


def test_without_a_type_the_new_key_has_the_type_of_the_present_one(app, auth_client, ca, account):
    account_id = account('ES384')
    with app.app_context():
        before, _ = _keys(account_id)
    assert _change(auth_client, account_id).get_json()['data']['account_key_algorithm'] == 'ES384'
    with app.app_context():
        assert _keys(account_id)[0] not in (before, None)


def test_every_entry_of_the_same_account_gets_the_new_key(app, auth_client, ca, account):
    """An imported key may be held twice: RFC 8555 §7.3.1 gives both the same account URL."""
    account_id = account()
    with app.app_context():
        row = _row(account_id)
        twin = AcmeClientAccount(directory_url=row.directory_url, label=f'twin {account_id}', email='o@example.com',
                                 account_url=row.account_url, account_key=row.account_key)
        db.session.add(twin)
        db.session.commit()
        twin_id = twin.id
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert _keys(twin_id) == _keys(account_id)
        assert _row(twin_id).account_key_algorithm == 'RS256'


def test_an_imported_key_is_replaced(app, auth_client, ca, monkeypatch):
    monkeypatch.setattr('api.v2.acme_client.accounts._directory_url_refusal', lambda url: None)
    pem = rsa.generate_private_key(65537, 3072).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    made = auth_client.post(ACCOUNTS, json={'directory_url': f'{ca.BASE}/directory', 'email': 'ops@example.com',
                                            'label': f'imported {uuid.uuid4().hex[:6]}', 'account_key_pem': pem})
    account_id = made.get_json()['data']['id']
    assert auth_client.post(f'{ACCOUNTS}/{account_id}/register', json={}).status_code == 200
    assert _change(auth_client, account_id, 'ES256').status_code == 200
    with app.app_context():
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('answer', ['another URL form', 'binding asked first'])
def test_a_ca_that_does_not_find_an_account_by_its_key(app, auth_client, ca, account, monkeypatch, answer):
    """The account itself is read instead, before the change and after a cut."""
    account_id, take = account(), ca.post

    def post(url, jws):
        got = take(url, jws)
        if not url.endswith('/newAccount'):
            return got
        if answer == 'binding asked first':
            return ca._problem('externalAccountRequired', 'An external account binding is required')
        if got.status_code == 200:
            got.headers['Location'] += '/'
        return got
    monkeypatch.setattr(ca, 'post', post)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    ca.how = 'answer lost'
    assert _change(auth_client, account_id, 'ES384').status_code == 502
    ca.how = None
    with app.app_context():
        _works_with_one_key(account_id, ca)


# ------------------------------------------------------------------ cuts

CUTS = ['not received', 'answer lost', 'stopped before sending', 'stopped after the answer',
        'the database refuses the write']


def _cut(how, auth_client, account_id, ca, monkeypatch):
    """The change is cut at *how*; the request answers an error, or its process is dead."""
    with monkeypatch.context() as patch:
        if how in ('not received', 'answer lost'):
            ca.how = how
            r = _change(auth_client, account_id, 'RS256')
            ca.how = None
            assert r.status_code == 502, r.get_json()
            return
        if how == 'the database refuses the write':
            def refuse(*_a, **_k):
                raise RuntimeError('database is locked')
            patch.setattr(account_key_change, '_keep', refuse)
            assert _change(auth_client, account_id, 'RS256').status_code == 502
            return

        class Stopped(BaseException):
            """The process ends here: no handler runs."""

        def stop(*_a, **_k):
            raise Stopped()
        patch.setattr(account_key_change, '_send' if how == 'stopped before sending' else '_keep', stop)
        with pytest.raises(Stopped):
            _change(auth_client, account_id, 'RS256')


@pytest.mark.parametrize('how', CUTS)
def test_a_cut_change_leaves_both_keys_and_the_next_order_works(app, auth_client, ca, account, monkeypatch, how):
    account_id = account()
    with app.app_context():
        before, _ = _keys(account_id)
    _cut(how, auth_client, account_id, ca, monkeypatch)
    with app.app_context():
        db.session.rollback()
        present, staged = _keys(account_id)
        assert present == before and staged not in (None, before)
        assert ca.accounts[_row(account_id).account_url].jwk in (present, staged)
        if how == 'stopped before sending':      # taken for running until then
            assert _orders(account_id)[1] == account_key_change.ORDER_TOO_SOON.format(minutes=10)
            AcmeClientAccount.query.filter_by(id=account_id).update(
                {'key_change_at': utc_now() - account_key_change.LEASE_DURATION})
            db.session.commit()
        ok, message, order = _orders(account_id)
        assert ok, message
        db.session.delete(order)
        db.session.commit()
        _works_with_one_key(account_id, ca)
        assert _keys(account_id)[0] == staged     # the change asked for is finished, with the same key
        assert len(ca.accounts) == 1


@pytest.mark.parametrize('how', CUTS)
def test_a_cut_change_leaves_every_other_request_working(app, auth_client, ca, account, monkeypatch, how):
    account_id = account()
    with app.app_context():
        done = _order_row(account_id, ca, status='valid', at_ca='valid')
    _cut(how, auth_client, account_id, ca, monkeypatch)
    with app.app_context():
        db.session.rollback()
        order = db.session.get(AcmeClientOrder, done)
        assert AcmeClientService.for_order(order).fetch_order_state(order) == 'valid'
        assert ca.accounts[_row(account_id).account_url].jwk == _keys(account_id)[0]


@pytest.mark.parametrize('how', CUTS)
def test_the_scheduled_task_finishes_a_cut_change(app, auth_client, ca, account, monkeypatch, how):
    from services.acme.order_housekeeping import scheduled_order_recovery
    account_id = account()
    _cut(how, auth_client, account_id, ca, monkeypatch)
    with app.app_context():
        db.session.rollback()
        staged = _keys(account_id)[1]
        AcmeClientAccount.query.filter_by(id=account_id).update(
            {'key_change_at': utc_now() - account_key_change.LEASE_DURATION - timedelta(seconds=1)})
        db.session.commit()
        assert scheduled_order_recovery()['status'] == 'ok'
        assert _keys(account_id) == (staged, None)
        assert ca.accounts[_row(account_id).account_url].jwk == staged


def test_a_change_the_ca_makes_late_never_loses_the_account(app, auth_client, ca, account):
    """The request is taken after UCM asked which key holds: the next refusal asks again."""
    account_id = account()
    with app.app_context():
        done = _order_row(account_id, ca, status='valid', at_ca='valid')
    ca.how = 'late'
    assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        order = db.session.get(AcmeClientOrder, done)
        client = AcmeClientService.for_order(order)
        assert client.fetch_order_state(order) == 'valid'       # with the present key
        staged = _keys(account_id)[1]
        assert staged is not None
        assert ca.late().status_code == 200
        assert client.fetch_order_state(order) == 'valid'       # the same service, its key now refused
        assert _keys(account_id) == (staged, None)


def test_a_refusal_that_says_nothing_of_the_first_request_drops_no_key(app, auth_client, ca, account):
    """The first request is still on its way when the second is refused for its rate: it may be taken later."""
    account_id = account()
    ca.how = 'late'
    _change(auth_client, account_id, 'RS256')
    with app.app_context():
        both = _keys(account_id)
        ca.how = Answer({'type': f'{ERROR}rateLimited', 'detail': 'slow down'}, 429)
        assert _orders(account_id, 'late.example.com')[0] is True
        assert _keys(account_id) == both
        AcmeClientOrder.query.filter_by(acme_client_account_id=account_id).delete()
        db.session.commit()
        ca.how = None
        assert ca.late().status_code == 200
        _works_with_one_key(account_id, ca)


def test_while_the_ca_is_away_both_keys_stay(app, auth_client, ca, account):
    account_id = account()
    ca.how = 'answer lost'
    _change(auth_client, account_id, 'RS256')
    with app.app_context():
        both = _keys(account_id)
        assert _orders(account_id)[0] is False
        assert _keys(account_id) == both and both[1] is not None
        ca.how = None
        _works_with_one_key(account_id, ca)


def test_a_resumed_change_the_ca_refuses_leaves_the_present_key_alone(app, auth_client, ca, account):
    account_id = account()
    ca.how = 'not received'
    _change(auth_client, account_id, 'RS256')
    ca.how = None
    ca.algs = tuple(a for a in ca.algs if a != 'RS256')
    with app.app_context():
        before = _keys(account_id)[0]
        _works_with_one_key(account_id, ca)
        assert _keys(account_id) == (before, None)


def test_a_resumed_change_waits_for_an_order_opened_meanwhile(app, auth_client, ca, account):
    """A node of the version before opens orders without looking at the change."""
    account_id = account()
    ca.how = 'not received'
    _change(auth_client, account_id, 'RS256')
    ca.how = None
    with app.app_context():
        order_id = _order_row(account_id, ca)
        both = _keys(account_id)
        ca.seen.clear()
        _next_pass(account_id)
        assert _keys(account_id) == both and KEY_CHANGE not in [url for *_, url in ca.seen]
        AcmeClientOrder.query.filter(AcmeClientOrder.acme_client_account_id == account_id).delete()
        db.session.commit()
        assert order_id
        _works_with_one_key(account_id, ca)


def test_an_answer_lost_by_a_ca_still_there_is_found_at_once(app, auth_client, ca, account, monkeypatch):
    account_id, take = account(), ca.post

    def post(url, jws):
        answer = take(url, jws)
        if url == KEY_CHANGE:
            raise requests.exceptions.ReadTimeout('cut after the CA')
        return answer
    monkeypatch.setattr(ca, 'post', post)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        _works_with_one_key(account_id, ca)


def test_an_order_stored_as_a_change_resumes_stops_it(app, auth_client, ca, account, monkeypatch):
    """The order comes after UCM counted them, before the change is taken over."""
    account_id, lock = account(), account_key_change.lock_accounts
    ca.how = 'not received'
    _change(auth_client, account_id, 'RS256')
    ca.how = None
    with app.app_context():
        both = _keys(account_id)

        def order_first():
            monkeypatch.setattr(account_key_change, 'lock_accounts', lock)
            _order_row(account_id, ca)
            return lock()
        monkeypatch.setattr(account_key_change, 'lock_accounts', order_first)
        ca.seen.clear()
        account_key_change.settle(account_id, finish=True)
        assert _keys(account_id) == both and KEY_CHANGE not in [url for *_, url in ca.seen]


def test_asked_again_a_cut_change_is_finished_not_doubled(app, auth_client, ca, account):
    account_id = account()
    ca.how = 'not received'
    _change(auth_client, account_id, 'RS256')
    with app.app_context():
        staged = _keys(account_id)[1]
        assert _row(account_id).to_dict()['key_change_pending'] == 'RS256'
    ca.how = None
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert _keys(account_id) == (staged, None)


# ------------------------------------------------------------------ the ACME proxy

def _proxy(account_id):
    from services.acme.acme_proxy_service import AcmeProxyService
    return AcmeProxyService('https://ucm.example/acme/proxy', account_id=account_id)


def test_the_proxy_finds_the_key_the_ca_holds_after_a_cut(app, auth_client, ca, account):
    from services.acme.acme_proxy_service import reset_proxy_caches
    account_id = account()
    with app.app_context():
        done = db.session.get(AcmeClientOrder, _order_row(account_id, ca, status='valid', at_ca='valid')).order_url
        reset_proxy_caches()
    ca.how = 'answer lost'
    assert _change(auth_client, account_id, 'RS256').status_code == 502
    ca.how = None
    with app.app_context():
        assert _proxy(account_id)._post_with_account(done, '').status_code == 200
        assert _keys(account_id)[1] is None and len(ca.accounts) == 1


@pytest.mark.parametrize('detail', ['JWS is not valid', 'Account is deactivated'])
def test_a_proxy_holding_the_replaced_key_never_registers_another_account(app, auth_client, ca, account,
                                                                          monkeypatch, detail):
    """Another node replaced the key: a refusal is answered with the new key, not a new account."""
    account_id = account()
    with app.app_context():
        done = db.session.get(AcmeClientOrder, _order_row(account_id, ca, status='valid', at_ca='valid')).order_url
        proxy = _proxy(account_id)
        assert proxy._post_with_account(done, '').status_code == 200
        url = _row(account_id).account_url
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    problem = ca._problem

    def refusal(kind, _detail, **more):
        answer = problem(kind, detail, **more)
        answer.status_code = 403
        return answer
    monkeypatch.setattr(ca, '_problem', refusal)
    with app.app_context():
        proxy.account = _row(account_id)
        assert proxy._post_with_account(done, '').status_code == 200
        assert list(ca.accounts) == [url] and _row(account_id).account_url == url


# ------------------------------------------------------------------ orders under way

@pytest.mark.parametrize('proxy', [False, True])
def test_orders_awaiting_validation_refuse_the_change(app, auth_client, ca, account, proxy):
    account_id = account()
    with app.app_context():
        before = _keys(account_id)
        _order_row(account_id, ca, is_proxy_order=proxy)
        _order_row(account_id, ca, status='processing', is_proxy_order=proxy)
        # None of these awaits a validation: authorized, over, or expired
        _order_row(account_id, ca, at_ca='ready', is_proxy_order=proxy)
        _order_row(account_id, ca, at_ca='invalid', is_proxy_order=proxy)
        _order_row(account_id, ca, expires_at=utc_now() - timedelta(days=1), is_proxy_order=proxy)
        _order_row(account_id, ca, status='issued', is_proxy_order=proxy)
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 409 and '2 order(s)' in r.get_json()['message'], r.get_json()
    with app.app_context():
        assert _keys(account_id) == before
        assert KEY_CHANGE not in [url for *_, url in ca.seen]


def test_an_order_named_by_the_account_url_alone_counts(app, auth_client, ca, account):
    account_id = account()
    with app.app_context():
        url = _row(account_id).account_url
        _order_row(account_id, ca, acme_client_account_id=None, account_url=url)
    assert _change(auth_client, account_id, 'RS256').status_code == 409


@pytest.mark.parametrize('side', ['client', 'proxy'])
def test_an_order_opened_during_the_change_is_not_kept(app, auth_client, ca, account, monkeypatch, side):
    """The CA took the order, the change was recorded before the order was: its proof would be wrong."""
    account_id = account()
    take = ca.post

    def post(url, jws):
        answer = take(url, jws)
        if url.endswith('/newOrder'):
            row = _row(account_id)
            other = AccountKey('RS256').key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
            AcmeClientAccount.query.filter_by(id=row.id).update(
                {'next_account_key': other.decode(), 'key_change_at': utc_now()}, synchronize_session=False)
            db.session.commit()
        return answer
    monkeypatch.setattr(ca, 'post', post)
    with app.app_context():
        if side == 'client':
            ok, message, order = _orders(account_id)
            assert (ok, order) == (False, None) and message == account_key_change.ORDER_OVERTAKEN
        else:
            from types import SimpleNamespace
            monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                                lambda _d: {'provider': SimpleNamespace(id=None, provider_type='manual')})
            with pytest.raises(RuntimeError, match='key'):
                _proxy(account_id).new_order([{'type': 'dns', 'value': 'p.example.com'}])
        assert AcmeClientOrder.query.filter_by(acme_client_account_id=account_id).count() == 0


def test_a_change_already_running_refuses_another(app, auth_client, ca, account):
    account_id = account()
    with app.app_context():
        row = _row(account_id)
        row.next_account_key, row.key_change_at = row.account_key, utc_now()
        db.session.commit()
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 409 and r.get_json()['message'] == account_key_change.BUSY


# ------------------------------------------------------------------ refusals

def _refused(app, auth_client, account_id, status, *said, alg='RS256'):
    with app.app_context():
        before = _keys(account_id)
    r = _change(auth_client, account_id, alg)
    message = r.get_json()['message']
    assert r.status_code == status and all(s in message for s in said), r.get_json()
    with app.app_context():
        assert _keys(account_id) == before


def test_a_ca_without_key_change(app, auth_client, ca, account):
    account_id = account()
    ca.offers.remove('keyChange')
    _refused(app, auth_client, account_id, 400, 'does not offer', 'new account')


def test_a_ca_that_refuses_the_type_says_which_it_takes(app, auth_client, ca, account):
    account_id = account()
    ca.algs = ('ES256', 'ES384')
    _refused(app, auth_client, account_id, 502, 'the CA accepts ES256, ES384', 'another key type')


def test_a_new_key_the_ca_already_knows(app, auth_client, ca, account):
    account_id = account()
    ca.how = Answer({'type': f'{ERROR}malformed', 'detail': 'New key is already in use'}, 409)
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 502 and 'already' in r.get_json()['message'] and 'again' in r.get_json()['message']
    with app.app_context():
        present, _next = _keys(account_id)
        _next_pass(account_id)
        assert _keys(account_id) == (present, None)


def test_an_account_the_ca_closed(app, auth_client, ca, account):
    account_id = account()
    with app.app_context():
        ca.closed.add(_row(account_id).account_url)
    _refused(app, auth_client, account_id, 502, 'deactivated', 'present key')
    with app.app_context():
        assert KEY_CHANGE not in [url for *_, url in ca.seen]


def test_an_account_not_registered(app, auth_client, ca):
    with app.app_context():
        row = AcmeClientAccount(directory_url=f'{ca.BASE}/directory', label='kc none', email='o@example.com')
        db.session.add(row)
        db.session.commit()
        account_id = row.id
    _refused(app, auth_client, account_id, 400, 'not registered')
    assert _change(auth_client, 999999).status_code == 404


@pytest.mark.parametrize('alg', ['ES512', 'Ed25519', 7, ['ES256']])
def test_an_unknown_type(app, auth_client, ca, account, alg):
    _refused(app, auth_client, account(), 400, 'must be one of', alg=alg)


@needs_mldsa
def test_fips_mode_refuses_the_types_its_module_does_not_approve(app, auth_client, ca, account, fips):  # noqa: F811
    account_id = account()
    fips()
    _refused(app, auth_client, account_id, 400, 'FIPS', alg='ML-DSA-44')
    assert _change(auth_client, account_id, 'ES384').status_code == 200


# ------------------------------------------------------------------ rights, audit, secrets

def test_it_takes_the_right_of_the_deactivation(app, auth_client, viewer_client, ca, account):
    account_id = account()
    with app.app_context():
        before = _keys(account_id)
    assert _change(viewer_client, account_id).status_code == 403
    assert _change(app.test_client(), account_id).status_code == 401
    made = auth_client.post('/api/v2/account/apikeys', json={
        'password': 'changeme123', 'name': f'kc {uuid.uuid4().hex[:6]}', 'permissions': ['read:acme', 'write:acme']})
    assert made.status_code in (200, 201), made.get_json()
    key = made.get_json()['data']
    r = app.test_client().post(f'{ACCOUNTS}/{account_id}/change-key', json={}, headers={'X-API-Key': key['key']})
    assert r.status_code == 403, r.get_json()
    with app.app_context():
        assert _keys(account_id) == before
    auth_client.delete(f"/api/v2/account/apikeys/{key['id']}")


def test_the_audit_names_who_what_and_the_public_fingerprints(app, auth_client, ca, account, caplog):
    account_id = account()
    with app.app_context():
        floor = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        old = _plain(_row(account_id).account_key)
    with caplog.at_level(logging.DEBUG):
        answers = [_change(auth_client, account_id, 'RS256')]
        ca.how = 'answer lost'
        answers.append(_change(auth_client, account_id, 'ES384'))
        ca.how = None
        answers.append(auth_client.get(ACCOUNTS))
    with app.app_context():
        row = _row(account_id)
        secrets = [old, _plain(row.account_key), _plain(row.next_account_key), row.account_key, row.next_account_key]
        entries = AuditLog.query.filter(AuditLog.id > floor, AuditLog.resource_type == 'acme_client_account',
                                        AuditLog.resource_id == str(account_id)).order_by(AuditLog.id).all()
        asked, done = entries[0], entries[1]
        assert (asked.action, done.action) == ('acme_ca_account_key_change_request', 'acme_ca_account_key_change')
        thumbprints = [AccountKey(alg, serialization.load_pem_private_key(pem.encode(), password=None)).thumbprint
                       for alg, pem in (('ES256', old), ('RS256', _plain(row.account_key)))]
        for entry in (asked, done):
            assert entry.username == 'admin' and entry.resource_name == row.label
            assert all(part in entry.details for part in ('ES256', 'RS256', *thumbprints))
        # The change cut short is finished by nobody in particular
        _next_pass(account_id)
        last = AuditLog.query.filter(AuditLog.id > floor).filter_by(
            action='acme_ca_account_key_change').order_by(AuditLog.id.desc()).first()
        assert last.username == 'system' and 'ES384' in last.details and last.success
        told = ''.join(a.get_data(as_text=True) for a in answers) + caplog.text + ''.join(e.details for e in entries)
    for secret in secrets:
        body = ''.join(secret.split('\n')[1:3]) if 'BEGIN' in secret else secret
        assert body and body not in told.replace('\\n', '').replace('\n', '')


def test_a_refusal_is_audited(app, auth_client, ca, account):
    account_id = account()
    ca.algs = ('ES256',)
    assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        last = AuditLog.query.filter_by(resource_type='acme_client_account', resource_id=str(account_id)).order_by(
            AuditLog.id.desc()).first()
        assert last.action == 'acme_ca_account_key_change' and not last.success and last.username == 'admin'


def test_a_forgotten_registration_forgets_the_next_key_too(app, auth_client, ca, account):
    account_id = account()
    ca.how = 'not received'
    _change(auth_client, account_id, 'RS256')
    ca.how = None
    r = auth_client.patch('/api/v2/acme/client/settings', json={'proxy_acme_account_id': account_id})
    assert r.status_code == 200, r.get_json()
    assert auth_client.patch('/api/v2/acme/client/settings', json={'reset_proxy_account': True}).status_code == 200
    with app.app_context():
        row = _row(account_id)
        assert (row.account_key, row.next_account_key, row.account_url) == (None, None, None)


def test_the_master_key_covers_the_next_key():
    from security.encryption import MASTER_KEY_COLUMNS
    assert ('models.acme_client_account', 'AcmeClientAccount', 'next_account_key', 'text') in MASTER_KEY_COLUMNS


def test_json_of_an_account_never_holds_a_key(app, auth_client, ca, account):
    account_id = account()
    ca.how = 'not received'
    _change(auth_client, account_id, 'RS256')
    listed = next(a for a in auth_client.get(ACCOUNTS).get_json()['data'] if a['id'] == account_id)
    assert listed['key_change_pending'] == 'RS256'
    assert 'next_account_key' not in listed and 'PRIVATE' not in json.dumps(listed)

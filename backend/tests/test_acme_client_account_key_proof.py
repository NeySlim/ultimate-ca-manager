"""A key of an ACME CA account is dropped or replaced only on a positive proof from the CA: an answer of
the right form to a request that key signed. Without one, both keys stay (the whole
table: test_acme_client_account_key_rule.py)."""
import requests
from datetime import timedelta

import pytest

from models import AcmeClientAccount, AcmeClientOrder, AuditLog, db
from services.acme import account_key_change
from services.acme.acme_client_service import AcmeClientService
from tests.acme_jose_support import ERROR, Answer, StrictCa
from tests.test_acme_client_account_key_change import (  # noqa: F401  (fixtures)
    ACCOUNTS, KEY_CHANGE, _change, _keys, _next_pass, _order_row, _orders, _proxy, _row, _rows_leave,
    _works_with_one_key, account, ca, fips, needs_mldsa)
from utils.datetime_utils import utc_now

NEW_ACCOUNT = f'{StrictCa.BASE}/newAccount'
PAGE = Answer('<html>Please sign in to the network</html>')
GATEWAY = Answer('<html>Bad gateway</html>', 502)
NO_ACCOUNT = Answer({'type': f'{ERROR}accountDoesNotExist', 'detail': 'No account has this key'}, 400)
NO_ORDER = Answer({'type': f'{ERROR}malformed', 'detail': 'No order for ID 7'}, 404)


def _between(ca, monkeypatch, answer):
    """*answer(url, jws, pass_on)* stands between UCM and the CA; None lets the CA answer."""
    take = ca.post

    def post(url, jws):
        got = answer(url, jws, lambda: take(url, jws))
        return take(url, jws) if got is None else got
    monkeypatch.setattr(ca, 'post', post)


def _payload(jws):
    import json
    from tests.acme_jose_support import unb64u
    return json.loads(unb64u(jws['payload'])) if jws['payload'] else None


def _is_question(url, jws):
    """Whether UCM only asks which key the CA holds."""
    return (url == NEW_ACCOUNT and 'onlyReturnExisting' in _payload(jws)) or '/acct/' in url


def _staged(app, auth_client, ca, account_id, how='not received', alg='RS256'):
    ca.how = how
    assert _change(auth_client, account_id, alg).status_code == 502
    ca.how = None
    with app.app_context():
        both = _keys(account_id)
    assert None not in both
    return both


# ------------------------------------------------------------------ an intermediary answers for the CA

@pytest.mark.parametrize('said', [PAGE, Answer(''), Answer({'status': 'ok'}), Answer(['valid']), GATEWAY],
                         ids=['page', 'empty', 'other json', 'list', 'gateway'])
def test_an_answer_that_is_not_the_cas_changes_no_key(app, auth_client, ca, account, monkeypatch, said):
    account_id = account()
    with app.app_context():
        before, _ = _keys(account_id)
    with monkeypatch.context() as patch:
        _between(ca, patch, lambda url, _jws, _on: said if url == KEY_CHANGE else None)
        assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        present, staged = _keys(account_id)
        assert present == before and staged is not None
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('said', [PAGE, Answer(''), Answer({'status': 'ok'})], ids=['page', 'empty', 'other json'])
def test_an_intermediary_that_answers_everything_proves_nothing(app, auth_client, ca, account, monkeypatch, said):
    """It starts before the change: nothing is stored. It starts with it: both keys stay, whatever uses them."""
    account_id = account()
    with app.app_context():
        before = _keys(account_id)
    with monkeypatch.context() as patch:
        _between(ca, patch, lambda *_a: said)
        assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        assert _keys(account_id) == before
    both = _staged(app, auth_client, ca, account_id)
    with monkeypatch.context() as patch:
        _between(ca, patch, lambda *_a: said)
        with app.app_context():
            account_key_change.settle(account_id, finish=True)
            _orders(account_id)
            assert _keys(account_id) == both
    with app.app_context():
        _works_with_one_key(account_id, ca)


def test_a_ca_that_says_nothing_when_it_takes_the_key(app, auth_client, ca, account, monkeypatch):
    """A 200 without a body is no refusal: the CA is asked which key it holds."""
    account_id = account()

    def silent(url, _jws, pass_on):
        if url == KEY_CHANGE:
            assert pass_on().status_code == 200
            return Answer('')
    _between(ca, monkeypatch, silent)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('resumed', [False, True])
def test_a_request_replayed_on_the_way_keeps_both_keys(app, auth_client, ca, account, monkeypatch, resumed):
    """The CA took the first copy; UCM gets the answer to the second, badNonce, and its retry is refused,
    the present key being the old one since."""
    account_id = account()
    if resumed:
        _staged(app, auth_client, ca, account_id)
        with app.app_context():
            AcmeClientAccount.query.filter_by(id=account_id).update({'key_change_at': utc_now() - timedelta(days=3)})
            db.session.commit()
    sent = []

    def replay(url, jws, pass_on):
        if url == KEY_CHANGE:
            sent.append(url)
            if len(sent) == 1:
                assert pass_on().status_code == 200
            return pass_on()          # the nonce is spent: badNonce, then the refusal of the retry
        return GATEWAY if len(sent) > 1 and _is_question(url, jws) else None
    with monkeypatch.context() as patch:
        _between(ca, patch, replay)
        if resumed:
            with app.app_context():
                account_key_change.settle(account_id, finish=True)
        else:
            assert _change(auth_client, account_id, 'RS256').status_code == 502
    assert len(sent) == 2
    with app.app_context():
        assert None not in _keys(account_id)
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('age, kept', [(timedelta(hours=3), True), (timedelta(days=2), False)])
def test_refusals_that_do_not_judge_the_key_wait_a_day(app, auth_client, ca, account, age, kept):
    """The first request had no answer: the CA may still take it. Then two refusals, a pass apart."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id)
    with app.app_context():
        AcmeClientAccount.query.filter_by(id=account_id).update({'key_change_at': utc_now() - age})
        db.session.commit()
        ca.how = Answer({'type': f'{ERROR}unauthorized', 'detail': 'not today'}, 403)
        account_key_change.settle(account_id, finish=True)
        assert _keys(account_id) == both
        _next_pass(account_id)
        assert _keys(account_id) == (both if kept else (both[0], None))


@pytest.mark.parametrize('refusal', [
    Answer({'type': f'{ERROR}rateLimited', 'detail': 'slow down'}, 400),
    Answer({'type': f'{ERROR}malformed', 'detail': 'slow down'}, 429)], ids=['type', 'status'])
def test_a_rate_limit_never_drops_the_new_key(app, auth_client, ca, account, refusal):
    account_id = account()
    ca.how = refusal
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 502 and 'slow down' in r.get_json()['message']
    with app.app_context():
        both = _keys(account_id)
        assert None not in both
        AcmeClientAccount.query.filter_by(id=account_id).update({'key_change_at': utc_now() - timedelta(days=9)})
        db.session.commit()
        account_key_change.settle(account_id, finish=True)
        assert _keys(account_id) == both
        ca.how = None
        _works_with_one_key(account_id, ca)


def test_what_the_ca_says_is_bounded(app, auth_client, ca, account):
    account_id = account()
    ca.how = Answer({'type': f'{ERROR}badPublicKey', 'detail': 'x' * 9000}, 400)
    message = _change(auth_client, account_id, 'RS256').get_json()['message']
    assert 'x' * 200 in message and len(message) < 500
    with app.app_context():
        last = AuditLog.query.filter_by(action='acme_ca_account_key_change', resource_id=str(account_id)).order_by(
            AuditLog.id.desc()).first()
        assert 'x' * 200 in last.details and len(last.details) < 700


# ------------------------------------------------------------------ registrations

def _only_questions_fail(url, jws, _on):
    return GATEWAY if _is_question(url, jws) or url == KEY_CHANGE else None


def _register(path, app, auth_client, account_id):
    with app.app_context():
        if path == 'api':
            r = auth_client.post(f'{ACCOUNTS}/{account_id}/register', json={})
            return r.status_code == 200, r.get_json()['message']
        client = AcmeClientService(account=_row(account_id))
        return (client.ensure_account if path == 'ensure' else client.register_account)('ops@example.com')[:2]


@pytest.mark.parametrize('path', ['api', 'service'])
def test_an_account_registers_nothing_while_its_key_is_undecided(app, auth_client, ca, account, monkeypatch, path):
    """The CA holds the next key: a registration signed with the present one would open another account."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id, 'answer lost')
    (url,) = ca.accounts
    with monkeypatch.context() as patch:
        _between(ca, patch, _only_questions_fail)
        assert _register(path, app, auth_client, account_id) == (False, account_key_change.UNDECIDED)
    with app.app_context():
        assert list(ca.accounts) == [url] and _row(account_id).account_url == url and _keys(account_id) == both
    done, _message = _register(path, app, auth_client, account_id)      # the CA answers again
    assert done and list(ca.accounts) == [url]
    with app.app_context():
        _works_with_one_key(account_id, ca)


HERE = {'Location': f'{StrictCa.BASE}/acct/elsewhere'}


@pytest.mark.parametrize('under_way', [False, 'held', 'unknown'])
@pytest.mark.parametrize('said', [
    PAGE, Answer(''), Answer({}), Answer({'status': 'valid'}), Answer({'status': 'valid'}, 201),
    Answer({'status': 'deactivated'}, 200, HERE), Answer({'status': 'revoked'}, 201, HERE), Answer({'status': 7}, 200, HERE)],
    ids=['page', 'empty', 'no object', 'no location', 'no location 201', 'deactivated', 'revoked 201', 'no status of ACME'])
def test_a_registration_needs_the_url_of_an_account_still_valid(app, auth_client, ca, account, monkeypatch, said, under_way):
    """RFC 8555 §7.3: without the address, or with an account not valid, it fails and nothing is written."""
    account_id = account()
    if under_way:
        _staged(app, auth_client, ca, account_id)
        ca.how = Answer('', 503)

    def state():
        row = _row(account_id)
        return _keys(account_id), row.account_url, row.email

    def questions(url, jws, _on):
        return NO_ACCOUNT if under_way == 'unknown' and _is_question(url, jws) else None
    with app.app_context():
        before = state()
    with monkeypatch.context() as patch:
        _between(ca, patch, questions)
        patch.setattr(AcmeClientService, '_register_with_key', lambda *_a, **_k: (None, said))
        r = auth_client.post(f'{ACCOUNTS}/{account_id}/register', json={'email': 'other@example.com'})
    assert r.status_code == 400 and 'nothing was changed' in r.get_json()['message'], r.get_json()
    with app.app_context():
        assert state() == before
        ca.how = None
        _works_with_one_key(account_id, ca)


def _acme2certifier(ca, monkeypatch):
    """acme2certifier, 0.27 for instance: of an account it has, newAccount gives the address and ``{}``; so does a key
    change, with an address that is not the account's."""
    def answer(url, _jws, pass_on):
        got = pass_on() if url in (NEW_ACCOUNT, KEY_CHANGE) else None
        if got is None or got.status_code != 200:
            return got
        return Answer({}, 200, got.headers if url == NEW_ACCOUNT else {**got.headers, 'Location': f'{ca.BASE}/acct/None'})
    _between(ca, monkeypatch, answer)


@pytest.mark.parametrize('path', ['api', 'service'])
@pytest.mark.parametrize('url_kept', [True, False])
def test_an_account_acme2certifier_has_registers_again(app, auth_client, ca, account, monkeypatch, path, url_kept):
    account_id = account()
    (url,) = ca.accounts
    with app.app_context():
        AcmeClientAccount.query.filter_by(id=account_id).update({'account_url': url if url_kept else None})
        db.session.commit()
    _acme2certifier(ca, monkeypatch)
    done, message = _register(path, app, auth_client, account_id)
    assert done, message
    with app.app_context():
        assert _row(account_id).account_url == url and list(ca.accounts) == [url]
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('url_kept', [True, False])
@pytest.mark.parametrize('how', ['not received', 'answer lost'])
def test_acme2certifier_says_which_key_it_holds(app, auth_client, ca, account, monkeypatch, how, url_kept):
    """The address of an account answers for the key that asked, without the object."""
    account_id = account()
    (url,) = ca.accounts
    _acme2certifier(ca, monkeypatch)
    _, staged = _staged(app, auth_client, ca, account_id, how)
    with app.app_context():
        AcmeClientAccount.query.filter_by(id=account_id).update({'account_url': url if url_kept else None})
        db.session.commit()
    done, message = _register('api', app, auth_client, account_id)
    assert done, message
    with app.app_context():
        assert _row(account_id).account_url == url and list(ca.accounts) == [url]
        _works_with_one_key(account_id, ca)
        assert _keys(account_id) == (staged, None)


def test_the_address_alone_answers_for_the_key(app, auth_client, ca, account, monkeypatch):
    """A CA whose account cannot be read: the address given to the key that asks is enough."""
    account_id = account()
    _acme2certifier(ca, monkeypatch)
    _between(ca, monkeypatch, lambda url, _jws, _on: Answer({}) if '/acct/' in url else None)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        _works_with_one_key(account_id, ca)


def test_an_address_without_the_account_does_not_prove_a_key_change(app, auth_client, ca, account, monkeypatch):
    """The CA did not take the request: the 200 without the object is no proof, even with an address."""
    account_id = account()
    with app.app_context():
        before, _ = _keys(account_id)
    with monkeypatch.context() as patch:
        _between(ca, patch, lambda url, _jws, _on: Answer({}, 200, HERE) if url == KEY_CHANGE else None)
        assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        assert _keys(account_id)[0] == before and _keys(account_id)[1]
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('said, url_kept', [
    (Answer({}, 200, HERE), True), (Answer('<html>Hi</html>', 200, HERE), False), (Answer({}, 201, HERE), False)],
    ids=['other', 'page', 'created'])
def test_the_address_of_another_account_or_a_page_proves_no_key(app, auth_client, ca, account, monkeypatch, said, url_kept):
    """Nor does a 201: an account just created is not the one asked about (RFC 8555 §7.3.1)."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id)
    with app.app_context():
        if not url_kept:
            _row(account_id).account_url = None
            db.session.commit()
        with monkeypatch.context() as patch:
            _between(ca, patch, lambda url, jws, _on: said if _is_question(url, jws) and url == NEW_ACCOUNT else
                     Answer('', 503) if '/acct/' in url else None)
            account_key_change.settle(account_id, finish=True)
        assert _keys(account_id) == both


def test_an_account_whose_url_was_lost_registers_nothing_either(app, auth_client, ca, account, monkeypatch):
    """A node of the version before clears the URL alone; each key then finds its account by itself."""
    account_id = account()
    _staged(app, auth_client, ca, account_id, 'answer lost')
    (url,) = ca.accounts
    with app.app_context():
        _row(account_id).account_url = None
        db.session.commit()
    with monkeypatch.context() as patch:
        _between(ca, patch, _only_questions_fail)
        assert _register('ensure', app, auth_client, account_id)[0] is False
    assert list(ca.accounts) == [url]
    assert _register('ensure', app, auth_client, account_id)[0] is True
    with app.app_context():
        assert _row(account_id).account_url == url and list(ca.accounts) == [url]
        _works_with_one_key(account_id, ca)


def test_an_account_without_url_whose_present_key_is_held_registers(app, auth_client, ca, account):
    account_id = account()
    _staged(app, auth_client, ca, account_id)
    (url,) = ca.accounts
    with app.app_context():
        _row(account_id).account_url = None
        db.session.commit()
    assert _register('ensure', app, auth_client, account_id)[0] is True
    with app.app_context():
        assert _row(account_id).account_url == url and list(ca.accounts) == [url]
        _works_with_one_key(account_id, ca)


def test_the_proxy_keeps_the_account_it_reads_as_not_valid(app, auth_client, ca, account, monkeypatch):
    """An undecided account is refused under the present key: that is no reason to open another."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id, 'answer lost')
    (url,) = ca.accounts

    def not_valid(asked, jws, _on):
        if '/order/' in asked:
            return Answer({'type': f'{ERROR}unauthorized', 'detail': 'Account is not valid'}, 403)
        return _only_questions_fail(asked, jws, _on)
    with app.app_context():
        order = db.session.get(AcmeClientOrder, _order_row(account_id, ca, status='valid', at_ca='valid')).order_url
        with monkeypatch.context() as patch:
            _between(ca, patch, not_valid)
            assert _proxy(account_id)._post_with_account(order, '').status_code == 403
        assert _row(account_id).account_url == url and list(ca.accounts) == [url] and _keys(account_id) == both
        assert _proxy(account_id)._post_with_account(order, '').status_code == 200
        _works_with_one_key(account_id, ca)


def _asked_at(account_id, when):
    AcmeClientAccount.query.filter_by(id=account_id).update({'key_change_at': when})
    db.session.commit()


def test_the_account_itself_in_answer_ends_the_change_whatever_late_replicas_say(app, auth_client, ca, account,
                                                                                monkeypatch):
    account_id = account()
    _between(ca, monkeypatch, lambda url, jws, _on: NO_ACCOUNT if _is_question(url, jws) and ca.seen[-1][2] == KEY_CHANGE
             else None)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert _keys(account_id) == (ca.accounts[_row(account_id).account_url].jwk, None)


def test_a_change_made_between_two_questions_is_seen(app, auth_client, ca, account, monkeypatch):
    """The CA does not know the next key, takes the change, then does not know the present one any more."""
    account_id, asked = account(), []
    ca.how = 'late'
    assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        staged = _keys(account_id)[1]

    def taken_meanwhile(url, jws, _on):
        if _is_question(url, jws):
            asked.append(url)
            if len(asked) == 2:
                assert ca.late().status_code == 200
    with app.app_context():
        with monkeypatch.context() as patch:
            _between(ca, patch, taken_meanwhile)
            account_key_change.settle(account_id, finish=True)
        assert _keys(account_id) == (staged, None)
        _works_with_one_key(account_id, ca)


def test_a_change_taken_late_between_the_questions_that_follow_it(app, auth_client, ca, account, monkeypatch):
    account_id, asked = account(), []
    ca.how = 'late'

    def taken_late(url, jws, _on):
        if ca.late and _is_question(url, jws):
            asked.append(url)
            if len(asked) == 2:
                assert ca.late().status_code == 200
    _between(ca, monkeypatch, taken_late)
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 200 and len(asked) == 3, r.get_json()
    with app.app_context():
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('taken', [True, False])
def test_a_slow_answer_leaves_the_change_asked_for_since(app, auth_client, ca, account, monkeypatch, taken):
    """The CA takes N; before its answer comes, the task finds N, and the user asks for a third key, whose answer is
    lost. The slow answer proves N, which is the present key already."""
    account_id, slow = account(), []

    def slowly(url, _jws, pass_on):
        if url != KEY_CHANGE or slow:
            return None
        slow.append(pass_on())
        account_key_change.settle(account_id, finish=True)
        ca.how = 'answer lost' if taken else 'not received'
        with pytest.raises(account_key_change.KeyChangeRefused):
            account_key_change.change_key(account_id, 'ES384', username='admin')
        slow.extend(_keys(account_id))
        ca.how = None
        return slow[0]
    _between(ca, monkeypatch, slowly)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert _keys(account_id) == tuple(slow[1:]) and None not in slow
        _works_with_one_key(account_id, ca)
        assert _keys(account_id) == (slow[2], None)


def test_a_slow_answer_brings_back_the_key_given_up_since(app, auth_client, ca, account, monkeypatch):
    """Two refusals of stale replicas made N leave; the slow answer proves it."""
    account_id, proved = account(), []

    def slowly(url, _jws, pass_on):
        if url == KEY_CHANGE:
            proved.append(_keys(account_id)[1])
            AcmeClientAccount.query.filter_by(id=account_id).update({'next_account_key': None, 'key_change_at': None})
            db.session.commit()
            return pass_on()
    _between(ca, monkeypatch, slowly)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert _keys(account_id) == (proved[0], None)
        _works_with_one_key(account_id, ca)


@pytest.mark.parametrize('path', ['api', 'service'])
def test_a_request_taken_as_the_account_registers_opens_no_other(app, auth_client, ca, account, monkeypatch, path):
    """The CA held the present key when asked, and the next one when the registration reaches it."""
    account_id, send = account(), AcmeClientService._register_with_key
    (url,) = ca.accounts
    ca.how = 'late'
    assert _change(auth_client, account_id, 'RS256').status_code == 502
    late, ca.how = ca.late, Answer('', 503)

    def taken_first(client, *args, **kwargs):
        client._get_account_key()
        assert late().status_code == 200
        return send(client, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(AcmeClientService, '_register_with_key', taken_first)
        assert _register(path, app, auth_client, account_id)[0] is False
    assert list(ca.accounts) == [url]
    ca.how = None
    with app.app_context():
        assert _row(account_id).account_url == url
        _works_with_one_key(account_id, ca)


def test_a_registration_overtaken_by_a_change_writes_nothing(app, auth_client, ca, account, monkeypatch):
    """It left with the old key before the change, and reaches the CA after it."""
    account_id, during = account(), []
    (url,) = ca.accounts

    def change_first(asked, jws, _on):
        if asked == NEW_ACCOUNT and 'onlyReturnExisting' not in _payload(jws) and not during:
            during.append(asked)
            account_key_change.change_key(account_id, 'RS256', username='admin')
    with app.app_context():
        client = AcmeClientService(account=_row(account_id))
        with monkeypatch.context() as patch:
            _between(ca, patch, change_first)
            done, message, _url = client.register_account('ops@example.com')
        assert during and (done, message) == (False, account_key_change.REGISTRATION_OVERTAKEN)
        assert _row(account_id).account_url == url
        _works_with_one_key(account_id, ca)


# ------------------------------------------------------------------ orders

@pytest.mark.parametrize('when', ['while the order opens', 'before the key is read'])
@pytest.mark.parametrize('side', ['client', 'proxy'])
def test_an_order_opened_while_a_change_is_sent_again_is_not_kept(app, auth_client, ca, account, monkeypatch,
                                                                   side, when):
    """Both keys are the same before and after: the time of the last request tells."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id)
    ca.how = Answer('', 503)

    def send_again():
        AcmeClientAccount.query.filter_by(id=account_id).update({'key_change_at': utc_now()}, synchronize_session=False)
        db.session.commit()

    def sent_again(url, _jws, pass_on):
        if url.endswith('/newOrder'):
            answer = pass_on()
            send_again()
            return answer
    if when == 'while the order opens':
        _between(ca, monkeypatch, sent_again)
    else:
        finish = account_key_change.finish_before_order

        def finish_then_send(row):
            done = finish(row)
            send_again()
            return done
        monkeypatch.setattr(account_key_change, 'finish_before_order', finish_then_send)
    with app.app_context():
        if side == 'client':
            assert _orders(account_id)[1] == account_key_change.ORDER_OVERTAKEN
        else:
            from types import SimpleNamespace
            monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                                lambda _d: {'provider': SimpleNamespace(id=None, provider_type='manual')})
            with pytest.raises(RuntimeError, match='key'):
                _proxy(account_id).new_order([{'type': 'dns', 'value': 'p.example.com'}])
        assert AcmeClientOrder.query.filter_by(acme_client_account_id=account_id).count() == 0
        assert _keys(account_id) == both


def test_an_order_is_not_kept_when_a_request_sent_meanwhile_had_no_answer(app, auth_client, ca, account, monkeypatch):
    """Nobody is sending any more, and the CA may still take that request."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id)
    ca.how = Answer('', 503)

    def asked_at(when):
        AcmeClientAccount.query.filter_by(id=account_id).update({'key_change_at': when}, synchronize_session=False)
        db.session.commit()

    def unanswered(url, _jws, pass_on):
        if url.endswith('/newOrder'):
            answer = pass_on()
            asked_at(None)
            return answer
    _between(ca, monkeypatch, unanswered)
    with app.app_context():
        client = AcmeClientService(account=_row(account_id))
        asked_at(utc_now() - timedelta(hours=3))
        monkeypatch.setattr(account_key_change, 'finish_before_order', lambda _account: False)
        assert client.create_order(['m.example.com'], 'ops@example.com', challenge_type='http-01')[1] \
            == account_key_change.ORDER_OVERTAKEN
        assert _keys(account_id) == both


def test_dead_orders_however_many_do_not_hold_the_account(app, auth_client, ca, account, monkeypatch):
    account_id = account()
    with app.app_context():
        dead = [_order_row(account_id, ca, at_ca='invalid', is_proxy_order=True) for _ in range(40)]
        gone = _order_row(account_id, ca, is_proxy_order=True)
        gone_url = db.session.get(AcmeClientOrder, gone).order_url
    _between(ca, monkeypatch, lambda url, *_a: NO_ORDER if url == gone_url else None)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert {db.session.get(AcmeClientOrder, n).status for n in (*dead, gone)} == {'invalid'}


@pytest.mark.parametrize('proxy', [False, True], ids=['client', 'proxy'])
@pytest.mark.parametrize('said', [
    Answer('', 404), Answer('<html>Not found</html>', 404), Answer({'error': 'no route'}, 410), Answer({'hello': 1}),
    Answer({'status': 'ok'}), Answer({'status': 'invalid'}), Answer({'status': 'valid'}), PAGE],
    ids=['empty 404', 'page 404', 'json 410', 'no status', 'other status', 'only invalid', 'only valid', 'page'])
def test_an_order_is_over_only_on_the_word_of_the_ca(app, auth_client, ca, account, monkeypatch, said, proxy):
    """Another answer closes no order, and the change waits for it."""
    account_id = account()
    with app.app_context():
        order_id = _order_row(account_id, ca, is_proxy_order=proxy)
    _between(ca, monkeypatch, lambda url, *_a: said if '/order/' in url else None)
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 409 and '1 order(s)' in r.get_json()['message'], r.get_json()
    with app.app_context():
        order = db.session.get(AcmeClientOrder, order_id)
        assert (order.status, order.error_message) == ('pending', None)


@pytest.mark.parametrize('at_ca, proxy', [('invalid', True), ('invalid', False), ('ready', False), ('valid', True)])
def test_orders_read_slowly_are_read_to_the_end_over_several_tries(app, auth_client, ca, account, monkeypatch,
                                                                   at_ca, proxy):
    """What one try has not the time to read counts as awaiting; what it read is not read again."""
    account_id, clock = account(), [0.0]
    with app.app_context():
        for _ in range(5):
            _order_row(account_id, ca, at_ca=at_ca, is_proxy_order=proxy)

    def slow(url, _jws, _on):
        if '/order/' in url:
            clock[0] += account_key_change.READ_FOR_SECONDS / 2
    _between(ca, monkeypatch, slow)
    monkeypatch.setattr(account_key_change, '_clock', lambda: clock[0])
    said = [_change(auth_client, account_id, 'RS256') for _ in range(3)]
    assert [r.status_code for r in said] == [409, 409, 200]
    assert ['3 order(s)' in said[0].get_json()['message'], '1 order(s)' in said[1].get_json()['message']] == [True, True]


@pytest.mark.parametrize('local', ['pending', 'processing', 'validating', 'error'])
def test_an_order_read_ready_is_still_finalized(app, auth_client, ca, account, local):
    account_id = account()
    with app.app_context():
        ok, message, order = _orders(account_id, f'{local}.example.com')
        assert ok, message
        order_id, order.status, order.key_type = order.id, local, 'EC-P256'
        db.session.commit()
    ca.validate_everything()
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert db.session.get(AcmeClientOrder, order_id).status == 'ready'
    r = auth_client.post(f'/api/v2/acme/client/orders/{order_id}/finalize', json={})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        order = db.session.get(AcmeClientOrder, order_id)
        assert order.status == 'issued' and order.certificate_id


@pytest.mark.parametrize('local', ['processing', 'error'])
def test_an_order_whose_request_was_sent_is_not_read_and_gets_its_certificate(app, auth_client, ca, account,
                                                                              monkeypatch, local):
    """UCM asks for a certificate once the CA has validated the order: it awaits no validation."""
    account_id = account()
    with app.app_context():
        ok, message, order = _orders(account_id, f'sent-{local}.example.com')
        assert ok, message
        order.key_type = 'EC-P256'
        db.session.commit()
        ca.validate_everything()
        order_id, order_url = order.id, order.order_url
        client = AcmeClientService(account=_row(account_id))
        with monkeypatch.context() as patch:     # the answer to the request is lost
            def lost(url, _jws, pass_on):
                if '/finalize/' in url:
                    assert pass_on().status_code == 200
                    raise requests.exceptions.ReadTimeout('cut')
            _between(ca, patch, lost)
            assert client.finalize_order(order)[0] is False
        AcmeClientOrder.query.filter_by(id=order_id).update({'status': local})
        db.session.commit()
    ca.seen.clear()
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    assert order_url not in [url for *_, url in ca.seen]
    with app.app_context():
        assert db.session.get(AcmeClientOrder, order_id).status == local     # the status its next step starts from
    r = auth_client.get(f'/api/v2/acme/client/orders/{order_id}/status')
    assert r.status_code == 200 and r.get_json()['data']['status'] == 'issued', r.get_json()


@pytest.mark.parametrize('local', ['processing', 'error'])
def test_an_order_of_ucm_read_valid_keeps_the_status_its_import_starts_from(app, auth_client, ca, account, local):
    """Asked for by a version that kept no request: the interface offers no next step on a valid order."""
    account_id = account()
    with app.app_context():
        order_id = _order_row(account_id, ca, at_ca='valid', status=local)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        order = db.session.get(AcmeClientOrder, order_id)
        assert (order.status, order.certificate_url) == (local, None)


@pytest.mark.parametrize('at_ca', ['ready', 'valid'])
def test_a_proxy_order_read_past_its_validation_still_ends(app, auth_client, ca, account, at_ca):
    """Read ready, it stays pending here, as the proxy expects; read valid, its certificate is found."""
    import base64
    from cryptography.hazmat.primitives.asymmetric import ec
    from tests.test_acme_mldsa_proxy import _csr
    account_id, name, thumbprint = account(), f'{at_ca}.proxy.example.com', f'kc-{at_ca}'
    with app.app_context():
        order_id = _order_row(account_id, ca, at_ca='ready', is_proxy_order=True, client_jwk_thumbprint=thumbprint)
        order = db.session.get(AcmeClientOrder, order_id)
        url = order.upstream_order_url = order.order_url
        order.domains = f'["{name}"]'
        db.session.commit()
    csr = _csr(name, ec.generate_private_key(ec.SECP256R1()))
    ident = url.rsplit('/', 1)[1]
    if at_ca == 'valid':      # the client asked, and has not come back for the answer
        ca.orders[ident]['status'] = 'valid'
        ca.leaves[ident] = ca._issue(base64.urlsafe_b64decode(csr + '=='))
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        proxy, row = _proxy(account_id), db.session.get(AcmeClientOrder, order_id)
        known = f'{ca.BASE}/cert/{ident}'
        assert (row.status, row.certificate_url) == (('pending', None) if at_ca == 'ready' else ('valid', known))
        if at_ca == 'ready':
            pem = '-----BEGIN CERTIFICATE REQUEST-----\n' + base64.b64encode(
                base64.urlsafe_b64decode(csr + '==')).decode() + '\n-----END CERTIFICATE REQUEST-----\n'
            proxy.finalize_order(proxy._proxy_id(url), pem, requester_thumbprint=thumbprint)
        assert proxy.get_order(proxy._proxy_id(url), requester_thumbprint=thumbprint)['status'] == 'valid'
        proxy.get_certificate(proxy._proxy_id(known), requester_thumbprint=thumbprint)
        db.session.expire_all()
        assert db.session.get(AcmeClientOrder, order_id).certificate_id


@pytest.mark.parametrize('at_ca, held', [('pending', True), ('processing', False), ('valid', False)])
def test_a_proxy_order_asked_for_too_soon_still_holds_the_change(app, auth_client, ca, account, at_ca, held):
    """The proxy records the client's request before the CA answers, here orderNotReady."""
    account_id = account()
    with app.app_context():
        order_id = _order_row(account_id, ca, at_ca=at_ca, is_proxy_order=True)
        order = db.session.get(AcmeClientOrder, order_id)
        order.sent_csr = 'the request'
        order.finalize_problem = {'type': f'{ERROR}orderNotReady', 'status': 403, 'csr_refused': False}
        db.session.commit()
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == (409 if held else 200), r.get_json()
    assert not held or '1 order(s)' in r.get_json()['message']


def test_a_deactivated_proxy_order_never_turns_valid(app, auth_client, ca, account):
    """RFC 8555 7.5.2: the order its client gave up gets no certificate through another one's."""
    import json
    account_id = account()
    with app.app_context():
        order_id = _order_row(account_id, ca, at_ca='valid', is_proxy_order=True,
                              deactivated_authz_urls=json.dumps([f'{ca.BASE}/authz/1']))
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert db.session.get(AcmeClientOrder, order_id).status == 'pending'


@pytest.mark.parametrize('at_ca', ['ready', 'invalid'])
def test_an_order_that_moved_on_while_others_were_read_keeps_its_status(app, auth_client, ca, account, monkeypatch,
                                                                        at_ca):
    account_id = account()
    with app.app_context():
        first, second = (_order_row(account_id, ca, at_ca=at_ca) for _ in range(2))
        second_url = db.session.get(AcmeClientOrder, second).order_url

    def moves_on(url, _jws, _on):
        if url == second_url:
            AcmeClientOrder.query.filter_by(id=first).update({'status': 'expired'}, synchronize_session=False)
            db.session.commit()
    _between(ca, monkeypatch, moves_on)
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert [db.session.get(AcmeClientOrder, n).status for n in (first, second)] == ['expired', at_ca]


def test_an_order_that_holds_a_change_left_unfinished_is_told(app, auth_client, ca, account):
    account_id = account()
    both = _staged(app, auth_client, ca, account_id)
    with app.app_context():
        _order_row(account_id, ca)
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 409 and '1 order(s)' in r.get_json()['message'], r.get_json()
    with app.app_context():
        assert _keys(account_id) == both


# ------------------------------------------------------------------ rows and session

def test_an_entry_of_the_same_account_under_another_directory_gets_the_key(app, auth_client, ca, account):
    """A directory has several addresses, an account URL names one account."""
    account_id = account()
    with app.app_context():
        row = _row(account_id)
        twin = AcmeClientAccount(directory_url=f'{row.directory_url}/', label=f'twin {account_id}',
                                 email='o@example.com', account_url=row.account_url, account_key=row.account_key)
        db.session.add(twin)
        db.session.commit()
        twin_id = twin.id
    assert _change(auth_client, account_id, 'RS256').status_code == 200
    with app.app_context():
        assert _keys(twin_id) == _keys(account_id)


@pytest.mark.parametrize('at', [(NEW_ACCOUNT,), (KEY_CHANGE,), (KEY_CHANGE, NEW_ACCOUNT)],
                         ids=['before', 'sending', 'after'])
def test_an_account_deleted_during_its_change(app, auth_client, ca, account, monkeypatch, at):
    account_id, left = account(), list(at)

    def delete_first(url, _jws, pass_on):
        if left and url == left[0]:
            left.pop(0)
            if left:
                assert pass_on().status_code == 200
                return Answer('')       # no account in it: the CA is asked
            AcmeClientAccount.query.filter_by(id=account_id).delete(synchronize_session=False)
            db.session.commit()
    _between(ca, monkeypatch, delete_first)
    r = _change(auth_client, account_id, 'RS256')
    assert r.status_code == 404, r.get_json()


@pytest.mark.parametrize('written', [False, True], ids=['not sent', 'sent to the database'])
@pytest.mark.parametrize('how', ['not received', 'answer lost'])
def test_the_callers_own_changes_are_neither_committed_nor_lost(app, auth_client, ca, account, how, written):
    account_id = account()
    both = _staged(app, auth_client, ca, account_id, how)
    held = both[how == 'answer lost']
    with app.app_context():
        row = _row(account_id)
        label, row.label = row.label, 'changed by the caller'
        if written:
            db.session.flush()
        client = AcmeClientService(account=row)
        assert client._build_jwk(client._get_account_key()) == held       # the key the CA holds
        account_key_change.finish_before_order(row)
        assert row.label == 'changed by the caller'
        db.session.rollback()
        assert _row(account_id).label == label and _keys(account_id) == both
        _works_with_one_key(account_id, ca)


def test_a_change_not_yet_sent_to_the_database_is_not_committed_either(app, auth_client, ca, account):
    account_id = account()
    both = _staged(app, auth_client, ca, account_id, 'answer lost')
    with app.app_context():
        row = _row(account_id)
        label, row.label = row.label, 'changed by the caller'
        assert account_key_change.settle(account_id, finish=True)
        db.session.rollback()
        assert _row(account_id).label == label and _keys(account_id) == both


# ------------------------------------------------------------------ FIPS mode

@needs_mldsa
def test_in_fips_mode_an_unapproved_key_does_not_sign_its_own_change(app, auth_client, ca, account, fips):  # noqa: F811
    account_id = account('ML-DSA-44')
    with app.app_context():
        before = _keys(account_id)
    fips()
    ca.seen.clear()
    for alg in ('ES256', None):
        r = _change(auth_client, account_id, alg)
        assert r.status_code == 400, r.get_json()
        assert 'FIPS' in r.get_json()['message'] and 'new account' in r.get_json()['message']
    assert ca.seen == []
    with app.app_context():
        assert _keys(account_id) == before


@needs_mldsa
def test_fips_mode_gives_up_a_next_key_it_does_not_approve_after_a_day(app, auth_client, ca, account, fips):  # noqa: F811
    """The mode is turned on during the change: the next key cannot be tried, the present one is judged alone."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id, alg='ML-DSA-44')
    fips()
    ca.seen.clear()
    r = _change(auth_client, account_id, 'ES384')
    assert r.status_code == 409, r.get_json()
    assert 'FIPS' in r.get_json()['message'] and 'keeps working' not in r.get_json()['message']
    with app.app_context():
        assert _keys(account_id) == both
        # The request had no answer, nor a time: the day counts from here
        since = _row(account_id).key_change_at
        assert since is not None
        account_key_change.finish_left_changes()
        assert (_keys(account_id), _row(account_id).key_change_at) == (both, since)
        _asked_at(account_id, utc_now() - timedelta(days=2))
    assert _change(auth_client, account_id, 'ES384').status_code == 200
    with app.app_context():
        assert _row(account_id).account_key_algorithm == 'ES384' and len(ca.accounts) == 1
        _works_with_one_key(account_id, ca)
        assert {alg for alg, *_ in ca.seen} == {'ES256', 'ES384'}


@needs_mldsa
@pytest.mark.parametrize('how', ['answer lost', 'not received'])
def test_fips_mode_keeps_the_next_key_without_a_proof_of_the_present_one(app, auth_client, ca, account, fips,  # noqa: F811
                                                                          monkeypatch, how):
    """The CA took the next key, or says nothing: it is the only one left, for when the mode is off."""
    account_id = account()
    both = _staged(app, auth_client, ca, account_id, how, alg='ML-DSA-44')
    with monkeypatch.context() as patch:
        fips()
        if how == 'not received':
            _between(ca, patch, lambda url, jws, _on: GATEWAY if _is_question(url, jws) else None)
        with app.app_context():
            _asked_at(account_id, utc_now() - timedelta(days=9))
            account_key_change.finish_left_changes()
            assert _keys(account_id) == both
    import fips_mode
    monkeypatch.setattr(fips_mode, 'enabled', lambda: False)
    with app.app_context():
        _works_with_one_key(account_id, ca)


@needs_mldsa
@pytest.mark.parametrize('alg', ['ML-DSA-65', 'ES256'])
def test_fips_mode_a_change_left_by_a_key_it_refuses_says_to_add_an_account(app, auth_client, ca, account, fips,  # noqa: F811
                                                                             alg):
    account_id = account('ML-DSA-44')
    _staged(app, auth_client, ca, account_id, alg=alg)
    fips()
    r = _change(auth_client, account_id, 'ES384')
    assert r.status_code == 400 and 'new account' in r.get_json()['message'], r.get_json()


def test_a_cut_request_is_not_taken_for_a_refusal(app, auth_client, ca, account, monkeypatch):
    account_id = account()

    def cut(url, jws, _on):
        if url == KEY_CHANGE or _is_question(url, jws) and KEY_CHANGE in asked:
            asked.append(url)
            raise requests.exceptions.ConnectionError('cut')
    asked = []
    with monkeypatch.context() as patch:
        _between(ca, patch, cut)
        assert _change(auth_client, account_id, 'RS256').status_code == 502
    with app.app_context():
        assert None not in _keys(account_id)

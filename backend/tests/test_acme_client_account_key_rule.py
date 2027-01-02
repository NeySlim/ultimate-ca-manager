"""The whole table of a key change of an ACME CA account: what is stored, what the CA answers to each key, who asks
and when. ``_rule`` says what must be kept; it is written from the rule, not from the code. Each state is the row UCM
itself left, and what the CA made of the request: what it holds in truth must be among the keys kept."""
import json
from datetime import timedelta
from itertools import product

import pytest
import requests
from cryptography.hazmat.primitives import serialization

from models import AcmeClientAccount, AcmeClientOrder, db
from models.generated_key import GeneratedKeyRecord, generated_key_digest
from security.encryption import encrypt_text
from services.acme import account_key_change
from tests.acme_jose_support import ERROR, Answer, StrictCa, unb64u
from tests.test_acme_client_account_key_change import (  # noqa: F401  (fixtures)
    ACCOUNTS, KEY_CHANGE, _change, _jwk, _keys, _next_pass, _orders, _proxy, _row, _rows_leave, account, ca, fips, needs_mldsa)
from utils import key_algorithms
from utils.datetime_utils import utc_now

NEW_ACCOUNT = f'{StrictCa.BASE}/newAccount'
# Nothing under way; UCM stopped before sending; sent and still on its way; taken, the answer lost; refused once;
# come back from a backup, which carries no time. Of 'sent' and 'taken' UCM knows the same: only the CA differs
STATES = ('P alone', 'never sent', 'sent', 'taken', 'refused once', 'restored')
SAID = ('held', 'absent', 'refused', 'silent', 'foreign')
WHO = ('change', 'order', 'task', 'register')
AGES = {'recent': timedelta(hours=3), 'old': timedelta(days=4)}
# What the CA answers to a request of change
REPLIES = ('account', 'conflict here', 'empty 200', 'page 200', 'other key', 'silent', 'rate', 'refused', 'judged',
           'conflict elsewhere')
PROVES, REFUSES = ('account', 'conflict here'), ('refused', 'conflict elsewhere')


def _problem(kind, status=400, **headers):
    return Answer({'type': ERROR + kind, 'detail': kind}, status, headers)


def _after_a_request(reply, refused_before, present, coming):
    """A request signed by P, which the CA holds: N when proved, P alone when N is judged, or refused twice."""
    if reply in PROVES:
        return {coming}
    if reply == 'judged' or reply in REFUSES and refused_before:
        return {present}
    return {present, coming}


def _rule(state, present, coming, who, age, reply):
    """The keys kept: P, N, or M, the key made when the user asks for another one."""
    age = 'recent' if state == 'restored' else age                 # of unknown age: taken for just sent
    if state == 'P alone':
        return _after_a_request(reply, False, 'P', 'M') if who == 'change' and present == 'held' else {'P'}
    if coming == 'held':
        return {'N'}
    if present == 'held':
        if who == 'order':
            return {'P', 'N'}                                      # signs, and asks for nothing
        if who == 'change' and age == 'old':
            return _after_a_request(reply, False, 'P', 'M')        # the user wants a key, the CA holds P
        return _after_a_request(reply, state == 'refused once', 'P', 'N')
    if who == 'register' and present == 'absent' and coming in ('absent', 'refused'):
        return {'N'} if coming == 'absent' else {'P'}              # the user opens an account again
    return {'P', 'N'}


def _in_truth(state, present, coming, age, reply, kept, sent):
    """The key the CA holds in the end, None when it cannot give these answers in this state."""
    if state == 'taken':                                           # replicas may be late, not for days; N suits it
        return 'N' if 'refused' not in (present, coming) and reply != 'judged' and (
            present != 'held' or age == 'recent') else None
    if coming == 'held' or present in ('absent', 'refused'):
        return None
    if sent and reply in PROVES:
        return 'M' if 'M' in kept else 'N'
    return 'N' if state == 'sent' and age == 'recent' and reply != 'judged' else 'P'      # taken after all


class _Stopped(BaseException):
    """The process ends here: no handler runs."""


def _pem(name):
    return key_algorithms.generate(name).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


class _Bench:
    """One account, set to any state, before a CA that says what it is told to."""

    def __init__(self, app, auth_client, ca, account_id, monkeypatch):  # noqa: F811
        self.app, self.http, self.ca, self.id = app, auth_client, ca, account_id
        self.pems = {'P': _pem('ec-p256'), 'N': _pem('ec-p384')}
        self.jwks = {name: _jwk(pem) for name, pem in self.pems.items()}
        (self.url,) = ca.accounts
        self.says, self.reply, self.sent, self.opened, self.left = {}, None, 0, [], {}
        self.pass_on, self.monkeypatch = ca.post, monkeypatch
        monkeypatch.setattr(ca, 'post', self.post)
        with app.app_context():
            db.session.add(GeneratedKeyRecord(public_key_sha256=self._digest()))
            db.session.commit()

    def _digest(self):
        return generated_key_digest(serialization.load_pem_private_key(
            self.pems['N'].encode(), password=None).public_key())

    def _write(self, coming, at, refused_at, url=True):
        with self.app.app_context():
            db.session.rollback()
            AcmeClientOrder.query.filter_by(acme_client_account_id=self.id).delete()
            AcmeClientAccount.query.filter_by(id=self.id).update({
                'account_url': self.url if url else None, 'account_key_algorithm': 'ES256',
                'account_key': encrypt_text(self.pems['P']), 'next_account_key': coming and encrypt_text(coming),
                'key_change_at': at, 'key_change_refused_at': refused_at})
            db.session.commit()

    def _left_by_ucm(self, state):
        """How long ago UCM dates the last request and its refusal, in the row a change just left in *state*."""
        if state in ('P alone', 'restored'):
            return None, None
        self._write(None, None, None)
        self.says, self.reply = {'P': 'held', 'N': 'absent'}, 'refused' if state == 'refused once' else 'silent'
        made = serialization.load_pem_private_key(self.pems['N'].encode(), password=None)

        def stop(*_a):
            raise _Stopped
        with self.monkeypatch.context() as patch:
            patch.setattr(key_algorithms, 'generate', lambda _name: made)
            if state == 'never sent':
                patch.setattr(account_key_change, '_send', stop)
                with pytest.raises(_Stopped):
                    self.act('change')
            else:
                assert self.act('change')[0] == 502
        assert self.kept() == {'P', 'N'}
        with self.app.app_context():
            row, now = _row(self.id), utc_now()
            return tuple(at and now - at for at in (row.key_change_at, row.key_change_refused_at))

    def set(self, state='sent', present='held', coming='absent', age='recent', reply='silent', url=True):
        known = state, self.pems['N']
        if known not in self.left:
            self.left[known] = self._left_by_ucm(state)
        self.says, self.reply, self.sent, self.opened = {'P': present, 'N': coming}, reply, 0, []
        self.ca.accounts = {self.url: self.ca.accounts.get(self.url) or next(iter(self.ca.accounts.values()))}
        self.ca.accounts[self.url].jwk = self.jwks['N' if coming == 'held' else 'P']
        when = utc_now() - AGES[age]
        self._write(None if state == 'P alone' else self.pems['N'], *(ago and when - ago for ago in self.left[known]), url)
        with self.app.app_context():
            GeneratedKeyRecord.query.filter_by(public_key_sha256=self._digest()).update({'created_at': when})
            db.session.commit()
        return self

    def _signer(self, url, jws):
        header = json.loads(unb64u(jws['protected']))
        if 'jwk' in header:
            return next((name for name, jwk in self.jwks.items() if jwk == header['jwk']), 'M')
        return next((name for name, jwk in self.jwks.items()
                     if header['alg'] == {'P': 'ES256', 'N': 'ES384'}[name] and self.ca._signed(header['alg'], jwk, jws)),
                    'M')

    def post(self, url, jws):
        who = self._signer(url, jws)
        if url == KEY_CHANGE:
            self.sent += 1
            return self._on_change(who)
        if url != NEW_ACCOUNT and '/acct/' not in url:
            if self.says.get(who) == 'held':
                return self.pass_on(url, jws)
            return _problem('unauthorized', 403)
        opens = url == NEW_ACCOUNT and 'onlyReturnExisting' not in json.loads(unb64u(jws['payload']))
        says = self.says.get(who, 'absent')
        if says == 'absent' and opens:
            self.opened.append(who)
            self.says[who] = 'elsewhere'
            return Answer({'status': 'valid'}, 201, {'Location': f'{self.url}-{who}'})
        if says == 'silent':
            raise requests.exceptions.ReadTimeout('the CA is slow')
        return {'held': Answer({'status': 'valid'}, 200, {'Location': self.url}),
                'elsewhere': Answer({'status': 'valid'}, 200, {'Location': f'{self.url}-{who}'})
                if url == NEW_ACCOUNT else _problem('unauthorized', 403),
                'absent': _problem('accountDoesNotExist'),
                'refused': _problem('badPublicKey') if who == 'N' else _problem('unauthorized', 403),
                'foreign': Answer('<html>Please sign in</html>')}[says]

    def _on_change(self, who):
        assert who == 'P', 'the present key signs the request'
        if self.reply == 'silent':
            raise requests.exceptions.ReadTimeout('the CA is slow')
        return {'account': Answer({'status': 'valid'}), 'empty 200': Answer(''), 'page 200': Answer('<html>Hi</html>'),
                'other key': Answer({'status': 'valid', 'key': self.jwks['P']}),
                'rate': _problem('rateLimited', 429), 'refused': _problem('unauthorized', 403),
                'judged': _problem('badPublicKey'),
                'conflict here': _problem('malformed', 409, Location=self.url),
                'conflict elsewhere': _problem('malformed', 409, Location=f'{self.url}-9')}[self.reply]

    def act(self, who):
        """What the user is told, when there is one."""
        if who in ('change', 'register'):
            r = self.http.post(f'{ACCOUNTS}/{self.id}/{"change-key" if who == "change" else who}', json={})
            return r.status_code, r.get_json().get('message') or ''
        with self.app.app_context():
            if who == 'order':
                done, message, _order = _orders(self.id)
                return 200 if done else 500, message
            account_key_change.finish_left_changes()
        return None, ''

    def kept(self):
        with self.app.app_context():
            names = [next((n for n, jwk in self.jwks.items() if jwk == key), 'M') for key in _keys(self.id) if key]
        assert len(names) == len(set(names)), names
        return set(names)


@pytest.fixture
def bench(app, auth_client, ca, account, monkeypatch):  # noqa: F811
    return _Bench(app, auth_client, ca, account(), monkeypatch)


@pytest.mark.parametrize('age', AGES)
@pytest.mark.parametrize('who', WHO)
@pytest.mark.parametrize('state', STATES)
def test_the_keys_kept_are_those_of_the_rule(bench, state, who, age):
    wrong, held = [], 0
    for present, coming in product(SAID, SAID):
        for reply in REPLIES if present == 'held' and coming != 'held' else ('silent',):
            bench.set(state, present, coming, age, reply).act(who)
            kept, expected = bench.kept(), _rule(state, present, coming, who, age, reply)
            if kept != expected:
                wrong.append(f'P {present}, N {coming}, request {reply}: {sorted(kept)}, not {sorted(expected)}')
            truth = _in_truth(state, present, coming, age, reply, kept, bench.sent)
            held += truth is not None
            if truth and not bench.opened and truth not in kept:
                wrong.append(f'P {present}, N {coming}, request {reply}: {sorted(kept)}, and the CA holds {truth}')
            if bench.opened and not (who == 'register' and (state == 'P alone' or len(kept) == 1)):
                wrong.append(f'P {present}, N {coming}: another account opened with {bench.opened}')
    assert held and not wrong, f'{len(wrong)} wrong\n' + '\n'.join(wrong)


def test_the_states_of_the_table_differ(bench):
    """UCM stopped before sending dates the request later than one it knows unanswered; a refusal is dated."""
    left = {state: bench.set(state).left[state, bench.pems['N']] for state in STATES}
    lease, soon = account_key_change.LEASE_DURATION, timedelta(minutes=5)
    assert left['never sent'][0] < soon and lease <= left['sent'][0] < lease + soon
    assert left['refused once'][1] < soon and left['sent'][1] is None
    assert left['restored'] == left['P alone'] == (None, None)


def test_refusals_do_not_put_off_the_day_a_request_may_still_be_taken(bench):
    """The CA refuses each new request, while the first had no answer: a day after that one, the user gets another key,
    and two refusals make the next key leave."""
    for way in ('change', 'task'):
        bench.set('sent', 'held', 'absent', 'recent', 'refused')   # 3 hours ago
        _days_pass(bench, timedelta(hours=18))
        bench.act('change')
        assert bench.kept() == {'P', 'N'} and bench.sent
        _days_pass(bench, timedelta(hours=4) if way == 'change' else timedelta(days=2, hours=4))
        assert bench.kept() == ({'P', 'N'} if way == 'change' else {'P'})
        bench.act('change')
        assert bench.kept() == {'P', 'M'}


# ------------------------------------------------------------------ rows of the table that lost an account, or held it

@pytest.mark.parametrize('who', WHO)
def test_a_request_without_an_answer_taken_after_the_present_key_was_recognised(bench, who):
    bench.set('sent', 'held', 'absent', 'recent', 'silent').act(who)
    assert bench.kept() == {'P', 'N'}
    bench.says = {'P': 'absent', 'N': 'held'}
    bench.ca.accounts[bench.url].jwk = bench.jwks['N']
    bench.act('task')
    with bench.app.app_context():
        AcmeClientAccount.query.filter_by(id=bench.id).update({'key_change_at': utc_now() - timedelta(hours=1)})
        db.session.commit()
    assert bench.act('order')[0] == 200 and bench.kept() == {'N'}


@pytest.mark.parametrize('reply', ['page 200', 'empty 200', 'other key'])
def test_a_200_that_is_not_the_account_proves_nothing(bench, reply):
    bench.set('P alone', 'held', 'absent', reply=reply)
    status, message = bench.act('change')
    assert status == 502 and 'keeps working' in message
    assert bench.kept() == {'P', 'M'}


@pytest.mark.parametrize('reply', REFUSES)
@pytest.mark.parametrize('state, who, age', [('P alone', 'change', 'recent'), ('sent', 'task', 'old')])
def test_a_request_taken_then_refused_when_replayed_loses_no_key(bench, state, who, age, reply):
    """The CA took the next key; its answer is the refusal of a second copy, and its replicas still know the
    present key. Only a second refusal, a pass later, makes the next key leave."""
    status, message = bench.set(state, 'held', 'absent', age, reply).act(who)
    assert len(bench.kept()) == 2, message
    assert who == 'task' or (status == 502 and 'once more, within 25 minutes' in message), message
    both = bench.kept()
    bench.act('change')                                            # too soon: the same replicas answer
    assert bench.kept() == both
    with bench.app.app_context():
        _next_pass(bench.id)
    assert bench.kept() == {'P'}


def test_clicks_do_not_put_off_the_end_of_a_refused_key(bench):
    """The pass is counted from the first refusal."""
    bench.set('refused once', 'held', 'absent', 'recent', 'refused')
    for minutes, kept in ((0, {'P', 'N'}), (6, {'P', 'N'}), (12, {'P'})):
        with bench.app.app_context():
            row = _row(bench.id)
            row.key_change_refused_at = row.key_change_refused_at - timedelta(minutes=6) if minutes else utc_now()
            db.session.commit()
        bench.act('change')
        assert bench.kept() == kept, minutes


def test_only_refusals_in_a_row_make_the_next_key_leave(bench):
    """An answer lost since the refusal: the CA may have taken that request."""
    bench.set('refused once', 'held', 'absent', 'recent', 'silent').act('change')
    bench.reply = 'refused'
    bench.act('change')
    assert bench.kept() == {'P', 'N'}


@pytest.mark.parametrize('when', ['asked', 'opening'])
def test_register_when_the_ca_refuses_the_next_key_opens_with_the_present_one(bench, when, monkeypatch):
    """Some CAs judge the key of an account only when they open it."""
    bench.set('sent', 'absent', 'refused' if when == 'asked' else 'absent')
    if when == 'opening':
        answer = bench.ca.post

        def post(url, jws):
            opens = url == NEW_ACCOUNT and 'onlyReturnExisting' not in json.loads(unb64u(jws['payload']))
            return _problem('badPublicKey') if opens and bench._signer(url, jws) == 'N' else answer(url, jws)
        monkeypatch.setattr(bench.ca, 'post', post)
    status, message = bench.act('register')
    assert (status, bench.kept(), bench.opened) == (200, {'P'}, ['P']), message
    with bench.app.app_context():
        assert _row(bench.id).account_url == f'{bench.url}-P'


# ------------------------------------------------------------------ two answers in a row

@pytest.mark.parametrize('later', WHO)
@pytest.mark.parametrize('first', WHO)
@pytest.mark.parametrize('stale', ['held', 'absent'])
def test_a_late_replica_then_an_up_to_date_one(bench, first, later, stale):
    """The CA took N. A replica still knows P, or nothing yet; the one that writes refuses what P signs."""
    bench.set('taken', stale, 'absent', 'recent', 'refused')
    if (first, stale) != ('register', 'absent'):       # there the user opens with N, which finds the account
        bench.act(first)
        assert bench.kept() == {'P', 'N'} and not bench.opened
    bench.says = {'P': 'absent', 'N': 'held'}
    bench.ca.accounts[bench.url].jwk = bench.jwks['N']
    bench.act(later)
    assert bench.kept() == {'N'}


@pytest.mark.parametrize('back', ['P', 'N'])
@pytest.mark.parametrize('age', AGES)
@pytest.mark.parametrize('who', ['change', 'order', 'task'])
def test_a_ca_restored_that_knows_neither_key_then_knows_one_again(bench, who, age, back):
    bench.set('sent', 'absent', 'absent', age)
    status, message = bench.act(who)
    assert bench.kept() == {'P', 'N'} and not bench.opened and not bench.sent
    assert who == 'task' or (status >= 400 and 'Register' in message), (status, message)
    bench.says = {'P': 'absent', 'N': 'absent', back: 'held'}
    bench.ca.accounts[bench.url].jwk = bench.jwks[back]
    assert bench.act('order')[0] == 200
    assert bench.kept() == ({'N'} if back == 'N' else {'P', 'N'})


@pytest.mark.parametrize('named', ['P', 'N'])
def test_a_registration_whose_answer_was_lost_is_found_at_the_next(bench, named, monkeypatch):
    """The account it opened is under another URL: the key that holds it is the one to register with."""
    bench.set('sent', 'absent', 'absent' if named == 'N' else 'refused')
    answer = bench.ca.post

    def lost(url, jws):
        got = answer(url, jws)
        if got.status_code == 201:
            raise requests.exceptions.ReadTimeout('cut')
        return got
    with monkeypatch.context() as patch:
        patch.setattr(bench.ca, 'post', lost)
        assert bench.act('register')[0] == 400
    assert bench.kept() == {'P', 'N'}
    assert bench.act('register')[0] == 200
    assert bench.kept() == {named} and bench.opened == [named]
    with bench.app.app_context():
        assert _row(bench.id).account_url == f'{bench.url}-{named}'


# ------------------------------------------------------------------ the user can always go on

@pytest.mark.parametrize('coming, said', [('absent', 'add another account'), ('silent', 'once the CA answers')])
def test_register_says_what_to_do_of_an_account_the_ca_closed(bench, coming, said):
    status, message = bench.set('sent', 'refused', coming).act('register')
    assert status == 400 and said in message, message


def _days_pass(bench, span):
    """Passes of the task every 20 minutes; the CA never takes the request. The requests sent."""
    before, step = bench.sent, timedelta(minutes=20)
    with bench.app.app_context():
        for _ in range(int(span / step)):
            row = _row(bench.id)
            GeneratedKeyRecord.query.filter_by(public_key_sha256=bench._digest()).update(
                {'created_at': GeneratedKeyRecord.query.filter_by(
                    public_key_sha256=bench._digest()).first().created_at - step})
            row.key_change_at -= step
            if row.key_change_refused_at:
                row.key_change_refused_at -= step
            db.session.commit()
            account_key_change.finish_left_changes()
            if not _row(bench.id).next_account_key:
                break
    return bench.sent - before


@pytest.mark.parametrize('first_click', [timedelta(0), timedelta(hours=15), timedelta(days=5)])
def test_a_ca_that_never_takes_the_request_leaves_the_user_a_way_out(bench, first_click):
    """The task asks again by itself, seldom enough for a day to go by: two days after a click, another key is made."""
    bench.set('sent', 'held', 'absent', 'recent', 'silent')
    with bench.app.app_context():
        GeneratedKeyRecord.query.filter_by(public_key_sha256=bench._digest()).update({'created_at': utc_now()})
        db.session.commit()
    _days_pass(bench, first_click)
    if bench.kept() == {'P', 'N'}:
        status, message = bench.act('change')
        assert status == 502, message
    if bench.kept() == {'P', 'N'}:
        assert 'two days' in message
        _days_pass(bench, timedelta(days=2))
        bench.act('change')
    assert bench.kept() == {'P', 'M'}


def test_the_task_asks_again_soon_then_seldom(bench):
    bench.set('sent', 'held', 'absent', 'recent', 'silent')
    with bench.app.app_context():
        GeneratedKeyRecord.query.filter_by(public_key_sha256=bench._digest()).update({'created_at': utc_now()})
        db.session.commit()
    assert _days_pass(bench, timedelta(hours=1)) == 3
    _days_pass(bench, timedelta(days=1))
    assert _days_pass(bench, timedelta(days=9)) == 3
    assert bench.kept() == {'P', 'N'}


@pytest.mark.parametrize('ago, minutes', [(0, 10), (200, 7), (590, 1), (601, None)])
@pytest.mark.parametrize('side', ['client', 'proxy'])
@pytest.mark.parametrize('coming', ['absent', 'held'])
def test_no_order_opens_at_the_ca_while_a_request_may_be_on_its_way(bench, monkeypatch, side, ago, minutes, coming):
    """It would be lost there, its proof made with a key about to change. The message says how long."""
    from types import SimpleNamespace
    monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                        lambda _d: {'provider': SimpleNamespace(id=None, provider_type='manual')})
    bench.set('sent', 'held' if coming == 'absent' else 'absent', coming)
    with bench.app.app_context():
        AcmeClientAccount.query.filter_by(id=bench.id).update({'key_change_at': utc_now() - timedelta(seconds=ago)})
        db.session.commit()
        if side == 'client':
            done, message, _order = _orders(bench.id)
        else:
            try:
                done, message = bool(_proxy(bench.id).new_order([{'type': 'dns', 'value': 'p.example.com'}])), ''
            except RuntimeError as exc:
                done, message = False, str(exc)
    opens = coming == 'held' or minutes is None                    # the change is over: nothing to wait for
    assert (bool(done), len(bench.ca.orders)) == (opens, int(opens)), message
    assert opens or f'{minutes} minute(s)' in message, message


@pytest.mark.parametrize('coming', ['absent', 'refused'])
def test_the_proxy_opens_no_account_while_the_ca_knows_neither_key(bench, monkeypatch, coming):
    from types import SimpleNamespace
    from services.acme.acme_proxy_service import AcmeProxyService
    monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                        lambda _d: {'provider': SimpleNamespace(id=None, provider_type='manual')})
    bench.set('sent', 'absent', coming)
    with bench.app.app_context():
        with pytest.raises(RuntimeError, match='Register'):
            AcmeProxyService('https://ucm.example/acme/proxy', account_id=bench.id).new_order(
                [{'type': 'dns', 'value': 'p.example.com'}])
    assert bench.kept() == {'P', 'N'} and not bench.opened


@needs_mldsa
@pytest.mark.parametrize('present', SAID)
@pytest.mark.parametrize('who', WHO)
@pytest.mark.parametrize('age', AGES)
def test_fips_mode_turned_on_during_a_change(bench, fips, who, age, present):  # noqa: F811
    """N signs nothing any more: it goes only for the key the user asks for, while the CA holds P."""
    bench.pems['N'] = _pem('ML-DSA-44')
    bench.jwks['N'] = _jwk(bench.pems['N'])
    with bench.app.app_context():
        db.session.add(GeneratedKeyRecord(public_key_sha256=bench._digest()))
        db.session.commit()
    bench.set('sent', present, 'absent', age, 'account')
    fips()
    status, message = bench.act(who)
    if (who, age, present) == ('change', 'old', 'held'):
        assert status == 200 and bench.kept() == {'M'}, message
        return
    assert bench.kept() == {'P', 'N'} and not bench.opened and not bench.sent
    if who == 'change' and present == 'held':
        assert status == 409 and 'FIPS' in message and 'a day after' in message, message
    elif who in ('change', 'register') and present == 'absent':
        assert status >= 400 and 'FIPS' in message and 'add another account' in message, message


def test_one_writer_refuses_to_lose_a_key_without_a_reason(bench):
    bench.set('sent')
    with bench.app.app_context():
        rows = [_row(bench.id)]
        for present, coming in ((bench.pems['N'], None), (bench.pems['P'], None), (None, _pem('ec-p256'))):
            with pytest.raises(RuntimeError):
                account_key_change._store(rows, present, coming, None)
        db.session.rollback()
    assert bench.kept() == {'P', 'N'}


def test_an_order_or_a_preflight_finds_an_account_without_url_and_opens_none(bench):
    for present, coming, kept, opens in (('held', 'absent', {'P', 'N'}, True), ('absent', 'held', {'N'}, True),
                                         ('absent', 'absent', {'P', 'N'}, False)):
        bench.set('sent', present, coming, url=False)
        status, message = bench.act('order')
        assert (status == 200) == opens, message
        assert opens or 'Register' in message
        assert bench.kept() == kept and not bench.opened

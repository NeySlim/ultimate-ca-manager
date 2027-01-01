"""A key change beside an order or beside another change, on two connections: exactly one of them passes."""
import threading

import pytest
from sqlalchemy import text

from models import AcmeClientAccount, AcmeClientOrder, db
from services.acme import account_key_change
from services.acme.acme_client_service import AcmeClientService
from tests.acme_jose_support import StrictCa
from tests.test_acme_client_account_key_change import KEY_CHANGE, Ca, _keys, _works_with_one_key
from tests.test_restore_replace_dependents import target  # noqa: F401  (fixture)


@pytest.fixture
def ca(monkeypatch):
    return Ca(algs=('ES256', 'RS256')).install(monkeypatch)


@pytest.fixture
def account_id(target, ca):  # noqa: F811
    row = AcmeClientAccount(directory_url=f'{StrictCa.BASE}/directory', label='kc', email='ops@example.com')
    db.session.add(row)
    db.session.commit()
    assert AcmeClientService(account=row).register_account('ops@example.com')[0]
    return row.id


class _Runs:
    """Each call on a thread, a session and a connection of its own; its result or what it raised."""

    def __init__(self, app):
        self.app, self.results, self.threads = app, {}, []

    def start(self, name, call):
        def run():
            with self.app.app_context():
                try:
                    self.results[name] = call()
                except Exception as exc:  # noqa: BLE001
                    db.session.rollback()
                    self.results[name] = exc
                finally:
                    db.session.remove()
        thread = threading.Thread(target=run, name=name)
        self.threads.append(thread)
        thread.start()
        return thread

    def end(self):
        for thread in self.threads:
            thread.join(60)
            assert not thread.is_alive(), f'{thread.name} never ended'
        db.session.rollback()
        return self.results


def _change(account_id):
    return lambda: account_key_change.change_key(account_id, 'RS256', username='admin')


def _order(account_id):
    return lambda: AcmeClientService(account=db.session.get(AcmeClientAccount, account_id)).create_order(
        ['race.example.com'], 'ops@example.com', challenge_type='http-01')


def _hold(monkeypatch, name, reached, go, thread):
    """The thread named *thread* stops right after *name*, whatever lock it holds, until *go*."""
    original = getattr(account_key_change, name)

    def held(*args, **kwargs):
        result = original(*args, **kwargs)
        if threading.current_thread().name == thread:
            reached.set()
            assert go.wait(30)
        return result
    monkeypatch.setattr(account_key_change, name, held)


def test_an_order_being_stored_makes_the_change_wait_then_refuse(app, account_id, ca, monkeypatch):
    reached, go, runs = threading.Event(), threading.Event(), _Runs(app)
    _hold(monkeypatch, 'order_may_be_stored', reached, go, 'order')
    before = _keys(account_id)
    db.session.rollback()
    runs.start('order', _order(account_id))
    assert reached.wait(30)
    change = runs.start('change', _change(account_id))
    change.join(1.5)
    assert change.is_alive(), 'the change did not wait for the order'
    go.set()
    results = runs.end()
    assert results['order'][0] is True
    assert isinstance(results['change'], account_key_change.KeyChangeRefused) and results['change'].status == 409
    assert '1 order(s)' in str(results['change'])
    assert _keys(account_id) == before and KEY_CHANGE not in [url for *_, url in ca.seen]


def test_a_change_made_while_an_order_opens_refuses_the_order(app, account_id, ca, monkeypatch):
    opened, go, runs, take = threading.Event(), threading.Event(), _Runs(app), ca.post

    def post(url, jws):
        answer = take(url, jws)
        if url.endswith('/newOrder') and threading.current_thread().name == 'order':
            opened.set()
            assert go.wait(30)
        return answer
    monkeypatch.setattr(ca, 'post', post)
    db.session.rollback()
    runs.start('order', _order(account_id))
    assert opened.wait(30)
    runs.start('change', _change(account_id)).join(60)
    go.set()
    results = runs.end()
    assert results['change'] is None
    assert results['order'] == (False, account_key_change.ORDER_OVERTAKEN, None)
    assert AcmeClientOrder.query.filter_by(acme_client_account_id=account_id).count() == 0
    _works_with_one_key(account_id, ca)


def test_two_changes_at_once_make_one(app, account_id, ca, monkeypatch):
    """Both pass every check, then store the next key together."""
    both, runs, stage = threading.Barrier(2, timeout=30), _Runs(app), account_key_change._stage

    def together(*args):
        both.wait()
        return stage(*args)
    monkeypatch.setattr(account_key_change, '_stage', together)
    db.session.rollback()
    for name in ('first', 'second'):
        runs.start(name, _change(account_id))
    results = runs.end()
    refused = [r for r in results.values() if isinstance(r, account_key_change.KeyChangeRefused)]
    assert len(refused) == 1 and refused[0].status == 409 and list(results.values()).count(None) == 1, results
    assert [url for *_, url in ca.seen].count(KEY_CHANGE) == 1
    _works_with_one_key(account_id, ca)


def test_two_nodes_finishing_the_same_change_agree(app, account_id, ca, monkeypatch):
    ca.how = 'not received'
    with pytest.raises(account_key_change.KeyChangeRefused):
        account_key_change.change_key(account_id, 'RS256')
    ca.how = None
    staged = _keys(account_id)[1]
    both, runs, send = threading.Barrier(2, timeout=30), _Runs(app), account_key_change._send

    def together(*args):
        both.wait()
        return send(*args)
    monkeypatch.setattr(account_key_change, '_send', together)
    db.session.rollback()
    for name in ('first', 'second'):
        runs.start(name, lambda: account_key_change.settle(account_id, finish=True))
    results = runs.end()
    assert not [r for r in results.values() if isinstance(r, Exception)]
    assert _keys(account_id) == (staged, None)
    _works_with_one_key(account_id, ca)


def test_no_lock_is_held_while_the_ca_is_asked(app, account_id, ca, monkeypatch):
    take, free = ca.post, []

    def post(url, jws):
        if url == KEY_CHANGE:
            with db.engine.connect() as other:
                other.execute(text("UPDATE acme_client_accounts SET label = 'kc' WHERE id = :id"), {'id': account_id})
                other.commit()
            free.append(url)
        return take(url, jws)
    monkeypatch.setattr(ca, 'post', post)
    account_key_change.change_key(account_id, 'RS256')
    assert free == [KEY_CHANGE]

"""Two workers of the ACME proxy (two nodes) on one database.

Worker A serves the authorizations of an order; worker B, which shares no process
memory with it, answers both challenges of that order at once. B finds each
challenge's order and authorization in the database, and both challenges end up
recorded on the order row.
"""
import json
import os
import threading
import uuid
from datetime import datetime, timedelta

import pytest

import services.acme.acme_proxy_service as proxy_mod
from models import AcmeClientAccount, AcmeClientOrder, db
from services.acme.acme_proxy_service import AcmeProxyService
from tests.test_acme_proxy_resolution import _Resp, _Upstream, _b64, _order
from utils.datetime_utils import to_naive_utc

_PG_URL = os.environ.get('UCM_TEST_PG_URL')
UPSTREAM = 'https://ca-c1.example'
DIRECTORY_URL = f'{UPSTREAM}/directory'
# Challenges not nested under their authorization (as Pebble names them)
AUTHZ = {name: f'{UPSTREAM}/authZ/{name}' for name in ('a', 'b')}
CHALL = {name: f'{UPSTREAM}/chalZ/{name}' for name in ('a', 'b')}
DOMAIN = {name: f'{name}.multiworker.example' for name in ('a', 'b')}
ACCOUNT = 'c1-multiworker'
_Thread = threading.Thread


@pytest.fixture(autouse=True)
def _drop_orders_created_here(app):
    """Orders a test creates leave with it: a later proxy lookup would read them."""
    with app.app_context():
        floor = db.session.query(db.func.max(AcmeClientOrder.id)).scalar() or 0
    yield
    with app.app_context():
        db.session.rollback()
        AcmeClientOrder.query.filter(AcmeClientOrder.id > floor).delete(synchronize_session=False)
        db.session.commit()


def _authz(name):
    return _Resp({'status': 'pending', 'identifier': {'type': 'dns', 'value': DOMAIN[name]},
                  'challenges': [{'type': 'dns-01', 'url': CHALL[name], 'status': 'pending',
                                  'token': f'tok-{name}'}]})


def _worker():
    """A service instance whose upstream answers only this order's two authorizations."""
    svc = AcmeProxyService('https://ucm.example/acme/proxy')
    svc.upstream_directory_url = DIRECTORY_URL
    # A complete unsaved account: the stored order reads its environment from it.
    svc.account = AcmeClientAccount(directory_url=DIRECTORY_URL, preferred_chain='')
    svc._post_with_account = _Upstream({AUTHZ[n]: (lambda n=n: _authz(n)) for n in AUTHZ})
    svc._get_account_thumbprint = lambda: 'upstream-thumb'
    return svc


def _forget_process_memory():
    """What another node holds: none of this process's caches."""
    for value in vars(proxy_mod).values():
        if isinstance(value, proxy_mod._TtlCache):
            value.clear()


def _scenario(app, monkeypatch):
    started = []

    class _Recorder:
        def __init__(self, target=None, args=(), **_kw):
            started.append(args)
            self.name, self.daemon = '', False

        def start(self):
            pass

    with app.app_context():
        target = _order(account_id=ACCOUNT, domains=json.dumps(list(DOMAIN.values())),
                        upstream_authz_urls=json.dumps(list(AUTHZ.values()))).id
        # Newer orders of the same requester: a blind scan would read their authorizations first
        for n in range(proxy_mod._CHALLENGE_SCAN_LIMIT + 1):
            url = f'{UPSTREAM}/order/decoy-{n}'
            _order(account_id=ACCOUNT, order_url=url, upstream_order_url=url,
                   upstream_authz_urls=json.dumps([f'{UPSTREAM}/authZ/decoy-{n}']))
        db.session.remove()

    monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain', lambda *_a, **_k: None)
    with app.app_context():
        node_a = _worker()
        for name in AUTHZ:
            node_a.get_authz(_b64(AUTHZ[name]), requester_account_id=ACCOUNT)
        db.session.remove()

    _forget_process_memory()
    monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                        lambda *_a, **_k: {'provider': object()})
    monkeypatch.setattr(threading, 'Thread', _Recorder)
    results, both = {}, threading.Barrier(2, timeout=10)

    def respond(name):
        try:
            with app.app_context():
                node_b = _worker()
                both.wait()
                data, _link = node_b.respond_challenge(_b64(CHALL[name]),
                                                       requester_account_id=ACCOUNT)
                results[name] = (data['status'], node_b._post_with_account.calls)
                db.session.remove()
        except Exception as exc:  # noqa: BLE001
            results[name] = repr(exc)

    workers = [_Thread(target=respond, args=(name,)) for name in AUTHZ]
    for w in workers:
        w.start()
    for w in workers:
        w.join(60)

    assert results == {n: ('processing', [AUTHZ[n]]) for n in AUTHZ}, results
    assert sorted((args[1], args[4]) for args in started) == \
        [(CHALL[n], target) for n in sorted(AUTHZ)]
    with app.app_context():
        states = db.session.get(AcmeClientOrder, target).challenges_dict
        db.session.remove()
    assert {url: state['status'] for url, state in states.items()} == \
        {CHALL[n]: 'initiated' for n in AUTHZ}


def test_two_workers_on_sqlite(app, monkeypatch, tmp_path):
    from tests.test_backup_cross_installation import _bound_to

    with _bound_to(app, f"sqlite:///{tmp_path / 'proxy.db'}"):
        _scenario(app, monkeypatch)


@pytest.mark.postgres
@pytest.mark.skipif(not _PG_URL, reason='UCM_TEST_PG_URL not set')
def test_two_workers_on_postgresql(app, monkeypatch):
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

    with _a_schema_of_our_own(f'proxy_workers_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        _scenario(app, monkeypatch)


def test_a_link_another_worker_recorded_first_keeps_the_callers_work(app, monkeypatch):
    """Two workers serving one authorization record the same link: the loser's insert is
    refused, and only that insert is undone, not what its request had pending."""
    from sqlalchemy.orm import Query
    from models import AcmeProxyChallengeLink, SystemConfig

    links = proxy_mod._challenge_order_cache
    key = f'race-{uuid.uuid4().hex}'
    marker = f'proxy-race-{uuid.uuid4().hex[:8]}'
    with app.app_context():
        order = _order(upstream_authz_urls=json.dumps([AUTHZ['a']]))
        db.session.add(AcmeProxyChallengeLink(key_sha256=links._digest(key), order_id=order.id,
                                              identifier='race.multiworker.example',
                                              authz_url=AUTHZ['a']))
        db.session.commit()
        db.session.add(SystemConfig(key=marker, value='pending work of the request'))
        # The other worker's row lands between this worker's delete and insert
        monkeypatch.setattr(Query, 'delete', lambda self, **kw: 0)
        links.put(key, (order.id, 'race.multiworker.example', AUTHZ['a']))
        monkeypatch.undo()
        db.session.commit()
        db.session.expire_all()
        assert SystemConfig.query.filter_by(key=marker).count() == 1
        assert links.get(key) == (order.id, 'race.multiworker.example', AUTHZ['a'])
        SystemConfig.query.filter_by(key=marker).delete()
        db.session.commit()


# --- An 'initiated' flag whose automation died (restart, rolling update, lost node) ---

def _recording_threads(monkeypatch):
    started = []

    class _Recorder:
        def __init__(self, target=None, args=(), **_kw):
            started.append(args)
            self.name, self.daemon = '', False

        def start(self):
            pass

    monkeypatch.setattr(threading, 'Thread', _Recorder)
    monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                        lambda *_a, **_k: {'provider': object()})
    return started


def _flagged_order(started_at, *, account=ACCOUNT):
    order = _order(account_id=account, order_url=f'{UPSTREAM}/order/{uuid.uuid4().hex[:8]}',
                   domains=json.dumps([DOMAIN['a']]), upstream_authz_urls=json.dumps([AUTHZ['a']]))
    order.set_challenges_dict({CHALL['a']: {'status': 'initiated', 'started_at': started_at.isoformat()}})
    db.session.commit()
    return order.id


def _lease():
    return timedelta(seconds=proxy_mod._initiated_lease_seconds())


def _stuck_scenario(app, monkeypatch, now):
    started = _recording_threads(monkeypatch)
    with app.app_context():
        stale = _flagged_order(now - _lease() - timedelta(minutes=1))
        _forget_process_memory()
        _worker().get_authz(_b64(AUTHZ['a']), requester_account_id=ACCOUNT)
        assert [(args[1], args[4]) for args in started] == [(CHALL['a'], stale)]
        state = db.session.get(AcmeClientOrder, stale).challenges_dict[CHALL['a']]
        assert state['status'] == 'initiated'
        # Stored in UTC with its Z
        assert state['started_at'].endswith('Z')
        assert abs(to_naive_utc(datetime.fromisoformat(state['started_at'])) - now) < timedelta(minutes=1)
        db.session.remove()


def _live_scenario(app, monkeypatch, now):
    started = _recording_threads(monkeypatch)
    with app.app_context():
        _flagged_order(now - _lease() + timedelta(minutes=1))
        _forget_process_memory()
        node = _worker()
        node.get_authz(_b64(AUTHZ['a']), requester_account_id=ACCOUNT)
        data, _link = node.respond_challenge(_b64(CHALL['a']), requester_account_id=ACCOUNT)
        assert data['status'] == 'processing'
        assert started == []
        db.session.remove()


def _sibling_scenario(app, monkeypatch, now):
    """The dead flag sits on another account's order sharing the upstream authorization."""
    started = _recording_threads(monkeypatch)
    with app.app_context():
        _flagged_order(now - _lease() - timedelta(minutes=1), account='c1-other')
        mine = _order(account_id=ACCOUNT, order_url=f'{UPSTREAM}/order/{uuid.uuid4().hex[:8]}',
                      domains=json.dumps([DOMAIN['a']]), upstream_authz_urls=json.dumps([AUTHZ['a']])).id
        _forget_process_memory()
        node = _worker()
        data, _link = node.respond_challenge(_b64(CHALL['a']), requester_account_id=ACCOUNT)
        assert data['status'] == 'processing'
        assert [(args[1], args[4]) for args in started] == [(CHALL['a'], mine)]
        db.session.remove()


@pytest.mark.parametrize('scenario', [_stuck_scenario, _live_scenario, _sibling_scenario])
def test_an_initiated_flag_is_a_lease_on_sqlite(app, monkeypatch, tmp_path, scenario):
    from tests.test_backup_cross_installation import _bound_to
    from utils.datetime_utils import utc_now

    with _bound_to(app, f"sqlite:///{tmp_path / 'proxy.db'}"):
        scenario(app, monkeypatch, utc_now())


@pytest.mark.postgres
@pytest.mark.skipif(not _PG_URL, reason='UCM_TEST_PG_URL not set')
@pytest.mark.parametrize('scenario', [_stuck_scenario, _live_scenario, _sibling_scenario])
def test_an_initiated_flag_is_a_lease_on_the_postgresql_clock_in_ha(app, monkeypatch, scenario):
    """In HA the lease is read and written on the server clock: this node's runs a day late."""
    from sqlalchemy import text
    from tests.test_backup_cross_installation import _bound_to
    from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own
    import utils.datetime_utils as clock
    from utils import ha

    monkeypatch.setattr(ha, 'ha_enabled', lambda: True)
    with _a_schema_of_our_own(f'proxy_lease_{uuid.uuid4().hex[:6]}') as url, \
            _bound_to(app, url, is_postgresql=True):
        with app.app_context():
            server_now = db.session.execute(text("SELECT clock_timestamp() AT TIME ZONE 'UTC'")).scalar()
            db.session.remove()
        late = clock.utc_now
        monkeypatch.setattr(clock, 'utc_now', lambda: late() - timedelta(days=1))
        monkeypatch.setattr(proxy_mod, 'utc_now', clock.utc_now)
        scenario(app, monkeypatch, server_now)

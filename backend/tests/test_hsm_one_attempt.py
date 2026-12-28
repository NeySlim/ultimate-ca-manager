"""One refused PIN, one attempt: whatever the number of requests, processes or nodes that need the module
at that moment (services/hsm/provider_guard.py). On SQLite and on PostgreSQL, where nodes also share it."""
import multiprocessing
import threading
import time
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from flask import Flask
from sqlalchemy import event, text

from models import AuditLog, HsmProvider, db
from services.hsm import HsmService, module_lane, provider_guard
from services.hsm.base_provider import HsmCredentialsRefused, HsmError
from utils.datetime_utils import utc_now
from tests.hsm_module_support import ask_ocsp, hsm_ca, issue, module, needs_module  # noqa: F401

pytestmark = [needs_module, pytest.mark.usefixtures('drop_new_config_rows', 'drop_new_cas_and_certificates')]


@pytest.fixture(autouse=True)
def _fresh_lanes():
    module_lane.forget()
    yield
    module_lane.forget()


@pytest.fixture
def refused(auth_client, module):  # noqa: F811
    """(provider id, CA) whose PIN the token no longer takes; each login lasts long enough to overlap."""
    provider_id, ca = hsm_ca(auth_client, module)
    _change_pin(module)
    return provider_id, ca


def _change_pin(module):  # noqa: F811
    module.change_pin('9999')
    module.slow('C_Login', 0.3)
    module.before = module.logins()


@pytest.fixture
def shared(app, module, tmp_path, monkeypatch):  # noqa: F811
    """(application, provider id): the same refusal on a database several connections use. The session's
    SQLite is one connection in memory: there, an application of its own on a file."""
    with app.app_context():
        postgres = db.engine.dialect.name == 'postgresql'
    application = app
    if not postgres:
        application = Flask('one-attempt')
        application.config.update(SQLALCHEMY_DATABASE_URI=f'sqlite:///{tmp_path / "shared.db"}', TESTING=True,
                                  SQLALCHEMY_ENGINE_OPTIONS={'connect_args': {'timeout': 10}})
        db.init_app(application)
        monkeypatch.setattr(provider_guard.Config, 'DATA_DIR', tmp_path)
    with application.app_context():
        if not postgres:
            db.create_all()
        provider = HsmProvider(name=f'shared-{uuid.uuid4().hex[:8]}', type='pkcs11')
        provider.set_config(module.config())
        db.session.add(provider)
        db.session.commit()
        provider_id = provider.id
    _change_pin(module)
    yield application, provider_id
    with application.app_context():
        db.session.delete(db.session.get(HsmProvider, provider_id))
        db.session.commit()
        if not postgres:
            db.engine.dispose()


def _state(auth_client, provider_id):
    return auth_client.get(f'/api/v2/hsm/providers/{provider_id}').get_json()['data']


def _side_by_side(work, count):
    threads = [threading.Thread(target=work, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)


def _use(application, provider_id):
    """What one use of the module comes to: 'in', or the cause of its failure."""
    with application.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        try:
            provider_guard.run(provider, HsmService._get_provider_instance(provider), lambda hsm: None)
            return 'in'
        except HsmError as e:
            return e.cause


def _suspensions(application, provider_id):
    with application.app_context():
        return AuditLog.query.filter_by(action='hsm_provider_suspended', resource_id=str(provider_id)).count()


def test_callers_at_the_same_moment_make_one_attempt(module, shared):  # noqa: F811
    seen = []
    _side_by_side(lambda _i: seen.append(_use(*shared)), 6)
    assert sorted(seen) == ['credentials_refused'] + ['suspended'] * 5
    assert module.logins() == module.before + 1
    assert _suspensions(*shared) == 1


@pytest.mark.postgres
def test_requests_at_the_same_moment_make_one_attempt(app, auth_client, module, refused):  # noqa: F811
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('one connection serves every request of the SQLite session')
    provider_id, ca = refused
    seen = []
    _side_by_side(lambda _i: seen.append(ask_ocsp(app, app.test_client(), ca['id'])), 6)
    assert seen == ['TRY_LATER'] * 6
    assert module.logins() == module.before + 1
    assert _state(auth_client, provider_id)['suspended'] is True


def test_two_retries_at_the_same_moment_make_one_attempt(module, shared):  # noqa: F811
    application, provider_id = shared
    _use(*shared)
    reasons, saw = [], threading.Barrier(2)
    real = provider_guard.suspension

    def suspension(provider):
        since = real(provider)
        saw.wait(10)  # both administrators saw the same suspension
        return since

    def retry(_i):
        with application.app_context():
            reasons.append(HsmService.test_provider(provider_id, retry=True)['reason'])
    with patch.object(provider_guard, 'suspension', suspension):
        _side_by_side(retry, 2)
    assert sorted(reasons) == ['credentials_refused', 'suspended']
    assert module.logins() == module.before + 2


def _another_process(application, provider_id, ready, go, out):
    module_lane.forget()
    with application.app_context():
        db.engine.dispose(close=False)
    ready.set()
    go.wait(20)
    try:
        out.put(_use(application, provider_id))
    except BaseException as e:
        out.put(repr(e))


def _processes(application, provider_id, count):
    context = multiprocessing.get_context('fork')
    go, out = context.Event(), context.Queue()
    ready = [context.Event() for _ in range(count)]
    children = [context.Process(target=_another_process, args=(application, provider_id, r, go, out)) for r in ready]
    for child in children:
        child.start()
    assert all([r.wait(20) for r in ready])
    go.set()
    seen = sorted(out.get(timeout=30) for _ in children)
    for child in children:
        child.join(20)
    return seen


def test_processes_at_the_same_moment_make_one_attempt(module, shared):  # noqa: F811
    """The web worker and the scheduler each have their own lane."""
    assert _processes(*shared, 3) == ['credentials_refused', 'suspended', 'suspended']
    assert module.logins() == module.before + 1
    assert _suspensions(*shared) == 1


def test_a_refusal_is_known_before_the_transaction_of_its_caller_ends(module, shared):  # noqa: F811
    """The row waits for the caller's transaction; another process does not wait for the row."""
    application, provider_id = shared
    with application.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        provider.created_by = None
        HsmService._lock_provider(provider_id)
        with pytest.raises(HsmCredentialsRefused):
            provider_guard.run(provider, HsmService._get_provider_instance(provider), lambda hsm: None)
        assert db.session().in_transaction()
        assert _processes(application, provider_id, 1) == ['suspended']
        db.session.rollback()
        assert db.session.get(HsmProvider, provider_id).suspended
    assert module.logins() == module.before + 1
    assert _suspensions(*shared) == 1


def test_a_refusal_whose_caller_died_reaches_the_row(module, shared, monkeypatch):  # noqa: F811
    application, provider_id = shared
    with application.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        provider_guard._Use(provider).mark(utc_now() - timedelta(minutes=5))
    assert _use(*shared) == 'suspended'
    assert module.logins() == module.before
    with application.app_context():
        assert db.session.get(HsmProvider, provider_id).suspended
    assert _suspensions(*shared) == 1
    assert _use(*shared) == 'suspended' and _suspensions(*shared) == 1


def _node(monkeypatch, directory):
    """This process as another node of the cluster: its own lanes, its own files."""
    from config.settings import Config
    directory.mkdir(exist_ok=True)
    monkeypatch.setattr(Config, 'DATA_DIR', directory)
    module_lane.forget()


@pytest.fixture
def cluster(app, monkeypatch):
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('high availability needs PostgreSQL')
    monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: True)


@pytest.mark.postgres
def test_nodes_share_a_refusal_and_its_end(app, auth_client, module, refused, cluster, monkeypatch, tmp_path):  # noqa: F811
    provider_id, ca = refused
    path = f'/api/v2/hsm/providers/{provider_id}'
    for name in ('a', 'b'):
        _node(monkeypatch, tmp_path / name)
        assert ask_ocsp(app, app.test_client(), ca['id']) == 'TRY_LATER'
    assert module.logins() == module.before + 1
    module.change_pin('1234')
    before = module.logins()
    _node(monkeypatch, tmp_path / 'b')
    assert auth_client.post(f'{path}/retry').status_code == 200
    # The node that met the refusal does not hold on to it
    for name in ('a', 'b'):
        _node(monkeypatch, tmp_path / name)
        assert ask_ocsp(app, app.test_client(), ca['id']) == 'SUCCESSFUL'
    assert _state(auth_client, provider_id)['suspended'] is False
    assert module.logins() == before + 3


@pytest.mark.postgres
def test_nodes_log_in_one_after_the_other(module, shared, cluster, monkeypatch, tmp_path):  # noqa: F811
    """Without the file locks of a shared disk: the database alone orders them."""
    from contextlib import nullcontext
    monkeypatch.setattr(provider_guard, 'process_lock', lambda *a, **kw: nullcontext())
    monkeypatch.setattr(provider_guard._Use, 'mark', lambda self, since: None)
    assert _processes(*shared, 3) == ['credentials_refused', 'suspended', 'suspended']
    assert module.logins() == module.before + 1


@pytest.mark.postgres
def test_other_nodes_know_before_the_transaction_of_the_caller_ends(module, shared, cluster, monkeypatch):  # noqa: F811
    monkeypatch.setattr(provider_guard._Use, 'mark', lambda self, since: None)  # a file is one node's
    application, provider_id = shared
    with application.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        db.session.add(HsmProvider(name=f'written-{uuid.uuid4().hex[:8]}', type='pkcs11', config='{}'))
        db.session.flush()  # a transaction that wrote is kept; one that only read ends before the module is asked
        with pytest.raises(HsmCredentialsRefused):
            provider_guard.run(provider, HsmService._get_provider_instance(provider), lambda hsm: None)
        assert _processes(application, provider_id, 1) == ['suspended']
        assert db.session().in_transaction()
        db.session.rollback()
    assert module.logins() == module.before + 1
    assert _suspensions(*shared) == 1


@pytest.mark.postgres
def test_a_caller_that_locked_the_provider_is_not_waited_for(module, shared, cluster):  # noqa: F811
    application, provider_id = shared
    with application.app_context():
        provider = HsmProvider.query.filter_by(id=provider_id).with_for_update().one()
        began = time.monotonic()
        with pytest.raises(HsmCredentialsRefused):
            provider_guard.run(provider, HsmService._get_provider_instance(provider), lambda hsm: None)
        assert time.monotonic() - began < 10, 'the lock it would wait for is its own'
        db.session.rollback()
    assert _processes(application, provider_id, 1) == ['suspended']
    assert _suspensions(*shared) == 1


# ---------------------------------------------------------------- the database fails as the module refuses

def _as_it_refuses(monkeypatch, act):
    """*act* runs once the module has refused the PIN, before anything of it is noted."""
    from services.hsm.pkcs11_provider import Pkcs11Provider
    real = Pkcs11Provider.connect

    def connect(self):
        try:
            return real(self)
        except HsmCredentialsRefused:
            act()
            raise
    monkeypatch.setattr(Pkcs11Provider, 'connect', connect)


def test_a_refusal_is_noted_when_no_connection_is_left(module, shared, monkeypatch):  # noqa: F811
    from sqlalchemy.exc import TimeoutError as NoneLeft
    application, _provider_id = shared
    with application.app_context():
        engine = db.engine
    monkeypatch.setattr(engine.pool, '_timeout', 0.3)
    held = []

    def exhaust():
        try:
            while len(held) < 100:
                held.append(engine.connect())
        except NoneLeft:
            pass
    _as_it_refuses(monkeypatch, exhaust)
    try:
        assert _use(*shared) == 'credentials_refused'
        assert 0 < len(held) < 100
    finally:
        for connection in held:
            connection.close()
    module_lane.forget()
    assert _use(*shared) == 'suspended'
    assert module.logins() == module.before + 1


def _cut(application, provider_id):
    """PostgreSQL ends the connection that holds the login turn."""
    with application.app_context(), db.engine.connect() as other:
        ended = other.execute(text(
            "SELECT pg_terminate_backend(pid, 5000) FROM pg_locks WHERE locktype = 'advisory' AND granted "
            "AND classid = :a AND objid = :b"), {'a': provider_guard._CLUSTER_LOCK, 'b': provider_id}).scalars().all()
        assert ended == [True]


@pytest.mark.postgres
def test_a_refusal_is_noted_when_the_connection_of_the_turn_is_cut(module, shared, cluster, monkeypatch,  # noqa: F811
                                                                   tmp_path):
    _as_it_refuses(monkeypatch, lambda: _cut(*shared))
    assert _use(*shared) == 'credentials_refused'
    _node(monkeypatch, tmp_path / 'another')
    assert _use(*shared) == 'suspended'
    assert module.logins() == module.before + 1
    assert _suspensions(*shared) == 1


@pytest.mark.postgres
def test_a_refusal_counts_as_shared_once_it_is_committed(module, shared, cluster, monkeypatch, tmp_path):  # noqa: F811
    """The connection is cut between the statement and its commit: the row does not hold it."""
    cut = []

    def after(connection, cursor, statement, *_args):
        if statement.startswith('UPDATE hsm_providers') and not cut:
            cut.append(1)
            _cut(*shared)
    with shared[0].app_context(), provider_guard._cluster_connection() as connection:
        engine = connection.engine
    event.listen(engine, 'after_cursor_execute', after)
    try:
        assert _use(*shared) == 'credentials_refused' and cut
    finally:
        event.remove(engine, 'after_cursor_execute', after)
    _node(monkeypatch, tmp_path / 'another')
    assert _use(*shared) == 'suspended'
    assert module.logins() == module.before + 1


def test_a_refused_retry_is_not_retried_from_the_same_suspension(module, shared, monkeypatch):  # noqa: F811
    """The database misses the second refusal: the file alone tells it from the first."""
    application, provider_id = shared
    _use(*shared)
    with application.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        since = provider_guard.suspension(provider)
        with monkeypatch.context() as broken:
            broken.setattr(provider_guard._Use, '_record_suspension', lambda *a, **kw: None)
            causes = []
            for _ in range(2):
                with pytest.raises(HsmError) as refusal:
                    provider_guard.run(provider, HsmService._get_provider_instance(provider), lambda hsm: None,
                                       retry_of=since)
                causes.append(refusal.value.cause)
    assert causes == ['credentials_refused', 'suspended']
    assert module.logins() == module.before + 2


@pytest.mark.postgres
def test_a_node_drops_its_file_once_the_row_says_it(module, shared, cluster):  # noqa: F811
    application, provider_id = shared
    with application.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        provider_guard._Use(provider).mark(utc_now())
        provider.failure_cause, provider.failing_since = 'credentials_refused', utc_now()
        db.session.commit()
    assert _use(*shared) == 'suspended'
    assert not provider_guard._marker(provider_id).exists() and module.logins() == module.before

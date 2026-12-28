"""Many callers of one module: a remote service serves them side by side, a slow one in turn, and none of
them keeps a database connection while it waits. On SQLite and on PostgreSQL."""
import threading
import time
import uuid

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from flask import Flask
from sqlalchemy import event, text

from models import AuditLog, HsmKey, HsmProvider, db
from services.hsm import HsmService, module_lane, provider_guard
from services.hsm.base_provider import (
    BaseHsmProvider, HsmBusy, HsmConnectionError, HsmCredentialsRefused, HsmError, HsmTimeout)
from services.hsm.openbao_provider import OpenBaoProvider

KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.public_key().public_bytes(serialization.Encoding.PEM,
                                    serialization.PublicFormat.SubjectPublicKeyInfo).decode()
POOL = 3


class Service(BaseHsmProvider):
    """A key service a round trip away: what each call takes, and what it answers, is the test's."""
    NATIVE_CALLS = False
    PARALLEL_CALLS = OpenBaoProvider.PARALLEL_CALLS
    COUNTS_REFUSALS = OpenBaoProvider.COUNTS_REFUSALS
    login = work = 0.0
    refuse_login = refuse_work = silent = None

    @classmethod
    def reset(cls):
        cls.login = cls.work = 0.0
        cls.refuse_login = cls.refuse_work = cls.silent = None
        cls.logins, cls.works, cls.let_go = [], [], threading.Event()

    def connect(self):
        began = time.monotonic()
        time.sleep(self.login)
        self.logins.append((began, time.monotonic()))
        if self.refuse_login:
            raise self.refuse_login
        return True

    def disconnect(self):
        pass

    def _worked(self, answer):
        time.sleep(self.work)
        if self.silent:
            self.let_go.wait(20)
        self.works.append(time.monotonic())
        if self.refuse_work:
            raise self.refuse_work
        return answer

    def sign(self, key_identifier, data, algorithm=None, hash_algorithm=None, padding=None):
        return self._worked(KEY.sign(data, ec.ECDSA(hashes.SHA256())))

    def test_connection(self):
        self.connect()
        return {'success': True, 'message': 'Connected'}

    def list_keys(self):
        return self._worked([])

    def generate_key(self, label, algorithm, purpose='signing', extractable=False):
        from services.hsm.base_provider import HsmKeyInfo
        return self._worked(HsmKeyInfo(label, label, algorithm, 'asymmetric', purpose, PEM))

    def get_public_key(self, key_identifier):
        return PEM

    def delete_key(self, key_identifier):
        return True


@pytest.fixture(autouse=True)
def _service(monkeypatch):
    monkeypatch.setitem(HsmService._provider_registry, 'openbao', Service)
    Service.reset()
    module_lane.forget()
    yield
    Service.let_go.set()
    module_lane.forget()


@pytest.fixture
def stand(app, tmp_path, monkeypatch):
    """(application, key id) on a pool of POOL connections, as a server has one."""
    with app.app_context():
        engine = db.engine
        url = engine.url.render_as_string(hide_password=False) if engine.dialect.name == 'postgresql' else None
    application = Flask('side-by-side')
    application.config.update(
        SQLALCHEMY_DATABASE_URI=url or f'sqlite:///{tmp_path / "side.db"}', TESTING=True,
        SQLALCHEMY_ENGINE_OPTIONS={'pool_size': POOL, 'max_overflow': 0, 'pool_timeout': 4})
    db.init_app(application)
    monkeypatch.setattr(provider_guard.Config, 'DATA_DIR', tmp_path)
    with application.app_context():
        if url is None:
            db.create_all()
        provider = HsmProvider(name=f'side-{uuid.uuid4().hex[:8]}', type='openbao')
        provider.set_config({'url': 'https://bao.example.test', 'token': 't'})
        db.session.add(provider)
        db.session.flush()
        key = HsmKey(provider_id=provider.id, key_identifier='k', label='k', algorithm='EC-P256',
                     key_type='asymmetric', purpose='signing', public_key_pem=PEM)
        db.session.add(key)
        db.session.commit()
        ids = provider.id, key.id
    yield application, ids[1]
    Service.let_go.set()
    with application.app_context():
        db.session.delete(db.session.get(HsmProvider, ids[0]))
        db.session.commit()
        db.engine.dispose()


def _sign(stand):
    application, key_id = stand
    with application.app_context():
        try:
            return len(HsmService.sign(key_id, b'tbs', 'EC-P256', hash_algorithm='sha256')) and 'signed'
        except HsmError as e:
            return e.cause


def _together(stand, count, work=_sign):
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(work(stand))) for _ in range(count)]
    began = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return seen, time.monotonic() - began


def _provider(stand):
    return db.session.get(HsmKey, stand[1]).provider


def test_a_remote_service_serves_its_callers_side_by_side(stand):
    Service.login, Service.work = 0.2, 0.2
    assert _sign(stand) == 'signed'
    seen, took = _together(stand, 30)
    assert seen == ['signed'] * 30
    assert took < 2, 'one login after the other would take 6 s'


def test_only_the_first_login_of_a_process_is_waited_for(stand):
    Service.login = 0.3
    seen, took = _together(stand, 12)
    assert seen == ['signed'] * 12
    first, *others = sorted(Service.logins)
    assert all(began >= first[1] for began, _ended in others)
    assert took < 1.5


def test_another_configuration_is_a_first_login_again(stand):
    _sign(stand)
    with stand[0].app_context():
        provider = _provider(stand)
        provider.set_config({'url': 'https://bao.example.test', 'token': 'another'})
        db.session.commit()
    Service.login = 0.3
    Service.logins.clear()
    _together(stand, 6)
    first, *others = sorted(Service.logins)
    assert all(began >= first[1] for began, _ended in others)


@pytest.mark.parametrize('where', ['refuse_login', 'refuse_work'])
def test_a_refusal_met_side_by_side_suspends_once(stand, where):
    _sign(stand)
    Service.login = Service.work = 0.2
    setattr(Service, where, HsmCredentialsRefused('dead'))
    seen, _took = _together(stand, 8)
    assert set(seen) <= {'credentials_refused', 'suspended'} and 'credentials_refused' in seen
    Service.logins.clear()
    assert _sign(stand) == 'suspended' and Service.logins == []
    with stand[0].app_context():
        provider = _provider(stand)
        assert provider.suspended
        assert AuditLog.query.filter_by(action='hsm_provider_suspended', resource_id=str(provider.id)).count() == 1


def test_callers_that_wait_keep_no_connection(stand):
    """Ten times what the pool holds, and the pages of UCM still read the database."""
    Service.login, Service.work = 0.1, 1.0
    _sign(stand)
    reads, over = [], []

    def read():
        while not over:
            began = time.monotonic()
            with stand[0].app_context():
                db.session.execute(text('SELECT 1')).scalar()
            reads.append(time.monotonic() - began)
            time.sleep(0.02)
    reader = threading.Thread(target=read)
    reader.start()
    seen, took = _together(stand, POOL * 10)
    over.append(1)
    reader.join(10)
    assert seen == ['signed'] * (POOL * 10)
    assert took < 4 and max(reads) < 0.8


def test_nor_does_one_whose_place_is_taken(stand, monkeypatch):
    """A module that takes one call at a time: the others wait for their place without a connection."""
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    Service.work = 0.3
    checked = []

    def look():
        time.sleep(0.8)
        with stand[0].app_context():
            checked.append(db.engine.pool.checkedout())
    looking = threading.Thread(target=look)
    looking.start()
    seen, _took = _together(stand, 8)
    looking.join(10)
    assert seen == ['signed'] * 8
    assert checked == [0]


def test_what_a_caller_has_loaded_and_is_about_to_store_survives(stand):
    with stand[0].app_context():
        provider = _provider(stand)
        pending = HsmKey(provider_id=provider.id, key_identifier='new', label='new', algorithm='EC-P256',
                         key_type='asymmetric', purpose='signing')
        with db.session.no_autoflush:
            db.session.add(pending)
            provider.certification = 'other'
            queries = []
            event.listen(db.engine, 'before_cursor_execute', lambda *a: queries.append(a[2]))
            HsmService.sign(stand[1], b'tbs', 'EC-P256', hash_algorithm='sha256')
            before = len(queries)
            assert provider.name and pending in db.session.new
            assert len(queries) == before, 'nothing expired'
        db.session.commit()
    with stand[0].app_context():
        assert HsmKey.query.filter_by(provider_id=_provider(stand).id).count() == 2
        assert _provider(stand).certification == 'other'


@pytest.mark.parametrize('end, kept', [('commit', 'other'), ('rollback', None)])
def test_a_transaction_that_wrote_is_kept_whole(stand, end, kept):
    with stand[0].app_context():
        provider = _provider(stand)
        provider.certification = 'other'
        db.session.flush()
        HsmService.sign(stand[1], b'tbs', 'EC-P256', hash_algorithm='sha256')
        getattr(db.session, end)()
    with stand[0].app_context():
        assert _provider(stand).certification == kept


def test_few_transactions_that_wrote_wait_for_a_place(stand, monkeypatch):
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    monkeypatch.setattr(module_lane, 'HOLDING_MAX', 1)
    lane = module_lane.Lane(1, native=False)
    slot = lane.take('m', 5)
    waiting = threading.Thread(target=lambda: lane.give(lane.take('m', 5, holding=True)))
    waiting.start()
    time.sleep(0.1)
    began = time.monotonic()
    with pytest.raises(HsmBusy):
        lane.take('m', 5, holding=True)
    assert time.monotonic() - began < 1, 'told at once'
    free = threading.Thread(target=lambda: lane.give(lane.take('m', 5)))
    free.start()
    time.sleep(0.1)
    lane.give(slot)
    for thread in (waiting, free):
        thread.join(5)
        assert not thread.is_alive()


@pytest.mark.postgres
@pytest.mark.parametrize('statement, kept', [
    ('SELECT 1', False), ('SELECT id FROM hsm_providers FOR UPDATE', True),
    ('SELECT id FROM hsm_providers FOR SHARE', True), ('SELECT pg_advisory_xact_lock(4242)', True)])
def test_a_transaction_that_locks_is_kept(stand, statement, kept):
    from utils.db_transaction import release_connection
    with stand[0].app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('SQLite has no row lock')
        db.session.execute(text(statement)).all()
        assert release_connection() is not kept
        assert db.session().in_transaction() is kept


def test_a_savepoint_or_a_staged_entry_keeps_the_transaction(stand):
    from utils.db_transaction import release_connection
    with stand[0].app_context():
        db.session.execute(text('SELECT 1')).scalar()
        db.session.info['staged'] = ['an entry']
        assert release_connection() is False
        db.session.info.pop('staged')
        with db.session.begin_nested():
            assert release_connection() is False
        db.session.rollback()
        assert release_connection() is True


# ---------------------------------------------------------------- what is said and written

def test_a_key_made_too_late_is_not_said_missing(stand, monkeypatch):
    """The key may be there once the module answers: a second one would double it."""
    monkeypatch.setattr(provider_guard, 'LONG_CALL', 1)
    Service.silent = True
    with stand[0].app_context():
        provider = _provider(stand)
        provider.set_config({'url': 'https://bao.example.test', 'token': 't', 'call_timeout': 1})
        db.session.commit()
        with pytest.raises(HsmTimeout) as unsettled:
            HsmService.generate_key(provider.id, 'slow', 'EC-P256')
        said = provider_guard.sentence(unsettled.value)
        assert unsettled.value.cause == 'timeout' and 'sync the keys before you try again' in said
        # The next one meets the outage, not a key in the making
        with pytest.raises(HsmTimeout) as outage:
            HsmService.generate_key(provider.id, 'slow', 'EC-P256')
        assert 'sync' not in provider_guard.sentence(outage.value)


def test_a_test_that_found_the_module_busy_says_nothing_of_it(stand, monkeypatch):
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    monkeypatch.setattr(module_lane, 'WAITING_MAX', 0)
    with stand[0].app_context():
        assert HsmService.test_provider(_provider(stand).id)['success']
        tested = _provider(stand).last_tested_at
    Service.work = 1.5
    signing = threading.Thread(target=_sign, args=(stand,))
    signing.start()
    time.sleep(0.5)
    with stand[0].app_context():
        result = HsmService.test_provider(_provider(stand).id)
        assert result == {'success': False, 'message': result['message'], 'reason': 'busy'}
    with stand[0].app_context():
        provider = _provider(stand)
        assert provider.status == 'connected' and provider.error_message is None
        assert provider.last_tested_at == tested
    signing.join(10)


def test_a_corrected_address_owes_nothing_to_the_outage_of_the_old_one(stand, monkeypatch):
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)  # and the call the old one still holds
    Service.silent = True
    with stand[0].app_context():
        provider = _provider(stand)
        provider.set_config({'url': 'https://old.example.test', 'token': 't', 'call_timeout': 1})
        db.session.commit()
        assert _sign(stand) == 'timeout'
        began = time.monotonic()
        assert _sign(stand) == 'timeout' and time.monotonic() - began < 0.5
        Service.silent = None
        HsmService.update_provider(provider.id, config={'url': 'https://new.example.test', 'token': '***'})
    assert _sign(stand) == 'signed'
    assert len(module_lane._lanes) == 1


def test_nor_does_a_corrected_token_on_the_same_library(stand, monkeypatch):
    """Providers of one PKCS#11 library share its outage, but not a provider and its own past."""
    monkeypatch.setattr(Service, 'lane_key', property(lambda self: ('pkcs11', '/lib/p11.so')))
    monkeypatch.setattr(module_lane, 'SLOW_AFTER', 0)
    Service.refuse_login = HsmConnectionError('no such token')
    assert _sign(stand) == 'unreachable'
    Service.refuse_login = None
    assert _sign(stand) == 'unreachable', 'the pause'
    with stand[0].app_context():
        HsmService.update_provider(_provider(stand).id, config={
            'url': 'https://bao.example.test', 'token': '***', 'mount_path': 'right'})
    assert _sign(stand) == 'signed'


def test_a_deleted_provider_leaves_no_lane(stand):
    _sign(stand)
    with stand[0].app_context():
        twin = HsmProvider(name=f'twin-{uuid.uuid4().hex[:6]}', type='openbao')
        twin.set_config({'url': 'https://twin.example.test', 'token': 't'})
        db.session.add(twin)
        db.session.commit()
        provider_guard.run(twin, HsmService._get_provider_instance(twin), lambda hsm: None)
        assert len(module_lane._lanes) == 2
        HsmService.delete_provider(twin.id)
    assert len(module_lane._lanes) == 1


# ---------------------------------------------------------------- one attempt per refused PIN

@pytest.mark.parametrize('cluster', [False, True])
@pytest.mark.parametrize('answer', ['refused', 'accepted'])
def test_a_login_nobody_waits_for_any_more_keeps_its_turn(stand, monkeypatch, tmp_path, cluster, answer):
    """The module still reads the PIN: until it has answered, no other process nor node tries the same."""
    with stand[0].app_context():
        if cluster and db.engine.dialect.name != 'postgresql':
            pytest.skip('a cluster runs on PostgreSQL')
        provider = _provider(stand)
        provider.set_config({'url': 'https://bao.example.test', 'token': 't', 'call_timeout': 1})
        db.session.commit()
        url = db.engine.url
    if cluster:
        import services.scheduler_leader
        monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: True)
        monkeypatch.setattr(services.scheduler_leader, 'application_url', lambda: url)
    monkeypatch.setattr(Service, 'COUNTS_REFUSALS', True)
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    asked, let_go = [], threading.Event()

    def connect(self):
        asked.append(1)
        if len(asked) == 1:
            let_go.wait(20)
            if answer == 'refused':
                raise HsmCredentialsRefused('wrong PIN')
        return True
    monkeypatch.setattr(Service, 'connect', connect)
    outcome = []

    def caller():
        if cluster:  # each caller on a node of its own: the database alone orders them
            directory = tmp_path / f'node-{len(outcome)}'
            directory.mkdir()
            monkeypatch.setattr(provider_guard.Config, 'DATA_DIR', directory)
        outcome.append(_sign(stand))
    for _ in range(2):
        thread = threading.Thread(target=caller)
        thread.start()
        thread.join(20)
        module_lane.forget()  # another process knows nothing of this one's lane
    assert outcome == ['timeout', 'busy'] and len(asked) == 1
    let_go.set()
    deadline = time.monotonic() + 10
    expected = 'suspended' if answer == 'refused' else 'signed'
    while time.monotonic() < deadline:
        thread = threading.Thread(target=caller)
        thread.start()
        thread.join(20)
        if outcome[-1] != 'busy':
            break
    assert outcome[-1] == expected
    assert len(asked) == (1 if answer == 'refused' else 2)

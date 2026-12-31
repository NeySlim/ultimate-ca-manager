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
from utils.datetime_utils import utc_now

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
        cls.inside = []  # one entry per call that reached the module's work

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
        self.inside.append(1)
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

    @classmethod
    def erases_too(cls, key_identifier, config, other_identifier, other_config):
        return key_identifier == other_identifier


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
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return seen


def _until(condition):
    """Waits for a state the threads reach on their own, however slow the machine."""
    deadline = time.monotonic() + 20
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert condition()


def _peak(spans):
    """How many of the ``(began, ended)`` ran at once: counted, never timed, so a slow machine passes too."""
    return max(sum(began <= start < ended for began, ended in spans) for start, _ended in spans)


def _lane():
    lane, = module_lane._lanes.values()
    return lane


@pytest.fixture
def waits(monkeypatch):
    """One entry per caller that waited for a place in a lane."""
    seen = []

    class Slot(module_lane._Slot):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            granted, wait = self.granted, self.granted.wait
            granted.wait = lambda *a: (self in seen or seen.append(self)) or wait(*a)
    monkeypatch.setattr(module_lane, '_Slot', Slot)
    return seen


def _provider(stand):
    return db.session.get(HsmKey, stand[1]).provider


def test_a_remote_service_serves_its_callers_side_by_side(stand):
    Service.login, Service.work = 0.2, 0.2
    assert _sign(stand) == 'signed'
    Service.logins.clear()
    assert _together(stand, 30) == ['signed'] * 30
    assert _peak(Service.logins) >= 4, 'the logins wait for one another'


def test_only_the_first_login_of_a_process_is_waited_for(stand):
    Service.login = 0.3
    assert _together(stand, 12) == ['signed'] * 12
    first, *others = sorted(Service.logins)
    assert all(began >= first[1] for began, _ended in others)
    assert _peak(others) >= 4, 'the logins that follow wait for one another'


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
    seen = _together(stand, 8)
    assert set(seen) <= {'credentials_refused', 'suspended'} and 'credentials_refused' in seen
    Service.logins.clear()
    assert _sign(stand) == 'suspended' and Service.logins == []
    with stand[0].app_context():
        provider = _provider(stand)
        assert provider.suspended
        assert AuditLog.query.filter_by(action='hsm_provider_suspended', resource_id=str(provider.id)).count() == 1


def _held_connections(stand, count):
    """What the pool has given out while *count* callers are at the module or wait for a place there; then the
    answers of the callers, let go."""
    Service.silent = True  # each call stays at the module until it is let go
    seen = []
    calling = threading.Thread(target=lambda: seen.extend(_together(stand, count)))
    calling.start()
    at_once = min(count, Service.PARALLEL_CALLS)
    _until(lambda: module_lane._lanes and len(Service.inside) == at_once
           and len(_lane()._waiting) == count - at_once)
    with stand[0].app_context():
        held = db.engine.pool.checkedout()
        db.session.execute(text('SELECT 1')).scalar()  # a page of UCM still reads the database
    Service.let_go.set()
    calling.join(30)
    return held, seen


def test_callers_that_wait_keep_no_connection(stand):
    """Ten times what the pool holds, and the pages of UCM still read the database."""
    _sign(stand)
    Service.inside.clear()
    assert _held_connections(stand, POOL * 10) == (0, ['signed'] * (POOL * 10))


def test_nor_does_one_whose_place_is_taken(stand, monkeypatch):
    """A module that takes one call at a time: the others wait for their place without a connection."""
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    assert _held_connections(stand, 8) == (0, ['signed'] * 8)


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


def test_few_transactions_that_wrote_wait_for_a_place(stand, monkeypatch, waits):
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    monkeypatch.setattr(module_lane, 'HOLDING_MAX', 1)
    lane = module_lane.Lane(1, native=False)
    slot = lane.take('m', 5)
    waiting = threading.Thread(target=lambda: lane.give(lane.take('m', 5, holding=True)))
    waiting.start()
    _until(lambda: len(waits) == 1)
    with pytest.raises(HsmBusy):
        lane.take('m', 5, holding=True)
    assert len(waits) == 1, 'told at once'
    free = threading.Thread(target=lambda: lane.give(lane.take('m', 5)))
    free.start()
    _until(lambda: len(waits) == 2)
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
    Service.silent = True
    signing = threading.Thread(target=_sign, args=(stand,))
    signing.start()
    _until(lambda: Service.inside)
    with stand[0].app_context():
        result = HsmService.test_provider(_provider(stand).id)
        assert result == {'success': False, 'message': result['message'], 'reason': 'busy'}
    with stand[0].app_context():
        provider = _provider(stand)
        assert provider.status == 'connected' and provider.error_message is None
        assert provider.last_tested_at == tested
    Service.let_go.set()
    signing.join(10)


def test_a_corrected_address_owes_nothing_to_the_outage_of_the_old_one(stand, monkeypatch, waits):
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)  # and the call the old one still holds
    Service.silent = True
    with stand[0].app_context():
        provider = _provider(stand)
        provider.set_config({'url': 'https://old.example.test', 'token': 't', 'call_timeout': 1})
        db.session.commit()
        assert _sign(stand) == 'timeout'
        assert _sign(stand) == 'timeout' and waits == [] and len(Service.logins) == 1, 'told at once'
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


@pytest.fixture(params=['processes', 'nodes'])
def apart(request, stand, monkeypatch, tmp_path):
    """``ask()``: one signature by a process, or a node, that shares nothing but the database with the one
    before. The module counts refusals and gives a call 1 s."""
    nodes = request.param == 'nodes'
    with stand[0].app_context():
        if nodes and db.engine.dialect.name != 'postgresql':
            pytest.skip('a cluster runs on PostgreSQL')
        provider = _provider(stand)
        provider.set_config({'url': 'https://bao.example.test', 'token': 't', 'call_timeout': 1})
        db.session.commit()
        url = db.engine.url
    if nodes:
        import services.scheduler_leader
        monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: True)
        monkeypatch.setattr(services.scheduler_leader, 'application_url', lambda: url)
    monkeypatch.setattr(Service, 'COUNTS_REFUSALS', True)
    monkeypatch.setattr(Service, 'PARALLEL_CALLS', 1)
    count = []

    def ask():
        count.append(1)
        if nodes:
            directory = tmp_path / f'node-{len(count)}'
            directory.mkdir()
            monkeypatch.setattr(provider_guard.Config, 'DATA_DIR', directory)
        module_lane.forget()
        seen = []
        thread = threading.Thread(target=lambda: seen.append(_sign(stand)))
        thread.start()
        thread.join(20)
        return seen[0]
    return ask


def _answers(monkeypatch, *answers):
    """What each login meets in turn: 'in', 'refused', or an event it waits for before 'in' or 'refused'."""
    left = list(answers)

    def connect(self):
        self.logins.append(1)
        answer = left.pop(0) if left else 'in'
        if isinstance(answer, tuple):
            answer[0].wait(20)
            answer = answer[1]
        if answer == 'refused':
            raise HsmCredentialsRefused('wrong PIN')
        return True
    monkeypatch.setattr(Service, 'connect', connect)


def test_a_module_that_took_the_pin_is_left_to_the_others(stand, apart, monkeypatch):
    """The login of one node never returns: the others, who reach the module, go on."""
    _answers(monkeypatch, 'in', (Service.let_go, 'in'))
    assert apart() == 'signed'
    assert apart() == 'timeout'
    assert [apart() for _ in range(3)] == ['signed'] * 3
    assert len(Service.logins) == 5


def test_nor_does_its_late_refusal_go_unheard(stand, apart, monkeypatch):
    let_go = threading.Event()
    _answers(monkeypatch, 'in', (let_go, 'refused'))
    assert [apart(), apart()] == ['signed', 'timeout']
    let_go.set()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with stand[0].app_context():
            if _provider(stand).suspended:
                break
        time.sleep(0.05)
    assert apart() == 'suspended' and len(Service.logins) == 2


def test_a_pin_refused_since_it_was_taken_holds_its_turn_again(stand, apart, monkeypatch):
    _answers(monkeypatch, 'in', 'refused', (Service.let_go, 'in'))
    assert [apart(), apart()] == ['signed', 'credentials_refused']
    with stand[0].app_context():
        provider = _provider(stand)
        provider.failure_cause = provider.failing_since = None  # a retry on its way
        provider_guard._marker(provider.id).unlink(missing_ok=True)
        db.session.commit()
    assert [apart(), apart()] == ['timeout', 'busy']


def test_what_the_module_took_is_written_once(stand, apart):
    apart()
    with stand[0].app_context():
        provider = _provider(stand)
        digest, edited = provider.accepted_config, provider.updated_at
        assert digest and digest == provider_guard._Use(provider).digest
        queries = []
        event.listen(db.engine, 'before_cursor_execute', lambda *a: queries.append(a[2]))
        assert _sign(stand) == 'signed'
        assert not [q for q in queries if q.startswith('UPDATE')]
        assert provider.updated_at == edited
        assert AuditLog.query.filter_by(resource_type='hsm_provider', resource_id=str(provider.id)).count() == 0


def test_a_retry_that_succeeds_is_what_the_module_took(stand, apart, monkeypatch):
    _answers(monkeypatch, 'refused', 'in', (Service.let_go, 'in'))
    assert apart() == 'credentials_refused'
    with stand[0].app_context():
        assert HsmService.test_provider(_provider(stand).id, retry=True)['success']
    assert [apart(), apart()] == ['timeout', 'signed']


def test_a_retry_holds_its_turn_whatever_the_row_missed(stand, apart, monkeypatch):
    """The refusal is on disk alone, the row still names the PIN as accepted."""
    _answers(monkeypatch, 'in', (Service.let_go, 'in'))
    assert apart() == 'signed'
    with stand[0].app_context():
        provider = _provider(stand)
        provider_guard._Use(provider).mark(utc_now())
        module_lane.forget()
        with pytest.raises(HsmTimeout):
            provider_guard.run(provider, HsmService._get_provider_instance(provider), lambda hsm: None,
                               retry_of=provider_guard.suspension(provider))
        provider_guard._marker(provider.id).unlink()
    assert apart() == 'busy'


def test_a_refusal_is_noted_though_no_node_can_be_asked_for_its_turn(stand, monkeypatch):
    from sqlalchemy.exc import OperationalError
    assert _sign(stand) == 'signed'
    monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: True)

    def gone():
        raise OperationalError('connect', {}, Exception('gone'))
    monkeypatch.setattr(provider_guard, '_cluster_connection', gone)
    Service.refuse_work = HsmCredentialsRefused('dead')
    assert _sign(stand) == 'credentials_refused'
    monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: False)
    Service.logins.clear()
    assert _sign(stand) == 'suspended' and Service.logins == []


def test_a_node_keeps_no_file_of_a_refusal_the_row_holds(stand):
    with stand[0].app_context():
        provider = _provider(stand)
        provider.failure_cause, provider.failing_since = 'credentials_refused', utc_now()
        db.session.commit()
        use = provider_guard._Use(provider)
        with db.engine.connect() as held:
            use.suspend(held, None)
        assert use.marked() is None
        assert AuditLog.query.filter_by(action='hsm_provider_suspended', resource_id=str(use.id)).count() == 0


def test_a_refusal_the_row_waits_for_is_recorded_once(stand):
    with stand[0].app_context():
        provider = _provider(stand)
        provider.certification = 'other'
        db.session.flush()  # the row is written once this transaction ends
        use = provider_guard._Use(provider)
        use.suspend(None, None)
        since = use.marked()
        use.suspend(None, None)
        assert use.marked() == since
        db.session.rollback()
        assert provider.suspended
        assert AuditLog.query.filter_by(action='hsm_provider_suspended', resource_id=str(use.id)).count() == 1


def test_what_the_module_took_erases_no_refusal_met_meanwhile(stand, monkeypatch):
    monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: True)
    with stand[0].app_context():
        use = provider_guard._Use(_provider(stand))
        use.mark(utc_now())
        use.taken()
        db.session.rollback()  # it is written once the transaction ends
        assert _provider(stand).accepted_config == use.digest and use.marked()

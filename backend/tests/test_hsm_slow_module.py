"""A module that does not answer holds up neither UCM nor the calls that follow, and what it answers
too late reaches nobody (services/hsm/module_lane.py)."""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from services.hsm import module_lane
from services.hsm.base_provider import HsmBusy, HsmConnectionError, HsmTimeout
from services.hsm.module_lane import Lane
from tests.hsm_module_support import ask_ocsp, hsm_ca, issue, module, needs_module  # noqa: F401

BACKEND = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- the lane alone

@pytest.fixture
def lane():
    return Lane(1, native=True)


def _hold(lane, seconds, name='held'):
    """A call of *seconds* made by another caller, already running."""
    started = threading.Event()

    def work():
        started.set()
        time.sleep(seconds)

    def caller():
        slot = lane.take(name, 10)
        try:
            lane.run(slot, work, 10)
        finally:
            lane.give(slot)
    thread = threading.Thread(target=caller, daemon=True)
    thread.start()
    started.wait(5)
    return thread


def _through(lane, work=lambda: 'done', seconds=5.0, **take):
    slot = lane.take('m', seconds, **take)
    try:
        return lane.run(slot, work, seconds)
    finally:
        if not lane.lost(slot):
            lane.give(slot)


def test_calls_follow_each_other(lane):
    order = []
    held = _hold(lane, 0.3)
    threads = []
    for i in range(5):
        threads.append(threading.Thread(target=lambda i=i: _through(lane, lambda: order.append(i))))
        threads[-1].start()
        time.sleep(0.02)
    for thread in threads + [held]:
        thread.join(5)
    assert order == [0, 1, 2, 3, 4]


def test_what_the_work_raises_reaches_the_caller(lane):
    def work():
        raise HsmConnectionError('gone')
    with pytest.raises(HsmConnectionError, match='gone'):
        _through(lane, work)
    assert _through(lane) == 'done'


def test_a_call_past_its_time_is_left_and_the_next_ones_fail_at_once(lane):
    let_go = threading.Event()
    answers = []
    slot = lane.take('m', 5)
    began = time.monotonic()
    with pytest.raises(HsmTimeout):
        lane.run(slot, lambda: let_go.wait(10) and 'late', 0.2, late=lambda value, error: answers.append(value))
    assert 0.2 <= time.monotonic() - began < 1
    assert lane.lost(slot)
    # Cryptoki has one call at a time here: even an administrator's waits for that one to end
    for manual in (False, True):
        began = time.monotonic()
        with pytest.raises(HsmTimeout, match='still holds'):
            lane.take('m', 5, manual=manual)
        assert time.monotonic() - began < 0.1
    assert answers == []
    let_go.set()
    deadline = time.monotonic() + 5
    while lane.lost(slot) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert answers == ['late']
    assert _through(lane) == 'done'


def test_an_outage_is_probed_by_one_call_later_and_later(lane, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(module_lane.time, 'monotonic', lambda: clock[0])
    waits = []
    for _ in range(6):
        lane.failed(HsmTimeout)
        lane.failed(HsmTimeout)  # its neighbour, in the same outage
        with pytest.raises(HsmTimeout):
            lane.take('m', 5)
        lane.give(lane.take('m', 5, manual=True))  # an administrator's test does not wait
        waits.append(lane._retry_at - clock[0])
        clock[0] = lane._retry_at
        probe = lane.take('m', 5)
        with pytest.raises(HsmTimeout, match='another call is trying it'):
            lane.take('m', 5)
        lane.give(probe)
    assert waits == [30, 60, 120, 240, 300, 300]
    lane.worked()
    lane.give(lane.take('m', 5))


def test_few_callers_wait_behind_a_call_that_drags_on(lane, monkeypatch):
    monkeypatch.setattr(module_lane, 'SLOW_AFTER', 0.3)
    held = _hold(lane, 1.5)
    outcome = []

    def caller():
        try:
            outcome.append(_through(lane))
        except HsmBusy:
            outcome.append('busy')
    began = time.monotonic()
    threads = [threading.Thread(target=caller) for _ in range(12)]
    for thread in threads:
        thread.start()
    while outcome.count('busy') < 10 and time.monotonic() - began < 5:
        time.sleep(0.01)
    assert time.monotonic() - began < 1.2, 'told while the call was still running'
    for thread in threads + [held]:
        thread.join(5)
    assert sorted(outcome) == ['busy'] * 10 + ['done'] * 2


def test_one_slow_call_beside_others_that_flow_turns_nobody_away(monkeypatch):
    monkeypatch.setattr(module_lane, 'SLOW_AFTER', 0.2)
    lane = Lane(2, native=True)
    held = _hold(lane, 1)
    time.sleep(0.4)
    outcome = []
    threads = [threading.Thread(target=lambda: outcome.append(_through(lane, lambda: time.sleep(0.05) or 'done')))
               for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads + [held]:
        thread.join(5)
    assert outcome == ['done'] * 6


def test_a_waiter_gives_up_at_its_own_limit(lane):
    held = _hold(lane, 1)
    with pytest.raises(HsmBusy):
        lane.take('m', 0.2)
    held.join(5)
    assert _through(lane) == 'done'


# ---------------------------------------------------------------- a module that sleeps in C

GEVENT = r'''
from gevent import monkey
monkey.patch_all()
import json, sys, threading, time
sys.path.insert(0, sys.argv[1])
config = json.loads(sys.argv[2])
control = sys.argv[3]
from services.hsm.base_provider import HsmTimeout
from services.hsm.module_lane import lane_for
from services.hsm.pkcs11_provider import Pkcs11Provider

hsm = Pkcs11Provider(config)
lane = lane_for(hsm, 1)
gaps, stop = [0.0], []

def beat():
    last = time.monotonic()
    while not stop:
        time.sleep(0.01)
        now = time.monotonic()
        gaps.append(now - last)
        last = now
beating = threading.Thread(target=beat)
beating.start()

def through(work, seconds):
    slot = lane.take('m', seconds)
    try:
        lane.run(slot, hsm.connect, seconds)
        return lane.run(slot, work, seconds)
    finally:
        if not lane.lost(slot):
            lane.run(slot, hsm.disconnect, seconds)
            lane.give(slot)

key = through(lambda: hsm.generate_key('gevent', 'EC-P256').key_identifier, 10)
open(control + '/C_Sign', 'w').write('1.5')
gaps.clear()
signed = len(through(lambda: hsm.sign(key, b'tbs', hash_algorithm='sha256'), 10))
answered = max(gaps)
gaps.clear()
began = time.monotonic()
try:
    through(lambda: hsm.sign(key, b'tbs', hash_algorithm='sha256'), 0.4)
    ended = None
except HsmTimeout:
    ended = time.monotonic() - began
refused = []
for _ in range(20):
    try:
        lane.take('m', 5)
    except HsmTimeout as e:
        refused.append(str(e))
left = max(gaps)
deadline = time.monotonic() + 10
while lane._lost and time.monotonic() < deadline:
    time.sleep(0.05)
held = time.monotonic() - began
open(control + '/C_Sign', 'w').write('0')
hsm.disconnect()
again = len(through(lambda: hsm.sign(key, b'tbs', hash_algorithm='sha256'), 10))
stop.append(1)
beating.join()
print(json.dumps({'signed': signed, 'answered': answered, 'ended': ended, 'refused': len(refused), 'left': left,
                  'held': held, 'again': again}))
'''


@needs_module
def test_the_web_worker_goes_on_while_the_module_sleeps(module):  # noqa: F811
    """Under gevent, monkey-patched as gunicorn runs UCM: the other greenlets never wait for the C call."""
    import os
    out = subprocess.run([sys.executable, '-c', GEVENT, str(BACKEND), json.dumps(module.config()),
                          str(module.control)], capture_output=True, text=True, timeout=60,
                         env={**os.environ, **module.env})
    assert out.returncode == 0, out.stderr[-3000:]
    seen = json.loads(out.stdout.strip().splitlines()[-1])
    assert seen['signed'] == seen['again'] == 64
    assert seen['answered'] < 0.5 and seen['left'] < 0.5, seen
    assert 0.4 <= seen['ended'] < 1.2 and seen['refused'] == 20
    assert seen['held'] < 8
    assert module.overlaps() == 0


@needs_module
@pytest.mark.usefixtures('drop_new_config_rows', 'drop_new_cas_and_certificates')
class TestUcm:

    @pytest.fixture(autouse=True)
    def _fresh_lanes(self):
        module_lane.forget()
        yield
        module_lane.forget()

    @staticmethod
    def _until_free(provider_id):
        lane = next(iter(module_lane._lanes.values()))
        deadline = time.monotonic() + 10
        while lane._lost and time.monotonic() < deadline:
            time.sleep(0.02)

    @pytest.mark.parametrize('function', ['C_OpenSession', 'C_Login', 'C_Sign'])
    def test_an_outage_is_short_said_and_ended_by_a_test(self, app, auth_client, client, module, function):  # noqa: F811
        provider_id, ca = hsm_ca(auth_client, module, call_timeout=1)
        path = f'/api/v2/hsm/providers/{provider_id}'
        module.slow(function, 3)
        began = time.monotonic()
        assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
        assert 1 <= time.monotonic() - began < 2.5
        began = time.monotonic()
        for _ in range(5):
            assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
        r = issue(auth_client, ca['id'])
        assert r.status_code == 503 and r.get_json()['details']['cause'] == 'timeout'
        assert time.monotonic() - began < 1
        provider = auth_client.get(path).get_json()['data']
        assert provider['failure_cause'] == 'timeout' and provider['status'] == 'error'
        assert provider['suspended'] is False and provider['failing_since']
        module.quick()
        self._until_free(provider_id)
        # The module answers again: its next automatic attempt is due in 30 s, an administrator's now
        assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
        assert auth_client.post(f'{path}/test').status_code == 200
        provider = auth_client.get(path).get_json()['data']
        assert provider['failure_cause'] is None and provider['status'] == 'connected'
        assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'
        assert module.overlaps() == 0

    def test_the_next_attempt_alone_ends_the_outage(self, app, auth_client, client, module, monkeypatch):  # noqa: F811
        monkeypatch.setattr(module_lane, 'BACKOFF_FIRST', 0)
        provider_id, ca = hsm_ca(auth_client, module, call_timeout=1)
        module.slow('C_Sign', 2)
        assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
        module.quick()
        self._until_free(provider_id)
        assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'
        provider = auth_client.get(f'/api/v2/hsm/providers/{provider_id}').get_json()['data']
        assert provider['failure_cause'] is None and provider['status'] == 'connected'

    def test_a_software_authority_does_not_notice(self, app, auth_client, client, module, create_ca):  # noqa: F811
        _provider_id, ca = hsm_ca(auth_client, module, call_timeout=2)
        soft = create_ca('Software beside a slow module')
        module.slow('C_Sign', 2)
        slow = threading.Thread(target=lambda: ask_ocsp(app, app.test_client(), ca['id']))
        slow.start()
        time.sleep(0.3)
        began = time.monotonic()
        assert issue(auth_client, soft['id']).status_code == 201
        assert time.monotonic() - began < 1.5
        slow.join(10)

    def test_a_pin_refused_too_late_still_suspends(self, app, auth_client, client, module):  # noqa: F811
        provider_id, ca = hsm_ca(auth_client, module, call_timeout=1)
        module.change_pin('9999')
        before = module.logins()
        module.slow('C_Login', 2)
        assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
        module.quick()
        self._until_free(provider_id)
        time.sleep(0.2)
        module_lane.forget()  # whatever the lane would still hold back
        provider = auth_client.get(f'/api/v2/hsm/providers/{provider_id}').get_json()['data']
        assert provider['suspended'] is True
        assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
        assert module.logins() == before + 1


@pytest.mark.parametrize('value, refused', [
    (None, False), ('', False), (1, False), (120, False), (2.5, False),
    (0, True), (121, True), (-3, True), ('15', True), (True, True)])
def test_the_time_limit_of_a_provider(auth_client, value, refused, drop_new_config_rows):
    import uuid
    config = {'module_path': '/opt/vendor/p11.so', 'token_label': 't', 'user_pin': '1234'}
    r = auth_client.post('/api/v2/hsm/providers', json={
        'name': f'limit-{uuid.uuid4().hex[:8]}', 'type': 'pkcs11', 'config': {**config, 'call_timeout': value}})
    if refused:
        assert r.status_code == 400 and 'call_timeout' in r.get_json()['message']
        return
    assert r.status_code == 201, r.data
    created = r.get_json()['data']
    assert created['call_timeout'] == (value or 15)
    r = auth_client.put(f"/api/v2/hsm/providers/{created['id']}", json={'config': {**config, 'call_timeout': 999}})
    assert r.status_code == 400

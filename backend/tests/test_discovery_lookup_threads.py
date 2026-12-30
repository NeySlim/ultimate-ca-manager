"""Names resolved in number (scans, reverse DNS, SSL Checker) hold up no other resolution of UCM,
and a name that does not resolve ends as `dns` for its target alone."""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from models import db, ScanRun
from services.discovery import DiscoveryService, tls_probe

BACKEND = Path(__file__).resolve().parent.parent

# Three scans of 50 probes, the reverse lookups of the hosts found and the SSL Checker, all on names
# that do not answer: gevent resolves every other name of the worker in one shared pool of threads
_WORKER = r'''
import os, threading, time
import _socket
resolve, release, slow = _socket.getaddrinfo, threading.Event(), set()

def forward(host, *args, **kwargs):
    if str(host).startswith('slow'):
        slow.add(host)
        release.wait(30)
        raise _socket.gaierror(-2, 'unknown')
    return resolve(host, *args, **kwargs)

def reverse(address):
    slow.add(address)
    release.wait(30)
    raise _socket.herror(2, 'try again')

_socket.getaddrinfo, _socket.gethostbyaddr = forward, reverse
from gevent import monkey
monkey.patch_all()
import gevent, socket
gevent.get_hub().threadpool_size = 1  # a single lookup of theirs in the shared pool shows
import services.cert  # before services.ca, which it imports in a cycle
from api.v2.tools import ssl_checker as checker
from services.discovery import DiscoveryService, reverse_dns

def check(n):
    try:
        checker._vetted_addresses_by(f'slow-check{n}.example', 443, time.monotonic() + 20)
    except (checker.LookupsBusy, OSError, ValueError):
        pass

service = DiscoveryService()
for n in range(150):
    gevent.spawn(service.probe_tls, f'slow-scan{n}.example', 443, 5)
for n in range(20):
    gevent.spawn(reverse_dns.reverse_lookup, f'192.0.2.{n}', 20)
for n in range(12):
    gevent.spawn(check, n)
gevent.sleep(0.5)
began = time.monotonic()
found = []
gevent.spawn(lambda: found.append(socket.getaddrinfo('localhost', 443)))
gevent.sleep(0)
while not found and time.monotonic() - began < 2:
    gevent.sleep(0.02)
kinds = {'scan' if 'scan' in s else 'check' if 'check' in s else 'reverse' for s in slow}
# One native thread a lookup: gevent's own resolver would take two more for each
threads = len(os.listdir('/proc/self/task')) if os.path.isdir('/proc/self/task') else 0
print('answered at once', bool(found), 'busy', sorted(kinds), 'bounded', threads < 150, flush=True)
from utils.lookup_threads import LookupThreads
lane = LookupThreads(1, stalled_after=1)
print('place given back', all(lane.call(socket.getaddrinfo, '127.0.0.1', 1) for _ in range(3)), flush=True)
release.set()
os._exit(0)
'''


def test_names_in_number_hold_up_no_other_lookup(tmp_path):
    (tmp_path / 'etc').mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(DATA_DIR=str(tmp_path), UCM_BASE_PATH=str(tmp_path), UCM_CONFIG_DIR=str(tmp_path / 'etc'),
               PYTHONPATH=str(BACKEND), DATABASE_PATH=str(tmp_path / 'ucm.db'))
    env.pop('DATABASE_URL', None)
    env.pop('GEVENT_THREADPOOL', None)
    run = subprocess.run([sys.executable, '-c', _WORKER], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=90)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip().splitlines()[-2:] == [
        "answered at once True busy ['check', 'reverse', 'scan'] bounded True",
        'place given back True'], run.stdout + run.stderr


@pytest.fixture
def names(monkeypatch):
    """`slow…` names hang until the test ends or `hang` seconds pass, the others resolve; nothing listens."""
    release, state = threading.Event(), {'hang': 20, 'connected': []}

    def resolve(host, port, *a, **k):
        if host.startswith('slow'):
            release.wait(state['hang'])
            raise socket.gaierror(-3, 'Temporary failure in name resolution')
        if host.startswith('nowhere'):
            raise socket.gaierror(-2, 'Name or service not known')
        host.encode('idna')  # as the system's own does before it asks
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, port or 0))
                for address in state.get(host, ['192.0.2.7'])]

    def connect(address, *a, **k):
        state['connected'].append(address[0])
        raise ConnectionRefusedError()
    monkeypatch.setattr(socket, 'getaddrinfo', resolve)
    monkeypatch.setattr(socket, 'create_connection', connect)
    monkeypatch.setattr(tls_probe, 'LOOKUP_TIMEOUT', 0.3, raising=False)
    yield state
    release.set()


def _lane(monkeypatch, places, stalled_after):
    from utils.lookup_threads import LookupThreads
    monkeypatch.setattr(tls_probe, 'SCAN_LOOKUPS', LookupThreads(places, stalled_after))


def test_a_name_that_never_answers_is_dns_within_its_bound(names):
    began = time.monotonic()
    result = DiscoveryService().probe_tls('slow.example.test', 443, timeout=1)
    assert time.monotonic() - began < 3
    assert result['error_type'] == 'dns' and 'timed out' in result['error']


@pytest.mark.parametrize('host', ['nowhere.example.test', 'a..b', 'x' * 64 + '.test'])
def test_a_name_that_cannot_resolve_is_dns(names, host):
    assert DiscoveryService().probe_tls(host, 443, timeout=1)['error_type'] == 'dns'


def test_the_probe_connects_to_the_address_it_judged(names):
    names['web.example.test'] = ['192.0.2.8', '169.254.169.254']
    assert DiscoveryService().probe_tls('web.example.test', 443, timeout=1)['error_type'] == 'refused'
    names['bad.example.test'] = ['169.254.169.254']
    assert DiscoveryService().probe_tls('bad.example.test', 443, timeout=1)['error_type'] == 'blocked'
    assert names['connected'] == ['192.0.2.8']


def test_slow_names_do_not_fail_the_sound_targets_that_wait_behind_them(names, monkeypatch):
    names['hang'] = 0.8
    _lane(monkeypatch, places=2, stalled_after=5)
    outcomes = {}

    def probe(host):
        outcomes[host] = DiscoveryService().probe_tls(host, 443, timeout=1)['error_type']
    threads = [threading.Thread(target=probe, args=(h,)) for h in ('slow1', 'slow2', 'slow3', 'slow4')]
    for t in threads:
        t.start()
    time.sleep(0.1)
    sound = [threading.Thread(target=probe, args=(f'web{n}',)) for n in range(4)]
    for t in sound:
        t.start()
    for t in threads + sound:
        t.join(15)
    assert outcomes == {**{f'slow{n}': 'dns' for n in range(1, 5)}, **{f'web{n}': 'refused' for n in range(4)}}


def test_lookups_that_never_come_back_do_not_hold_the_scan(names, monkeypatch):
    _lane(monkeypatch, places=1, stalled_after=0.5)
    service, began = DiscoveryService(), time.monotonic()
    assert service.probe_tls('slow1', 443, timeout=1)['error_type'] == 'dns'
    for n in range(5):
        assert service.probe_tls(f'web{n}', 443, timeout=1)['error_type'] == 'dns'
    assert time.monotonic() - began < 3  # the first waits for a place, the others see none came back


def test_a_scan_goes_on_past_the_names_it_cannot_resolve(app, names, monkeypatch):
    for name in ('started', 'progress', 'complete'):
        monkeypatch.setattr(f'websocket.emitters.on_discovery_scan_{name}', lambda *a, **k: None)
    with app.app_context():
        run = ScanRun(total_targets=4, triggered_by='manual')
        db.session.add(run)
        db.session.commit()
        jobs = [('slow1', 443), ('a..b', 443), ('nowhere.example.test', 443), ('web1', 443)]
        DiscoveryService()._do_scan(run.id, jobs, None, timeout=1, max_workers=2)
        db.session.refresh(run)
        assert (run.status, run.targets_scanned, run.errors) == ('completed', 4, 3)
        db.session.delete(run)
        db.session.commit()

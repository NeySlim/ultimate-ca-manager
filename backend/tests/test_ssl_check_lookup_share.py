"""Names the SSL Checker is slow to resolve leave name resolution to the rest of UCM.

gevent resolves every name of the worker in one pool of 10 threads: lookups of the checker that
filled it held up those of ACME, webhooks, SMTP and LDAP until they ended.
"""
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent

_WORKER = r'''
import os, threading, time
import _socket
resolve, release = _socket.getaddrinfo, threading.Event()

def slow(host, *args, **kwargs):
    if str(host).startswith('slow'):
        release.wait(20)
        raise _socket.gaierror(-2, 'unknown')
    return resolve(host, *args, **kwargs)

_socket.getaddrinfo = slow
from gevent import monkey
monkey.patch_all()
import gevent, socket
import services.cert  # before services.ca, which it imports in a cycle
from api.v2.tools import ssl_checker as checker

refused = []
def check(n):
    try:
        checker._vetted_addresses_by(f'slow{n}.example', 443, time.monotonic() + 5)
    except checker.LookupsBusy:
        refused.append(n)
    except (OSError, ValueError):
        pass

checks = [gevent.spawn(check, n) for n in range(24)]
gevent.sleep(0.3)
began = time.monotonic()
socket.getaddrinfo('localhost', 443)
print('answered at once', time.monotonic() - began < 2, 'checking', len(checks) - len(refused) >= 4, flush=True)
release.set()
os._exit(0)
'''


def test_slow_names_of_the_checker_hold_up_no_other_lookup(tmp_path):
    (tmp_path / 'etc').mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(DATA_DIR=str(tmp_path), UCM_BASE_PATH=str(tmp_path), UCM_CONFIG_DIR=str(tmp_path / 'etc'),
               PYTHONPATH=str(BACKEND), DATABASE_PATH=str(tmp_path / 'ucm.db'))
    env.pop('DATABASE_URL', None)
    env.pop('GEVENT_THREADPOOL', None)
    run = subprocess.run([sys.executable, '-c', _WORKER], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=90)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip().splitlines()[-1] == 'answered at once True checking True', run.stdout + run.stderr


@pytest.mark.parametrize('address', ['192.0.2.7', '2001:db8::7'])
def test_an_address_needs_no_lookup_place(auth_client, monkeypatch, address):
    """Slow names hold every place: an address, which resolves nothing, is still checked, and still judged."""
    from api.v2.tools import ssl_checker

    def refuse(target, timeout=None):
        assert target[0] == address
        raise ConnectionRefusedError()
    monkeypatch.setattr(ssl_checker, '_PENDING_LOOKUPS', threading.BoundedSemaphore(1))
    ssl_checker._PENDING_LOOKUPS.acquire()
    monkeypatch.setattr(ssl_checker.socket, 'create_connection', refuse)

    def check(hostname):
        r = auth_client.post('/api/v2/tools/check-ssl', json={'hostname': hostname})
        return r.status_code, r.get_json()['message']
    status, message = check(address)
    assert status == 400 and message.startswith('Connection refused'), message
    assert check('169.254.169.254')[0] == 403
    assert check('name.example.test')[0] == 503

"""No timer of the gunicorn master is still pending when it forks its workers.

The in-memory rate limiter starts one of 10 ms as it loads. Under gevent a worker forked before
its end ran it too, and threading's cleanup raised KeyError there: a traceback at every start.
"""
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

_FORK = r'''
import os, sys, time, types
import boot_config
boot_config.wstep_enabled = lambda data_path: False
boot_config.mtls_client_ca = lambda data_path: None
import gunicorn_config
import gevent
import scheduler_supervisor
scheduler_supervisor.supervisor.start = lambda server=None, on_stopped=None: None
'''

_RATE_LIMITER = _FORK + r'''
from limits.storage import MemoryStorage
storage = MemoryStorage()
gunicorn_config.when_ready(types.SimpleNamespace(log=None))
pid = os.fork()
if pid == 0:
    gevent.sleep(0.2)
    storage.incr('key', 60)
    print('counted', storage.get('key'), flush=True)
    os._exit(0)
os.waitpid(pid, 0)
'''

_LONG_TIMER = _FORK + r'''
import threading
timer = threading.Timer(60, lambda: None)
timer.start()
began = time.monotonic()
gunicorn_config.when_ready(types.SimpleNamespace(log=None))
print('started', time.monotonic() - began < 10, flush=True)
os._exit(0)
'''


def _master(code, tmp_path):
    (tmp_path / 'etc').mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(DATA_DIR=str(tmp_path), UCM_BASE_PATH=str(tmp_path), UCM_CONFIG_DIR=str(tmp_path / 'etc'),
               PYTHONPATH=str(BACKEND), DATABASE_PATH=str(tmp_path / 'ucm.db'))
    env.pop('DATABASE_URL', None)
    run = subprocess.run([sys.executable, '-c', code], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return run


def test_a_worker_does_not_inherit_the_timer_of_the_rate_limiter(tmp_path):
    run = _master(_RATE_LIMITER, tmp_path)
    assert 'KeyError' not in run.stderr, run.stderr
    assert run.stdout.strip().splitlines()[-1] == 'counted 1'


def test_a_long_timer_does_not_hold_the_start(tmp_path):
    assert _master(_LONG_TIMER, tmp_path).stdout.strip().splitlines()[-1] == 'started True'

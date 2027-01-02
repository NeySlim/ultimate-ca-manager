"""The end-to-end job: when it runs, what it runs, and what scripts/ci/e2e.sh does around Playwright."""
import http.client
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time

import pytest

from tests.workflow_support import ROOT, evaluate, github_context, load, triggers

SCRIPT = ROOT / 'scripts' / 'ci' / 'e2e.sh'
JOB = 'test-e2e'


def _job():
    return load('tests.yml')['jobs'][JOB]


def _runs(event, ref, **inputs):
    return bool(evaluate(_job()['if'], {'github': github_context(event, ref), 'inputs': inputs}))


@pytest.mark.parametrize('event,ref,expected', [
    ('push', 'refs/heads/dev', True),
    ('push', 'refs/heads/retired', False),
    ('pull_request', 'refs/pull/12/merge', True),
    ('push', 'refs/heads/feature/x', False),
    ('schedule', 'refs/heads/main', False),
])
def test_the_job_runs_on_integration_pushes_pull_requests_and_by_hand(event, ref, expected):
    assert _runs(event, ref) is expected


def test_a_manual_run_plays_it_only_when_full():
    assert _runs('workflow_dispatch', 'refs/heads/feature/x', full=True) is True
    assert _runs('workflow_dispatch', 'refs/heads/dev', full=False) is False


def test_the_workflow_is_triggered_by_those_events():
    on = triggers(load('tests.yml'))
    assert 'dev' in on['push']['branches']
    assert 'test' not in on['push']['branches']  # the commit was already run by its push of dev
    assert 'pull_request' in on and 'workflow_dispatch' in on


def test_the_job_is_bounded_and_reads_only():
    job = _job()
    assert job['name'] == 'End-to-end (browser ${{ matrix.part }}/3)'
    assert 0 < job['timeout-minutes'] <= 75
    assert job['permissions'] == {'contents': 'read'}


def test_the_report_and_traces_are_uploaded_when_it_fails():
    uploads = [s for s in _job()['steps'] if 'upload-artifact' in s.get('uses', '')]
    assert len(uploads) == 1
    step = uploads[0]
    assert step['if'] == 'failure()'
    assert {'frontend/playwright-report/', 'frontend/test-results/'} <= set(step['with']['path'].split())


def test_the_workflow_runs_every_part_it_cuts():
    job = _job()
    assert job['strategy'] == {'fail-fast': False, 'matrix': {'part': [1, 2, 3]}}
    step = next(s for s in job['steps'] if 'e2e.sh' in s.get('run', ''))
    assert step['env'] == {'UCM_E2E_PART': '${{ matrix.part }}/3'}
    upload = next(s for s in job['steps'] if 'upload-artifact' in s.get('uses', ''))
    assert upload['with']['name'] == 'e2e-report-${{ matrix.part }}'


def test_the_job_installs_the_browser_libraries_then_runs_the_script(tmp_path):
    """Each run step is executed with stand-ins: the script itself must be what runs the suite."""
    log = tmp_path / 'calls'
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    for tool in ('npm', 'npx', 'pip', 'sudo'):
        (bin_dir / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> {log}\n')
        (bin_dir / tool).chmod(0o755)
    stub = tmp_path / 'scripts' / 'ci'
    stub.mkdir(parents=True)
    for name in ('e2e.sh', 'apt-install.sh'):
        (stub / name).write_text(f'#!/bin/sh\necho "{name} $*" >> {log}\n')
        (stub / name).chmod(0o755)
    (tmp_path / 'frontend').mkdir()
    for step in _job()['steps']:
        if 'run' in step:
            proc = subprocess.run(['bash', '-e', '-c', step['run']], cwd=tmp_path, capture_output=True, text=True,
                                  env={'PATH': f'{bin_dir}:/usr/bin:/bin'})
            assert proc.returncode == 0, (step.get('name'), proc.stderr)
    calls = log.read_text().splitlines()
    assert 'npx playwright install-deps chromium' in calls
    assert 'e2e.sh ' in calls
    assert calls.index('npx playwright install-deps chromium') < calls.index('e2e.sh ')


def _fake_tree(tmp_path):
    """A checkout with the real script and stand-ins for python, npm and npx."""
    root = tmp_path / 'repo'
    (root / 'scripts' / 'ci').mkdir(parents=True)
    shutil.copy(SCRIPT, root / 'scripts' / 'ci' / 'e2e.sh')
    (root / 'backend').mkdir()
    (root / 'backend' / 'wsgi.py').write_text('')
    (root / 'frontend' / 'node_modules').mkdir(parents=True)
    (root / 'frontend' / 'package.json').write_text('{}')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    state = tmp_path / 'state'
    state.mkdir()
    # gunicorn stays up until killed and leaves its pid; the health check answers once it is there
    (bin_dir / 'fakepython').write_text(f'''#!/bin/sh
if [ "$1" = "-m" ] && [ "$2" = "gunicorn" ]; then
  printf '%s\n' "$*" > {state}/gunicorn; echo "key $SECRET_KEY" > "$UCM_LOG_FILE"
  echo "admin $INITIAL_ADMIN_PASSWORD" > "$ACCESS_LOG"; echo "$UCM_E2E_REQUEST_LOG" > "$UCM_E2E_REQUEST_LOG"
  echo $$ > {state}/server.pid; exec sleep 300
fi
if [ "$1" = "-" ]; then
  i=0; while [ ! -s {state}/server.pid ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done
  [ -s {state}/server.pid ]; exit $?
fi
exec {sys.executable} "$@"
''')
    (bin_dir / 'npm').write_text('#!/bin/sh\nexit 0\n')
    (bin_dir / 'npx').write_text(f'''#!/bin/sh
[ "$2" = "install" ] && exit 0
echo "$UCM_E2E_MANAGED $UCM_E2E_BASE_URL $UCM_E2E_ADMIN_PASSWORD $*" > {state}/playwright
exit "$(cat {state}/code 2>/dev/null || echo 7)"
''')
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    # No curl nor jq: the script falls back to its own health check, answered by the stand-in
    for tool in ('bash', 'dirname', 'mktemp', 'seq', 'sleep', 'rm', 'mkdir', 'setsid', 'tail', 'env', 'basename', 'cat', 'sed'):
        (bin_dir / tool).symlink_to(shutil.which(tool))
    return root, bin_dir, state


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()
    return stat[0] != 'Z'


def _run(root, bin_dir, tmp_path, *args, **extra):
    env = {'PATH': str(bin_dir), 'UCM_PYTHON': str(bin_dir / 'fakepython'),
           'TMPDIR': str(tmp_path), 'HOME': str(tmp_path), **extra}
    return subprocess.run([str(bin_dir / 'bash'), 'scripts/ci/e2e.sh', *args], cwd=root, env=env,
                          capture_output=True, text=True, timeout=120)


def test_the_script_returns_playwrights_code_and_always_stops_the_instance(tmp_path):
    root, bin_dir, state = _fake_tree(tmp_path)
    proc = _run(root, bin_dir, tmp_path, '--grep', 'login')
    assert proc.returncode == 7, proc.stdout + proc.stderr
    managed, url, password, *args = (state / 'playwright').read_text().split()
    # The global setup and the restore project act only on the instance the script started
    assert managed == '1'
    assert url.startswith('https://127.0.0.1:') and password
    assert args == ['playwright', 'test', '--grep', 'login']
    pid = int((state / 'server.pid').read_text())
    deadline = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(pid), 'the instance outlived the script'
    # Its temporary directory is gone too
    assert not list(tmp_path.glob('ucm-e2e.*'))


def test_a_checkout_env_file_stops_the_script_before_any_instance(tmp_path):
    """settings.py loads <checkout>/.env even under env -i: the suite would run on its database."""
    root, bin_dir, state = _fake_tree(tmp_path)
    (root / '.env').write_text('DATABASE_URL=postgresql://ucm:x@db.example:5432/ucm\n')
    proc = _run(root, bin_dir, tmp_path)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert '.env' in proc.stderr
    assert not (state / 'server.pid').exists() and not (state / 'playwright').exists()
    assert not list(tmp_path.glob('ucm-e2e.*'))


def test_a_failed_run_keeps_the_whole_server_logs_without_the_runs_secrets(tmp_path):
    root, bin_dir, state = _fake_tree(tmp_path)
    assert _run(root, bin_dir, tmp_path).returncode == 7
    password = (state / 'playwright').read_text().split()[2]
    kept = root / 'frontend' / 'test-results' / 'server'
    assert 'scripts/ci/e2e_gunicorn.py' in (state / 'gunicorn').read_text()
    assert (kept / 'access.log').read_text() == 'admin [REDACTED]\n'
    assert (kept / 'ucm.log').read_text() == 'key [REDACTED]\n'
    assert (kept / 'requests.log').read_text().strip().endswith('/logs/requests.log')
    assert not any(password in f.read_text() for f in kept.iterdir())


def test_a_run_that_passed_keeps_them_only_when_asked(tmp_path):
    root, bin_dir, state = _fake_tree(tmp_path)
    (state / 'code').write_text('0')
    kept = root / 'frontend' / 'test-results' / 'server'
    assert _run(root, bin_dir, tmp_path).returncode == 0
    assert not kept.exists()
    assert _run(root, bin_dir, tmp_path, UCM_E2E_KEEP_LOGS='1').returncode == 0
    assert (kept / 'access.log').exists()


def _self_signed(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from datetime import datetime, timedelta, timezone
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'journal.test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(hours=1))
            .sign(key, hashes.SHA256()))
    (tmp_path / 'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tmp_path / 'key.pem').write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def test_the_journal_names_an_unanswered_request_and_what_blocked_the_worker(tmp_path):
    """The real worker class with a small application, under the end-to-end gunicorn configuration."""
    _self_signed(tmp_path)
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    (tmp_path / 'gunicorn_config.py').write_text(f'''from gevent import monkey
monkey.patch_all()
bind = '127.0.0.1:{port}'
worker_class = 'workers.MTLSGeventWebSocketWorker'
certfile, keyfile = 'cert.pem', 'key.pem'
control_socket_disable = True
def post_worker_init(worker):
    open('product_hook', 'w').close()
''')
    (tmp_path / 'small.py').write_text('''import gevent
from gevent import monkey
def app(environ, start_response):
    if environ['PATH_INFO'] == '/held':
        gevent.sleep(60)
    if environ['PATH_INFO'] == '/block':
        def the_culprit():
            monkey.get_original('time', 'sleep')(1.2)
        the_culprit()
    start_response('200 OK', [('Content-Length', '2')])
    return [b'ok']
''')
    journal = tmp_path / 'requests.log'
    proc = subprocess.Popen(
        [sys.executable, '-m', 'gunicorn', '-c', str(ROOT / 'scripts' / 'ci' / 'e2e_gunicorn.py'), 'small:app'],
        cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={'PATH': os.environ['PATH'], 'PYTHONPATH': f"{tmp_path}:{ROOT / 'backend'}",
             'PYTHONDONTWRITEBYTECODE': '1', 'UCM_E2E_REQUEST_LOG': str(journal)})

    def ask(path, timeout):
        link = http.client.HTTPSConnection('127.0.0.1', port, timeout=timeout,
                                           context=ssl._create_unverified_context())
        link.request('GET', path)
        return link, link.sock.getsockname()[1]
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                link, name = ask('/quick?token=hush', 5)
                assert link.getresponse().read() == b'ok'
                break
            except OSError:
                assert time.monotonic() < deadline and proc.poll() is None, 'the small instance did not start'
                time.sleep(0.2)
        held, held_name = ask('/held', 5)
        blocked, _ = ask('/block', 10)
        assert blocked.getresponse().read() == b'ok'
        while 'stall over' not in journal.read_text() and time.monotonic() < deadline:
            time.sleep(0.1)
        text = journal.read_text()
    finally:
        proc.kill()
        proc.wait(10)
    assert (tmp_path / 'product_hook').exists()
    assert re.search(rf'^\S+Z? accept {name}$', text, re.M) and re.search(rf'^\S+ tls {name}$', text, re.M)
    assert re.search(rf'^\S+ end {name} GET /quick\?token=\[REDACTED\] 200 \d+ms$', text, re.M)
    assert re.search(rf'^\S+ req {held_name} GET /held$', text, re.M) and f'end {held_name} ' not in text
    assert re.search(r'^\S+ stall [\d.]+s in$', text, re.M) and 'in the_culprit' in text


@pytest.mark.skipif(not shutil.which('shellcheck'), reason='shellcheck not installed')
def test_the_script_passes_shellcheck():
    assert subprocess.run(['shellcheck', str(SCRIPT)]).returncode == 0

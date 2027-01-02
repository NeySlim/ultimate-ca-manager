"""conftest's guards, seen from a child pytest run on a small file: a file that leaves a row or a
changed setting fails, and a test that talks to the outside fails even when it swallowed the error."""
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent

LEFT_ROW = '''
from models import db
from models.certificate_template import CertificateTemplate


def test_leaves_a_template(app):
    with app.app_context():
        db.session.add(CertificateTemplate(name='left-behind', template_type='custom',
                                           key_type='RSA-2048', extensions_template='{}'))
        db.session.commit()
'''

CHANGED_SETTING = '''
from models import SystemConfig, db


def test_changes_a_setting(app):
    with app.app_context():
        SystemConfig.query.filter_by(key='app.version').update({'value': '0.0-left'})
        db.session.commit()
'''

# The CA goes with its file, and its revocation records with it
LEFT_REVOCATION = '''
from models import CA, db
from models.revoked_serial import RevokedSerial
from utils.datetime_utils import utc_now


def test_leaves_the_record_of_a_deleted_certificate(app):
    with app.app_context():
        db.session.add(CA(refid='ca-of-the-record', descr='x', crt='x', serial=0))
        db.session.add(RevokedSerial(caref='ca-of-the-record', serial_number='1', certificate_id=999999999,
                                     revoked_at=utc_now(), valid_to=utc_now()))
        db.session.commit()
'''

# The order is removed with its new account, and the authorization of the gone account with it
ERASED_BY_THE_CLEAN_UP = '''
from models import db
from models.acme_models import AcmeAccount, AcmeAuthorization, AcmeOrder


def test_leaves_an_authorization_of_a_deleted_account(app):
    with app.app_context():
        db.session.add(AcmeAccount(account_id='stays', jwk='{}', jwk_thumbprint='stays'))
        db.session.add(AcmeOrder(order_id='of-stays', account_id='stays', identifiers='[]'))
        db.session.add(AcmeAuthorization(account_id='deleted', order_id='of-stays', identifier='{}'))
        db.session.commit()
'''

NEW_ROWS_LEAVE = '''
from models import CA, SystemConfig, User, db


def test_creates(app):
    with app.app_context():
        db.session.add(CA(refid='leaves-with-its-file', descr='x', crt='x', serial=0))
        db.session.add(User(username='leaves-with-its-file', password_hash='x', role='viewer', email='x@y.test'))
        db.session.add(SystemConfig(key='leaves.with.its.file', value='1'))
        db.session.commit()
'''

NEXT_FILE = '''
from models import CA, SystemConfig, User


def test_sees_none_of_it(app):
    with app.app_context():
        assert CA.query.filter_by(refid='leaves-with-its-file').first() is None
        assert User.query.filter_by(username='leaves-with-its-file').first() is None
        assert SystemConfig.query.filter_by(key='leaves.with.its.file').first() is None
'''

OUTSIDE = '''
import socket

import pytest


def test_swallows_a_resolution():
    try:
        socket.getaddrinfo('example.com', 443)
    except OSError:
        pass


def test_swallows_a_connection():
    with socket.socket() as sock:
        try:
            sock.connect(('192.0.2.1', 9))
        except OSError:
            pass


def test_swallows_a_datagram():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.sendto(b'x', ('192.0.2.1', 9))
        except OSError:
            pass


def test_stays_home():
    assert socket.getaddrinfo('localhost', 80)
    assert socket.getaddrinfo('127.0.0.1', 80)
    assert socket.getaddrinfo('192.0.2.1', 80)
    assert socket.getaddrinfo('127.1', 80)
    with pytest.raises(OSError):
        socket.getaddrinfo('example.com', 80, flags=socket.AI_NUMERICHOST)
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen()
        with socket.create_connection(server.getsockname(), timeout=5):
            pass
'''


# 127.0.0.53 stands for the local stub a CI machine names in resolv.conf
RESOLVER = '''
import socket

import pytest


def ask(address):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.sendto(b'x', address)
        except OSError:
            pass


def test_asks_the_local_resolver():
    ask(('127.0.0.53', 53))


def test_runs_its_own_server_on_another_port():
    ask(('127.0.0.53', 5353))


@pytest.mark.reaches_outside
def test_is_marked_to_reach_outside():
    ask(('127.0.0.53', 53))
'''

LATE_THREAD = '''
import socket
import threading

go = threading.Event()


def _later():
    go.wait(30)
    try:
        socket.getaddrinfo('late.example.com', 443)
    except OSError:
        pass


thread = threading.Thread(target=_later, daemon=True)


def test_starts_it():
    thread.start()


def test_is_blamed():
    go.set()
    thread.join(30)
'''


def _run(tmp_path, files, mode=None, extra=None):
    for name, source in files.items():
        (tmp_path / name).write_text(source)
    env = {k: v for k, v in os.environ.items()
           if k not in ('UCM_TEST_LEAK_MODE', 'PYTEST_XDIST_WORKER', 'DATA_DIR', 'DATABASE_PATH', 'DATABASE_URL',
                        'UCM_TEST_APP_' 'PG_URL')}  # not a PostgreSQL file: scripts/ci/pg-app-tests.txt
    env['PYTHONPATH'] = str(BACKEND_DIR)
    env.update(extra or {})
    if mode:
        env['UCM_TEST_LEAK_MODE'] = mode
    proc = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-rfE', '-p', 'no:cacheprovider', '-p', 'no:randomly',
                           '-p', 'tests.conftest', '-o', 'addopts=', '--rootdir', str(tmp_path), *files],
                          cwd=tmp_path, capture_output=True, text=True, timeout=240, env=env)
    return proc.returncode, proc.stdout + proc.stderr


@pytest.mark.parametrize('source, says', [
    (LEFT_ROW, 'certificate_templates +1'),
    (CHANGED_SETTING, "system_config[app.version]"),
    (LEFT_REVOCATION, 'revocation records of a deleted certificate +1'),
    (ERASED_BY_THE_CLEAN_UP, 'ACME authorizations of a deleted account +1'),
], ids=['row', 'setting', 'revocation', 'erased-by-the-clean-up'])
def test_a_file_that_leaves_something_fails_and_is_named(tmp_path, source, says):
    code, output = _run(tmp_path, {'test_guilty.py': source})
    assert code == 1, output[-3000:]
    assert 'test_guilty.py left the shared tables changed' in output and says in output, output[-3000:]


def test_warn_mode_only_warns(tmp_path):
    code, output = _run(tmp_path, {'test_guilty.py': LEFT_ROW}, mode='warn')
    assert code == 0, output[-3000:]
    assert 'test_guilty.py left the shared tables changed' in output, output[-3000:]


def test_the_rows_a_file_added_leave_with_it(tmp_path):
    code, output = _run(tmp_path, {'test_a_creates.py': NEW_ROWS_LEAVE, 'test_b_looks.py': NEXT_FILE})
    assert code == 0 and '2 passed' in output, output[-3000:]


def test_talking_to_the_outside_fails_the_test_that_swallowed_the_error(tmp_path):
    code, output = _run(tmp_path, {'test_outside.py': OUTSIDE})
    assert code == 1, output[-3000:]
    assert '3 failed' in output and '1 passed' in output, output[-3000:]
    for said in ('getaddrinfo example.com:443', 'connect 192.0.2.1:9', 'sendto 192.0.2.1:9'):
        assert said in output, output[-3000:]


def test_the_resolver_of_resolv_conf_is_outside_even_on_the_loopback(tmp_path):
    conf = tmp_path / 'resolv.conf'
    conf.write_text('# stub\nnameserver 127.0.0.53\noptions edns0\n')
    code, output = _run(tmp_path, {'test_resolver.py': RESOLVER}, extra={'UCM_TEST_RESOLV_CONF': str(conf)})
    assert code == 1 and '1 failed' in output and '2 passed' in output, output[-3000:]
    assert 'test_resolver.py::test_asks_the_local_resolver reached outside' in output, output[-3000:]
    assert 'sendto 127.0.0.53:53' in output, output[-3000:]


def test_a_refusal_in_a_thread_names_the_test_that_started_it(tmp_path):
    code, output = _run(tmp_path, {'test_late.py': LATE_THREAD})
    assert code == 1, output[-3000:]
    assert 'started during test_late.py::test_starts_it' in output, output[-3000:]


def test_the_ssrf_stand_in_uses_a_replaced_resolver(monkeypatch):
    from utils import ssrf_protection
    said = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('198.51.100.7', 0))]
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, *a, **k: said)
    assert ssrf_protection.socket.getaddrinfo('made-up.example.com', None) == said


def test_the_ssrf_stand_in_refuses_a_name_no_resolver_takes():
    from utils import ssrf_protection
    assert ssrf_protection.socket.getaddrinfo('a' * 63 + '.example.com', None)
    with pytest.raises(UnicodeError):
        ssrf_protection.socket.getaddrinfo('a' * 64 + '.example.com', None)


def test_a_deploy_host_that_is_not_local_is_never_looked_up():
    from services.deploy import ssh as deploy_ssh
    key, _public = deploy_ssh.generate_keypair()
    with pytest.raises(deploy_ssh.DeploySSHError, match='Name or service not known'):
        deploy_ssh.open_client('web01.example.test', 22, 'deploy', key, None)

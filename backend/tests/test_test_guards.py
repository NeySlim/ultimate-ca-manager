"""conftest's guards, seen from a child pytest run on a small file: a file that leaves a row or a
changed setting fails, and a test that talks to the outside fails even when it swallowed the error."""
import os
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


def _run(tmp_path, files, mode=None):
    for name, source in files.items():
        (tmp_path / name).write_text(source)
    env = {k: v for k, v in os.environ.items()
           if k not in ('UCM_TEST_LEAK_MODE', 'PYTEST_XDIST_WORKER', 'DATA_DIR', 'DATABASE_PATH', 'DATABASE_URL',
                        'UCM_TEST_APP_' 'PG_URL')}  # not a PostgreSQL file: scripts/ci/pg-app-tests.txt
    env['PYTHONPATH'] = str(BACKEND_DIR)
    if mode:
        env['UCM_TEST_LEAK_MODE'] = mode
    proc = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-rfE', '-p', 'no:cacheprovider', '-p', 'no:randomly',
                           '-p', 'tests.conftest', '-o', 'addopts=', '--rootdir', str(tmp_path), *files],
                          cwd=tmp_path, capture_output=True, text=True, timeout=240, env=env)
    return proc.returncode, proc.stdout + proc.stderr


@pytest.mark.parametrize('source, says', [
    (LEFT_ROW, 'certificate_templates +1'),
    (CHANGED_SETTING, "system_config[app.version]"),
], ids=['row', 'setting'])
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

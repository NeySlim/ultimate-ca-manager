"""
pytest configuration and fixtures for UCM backend tests.

Shared fixtures used by all test_*.py files:
  - app: Flask app with temp SQLite DB
  - client: unauthenticated test client
  - auth_client: authenticated as admin
  - viewer_client: authenticated as viewer (read-only)
  - create_ca: factory to create a root CA
  - create_cert: factory to create a certificate under a CA
  - create_user: factory to create a user
"""
import io
import atexit
import contextlib
import fcntl
import pytest
import os
import shutil
import sys
import json
import tempfile
import warnings
from pathlib import Path

import cryptography

# The CI and the packages run cryptography 50; an older one (the distro's)
# hides whole features behind ImportErrors and skips, so refuse it outright.
if int(cryptography.__version__.split('.')[0]) < 49:
    pytest.exit(f'cryptography {cryptography.__version__} is too old for the test suite '
                '(49 or newer, as in requirements.txt): run it with the project venv', returncode=4)

# Set required env vars at MODULE LOAD time, before any test file is collected.
# settings.py reads SECRET_KEY at class-body load time, so it
# must be present before the first `from app import create_app` (which can be
# triggered by any test module's import or fixture).
# A Redis URL from the shell or the checkout's .env would switch sessions and
# Socket.IO to Redis; an empty value, unlike a missing one, is never overridden by load_dotenv.
os.environ['REDIS_URL'] = ''
os.environ['UCM_REDIS_URL'] = ''
os.environ.setdefault('SECRET_KEY', 'test-secret-key-for-testing')
os.environ.setdefault('UCM_ENV', 'test')
os.environ.setdefault('HTTP_REDIRECT', 'false')
os.environ.setdefault('INITIAL_ADMIN_PASSWORD', 'changeme123')
os.environ.setdefault('CSRF_DISABLED', 'true')

# Isolate DATA_DIR from the machine's live install: a DATA_DIR from the shell or
# the checkout's .env would have tests write session files into the running
# service's data dir (root-owned, breaking its session pruning) and touch its
# .restart_requested watcher signal. load_dotenv never overrides pre-set env
# vars, so pinning a temp dir here keeps tests off the real data dir.
# Under xdist the workers inherit the controller's environment, so a single
# temp dir would be shared by all of them — and with it the inter-process
# locks that live in it (the backup lock, the migration lock). A test holding
# one would then refuse an unrelated test running on another worker. Each
# worker is an independent instance and gets its own directory.
def _sweep_abandoned_test_dirs(prefix='ucm-test-', older_than=86400):
    """Remove the temp directories of runs that never got to clean up.

    The `atexit` below does not run when an xdist worker is killed, so a
    suite that is interrupted leaves its directory behind; on a machine that
    runs the suite all day that is hundreds of them. Only this suite's own
    prefix is touched, and only after a day, so a run happening right now is
    never disturbed.
    """
    import time

    cutoff = time.time() - older_than
    root = Path(tempfile.gettempdir())
    try:
        candidates = list(root.glob(f'{prefix}*'))
    except OSError:
        return
    for path in candidates:
        try:
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue


_sweep_abandoned_test_dirs()

# Pre-migration snapshots are kept for the operator, not for a test run: two
# are enough to exercise both the retention and the fact that two snapshots
# never claim the same name, and they keep a worker's directory small.
os.environ.setdefault('UCM_DB_MIGRATION_KEEP', '2')

_xdist_worker = os.environ.get('PYTEST_XDIST_WORKER')
if 'DATA_DIR' not in os.environ or _xdist_worker:
    _tmp_data_dir = tempfile.mkdtemp(
        prefix=f'ucm-test-data-{_xdist_worker or "main"}-')
    os.environ['DATA_DIR'] = _tmp_data_dir
    atexit.register(shutil.rmtree, _tmp_data_dir, ignore_errors=True)

# An env file can also name the live database, and create_app() hands the
# migration runner whatever DATABASE_PATH / DATABASE_URL say while the app
# itself runs in memory. Pinned before settings.py loads one, like DATA_DIR above.
if 'DATABASE_PATH' not in os.environ or _xdist_worker:
    os.environ['DATABASE_PATH'] = os.path.join(os.environ['DATA_DIR'], 'ucm.db')
# Only for the raw create_engine(PG_URL) of tests: they get psycopg 3 like the application.
# Product code never relies on this and always goes through utils.db_url.sqlalchemy_url.
from sqlalchemy.dialects import registry as _sa_registry  # noqa: E402
_sa_registry.register('postgresql', 'sqlalchemy.dialects.postgresql.psycopg', 'dialect')
from tests import pg_app_harness as _pg_app  # noqa: E402
# Before the schema is created: no test, fixture or import talks to the outside
from tests import network_guard as _network_guard  # noqa: E402

_network_guard.install()

if _pg_app.ENABLED:
    os.environ['DATABASE_URL'] = _pg_app.app_url()
    _pg_app.create_schema()
os.environ.setdefault('DATABASE_URL', '')

# The backend-switch routes rewrite /etc/ucm/ucm.env, the file the installed
# service reads at boot: a test that reached it would take this machine's own
# instance down. Redirected here rather than in the `app` fixture, because a
# test that never asks for `app` would otherwise resolve the real path, and
# the protection would rest on a convention instead of on the structure.
UCM_TEST_ENV_FILE = Path(os.environ['DATA_DIR']) / 'etc' / 'ucm.env'
UCM_TEST_ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
if not UCM_TEST_ENV_FILE.exists():
    UCM_TEST_ENV_FILE.write_text('# test sandbox\n')
os.environ.setdefault('UCM_DEV_MODE', 'true')

# The suite never reads the host's /etc/ucm/ucm.env, which CI does not have:
# a dev box otherwise runs with that service's settings (its FQDN hid #421).
import dotenv as _dotenv  # noqa: E402

_load_dotenv = _dotenv.load_dotenv


def _load_dotenv_except_system(dotenv_path=None, *args, **kwargs):
    if dotenv_path is not None and str(dotenv_path) == '/etc/ucm/ucm.env':
        return False
    return _load_dotenv(dotenv_path, *args, **kwargs)


_dotenv.load_dotenv = _load_dotenv_except_system
# Protocol URLs fall back to `hostname -f` before the app's FQDN: pinned so
# they do not depend on the machine either.
os.environ.setdefault('FQDN', 'ucm.test')

# Add backend to Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The path is a module constant, bound by value wherever it was imported, so
# each module that holds a copy is redirected as soon as it is importable.
from services.database_admin import helpers as _db_helpers  # noqa: E402
from services.database_admin import persistence as _db_persistence  # noqa: E402

_db_helpers.UCM_ENV_PATH = UCM_TEST_ENV_FILE
_db_persistence.UCM_ENV_PATH = UCM_TEST_ENV_FILE

if _pg_app.ENABLED:
    # TestingConfig pins in-memory SQLite; in PostgreSQL mode it takes the URL Config read.
    from config import settings as _settings  # noqa: E402

    assert _settings.Config.DATABASE_TYPE == 'postgresql', _settings.Config.SQLALCHEMY_DATABASE_URI
    _settings.TestingConfig.SQLALCHEMY_DATABASE_URI = _settings.Config.SQLALCHEMY_DATABASE_URI
    _settings.TestingConfig.SQLALCHEMY_ENGINE_OPTIONS = dict(_settings.Config.SQLALCHEMY_ENGINE_OPTIONS)
    import app as _app_module  # noqa: E402

    _app_module.create_app = _pg_app.isolating(_app_module.create_app, _settings.TestingConfig)


def pytest_addoption(parser, pluginmanager):
    pluginmanager.register(_network_guard)
    parser.addoption('--order-seed', type=int, default=None,
                     help='shuffle the order of the test FILES with this seed, never the tests inside a file; the seed is '
                          'printed at the top of the report (one process; xdist assigns files itself)')


def pytest_report_header(config):
    seed = config.getoption('--order-seed')
    if seed is not None:
        return f'order-seed: {seed}'


def _shuffle_files(items, seed):
    """Files in a seeded pseudo-random order, each file's place depending on its own name and the
    seed only (a subset of the suite keeps the relative order of the full run); tests keep their order."""
    import hashlib
    groups = {}
    for item in items:
        groups.setdefault(item.nodeid.split('::')[0], []).append(item)
    names = sorted(groups, key=lambda name: hashlib.sha256(f'{seed}/{name}'.encode()).hexdigest())
    items[:] = [item for name in names for item in groups[name]]


def pytest_collection_modifyitems(config, items):
    """Order the files by --order-seed; skip the sqlite_only tests when the session app runs on PostgreSQL."""
    seed = config.getoption('--order-seed')
    if seed is not None:
        _shuffle_files(items, seed)
    if not _pg_app.ENABLED:
        return
    for item in items:
        marker = item.get_closest_marker('sqlite_only')
        if marker is not None:
            reason = marker.kwargs.get('reason') or (marker.args[0] if marker.args else '')
            item.add_marker(pytest.mark.skip(reason=f'SQLite only: {reason}'))


# needs_softhsm / needs_gssapi / needs_redis: skipped without the backend, failed under UCM_TEST_REQUIRE_<NAME>=1
from tests.optional_backends import (  # noqa: E402,F401
    pytest_configure, pytest_runtest_makereport, pytest_runtest_setup)


@pytest.fixture(scope='session')
def redis_server(tmp_path_factory):
    """This run's own Redis server, on a Unix socket of its temp dir (tests/redis_support.py)."""
    from tests.redis_support import RedisServer
    server = RedisServer(tmp_path_factory.mktemp('redis')).start()
    try:
        yield server
    finally:
        server.close()

# The host's master key, when the machine runs UCM, must not reach the tests:
# rows encrypted with it outlive the test that wrote them and break any later
# test that switches keys. The suite starts unencrypted, as on CI.
from security import encryption as _encryption  # noqa: E402

_encryption.MASTER_KEY_PATH = UCM_TEST_ENV_FILE.parent / 'master.key'
for _var in ('KEY_ENCRYPTION_KEY', 'KEY_ENCRYPTION_KEY_FILE'):
    os.environ.pop(_var, None)
_encryption.key_encryption.reload()

# One database key for the whole session: without /etc/machine-id (containers)
# the fallback key is random per derivation, so a cipher cache_clear() made
# every row written before it undecryptable. The fallback never writes /opt.
from cryptography.fernet import Fernet as _Fernet  # noqa: E402
from utils import encryption as _db_encryption  # noqa: E402

os.environ['UCM_DB_ENCRYPTION_KEY'] = _Fernet.generate_key().decode('ascii')
_db_encryption.MACHINE_KEY_PATH = str(UCM_TEST_ENV_FILE.parent / '.machine-key')
_db_encryption.MACHINE_ID_PATHS = (*_db_encryption.MACHINE_ID_PATHS[:-1], _db_encryption.MACHINE_KEY_PATH)
_db_encryption.get_cipher.cache_clear()


class _GuardResolverProxy:
    """Stand-in for utils.ssrf_protection's `socket` module (and ONLY its): a name that is
    not local gets a fixed TEST-NET-3 answer, unless the test replaced socket.getaddrinfo."""

    def __init__(self, real_socket):
        self._real = real_socket

    def __getattr__(self, name):
        return getattr(self._real, name)

    def getaddrinfo(self, host, *args, **kwargs):
        resolve = self._real.getaddrinfo
        replaced = (resolve is not _network_guard.installed_getaddrinfo
                    and not getattr(resolve, 'stands_for_unreachable', False))
        if (replaced or _network_guard.suspended() or _network_guard.is_local(host)
                or _network_guard._address(str(host)) is not None):
            return resolve(host, *args, **kwargs)
        if isinstance(host, str):
            host.encode('idna')  # what the resolver refuses is refused here too
        return [(self._real.AF_INET, self._real.SOCK_STREAM, 6, '', ('203.0.113.10', 0))]


@contextlib.contextmanager
def restored_releases_cache():
    """The update checker's global cache comes back as it was on exit."""
    from services import updates
    saved = dict(updates._releases_cache)
    try:
        yield
    finally:
        updates._releases_cache.clear()
        updates._releases_cache.update(saved)


@pytest.fixture(autouse=True)
def _restore_releases_cache():
    """The update checker's global cache never leaks from one test to the next."""
    with restored_releases_cache():
        yield


@pytest.fixture(autouse=True, scope='session')
def _synthetic_debian_weak_key_lists(tmp_path_factory):
    """The Debian weak key lists are not in the repository (#483): every test reads neutral synthetic
    ones, and none downloads the real ones."""
    from services.cabf import weak_key_lists
    from tests import cabf_weak_key_lists_support as support
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(weak_key_lists, 'requests', support.NO_NETWORK)
        support.use(mp, support.write_lists(tmp_path_factory.mktemp('debian-weak-keys')))
        yield


@pytest.fixture(autouse=True)
def _deterministic_dns(monkeypatch):
    """Make the SSRF guards' hostname resolution deterministic.

    The guards fail CLOSED on an unresolvable host (#256), and tests validate made-up
    names: utils.ssrf_protection's view of `socket`, and only it, answers a fixed public
    address for them. A test needing another answer or a resolution failure monkeypatches
    ssrf_protection.socket.getaddrinfo, which lands on this proxy.
    """
    import socket as _socket
    import utils.ssrf_protection as _ssrf

    monkeypatch.setattr(_ssrf, 'socket', _GuardResolverProxy(_socket))


@pytest.fixture(autouse=True)
def _no_ssh_beyond_this_machine(monkeypatch):
    """A deploy target that is not local is an unknown name: saving a binding pushes at once, in the
    request. A local server, or a test's own client or open_client, is reached as written."""
    try:
        import paramiko
    except ImportError:
        return
    connect = paramiko.SSHClient.connect

    def local_only(client, hostname, *args, **kwargs):
        if not _network_guard.is_local(hostname):
            import socket as _socket
            raise _socket.gaierror(_socket.EAI_NONAME, 'Name or service not known')
        return connect(client, hostname, *args, **kwargs)

    monkeypatch.setattr(paramiko.SSHClient, 'connect', local_only)


@pytest.fixture
def outside_unreachable(monkeypatch):
    """Nothing beyond this machine answers, and nothing is sent to find out: names are unknown,
    connections refused, DNS queries say there is no such record. For code that reaches out."""
    import socket as _socket
    import dns.resolver
    resolve, connect = _socket.getaddrinfo, _socket.socket.connect

    def getaddrinfo(host, *args, **kwargs):
        if _network_guard.is_local(host) or _network_guard._address(str(host)) is not None:
            return resolve(host, *args, **kwargs)
        raise _socket.gaierror(_socket.EAI_NONAME, 'Name or service not known')

    def refuse(sock, address):
        if isinstance(address, tuple) and not _network_guard.is_local(address[0]):
            raise ConnectionRefusedError(111, 'Connection refused')
        return connect(sock, address)

    def no_record(*args, **kwargs):
        raise dns.resolver.NXDOMAIN()

    # The SSRF stand-in keeps its fixed answer: this one only says nothing answers
    getaddrinfo.stands_for_unreachable = True
    monkeypatch.setattr(_socket, 'getaddrinfo', getaddrinfo)
    monkeypatch.setattr(_socket.socket, 'connect', refuse)
    monkeypatch.setattr(dns.resolver.Resolver, 'resolve', no_record)


@pytest.fixture(autouse=True)
def _kek_refusal_ends_with_its_test():
    """A KEK refused by a test's start is the process's until it restarts: not the next test's."""
    yield
    from security.encryption import key_encryption
    if key_encryption.kek_refused:
        key_encryption.start_over()


@pytest.fixture(autouse=True)
def _no_socket_timer_after_its_test():
    # post_worker_init starts the WebSocket revalidation timer: it never outlives its test
    yield
    from websocket.events import stop_revalidator
    stop_revalidator()


@pytest.fixture(autouse=True)
def _no_web_worker_mode_after_its_test():
    # post_worker_init, called by a few tests, marks the process as the gunicorn web worker
    yield
    from utils import sqlite_wait
    sqlite_wait._WEB_WORKER.clear()


@pytest.fixture(autouse=True)
def _reset_acme_proxy_caches():
    """The ACME proxy caches are process-wide: no test may see another's."""
    from services.acme.acme_proxy_service import reset_proxy_caches

    reset_proxy_caches()
    yield
    reset_proxy_caches()


@pytest.fixture(autouse=True)
def _reset_kerberos_fips_verdict():
    """The FIPS verdict on the Kerberos library is kept per process: no test may see another's."""
    from services.msca.kerberos import forget_fips_verdict

    forget_fips_verdict()
    yield
    forget_fips_verdict()


@pytest.fixture(autouse=True)
def _reset_intune_clients():
    """The Intune clients (token, endpoint) are process-wide: no test may see another's."""
    from services.scep.intune_client import forget_clients

    forget_clients()
    yield
    forget_clients()


@pytest.fixture(autouse=True)
def _admin_password_already_changed(request):
    """The suite runs as an installation whose admin replaced the first-boot password.

    The server refuses everything else to an account still flagged for a forced
    change; the tests of that gate set the flag themselves."""
    if 'app' in request.fixturenames:
        clear_admin_password_flag(request.getfixturevalue('app'))
    yield


def clear_admin_password_flag(app):
    from models import db, User
    with app.app_context():
        User.query.filter_by(username='admin', force_password_change=True).update(
            {'force_password_change': False})
        db.session.commit()


def _drop_unreadable_key_material(app):
    """Forget key material that was written under a now-discarded key.

    The test database is shared by the whole session, so a key or secret
    written while `encryption_enabled` held an ephemeral key stays there after
    the key is gone — and its key material can no longer be read by anything.
    Since the backup service refuses to export a key it cannot decrypt, one
    such leftover row would fail every later backup test. A row without key
    material is a state the product supports (an offline or imported CA), so
    the column is cleared rather than the row deleted, which would take its
    certificates and approvals with it.
    """
    from models import db
    from security.encryption import (
        decrypt_master_key_value, key_encryption, master_key_values,
    )

    with app.app_context():
        changed = False
        for _, row, attribute, fmt in list(master_key_values()):
            value = getattr(row, attribute)
            if not key_encryption.is_encrypted(value):
                continue
            try:
                decrypt_master_key_value(value, fmt)
            except Exception:
                # '' is what the readers treat as no secret; prv keeps NULL
                setattr(row, attribute, None if attribute == 'prv' else '')
                changed = True
        if changed:
            db.session.commit()


@pytest.fixture
def any_https_pair(monkeypatch):
    """The TLS listener loads whatever it is given: for a test that writes placeholder texts as an HTTPS pair."""
    import boot_config
    monkeypatch.setattr(boot_config, '_listener_refusal', lambda cert_pem, key_pem: None)


@pytest.fixture
def encryption_enabled(monkeypatch, tmp_path, app):
    """Enable private-key encryption with an isolated ephemeral key."""
    from cryptography.fernet import Fernet
    from security import encryption as enc_mod

    with monkeypatch.context() as patch:
        patch.setattr(enc_mod, 'MASTER_KEY_PATH', tmp_path / 'master.key')
        patch.setenv('KEY_ENCRYPTION_KEY', Fernet.generate_key().decode('ascii'))
        patch.delenv('KEY_ENCRYPTION_KEY_FILE', raising=False)
        enc_mod.key_encryption.start_over()
        assert enc_mod.key_encryption.is_enabled
        yield enc_mod

    # A KEK a test's start refused is evaluated again, as by a restart
    enc_mod.key_encryption.start_over()
    _drop_unreadable_key_material(app)


@pytest.fixture
def dek_refresh_now(monkeypatch):
    """Every key use re-reads the DEK rows, so a rotation or a disable waits for no process."""
    from security import encryption as enc_mod
    monkeypatch.setattr(enc_mod, 'REFRESH_SECONDS', 0.0)


@pytest.fixture
def dek_retire_at_once(monkeypatch):
    """A rotation drops the previous DEK at its end: no grace period, no retention."""
    from security import dek_rotation
    monkeypatch.setattr(dek_rotation, 'GRACE_SECONDS', 0.0)
    monkeypatch.setattr(dek_rotation, 'RETENTION_SECONDS', 0.0)


_SESSION_APP = []


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """After every fixture's teardown: monkeypatch.setattr on an instance restores a bound copy
    of the method there, which would hide any later patch of the shared session store's class."""
    try:
        return (yield)
    finally:
        for application in _SESSION_APP:
            interface = application.session_interface
            for name, value in list(vars(interface).items()):
                if getattr(value, '__self__', None) is interface and callable(value):
                    delattr(interface, name)


def _admin_api_key_ids():
    """Ids of the session admin's API keys, or None before the app exists."""
    if not _SESSION_APP:
        return None
    from models import User, db
    from models.api_key import APIKey
    with _SESSION_APP[0].app_context():
        db.session.rollback()
        admin = User.query.filter_by(username='admin').first()
        if admin is None:
            return set()
        return {key.id for key in APIKey.query.filter_by(user_id=admin.id)}


@pytest.fixture(autouse=True, scope='module')
def _admin_api_keys_stay_in_their_module():
    """Keys a module creates for the shared admin are deleted after it: they count
    toward the per-user cap, which made later modules depend on worker order."""
    before = _admin_api_key_ids() or set()
    yield
    after = _admin_api_key_ids()
    if not after or not after - before:
        return
    from models import db
    from models.api_key import APIKey
    with _SESSION_APP[0].app_context():
        APIKey.query.filter(APIKey.id.in_(after - before)).delete(synchronize_session=False)
        db.session.commit()


@pytest.fixture(autouse=True, scope='module')
def _seeded_rows_stay_in_their_module():
    """Rows `tests.seeded_rows` wrote for a module are deleted after it."""
    yield
    from tests.seeded_rows import _SEEDED, remove_seeded
    if _SEEDED:
        remove_seeded()


# Tables a file must leave as it found them: the sequential suite shares one
# database, so a leftover row is visible to every later file.
_LEAK_TABLES = (
    'certificate_authorities', 'certificates', 'acme_orders', 'acme_domains',
    'users', 'certificate_templates', 'scep_profiles', 'certificate_policies',
    'windows_enrollment_profiles', 'hsm_providers', 'pro_sso_providers', 'user_sso_identities',
    'ssh_cas', 'ssh_certificates', 'acme_accounts', 'acme_client_accounts',
)
# Tables whose rows are compared too: a default profile edited in place keeps the count.
_LEAK_CONTENT = {
    'windows_enrollment_profiles': ('updated_at', 'updated_by'),
    'pro_sso_providers': ('updated_at',),
    'acme_client_accounts': ('updated_at',),
}
# Tables whose rows added by a file are removed after it; one it changed or deleted still fails it.
# system_config rows go the same way, by key.
_LEAK_DROPPED = ('certificate_authorities', 'certificates', 'users', 'windows_enrollment_profiles',
                 'ssh_certificates', 'ssh_cas', 'acme_client_accounts')
# What the session app holds once created: the reference of the file that created it
_BASELINE = {}
# Files allowed to change the shared tables: they reset or migrate the database.
_LEAK_EXEMPT = {
    'test_api_routes.py', 'test_admin_seed_kwargs.py', 'test_system.py',
    'test_database_reset_records_itself.py',
}


_ORPHAN_RECORDS = 'revocation records of a deleted certificate'
# Rows SQLite keeps when their ACME account is deleted behind the service (no foreign key
# enforcement): a database check of a later file reports them as dangling references
_ORPHAN_ACME = {
    'ACME authorizations of a deleted account': 'acme_authorizations',
    'ACME orders of a deleted account': 'acme_orders',
}


def _leak_counts():
    if not _SESSION_APP:
        return None
    from sqlalchemy import text as _text
    from models import db
    counts = {}
    with _SESSION_APP[0].app_context():
        present = set(db.inspect(db.engine).get_table_names())
        for table in _LEAK_TABLES:
            if table in present:
                counts[table] = db.session.execute(_text(f'SELECT COUNT(*) FROM "{table}"')).scalar()
        if {'revoked_serials', 'certificates'} <= present:
            # Deleting a certificate detaches its revocation records; a row deleted behind the
            # service leaves them on an id the next certificate of the worker takes over
            counts[_ORPHAN_RECORDS] = db.session.execute(_text(
                'SELECT COUNT(*) FROM revoked_serials r WHERE r.certificate_id IS NOT NULL AND NOT EXISTS'
                ' (SELECT 1 FROM certificates c WHERE c.id = r.certificate_id)')).scalar()
        if 'acme_accounts' in present:
            for label, table in _ORPHAN_ACME.items():
                if table in present:
                    counts[label] = db.session.execute(_text(
                        f'SELECT COUNT(*) FROM "{table}" o WHERE o.account_id IS NOT NULL AND NOT EXISTS'
                        ' (SELECT 1 FROM acme_accounts a WHERE a.account_id = o.account_id)')).scalar()
        for table, ignored in _LEAK_CONTENT.items():
            if table in present:
                rows = db.session.execute(_text(f'SELECT * FROM "{table}" ORDER BY id')).mappings()
                counts[f'{table} content'] = hash(repr(
                    [sorted((k, repr(v)) for k, v in row.items() if k not in ignored) for row in rows]))
        db.session.rollback()
    return counts


def _leak_rows():
    """(ids of the _LEAK_DROPPED tables, {key: value} of system_config), or None without the app."""
    if not _SESSION_APP:
        return None
    from sqlalchemy import text as _text
    from models import db
    with _SESSION_APP[0].app_context():
        present = set(db.inspect(db.engine).get_table_names())
        ids = {table: {row[0] for row in db.session.execute(_text(f'SELECT id FROM "{table}"'))}
               for table in _LEAK_DROPPED if table in present}
        settings = dict(db.session.execute(_text('SELECT key, value FROM system_config')).all()
                        if 'system_config' in present else ())
        db.session.rollback()
    return ids, settings


def _delete_with_dependents(table, where, present):
    """Delete the rows of `table` matching `where`, after what names them: a nullable
    reference is cleared, any other row goes too (PostgreSQL enforces the foreign keys)."""
    from models import db
    for child in db.metadata.sorted_tables:
        if child.name not in present:
            continue
        for fk in child.foreign_keys:
            if fk.column.table is not table:
                continue
            named = fk.parent.in_(db.select(fk.column).where(where).scalar_subquery())
            if fk.parent.nullable and not fk.parent.primary_key:
                db.session.execute(child.update().where(named).values({fk.parent.name: None}))
            elif child is not table:
                _delete_with_dependents(child, named, present)
    db.session.execute(table.delete().where(where))


def _drop_new_rows(before, tables=_LEAK_DROPPED):
    """The certificates, CAs, accounts and settings a file added leave with it."""
    if before is None or not _SESSION_APP:
        return
    from sqlalchemy import text as _text
    from models import db
    from services.database_admin.helpers import _force_register_all_models
    _force_register_all_models()
    ids_before, settings_before = before
    ids_now, settings_now = _leak_rows()
    with _SESSION_APP[0].app_context():
        try:
            present = set(db.inspect(db.engine).get_table_names())
            for name in tables:
                new = sorted(ids_now.get(name, set()) - ids_before.get(name, set()))
                table = db.metadata.tables.get(name)
                if not new or table is None:
                    continue
                where = table.c.id.in_(new)
                if name == 'users':
                    # A restore can give the administrator a new id
                    where = where & (table.c.username != 'admin')
                _delete_with_dependents(table, where, present)
                if name == 'certificates' and 'revoked_serials' in present:
                    # No cascade on SQLite: the records of these certificates are detached, as a delete does
                    db.session.execute(_text('UPDATE revoked_serials SET certificate_id = NULL'
                                             ' WHERE certificate_id IN (%s)' % ','.join(map(str, new))))
            for key in settings_now.keys() - settings_before.keys():
                db.session.execute(_text('DELETE FROM system_config WHERE key = :k'), {'k': key})
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            warnings.warn(f'rows of this file not removed: {type(exc).__name__}: {exc}', stacklevel=1)
        finally:
            db.session.remove()


def _settings_changes(before, after):
    """`system_config[key] old -> new` for each key a file changed or removed, or added and kept."""
    def shown(settings, key):
        return repr(settings[key])[:60] if key in settings else 'absent'
    return [f'system_config[{key}] {shown(before, key)} -> {shown(after, key)}'
            for key in sorted(before.keys() | after.keys())
            if (key in before) != (key in after) or before.get(key) != after.get(key)]


def _detach_orphan_records():
    """What deleting a certificate through the service does, for the rows a file deleted
    behind it: SQLite gives their ids to the next certificates of the worker."""
    if not _SESSION_APP:
        return
    from sqlalchemy import text as _text
    from models import db
    with _SESSION_APP[0].app_context():
        try:
            if {'revoked_serials', 'certificates'} <= set(db.inspect(db.engine).get_table_names()):
                db.session.execute(_text(
                    'UPDATE revoked_serials SET certificate_id = NULL WHERE certificate_id IS NOT NULL'
                    ' AND NOT EXISTS (SELECT 1 FROM certificates c WHERE c.id = revoked_serials.certificate_id)'))
                db.session.commit()
        except Exception as exc:
            # Rolled back: a write refused once must not fail every later file of the worker
            db.session.rollback()
            warnings.warn(f'orphan revocation records not detached: {type(exc).__name__}', stacklevel=1)
        finally:
            db.session.remove()


def _acme_account_ids():
    """The ACME accounts of the shared database, or None without one (a file resets or migrates it)."""
    from tests.acme_accounts_support import account_ids
    try:
        return account_ids(_SESSION_APP[0]) if _SESSION_APP else None
    except Exception:
        return None


def _drop_new_acme_accounts(kept):
    """The ACME accounts a file created leave with it: a later file that lists, counts or pages
    through the accounts sees its own only."""
    from tests.acme_accounts_support import drop_accounts_but
    if kept is None:
        return
    try:
        drop_accounts_but(_SESSION_APP[0], kept)
    except Exception as exc:
        warnings.warn(f'ACME accounts of this file not removed: {type(exc).__name__}: {exc}', stacklevel=1)


@pytest.fixture(autouse=True, scope='module')
def _shared_tables_stay_in_their_module(request):
    """The shared tables and settings before and after each file. What it added to the
    _LEAK_DROPPED tables, its settings and its ACME accounts are removed first; anything else
    it left fails it. UCM_TEST_LEAK_MODE=warn only warns; a file in _LEAK_EXEMPT is never checked."""
    name = os.path.basename(str(request.fspath))
    counts = _leak_counts()
    rows = _leak_rows()
    accounts = _acme_account_ids()
    yield
    if counts is None:
        # This file created the session app: compare with what the app held then
        counts, rows, accounts = (_BASELINE.get(part) for part in ('counts', 'rows', 'accounts'))
    # Counted before the clean-ups, which remove orphan rows with the accounts and CAs they delete
    orphans = {label: n for label, n in (_leak_counts() or {}).items()
               if label == _ORPHAN_RECORDS or label in _ORPHAN_ACME}
    _drop_new_acme_accounts(accounts)
    _drop_new_rows(rows, tables=() if name in _LEAK_EXEMPT else _LEAK_DROPPED)
    after = {**(_leak_counts() or {}), **orphans}
    rows_after = _leak_rows()
    _detach_orphan_records()
    if name in _LEAK_EXEMPT or counts is None:
        return
    changed = sorted(t for t in counts if t in after and after[t] != counts[t])
    left = [t if t.endswith(' content') else f'{t} {after[t] - counts[t]:+d}' for t in changed]
    if rows and rows_after:
        left += _settings_changes(rows[1], rows_after[1])
    if not left:
        return
    message = f'{name} left the shared tables changed: ' + ', '.join(left)
    if _leaks_fail():
        pytest.fail(message)
    warnings.warn(message, stacklevel=1)


def _leaks_fail():
    return os.environ.get('UCM_TEST_LEAK_MODE') != 'warn'


def _drop_planner_statistics():
    """Remove the SQLite planner statistics (sqlite_stat1, and sqlite_stat4 where SQLite is built with
    STAT4; Debian 13's SQLite 3.46 is not) an ANALYZE left; a plan test reads them. The session never stays open."""
    if not _SESSION_APP:
        return
    from sqlalchemy import text as _text
    from models import db
    with _SESSION_APP[0].app_context():
        try:
            if db.engine.dialect.name == 'sqlite':
                db.session.rollback()
                tables = [t for t in ('sqlite_stat1', 'sqlite_stat4')
                          if db.session.execute(_text('SELECT 1 FROM sqlite_master WHERE name = :n'), {'n': t}).first()]
                # Dropping a table leaves the loaded statistics in the connection: empty them, reload, drop
                for table in tables:
                    db.session.execute(_text(f'DELETE FROM {table}'))
                if tables:
                    db.session.execute(_text('ANALYZE sqlite_master'))
                for table in tables:
                    db.session.execute(_text(f'DELETE FROM {table}'))
                    db.session.execute(_text(f'DROP TABLE {table}'))
                db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        finally:
            db.session.remove()


@pytest.fixture(autouse=True, scope='module')
def _planner_statistics_stay_in_their_module():
    """A file that runs ANALYZE (the optimize route) does not hand its statistics to the next one."""
    yield
    _drop_planner_statistics()


def _sweep_deliveries(webhook_endpoints_before=None):
    """Delivery rows must not outlive what they were queued for: SQLite hands a deleted endpoint's or
    binding's id to the next one, which then inherits the old rows. Endpoints a file created go too."""
    if not _SESSION_APP:
        return
    from sqlalchemy import text as _text
    from models import db
    with _SESSION_APP[0].app_context():
        try:
            present = set(db.inspect(db.engine).get_table_names())
            if 'webhook_endpoints' in present and 'webhook_deliveries' in present:
                if webhook_endpoints_before is not None:
                    for (row_id,) in db.session.execute(_text('SELECT id FROM webhook_endpoints')).all():
                        if row_id not in webhook_endpoints_before:
                            db.session.execute(_text('DELETE FROM webhook_deliveries WHERE endpoint_id = :i'), {'i': row_id})
                            db.session.execute(_text('DELETE FROM webhook_endpoints WHERE id = :i'), {'i': row_id})
                db.session.execute(_text('DELETE FROM webhook_deliveries WHERE endpoint_id NOT IN (SELECT id FROM webhook_endpoints)'))
            for kind, table in (('certificate', 'deploy_bindings'), ('crl', 'crl_deploy_bindings')):
                if {'deploy_deliveries', table} <= present:
                    db.session.execute(_text(
                        f"DELETE FROM deploy_deliveries WHERE binding_type = '{kind}' "
                        f'AND binding_id NOT IN (SELECT id FROM {table})'))
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            warnings.warn(f'deliveries not swept: {type(exc).__name__}', stacklevel=1)
        finally:
            db.session.remove()


def _webhook_endpoint_ids():
    if not _SESSION_APP:
        return None
    from sqlalchemy import text as _text
    from models import db
    with _SESSION_APP[0].app_context():
        try:
            if 'webhook_endpoints' not in db.inspect(db.engine).get_table_names():
                return None
            return {row[0] for row in db.session.execute(_text('SELECT id FROM webhook_endpoints')).all()}
        finally:
            db.session.rollback()


@pytest.fixture(autouse=True, scope='module')
def _deliveries_stay_with_their_endpoints():
    """No webhook endpoint a file created, and no delivery without its endpoint or binding, reaches the next file."""
    before = _webhook_endpoint_ids()
    yield
    _sweep_deliveries(before)


def _epoch_row():
    """The stored session epoch: its value, None when absent (a fresh database)."""
    if not _SESSION_APP:
        return None
    from auth.session_epoch import EPOCH_KEY
    from models import SystemConfig, db
    with _SESSION_APP[0].app_context():
        value = db.session.query(SystemConfig.value).filter_by(key=EPOCH_KEY).scalar()
        db.session.rollback()
        return value


@pytest.fixture(autouse=True, scope='module')
def _session_epoch_stays_in_its_module():
    """A restore a file plays advances the epoch; put back the one found before the
    file, or every session a later file opens otherwise reads as begun before it."""
    before = _epoch_row()
    yield
    if not _SESSION_APP or _epoch_row() == before:
        return
    from auth.session_epoch import EPOCH_KEY
    from models import SystemConfig, db
    with _SESSION_APP[0].app_context():
        row = SystemConfig.query.filter_by(key=EPOCH_KEY).first()
        if before is None:
            db.session.delete(row)
        elif row is None:
            db.session.add(SystemConfig(key=EPOCH_KEY, value=before))
        else:
            row.value = before
        db.session.commit()
        db.session.remove()


def _restored_https_row():
    """The stored restored HTTPS pair (shared_files), None when absent."""
    if not _SESSION_APP:
        return None
    from models import SharedFile, db
    from services.shared_files import HTTPS_RESTORED
    with _SESSION_APP[0].app_context():
        content = db.session.query(SharedFile.content).filter_by(name=HTTPS_RESTORED).scalar()
        db.session.rollback()
        return content


@pytest.fixture(autouse=True, scope='module')
def _restored_https_pair_stays_in_its_module():
    """A restore of an archive with an HTTPS pair stores it for a next start no test makes;
    put back what was found before the file, as the epoch above."""
    before = _restored_https_row()
    yield
    if not _SESSION_APP or _restored_https_row() == before:
        return
    from models import SharedFile, db
    from services.shared_files import HTTPS_RESTORED
    with _SESSION_APP[0].app_context():
        db.session.query(SharedFile).filter_by(name=HTTPS_RESTORED).delete()
        if before is not None:
            db.session.add(SharedFile(name=HTTPS_RESTORED, content=before))
        db.session.commit()
        db.session.remove()


def _secret_state():
    """A token under the current database key, and the encrypted values it cannot read."""
    if not _SESSION_APP:
        return None
    from sqlalchemy import text as _text
    from models import db
    from services.database_admin.verify import _probe_secret_value, encrypted_columns
    unreadable = set()
    with _SESSION_APP[0].app_context():
        present = set(db.inspect(db.engine).get_table_names())
        for table, column in encrypted_columns():
            if table not in present:
                continue
            rows = db.session.execute(_text(
                f'SELECT id, "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL'))
            unreadable.update((table, column, row_id) for row_id, value in rows
                              if _probe_secret_value(value)[0] == 'unreadable')
        db.session.rollback()
    return _db_encryption.encrypt_value('session key probe'), unreadable


@pytest.fixture(autouse=True, scope='module')
def _database_key_stays_readable(request):
    """A file must leave the database key it found, and no stored secret that key
    cannot decrypt: either breaks every later backup or migration of the worker."""
    name = os.path.basename(str(request.fspath))
    before = _secret_state()
    yield
    if before is None:
        return
    token, unreadable = before
    _, after = _secret_state()
    problems = []
    if _db_encryption.decrypt_value(token) != 'session key probe':
        problems.append('changed the database encryption key')
    if after - unreadable:
        problems.append('left secrets the database key cannot decrypt: ' + ', '.join(
            f'{t}.{c} id={i}' for t, c, i in sorted(after - unreadable)))
    if not problems:
        return
    message = f'{name} ' + '; '.join(problems)
    if _leaks_fail():
        pytest.fail(message)
    warnings.warn(message, stacklevel=1)


@pytest.fixture(autouse=True, scope='module')
def _jobs_end_in_their_module(request):
    """A job thread a file started ends before the next file: a restore finishing later
    revokes the sessions that file holds. Declared last, so it runs before the checks above."""
    yield
    from services.jobs import runner
    with runner._local_lock:
        running = dict(runner._local_done)
    left = [job_id for job_id, done in running.items() if not done.wait(60)]
    if not left:
        return
    message = f'{os.path.basename(str(request.fspath))} left jobs running: {", ".join(left)}'
    if _leaks_fail():
        pytest.fail(message)
    warnings.warn(message, stacklevel=1)


@pytest.fixture(scope='module')
def drop_new_cas_and_certificates(app):
    """Deletes what a module created above the ids present before it: the ACME orders, ACME
    domains, ACME local domains, CRL deploy bindings, certificate policies and SCEP profiles
    that would block a CA, then certificates, then CAs (children first, until a pass removes
    nothing). Yields the cleanup itself, which runs once however often it is called."""
    from models import db, CA, Certificate
    from models.acme_models import AcmeDomain, AcmeLocalDomain, AcmeOrder
    from models.deploy import CRLDeployBinding
    from models.policy import CertificatePolicy
    from models.scep import ScepProfile
    from services.ca_service import CAService
    from services.cert_service import CertificateService
    import warnings

    def _top(model):
        with app.app_context():
            return db.session.query(db.func.max(model.id)).scalar() or 0
    # What blocks deleting a CA goes with it
    blockers = (AcmeOrder, AcmeDomain, AcmeLocalDomain, CRLDeployBinding, CertificatePolicy, ScepProfile)
    floors = {m: _top(m) for m in (Certificate, CA, *blockers)}

    def _ids(model):
        return [row.id for row in model.query.filter(model.id > floors[model]).order_by(model.id.desc())]

    def _try(delete, row_id, errors):
        try:
            return delete(row_id)
        except Exception as exc:
            db.session.rollback()
            errors[row_id] = exc
            return False

    done = []

    def cleanup():
        if done:
            return
        done.append(True)
        with app.app_context():
            for model in blockers:
                for row in model.query.filter(model.id > floors[model]).all():
                    db.session.delete(row)
                db.session.commit()
            errors = {}
            for row_id in _ids(Certificate):
                _try(CertificateService.delete_certificate, row_id, errors)
            for row_id, exc in errors.items():
                warnings.warn(f'drop_new_cas_and_certificates kept certificate {row_id}: {exc}', stacklevel=1)
            pending, errors = _ids(CA), {}
            while pending:
                left = [i for i in pending if not _try(CAService.delete_ca, i, errors)]
                if len(left) == len(pending):
                    break
                pending = left
            # A CA refused on one pass is often deleted once its children are gone: only the last word counts
            for row_id in _ids(CA):
                warnings.warn(f'drop_new_cas_and_certificates kept CA {row_id}: {errors.get(row_id)}', stacklevel=1)
            db.session.remove()
    yield cleanup
    cleanup()


@pytest.fixture(scope='module')
def drop_new_config_rows(app, request):
    """Deletes the policies, SCEP profiles, templates and HSM providers (with their keys) a
    module created above the ids present before it, after the module's CAs and certificates
    when it uses drop_new_cas_and_certificates: those hold templates and HSM keys."""
    from models import db, HsmKey, HsmProvider
    from models.certificate_template import CertificateTemplate
    from models.policy import CertificatePolicy
    from models.scep import ScepProfile
    models = (CertificatePolicy, ScepProfile, CertificateTemplate, HsmKey, HsmProvider)
    drop_cas = (request.getfixturevalue('drop_new_cas_and_certificates')
                if 'drop_new_cas_and_certificates' in request.fixturenames else None)

    def _top(model):
        with app.app_context():
            return db.session.query(db.func.max(model.id)).scalar() or 0
    floors = {m: _top(m) for m in models}
    yield
    if drop_cas is not None:
        drop_cas()
    with app.app_context():
        errors = {}
        for _ in range(2):
            for model in models:
                for row in model.query.filter(model.id > floors[model]).all():
                    key = (model.__name__, row.id)
                    try:
                        db.session.delete(row)
                        db.session.commit()
                        errors.pop(key, None)
                    except Exception as exc:
                        db.session.rollback()
                        errors[key] = exc
        import warnings
        for model in models:
            for row in model.query.filter(model.id > floors[model]).all():
                key = (model.__name__, row.id)
                warnings.warn(f'drop_new_config_rows kept {key[0]} {key[1]}: {errors.get(key)}', stacklevel=1)
        db.session.remove()


@pytest.fixture
def root_log_as_it_was():
    """The root logger gets back its handlers and level: a create_app of the test replaced
    them, and no later test of this worker would log until the next one."""
    import logging
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield root
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def no_profiles_key(app):
    """No `acme_profiles` row before the test, whatever ran earlier on this worker, nor after
    it: the teardown runs even when an assertion fails halfway."""
    def drop():
        from models import db, SystemConfig
        with app.app_context():
            db.session.rollback()
            SystemConfig.query.filter_by(key='acme_profiles').delete()
            db.session.commit()
    drop()
    yield
    drop()


@pytest.fixture(scope='module')
def drop_new_users(app):
    """Deletes, through the admin route, the accounts a module created (ids above the
    highest one before it), so a user it made never reaches the next file."""
    from models import User, db

    def _top():
        with app.app_context():
            return db.session.query(db.func.max(User.id)).scalar() or 0
    floor = _top()
    yield
    with app.app_context():
        # The session admin can be seeded during the first module: never one of its own
        made = [u.id for u in User.query.filter(User.id > floor, User.username != 'admin').order_by(User.id)]
    if not made:
        return
    admin = app.test_client()
    r = admin.post('/api/v2/auth/login', json={'username': 'admin', 'password': 'changeme123'})
    assert r.status_code == 200, r.data
    import warnings
    for user_id in made:
        with app.app_context():
            # A pending approval of the account would refuse its deletion
            from models.policy import ApprovalRequest
            ApprovalRequest.query.filter_by(requester_id=user_id, status='pending').delete()
            db.session.commit()
        r = admin.delete(f'/api/v2/users/{user_id}')
        if r.status_code != 200:
            warnings.warn(f'drop_new_users could not delete user {user_id}: HTTP {r.status_code} {r.data[:200]}')


def sandbox_paths(application, replaced=None):
    """Point the file paths at a temp tree; returns it and the Config values replaced.
    `replaced` may be the caller's dict, filled as it goes, for a partial undo.

    The restore writes the HTTPS certificate and key where the configuration
    points and the backup routes write archives to the configured directory:
    left at /etc/ucm and /opt/ucm, a run would replace the installed service's files.
    """
    from config.settings import Config as _Config
    sandbox = Path(tempfile.mkdtemp(prefix='ucm-test-paths-'))
    if replaced is None:
        replaced = {}
    for name, relative in (
        ('HTTPS_CERT_PATH', 'etc/https_cert.pem'),
        ('HTTPS_KEY_PATH', 'etc/https_key.pem'),
        ('DATA_DIR', 'data'),
        ('BACKUP_DIR', 'data/backups'),
        ('CA_DIR', 'data/ca'),
        ('CRL_DIR', 'data/crl'),
        ('CERT_DIR', 'data/certs'),
        ('PRIVATE_DIR', 'data/private'),
    ):
        if not hasattr(_Config, name):
            continue
        target = sandbox / relative
        (target.parent if target.suffix else target).mkdir(parents=True, exist_ok=True)
        replaced[name] = getattr(_Config, name)
        setattr(_Config, name, target)
        application.config[name] = target
    return sandbox, replaced


def configure_test_app(application):
    application.config['TESTING'] = True
    application.config['WTF_CSRF_ENABLED'] = False
    # Deterministic FQDN: the CA OCSP/CDP/AIA auto-URLs must not depend on `hostname -f`.
    application.config['FQDN'] = 'ucm.test'
    # Fail a request the real server would refuse (a non Latin-1 response header).
    from tests.header_guard import guard_latin1_headers
    guard_latin1_headers(application)


# The session database never hands out an id twice, as PostgreSQL never does: a file's
# cleanup frees ids, and audit or queue rows naming them must not reach the next file.
_SESSION_ENGINE = {'building': False, 'engine': None}


def _is_session_engine(connection):
    if connection.dialect.name != 'sqlite':
        return False
    if _SESSION_ENGINE['engine'] is not None:
        return connection.engine is _SESSION_ENGINE['engine']
    if not _SESSION_ENGINE['building']:
        return False
    from flask import has_app_context
    from models import db
    return has_app_context() and connection.engine is db.engine


def _autoincrement_on(table, connection, **kw):
    if _is_session_engine(connection):
        table.info['_flk_autoincrement'] = table.dialect_options['sqlite']['autoincrement']
        table.dialect_options['sqlite']['autoincrement'] = True


def _autoincrement_restored(table, connection, **kw):
    # The model metadata stays as the product declares it for every other database
    if '_flk_autoincrement' in table.info:
        table.dialect_options['sqlite']['autoincrement'] = table.info.pop('_flk_autoincrement')


from sqlalchemy import Table as _SaTable, event as _sa_event  # noqa: E402
_sa_event.listen(_SaTable, 'before_create', _autoincrement_on)
_sa_event.listen(_SaTable, 'after_create', _autoincrement_restored)


@pytest.fixture(scope='session')
def app():
    """Create Flask app with test configuration (shared across all tests)."""
    os.environ['SECRET_KEY'] = 'test-secret-key-for-testing'
    os.environ['UCM_ENV'] = 'test'
    os.environ['HTTP_REDIRECT'] = 'false'
    os.environ['INITIAL_ADMIN_PASSWORD'] = 'changeme123'
    os.environ['CSRF_DISABLED'] = 'true'
    os.environ['UCM_DEV_MODE'] = 'true'

    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
        os.environ['UCM_DATABASE_PATH'] = f.name
        temp_db = f.name

    from app import create_app
    if _pg_app.ENABLED:
        application = _pg_app.session_app(create_app, 'testing')
    else:
        _SESSION_ENGINE['building'] = True
        try:
            application = create_app('testing')
        finally:
            _SESSION_ENGINE['building'] = False
        from models import db as _db
        with application.app_context():
            _SESSION_ENGINE['engine'] = _db.engine

    _sandbox, _ = sandbox_paths(application)
    configure_test_app(application)

    # Module fixtures are built before the per-test autouse that clears the flag.
    clear_admin_password_flag(application)
    _SESSION_APP.append(application)
    _BASELINE.update(counts=_leak_counts(), rows=_leak_rows(), accounts=_acme_account_ids())
    yield application
    _SESSION_APP.clear()
    _SESSION_ENGINE['engine'] = None
    if _pg_app.ENABLED:
        from models import db as _db
        with application.app_context():
            _db.session.remove()
            _db.engine.dispose()
        _pg_app.drop_schema()

    if os.path.exists(temp_db):
        os.unlink(temp_db)
    shutil.rmtree(_sandbox, ignore_errors=True)


@pytest.fixture
def client(app):
    """Unauthenticated Flask test client, one per test.

    It used to be session-scoped, so six thousand tests shared one cookie jar
    and one server-side session. Tests asserting 401 failed intermittently
    with a 200 and a full payload: something in the worker had filled that
    session. A client with nothing to authenticate has no state worth sharing.
    """
    return app.test_client()


class _ReloggingClient:
    """A test client that signs back in when its session disappears.

    A restore revokes every session that existed before it, the caller's
    included — that is the point of it. The session-scoped client would then
    fail every later test in the worker, so it signs in again once and replays
    the request, the way a person would.
    """

    def __init__(self, client, login):
        self._client = client
        self._login = login

    @staticmethod
    def _uploads(kwargs):
        """The bytes of each in-memory file of a multipart body, read before the first
        attempt consumes it: (field, position or None, bytes, the other tuple items)."""
        data = kwargs.get('data')
        kept = []
        for field, value in (data.items() if isinstance(data, dict) else ()):
            for at, item in enumerate(value) if isinstance(value, list) else [(None, value)]:
                if isinstance(item, tuple) and hasattr(item[0], 'getvalue'):
                    kept.append((field, at, item[0].getvalue(), item[1:]))
        return kept

    def _call(self, method, *args, **kwargs):
        uploads = self._uploads(kwargs)
        response = getattr(self._client, method)(*args, **kwargs)
        if response.status_code != 401:
            return response
        self._login(self._client)
        # The first attempt consumed the streams: the replay gets fresh ones
        for field, at, content, rest in uploads:
            fresh = (io.BytesIO(content), *rest)
            if at is None:
                kwargs['data'][field] = fresh
            else:
                kwargs['data'][field][at] = fresh
        try:
            return getattr(self._client, method)(*args, **kwargs)
        except ValueError:
            # A stream that is not in memory cannot be replayed; the original
            # answer is what the test asked for.
            return response

    def get(self, *a, **k): return self._call('get', *a, **k)
    def post(self, *a, **k): return self._call('post', *a, **k)
    def put(self, *a, **k): return self._call('put', *a, **k)
    def patch(self, *a, **k): return self._call('patch', *a, **k)
    def delete(self, *a, **k): return self._call('delete', *a, **k)

    def __getattr__(self, name):
        return getattr(self._client, name)


_SHARED_ADMIN = []


@pytest.fixture(scope='session')
def auth_client(app):
    """Authenticated Flask test client (admin role)."""
    client = admin_client(app)
    _SHARED_ADMIN.append(client)
    yield client
    _SHARED_ADMIN.clear()


@pytest.fixture(autouse=True, scope='module')
def _shared_admin_signed_in_per_module():
    """A file starts with the shared admin signed in: an earlier file's restore, or the epoch put
    back after it, ends its session, and only an HTTP 401 signs it back in, not a socket handshake."""
    for client in _SHARED_ADMIN:
        try:
            client.get('/api/v2/account/profile')
        except AssertionError as e:  # a failed sign-in stays the failure of the tests that use the client
            warnings.warn(f'shared admin not signed back in before this module: {e}')
    yield


def admin_client(app):
    def login(client):
        r = client.post('/api/v2/auth/login',
                        data=json.dumps({'username': 'admin',
                                         'password': 'changeme123'}),
                        content_type='application/json')
        assert r.status_code == 200, f'Admin login failed: {r.data}'
        return r

    c = app.test_client()
    login(c)
    return _ReloggingClient(c, login)


@pytest.fixture(scope='module')
def viewer_client(app):
    """Authenticated test client with viewer role (read-only)."""
    admin = app.test_client()
    r = admin.post('/api/v2/auth/login',
                   data=json.dumps({'username': 'admin', 'password': 'changeme123'}),
                   content_type='application/json')
    assert r.status_code == 200

    from models import User
    with app.app_context():
        existed = User.query.filter_by(username='viewer_test').first() is not None

    # Create viewer user
    r = admin.post('/api/v2/users',
                   data=json.dumps({
                       'username': 'viewer_test',
                       'password': 'ViewerPass123!',
                       'email': 'viewer@test.local',
                       'role': 'viewer'
                   }),
                   content_type='application/json')

    # Login as viewer
    vc = app.test_client()
    r = vc.post('/api/v2/auth/login',
                data=json.dumps({'username': 'viewer_test', 'password': 'ViewerPass123!'}),
                content_type='application/json')
    # Fallback — if viewer creation failed (already exists), just return admin
    yield vc if r.status_code == 200 else admin
    # The account goes with the module unless it was there before
    if not existed:
        with app.app_context():
            user = User.query.filter_by(username='viewer_test').first()
            user_id = user.id if user else None
        if user_id is not None:
            # A fresh admin session: the module may have ended the one opened at setup
            import warnings
            fresh = app.test_client()
            fresh.post('/api/v2/auth/login',
                       data=json.dumps({'username': 'admin', 'password': 'changeme123'}),
                       content_type='application/json')
            r = fresh.delete(f'/api/v2/users/{user_id}')
            if r.status_code != 200:
                warnings.warn(f'viewer_client could not delete viewer_test: HTTP {r.status_code}')


# ============================================================
# Factory fixtures
# ============================================================

@pytest.fixture(scope='session')
def create_ca(auth_client):
    """Factory fixture to create a root CA. Returns CA dict."""
    return ca_factory(auth_client)


def ca_factory(auth_client):
    _counter = [0]

    def _create(cn=None, **kwargs):
        _counter[0] += 1
        data = {
            'type': 'root',
            'commonName': cn or f'Test CA {_counter[0]}',
            'organization': 'Test Org',
            'country': 'US',
            'state': 'CA',
            'locality': 'Test City',
            'keyAlgo': 'RSA',
            'keySize': 2048,
            'validityYears': 10,
            'hashAlgorithm': 'sha256',
        }
        # keyAlgo is the API's field; keyType stays accepted from callers
        if 'keyType' in kwargs:
            data['keyAlgo'] = kwargs.pop('keyType')
        data.update(kwargs)
        r = auth_client.post('/api/v2/cas',
                             data=json.dumps(data),
                             content_type='application/json')
        assert r.status_code in (200, 201), f'Create CA failed ({r.status_code}): {r.data}'
        result = json.loads(r.data)
        return result.get('data', result)
    return _create


@pytest.fixture(scope='session')
def create_cert(auth_client, create_ca):
    """Factory fixture to create a certificate. Returns cert dict.

    The default CA is remembered across the session, and one test resets the
    database for real (`test_database_reset_records_itself`). SQLite then hands
    the cached id to the next CA created, possibly one that cannot sign, so the
    cache is checked by refid and rebuilt when the row is gone or is another CA.
    """
    return cert_factory(auth_client, create_ca)


def cert_factory(auth_client, create_ca):
    _ca_cache = {}
    _counter = [0]

    def _default_ca():
        cached = _ca_cache.get('default')
        if cached:
            r = auth_client.get(f'/api/v2/cas/{cached[0]}')
            if r.status_code == 200 and (json.loads(r.data).get('data') or {}).get('refid') == cached[1]:
                return cached[0]
        ca = create_ca(cn='Default Test CA')
        _ca_cache['default'] = (ca.get('id', ca.get('ca_id', 1)), ca.get('refid'))
        return _ca_cache['default'][0]

    def _create(cn=None, ca_id=None, **kwargs):
        _counter[0] += 1
        if ca_id is None:
            ca_id = _default_ca()

        data = {
            'cn': cn or f'test-cert-{_counter[0]}.example.com',
            'ca_id': ca_id,
            'validity_days': 365,
        }
        data.update(kwargs)

        def _post():
            return auth_client.post('/api/v2/certificates',
                                    data=json.dumps(data),
                                    content_type='application/json')

        r = _post()
        assert r.status_code in (200, 201), f'Create cert failed ({r.status_code}): {r.data}'
        result = json.loads(r.data)
        return result.get('data', result)
    return _create


@pytest.fixture(scope='session')
def create_user(auth_client):
    """Factory fixture to create a user. Returns user dict."""
    return user_factory(auth_client)


def user_factory(auth_client):
    _counter = [0]

    def _create(username=None, role='operator', **kwargs):
        _counter[0] += 1
        data = {
            'username': username or f'testuser{_counter[0]}',
            'password': 'TestPass123!',
            'email': f'testuser{_counter[0]}@test.local',
            'role': role,
        }
        data.update(kwargs)
        r = auth_client.post('/api/v2/users',
                             data=json.dumps(data),
                             content_type='application/json')
        # If the username already exists in the shared session DB (e.g. a
        # rerun or shard collision in CI), fetch and return it instead of
        # failing with 500. Tests treat the user as ephemeral context.
        if r.status_code in (409, 500):
            r2 = auth_client.get('/api/v2/users')
            if r2.status_code == 200:
                users = json.loads(r2.data).get('data', [])
                for u in users:
                    if u.get('username') == data['username']:
                        return u
        assert r.status_code in (200, 201), f'Create user failed ({r.status_code}): {r.data}'
        result = json.loads(r.data)
        return result.get('data', result)
    return _create


@pytest.fixture
def dual_control_at_its_default(app):
    """No stored key_recovery_dual_control row before or after the test: the default (on) applies."""
    from models import db, SystemConfig

    def _delete():
        with app.app_context():
            SystemConfig.query.filter_by(key='key_recovery_dual_control').delete()
            db.session.commit()

    _delete()
    yield
    _delete()


@pytest.fixture
def clear_acme_public_vhost_settings(app):
    """Clear acme_public_* SystemConfig before and after tests that set them."""
    from models import db, SystemConfig

    keys = ('acme_public_vhost', 'acme_public_port', 'acme_public_tls_cert_id')

    def _delete_keys():
        with app.app_context():
            SystemConfig.query.filter(
                SystemConfig.key.in_(keys)
            ).delete(synchronize_session=False)
            db.session.commit()

    _delete_keys()
    yield
    _delete_keys()


@pytest.fixture
def set_acme_public_config(app, clear_acme_public_vhost_settings):
    """Callable fixture: persist acme_public_vhost/port SystemConfig rows.

    Depends on clear_acme_public_vhost_settings so any value set here is
    removed after the test (shared session-scoped DB).
    """
    from models import db, SystemConfig

    def _set(vhost: str = '', port: str = '443'):
        with app.app_context():
            for key, value in (
                ('acme_public_vhost', vhost),
                ('acme_public_port', port),
            ):
                row = SystemConfig.query.filter_by(key=key).first()
                if not row:
                    row = SystemConfig(key=key)
                    db.session.add(row)
                row.value = value
            db.session.commit()

    return _set


# ============================================================
# Helpers
# ============================================================

def get_json(response):
    """Parse JSON response, return dict."""
    return json.loads(response.data)


def assert_success(response, status=200):
    """Assert response is successful and return parsed data."""
    assert response.status_code == status, \
        f'Expected {status}, got {response.status_code}: {response.data[:500]}'
    data = json.loads(response.data)
    return data.get('data', data)


def assert_error(response, status):
    """Assert response is an error with given status code."""
    assert response.status_code == status, \
        f'Expected {status}, got {response.status_code}: {response.data[:500]}'


def assert_refused(response, status, message, prefix=False):
    """The exact status and the exact message (or its start) of an error answer."""
    assert_error(response, status)
    said = (json.loads(response.data) or {}).get('message') or ''
    assert (said.startswith(message) if prefix else said == message), said


def clean_dangling_rows(app):
    """Delete rows of the shared test database that break its own schema.

    The suite's database is shared by every file of a worker and is not
    guaranteed to satisfy its own foreign keys: it is written by fixtures that
    bypass the routes, and SQLite enforces nothing. Anything that reads it as
    a *database* rather than as a fixture — the migration, which refuses to
    copy rows PostgreSQL would reject — then fails depending on which files
    ran before it.

    Returns the number of rows removed, so a caller can say so.
    """
    from sqlalchemy import text as _text
    from models import db as _db
    from services.database_admin.helpers import _force_register_all_models

    _force_register_all_models()
    removed = 0
    with app.app_context():
        row_key = 'ctid' if _db.engine.dialect.name == 'postgresql' else 'rowid'
        present = set(_db.inspect(_db.engine).get_table_names())
        for table in reversed(_db.metadata.sorted_tables):
            if table.name not in present:
                continue
            for constraint in table.foreign_key_constraints:
                elements = list(constraint.elements)
                child = [e.parent.name for e in elements]
                parent_table = elements[0].column.table.name
                parent = [e.column.name for e in elements]
                if parent_table not in present:
                    continue
                on = ' AND '.join(
                    f'c."{a}" = p."{b}"' for a, b in zip(child, parent))
                not_null = ' AND '.join(f'c."{a}" IS NOT NULL' for a in child)
                result = _db.session.execute(_text(
                    f'DELETE FROM "{table.name}" WHERE {row_key} IN ('
                    f'  SELECT c.{row_key} FROM "{table.name}" c '
                    f'  LEFT JOIN "{parent_table}" p ON {on} '
                    f'  WHERE {not_null} AND p."{parent[0]}" IS NULL)'))
                removed += result.rowcount or 0
        if removed:
            _db.session.commit()
        else:
            _db.session.rollback()
    return removed


def clean_unreadable_secrets(app):
    """Delete rows of the shared test database whose secrets do not decrypt.

    Companion to :func:`clean_dangling_rows`, for the same reason: fixtures
    write placeholder values into encrypted columns, and a key rotated by one
    file leaves rows the current key cannot read. Anything that reads this
    database as a *database* rather than as a fixture then refuses it, by
    design -- a migration will not copy a secret it cannot prove survived.

    Returns the number of rows removed.
    """
    from sqlalchemy import text as _text
    from models import db as _db

    removed = 0
    with app.app_context():
        from services.database_admin.verify import encrypted_columns
        from services.backup.key_material import decrypt_stored_secret

        is_pg = _db.engine.dialect.name == 'postgresql'
        row_key = 'ctid' if is_pg else 'rowid'
        match = 'ctid = CAST(:rowid AS tid)' if is_pg else 'rowid = :rowid'
        present = set(_db.inspect(_db.engine).get_table_names())
        for table, column in encrypted_columns():
            if table not in present:
                continue
            try:
                rows = _db.session.execute(_text(
                    f'SELECT {row_key}, "{column}" FROM "{table}" '
                    f'WHERE "{column}" IS NOT NULL')).fetchall()
            except Exception:
                _db.session.rollback()
                continue
            doomed = []
            for rowid, value in rows:
                if not isinstance(value, str) or not value:
                    continue
                try:
                    decrypt_stored_secret(value, label=f'{table}.{column}')
                except Exception:
                    doomed.append(rowid)
            for rowid in doomed:
                _db.session.execute(_text(
                    f'DELETE FROM "{table}" WHERE {match}'),
                    {'rowid': rowid})
                removed += 1
        if removed:
            _db.session.commit()
        else:
            _db.session.rollback()
    return removed


@contextlib.contextmanager
def pg_bench_exclusive():
    """Exclusive use of the shared PostgreSQL bench (public schema).

    Three files reset that schema with ``DROP SCHEMA public CASCADE``. On
    different xdist workers they empty each other's target mid-test, so the
    opt-in PostgreSQL run only passed sequentially.
    """
    lock_path = Path(tempfile.gettempdir()) / 'ucm-pg-bench.lock'
    with open(lock_path, 'w') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# Post-quantum fixtures (mldsa_key, mldsa_csr, mldsa_ca), read from files made by OpenSSL 3.5
from tests.pqc_fixtures import mldsa_ca, mldsa_csr, mldsa_key  # noqa: E402,F401


@pytest.fixture
def no_serial_index(app):
    """An installation whose migration 142 is still pending: two rows may share one serial
    under a CA (the duplicates the renewal paths claim together). Recreated afterwards."""
    from sqlalchemy import text
    from models import db
    from utils.serial_duplicates import _COVERED, INDEX
    create = f'CREATE UNIQUE INDEX IF NOT EXISTS {INDEX} ON certificates (caref, serial_number) WHERE {_COVERED}'
    with app.app_context():
        db.session.execute(text(f'DROP INDEX IF EXISTS {INDEX}'))
        db.session.commit()
    # Twins a test leaves behind would keep the index from coming back
    purge = (f"DELETE FROM certificates WHERE {_COVERED} AND id NOT IN "
             f"(SELECT MIN(id) FROM certificates WHERE {_COVERED} GROUP BY caref, serial_number)")
    try:
        yield
    finally:
        with app.app_context():
            db.session.rollback()
            db.session.execute(text(purge))
            db.session.execute(text(create))
            db.session.commit()


@pytest.fixture(autouse=True)
def _hostname_lookup_cache_cleared():
    """`hostname -f` is memoised per process: no test inherits another's lookup."""
    from config import settings
    settings._system_hostname_fqdn.cache_clear()
    yield
    settings._system_hostname_fqdn.cache_clear()

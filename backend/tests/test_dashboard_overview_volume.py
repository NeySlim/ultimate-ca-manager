"""The overview routes run a fixed number of SQL statements whatever the table
sizes: with 5,000 certificates each GET stays within a small statement budget."""
import threading
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event, insert

from models import Certificate, db
from utils.datetime_utils import utc_now

# Constant whatever the table sizes; the health overview's three setting witnesses cost one statement each,
# the strict readers witness three when the certificate and CA rows changed since its last read; the queue reads
# four tables for the revocations not published, two for the alerts, and up to six more when it lists such rows
BUDGET = 25
ROUTES = ('/api/v2/dashboard/queue', '/api/v2/dashboard/health?days=30',
          '/api/v2/dashboard/compliance', '/api/v2/dashboard/issuance?days=90',
          '/api/v2/dashboard/expirations?days=365', '/api/v2/dashboard/revocation?limit=100',
          '/api/v2/certificates/compliance')
MARK = 'dashboard-volume'


def _count(app, call):
    """Statements the engine runs on this thread during call(); another thread's are not its cost."""
    statements, mine = [], threading.get_ident()
    with app.app_context():
        engine = db.engine

    def listener(*args):
        if threading.get_ident() == mine:
            statements.append(args[2])
    event.listen(engine, 'before_cursor_execute', listener)
    try:
        result = call()
    finally:
        event.remove(engine, 'before_cursor_execute', listener)
    return statements, result


def _get(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return r


@pytest.fixture(scope='module', autouse=True)
def allowlist_kept():
    """The admin allowlist, the only cache on these routes read again after a delay (5 s), is
    kept for the module: a warm-up slower than that must not count its reload."""
    from utils import admin_allowlist
    saved = admin_allowlist._CACHE_TTL_SECONDS
    admin_allowlist._CACHE_TTL_SECONDS = 3600.0
    yield
    admin_allowlist._CACHE_TTL_SECONDS = saved


def _warm(client, url):
    """A request that leaves every cache read on the path fresh for the one measured next."""
    from utils import admin_allowlist
    admin_allowlist.invalidate_cache()
    _get(client, url)


def _measure(app, client, url, pause=lambda: None):
    """Statements of one GET after a warm-up request."""
    _warm(client, url)
    pause()
    return _count(app, lambda: _get(client, url))[0]


@pytest.fixture(scope='module')
def empty_counts(app, auth_client):
    """Statements per route before the volume is loaded (after a warm-up request)."""
    return {url: _measure(app, auth_client, url) for url in ROUTES}


@pytest.fixture(scope='module')
def many_certificates(app, empty_counts):
    now = utc_now()
    rows = [{
        'refid': str(uuid.uuid4()), 'descr': MARK, 'crt': 'not parsed', 'source': ('manual', 'acme', 'est')[i % 3],
        'key_algo': 'RSA 2048' if i % 2 else 'EC secp256r1', 'key_bits': 2048 if i % 2 else 256,
        'sig_hash': 'sha1' if i % 7 == 0 else 'sha256', 'cert_type': 'server_cert', 'revoked': False,
        'archived': False, 'valid_from': now - timedelta(days=i % 60),
        'valid_to': now + timedelta(days=1 + i % 500), 'created_at': now - timedelta(days=i % 60),
    } for i in range(5000)]
    with app.app_context():
        db.session.execute(insert(Certificate.__table__), rows)
        db.session.commit()
    yield
    with app.app_context():
        Certificate.query.filter_by(descr=MARK).delete(synchronize_session=False)
        db.session.commit()


@pytest.mark.parametrize('name, args', [
    ('work_queue', (100,)), ('protocol_health', (30,)), ('compliance_summary', ()), ('issuance', (90,)),
    ('revocation_coverage', (100,)), ('compliance_score', ())])
def test_each_aggregate_stays_within_the_budget(app, many_certificates, name, args):
    from services import dashboard_aggregates
    with app.app_context():
        statements, _ = _count(app, lambda: getattr(dashboard_aggregates, name)(db.session, *args))
        db.session.rollback()
    assert len(statements) <= BUDGET, '\n'.join(statements)


@pytest.mark.parametrize('name, args', [('work_queue', (100,)), ('revocation_coverage', (100,)),
                                        ('compliance_score', ()), ('compliance_summary', ())])
def test_the_budget_holds_whatever_the_number_of_cas(app, many_certificates, name, args):
    """CAs left by earlier tests of the process do not add statements: the chain walks are cached."""
    from services import dashboard_aggregates
    from tests.chain_cache_support import cas_in_database
    with cas_in_database(app, 12), app.app_context():
        statements, _ = _count(app, lambda: getattr(dashboard_aggregates, name)(db.session, *args))
        db.session.rollback()
    assert len(statements) <= BUDGET, '\n'.join(statements)


@pytest.mark.parametrize('url', ROUTES)
def test_a_request_runs_as_many_statements_on_5000_rows_as_on_none(app, auth_client, empty_counts,
                                                                   many_certificates, url):
    statements = _measure(app, auth_client, url)
    assert len(statements) == len(empty_counts[url]), '\n\n'.join(
        ('\n'.join(statements), '--- before the volume:', '\n'.join(empty_counts[url])))


@pytest.mark.parametrize('url', ROUTES)
def test_a_warm_up_slower_than_the_allowlist_cache_counts_the_same(app, auth_client, monkeypatch, url):
    steady = _measure(app, auth_client, url)
    real = time.monotonic
    # More than the allowlist's 5 s between the warm-up and the counted request (a loaded runner)
    slow = _measure(app, auth_client, url,
                    pause=lambda: monkeypatch.setattr(time, 'monotonic', lambda: real() + 60))
    assert len(slow) == len(steady), '\n'.join(slow)


def test_a_statement_of_another_thread_is_not_counted(app, auth_client):
    from sqlalchemy import text

    def elsewhere():
        with app.app_context():
            db.session.execute(text('SELECT 1'))
            db.session.remove()

    def call():
        _get(auth_client, ROUTES[0])
        worker = threading.Thread(target=elsewhere)
        worker.start()
        worker.join()
    _warm(auth_client, ROUTES[0])
    assert len(_count(app, call)[0]) == len(_measure(app, auth_client, ROUTES[0]))

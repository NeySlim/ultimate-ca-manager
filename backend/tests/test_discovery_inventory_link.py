"""A certificate or a CA is stored, renewed or deleted whatever becomes of the discovery (#531): the
endpoints seen are told after the commit, for a bounded time, and the next scan makes up for the rest."""
import base64
import threading
import time
import uuid

import pytest
from sqlalchemy import text

from models import CA, Certificate, DiscoveredCertificate, db
from services.discovery import DiscoveryService, ledger
from tests.test_discovery_host_results import cert, events, new_run, scan, tag  # noqa: F401 - fixtures
from tests.test_ssl_checker_chain import _issue, _pem

FAILING = {
    'sqlite': ["CREATE TRIGGER disc_fails BEFORE UPDATE ON discovered_certificates "
               "BEGIN SELECT RAISE(ABORT, 'discovery down'); END"],
    'postgresql': ["CREATE FUNCTION disc_fails() RETURNS trigger LANGUAGE plpgsql AS "
                   "$$ BEGIN RAISE EXCEPTION 'discovery down'; END $$",
                   "CREATE TRIGGER disc_fails BEFORE UPDATE ON discovered_certificates "
                   "FOR EACH ROW EXECUTE FUNCTION disc_fails()"]}
MENDED = {'sqlite': ['DROP TRIGGER IF EXISTS disc_fails'],
          'postgresql': ['DROP TRIGGER IF EXISTS disc_fails ON discovered_certificates',
                         'DROP FUNCTION IF EXISTS disc_fails()']}


def _run(statements):
    for statement in statements[db.engine.dialect.name]:
        db.session.execute(text(statement))
    db.session.commit()


def _postgres_only():
    if db.engine.dialect.name != 'postgresql':
        pytest.skip('row locks are PostgreSQL\'s')


def stored(pem):
    return base64.b64encode(pem.encode()).decode()


def digest(pem):
    from services.discovery.fingerprint import _fingerprint
    return _fingerprint(stored(pem))


@pytest.fixture
def seen(app, tag):  # noqa: F811
    """seen(pem, n=1): the endpoints that serve *pem*, not in the inventory; everything goes after the test."""
    refids = []

    def make(pem, count=1):
        rows = [DiscoveredCertificate(target=f'{tag}-{uuid.uuid4().hex[:6]}', port=443, status='unmanaged',
                                      subject='CN=seen', fingerprint_sha256=digest(pem)) for _ in range(count)]
        db.session.add_all(rows)
        db.session.commit()
        return [r.id for r in rows]
    make.certificate = lambda pem: refids.append(uuid.uuid4().hex) or Certificate(
        refid=refids[-1], descr=tag, crt=stored(pem))
    yield make
    with app.app_context():
        db.session.rollback()
        _run(MENDED)
        DiscoveredCertificate.query.filter(DiscoveredCertificate.target.like(f'{tag}%')).delete(
            synchronize_session=False)
        for row in Certificate.query.filter(Certificate.refid.in_(refids)):
            db.session.delete(row)
        db.session.commit()


def state(row_id):
    db.session.rollback()
    row = db.session.get(DiscoveredCertificate, row_id)
    return row.status, row.ucm_certificate_id


def test_a_discovery_that_fails_does_not_fail_an_import(app, auth_client, seen, tag, monkeypatch, caplog):  # noqa: F811
    pem = _pem(_issue(f'{tag}.test')[0])
    with app.app_context():
        [row_id] = seen(pem)
        _run(FAILING)
        r = auth_client.post('/api/v2/certificates/import', content_type='multipart/form-data', data={
            'pem_content': pem, 'import_key': 'false', 'update_existing': 'false'})
        assert r.status_code == 201, r.data
        number = r.get_json()['data']['id']
        assert db.session.get(Certificate, number).crt and state(row_id) == ('unmanaged', None)
        assert 'discovery' in caplog.text.lower()
        _run(MENDED)
        # The next scan makes up for it
        target = db.session.get(DiscoveredCertificate, row_id).target
        scan(monkeypatch, tag, {target: cert(target, 443, digest(pem))})
        assert state(row_id) == ('managed', number)
        db.session.delete(db.session.get(Certificate, number))
        db.session.commit()


@pytest.mark.parametrize('kind', ['certificate', 'ca'])
def test_a_failure_leaves_the_transaction_of_the_caller_whole(app, seen, tag, kind):  # noqa: F811
    pem = _pem(_issue(f'{tag}.test', ca=kind == 'ca')[0])
    with app.app_context():
        [row_id] = seen(pem)
        _run(FAILING)
        beside = seen.certificate(_pem(_issue(f'beside.{tag}.test')[0]))
        if kind == 'ca':
            record = CA(refid=uuid.uuid4().hex, descr=tag, crt=stored(pem))
        else:
            record = seen.certificate(pem)
        db.session.add_all([beside, record])
        db.session.flush()
        beside.descr = f'{tag} written after'
        db.session.commit()
        assert db.session.get(type(record), record.id) is not None and beside.descr.endswith('after')
        assert state(row_id) == ('unmanaged', None)
        if kind == 'ca':
            db.session.delete(record)
            db.session.commit()


def test_an_endpoint_locked_elsewhere_does_not_hold_up_a_certificate(app, seen, tag):  # noqa: F811
    pem = _pem(_issue(f'{tag}.test')[0])
    with app.app_context():
        _postgres_only()
        ids = seen(pem, 2)
        with db.engine.connect() as other:
            other.execute(text('SELECT id FROM discovered_certificates WHERE id = :i FOR UPDATE'), {'i': ids[1]})
            started = time.monotonic()
            record = seen.certificate(pem)
            db.session.add(record)
            db.session.commit()
            assert time.monotonic() - started < 3
            assert Certificate.query.filter_by(refid=record.refid).count() == 1
            other.rollback()
        assert state(ids[1]) == ('unmanaged', None)


def test_only_what_is_committed_is_told(app, seen, tag):  # noqa: F811
    lost, kept, undone = (_pem(_issue(f'{n}.{tag}.test')[0]) for n in ('lost', 'kept', 'undone'))
    with app.app_context():
        [lost_id], [kept_id], [undone_id] = seen(lost), seen(kept), seen(undone)
        nested = db.session.begin_nested()
        db.session.add(seen.certificate(lost))
        db.session.flush()
        nested.rollback()
        record = seen.certificate(kept)
        db.session.add(record)
        db.session.commit()
        db.session.add(seen.certificate(undone))
        db.session.flush()
        db.session.rollback()
        # Nothing stays staged: the session may give its connection back before a long wait
        from utils.db_transaction import release_connection
        assert Certificate.query.filter_by(descr='none').count() == 0 and release_connection()
        db.session.commit()
        assert state(kept_id) == ('managed', record.id)
        assert state(lost_id) == state(undone_id) == ('unmanaged', None)


def test_a_scan_that_waits_for_a_row_holds_no_other(app, tag, monkeypatch):  # noqa: F811
    """Else the deletion of a certificate and a scan could wait for each other, and PostgreSQL would end either."""
    hosts = [f'{tag}-a', f'{tag}-b']
    with app.app_context():
        _postgres_only()
        rows = [DiscoveredCertificate(target=h, port=443, status='unmanaged', fingerprint_sha256='AA' * 32,
                                      subject='CN=x') for h in hosts]
        db.session.add_all(rows)
        db.session.commit()
        first, last = sorted(r.id for r in rows)
        run_id = new_run(tag, 2)

        def write():
            with app.app_context():
                book = ledger.RunLedger(DiscoveryService(), run_id, None, None)
                for host in hosts:
                    book.add(cert(host, 443, 'BB' * 32))
                book.flush()
        lock = text('SELECT id FROM discovered_certificates WHERE id = :i FOR UPDATE')
        with db.engine.connect() as deletion:
            deletion.execute(lock, {'i': last})
            thread = threading.Thread(target=write)
            thread.start()
            time.sleep(0.4)
            deletion.execute(text("SET LOCAL lock_timeout = '500ms'"))
            deletion.execute(lock, {'i': first})
            assert thread.is_alive(), 'the scan was waiting'
            deletion.rollback()
        thread.join(20)
        db.session.rollback()
        assert {r.fingerprint_sha256 for r in DiscoveredCertificate.query.filter(
            DiscoveredCertificate.target.in_(hosts))} == {'BB' * 32}


def test_a_busy_sqlite_does_not_hold_up_a_certificate(app, tmp_path):
    """Another writer takes the database right after the commit: the request ends, the certificate stored."""
    import sqlite3
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    from utils import sqlite_wait
    path = tmp_path / 'busy.db'
    raw = sqlite3.connect(path, timeout=0, isolation_level=None)
    raw.execute('PRAGMA journal_mode=WAL')
    sqlite_wait.install()
    engine = create_engine(f'sqlite:///{path}')
    db.metadata.create_all(engine)
    pem = _pem(_issue('busy.test')[0])
    with app.test_request_context(), Session(engine) as session:
        session.add(DiscoveredCertificate(target='busy', port=443, status='unmanaged',
                                          fingerprint_sha256=digest(pem)))
        session.commit()
        session.add(Certificate(refid='busy', descr='busy', crt=stored(pem)))
        event.listen(session, 'after_commit', lambda s: raw.execute('BEGIN IMMEDIATE'), once=True)
        started = time.monotonic()
        session.commit()
        assert time.monotonic() - started < 2.5
        raw.execute('ROLLBACK')
        assert session.query(Certificate).count() == 1, 'the session goes on'
        assert session.query(DiscoveredCertificate).one().status == 'unmanaged'
    raw.close()
    engine.dispose()


@pytest.mark.parametrize('spare', [0, 1])
def test_a_full_pool_does_not_hold_up_a_certificate(app, tmp_path, caplog, spare):
    """Every connection is taken when the certificate is committed: the discovery waits for none."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    engine = create_engine(f'sqlite:///{tmp_path}/full.db', pool_size=1, max_overflow=spare, pool_timeout=8)
    db.metadata.create_all(engine)
    pem = _pem(_issue('full.test')[0])
    with app.app_context(), engine.connect() as only, Session(bind=only) as session:
        session.add(DiscoveredCertificate(target='full', port=443, status='unmanaged',
                                          fingerprint_sha256=digest(pem)))
        session.commit()
        session.add(Certificate(refid='full', descr='full', crt=stored(pem)))
        started = time.monotonic()
        session.commit()
        assert time.monotonic() - started < 2
        assert ('Discovery not told' in caplog.text) is not bool(spare)
        assert session.query(Certificate).count() == 1
        assert session.query(DiscoveredCertificate).one().status == ('managed' if spare else 'unmanaged')
    engine.dispose()


def test_a_certificate_stored_with_its_chain_is_told_by_its_own(app, seen, tag):  # noqa: F811
    leaf, issuer = _pem(_issue(f'{tag}.test')[0]), _pem(_issue(f'{tag} CA', ca=True)[0])
    with app.app_context():
        [row_id] = seen(leaf)
        record = seen.certificate(leaf.strip() + '\n' + issuer)
        db.session.add(record)
        db.session.commit()
        assert state(row_id) == ('managed', record.id)


@pytest.mark.parametrize('index_is_fresh', [True, False])
def test_a_certificate_replaced_in_its_row_is_no_longer_held(  # noqa: F811
        app, auth_client, seen, tag, monkeypatch, index_is_fresh):
    """An import that updates the record in place: the server still serves the former certificate."""
    former, current = (_pem(_issue(f'{tag}.test')[0]) for _ in range(2))
    with app.app_context():
        [row_id] = seen(former)
        record = seen.certificate(former)
        db.session.add(record)
        db.session.commit()
        target = db.session.get(DiscoveredCertificate, row_id).target
        scan(monkeypatch, tag, {target: cert(target, 443, digest(former))})
        assert state(row_id) == ('managed', record.id)
        record.crt = stored(current)
        db.session.commit()
        if index_is_fresh:
            DiscoveryService.invalidate_fingerprint_cache()
        scan(monkeypatch, tag, {target: cert(target, 443, digest(former))})
        assert state(row_id) == ('unmanaged', None)
        # And the one it holds now is known, although the index was built before
        scan(monkeypatch, tag, {target: cert(target, 443, digest(current))})
        assert state(row_id) == ('managed', record.id)


def test_a_certificate_deleted_while_a_scan_writes_ends_no_scan(app, seen, tag, monkeypatch):  # noqa: F811
    pem = _pem(_issue(f'{tag}.test')[0])
    with app.app_context():
        [row_id] = seen(pem)
        record = seen.certificate(pem)
        db.session.add(record)
        db.session.commit()
        target, number = db.session.get(DiscoveredCertificate, row_id).target, record.id
        read = DiscoveryService.inventory

        def then_deleted(self):
            held = read(self)
            gone = db.session.get(Certificate, number)
            if gone is not None:
                db.session.delete(gone)
                db.session.commit()
            return held
        monkeypatch.setattr(DiscoveryService, 'inventory', then_deleted)
        run_id = scan(monkeypatch, tag, {target: cert(target, 443, digest(pem))})
        from models import ScanRun
        assert db.session.get(ScanRun, run_id).status == 'completed'
        assert state(row_id) == ('unmanaged', None)


def test_a_certificate_stored_while_a_scan_writes_is_held(app, seen, tag, monkeypatch):  # noqa: F811
    pem = _pem(_issue(f'{tag}.test')[0])
    with app.app_context():
        [row_id] = seen(pem)
        target, read, numbers = db.session.get(DiscoveredCertificate, row_id).target, DiscoveryService.inventory, []

        def then_stored(self):
            held = read(self)
            if not numbers:
                record = seen.certificate(pem)
                db.session.add(record)
                db.session.commit()
                numbers.append(record.id)
            return held
        monkeypatch.setattr(DiscoveryService, 'inventory', then_stored)
        monkeypatch.setattr(ledger, 'FLUSH_SECONDS', 60)
        # A host never seen serves it too, in the same batch, after the one already told
        other = f'{tag}-other'
        scan(monkeypatch, tag, {h: cert(h, 443, digest(pem)) for h in (target, other)}, workers=1)
        assert state(row_id) == ('managed', numbers[0])
        assert state(DiscoveredCertificate.query.filter_by(target=other).one().id) == ('managed', numbers[0])


def test_a_certificate_held_twice_stays_held_when_one_record_is_replaced(app, seen, tag, monkeypatch):  # noqa: F811
    former, current = (_pem(_issue(f'{tag}.test')[0]) for _ in range(2))
    with app.app_context():
        [row_id] = seen(former)
        first, second = seen.certificate(former), seen.certificate(former)
        for record in (first, second):
            db.session.add(record)
            db.session.commit()
        target = db.session.get(DiscoveredCertificate, row_id).target
        scan(monkeypatch, tag, {target: cert(target, 443, digest(former))})
        second.crt = stored(current)
        db.session.commit()
        scan(monkeypatch, tag, {target: cert(target, 443, digest(former))})
        assert state(row_id) == ('managed', first.id)


@pytest.mark.parametrize('first', ['utils.db_transaction', 'models', 'models.discovery_inventory'])
def test_the_models_load_whichever_module_comes_first(first):
    """The server reaches the models through utils.db_transaction, the tests do not."""
    import subprocess
    import sys
    from pathlib import Path
    done = subprocess.run([sys.executable, '-c', f'import {first}'], cwd=Path(__file__).parent.parent,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-600:]

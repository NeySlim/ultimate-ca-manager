"""The chain repair's counts reach the route from whichever process ran the task (#475).

Under gunicorn the scheduled tasks run in a process of their own: the web worker that answers
GET /system/chain-repair never ran the repair, so the counts are read from the database.
"""
import base64
import json
import os
import traceback
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, SystemConfig, db
from services import ski_aki_backfill
from utils.db_fork import forget_inherited_connections

STATS_KEY = 'chain_repair.last_run'


def _orphan_sub_ca():
    """A sub-CA whose issuer is not in the database: the repair counts it as an orphan."""
    issuer_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    tag = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'orphan-sub-{tag}')]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'absent-root-{tag}')]))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                           critical=False)
            .sign(issuer_key, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM)
    return CA(refid=str(uuid.uuid4()), descr=f'orphan-sub-{tag}', serial=0,
              crt=base64.b64encode(pem).decode(), subject=cert.subject.rfc4514_string(),
              issuer=cert.issuer.rfc4514_string(), serial_number=str(cert.serial_number))


def _forget_stats(app):
    with app.app_context():
        SystemConfig.query.filter_by(key=STATS_KEY).delete()
        db.session.commit()


@pytest.fixture
def orphan(app):
    with app.app_context():
        row = _orphan_sub_ca()
        db.session.add(row)
        db.session.commit()
        refid = row.refid
    _forget_stats(app)
    yield refid
    with app.app_context():
        CA.query.filter_by(refid=refid).delete()
        db.session.commit()
    _forget_stats(app)


@pytest.fixture
def no_local_stats(monkeypatch):
    # Whatever an earlier run in this process kept, the route must not read it
    monkeypatch.setattr(ski_aki_backfill, '_last_run_stats', {}, raising=False)


def _run_in_another_process(app, monkeypatch):
    """The scheduler process's run. On PostgreSQL a forked child with its own connections; the
    SQLite test database lives in this process's memory, so there the run is this process's
    and nothing it kept in memory is left for the route."""
    with app.app_context():
        engine = db.engine
        shared = engine.dialect.name != 'sqlite'
    if not shared:
        with app.app_context():
            ski_aki_backfill.backfill_ski_aki()
        monkeypatch.setattr(ski_aki_backfill, '_last_run_stats', {}, raising=False)
        return
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            forget_inherited_connections([engine])
            with app.app_context():
                ski_aki_backfill.backfill_ski_aki()
            code = 0
        except BaseException:
            traceback.print_exc()
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 0


def _ca_count(app):
    with app.app_context():
        return CA.query.count()


def test_before_the_first_run_the_route_says_it_never_ran(app, auth_client, orphan, no_local_stats):
    r = auth_client.get('/api/v2/system/chain-repair')
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()['data']
    assert data['stats'] is None and data['stats_at'] is None


def test_the_route_reads_the_counts_of_a_run_in_another_process(app, auth_client, orphan, no_local_stats, monkeypatch):
    _run_in_another_process(app, monkeypatch)
    r = auth_client.get('/api/v2/system/chain-repair')
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()['data']
    stats = data['stats']
    assert stats['total_cas'] == _ca_count(app) >= 1
    assert stats['orphan_cas'] >= 1
    assert data['stats_at'] and data['stats_at'].endswith('Z')


def test_the_counts_survive_the_process_that_ran_the_repair(app, orphan, no_local_stats, monkeypatch):
    _run_in_another_process(app, monkeypatch)
    with app.app_context():
        row = SystemConfig.query.filter_by(key=STATS_KEY).first()
        record = json.loads(row.value)
    assert record['stats']['total_cas'] == _ca_count(app)


@pytest.fixture
def own_scheduler(app, monkeypatch):
    """A scheduler bound to this test's app: the process-wide one may carry another app's dead database."""
    from services import scheduler_service
    scheduler = scheduler_service.SchedulerService(wake_interval=60)
    scheduler._app = app
    scheduler.register_task('ski_aki_backfill', ski_aki_backfill.backfill_ski_aki, interval=3600)
    monkeypatch.setattr(scheduler_service, '_scheduler', scheduler)
    return scheduler


def test_run_now_answers_the_counts_of_its_own_run(app, auth_client, orphan, no_local_stats, own_scheduler):
    r = auth_client.post('/api/v2/system/chain-repair/run')
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()['data']
    assert data['running'] is False
    assert data['stats']['total_cas'] == _ca_count(app)
    assert data['stats']['orphan_cas'] >= 1


def test_run_now_still_going_in_the_scheduler_says_so(app, auth_client, orphan, no_local_stats, monkeypatch):
    from services import scheduler_service
    scheduler = scheduler_service.get_scheduler()
    monkeypatch.setattr(scheduler, 'run_task_now', lambda name: {'name': name, 'queued': True})
    r = auth_client.post('/api/v2/system/chain-repair/run')
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()['data']
    # Nothing ran yet: no counts presented as the run's result
    assert data['running'] is True and data['stats'] is None


def test_the_counts_are_never_carried_by_a_backup():
    from services.backup import installation
    assert installation.is_local_setting(STATS_KEY)


REQUEST_KEY = 'chain_repair.requested'


@pytest.fixture
def queued_run(app, monkeypatch):
    """Run now handed to the scheduler process, which has not run it yet: the task status stays put."""
    from services import scheduler_service
    scheduler = scheduler_service.get_scheduler()
    status = {'name': 'ski_aki_backfill', 'run_count': 4, 'last_run': '2026-12-08T07:00:00Z'}
    monkeypatch.setattr(scheduler, 'run_task_now', lambda name: dict(status, queued=True))
    monkeypatch.setattr(scheduler, 'get_task_status', lambda name: dict(status))
    with app.app_context():
        SystemConfig.query.filter_by(key=REQUEST_KEY).delete()
        db.session.commit()
    yield status
    with app.app_context():
        SystemConfig.query.filter_by(key=REQUEST_KEY).delete()
        db.session.commit()


def _running(auth_client):
    r = auth_client.get('/api/v2/system/chain-repair')
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()['data']['running']


def test_a_run_asked_and_not_finished_reads_as_running_on_get(app, auth_client, orphan, no_local_stats, queued_run):
    assert _running(auth_client) is False
    assert auth_client.post('/api/v2/system/chain-repair/run').get_json()['data']['running'] is True
    # Another admin, or the same page read again: the run is still going
    assert _running(auth_client) is True
    # The scheduler process runs it: its counts stored, the request is over
    with app.app_context():
        ski_aki_backfill.backfill_ski_aki()
    assert _running(auth_client) is False


def test_a_run_that_moved_the_task_without_counts_is_over(app, auth_client, orphan, no_local_stats, queued_run):
    auth_client.post('/api/v2/system/chain-repair/run')
    # The run failed before storing counts: the task status moved all the same
    queued_run['run_count'] += 1
    assert _running(auth_client) is False


def test_a_request_never_taken_stops_reading_as_running(app, auth_client, orphan, no_local_stats, queued_run):
    auth_client.post('/api/v2/system/chain-repair/run')
    with app.app_context():
        row = SystemConfig.query.filter_by(key=REQUEST_KEY).first()
        record = json.loads(row.value)
        record['requested_at'] = '2026-01-01T00:00:00Z'
        row.value = json.dumps(record)
        db.session.commit()
    assert _running(auth_client) is False


def test_the_run_request_is_never_carried_by_a_backup():
    from services.backup import installation
    assert installation.is_local_setting(REQUEST_KEY)


def _failing_backfill():
    raise RuntimeError('chain repair broke')


def test_a_run_now_that_fails_says_so(app, auth_client, orphan, no_local_stats, own_scheduler):
    own_scheduler.tasks['ski_aki_backfill'].func = _failing_backfill
    data = auth_client.post('/api/v2/system/chain-repair/run').get_json()['data']
    assert data['running'] is False and data['stats'] is None
    assert 'chain repair broke' in data['error']
    # Read again, by the same page or another admin: the failure is still the last run's outcome
    again = auth_client.get('/api/v2/system/chain-repair').get_json()['data']
    assert 'chain repair broke' in again['error']


def test_a_run_now_that_succeeds_carries_no_error(app, auth_client, orphan, no_local_stats, own_scheduler):
    own_scheduler.tasks['ski_aki_backfill'].func = _failing_backfill
    auth_client.post('/api/v2/system/chain-repair/run')
    own_scheduler.tasks['ski_aki_backfill'].func = ski_aki_backfill.backfill_ski_aki
    data = auth_client.post('/api/v2/system/chain-repair/run').get_json()['data']
    assert data['error'] is None and data['stats']['total_cas'] == _ca_count(app)


def test_a_run_asked_from_the_scheduler_page_reads_as_running_too(app, auth_client, orphan, no_local_stats,
                                                                  queued_run, monkeypatch):
    from services import scheduler_service
    scheduler = scheduler_service.get_scheduler()
    monkeypatch.setattr(scheduler, 'get_all_tasks_status', lambda: {'ski_aki_backfill': dict(queued_run)})
    r = auth_client.post('/api/v2/system/scheduler/ski_aki_backfill/run')
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['data']['queued'] is True
    # The strip of the CAs page, read by anyone, says the run is going
    assert _running(auth_client) is True

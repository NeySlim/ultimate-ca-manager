"""The scheduled tasks wait for the end of a single node's restore, however it ends; one that was
running when it started stops without an error, and what it sent is recorded, not sent again.
"""
import json
import subprocess
import time
import uuid

import pytest

from models import WebhookDelivery, db
from services import cluster_maintenance
from services.jobs import restore as restore_job
from services.scheduler_service import SchedulerService
from services.webhook_service import WebhookEndpoint, WebhookService
from tests.test_restore_held_database import _gate, held_app, restore_held  # noqa: F401 (fixtures)
from tests.test_sent_once_on_a_busy_database import _errors
from utils.datetime_utils import utc_now


@pytest.fixture
def scheduler(restore_held, monkeypatch):  # noqa: F811
    """A scheduler loop of its own, that looks at the gate every 50 ms."""
    from services import scheduler_service
    monkeypatch.setattr(scheduler_service, 'LOCK_RETRY_SECONDS', 0.05)
    service = SchedulerService(wake_interval=1)
    # The host lock belongs to the machine's other test workers too: taken at once here
    monkeypatch.setattr(service, '_acquire_singleton_lock', lambda: setattr(service, '_owns_lock', True) or True)
    yield service
    service.stop()


def _until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.02)
    return condition()


def _writing_task(runs):
    def run():
        db.session.execute(db.text("UPDATE system_config SET value = value WHERE key = 'none'"))
        db.session.commit()
        runs.append(1)
    return run


def _rewrite_state(**changed):
    """The state file as an executor that died, or stopped renewing, leaves it."""
    state = restore_job._load_state(restore_job.state_path())
    restore_job._write_state({**state, **changed})


@pytest.mark.parametrize('end', ['lifted', 'process killed', 'lease over'])
def test_no_task_starts_during_a_restore_and_all_do_after_it(restore_held, scheduler, caplog, end):  # noqa: F811
    runs = []
    scheduler.register_task('writes', _writing_task(runs), interval=3600)
    scheduler.tasks['writes'].retry_at = utc_now()  # due at once
    looked = []
    real = scheduler._in_maintenance
    scheduler._in_maintenance = lambda: looked.append(real()) or looked[-1]
    with restore_held.hold():
        scheduler.start(app=restore_held.app)
        assert _until(lambda: len(looked) >= 5)
    assert runs == [] and all(looked)
    if end == 'lifted':
        restore_held.gate.lift()
    elif end == 'process killed':
        child = subprocess.Popen(['true'])
        child.wait()  # a pid that no longer runs
        _rewrite_state(pid=child.pid)
    else:
        _rewrite_state(expires=time.time() - 1)
    assert _until(lambda: runs), 'the tasks did not start again'
    assert _errors(caplog) == []


def test_a_task_the_restore_stops_is_no_error_and_runs_once_it_is_over(restore_held, scheduler, caplog):  # noqa: F811
    """A daily task would else wait for the next day."""
    app, runs = restore_held.app, []
    write = _writing_task(runs)
    scheduler._app = app
    scheduler.register_task('daily', write, interval=86400)
    task = scheduler.tasks['daily']
    scheduler._run_task(task)
    assert (task.last_status, task.last_reason, task.last_error) == ('skipped', 'another operation in progress', None)
    assert not scheduler._try_run(task)
    assert _errors(caplog) == []
    restore_held.gate.lift()
    assert scheduler._try_run(task) and runs == [1]
    assert not scheduler._try_run(task)


@pytest.fixture
def delivery(restore_held):  # noqa: F811
    app = restore_held.app
    restore_held.gate.lift()
    with app.app_context():
        for model in (WebhookDelivery, WebhookEndpoint):
            model.query.delete()
        endpoint = WebhookEndpoint(name=f'gate-{uuid.uuid4().hex[:8]}', url='https://hook.example/x',
                                   events='["*"]', enabled=True)
        db.session.add(endpoint)
        db.session.flush()
        db.session.add(WebhookDelivery(endpoint_id=endpoint.id, event_type='ca.updated', payload=json.dumps({}),
                                       event_timestamp='2027-01-01T00:00:00Z', next_attempt_at=utc_now()))
        db.session.commit()
    yield app
    WebhookService._outcomes._kept.clear()


def test_a_webhook_sent_as_a_restore_starts_is_recorded_after_it(  # noqa: F811
        restore_held, delivery, scheduler, monkeypatch, caplog):  # noqa: F811
    from datetime import timedelta
    from services import webhook_service
    app, sent, gates = delivery, [], []

    def perform(endpoint, event_type, body):
        sent.append(event_type)
        if not gates:
            gates.append(_gate(app, restore_held.job_id).raise_gate())
        return True, 200, None
    monkeypatch.setattr(WebhookService, '_perform_delivery', staticmethod(perform))
    scheduler._app = app
    scheduler.register_task('webhooks', WebhookService.process_pending_deliveries, interval=60)
    task = scheduler.tasks['webhooks']
    try:
        scheduler._run_task(task)
        assert _errors(caplog) == []
    finally:
        gates[0].lift()
    # The lease of the claim over: only the outcome kept stops a second sending
    monkeypatch.setattr(webhook_service, 'cluster_utc_now', lambda: utc_now() + timedelta(minutes=10))
    scheduler._run_task(task)
    assert len(sent) == 1
    with app.app_context():
        assert WebhookDelivery.query.one().status == 'delivered'
    assert not cluster_maintenance.view_of(app).active()


def test_a_connector_probed_as_a_restore_starts_is_no_error(restore_held, scheduler, monkeypatch, caplog):  # noqa: F811
    from models import ADConnectorConfig
    from services.ad_connector import health, lookup
    app = restore_held.app
    restore_held.gate.lift()
    with app.app_context():
        ADConnectorConfig.query.delete()
        config = ADConnectorConfig(server='dc1.example.test', base_dn='DC=example,DC=test', bind_dn='svc', enabled=True)
        config.bind_password = 'irrelevant'
        db.session.add(config)
        db.session.commit()
    gates = []

    class Connection:
        def unbind(self):
            if not gates:
                gates.append(_gate(app, restore_held.job_id).raise_gate())
    monkeypatch.setattr(lookup, '_connect_to', lambda *a, **k: Connection())
    scheduler._app = app
    scheduler.register_task('health', health.run_health_probe, interval=60)
    task = scheduler.tasks['health']
    try:
        scheduler._run_task(task)
        assert (len(gates), task.last_status, _errors(caplog)) == (1, 'skipped', [])
    finally:
        gates[0].lift()
    assert scheduler._try_run(task)  # due at once, not a minute later
    with app.app_context():
        assert ADConnectorConfig.query.one().health

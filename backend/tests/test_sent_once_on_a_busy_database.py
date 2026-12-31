"""A delivery sent while another write holds the SQLite database is recorded at the next pass, never
sent twice; a minute task that meets the lock is an error only when the next pass meets it too.

A second sqlite3 connection really writes, as in tests/test_restore_held_database.py.
"""
import contextlib
import logging
import sqlite3
import threading
import uuid
from datetime import timedelta

import pytest

from models import ADConnectorConfig, AuditLog, DeployBinding, DeployDelivery, DeployTarget, WebhookDelivery, db
from services.ad_connector import health, lookup
from services import webhook_service as webhook_module
from services.deploy import http as deploy_http
from services.deploy import service as deploy_module
from services.deploy.service import DeployService
from services.scheduler_service import ScheduledTask, SchedulerService
from services.webhook_service import WebhookEndpoint, WebhookService
from tests.test_restore_held_database import busy_app, writing  # noqa: F401 (fixture)
from utils import sqlite_wait
from utils.datetime_utils import utc_now


@pytest.fixture
def busy(busy_app):  # noqa: F811
    """The application on a file database, and another writer to start and stop."""
    app, path = busy_app
    writer = sqlite3.connect(path, timeout=0, isolation_level=None)

    class Busy:
        def lock(self):
            writer.execute('BEGIN IMMEDIATE')
            writer.execute("UPDATE system_config SET value = value WHERE key = 'none'")

        def release(self):
            if writer.in_transaction:
                writer.execute('ROLLBACK')

    busy = Busy()
    busy.app = app
    with app.app_context():
        for model in (WebhookDelivery, DeployDelivery, WebhookEndpoint, ADConnectorConfig):
            model.query.delete()
        db.session.commit()
    yield busy
    busy.release()
    writer.close()
    for queue in (WebhookService, DeployService):
        queue._outcomes._kept.clear()
    DeployService._given_up.clear()


def _task(app, func, interval=60):
    """A scheduler and one of its tasks: each call of the result is one pass."""
    scheduler = SchedulerService()
    scheduler._app = app
    task = ScheduledTask('busy', func, interval)

    def run():
        scheduler._run_task(task)
        return task
    return run


def _errors(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.fixture
def lease_over(monkeypatch):
    """The clock past the claim's lease at the next pass: only the outcome kept can stop a second sending."""
    def advance(minutes=10):
        for module in (webhook_module, deploy_module):
            monkeypatch.setattr(module, 'cluster_utc_now', lambda: utc_now() + timedelta(minutes=minutes))
    return advance


# ---------------------------------------------------------------- webhooks

@pytest.fixture
def webhook(busy):
    with busy.app.app_context():
        endpoint = WebhookEndpoint(name=f'busy-{uuid.uuid4().hex[:8]}', url='https://hook.example/x',
                                   events='["*"]', enabled=True, failure_count=2)
        db.session.add(endpoint)
        db.session.commit()
        return endpoint.id


def _queue_webhook(app, endpoint_id, **more):
    with app.app_context():
        row = WebhookDelivery(endpoint_id=endpoint_id, event_type='certificate.issued', payload='{"id": 1}',
                              event_timestamp='2027-01-01T00:00:00Z', next_attempt_at=utc_now(), **more)
        db.session.add(row)
        db.session.commit()
        return row.id


def _webhook_answers(monkeypatch, busy, answer):
    """The endpoint answers *answer*; another writer takes the database during the first POST."""
    sent = []

    def perform(endpoint, event_type, body):
        sent.append(event_type)
        if len(sent) == 1:
            busy.lock()
        return answer
    monkeypatch.setattr(WebhookService, '_perform_delivery', staticmethod(perform))
    return sent


def _webhook_rows(app, row_id, endpoint_id):
    with app.app_context():
        row, endpoint = db.session.get(WebhookDelivery, row_id), db.session.get(WebhookEndpoint, endpoint_id)
        return row.to_dict(), endpoint.failure_count, endpoint.last_success, row.next_attempt_at


def test_a_webhook_received_during_another_write_is_sent_once(busy, webhook, monkeypatch, caplog, lease_over):
    row_id = _queue_webhook(busy.app, webhook)
    sent = _webhook_answers(monkeypatch, busy, (True, 200, None))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    assert _webhook_rows(busy.app, row_id, webhook)[0]['status'] == 'pending'
    busy.release()
    lease_over()
    run()
    row, failures, last_success, _due = _webhook_rows(busy.app, row_id, webhook)
    assert len(sent) == 1
    assert (row['status'], row['attempts'], row['last_response_code']) == ('delivered', 1, 200)
    assert failures == 0 and last_success is not None
    assert _errors(caplog) == []


def test_a_webhook_refused_during_another_write_keeps_its_backoff(busy, webhook, monkeypatch, lease_over):
    row_id = _queue_webhook(busy.app, webhook, attempts=2)
    sent = _webhook_answers(monkeypatch, busy, (False, 503, 'HTTP 503'))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    busy.release()
    lease_over(minutes=3)  # past the lease (2), before the backoff (4)
    run()
    row, failures, _success, due = _webhook_rows(busy.app, row_id, webhook)
    assert len(sent) == 1
    assert (row['status'], row['attempts'], row['last_error'], failures) == ('pending', 3, 'HTTP 503', 3)
    assert due > utc_now() + timedelta(seconds=120)


def test_nothing_is_sent_while_an_outcome_waits(busy, webhook, monkeypatch):
    _queue_webhook(busy.app, webhook)
    sent = _webhook_answers(monkeypatch, busy, (True, 200, None))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    assert run().last_status == 'skipped'
    assert len(sent) == 1
    busy.release()
    _queue_webhook(busy.app, webhook)
    run()
    with busy.app.app_context():
        assert [r.status for r in WebhookDelivery.query] == ['delivered', 'delivered']
    assert len(sent) == 2


def test_an_outcome_is_not_written_over_a_later_attempt(busy, webhook, monkeypatch):
    """Queued again meanwhile and claimed by another process: the same count of attempts, another lease."""
    row_id = _queue_webhook(busy.app, webhook)
    _webhook_answers(monkeypatch, busy, (True, 200, None))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    busy.release()
    with busy.app.app_context():
        db.session.get(WebhookDelivery, row_id).next_attempt_at += timedelta(seconds=30)
        db.session.commit()
    run()
    assert _webhook_rows(busy.app, row_id, webhook)[0]['status'] == 'pending'


# -------------------------------------------------------------- deployments

def _deployment(app, monkeypatch):
    """One HTTP deployment due; the certificate itself is not rendered."""
    from models import Certificate
    from security.encryption import encrypt_text
    with app.app_context():
        certificate = Certificate(refid=uuid.uuid4().hex, descr='shop.example.test', crt='', serial_number='10')
        target = DeployTarget(name=f'busy-{uuid.uuid4().hex[:8]}', kind='http', host='api.example', port=443,
                              username='', private_key=encrypt_text('-'), url='https://api.example/x', failure_count=2)
        db.session.add_all([certificate, target])
        db.session.flush()
        binding = DeployBinding(target_id=target.id, certificate_id=certificate.id)
        db.session.add(binding)
        db.session.flush()
        row = DeployDelivery(binding_id=binding.id, event_type='certificate.renewed', next_attempt_at=utc_now(),
                             max_attempts=1)
        db.session.add(row)
        db.session.commit()
        ids = row.id, target.id
    monkeypatch.setattr(DeployService, 'resolve_variables', staticmethod(lambda *a, **k: {}))
    return ids


@pytest.fixture
def deployment(busy, monkeypatch):
    return _deployment(busy.app, monkeypatch)


@pytest.fixture
def deployed_app(app, tmp_path, monkeypatch):
    """The same on either backend, for what needs no other writer: a file on SQLite, for its threads."""
    from tests.test_restore_held_database import _on_sqlite, file_database
    with file_database(app, str(tmp_path / 'own.db')) if _on_sqlite(app) else contextlib.nullcontext():
        with app.app_context():
            DeployDelivery.query.delete()
            db.session.commit()
        ids = _deployment(app, monkeypatch)
        yield app, ids
        DeployService._outcomes._kept.clear()
        DeployService._given_up.clear()
        with app.app_context():
            from models import Certificate
            binding = DeployBinding.query.filter_by(target_id=ids[1]).one()
            certificate_id = binding.certificate_id
            DeployDelivery.query.delete()
            DeployBinding.query.filter_by(target_id=ids[1]).delete()
            DeployTarget.query.filter_by(id=ids[1]).delete()
            Certificate.query.filter_by(id=certificate_id).delete()
            db.session.commit()


def _api_answers(monkeypatch, busy, error=None):
    pushed = []

    def push(target, variables):
        pushed.append(target.name)
        target.host_key = 'pinned at the first connection'
        if len(pushed) == 1:
            busy.lock()
        if error:
            raise deploy_http.DeployHTTPError(error)
        return {'status': 200, 'method': 'POST', 'url': 'https://api.example/x'}
    monkeypatch.setattr(deploy_http, 'push', push)
    return pushed


def _entries(target_id):
    return [(e.success, e.details) for e in
            AuditLog.query.filter_by(action='deploy_push', resource_id=str(target_id)).order_by(AuditLog.id)]


def test_a_certificate_deployed_during_another_write_is_pushed_once(busy, deployment, monkeypatch, caplog, lease_over):
    row_id, target_id = deployment
    pushed = _api_answers(monkeypatch, busy)
    run = _task(busy.app, DeployService.process_pending_deliveries)
    run()
    busy.release()
    lease_over()
    run()
    run()  # nothing left to tell
    assert len(pushed) == 1
    with busy.app.app_context():
        row, target = db.session.get(DeployDelivery, row_id), db.session.get(DeployTarget, target_id)
        assert (row.status, row.attempts, row.get_detail()['serial_number']) == ('delivered', 1, '10')
        assert target.failure_count == 0 and target.last_success_at is not None
        assert target.host_key == 'pinned at the first connection'
        ((success, details),) = _entries(target_id)
        assert success and 'attempted again' not in details
    assert _errors(caplog) == []


def test_a_deployment_given_up_during_another_write_is_told_at_the_next_pass(busy, deployment, monkeypatch, lease_over):
    from services.deploy import failures
    row_id, target_id = deployment
    told = []
    monkeypatch.setattr(failures, 'announce', lambda ids: told.extend(ids))
    pushed = _api_answers(monkeypatch, busy, error='HTTP 500')
    run = _task(busy.app, DeployService.process_pending_deliveries)
    run()
    assert told == []
    busy.release()
    lease_over()
    run()
    run()  # nothing left to tell
    assert (len(pushed), told) == (1, [row_id])
    with busy.app.app_context():
        assert db.session.get(DeployDelivery, row_id).status == 'failed'
        assert db.session.get(DeployTarget, target_id).failure_count == 3
        assert [success for success, _ in _entries(target_id)] == [False]


def _change_binding(app, row_id):
    """What saving the binding does to its pending delivery: due again, first attempt made by the request."""
    with app.app_context():
        binding = db.session.get(DeployBinding, db.session.get(DeployDelivery, row_id).binding_id)
        delivery = DeployService.enqueue_binding_update(binding, 'certificate')
        assert delivery.id == row_id
        delivery.attempts = 1
        db.session.commit()


def test_a_deployment_changed_after_an_unrecorded_push_is_pushed_again(busy, deployment, monkeypatch):
    row_id, _target_id = deployment
    pushed = _api_answers(monkeypatch, busy)
    run = _task(busy.app, DeployService.process_pending_deliveries)
    run()
    busy.release()
    _change_binding(busy.app, row_id)
    run()
    assert len(pushed) == 2
    with busy.app.app_context():
        assert db.session.get(DeployDelivery, row_id).status == 'delivered'


def test_a_deployment_changed_during_its_push_is_pushed_again(deployed_app, monkeypatch):
    """The outcome of the push of the former binding is not the one of the new."""
    app, (row_id, _target_id) = deployed_app
    pushed = []

    def push(target, variables):
        pushed.append(target.name)
        if len(pushed) == 1:
            change = threading.Thread(target=_change_binding, args=(app, row_id))
            change.start()
            change.join()
        return {'status': 200}
    monkeypatch.setattr(deploy_http, 'push', push)
    run = _task(app, DeployService.process_pending_deliveries)
    run()
    with app.app_context():
        assert db.session.get(DeployDelivery, row_id).status == 'pending'
    run()
    assert len(pushed) == 2
    with app.app_context():
        assert db.session.get(DeployDelivery, row_id).status == 'delivered'


@pytest.mark.parametrize('claimed', [False, True])
def test_a_push_is_recorded_before_its_audit_entry(deployed_app, monkeypatch, claimed):
    """An entry that cannot be written rolls the session back: the record of the push is not in it any more."""
    app, (row_id, target_id) = deployed_app
    monkeypatch.setattr(deploy_http, 'push', lambda target, variables: {'status': 200})

    def broken(self, *args, **kwargs):
        raise RuntimeError('audit hash chain unavailable')
    monkeypatch.setattr(AuditLog, 'compute_hash', broken)
    with app.app_context():
        DeployService.execute_delivery(db.session.get(DeployDelivery, row_id), claimed=claimed)
        db.session.rollback()
        assert db.session.get(DeployDelivery, row_id).status == 'delivered'
        assert db.session.get(DeployTarget, target_id).failure_count == 0


def test_a_failure_is_told_though_a_later_delivery_meets_a_busy_database(busy, deployment, monkeypatch):
    from services.deploy import failures
    row_id, _target_id = deployment
    told = []
    monkeypatch.setattr(failures, 'announce', lambda ids: told.append(list(ids)))
    with busy.app.app_context():
        first = db.session.get(DeployDelivery, row_id)
        db.session.add(DeployDelivery(binding_id=first.binding_id, event_type='manual', next_attempt_at=utc_now(),
                                      max_attempts=1))
        db.session.commit()
    real = deploy_module._safe_commit

    def then_busy(context):
        done = real(context)
        busy.lock()
        return done
    monkeypatch.setattr(deploy_module, '_safe_commit', then_busy)

    def refused(target, variables):
        raise deploy_http.DeployHTTPError('HTTP 500')
    monkeypatch.setattr(deploy_http, 'push', refused)
    run = _task(busy.app, DeployService.process_pending_deliveries)
    assert run().last_status == 'skipped'
    busy.release()
    monkeypatch.setattr(deploy_module, '_safe_commit', real)
    run()
    assert [i for ids in told for i in ids] == [row_id, row_id + 1]


# ---------------------------------------------------------- a push asked for now

def _binding_of(app, row_id):
    """The binding of the fixture, without its queued delivery."""
    with app.app_context():
        row = db.session.get(DeployDelivery, row_id)
        binding_id = row.binding_id
        db.session.delete(row)
        db.session.commit()
        return binding_id


def _ask(app, binding_id, how):
    """'Deploy now', or the save of the binding; as the routes do."""
    with app.app_context():
        binding = db.session.get(DeployBinding, binding_id)
        if how == 'save':
            binding.include_root = True
            delivery = DeployService.enqueue_binding_update(binding, 'certificate')
        else:
            delivery = DeployDelivery(binding_id=binding.id, event_type='manual', max_attempts=1)
            db.session.add(delivery)
        DeployService.lease_now(delivery)
        db.session.commit()
        return DeployService.push_now(delivery)


@pytest.mark.parametrize('how', ['now', 'save'])
def test_a_push_asked_for_now_holds_no_write_lock(busy, deployment, monkeypatch, how):
    binding_id = _binding_of(busy.app, deployment[0])

    def push(target, variables):
        busy.lock()  # raises 'database is locked' if the request holds the database
        busy.release()
        return {'status': 200}
    monkeypatch.setattr(deploy_http, 'push', push)
    assert _ask(busy.app, binding_id, how) is True
    with busy.app.app_context():
        assert db.session.get(DeployBinding, binding_id).include_root is (how == 'save')


@pytest.mark.parametrize('how', ['now', 'save'])
def test_a_push_whose_process_stops_is_made_by_the_scheduler(deployed_app, monkeypatch, how, lease_over):
    app, (row_id, _target_id) = deployed_app
    binding_id = _binding_of(app, row_id)
    pushed = []

    class Stopped(BaseException):
        pass

    def push(target, variables):
        pushed.append(target.name)
        if len(pushed) == 1:
            raise Stopped
        return {'status': 200}
    monkeypatch.setattr(deploy_http, 'push', push)
    with pytest.raises(Stopped):
        _ask(app, binding_id, how)
    run = _task(app, DeployService.process_pending_deliveries)
    run()
    assert len(pushed) == 1  # the request may still be at it: its lease runs
    lease_over()
    run()
    assert len(pushed) == 2
    with app.app_context():
        assert DeployDelivery.query.filter_by(binding_id=binding_id).one().status == 'delivered'


def test_a_push_the_database_did_not_record_says_so(busy, deployment, monkeypatch, lease_over):
    """Deploy now, another write starting during the push: the answer does not call the push failed."""
    from tests.test_restore_held_database import _admin_user, _client
    binding_id = _binding_of(busy.app, deployment[0])
    client = _client(busy.app, _admin_user(busy.app)['username'])
    pushed = _api_answers(monkeypatch, busy)
    monkeypatch.setattr(sqlite_wait, 'WEB_LOCK_WAIT_SECONDS', 0.3)
    answer = client.post(f'/api/v2/deploy/bindings/{binding_id}/deploy')
    assert answer.status_code == 502 and 'could not be recorded' in answer.get_json()['message']
    busy.release()
    lease_over()
    _task(busy.app, DeployService.process_pending_deliveries)()
    assert len(pushed) == 2
    with busy.app.app_context():
        assert DeployDelivery.query.filter_by(binding_id=binding_id).one().status == 'delivered'


# ------------------------------------------------------------ the scheduler

def test_a_connector_probed_during_another_write_is_no_error(busy, monkeypatch, caplog):
    with busy.app.app_context():
        config = ADConnectorConfig(server='dc1.example.test', base_dn='DC=example,DC=test', bind_dn='svc', enabled=True)
        config.bind_password = 'irrelevant'
        db.session.add(config)
        db.session.commit()

    class Connection:
        def unbind(self):
            pass
    monkeypatch.setattr(lookup, '_connect_to', lambda *a, **k: Connection())
    run = _task(busy.app, health.run_health_probe)
    busy.lock()
    task = run()
    assert (task.last_status, task.last_reason) == ('skipped', 'another operation in progress')
    assert _errors(caplog) == []
    busy.release()
    assert run().last_status == 'ok'
    with busy.app.app_context():
        assert ADConnectorConfig.query.one().health


def _update():
    db.session.execute(db.text("UPDATE system_config SET value = value WHERE key = 'none'"))
    db.session.commit()


def test_a_lock_the_next_pass_meets_again_is_an_error(busy, caplog):
    run = _task(busy.app, _update)
    busy.lock()
    assert run().last_status == 'skipped' and _errors(caplog) == []
    assert run().last_status == 'failed' and len(_errors(caplog)) == 1
    busy.release()
    assert run().last_status == 'ok'
    busy.lock()
    assert run().last_status == 'skipped'


def test_a_lock_that_costs_a_daily_task_its_run_is_an_error(busy, caplog):
    busy.lock()
    assert _task(busy.app, _update, interval=86400)().last_status == 'failed'
    assert len(_errors(caplog)) == 1


def test_another_failure_stays_an_error(app, caplog):
    def broken():
        raise RuntimeError('no')
    assert _task(app, broken)().last_status == 'failed'
    assert len(_errors(caplog)) == 1

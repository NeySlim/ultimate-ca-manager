"""A delivery sent while another write holds the SQLite database is recorded at the next pass, never
sent twice; a minute task that meets the lock is an error only when the next pass meets it too.

A second sqlite3 connection really writes, as in tests/test_restore_held_database.py.
"""
import json
import logging
import sqlite3
import uuid
from datetime import timedelta

import pytest

from models import ADConnectorConfig, AuditLog, DeployBinding, DeployDelivery, DeployTarget, WebhookDelivery, db
from services.ad_connector import health, lookup
from services.deploy import http as deploy_http
from services.deploy.service import DeployService
from services.scheduler_service import ScheduledTask, SchedulerService
from services.webhook_service import WebhookEndpoint, WebhookService
from tests.test_restore_held_database import busy_app, writing  # noqa: F401 (fixture)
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
        getattr(queue, '_outcomes', None) and queue._outcomes._kept.clear()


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


def _lease_over(app, model):
    """The claim lapsed before the next pass: only the outcome kept can stop a second sending."""
    with app.app_context():
        model.query.filter_by(status='pending').update({'next_attempt_at': utc_now() - timedelta(seconds=1)})
        db.session.commit()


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


def test_a_webhook_received_during_another_write_is_sent_once(busy, webhook, monkeypatch, caplog):
    row_id = _queue_webhook(busy.app, webhook)
    sent = _webhook_answers(monkeypatch, busy, (True, 200, None))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    assert _webhook_rows(busy.app, row_id, webhook)[0]['status'] == 'pending'
    busy.release()
    _lease_over(busy.app, WebhookDelivery)
    run()
    row, failures, last_success, _due = _webhook_rows(busy.app, row_id, webhook)
    assert len(sent) == 1
    assert (row['status'], row['attempts'], row['last_response_code']) == ('delivered', 1, 200)
    assert failures == 0 and last_success is not None
    assert _errors(caplog) == []


def test_a_webhook_refused_during_another_write_keeps_its_backoff(busy, webhook, monkeypatch):
    row_id = _queue_webhook(busy.app, webhook, attempts=2)
    sent = _webhook_answers(monkeypatch, busy, (False, 503, 'HTTP 503'))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    busy.release()
    _lease_over(busy.app, WebhookDelivery)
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
    row_id = _queue_webhook(busy.app, webhook)
    _webhook_answers(monkeypatch, busy, (True, 200, None))
    run = _task(busy.app, WebhookService.process_pending_deliveries)
    run()
    busy.release()
    with busy.app.app_context():
        db.session.get(WebhookDelivery, row_id).attempts = 2
        db.session.commit()
    run()
    assert _webhook_rows(busy.app, row_id, webhook)[0]['status'] == 'pending'


# -------------------------------------------------------------- deployments

@pytest.fixture
def deployment(busy, monkeypatch):
    """One HTTP deployment due; the certificate itself is not rendered."""
    from models import Certificate
    from security.encryption import encrypt_text
    with busy.app.app_context():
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


def test_a_certificate_deployed_during_another_write_is_pushed_once(busy, deployment, monkeypatch, caplog):
    row_id, target_id = deployment
    pushed = _api_answers(monkeypatch, busy)
    run = _task(busy.app, DeployService.process_pending_deliveries)
    run()
    busy.release()
    _lease_over(busy.app, DeployDelivery)
    run()
    assert len(pushed) == 1
    with busy.app.app_context():
        row, target = db.session.get(DeployDelivery, row_id), db.session.get(DeployTarget, target_id)
        assert (row.status, row.attempts, row.get_detail()['serial_number']) == ('delivered', 1, '10')
        assert target.failure_count == 0 and target.last_success_at is not None
        assert target.host_key == 'pinned at the first connection'
        ((success, details),) = _entries(target_id)
        assert success and 'attempted again' not in details
    assert _errors(caplog) == []


def test_a_deployment_given_up_during_another_write_is_told_at_the_next_pass(busy, deployment, monkeypatch):
    from services.deploy import failures
    row_id, target_id = deployment
    told = []
    monkeypatch.setattr(failures, 'announce', lambda ids: told.extend(ids))
    pushed = _api_answers(monkeypatch, busy, error='HTTP 500')
    run = _task(busy.app, DeployService.process_pending_deliveries)
    run()
    assert told == []
    busy.release()
    _lease_over(busy.app, DeployDelivery)
    run()
    assert (len(pushed), told) == (1, [row_id])
    with busy.app.app_context():
        assert db.session.get(DeployDelivery, row_id).status == 'failed'
        assert db.session.get(DeployTarget, target_id).failure_count == 3
        assert [success for success, _ in _entries(target_id)] == [False]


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

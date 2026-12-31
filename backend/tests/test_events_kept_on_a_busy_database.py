"""An event whose action is committed reaches its queue once, whatever holds the SQLite database then.

Another sqlite3 connection really writes, as in tests/test_sent_once_on_a_busy_database.py.
"""
import json
import os
import uuid

import pytest

from models import CA, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery, DeployTarget, WebhookDelivery, db
from security.encryption import encrypt_text
from services.deploy.service import DeployService
from services.events import event_bus, kept
from services.webhook_service import (
    WebhookEndpoint, WebhookService, emit_cert_issued, emit_cert_renewed, emit_csr_rejected)
from tests.test_restore_held_database import busy_app  # noqa: F401 (fixture)
from tests.test_sent_once_on_a_busy_database import _errors, _task, busy  # noqa: F401 (fixture)
from utils import sqlite_wait


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    path = str(tmp_path / 'kept')
    monkeypatch.setattr(kept, 'directory', lambda: path)
    return path


@pytest.fixture
def bound(busy, monkeypatch):  # noqa: F811
    """One webhook, and one certificate and one CRL bound to a server; nothing leaves for real."""
    sent, pushed = [], []
    monkeypatch.setattr(WebhookService, '_perform_delivery', staticmethod(
        lambda endpoint, event_type, body: (sent.append(json.loads(body)), (True, 200, None))[1]))
    monkeypatch.setattr(DeployService, 'execute_delivery', staticmethod(
        lambda delivery, claimed=False: (pushed.append(delivery.binding_type),
                                         setattr(delivery, 'status', 'delivered'), True)[2]))
    with busy.app.app_context():
        for model in (CRLDeployBinding, DeployBinding):
            model.query.delete()
        tag = uuid.uuid4().hex[:8]
        certificate = Certificate(refid=uuid.uuid4().hex, descr='kept.example.test', crt='', serial_number=tag)
        ca = CA(refid=uuid.uuid4().hex, descr='Kept CA', crt='')
        target = DeployTarget(name=f'kept-{tag}', host='127.0.0.1', port=22, username='ucm',
                              private_key=encrypt_text('-'))
        endpoint = WebhookEndpoint(name=f'kept-{tag}', url='https://hook.example/x', events='["*"]', enabled=True)
        db.session.add_all([certificate, ca, target, endpoint])
        db.session.flush()
        db.session.add_all([
            DeployBinding(target_id=target.id, certificate_id=certificate.id, cert_path='/etc/x.pem'),
            CRLDeployBinding(target_id=target.id, ca_id=ca.id, crl_path='/etc/x.crl')])
        db.session.commit()
        ids = {'certificate': certificate.id, 'ca': ca.id}
    busy.ids, busy.sent, busy.pushed = ids, sent, pushed
    return busy


def _publish(app, publish):
    """In a request, as the routes do: it waits 0.2 s for the lock."""
    with app.test_request_context():
        publish()


def _files(folder):
    return [f for f in os.listdir(folder) if f.endswith('.json')] if os.path.isdir(folder) else []


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(sqlite_wait, 'WEB_LOCK_WAIT_SECONDS', 0.2)


def _pass(app):
    for func in (WebhookService.process_pending_deliveries, DeployService.process_pending_deliveries):
        _task(app, func)()


PUBLISHED = {
    'certificate.renewed': lambda ids: emit_cert_renewed({'id': ids['certificate'], 'descr': 'kept'}),
    'csr.rejected': lambda ids: emit_csr_rejected({'id': 1}, reason='no', actor='alice'),
    'crl.updated': lambda ids: event_bus.emit('crl.updated', {'crl': {'ca_id': ids['ca']}}, meta={'actor': 'alice'}),
}
PUSHED = {'certificate.renewed': ['certificate'], 'csr.rejected': [], 'crl.updated': ['crl']}


@pytest.mark.parametrize('event_type', PUBLISHED)
def test_an_event_published_during_another_write_is_sent_once(bound, folder, caplog, event_type):
    bound.lock()
    _publish(bound.app, lambda: PUBLISHED[event_type](bound.ids))
    _pass(bound.app)  # still held: nothing is lost, nothing is an error
    assert bound.sent == [] and bound.pushed == []
    bound.release()
    _pass(bound.app)
    _pass(bound.app)
    assert [body['event'] for body in bound.sent] == [event_type]
    assert bound.pushed == PUSHED[event_type]
    assert _files(folder) == [] and _errors(caplog) == []


def test_the_event_kept_says_what_and_when_it_was(bound, monkeypatch):
    """Same body, same time as if it had been queued at once, and the actor of the deployment."""
    from services import webhook_service
    from utils.datetime_utils import utc_isoformat, utc_now
    when = utc_now()
    monkeypatch.setattr(webhook_service, 'cluster_utc_now', lambda: when)
    bound.lock()
    _publish(bound.app, lambda: emit_cert_issued(
        {'id': bound.ids['certificate'], 'valid_to': when, 'descr': 'é'}, actor='alice'))
    bound.release()
    _pass(bound.app)
    (body,) = bound.sent
    assert body['timestamp'] == utc_isoformat(when)
    assert body['data'] == {'certificate': {'id': bound.ids['certificate'], 'valid_to': utc_isoformat(when), 'descr': 'é'}}
    with bound.app.app_context():
        assert DeployDelivery.query.one().triggered_by == 'alice'


def test_a_pass_stopped_after_its_commit_queues_nothing_twice(bound, folder, monkeypatch):
    """The file outlives its rows when the process stops between the two: the rows are recognised."""
    bound.lock()
    _publish(bound.app, lambda: PUBLISHED['certificate.renewed'](bound.ids))
    _publish(bound.app, lambda: PUBLISHED['crl.updated'](bound.ids))
    bound.release()
    waiting = len(_files(folder))
    assert waiting == 4

    class Stopped(BaseException):
        pass

    def stopped(path):
        raise Stopped
    with monkeypatch.context() as patch:
        patch.setattr(kept.os, 'unlink', stopped)
        for func in (WebhookService.process_pending_deliveries, DeployService.process_pending_deliveries):
            with bound.app.app_context(), pytest.raises(Stopped):
                func()
    assert len(_files(folder)) == waiting
    _pass(bound.app)
    _pass(bound.app)
    assert sorted(body['event'] for body in bound.sent) == ['certificate.renewed', 'crl.updated']
    assert sorted(bound.pushed) == ['certificate', 'crl']


def test_two_events_alike_are_two_events(bound):
    bound.lock()
    for _ in range(2):
        _publish(bound.app, lambda: PUBLISHED['certificate.renewed'](bound.ids))
    bound.release()
    _pass(bound.app)
    assert len(bound.sent) == 2


def test_an_event_a_restore_refuses_is_kept(bound, folder, monkeypatch):
    """A request that committed just before the write gate of a restore publishes after it."""
    from services import cluster_maintenance

    class View:
        def active(self):
            return True
        row = {'reason': cluster_maintenance.LOCAL_REASON}

    def refused(*_a, **_k):
        raise cluster_maintenance.MaintenanceActive('restoring')
    with monkeypatch.context() as patch:
        patch.setattr(db.session, 'commit', refused)
        _publish(bound.app, lambda: PUBLISHED['csr.rejected'](bound.ids))
    assert len(_files(folder)) == 1
    _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['csr.rejected']


def test_an_event_that_cannot_be_queued_holds_back_no_other(bound, folder, caplog):
    bound.lock()
    _publish(bound.app, lambda: PUBLISHED['csr.rejected'](bound.ids))
    bound.release()
    with open(os.path.join(folder, f'{0:020d}-webhook-x.json'), 'w') as handle:
        handle.write('not JSON')
    _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['csr.rejected']
    assert len(_files(folder)) == 1 and 'not queued' in _errors(caplog)[0]


def test_the_files_are_readable_by_the_service_only(bound, folder):
    bound.lock()
    _publish(bound.app, lambda: PUBLISHED['csr.rejected'](bound.ids))
    assert os.stat(folder).st_mode & 0o777 == 0o700
    assert {os.stat(os.path.join(folder, f)).st_mode & 0o777 for f in _files(folder)} == {0o600}


def test_an_event_neither_the_database_nor_the_disk_takes_is_an_error(bound, monkeypatch, caplog):
    def full(*_args):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(kept, '_keep', full)
    bound.lock()
    _publish(bound.app, lambda: PUBLISHED['csr.rejected'](bound.ids))
    assert ['csr.rejected' in m and 'lost' in m for m in _errors(caplog)] == [True]


def test_a_queue_that_takes_the_event_at_once_writes_no_file(bound, folder):
    _publish(bound.app, lambda: PUBLISHED['certificate.renewed'](bound.ids))
    assert _files(folder) == []
    with bound.app.app_context():
        assert (WebhookDelivery.query.count(), DeployDelivery.query.count()) == (1, 1)

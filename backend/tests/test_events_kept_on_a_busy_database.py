"""An event whose action is committed reaches its queue once, whatever holds the SQLite database then.

Another sqlite3 connection really writes, as in tests/test_sent_once_on_a_busy_database.py.
"""
import errno
import json
import os
import uuid
from datetime import timedelta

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
from utils.datetime_utils import utc_now


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    path = str(tmp_path / 'kept')
    monkeypatch.setattr(kept, 'directory', lambda: path)
    kept._queued.clear()
    kept._told.clear()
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
    from utils.datetime_utils import utc_isoformat
    when = utc_now()
    monkeypatch.setattr(kept, 'cluster_utc_now', lambda: when)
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


def _hold_one(bound, event_type='csr.rejected'):
    bound.lock()
    _publish(bound.app, lambda: PUBLISHED[event_type](bound.ids))
    bound.release()


def _write(folder, name, content='not JSON'):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), 'w') as handle:
        handle.write(content)


def _pending_webhook(app):
    """A delivery already in the queue, due now."""
    with app.app_context():
        endpoint = WebhookEndpoint.query.filter(WebhookEndpoint.name.like('kept-%')).order_by(WebhookEndpoint.id.desc()).first()
        db.session.add(WebhookDelivery(endpoint_id=endpoint.id, event_type='ca.created', payload='{}',
                                       event_timestamp='2026-01-01T00:00:00Z', status='pending', next_attempt_at=utc_now()))
        db.session.commit()


@pytest.mark.parametrize('content', ['not JSON', '[]', '{}', '{"event_type": "csr.rejected", "id": "1", "at": "never"}',
                                     '{"event_type": "csr.rejected", "id": "1", "at": "2026-01-01T00:00:00"}'])
def test_a_file_that_does_not_read_is_set_aside_and_said_once(bound, folder, caplog, content):
    _hold_one(bound)
    _write(folder, f'{0:020d}-webhook-{0:032x}.json', content)
    for _ in range(3):
        _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['csr.rejected']
    assert _files(folder) == [] and [f for f in os.listdir(folder) if f.endswith('.bad')] == [
        f'{0:020d}-webhook-{0:032x}.json.bad']
    assert len(_errors(caplog)) == 1 and 'set aside' in _errors(caplog)[0]


def test_an_event_the_disk_does_not_give_now_is_tried_again(bound, folder, monkeypatch):
    """A passing fault (EMFILE, EIO) is not a damaged file: the event stays and leaves at a later pass."""
    _hold_one(bound)
    read = kept._read

    def fault(path):
        raise OSError(errno.EMFILE, 'Too many open files')
    monkeypatch.setattr(kept, '_read', fault)
    _pass(bound.app)
    assert bound.sent == [] and len(_files(folder)) == 1
    monkeypatch.setattr(kept, '_read', read)
    _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['csr.rejected'] and _files(folder) == []


def test_the_files_set_aside_are_bounded(bound, folder):
    for n in range(kept.BAD_KEPT + 5):
        _write(folder, f'{n:020d}-webhook-{n:032x}.json')
    _pass(bound.app)
    left = sorted(f for f in os.listdir(folder) if f.endswith('.bad'))
    assert len(left) == kept.BAD_KEPT and left[0].startswith(f'{5:020d}')


def test_a_name_that_is_not_ours_stops_nothing(bound, folder, caplog):
    _hold_one(bound)
    for name in ('notes.json', '.json', '1-2.json', '-webhook-.json'):
        _write(folder, name)
    for _ in range(3):
        _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['csr.rejected']
    assert sorted(_files(folder)) == ['-webhook-.json', '.json', '1-2.json', 'notes.json']


@pytest.mark.parametrize('broken', ['listdir', 'lock', 'a file'])
def test_a_folder_that_does_not_read_keeps_no_delivery_back(bound, folder, monkeypatch, caplog, broken):
    _hold_one(bound)
    _pending_webhook(bound.app)

    def denied(*_a, **_k):
        raise PermissionError(13, 'Permission denied')
    with monkeypatch.context() as patch:
        if broken == 'listdir':
            patch.setattr(kept.os, 'listdir', denied)
        elif broken == 'lock':
            patch.setattr(kept, 'process_lock', denied)
        else:
            patch.setattr(kept, 'directory', lambda: __file__)
        for _ in range(3):
            _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['ca.created']
    assert len(_errors(caplog)) == 1, _errors(caplog)
    _pass(bound.app)
    assert [body['event'] for body in bound.sent] == ['ca.created', 'csr.rejected']


@pytest.mark.parametrize('event_type', ['certificate.renewed', 'crl.updated'])
def test_a_file_that_cannot_be_removed_doubles_nothing(bound, folder, monkeypatch, caplog, event_type):
    _hold_one(bound, event_type)
    _pending_webhook(bound.app)

    def denied(*_a, **_k):
        raise PermissionError(13, 'Permission denied')
    with monkeypatch.context() as patch:
        patch.setattr(kept.os, 'unlink', denied)
        for _ in range(3):
            _pass(bound.app)
        # The same event again, alone in its row since: the file left behind asks for nothing more
        _publish(bound.app, lambda: PUBLISHED[event_type](bound.ids))
        for _ in range(3):
            _pass(bound.app)
    kept._queued.clear()  # a restart of the service, the folder fixed
    _pass(bound.app)
    _pass(bound.app)
    assert sorted(body['event'] for body in bound.sent) == sorted(['ca.created', event_type, event_type])
    assert bound.pushed == PUSHED[event_type] * 2
    assert _files(folder) == [] and all('not removed' in m for m in _errors(caplog)) and _errors(caplog)


def test_nor_does_its_row_taken_over_by_a_later_event(bound, monkeypatch):
    _hold_one(bound, 'crl.updated')

    def denied(*_a, **_k):
        raise PermissionError(13, 'Permission denied')
    monkeypatch.setattr(kept.os, 'unlink', denied)
    with bound.app.app_context():
        kept.replay(DeployService._QUEUE, DeployService._write_deliveries)
    _publish(bound.app, lambda: PUBLISHED['crl.updated'](bound.ids))
    with monkeypatch.context() as patch:  # sent by the leader, which has not that file
        patch.setattr(kept, 'replay', lambda *a: None)
        _pass(bound.app)
    assert bound.pushed == ['crl']
    _pass(bound.app)
    assert bound.pushed == ['crl']


def test_a_webhook_and_a_deployment_made_after_the_event_do_not_get_it(bound):
    _hold_one(bound, 'certificate.renewed')
    _hold_one(bound, 'crl.updated')
    with bound.app.app_context():
        later = utc_now() + timedelta(seconds=1)
        target = DeployTarget(name=f'late-{uuid.uuid4().hex[:8]}', host='127.0.0.1', port=22, username='ucm',
                              private_key=encrypt_text('-'))
        late = WebhookEndpoint(name=f'late-{uuid.uuid4().hex[:8]}', url='https://late.example/x', events='["*"]',
                               enabled=True, created_at=later)
        db.session.add_all([target, late])
        db.session.flush()
        db.session.add_all([
            DeployBinding(target_id=target.id, certificate_id=bound.ids['certificate'], cert_path='/x', created_at=later),
            CRLDeployBinding(target_id=target.id, ca_id=bound.ids['ca'], crl_path='/x', created_at=later)])
        db.session.commit()
        late_id = late.id
    _pass(bound.app)
    assert len(bound.sent) == 2 and sorted(bound.pushed) == ['certificate', 'crl']
    with bound.app.app_context():
        assert WebhookDelivery.query.filter_by(endpoint_id=late_id).count() == 0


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

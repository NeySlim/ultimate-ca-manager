"""A push ends before the lease of its claim does, whatever the target does: past the lease the
scheduler would push a second time. Real SSH and HTTP servers that never finish."""
import io
import socket
import threading
import time
import uuid
from datetime import timedelta

import paramiko
import pytest

from models import CA, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery, DeployTarget, db
from security.encryption import encrypt_text
from services.deploy import failures
from services.deploy import http as deploy_http
from services.deploy import service as deploy_module
from services.deploy import ssh as deploy_ssh
from services.deploy.service import DeployService
from services.webhook_service import WebhookService  # noqa: F401 (its subscribers, as in production)
from tests.test_restore_held_database import _admin_user, _client, _on_sqlite, file_database
from utils.datetime_utils import utc_now


class _Files(paramiko.SFTPServerInterface):
    """An SFTP server that accepts every file, or never answers a write."""

    def __init__(self, server, *args, **kwargs):
        super().__init__(server, *args, **kwargs)
        self.silent = server.silent_sftp

    def open(self, path, flags, attr):
        if self.silent:
            threading.Event().wait(20)
        handle = paramiko.SFTPHandle(flags)
        handle.writefile = io.BytesIO()
        return handle

    def chattr(self, path, attr):
        return paramiko.SFTP_OK

    def posix_rename(self, old, new):
        return paramiko.SFTP_OK

    def remove(self, path):
        return paramiko.SFTP_OK


class _Host(paramiko.ServerInterface):
    def __init__(self, sshd):
        self.sshd, self.silent_sftp = sshd, sshd.silent_sftp

    def get_allowed_auths(self, username):
        return 'publickey'

    def check_auth_publickey(self, username, key):
        return paramiko.AUTH_SUCCESSFUL

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_exec_request(self, channel, command):
        self.sshd.commands.append(command.decode())
        if self.sshd.exit_status is not None:
            threading.Timer(0.1, lambda: (channel.send_exit_status(self.sshd.exit_status), channel.close())).start()
        return True  # else the command runs for ever


@pytest.fixture
def sshd():
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(5)
    transports = []

    class Sshd:
        port = listener.getsockname()[1]
        commands, exit_status, silent_sftp = [], None, False
    sshd = Sshd()
    sshd.commands = []
    host_key = paramiko.ECDSAKey.generate()

    def serve():
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(conn)
            transports.append(transport)
            transport.add_server_key(host_key)
            transport.set_subsystem_handler('sftp', paramiko.SFTPServer, _Files)
            try:
                transport.start_server(server=_Host(sshd))
            except (paramiko.SSHException, EOFError, OSError):
                pass
    threading.Thread(target=serve, daemon=True).start()
    yield sshd
    listener.close()
    for transport in transports:
        transport.close()


@pytest.fixture
def slow_api():
    """An HTTP API that sends one header byte now and then, never the end: no read of it times out."""
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(5)
    stop = threading.Event()

    def drip(conn):
        try:
            conn.recv(65536)
            conn.sendall(b'HTTP/1.1 200 OK\r\nX-Slow: ')
            while not stop.wait(0.1):
                conn.sendall(b'a')
        except OSError:
            pass

    def serve():
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=drip, args=(conn,), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1]
    stop.set()
    listener.close()


@pytest.fixture
def own(app, tmp_path):
    """The application, on a file database on SQLite: the tests write from other threads."""
    import contextlib
    with file_database(app, str(tmp_path / 'own.db')) if _on_sqlite(app) else contextlib.nullcontext():
        made = []
        with app.app_context():
            DeployDelivery.query.delete()
            db.session.commit()
        yield app, made
        DeployService._outcomes._kept.clear()
        DeployService._given_up.clear()
        with app.app_context():
            db.session.rollback()
            DeployDelivery.query.delete()
            for model in (DeployBinding, CRLDeployBinding):
                model.query.filter(model.target_id.in_([t for t, _c, _a in made])).delete(synchronize_session=False)
            for target_id, certificate_id, ca_id in made:
                DeployTarget.query.filter_by(id=target_id).delete()
                Certificate.query.filter_by(id=certificate_id).delete()
                CA.query.filter_by(id=ca_id).delete()
            db.session.commit()


@pytest.fixture
def bind(own, monkeypatch):
    """bind(port, crl=False) -> id of a binding to the SSH server on *port*, with a reload command."""
    app, made = own
    files = staticmethod(lambda *a, **k: [('/etc/x.pem', b'PEM', 0o644)])
    monkeypatch.setattr(DeployService, 'resolve_files', files)
    monkeypatch.setattr(DeployService, 'resolve_crl_files', files)
    key = io.StringIO()
    paramiko.ECDSAKey.generate().write_private_key(key)

    def bind(port=22, crl=False):
        with app.app_context():
            certificate = Certificate(refid=uuid.uuid4().hex, descr='slow.example.test', crt='', serial_number='11')
            ca = CA(refid=uuid.uuid4().hex, descr='Slow CA', crt='')
            target = DeployTarget(name=f'slow-{uuid.uuid4().hex[:8]}', host='127.0.0.1', port=port, username='ucm',
                                  private_key=encrypt_text(key.getvalue()))
            db.session.add_all([certificate, ca, target])
            db.session.flush()
            binding = (CRLDeployBinding(target_id=target.id, ca_id=ca.id, crl_path='/etc/x.crl', reload_command='reload')
                       if crl else DeployBinding(target_id=target.id, certificate_id=certificate.id,
                                                 cert_path='/etc/x.pem', reload_command='reload'))
            db.session.add(binding)
            db.session.commit()
            made.append((target.id, certificate.id, ca.id))
            return binding.id
    return bind


def _queue(app, binding_id, crl=False, **more):
    with app.app_context():
        row = DeployDelivery(binding_id=binding_id, binding_type='crl' if crl else 'certificate',
                             event_type='certificate.renewed', next_attempt_at=utc_now(), **more)
        db.session.add(row)
        db.session.commit()
        return row.id


def _row(app, **which):
    with app.app_context():
        return DeployDelivery.query.filter_by(**which).one().to_dict()


def _pass(app):
    with app.app_context():
        return DeployService.process_pending_deliveries()


# ------------------------------------------------------------------ the limit

def test_the_limit_leaves_time_to_record_the_outcome_under_the_lease():
    assert 0 < deploy_ssh.PUSH_SECONDS <= DeployService._CLAIM_LEASE_SECONDS - 30


@pytest.mark.parametrize('silent_sftp', [False, True])
@pytest.mark.parametrize('how', ['now', 'scheduled'])
def test_a_push_that_never_ends_is_a_failure_that_says_so(own, bind, sshd, monkeypatch, how, silent_sftp):
    app, _made = own
    monkeypatch.setattr(deploy_ssh, 'PUSH_SECONDS', 2)
    sshd.silent_sftp = silent_sftp
    binding_id = bind(sshd.port)
    started = time.monotonic()
    if how == 'now':
        answer = _client(app, _admin_user(app)['username']).post(f'/api/v2/deploy/bindings/{binding_id}/deploy')
        assert answer.status_code == 502
    else:
        _queue(app, binding_id, max_attempts=1)
        _pass(app)
    assert time.monotonic() - started < 10
    row = _row(app, binding_id=binding_id)
    assert row['status'] == 'failed'
    expected = 'The SFTP transfer did not finish in' if silent_sftp else 'The reload command did not finish in'
    assert row['last_error'].startswith(expected) and '2 s' in row['last_error']
    assert sshd.commands == ([] if silent_sftp else ['reload'])


@pytest.mark.parametrize('status, delivered', [(0, True), (3, False)])
def test_a_command_that_ends_in_time_keeps_its_exit_code(own, bind, sshd, status, delivered):
    app, _made = own
    sshd.exit_status = status
    binding_id = bind(sshd.port)
    _queue(app, binding_id, max_attempts=1)
    _pass(app)
    row = _row(app, binding_id=binding_id)
    assert row['detail']['reload_exit'] == status
    assert (row['status'] == 'delivered') is delivered
    assert delivered or row['last_error'].startswith('Reload command exited 3')


def test_nothing_is_written_after_a_connection_that_took_all_the_time(own, bind, sshd, monkeypatch):
    app, _made = own
    real = deploy_ssh.open_client

    def slow(*args):
        client = real(*args)
        time.sleep(0.6)
        return client
    monkeypatch.setattr(deploy_ssh, 'open_client', slow)
    monkeypatch.setattr(deploy_ssh, 'PUSH_SECONDS', 0.5)
    written = []
    monkeypatch.setattr(deploy_ssh, 'push_files', lambda client, files: written.append(files))
    binding_id = bind(sshd.port)
    _queue(app, binding_id, max_attempts=1)
    _pass(app)
    assert written == [] and sshd.commands == []
    assert 'connect' in _row(app, binding_id=binding_id)['last_error']


def test_an_api_that_never_ends_its_answer_is_a_failure_that_says_so(slow_api, monkeypatch):
    import utils.ssrf_protection as ssrf
    monkeypatch.setattr(ssrf, '_resolve_and_validate', lambda url, *a, **k: ('api.example.test', ['127.0.0.1']))
    monkeypatch.setattr(deploy_http, 'PUSH_SECONDS', 1)
    target = DeployTarget(kind='http', url=f'http://api.example.test:{slow_api}/x', body_template='{}', http_method='PUT')
    started = time.monotonic()
    with pytest.raises(deploy_http.DeployHTTPError, match='did not answer in 1 s'):
        deploy_http.push(target, {})
    assert time.monotonic() - started < 5


def test_each_delivery_of_a_pass_has_a_whole_lease(own, bind, monkeypatch):
    """Claimed after a slow push, the next one had what was left of the lease of the pass."""
    app, _made = own
    clock = [utc_now()]
    monkeypatch.setattr(deploy_module, 'cluster_utc_now', lambda: clock[0])
    leases = []

    def push(delivery, claimed):
        leases.append((delivery.next_attempt_at - clock[0]).total_seconds())
        clock[0] += timedelta(seconds=150)
        return True
    monkeypatch.setattr(DeployService, 'execute_delivery', staticmethod(push))
    binding_id = bind()
    for _ in range(3):
        _queue(app, binding_id)
    clock[0] = utc_now()
    _pass(app)
    assert leases == [DeployService._CLAIM_LEASE_SECONDS] * 3


# -------------------------------------------------- what happens during a push asked for now

@pytest.fixture
def during(own, bind, monkeypatch):
    """during(change, crl=False): 'Deploy now', *change(delivery id)* being made by another thread during the push."""
    app, _made = own

    class Client:
        def close(self):
            pass
    monkeypatch.setattr(deploy_ssh, 'open_client', lambda *a: (Client(), None))
    monkeypatch.setattr(deploy_ssh, 'run_command', lambda client, command: (0, ''))

    def ask(change, crl=False):
        binding_id = bind(crl=crl)
        client = _client(app, _admin_user(app)['username'])
        raised = []

        def changed():
            with app.app_context():
                try:
                    change(DeployDelivery.query.filter_by(binding_id=binding_id).one())
                    db.session.commit()
                except Exception as e:
                    raised.append(e)

        def push_files(_client_, _files):
            monkeypatch.setattr(deploy_ssh, 'push_files', lambda *a: None)
            thread = threading.Thread(target=changed)
            thread.start()
            thread.join()
        monkeypatch.setattr(deploy_ssh, 'push_files', push_files)
        path = 'crl-bindings' if crl else 'bindings'
        answer = client.post(f'/api/v2/deploy/{path}/{binding_id}/deploy')
        assert raised == []
        return answer, binding_id
    return ask


@pytest.mark.parametrize('crl', [False, True])
def test_a_push_recorded_as_delivered_by_another_answers_200(during, crl):
    def delivered(row):
        row.next_attempt_at += timedelta(seconds=200)
        row.status, row.delivered_at = 'delivered', utc_now()
    answer, _binding_id = during(delivered, crl)
    assert answer.status_code == 200 and answer.get_json()['data']['status'] == 'delivered'


def test_a_deployment_removed_during_its_push_is_not_a_server_error(during):
    answer, _binding_id = during(db.session.delete)
    assert answer.status_code == 409


def test_a_crl_published_during_a_push_keeps_its_retries(own, during):
    app, _made = own

    def published(row):
        ca_id = db.session.get(CRLDeployBinding, row.binding_id).ca_id
        DeployService.enqueue_crl_for_event('crl.updated', {'crl': {'ca_id': ca_id}})
    _answer, binding_id = during(published, crl=True)
    row = _row(app, binding_id=binding_id)
    assert (row['status'], row['event_type'], row['attempts']) == ('pending', 'crl.updated', 0)
    assert row['max_attempts'] == DeployService.DEFAULT_MAX_ATTEMPTS


def test_a_certificate_renewed_during_a_push_has_a_delivery_of_its_own(own, during):
    app, _made = own

    def renewed(row):
        certificate_id = db.session.get(DeployBinding, row.binding_id).certificate_id
        DeployService.enqueue_for_event('certificate.renewed', {'certificate': {'id': certificate_id}})
    answer, binding_id = during(renewed)
    assert answer.status_code == 200
    row = _row(app, binding_id=binding_id, event_type='certificate.renewed')
    assert (row['status'], row['max_attempts']) == ('pending', DeployService.DEFAULT_MAX_ATTEMPTS)
    assert _pass(app)['delivered'] == 1


# ------------------------------------------------------------------ who tells a failure

@pytest.mark.parametrize('taken', [False, True])
def test_a_failure_is_told_by_the_node_that_recorded_it(own, bind, monkeypatch, taken):
    app, _made = own
    told = []
    monkeypatch.setattr(failures, 'announce', lambda ids: told.extend(ids))

    def elsewhere(row_id):
        with app.app_context():
            row = db.session.get(DeployDelivery, row_id)
            row.next_attempt_at += timedelta(seconds=200)
            row.status, row.failed_at = 'failed', utc_now()
            db.session.commit()

    def refused(*_args):
        if taken:
            thread = threading.Thread(target=elsewhere, args=(row_id,))
            thread.start()
            thread.join()
        raise deploy_ssh.DeploySSHError('Connection refused')
    monkeypatch.setattr(deploy_ssh, 'open_client', refused)
    row_id = _queue(app, bind(), max_attempts=1)
    _pass(app)
    assert _row(app, id=row_id)['status'] == 'failed'
    assert told == ([] if taken else [row_id])


def test_a_new_leader_tells_nothing_of_its_former_leadership(app, monkeypatch):
    from services import scheduler_service
    from services.scheduler_service import SchedulerService
    monkeypatch.setattr(scheduler_service, '_ha', lambda: True)
    monkeypatch.setattr(scheduler_service, '_drop_abandoned_requests', lambda: None)
    scheduler = SchedulerService()
    monkeypatch.setattr(scheduler, '_in_app', lambda fn, *a, **k: fn(*a, **k))
    DeployService.register(scheduler)
    DeployService._given_up.append(7)
    scheduler._took_leadership()
    assert DeployService._given_up == []
    assert scheduler.tasks['deploy_delivery'].interval == 30


# ------------------------------------------------------------------ the audit of a binding

@pytest.mark.parametrize('how', ['certificate', 'crl', 'reattach'])
def test_a_saved_binding_is_audited_before_its_push(own, bind, monkeypatch, how):
    """Committed before the push, the change must have its entry even if UCM stops during it."""
    from models import AuditLog
    app, made = own
    binding_id = bind(crl=how == 'crl')
    action = 'crl_deploy_binding_update' if how == 'crl' else 'deploy_binding_update'
    target_id = str(made[-1][0])
    if how == 'reattach':
        bind()
        with app.app_context():
            binding = db.session.get(DeployBinding, binding_id)
            binding.attention_reason, binding.attention_successor_id = 'path_in_use', made[-1][1]
            db.session.commit()
    seen = []

    def push(*_args):
        with app.app_context():
            entries = AuditLog.query.filter_by(resource_type='deploy_target', resource_id=target_id)
            seen.append(([e.action for e in entries], db.session.get(
                CRLDeployBinding if how == 'crl' else DeployBinding, binding_id).to_dict()))
        raise deploy_ssh.DeploySSHError('Connection refused')
    monkeypatch.setattr(deploy_ssh, 'open_client', lambda *a: _in_thread(push))
    client = _client(app, _admin_user(app)['username'])
    if how == 'reattach':
        answer = client.post(f'/api/v2/deploy/bindings/{binding_id}/reattach')
    else:
        path = 'crl-bindings' if how == 'crl' else 'bindings'
        answer = client.patch(f'/api/v2/deploy/{path}/{binding_id}', json={'reload_command': 'other'})
    assert answer.status_code == 200, answer.data
    (actions, saved), = seen
    assert actions == [action]
    assert saved['certificate_id'] == made[-1][1] if how == 'reattach' else saved['reload_command'] == 'other'


def _in_thread(func):
    raised = []

    def run():
        try:
            func()
        except Exception as e:
            raised.append(e)
    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    raise raised[0]

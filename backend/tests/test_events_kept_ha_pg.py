"""HA: an event PostgreSQL did not take is kept by the node that published it, which queues it once."""
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime

import psycopg
import pytest
from sqlalchemy import event as sa_event
from sqlalchemy.exc import OperationalError

from config.settings import Config
from models import CA, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery, DeployTarget, WebhookDelivery, db
from services.deploy.service import DeployService
from services.events import event_bus, kept
from services.webhook_service import WebhookEndpoint, WebhookService, emit_cert_renewed
from tests.test_factor_change_sessions import PG_URL, pg_nodes
from utils.datetime_utils import utc_isoformat

pytestmark = [pytest.mark.postgres, pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL')]


@pytest.fixture
def cluster(app, monkeypatch, tmp_path):
    """Two HA nodes, each with its own disk; one webhook, one certificate and one CRL bound to a server."""
    here = []
    monkeypatch.setattr(kept, 'directory', lambda: str(tmp_path / here[-1]))
    with pg_nodes(monkeypatch) as (first, second, schema):
        monkeypatch.setattr(Config, 'HA_MODE', True)

        class Cluster:
            nodes = {'a': first, 'b': second}

            @staticmethod
            def on(node, func):
                here.append(node)
                with Cluster.nodes[node].app_context():
                    try:
                        return func()
                    finally:
                        db.session.remove()
                        here.pop()

            @staticmethod
            def files(node):
                folder = tmp_path / node
                return [f for f in os.listdir(folder) if f.endswith('.json')] if folder.is_dir() else []

            @staticmethod
            def queued():
                def read():
                    return (sorted(d.event_type for d in WebhookDelivery.query),
                            sorted((d.binding_type, d.event_type) for d in DeployDelivery.query))
                return Cluster.on('b', read)

            @staticmethod
            def server():
                connection = psycopg.connect(PG_URL, autocommit=True)
                connection.execute(f'SET search_path TO "{schema}"')
                return connection
        Cluster.schema = schema

        def fill():
            tag = uuid.uuid4().hex[:8]
            certificate = Certificate(refid=uuid.uuid4().hex, descr='kept', crt='', serial_number=tag)
            ca = CA(refid=uuid.uuid4().hex, descr='Kept CA', crt='')
            target = DeployTarget(name=tag, host='127.0.0.1', port=22, username='ucm', private_key='-')
            db.session.add_all([certificate, ca, target, WebhookEndpoint(
                name=tag, url='https://hook.example/x', events='["*"]', enabled=True)])
            db.session.flush()
            db.session.add_all([
                DeployBinding(target_id=target.id, certificate_id=certificate.id, cert_path='/etc/x.pem'),
                CRLDeployBinding(target_id=target.id, ca_id=ca.id, crl_path='/etc/x.crl')])
            db.session.commit()
            Cluster.certificate, Cluster.ca = certificate.id, ca.id
        Cluster.on('a', fill)
        yield Cluster


def _publish(cluster):
    emit_cert_renewed({'id': cluster.certificate, 'descr': 'kept'})
    event_bus.emit('crl.updated', {'crl': {'ca_id': cluster.ca}})


ALL = (['certificate.renewed', 'crl.updated'], [('certificate', 'certificate.renewed'), ('crl', 'crl.updated')])


def _refusing(cluster, how):
    """PostgreSQL as an action finds it just after its commit; returns what ends it."""
    setting = {'standby': 'default_transaction_read_only=on', 'lock timeout': 'lock_timeout=200ms'}.get(how)

    def connecting(_dialect, _record, _args, params):
        if setting is None:
            raise psycopg.OperationalError('connection refused')
        params['options'] = f"{params.get('options', '')} -c {setting}"
    server, engines = cluster.server(), []
    if how == 'lock timeout':
        server.autocommit = False
        server.execute('LOCK TABLE webhook_deliveries, deploy_deliveries IN ACCESS EXCLUSIVE MODE')
    for node in cluster.nodes.values():
        with node.app_context():
            engines.append(db.engine)
    for engine in engines:
        sa_event.listen(engine, 'do_connect', connecting)
        engine.dispose()

    def ended():
        server.close()
        for engine in engines:
            sa_event.remove(engine, 'do_connect', connecting)
            engine.dispose()
    return ended


@contextmanager
def _unanswered(monkeypatch):
    """Every commit is made, and its connection breaks before the answer."""
    real = db.session.commit

    def commit():
        real()
        raise OperationalError('COMMIT', {}, psycopg.OperationalError('server closed the connection'))
    with monkeypatch.context() as patch:
        patch.setattr(db.session, 'commit', commit)
        yield


def _deliver_all():
    for model in (WebhookDelivery, DeployDelivery):
        model.query.update({'status': 'delivered'})
    db.session.commit()


@pytest.mark.parametrize('how', ['cut', 'standby', 'lock timeout'])
def test_the_node_that_published_the_event_queues_it_once(cluster, caplog, how):
    ended = _refusing(cluster, how)
    try:
        cluster.on('a', lambda: _publish(cluster))
        kept_then = len(cluster.files('a'))
        cluster.on('a', kept.replay_all)  # still refused: they stay
        assert kept_then == len(cluster.files('a')) == 4
    finally:
        ended()
    assert not [r for r in caplog.records if r.levelname == 'ERROR' and 'vent' in r.getMessage()]
    cluster.on('b', kept.replay_all)  # another node has not that disk
    assert cluster.queued() == ([], [])
    cluster.on('a', kept.replay_all)
    cluster.on('a', kept.replay_all)
    assert cluster.queued() == ALL and cluster.files('a') == []


def test_a_commit_whose_answer_was_lost_is_not_queued_twice(cluster, monkeypatch):
    """The rows are there, delivered since by the leader; the publisher only saw its connection break."""
    with _unanswered(monkeypatch):
        cluster.on('a', lambda: _publish(cluster))
    assert len(cluster.files('a')) == 4 and cluster.queued() == ALL
    cluster.on('b', _deliver_all)
    cluster.on('a', kept.replay_all)
    assert cluster.queued() == ALL and cluster.files('a') == []


def test_a_crl_push_that_took_the_event_over_is_not_queued_twice(cluster, monkeypatch):
    """The event joined a pending push, its commit unanswered; that push is done since."""
    def publish():
        event_bus.emit('crl.updated', {'crl': {'ca_id': cluster.ca}})
    cluster.on('a', publish)
    with _unanswered(monkeypatch):
        cluster.on('a', publish)
    cluster.on('b', _deliver_all)
    cluster.on('a', kept.replay_all)
    assert cluster.queued()[1] == [('crl', 'crl.updated')] and cluster.files('a') == []


def test_a_commit_still_waiting_on_the_server_is_awaited(cluster, monkeypatch):
    """Synchronous replication: the server may still hold the commit of a connection that was cut."""
    ended = _refusing(cluster, 'cut')
    try:
        cluster.on('a', lambda: emit_cert_renewed({'id': cluster.certificate, 'descr': 'kept'}))
    finally:
        ended()
    [name] = [f for f in cluster.files('a') if '-webhook-' in f]
    here = os.path.join(cluster.on('a', kept.directory), name)
    with open(here) as handle:
        event = json.load(handle)
    server = cluster.server()
    server.autocommit = False
    try:
        server.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (event['id'],))
        server.execute(
            'INSERT INTO webhook_deliveries (endpoint_id, event_type, payload, event_timestamp, status, attempts, '
            'max_attempts, next_attempt_at, created_at) SELECT id, %s, %s, %s, %s, 0, 5, now(), now() '
            'FROM webhook_endpoints',
            (event['event_type'], event['payload'], utc_isoformat(datetime.fromisoformat(event['at'])), 'pending'))
        cluster.on('a', kept.replay_all)
        assert name in cluster.files('a')
        server.commit()
    finally:
        server.close()
    cluster.on('a', kept.replay_all)
    assert cluster.files('a') == [] and cluster.queued()[0] == ['certificate.renewed']


def test_in_ha_the_replay_is_a_task_of_every_node(app, monkeypatch):
    """A node alone needs none: the passes of its queues do it."""
    from services import scheduler_leader, scheduler_service
    assert 'kept_events' not in scheduler_service.get_scheduler().tasks
    monkeypatch.setattr(scheduler_service, '_scheduler', None)
    monkeypatch.setattr(scheduler_leader, 'claim_node_at_start', lambda *a, **k: None)
    monkeypatch.setattr('utils.ha.validate_ha_config', lambda *a, **k: None)
    monkeypatch.setattr(Config, 'HA_MODE', True)
    with pg_nodes(monkeypatch):
        task = scheduler_service.get_scheduler().tasks['kept_events']
        assert task.per_node and task.func is kept.replay_all

"""The answers of GET /api/v2/system/instance kept in contracts/api (#403): a field removed, renamed or
retyped makes a test fail here instead of breaking the fleet console. One file per case, since null is a type."""
import copy
import json

import pytest

from config.settings import Config
from models import db, CA, SystemConfig
from tests.api_contract import assert_contract, load_contract, shape_errors
from tests.conftest import assert_success
from tests.test_instance_state import _key, _read
from utils.datetime_utils import utc_now
from datetime import timedelta

@pytest.fixture(scope='module')
def state_key(auth_client):
    return _key(auth_client, ['read:instance'], name='instance-contract')


@pytest.fixture
def filled(app, monkeypatch):
    """The state a running instance reaches: a CA to expire, an update found, an archive written."""
    import services.updates as updates
    from services.backup import schedule
    with app.app_context():
        ca = CA(refid='contract-ca', descr='contract', crt='-----BEGIN CERTIFICATE-----x',
                valid_to=utc_now() + timedelta(days=30), serial=0)
        db.session.add_all([ca, SystemConfig(key=updates._NOTIFIED_VERSION_KEY, value='999.0'),
                            SystemConfig(key=updates._LAST_CHECK_TS_KEY, value='1700000000')])
        db.session.commit()
        ca_id = ca.id
    real = schedule.get_schedule
    monkeypatch.setattr(schedule, 'get_schedule', lambda *a, **k: {
        **real(*a, **k), 'enabled': True, 'last_archive_age_seconds': 3600,
        'last_outcome': 'ok', 'last_outcome_at': '2026-11-26T02:00:07Z'})
    yield
    with app.app_context():
        CA.query.filter_by(id=ca_id).delete()
        for key in (updates._NOTIFIED_VERSION_KEY, updates._LAST_CHECK_TS_KEY):
            SystemConfig.query.filter_by(key=key).delete()
        db.session.commit()


@pytest.fixture
def cluster(app, monkeypatch):
    """HA with two nodes written by the real heartbeat, read back by the real registry."""
    import services.scheduler_service as scheduler
    import services.updates as updates
    from models import ClusterNode
    from services import scheduler_leader as leader
    monkeypatch.setattr(Config, 'HA_MODE', True)
    monkeypatch.setattr(Config, 'NODE_ID', 'ucm-a')
    monkeypatch.setattr(updates, 'package_family', lambda: 'deb')
    monkeypatch.setattr(scheduler, 'get_scheduler', lambda: type('S', (), {'wake_interval': 5})())
    with app.app_context():
        # Only this test's two nodes: a leftover row would be compared in their place
        assert ClusterNode.query.count() == 0
        assert leader.write_heartbeat('ucm-a', True, utc_now())
        assert leader.write_heartbeat('ucm-b', False, utc_now(), token='contract-node-b')
    yield
    with app.app_context():
        ClusterNode.query.filter(ClusterNode.node_id.in_(('ucm-a', 'ucm-b'))).delete(synchronize_session=False)
        db.session.commit()


@pytest.fixture
def maintenance(app, cluster, monkeypatch):
    """The app's maintenance view holding a manual row (SQLite cannot run Hold.begin), never re-read."""
    from services import cluster_maintenance as cm
    monkeypatch.setattr(cm, 'OBSERVE_TTL_SECONDS', 3600)
    now = utc_now()
    view = cm.view_of(app)
    view.set({'token': 'contract', 'reason': cm.REASON_MANUAL, 'phase': cm.PHASE_MANUAL, 'node_id': 'ucm-a',
              'started_at': now, 'expires_at': now + timedelta(minutes=10), 'restored_at': None,
              'actor': 'contract'}, now)
    yield view
    view.row, view.observed, view.process_started, view.deadline = None, None, None, 0.0


def _single_node(app, key):
    return assert_success(_read(app, key))


def test_single_node_answer_matches_contract(app, state_key, filled):
    data = _single_node(app, state_key)
    assert data['mode']['ha'] is False and data['mode']['nodes'] is None
    assert_contract('system_instance', data)


def test_ha_answer_matches_contract(app, state_key, filled, cluster):
    data = _single_node(app, state_key)
    assert data['mode']['ha'] is True and data['health']['checks']['cluster']['status'] == 'ok'
    nodes = {n['node_id']: n for n in data['mode']['nodes']}
    assert nodes['ucm-a']['leader'] is True and nodes['ucm-b']['leader'] is False
    assert nodes['ucm-a']['version'] == Config.APP_VERSION and nodes['ucm-b']['package_family'] == 'deb'
    assert_contract('system_instance_ha', data)


def test_ha_maintenance_answer_matches_contract(app, state_key, filled, maintenance):
    data = _single_node(app, state_key)
    held = data['health']['maintenance']
    assert data['health']['status'] == 'maintenance'
    assert (held['reason'], held['phase'], held['node_id']) == ('manual', 'manual', 'ucm-a')
    assert_contract('system_instance_ha_maintenance', data)


def test_database_down_answer_matches_contract(app, state_key, monkeypatch):
    from api import health_routes
    monkeypatch.setattr(health_routes, '_check_database',
                        lambda: {'status': 'error', 'message': 'Database connection failed'})
    data = _single_node(app, state_key)
    assert data['cas'] is None and data['health']['checks']['database']['status'] == 'error'
    assert_contract('system_instance_database_down', data)


def _paths(name):
    stored = load_contract(name)['response']
    top = [(k,) for k in stored]
    nested = [(k, f) for k in ('cas', 'backup', 'update', 'mode', 'health') if stored[k] for f in stored[k]]
    return top + nested


CASES = [(name, path) for name in ('system_instance', 'system_instance_ha', 'system_instance_ha_maintenance',
                                   'system_instance_database_down') for path in _paths(name)]


@pytest.mark.parametrize('name, path', CASES, ids=lambda v: v if isinstance(v, str) else '.'.join(v))
def test_removed_field_breaks_contract(name, path):
    answer = copy.deepcopy(load_contract(name)['response'])
    node = answer
    for part in path[:-1]:
        node = node[part]
    del node[path[-1]]
    assert shape_errors(answer, load_contract(name)['response'])

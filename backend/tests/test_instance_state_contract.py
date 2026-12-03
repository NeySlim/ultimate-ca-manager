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

NODES = [{'node_id': n, 'leader': n == 'ucm-a', 'stopped': False, 'stale': False, 'version': '3.4',
          'heartbeat_at': '2026-11-26T09:59:42Z', 'package_family': 'deb'} for n in ('ucm-a', 'ucm-b')]
MAINTENANCE = {'reason': 'restore', 'phase': 'restoring', 'node_id': 'ucm-a', 'started_at': '2026-11-26T09:58:00Z',
               'expires_at': '2026-11-26T10:08:00Z', 'restored_at': None}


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


def _cluster(monkeypatch, maintenance=None):
    import services.scheduler_leader as leader
    import services.scheduler_service as scheduler
    from api import health_routes
    monkeypatch.setattr(Config, 'HA_MODE', True)
    monkeypatch.setattr(Config, 'NODE_ID', 'ucm-a')
    monkeypatch.setattr(leader, 'cluster_nodes_detail', lambda *a, **k: copy.deepcopy(NODES))
    monkeypatch.setattr(scheduler, 'get_scheduler', lambda: type('S', (), {'wake_interval': 5})())
    monkeypatch.setattr(health_routes, '_check_cluster', lambda: {'status': 'ok'})
    monkeypatch.setattr(health_routes, '_maintenance', lambda refresh=True: maintenance)


def _single_node(app, key):
    return assert_success(_read(app, key))


def test_single_node_answer_matches_contract(app, state_key, filled):
    data = _single_node(app, state_key)
    assert data['mode']['ha'] is False and data['mode']['nodes'] is None
    assert_contract('system_instance', data)


def test_ha_answer_matches_contract(app, state_key, filled, monkeypatch):
    _cluster(monkeypatch)
    data = _single_node(app, state_key)
    assert data['mode']['ha'] is True and len(data['mode']['nodes']) == 2
    assert_contract('system_instance_ha', data)


def test_ha_maintenance_answer_matches_contract(app, state_key, filled, monkeypatch):
    _cluster(monkeypatch, MAINTENANCE)
    data = _single_node(app, state_key)
    assert data['health']['maintenance'] == MAINTENANCE and data['health']['status'] == 'maintenance'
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

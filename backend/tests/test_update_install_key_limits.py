"""A write:updates key installs what the instance's channel offers; options need admin:system."""
import json

import pytest

from tests.conftest import assert_success

PATH = '/api/v2/system/updates/install'


def _key(auth_client, permissions, name):
    r = auth_client.post('/api/v2/account/apikeys', data=json.dumps(
        {'name': name, 'permissions': permissions, 'password': 'changeme123'}), content_type='application/json')
    return assert_success(r, 201)['key']


@pytest.fixture(scope='module')
def update_key(auth_client):
    return _key(auth_client, ['write:updates'], 'limits-update')


@pytest.fixture(scope='module')
def admin_key(auth_client):
    return _key(auth_client, ['admin:system'], 'limits-admin')


@pytest.fixture
def spy(monkeypatch):
    import services.updates as su
    calls = []

    def fake(**kwargs):
        calls.append(kwargs)
        return {'update_available': False}

    monkeypatch.setattr(su, 'check_for_updates', fake)
    monkeypatch.setattr(su, 'is_container_install', lambda: False)
    return calls


def _post(app, key, body):
    return app.test_client().post(PATH, data=json.dumps(body), content_type='application/json',
                                  headers={'X-API-Key': key})


@pytest.mark.parametrize('body', [{'include_prereleases': True}, {'include_dev': True},
                                  {'major_upgrade': True}])
def test_update_key_cannot_choose_options(app, update_key, spy, body):
    assert _post(app, update_key, body).status_code == 403
    assert spy == []


def test_update_key_follows_the_instance_channel(app, update_key, spy, monkeypatch):
    import services.updates as su
    for channel in ('stable', 'rc'):
        monkeypatch.setattr(su, 'get_update_settings', lambda c=channel: {'channel': c})
        spy.clear()
        _post(app, update_key, {})
        assert [c.get('channel') for c in spy] == [channel]


@pytest.mark.parametrize('value', ['false', 'true', 1, 'yes', None])
@pytest.mark.parametrize('field', ['include_prereleases', 'include_dev', 'major_upgrade'])
def test_non_boolean_flag_is_a_400(app, admin_key, update_key, spy, field, value):
    for key in (admin_key, update_key):
        assert _post(app, key, {field: value}).status_code == 400
    assert spy == []


def test_admin_flags_reach_the_check_as_booleans(app, admin_key, spy):
    _post(app, admin_key, {'include_prereleases': False, 'include_dev': False})
    _post(app, admin_key, {'include_prereleases': True})
    assert [(c['include_prereleases'], c['include_dev']) for c in spy] == [(False, False), (True, False)]


@pytest.mark.parametrize('qs', ['include_prereleases=1', 'include_dev=yes'])
def test_check_route_rejects_non_boolean_flags(app, admin_key, qs):
    r = app.test_client().get(f'/api/v2/system/updates/check?{qs}', headers={'X-API-Key': admin_key})
    assert r.status_code == 400


def test_whatsnew_refuses_keys_but_not_sessions(app, auth_client, admin_key, update_key):
    path = '/api/v2/system/updates/whatsnew'
    for key in (admin_key, update_key):
        assert app.test_client().get(path, headers={'X-API-Key': key}).status_code == 403
    assert auth_client.get(path).status_code == 200

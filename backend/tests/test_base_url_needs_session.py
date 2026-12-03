"""The Base URL builds every password-reset link: an API key never moves it, whatever
its scopes; a session with admin:settings does."""
import json

import pytest

from models import SystemConfig, db

pytestmark = pytest.mark.usefixtures('drop_new_users')

URL = '/api/v2/settings/general'
STORED = 'https://ucm.example.com'


@pytest.fixture(scope='module')
def keys(auth_client):
    made = {}
    for name, scopes in (('star', ['*']), ('settings', ['write:settings', 'admin:settings']),
                         ('write', ['write:settings'])):
        r = auth_client.post('/api/v2/account/apikeys', data=json.dumps(
            {'password': 'changeme123', 'name': f'base-url-{name}', 'permissions': scopes}),
            content_type='application/json')
        assert r.status_code == 201, r.data
        made[name] = r.get_json()['data']
    yield {name: key['key'] for name, key in made.items()}
    for key in made.values():
        auth_client.delete(f"/api/v2/account/apikeys/{key['id']}")


@pytest.fixture
def stored_base_url(app):
    with app.app_context():
        row = SystemConfig.query.filter_by(key='base_url').first()
        saved = row.value if row else None
        if row is None:
            row = SystemConfig(key='base_url')
            db.session.add(row)
        row.value = STORED
        db.session.commit()
    yield
    with app.app_context():
        row = SystemConfig.query.filter_by(key='base_url').first()
        if saved is None:
            db.session.delete(row)
        else:
            row.value = saved
        db.session.commit()


def _stored(app):
    with app.app_context():
        db.session.expire_all()
        return SystemConfig.query.filter_by(key='base_url').first().value


def _patch(client, body, **kw):
    return client.patch(URL, data=json.dumps(body), content_type='application/json', **kw)


@pytest.mark.parametrize('key', ['star', 'settings', 'write'])
@pytest.mark.parametrize('body', [
    {'base_url': 'https://ucm.attacker.example', 'force': True},
    {'base_url': '', 'system_name': 'UCM'},
    {'base_url': 42},
])
def test_an_api_key_cannot_move_the_base_url(app, keys, stored_base_url, key, body):
    r = _patch(app.test_client(), body, headers={'X-API-Key': keys[key]})
    assert r.status_code == 403, r.data
    message = r.get_json()['message']
    assert 'base_url' in message and 'signed-in session' in message, message
    assert _stored(app) == STORED


def test_an_api_key_sends_the_base_url_it_read(app, keys, stored_base_url):
    r = _patch(app.test_client(), {'base_url': STORED, 'force': True},
               headers={'X-API-Key': keys['settings']})
    assert r.status_code == 200, r.data
    assert _stored(app) == STORED


def test_a_session_moves_the_base_url(app, auth_client, stored_base_url):
    r = _patch(auth_client, {'base_url': 'https://ucm2.example.com', 'force': True})
    assert r.status_code == 200, r.data
    assert _stored(app) == 'https://ucm2.example.com'

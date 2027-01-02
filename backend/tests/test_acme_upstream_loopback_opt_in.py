"""The five doors to an upstream ACME directory follow `acme.client.allow_loopback_upstream`.

Off (the default), a loopback directory is refused with `details.reason` `loopback_blocked`;
on, it is accepted, as the transport underneath already accepts it. Cloud metadata stays
refused either way (`forbidden_target`), and a URL that is not https is `not_https`.
Runs on PostgreSQL too through UCM_TEST_APP_PG_URL.
"""
import json
import socket
import uuid

import pytest
import requests

SETTING = 'acme.client.allow_loopback_upstream'
KEYS = (SETTING, 'acme.client.directory_url', 'acme.proxy.upstream_url')
LABEL = 'loopback-opt-in-'

LOOPBACK = ['https://127.0.0.1:14000/dir', 'https://localhost/dir', 'https://[::1]/dir', 'https://0.0.0.0/dir']
METADATA = ['https://169.254.169.254/dir', 'https://metadata.google.internal/dir']
DIRECTORY = {'newNonce': 'https://127.0.0.1:14000/nonce', 'newAccount': 'https://127.0.0.1:14000/acct',
             'meta': {'termsOfService': 'https://127.0.0.1:14000/tos'}}


@pytest.fixture(autouse=True)
def resolver(monkeypatch):
    """`localhost` resolves to 127.0.0.1 and any other name to a public test address."""
    import utils.ssrf_protection as ssrf

    def answer(host, *a, **kw):
        ip = '127.0.0.1' if host == 'localhost' else '203.0.113.10'
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 0))]
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', answer)


@pytest.fixture(autouse=True)
def settings_restored(app):
    """The three settings this file writes, and the accounts it creates, are put back."""
    from models import db, SystemConfig, AcmeClientAccount
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in KEYS}
    yield
    with app.app_context():
        for k, v in before.items():
            row = SystemConfig.query.filter_by(key=k).first()
            if v is None and row is not None:
                db.session.delete(row)
            elif v is not None:
                if row is None:
                    db.session.add(SystemConfig(key=k, value=v))
                else:
                    row.value = v
        AcmeClientAccount.query.filter(AcmeClientAccount.label.like(f'{LABEL}%')).delete(
            synchronize_session=False)
        db.session.commit()


@pytest.fixture
def directory_server(monkeypatch):
    """A simulated upstream: requests.get answers the directory, every URL it was asked is kept."""
    seen = []

    class _Resp:
        status_code = 200
        headers = {}

        def json(self):
            return DIRECTORY

        def close(self):
            pass

    def get(url, **kw):
        seen.append(url)
        return _Resp()
    monkeypatch.setattr(requests, 'get', get)
    return seen


@pytest.fixture
def registered(monkeypatch):
    """newAccount answered by a stand-in: the registration route reaches it only past its door."""
    import api.v2.acme_client.accounts as accounts
    reached = []

    class _Service:
        def __init__(self, account=None, **kw):
            self.account = account

        def register_account(self, email, chosen=None):
            reached.append(self.account.directory_url)
            return True, 'Account registered', 'https://127.0.0.1:14000/acct/1'
    monkeypatch.setattr(accounts, 'AcmeClientService', _Service)
    return reached


def _set_loopback(app, on):
    from models import db, SystemConfig
    with app.app_context():
        row = SystemConfig.query.filter_by(key=SETTING).first()
        if row is None:
            db.session.add(SystemConfig(key=SETTING, value='true' if on else 'false'))
        else:
            row.value = 'true' if on else 'false'
        db.session.commit()


def _setting(app, key):
    from models import SystemConfig
    with app.app_context():
        row = SystemConfig.query.filter_by(key=key).first()
        return row.value if row else None


def _account_row(app, url):
    from models import db, AcmeClientAccount
    with app.app_context():
        acct = AcmeClientAccount(directory_url=url, label=f'{LABEL}{uuid.uuid4().hex[:8]}',
                                 email='ops@example.com')
        db.session.add(acct)
        db.session.commit()
        return acct.id


def _send(client, method, path, body):
    return getattr(client, method)(path, data=json.dumps(body), content_type='application/json')


# One case per door: (app, client, url) -> response
def _create(app, client, url):
    return _send(client, 'post', '/api/v2/acme/client/accounts',
                 {'directory_url': url, 'label': f'{LABEL}{uuid.uuid4().hex[:8]}', 'email': 'ops@example.com'})


def _register(app, client, url):
    return _send(client, 'post', f'/api/v2/acme/client/accounts/{_account_row(app, url)}/register', {})


def _test_connection(app, client, url):
    return _send(client, 'post', '/api/v2/acme/client/proxy/test-connection', {'url': url})


def _directory_setting(app, client, url):
    return _send(client, 'patch', '/api/v2/acme/client/settings', {'directory_url': url})


def _proxy_upstream_setting(app, client, url):
    return _send(client, 'patch', '/api/v2/acme/client/settings', {'proxy_upstream_url': url})


DOORS = {
    'create': (_create, 201),
    'register': (_register, 200),
    'test-connection': (_test_connection, 200),
    'directory_url': (_directory_setting, 200),
    'proxy_upstream_url': (_proxy_upstream_setting, 200),
}


def _refused(r, reason):
    assert r.status_code == 400, r.data
    body = r.get_json()
    assert body['details']['reason'] == reason, body
    return body


@pytest.mark.parametrize('door', sorted(DOORS))
@pytest.mark.parametrize('url', LOOPBACK)
def test_loopback_is_refused_while_the_setting_is_off(app, auth_client, directory_server, registered, door, url):
    _set_loopback(app, False)
    body = _refused(DOORS[door][0](app, auth_client, url), 'loopback_blocked')
    # The refusal names the setting that lifts it
    assert 'allow_loopback_upstream' in body['message']
    assert directory_server == [] and registered == []


@pytest.mark.parametrize('door', sorted(DOORS))
@pytest.mark.parametrize('url', LOOPBACK)
def test_loopback_is_accepted_once_the_setting_is_on(app, auth_client, directory_server, registered, door, url):
    _set_loopback(app, True)
    case, status = DOORS[door]
    r = case(app, auth_client, url)
    assert r.status_code == status, r.data
    if door == 'test-connection':
        # The fetch itself, not only the door, follows the setting
        assert directory_server == [url]
        assert r.get_json()['data']['terms_of_service'] == DIRECTORY['meta']['termsOfService']
    if door == 'register':
        assert registered == [url]
    if door in ('directory_url', 'proxy_upstream_url'):
        key = 'acme.client.directory_url' if door == 'directory_url' else 'acme.proxy.upstream_url'
        assert _setting(app, key) == url


@pytest.mark.parametrize('door', sorted(DOORS))
@pytest.mark.parametrize('url', METADATA)
@pytest.mark.parametrize('on', [False, True])
def test_cloud_metadata_is_refused_either_way(app, auth_client, directory_server, registered, door, url, on):
    _set_loopback(app, on)
    _refused(DOORS[door][0](app, auth_client, url), 'forbidden_target')
    assert directory_server == [] and registered == []


@pytest.mark.parametrize('door', sorted(DOORS))
def test_a_plain_http_url_is_not_https(app, auth_client, directory_server, registered, door):
    _set_loopback(app, True)
    _refused(DOORS[door][0](app, auth_client, 'http://127.0.0.1:14000/dir'), 'not_https')
    assert directory_server == [] and registered == []


@pytest.mark.parametrize('field,key', [('directory_url', 'acme.client.directory_url'),
                                       ('proxy_upstream_url', 'acme.proxy.upstream_url')])
def test_one_patch_turning_the_setting_on_is_judged_on_the_result(app, auth_client, field, key):
    _set_loopback(app, False)
    url = 'https://127.0.0.1:14000/dir'
    r = _send(auth_client, 'patch', '/api/v2/acme/client/settings', {'allow_loopback_upstream': True, field: url})
    assert r.status_code == 200, r.data
    assert _setting(app, SETTING) == 'true' and _setting(app, key) == url


@pytest.mark.parametrize('field,key', [('directory_url', 'acme.client.directory_url'),
                                       ('proxy_upstream_url', 'acme.proxy.upstream_url')])
def test_one_patch_turning_the_setting_off_is_refused_and_writes_nothing(app, auth_client, field, key):
    _set_loopback(app, True)
    before = _setting(app, key)
    r = _send(auth_client, 'patch', '/api/v2/acme/client/settings',
              {'allow_loopback_upstream': False, field: 'https://127.0.0.1:14000/dir'})
    _refused(r, 'loopback_blocked')
    assert _setting(app, SETTING) == 'true' and _setting(app, key) == before


def test_a_redirect_to_metadata_is_a_failed_test_named_forbidden_target(app, auth_client, monkeypatch):
    """The fetch follows redirects through the same guard: the hop it refuses is named, not `failed`."""
    _set_loopback(app, True)

    class _Moved:
        status_code = 302
        headers = {'Location': 'https://169.254.169.254/latest/meta-data/'}

        def close(self):
            pass
    monkeypatch.setattr(requests, 'get', lambda url, **kw: _Moved())
    r = _test_connection(app, auth_client, 'https://127.0.0.1:14000/dir')
    body = _refused(r, 'forbidden_target')
    assert body['type'] == 'urn:ucm:problem:connection-test-failed'


def test_an_unresolvable_host_stays_an_unreachable_verdict(app, auth_client, monkeypatch):
    import utils.ssrf_protection as ssrf

    def nxdomain(host, *a, **kw):
        raise socket.gaierror(socket.EAI_NONAME, 'Name or service not known')
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', nxdomain)
    body = _refused(_test_connection(app, auth_client, 'https://acme.nowhere.example/dir'), 'unreachable')
    assert body['type'] == 'urn:ucm:problem:connection-test-failed'


def test_an_unresolvable_host_is_named_when_a_setting_is_saved(app, auth_client, monkeypatch):
    import utils.ssrf_protection as ssrf

    def nxdomain(host, *a, **kw):
        raise socket.gaierror(socket.EAI_NONAME, 'Name or service not known')
    monkeypatch.setattr(ssrf.socket, 'getaddrinfo', nxdomain)
    _refused(_directory_setting(app, auth_client, 'https://acme.nowhere.example/dir'), 'unresolvable')


def test_the_setting_stays_off_by_default(app, auth_client):
    from models import db, SystemConfig
    with app.app_context():
        SystemConfig.query.filter_by(key=SETTING).delete()
        db.session.commit()
    assert auth_client.get('/api/v2/acme/client/settings').get_json()['data']['allow_loopback_upstream'] is False
    _refused(_create(app, auth_client, 'https://127.0.0.1:14000/dir'), 'loopback_blocked')

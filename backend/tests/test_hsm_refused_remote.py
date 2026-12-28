"""What a remote key service answers to a dead credential suspends its provider as a refused PIN does; an
outage or a missing right does not."""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from services.hsm import module_lane
from services.hsm.base_provider import (
    HsmConnectionError, HsmCredentialsRefused, HsmError, HsmTimeout)
from services.hsm.openbao_provider import OpenBaoProvider


@pytest.fixture
def bao():
    """An OpenBao whose answers the test sets: path suffix -> (status, body); each request is recorded."""
    answers, asked, hold = {}, [], threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            path = self.path.removeprefix('/v1/')
            asked.append(path)
            length = int(self.headers.get('Content-Length') or 0)
            self.rfile.read(length)
            status, body = answers.get(path, (200, {'data': {}}))
            if status == 'hang':
                hold.wait(10)
                status = 200
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        do_GET = do_POST = do_LIST = do_DELETE = _answer

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    module_lane.forget()
    yield SimpleNamespace(url=f'http://127.0.0.1:{server.server_port}', answers=answers, asked=asked)
    hold.set()
    server.shutdown()
    server.server_close()
    module_lane.forget()


def _sign(bao, **config):
    with OpenBaoProvider({'url': bao.url, 'token': 't0ken', **config}) as hsm:
        return hsm.sign('k', b'data', 'EC-P256', hash_algorithm='sha256')


DENIED = {'errors': ['permission denied']}


@pytest.mark.parametrize('sign, own, raised', [
    (401, 200, HsmCredentialsRefused),
    (403, 403, HsmCredentialsRefused),   # the token is dead or revoked
    (403, 200, HsmError),                # it lives, and may not use this key
    (503, 200, HsmConnectionError),      # sealed
])
def test_openbao(bao, sign, own, raised):
    bao.answers.update({'transit/sign/k/sha2-256': (sign, DENIED), 'transit/keys/k': (200, {'data': {'type': 'ecdsa-p256'}}),
                        'transit/sign/k': (sign, DENIED), 'auth/token/lookup-self': (own, DENIED)})
    with pytest.raises(raised) as refused:
        _sign(bao)
    if raised is not HsmCredentialsRefused:
        assert not isinstance(refused.value, HsmCredentialsRefused)
    assert 't0ken' not in str(refused.value)


def test_openbao_that_hangs(bao):
    bao.answers['sys/health'] = ('hang', {})
    with pytest.raises(HsmTimeout):
        _sign(bao, call_timeout=1)


def test_a_dead_token_is_used_once(bao, auth_client, drop_new_config_rows):
    """Through the API: the provider is suspended, and no page nor task asks the server again."""
    bao.answers.update({'sys/mounts': (200, {'data': {'transit/': {}}}), 'transit/keys': (200, {'data': {'keys': []}})})
    r = auth_client.post('/api/v2/hsm/providers', json={
        'name': f'bao-{uuid.uuid4().hex[:8]}', 'type': 'openbao',
        'config': {'url': bao.url, 'token': 't0ken', 'mount_path': 'transit'}})
    assert r.status_code == 201, r.data
    path = f"/api/v2/hsm/providers/{r.get_json()['data']['id']}"
    assert auth_client.post(f'{path}/test').status_code == 200
    for denied in ('sys/mounts', 'transit/keys', 'auth/token/lookup-self'):
        bao.answers[denied] = (403, DENIED)
    r = auth_client.post(f'{path}/sync')
    assert r.status_code == 503 and r.get_json()['details']['cause'] == 'credentials_refused', r.data
    assert auth_client.get(path).get_json()['data']['suspended'] is True
    asked = len(bao.asked)
    assert auth_client.post(f'{path}/sync').status_code == 503
    assert auth_client.post(f'{path}/test').get_json()['details']['reason'] == 'suspended'
    assert len(bao.asked) == asked
    # The same token, after its policy was put right
    for denied in ('sys/mounts', 'transit/keys', 'auth/token/lookup-self'):
        bao.answers.pop(denied)
    bao.answers.update({'sys/mounts': (200, {'data': {'transit/': {}}})})
    assert auth_client.post(f'{path}/retry').status_code == 200
    assert auth_client.get(path).get_json()['data']['suspended'] is False


def _azure(monkeypatch, error, **config):
    from services.hsm import azure_provider
    if not azure_provider.AZURE_AVAILABLE:
        pytest.skip('azure libraries not installed')

    class _Client:
        def __init__(self, **kwargs):
            pass

        def list_properties_of_keys(self, **kwargs):
            raise error
    monkeypatch.setattr(azure_provider, 'KeyClient', _Client)
    for name in ('DefaultAzureCredential', 'ClientSecretCredential'):
        monkeypatch.setattr(azure_provider, name, lambda **kwargs: None)
    return azure_provider.AzureKeyVaultProvider({'vault_url': 'https://v.example.test/', **config})


TYPED = {'tenant_id': 't', 'client_id': 'c', 'client_secret': 's3cret'}


@pytest.mark.parametrize('kind, status, config, refused', [
    ('ClientAuthenticationError', None, TYPED, True),   # Entra ID and a wrong secret
    ('HttpResponseError', 403, TYPED, True),
    ('HttpResponseError', 403, {}, True),
    ('ClientAuthenticationError', None, {}, False),     # no managed identity answers
    ('HttpResponseError', 500, TYPED, False),
    ('ServiceRequestError', None, TYPED, False),
])
def test_azure(monkeypatch, kind, status, config, refused):
    exceptions = pytest.importorskip('azure.core.exceptions')
    error = getattr(exceptions, kind)('no s3cret here')
    if status:
        error.status_code = status
    with pytest.raises(HsmConnectionError) as raised:
        _azure(monkeypatch, error, **config).connect()
    assert isinstance(raised.value, HsmCredentialsRefused) is refused


@pytest.mark.parametrize('kind, refused', [
    ('Unauthenticated', True), ('PermissionDenied', True), ('RefreshError', True),
    ('ServiceUnavailable', False), ('NotFound', False)])
def test_gcp(monkeypatch, kind, refused):
    from services.hsm import gcp_provider
    if not gcp_provider.GCP_AVAILABLE:
        pytest.skip('google libraries not installed')
    error = (gcp_provider.RefreshError if kind == 'RefreshError'
             else getattr(gcp_provider.gcp_exceptions, kind))('refused')

    def get_key_ring(**kwargs):
        raise error
    monkeypatch.setattr(gcp_provider.kms_v1, 'KeyManagementServiceClient', lambda **kwargs: SimpleNamespace(
        key_ring_path=lambda *parts: '/'.join(parts), get_key_ring=get_key_ring))
    with pytest.raises(HsmConnectionError) as raised:
        gcp_provider.GcpKmsProvider({'project_id': 'p', 'key_ring': 'r'}).connect()
    assert isinstance(raised.value, HsmCredentialsRefused) is refused

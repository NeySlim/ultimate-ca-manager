"""What the real Azure and Google client libraries raise, against a local server: only an answer that refuses
the credentials suspends the provider. An outage, a missing right or an unclear answer does not."""
import datetime
import functools
import ipaddress
import json
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from services.hsm.base_provider import HsmConnectionError, HsmCredentialsRefused, HsmError

SECRET = 's3cret-value'


@pytest.fixture(autouse=True)
def _nothing_leaves(monkeypatch):
    """No connection but to this machine, whatever a library asks for."""
    real = socket.socket.connect

    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ('127.0.0.1', '::1'):
            raise OSError(f'refused by the test: {address[0]}')
        return real(self, address)
    monkeypatch.setattr(socket.socket, 'connect', connect)
    # google-auth looks a regional boundary up in a thread of its own, on Google's public API
    from google.auth import _regional_access_boundary_utils as boundary
    monkeypatch.setattr(boundary._RegionalAccessBoundaryRefreshManager, 'start_refresh', lambda *args: None)
    for name in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy', 'ALL_PROXY', 'all_proxy'):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope='module')
def tls(tmp_path_factory):
    """(certificate path, key path) of localhost."""
    root = tmp_path_factory.mktemp('tls')
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([
                x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), critical=False)
            .sign(key, hashes.SHA256()))
    paths = root / 'cert.pem', root / 'key.pem'
    paths[0].write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    paths[1].write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return paths


# ---------------------------------------------------------------- Azure Key Vault and Entra ID

@pytest.fixture
def azure(tls, monkeypatch):
    """Entra ID and a vault on one port: ``entra`` and ``vault`` are what the next request gets, None the
    usual answer; ``down()`` closes the port."""
    provider = pytest.importorskip('services.hsm.azure_provider')
    if not provider.AZURE_AVAILABLE:
        pytest.skip('azure libraries not installed')
    state = SimpleNamespace(entra=None, vault=None, asked=[])

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def _send(self, status, body, **headers):
            raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            headers.setdefault('Content_Type', 'text/html' if isinstance(body, str) else 'application/json')
            for name, value in headers.items():
                self.send_header(name.replace('_', '-'), value)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _answer(self):
            self.rfile.read(int(self.headers.get('Content-Length') or 0))
            state.asked.append(self.path)
            if 'openid-configuration' in self.path:
                self._send(200, {'authorization_endpoint': f'{url}/t/oauth2/v2.0/authorize',
                                 'token_endpoint': f'{url}/t/oauth2/v2.0/token', 'issuer': f'{url}/t/v2.0'})
            elif self.path.endswith('/token'):
                self._send(*(state.entra or (200, {'access_token': 'a.b.c', 'expires_in': 3600,
                                                   'token_type': 'Bearer'})))
            elif not self.headers.get('Authorization'):
                self._send(401, {}, WWW_Authenticate=f'Bearer authorization="{url}/t", resource="{url}"')
            else:
                self._send(*(state.vault or (200, {'value': [], 'nextLink': None})))
        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*tls)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    url = f'https://localhost:{server.server_port}'
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def down():
        server.shutdown()
        server.server_close()
    state.down = down
    # The libraries as they are, told where this Entra ID is, and not to insist
    quick = {'connection_verify': str(tls[0]), 'retry_total': 0}
    monkeypatch.setattr(provider, 'ClientSecretCredential', functools.partial(
        provider.ClientSecretCredential, authority=url, disable_instance_discovery=True, **quick))
    monkeypatch.setattr(provider, 'KeyClient', functools.partial(
        provider.KeyClient, verify_challenge_resource=False, **quick))
    state.new = lambda: provider.AzureKeyVaultProvider({
        'vault_url': url, 'tenant_id': 't', 'client_id': 'c', 'client_secret': SECRET})
    yield state
    if state.down is down:
        down()


def _entra(code, text='refused', error='invalid_client', status=401):
    return status, {'error': error, 'error_description': f'{code}: {text} Trace ID: 1', 'error_codes': [1]}


def _vault(status, code, inner=None):
    return status, {'error': {'code': code, 'message': 'AKV: no', 'innererror': {'code': inner}}}


@pytest.mark.parametrize('known', [False, True], ids=['first call', 'challenge known'])
@pytest.mark.parametrize('entra, vault, refused', [
    (_entra('AADSTS7000215', 'Invalid client secret provided.'), None, True),
    (_entra('AADSTS7000222', 'The provided client secret keys are expired.'), None, True),
    (_entra('AADSTS700016', 'Application not found.', 'unauthorized_client', 400), None, True),
    ((400, {'error': 'invalid_client'}), None, True),
    (_entra('AADSTS90033', 'A transient error has occurred.', 'temporarily_unavailable', 503), None, False),
    (_entra('AADSTS50196', 'The server terminated an operation.', 'invalid_grant', 400), None, False),
    ((500, {}), None, False),
    ((503, '<html>Service unavailable</html>'), None, False),
    ((407, '<html>Proxy login: AADSTS7000215</html>'), None, False),
    ((200, '<html>Sign in to the network</html>'), None, False),
    (None, _vault(401, 'Unauthorized'), True),
    (None, (401, '<html>Sign in</html>'), False),
    (None, _vault(403, 'Forbidden', 'ForbiddenByFirewall'), False),
    (None, _vault(403, 'Forbidden', 'ForbiddenByRbac'), False),
    (None, (502, '<html>Bad gateway</html>'), False),
])
def test_azure(azure, known, entra, vault, refused):
    if known:
        azure.new().connect()
    azure.entra, azure.vault = entra, vault
    with pytest.raises(HsmConnectionError) as raised:
        azure.new().connect()
    assert isinstance(raised.value, HsmCredentialsRefused) is refused, repr(raised.value.__cause__ or raised.value)
    assert SECRET not in str(raised.value)
    azure.entra = azure.vault = None
    assert azure.new().connect() is True


@pytest.mark.parametrize('known', [False, True], ids=['first call', 'challenge known'])
def test_azure_cut_off(azure, known):
    """Once the challenge of the vault is known, the token is the first thing asked for: azure-identity
    then raises an authentication error for the outage."""
    if known:
        azure.new().connect()
    azure.down()
    azure.down = None
    with pytest.raises(HsmConnectionError) as raised:
        azure.new().connect()
    assert not isinstance(raised.value, HsmCredentialsRefused)


@pytest.mark.parametrize('message, inner, cause', [
    ('Operation get is not allowed on a disabled key.', 'KeyDisabled', 'key_disabled'),
    ('The user does not have keys get permission.', 'AccessDenied', 'operation_failed'),
    ('Caller is not authorized.', 'ForbiddenByRbac', 'operation_failed')])
def test_azure_a_disabled_key_is_said_to_be(azure, message, inner, cause):
    hsm = azure.new()
    hsm.connect()
    azure.vault = 403, {'error': {'code': 'Forbidden', 'message': message, 'innererror': {'code': inner}}}
    with pytest.raises(HsmError) as raised:
        hsm.get_public_key(f'{hsm.vault_url}/keys/k/1')
    assert raised.value.cause == cause


# ---------------------------------------------------------------- Google Cloud KMS

@pytest.fixture
def google(tls, monkeypatch):
    """A KMS over gRPC whose ``status`` answers the read of the key ring, None being the usual answer."""
    provider = pytest.importorskip('services.hsm.gcp_provider')
    if not provider.GCP_AVAILABLE:
        pytest.skip('google libraries not installed')
    import grpc
    from concurrent import futures
    from google.cloud.kms_v1.services.key_management_service.transports import KeyManagementServiceGrpcTransport
    from google.cloud.kms_v1.types import KeyRing
    state = SimpleNamespace(status=None, seen=[])

    def get_key_ring(request, context):
        state.seen.append(dict(context.invocation_metadata()).get('authorization', ''))
        if state.status:
            context.abort(getattr(grpc.StatusCode, state.status), 'no')
        return KeyRing(name='r')
    server = grpc.server(futures.ThreadPoolExecutor(4))
    server.add_generic_rpc_handlers([grpc.method_handlers_generic_handler(
        'google.cloud.kms.v1.KeyManagementService', {'GetKeyRing': grpc.unary_unary_rpc_method_handler(
            get_key_ring, request_deserializer=lambda raw: raw, response_serializer=KeyRing.serialize)})])
    cert, key = (path.read_bytes() for path in tls)
    port = server.add_secure_port('127.0.0.1:0', grpc.ssl_server_credentials([(key, cert)]))
    server.start()
    real = provider.kms_v1.KeyManagementServiceClient

    def client(credentials):
        built = real(transport=KeyManagementServiceGrpcTransport(
            host=f'localhost:{port}', credentials=credentials, always_use_jwt_access=True,
            ssl_channel_credentials=grpc.ssl_channel_credentials(cert)))
        # As the service, but not a minute of retries
        built.get_key_ring = functools.partial(built.get_key_ring, retry=None, timeout=5)
        return built
    monkeypatch.setattr(provider.kms_v1, 'KeyManagementServiceClient', client)
    account = rsa.generate_private_key(65537, 2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    state.new = lambda: provider.GcpKmsProvider({
        'project_id': 'p', 'key_ring': 'r', 'service_account_json': json.dumps({
            'type': 'service_account', 'client_email': 'ucm@p.example.test', 'private_key_id': '1',
            'private_key': account, 'token_uri': 'https://localhost:1/token'})})
    state.stop = lambda: server.stop(0).wait()
    yield state
    state.stop()


@pytest.mark.parametrize('status, refused', [
    ('UNAUTHENTICATED', True), ('PERMISSION_DENIED', False), ('UNAVAILABLE', False), ('NOT_FOUND', False),
    ('RESOURCE_EXHAUSTED', False), ('DEADLINE_EXCEEDED', False), ('INTERNAL', False)])
def test_google(google, status, refused):
    google.status = status
    with pytest.raises(HsmConnectionError) as raised:
        google.new().connect()
    assert isinstance(raised.value, HsmCredentialsRefused) is refused, repr(raised.value.__cause__ or raised.value)
    google.status = None
    assert google.new().connect() is True
    assert len(google.seen) == 2 and all(token.startswith('Bearer ') for token in google.seen)


def test_google_cut_off(google):
    google.new().connect()
    google.stop()
    with pytest.raises(HsmConnectionError) as raised:
        google.new().connect()
    assert not isinstance(raised.value, HsmCredentialsRefused)


@pytest.mark.parametrize('answer, refused', [
    ((400, {'error': 'invalid_grant', 'error_description': 'Invalid JWT Signature.'}), True),
    ((401, {'error': 'invalid_client', 'error_description': 'The OAuth client was not found.'}), True),
    ((403, '<html>proxy</html>'), False),
    ((400, {'error': 'invalid_request'}), False),
])
def test_google_token_service(answer, refused):
    """google-auth itself, asking a token service for the account."""
    provider = pytest.importorskip('services.hsm.gcp_provider')
    if not provider.GCP_AVAILABLE:
        pytest.skip('google libraries not installed')
    from google.oauth2 import _client
    status, body = answer
    raw = (body if isinstance(body, str) else json.dumps(body)).encode()
    with pytest.raises(provider.RefreshError) as raised:
        _client.jwt_grant(lambda **kwargs: SimpleNamespace(status=status, data=raw, headers={}),
                          'https://localhost:1/token', b'assertion')
    assert provider._grant_refused(raised.value) is refused

"""Google Cloud KMS as its v1 API describes it, on a local gRPC port, asked by the real client library.

What an easier fake would hide: only an ENCRYPT_DECRYPT key has a ``primary``; a signature names a version;
the version of a key pair starts in PENDING_GENERATION; the public key of a version that is not ENABLED is not
given; a post-quantum one is given in the NIST_PQC form only; the lists come in pages.
"""
import functools
import hashlib
import re
import time
from concurrent import futures

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa, utils

kms_v1 = pytest.importorskip('google.cloud.kms_v1')
grpc = pytest.importorskip('grpc')

from google.cloud.kms_v1 import types  # noqa: E402
from google.cloud.kms_v1.services.key_management_service.transports import (  # noqa: E402
    KeyManagementServiceGrpcTransport)

Version = types.CryptoKeyVersion
Algorithm = Version.CryptoKeyVersionAlgorithm
State = Version.CryptoKeyVersionState
Purpose = types.CryptoKey.CryptoKeyPurpose

RING = 'projects/p/locations/global/keyRings/r'
CONFIG = {'project_id': 'p', 'location': 'global', 'key_ring': 'r'}
SECRET = (Purpose.ENCRYPT_DECRYPT, Purpose.RAW_ENCRYPT_DECRYPT, Purpose.MAC)
PAGE = 2  # what the service puts in a page when none is asked: a caller reads them all

_KEY = re.compile(r'projects/[^/]+/locations/[^/]+/keyRings/[^/]+/cryptoKeys/[^/]+')
_VERSION = re.compile(_KEY.pattern + r'/cryptoKeyVersions/\d+')
_DIGESTS = {'sha256': hashes.SHA256(), 'sha384': hashes.SHA384(), 'sha512': hashes.SHA512()}


def crc32c(data):
    """Bit by bit, not the way of the code under test."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


@functools.lru_cache(maxsize=None)
def _rsa(bits, _serial):
    return rsa.generate_private_key(65537, bits)


def _material(algorithm, serial):
    name = algorithm.name
    if name.startswith('RSA_'):
        return _rsa(int(re.search(r'_(2048|3072|4096)', name).group(1)), serial)
    if name.startswith('EC_SIGN_P'):
        return ec.generate_private_key(ec.SECP384R1() if 'P384' in name else ec.SECP256R1())
    if name == 'EC_SIGN_ED25519':
        return ed25519.Ed25519PrivateKey.generate()
    if name.startswith('PQ_SIGN_ML_DSA'):
        from cryptography.hazmat.primitives.asymmetric import mldsa
        return getattr(mldsa, f"MLDSA{name.split('_')[4]}PrivateKey").generate()
    return None


class Refused(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


class KmsService:
    """One key ring. ``calls``: (method, name) of each request. ``denied``: methods, or (method, name), the account
    has no right to. ``pending``: how many readings a new version stays in PENDING_GENERATION. ``corrupt``: how many
    answers to spoil next, and ``spoil`` the way. ``during``: {method: what to call, once, before it is answered}.
    ``fails``: {method: the status it answers, or a list of those of its next answers}. ``slow``: {method: seconds before it answers}."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.keys, self.versions, self.material = {}, {}, {}
        self.calls, self.denied, self.waiting = [], set(), {}
        self.pending, self.corrupt, self.spoil, self._serial = 1, 0, None, 0
        self.during, self.fails, self.failures, self.slow = {}, {}, [], {}

    # -- what an operator does at Google

    def key(self, name, algorithm=Algorithm.EC_SIGN_P256_SHA256, purpose=Purpose.ASYMMETRIC_SIGN, versions=1,
            level=types.ProtectionLevel.HSM):
        """A key with *versions* ready versions: its name."""
        full = f'{RING}/cryptoKeys/{name}'
        self.keys[full] = types.CryptoKey(name=full, purpose=purpose, version_template=types.CryptoKeyVersionTemplate(
            algorithm=algorithm, protection_level=level))
        self.versions[full] = {}
        for _ in range(versions):
            self.rotate(full)
        return full

    def rotate(self, key, algorithm=None, state=State.ENABLED, material=None):
        """A new version of *key*: its name."""
        self._serial += 1
        template = self.keys[key].version_template
        name = f'{key}/cryptoKeyVersions/{len(self.versions[key]) + 1}'
        algorithm = algorithm or template.algorithm
        self.versions[key][name] = Version(name=name, state=state, algorithm=algorithm,
                                           protection_level=template.protection_level)
        self.material[name] = material or _material(algorithm, self._serial)
        if self.keys[key].purpose == Purpose.ENCRYPT_DECRYPT:
            self.keys[key].primary = self.versions[key][name]
        return name

    def set(self, version, state):
        self.versions[version.split('/cryptoKeyVersions/')[0]][version].state = state

    def state(self, version):
        return self.versions[version.split('/cryptoKeyVersions/')[0]][version].state

    def asked(self, method):
        return [name for called, name in self.calls if called == method]

    # -- the API

    def _key(self, name):
        if not _KEY.fullmatch(name):
            raise Refused('INVALID_ARGUMENT', f'Resource name [{name}] is not a CryptoKey')
        if name not in self.keys:
            raise Refused('NOT_FOUND', f'CryptoKey {name} not found.')
        return self.keys[name]

    def _version(self, name, ready=False):
        if not _VERSION.fullmatch(name):
            raise Refused('INVALID_ARGUMENT', f'Resource name [{name}] is not a CryptoKeyVersion')
        version = self.versions.get(name.split('/cryptoKeyVersions/')[0], {}).get(name)
        if version is None:
            raise Refused('NOT_FOUND', f'CryptoKeyVersion {name} not found.')
        if ready and version.state != State.ENABLED:
            raise Refused('FAILED_PRECONDITION', f'{name} is not enabled, current state is: {version.state.name}.')
        return version

    def _read(self, version):
        """A version as this reading shows it: one more, and a pending one may be ready."""
        shown = Version(version)
        if version.state == State.PENDING_GENERATION and self.waiting.get(version.name) is not None:
            self.waiting[version.name] -= 1
            if self.waiting[version.name] <= 0:
                version.state = State.ENABLED
        return shown

    def _page(self, request, items, answer, field):
        start = int(request.page_token or 0)
        end = start + (request.page_size or PAGE)
        return answer(**{field: items[start:end]}, next_page_token=str(end) if end < len(items) else '',
                      total_size=len(items))

    def GetKeyRing(self, request):
        if request.name != RING:
            raise Refused('NOT_FOUND', f'KeyRing {request.name} not found.')
        return types.KeyRing(name=RING)

    def ListCryptoKeys(self, request):
        return self._page(request, list(self.keys.values()), types.ListCryptoKeysResponse, 'crypto_keys')

    def GetCryptoKey(self, request):
        return self._key(request.name)

    def ListCryptoKeyVersions(self, request):
        self._key(request.parent)
        shown = [self._read(v) for v in self.versions[request.parent].values()]
        return self._page(request, shown, types.ListCryptoKeyVersionsResponse, 'crypto_key_versions')

    def GetCryptoKeyVersion(self, request):
        return self._read(self._version(request.name))

    def CreateCryptoKey(self, request):
        name = f'{request.parent}/cryptoKeys/{request.crypto_key_id}'
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,63}', request.crypto_key_id):
            raise Refused('INVALID_ARGUMENT', 'crypto_key_id must match [a-zA-Z0-9_-]{1,63}')
        if name in self.keys:
            raise Refused('ALREADY_EXISTS', f'CryptoKey {name} already exists.')
        made, algorithm = request.crypto_key, request.crypto_key.version_template.algorithm
        if made.purpose == Purpose.ASYMMETRIC_SIGN and '_SIGN_' not in algorithm.name:
            raise Refused('INVALID_ARGUMENT', f'{algorithm.name} is not usable with ASYMMETRIC_SIGN')
        self.key(request.crypto_key_id, algorithm, made.purpose, versions=0,
                 level=made.version_template.protection_level)
        version = self.rotate(name, state=State.PENDING_GENERATION)
        self.waiting[version] = self.pending
        return self.keys[name]

    def DestroyCryptoKeyVersion(self, request):
        version = self._version(request.name)
        if version.state not in (State.ENABLED, State.DISABLED):
            raise Refused('FAILED_PRECONDITION', f'{request.name} cannot be destroyed: {version.state.name}.')
        version.state = State.DESTROY_SCHEDULED
        return version

    def GetPublicKey(self, request):
        version = self._version(request.name)
        if self.keys[request.name.split('/cryptoKeyVersions/')[0]].purpose in SECRET:
            raise Refused('FAILED_PRECONDITION', f'{request.name} has incorrect key purpose.')
        self._version(request.name, ready=True)
        public, form = self.material[request.name].public_key(), types.PublicKey.PublicKeyFormat
        answer = types.PublicKey(name=self._name(request.name), algorithm=version.algorithm,
                                 protection_level=version.protection_level)
        if version.algorithm.name.startswith('PQ_'):
            if request.public_key_format != form.NIST_PQC:
                raise Refused('INVALID_ARGUMENT', 'A post-quantum public key is given in the NIST_PQC format only.')
            raw = public.public_bytes_raw()
            answer.public_key = types.ChecksummedData(data=raw, crc32c_checksum=crc32c(self._sent(raw)))
        else:
            pem = public.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
            answer.pem, answer.pem_crc32c = pem.decode(), crc32c(self._sent(pem))
        return answer

    def AsymmetricSign(self, request):
        name, key = self._version(request.name, ready=True).algorithm.name, self.material[request.name]
        on_data = name.startswith('PQ_') or name == 'EC_SIGN_ED25519' or 'RAW' in name
        digest = type(request.digest).pb(request.digest).WhichOneof('digest') if request.digest else None
        if on_data and (digest or not request.data) or not on_data and not digest:
            raise Refused('INVALID_ARGUMENT', 'data or digest: not what this algorithm signs')
        signed = request.data if on_data else getattr(request.digest, digest)
        given = request.data_crc32c if on_data else request.digest_crc32c
        if given is not None and given != crc32c(signed):
            raise Refused('INVALID_ARGUMENT', 'The checksum in field digest_crc32c did not match the data')
        if digest:
            if digest.upper() not in name or len(signed) != _DIGESTS[digest].digest_size:
                raise Refused('INVALID_ARGUMENT', f'{digest} is not the digest of {name}')
            algorithm = utils.Prehashed(_DIGESTS[digest])
        if name.startswith('RSA_SIGN_PSS_'):
            signature = key.sign(signed, padding.PSS(padding.MGF1(_DIGESTS[digest]), _DIGESTS[digest].digest_size),
                                 algorithm)
        elif name.startswith('RSA_SIGN_PKCS1_'):
            signature = key.sign(signed, padding.PKCS1v15(), algorithm)
        elif on_data:
            signature = key.sign(signed)
        else:
            signature = key.sign(signed, ec.ECDSA(algorithm))
        verified = given is not None and self.spoil != 'request'
        answer = types.AsymmetricSignResponse(
            name=self._name(request.name), signature=signature, signature_crc32c=crc32c(self._sent(signature)),
            verified_digest_crc32c=verified and not on_data, verified_data_crc32c=verified and on_data)
        self._spoilt()
        return answer

    # -- an answer damaged on its way, *corrupt* times

    def _sent(self, data):
        return data + b'?' if self.corrupt and self.spoil == 'answer' else data

    def _name(self, name):
        return re.sub(r'\d+$', '99', name) if self.corrupt and self.spoil == 'name' else name

    def _spoilt(self):
        if self.corrupt:
            self.corrupt -= 1
            if not self.corrupt:
                self.spoil = None


_CALLS = {'GetKeyRing': types.GetKeyRingRequest, 'ListCryptoKeys': types.ListCryptoKeysRequest,
          'GetCryptoKey': types.GetCryptoKeyRequest, 'ListCryptoKeyVersions': types.ListCryptoKeyVersionsRequest,
          'GetCryptoKeyVersion': types.GetCryptoKeyVersionRequest, 'CreateCryptoKey': types.CreateCryptoKeyRequest,
          'DestroyCryptoKeyVersion': types.DestroyCryptoKeyVersionRequest, 'GetPublicKey': types.GetPublicKeyRequest,
          'AsymmetricSign': types.AsymmetricSignRequest}


def _handler(service, method, request_type):
    def answer(raw, context):
        request = request_type.deserialize(raw)
        name = getattr(request, 'name', '') or getattr(request, 'parent', '')
        service.calls.append((method, name))
        meanwhile = service.during.pop(method, None)
        if meanwhile is not None:
            try:
                meanwhile()
            except BaseException as e:  # noqa: BLE001 - the test looks at it, this thread cannot fail it
                service.failures.append(e)
        asked_of = service.keys
        time.sleep(service.slow.get(method, 0))
        try:
            if service.keys is not asked_of:
                raise Refused('UNAVAILABLE', 'asked by a test that is over')
            if service.fails.get(method):
                raise Refused(service.fails[method].pop(0) if isinstance(service.fails[method], list)
                              else service.fails[method], 'as the test asks')
            if method in service.denied or (method, name) in service.denied:
                raise Refused('PERMISSION_DENIED', f"Permission denied on resource '{name}' (or it may not exist).")
            message = getattr(service, method)(request)
            return type(message).serialize(message)
        except Refused as refusal:
            context.abort(getattr(grpc.StatusCode, refusal.code), refusal.text)
    return grpc.unary_unary_rpc_method_handler(answer)


@pytest.fixture(scope='module')
def kms_server():
    service = KmsService()
    server = grpc.server(futures.ThreadPoolExecutor(16))
    server.add_generic_rpc_handlers([grpc.method_handlers_generic_handler(
        'google.cloud.kms.v1.KeyManagementService',
        {method: _handler(service, method, request) for method, request in _CALLS.items()})])
    service.port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    yield service
    server.stop(0).wait()


@pytest.fixture
def kms(kms_server, monkeypatch):
    """The service, empty; every client UCM builds asks it."""
    from services.hsm import gcp_provider
    real = kms_v1.KeyManagementServiceClient
    channel = grpc.insecure_channel(f'127.0.0.1:{kms_server.port}')
    monkeypatch.setattr(gcp_provider.kms_v1, 'KeyManagementServiceClient',
                        lambda **_kw: real(transport=KeyManagementServiceGrpcTransport(channel=channel)))
    kms_server.reset()
    yield kms_server
    assert kms_server.failures == []
    channel.close()


@pytest.fixture
def google(kms):
    """An open provider on the service."""
    from services.hsm.gcp_provider import GcpKmsProvider
    with GcpKmsProvider(CONFIG) as provider:
        kms.calls.clear()
        yield provider


def sha(name, data):
    return hashlib.new(name, data).digest()

"""A module deletes by name, and a name stands for more than one key: every version of it (Azure Key Vault, Google
Cloud KMS, OpenBao), every object of a CKA_ID (PKCS#11). None goes with the key of a CA among them, through the
provider of that CA or another on the same module. On SQLite and on PostgreSQL."""
import json
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import HsmProvider, db
from services.hsm import HsmService, module_lane
from services.hsm.azure_provider import AzureKeyVaultProvider
from services.hsm.base_provider import (
    HsmKeyDisabled, HsmKeyNotFoundError, HsmNoPublicKey, HsmOperationError, HsmSecretKey)
from services.hsm.gcp_provider import GcpKmsProvider
from services.hsm.openbao_provider import OpenBaoProvider
from services.hsm.pkcs11_provider import AwsCloudHsmProvider, Pkcs11Provider
from tests.hsm_shared_token import Token, pending, root, rows, ssh  # noqa: F401 - fixture

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

VAULT = {'vault_url': 'https://one.vault.azure.net'}
KMS = {'project_id': 'p', 'location': 'global', 'key_ring': 'r'}
BAO = {'url': 'https://bao.example.test:8200', 'token': 't'}
CARD = {'module_path': '/usr/lib/one.so', 'token_label': 'card', 'user_pin': '1234'}


def azure(version, name='ca', vault='one'):
    return f'https://{vault}.vault.azure.net/keys/{name}/{version}'


def kms(name='ca', project='p'):
    return f'projects/{project}/locations/global/keyRings/r/cryptoKeys/{name}'


class Service(Token):
    """Versions under a name, read and deleted by that name: the last one is what it reads."""

    @staticmethod
    def name(identifier):
        return identifier.rsplit('/', 1)[0] if '/keys/' in identifier else identifier

    def get_public_key(self, key_identifier):
        named = [k for k in self.keys if self.name(k) == self.name(key_identifier)]
        return super().get_public_key(named[-1] if named else key_identifier)

    def delete_key(self, key_identifier):
        for identifier in [k for k in self.keys if self.name(k) == self.name(key_identifier)]:
            super().delete_key(identifier)
        return True


REAL = {'azure-keyvault': AzureKeyVaultProvider, 'google-kms': GcpKmsProvider, 'openbao': OpenBaoProvider,
        'pkcs11': Pkcs11Provider}


@pytest.fixture
def services(rows, monkeypatch):  # noqa: F811
    """The four types on one fake service; what a deletion takes is what the real type says."""
    for kind, real in REAL.items():
        monkeypatch.setitem(HsmService._provider_registry, kind, type(
            real.__name__, (Service,), {'erases_too': real.__dict__['erases_too']}))
    module_lane.forget()
    return rows


def _ca_then_rotated(app, services, kind, config, identifier, make=root):
    """(its row, its name, its identifier) for a CA whose name has another key by now."""
    provider_id = services.provider(kind, config)
    Token.keys[identifier] = ec.generate_private_key(ec.SECP256R1())
    key_id, _ = services.row(identifier, provider_id=provider_id)
    with app.app_context():
        name = make(key_id).descr
    if kind == 'azure-keyvault':
        Token.keys[identifier + 'b'] = ec.generate_private_key(ec.SECP256R1())
    else:
        Token.keys[identifier] = ec.generate_private_key(ec.SECP256R1())
    Token.calls.clear()
    return key_id, name


@pytest.mark.parametrize('make', [root, pending, ssh])
def test_another_version_does_not_take_the_key_of_a_ca_with_it(app, auth_client, services, make):
    """After a rotation the sync keeps the row of the CA, and lists the new version beside it."""
    first, name = _ca_then_rotated(app, services, 'azure-keyvault', VAULT, azure('v1'), make)
    provider_id = services.get(first, 'provider_id')
    second, _ = services.row(azure('v1b'), provider_id=provider_id)
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    said = r.get_json()['message']
    assert r.status_code == 409 and name in said and 'at once' in said and 'delete HSM provider' not in said, r.data
    assert Token.asked('delete') == [] and azure('v1') in Token.keys and services.get(second, 'id')
    with app.app_context():
        from models import AuditLog
        entry = AuditLog.query.filter_by(action='hsm_key_deleted', resource_id=str(second)).order_by(
            AuditLog.id.desc()).first()
        assert entry.success is False and name in entry.details
    # A key of another name in the same vault goes
    Token.keys[azure('v1', 'free')] = ec.generate_private_key(ec.SECP256R1())
    free, _ = services.row(azure('v1', 'free'), provider_id=provider_id)
    assert auth_client.delete(f'/api/v2/hsm/keys/{free}').status_code == 204
    assert azure('v1', 'free') not in Token.keys and azure('v1') in Token.keys


SAME = {'azure-keyvault': (VAULT, azure('v1'), azure('v1b')), 'google-kms': (KMS, kms(), kms()),
        'openbao': (BAO, 'ca', 'ca'), 'pkcs11': (CARD, 'a1b2', 'a1b2')}


@pytest.mark.parametrize('kind', sorted(SAME))
def test_nor_through_a_second_provider(app, auth_client, services, kind):
    config, identifier, now = SAME[kind]
    _first, name = _ca_then_rotated(app, services, kind, config, identifier)
    twin = services.provider(kind, config)
    second, _ = services.row(now, provider_id=twin)
    with app.app_context():
        twin_name = db.session.get(HsmProvider, twin).name
    said = auth_client.delete(f'/api/v2/hsm/keys/{second}').get_json()['message']
    assert name in said and 'at once' in said and f"delete HSM provider '{twin_name}'" in said
    assert Token.asked('delete') == [] and services.get(second, 'id')


ELSEWHERE = {'azure-keyvault': ({'vault_url': 'https://two.vault.azure.net'}, azure('v1', vault='two')),
             'google-kms': ({**KMS, 'project_id': 'other'}, kms(project='other')),
             'pkcs11': ({**CARD, 'token_label': 'another card'}, 'a1b2'),
             'openbao': ({**BAO, 'mount_path': 'second'}, 'ca')}


@pytest.mark.parametrize('secret', [False, True], ids=['pair', 'secret key'])
@pytest.mark.parametrize('kind', sorted(ELSEWHERE))
def test_the_same_name_in_another_place_is_another_key(app, auth_client, services, kind, secret):
    config, identifier, _now = SAME[kind]
    _ca_then_rotated(app, services, kind, config, identifier)
    other, there = ELSEWHERE[kind]
    if secret:
        Token.symmetric.add(there)
        Token.keys.pop(there, None)
    else:
        Token.keys.setdefault(there, ec.generate_private_key(ec.SECP256R1()))
    free, _ = services.row(there, provider_id=services.provider(kind, other), **(
        {'pem': None, 'key_type': 'symmetric', 'algorithm': 'AES-256'} if secret else {}))
    r = auth_client.delete(f'/api/v2/hsm/keys/{free}')
    assert r.status_code == 204, r.data
    assert services.get(free, 'id') is None


@pytest.mark.parametrize('kind, config', [('openbao', {**BAO, 'url': 'https://10.0.0.5:8200'}),
                                          ('pkcs11', {**CARD, 'module_path': '/usr/lib/two.so'}),
                                          ('pkcs11', {**CARD, 'slot_index': 0})], ids=['address', 'library', 'slot'])
def test_a_place_ucm_cannot_tell_from_the_other_is_refused(app, auth_client, services, kind, config):
    here, identifier, now = SAME[kind]
    _first, name = _ca_then_rotated(app, services, kind, here, identifier)
    second, _ = services.row(now, provider_id=services.provider(kind, config))
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    said = r.get_json()['message']
    assert r.status_code == 409 and name in said and 'cannot tell whether HSM provider' in said, r.data
    assert "module's own tools" in said and Token.asked('delete') == []


@pytest.mark.parametrize('recorded', [True, False])
@pytest.mark.parametrize('elsewhere', [False, True])
def test_the_new_key_of_a_failed_ca_keeps_to_it(app, services, recorded, elsewhere):
    """Its row stored or not, the key goes, unless its name is that of a CA key."""
    from services.ca.ca_creation import _discarding_new_hsm_key
    _ca_then_rotated(app, services, 'azure-keyvault', VAULT, azure('v1'))
    made = azure('v9', vault='two') if elsewhere else azure('v9')
    Token.keys[made] = ec.generate_private_key(ec.SECP256R1())
    config = ELSEWHERE['azure-keyvault'][0] if elsewhere else VAULT
    provider_id = services.provider('azure-keyvault', config)
    key_id = services.row(made, provider_id=provider_id)[0] if recorded else 10 ** 8
    with app.app_context(), pytest.raises(RuntimeError):
        with _discarding_new_hsm_key(provider_id, SimpleNamespace(
                id=key_id, key_identifier=made, label='new', public_key_pem=None)):
            raise RuntimeError('failed')
    assert (made in Token.keys) is not elsewhere and azure('v1') in Token.keys


def test_nor_does_a_new_key_go_that_is_the_key_of_a_ca_under_another_name(app, services):
    """A module of another type may name it otherwise: its public key tells."""
    from tests.hsm_shared_token import pem_of
    provider_id = services.provider('pkcs11', CARD)
    key_id, identifier = services.row(provider_id=provider_id)
    with app.app_context():
        root(key_id)
    made = azure('v1', 'made')
    Token.keys[made] = Token.keys[identifier]
    with app.app_context():
        HsmService.drop_unrecorded_key(
            db.session.get(HsmProvider, services.provider('azure-keyvault', VAULT)),
            SimpleNamespace(key_identifier=made, label='made', public_key_pem=pem_of(Token.keys[made])))
    assert made in Token.keys and Token.asked('delete') == []


# ---------------------------------------------------------------- what each type says

HERE = {'azure-keyvault': VAULT, 'google-kms': KMS, 'openbao': BAO, 'pkcs11': CARD}
AZ, G, B, P = 'azure-keyvault', 'google-kms', 'openbao', 'pkcs11'


@pytest.mark.parametrize('kind, identifier, other, config, expected', [
    (AZ, azure('v1'), azure('v2'), VAULT, True),
    (AZ, azure('v1'), azure('v2', 'CA'), {'vault_url': 'https://ONE.vault.azure.net/'}, True),
    (AZ, azure('v1'), azure('v1', 'ca2'), VAULT, False),
    (AZ, azure('v1'), azure('v1', vault='two'), {'vault_url': 'https://two.vault.azure.net'}, False),
    (G, kms(), kms() + '/cryptoKeyVersions/2', KMS, True),
    (G, kms(), kms('ca2'), KMS, False),
    (G, kms(), kms(project='other'), KMS, False),
    (G, kms(), kms(project='123456'), KMS, None),
    (B, 'ca', 'ca', {**BAO, 'url': 'https://BAO.example.test:8200/', 'mount_path': '/transit/'}, True),
    (B, 'ca', 'ca', {**BAO, 'namespace': 'root'}, True),
    (B, 'ca', 'ca', {**BAO, 'namespace': 'team'}, False),
    (B, 'ca', 'ca', {**BAO, 'mount_path': 'other'}, False),
    (B, 'ca', 'CA', BAO, False),
    (B, 'ca', 'ca', {**BAO, 'url': 'http://bao.example.test'}, None),
    (P, 'a1b2', 'A1B2', CARD, True),
    (P, 'a1b2', 'a1b2', {'library_path': '/usr/lib/one.so', 'token_label': 'card', 'pin': '1'}, True),
    (P, 'a1b2', 'a1b3', CARD, False),
    (P, 'a1b2', 'a1b2', {**CARD, 'token_label': 'x'}, False),
    (P, 'a1b2', 'a1b2', {**CARD, 'module_path': '/usr/lib/two.so'}, None),
    (P, 'a1b2', 'a1b2', {**CARD, 'token_label': 'x', 'slot_index': 0}, None),
])
def test_what_a_deletion_takes(kind, identifier, other, config, expected):
    here = HsmProvider(type=kind)
    there = HsmProvider(type=kind)
    here.config, there.config = (json.dumps(c) for c in (HERE[kind], config))
    assert REAL[kind].erases_too(identifier, here.target(), other, there.target()) is expected
    assert REAL[kind].erases_too(other, there.target(), identifier, here.target()) is expected


@pytest.mark.parametrize('slots, expected', [((0, 0), True), ((0, 1), False), ((0, '0'), True)])
def test_two_slots_of_one_library(slots, expected):
    one, two = ({**CARD, 'slot_index': slot, 'token_label': str(n)} for n, slot in enumerate(slots))
    assert AwsCloudHsmProvider.erases_too('a1', one, 'a1', two) is expected


def test_the_place_is_told_without_a_secret(app, services):
    provider_id = services.provider('openbao', BAO)
    with app.app_context():
        provider = db.session.get(HsmProvider, provider_id)
        assert provider.target() == {k: v for k, v in {**provider.target(), 'url': BAO['url']}.items() if k != 'token'}


# ---------------------------------------------------------------- "no public key" is an answer, a failure is none

def _azure(answer):
    provider = object.__new__(AzureKeyVaultProvider)

    def get_key(name):
        if isinstance(answer, Exception):
            raise answer
        return answer
    provider._key_client = SimpleNamespace(get_key=get_key)
    return provider


def _kms(answer, public=None):
    provider = object.__new__(GcpKmsProvider)

    def get(result):
        def call(**_kwargs):
            if isinstance(result, Exception):
                raise result
            return result
        return call
    provider._client = SimpleNamespace(get_crypto_key=get(answer), get_public_key=get(public))
    return provider


def _outcome(provider, identifier):
    with pytest.raises(Exception) as raised:
        provider.get_public_key(identifier)
    return type(raised.value)


def _azure_key(kind):
    return SimpleNamespace(key=SimpleNamespace(kty=kind, n=None, e=None, crv=None, x=None, y=None), key_type=kind,
                           name='ca', id=azure('v1'), key_operations=['encrypt', 'decrypt'])


def test_azure_says_which():
    core = pytest.importorskip('azure.core.exceptions')
    for kind in ('oct', 'oct-HSM'):
        assert _outcome(_azure(_azure_key(kind)), azure('v1')) is HsmSecretKey
    assert _outcome(_azure(_azure_key('EC')), azure('v1')) is HsmNoPublicKey
    assert _outcome(_azure(core.HttpResponseError('Forbidden')), azure('v1')) is HsmOperationError
    assert _outcome(_azure(core.ResourceNotFoundError('gone')), azure('v1')) is HsmKeyNotFoundError


def test_google_says_which():
    core = pytest.importorskip('google.api_core.exceptions')
    version = SimpleNamespace(primary=SimpleNamespace(name=kms() + '/cryptoKeyVersions/1', algorithm=None))
    assert _outcome(_kms(SimpleNamespace(primary=None)), kms()) is HsmNoPublicKey
    purposes = pytest.importorskip('google.cloud.kms_v1').CryptoKey.CryptoKeyPurpose
    for purpose in (purposes.ENCRYPT_DECRYPT, purposes.RAW_ENCRYPT_DECRYPT, purposes.MAC):
        for primary in (version.primary, None):
            key = SimpleNamespace(primary=primary, purpose=purpose)
            assert _outcome(_kms(key, core.FailedPrecondition('not asymmetric')), kms()) is HsmSecretKey
    assert _outcome(_kms(core.PermissionDenied('no')), kms()) is HsmOperationError
    assert _outcome(_kms(version, core.PermissionDenied('no')), kms()) is HsmOperationError
    assert _outcome(_kms(core.NotFound('gone')), kms()) is HsmKeyNotFoundError


def test_openbao_says_which(monkeypatch):
    provider = object.__new__(OpenBaoProvider)
    for data, expected in (({'type': 'aes256-gcm96', 'keys': {'1': 1}}, HsmSecretKey),
                           ({'type': 'xchacha20-poly1305', 'keys': {'1': 1}}, HsmSecretKey),
                           ({'type': 'hmac', 'keys': {'1': 1}}, HsmSecretKey),
                           ({'type': 'ecdsa-p256', 'latest_version': 1, 'keys': {'1': {}}}, HsmNoPublicKey),
                           ({}, HsmKeyNotFoundError)):
        monkeypatch.setattr(provider, '_api', lambda *a, data=data, **k: {'data': data} if data else {}, raising=False)
        assert _outcome(provider, 'ca') is expected, data


# ---------------------------------------------------------------- the kind of a listed key

@pytest.mark.parametrize('kind, expected', [('oct', 'symmetric'), ('oct-HSM', 'symmetric'), ('EC', 'asymmetric')])
def test_azure_lists_a_secret_key_as_one(kind, expected):
    pytest.importorskip('azure.keyvault.keys')
    assert _azure(None)._key_to_key_info(_azure_key(kind)).key_type == expected


@pytest.mark.parametrize('purpose, expected', [
    ('ENCRYPT_DECRYPT', 'symmetric'), ('RAW_ENCRYPT_DECRYPT', 'symmetric'), ('MAC', 'symmetric'),
    ('ASYMMETRIC_SIGN', 'asymmetric'), ('ASYMMETRIC_DECRYPT', 'asymmetric')])
def test_google_lists_a_secret_key_as_one(purpose, expected):
    purposes = pytest.importorskip('google.cloud.kms_v1').CryptoKey.CryptoKeyPurpose
    key = SimpleNamespace(name=kms(), primary=None, version_template=None, purpose=getattr(purposes, purpose))
    assert _kms(None)._key_to_key_info(key).key_type == expected


@pytest.mark.parametrize('kind, expected', [('hmac', 'symmetric'), ('xchacha20-poly1305', 'symmetric'),
                                            ('aes256-gcm96', 'symmetric'), ('ecdsa-p256', 'asymmetric')])
def test_openbao_lists_a_secret_key_as_one(monkeypatch, kind, expected):
    provider = object.__new__(OpenBaoProvider)
    monkeypatch.setattr(provider, '_api', lambda method, *a, **k: {
        'data': {'keys': ['k']} if method == 'LIST' else {'type': kind, 'keys': {'1': {}}}}, raising=False)
    (listed,) = provider.list_keys()
    assert listed.key_type == expected

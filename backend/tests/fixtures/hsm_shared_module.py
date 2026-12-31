"""One module of software keys that every HSM provider opens, and the rows a test puts on it."""
import base64
import uuid

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from models import CA, db
from models.hsm import HsmKey, HsmProvider
from services.hsm import HsmService
from services.hsm.azure_provider import AzureKeyVaultProvider
from services.hsm.base_provider import (
    BaseHsmProvider, HsmConnectionError, HsmKeyInfo, HsmKeyNotFoundError, HsmOperationError)
from services.hsm.gcp_provider import GcpKmsProvider
from services.hsm.openbao_provider import OpenBaoProvider
from services.hsm.pkcs11_provider import Pkcs11Provider

VAULT = {'vault_url': 'https://one.vault.azure.net'}
KMS = {'project_id': 'p', 'location': 'global', 'key_ring': 'r'}
BAO = {'url': 'https://bao.example.test:8200', 'token': 't'}
CARD = {'module_path': '/usr/lib/one.so', 'token_label': 'card', 'user_pin': '1234'}
HERE = {'azure-keyvault': VAULT, 'google-kms': KMS, 'openbao': BAO, 'pkcs11': CARD}
REAL = {'azure-keyvault': AzureKeyVaultProvider, 'google-kms': GcpKmsProvider, 'openbao': OpenBaoProvider,
        'pkcs11': Pkcs11Provider}


def azure(version, name='ca', vault='one'):
    return f'https://{vault}.vault.azure.net/keys/{name}/{version}'


def kms(name='ca', project='p'):
    return f'projects/{project}/locations/global/keyRings/r/cryptoKeys/{name}'


def ec_key():
    return ec.generate_private_key(ec.SECP256R1())


def pem_of(key):
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


class Module(BaseHsmProvider):
    """One module every provider opens: software keys by identifier; a name stands for all its versions."""
    keys, deleted, hidden, down = {}, [], set(), False

    @staticmethod
    def name(identifier):
        return identifier.rsplit('/', 1)[0] if '/keys/' in identifier else identifier

    def _current(self, identifier):
        named = [k for k in self.keys if self.name(k) == self.name(identifier)]
        if not named:
            raise HsmKeyNotFoundError('no such key')
        return self.keys[named[-1]]

    def connect(self):
        if self.down:
            raise HsmConnectionError('unreachable')
        return True

    def disconnect(self):
        pass

    def test_connection(self):
        return {'success': True}

    def list_keys(self):
        return []

    def generate_key(self, label, algorithm, purpose='signing', extractable=False):
        identifier = uuid.uuid4().hex
        self.keys[identifier] = ec_key()
        return HsmKeyInfo(identifier, label, algorithm, 'asymmetric', purpose,
                          None if label in self.hidden else pem_of(self.keys[identifier]))

    def get_public_key(self, key_identifier):
        key = self._current(key_identifier)
        if self.hidden:
            raise HsmOperationError('no public half')
        return pem_of(key)

    def delete_key(self, key_identifier):
        self.deleted.append(key_identifier)
        for identifier in [k for k in self.keys if self.name(k) == self.name(key_identifier)]:
            del self.keys[identifier]
        return True

    def sign(self, key_identifier, data, algorithm=None, hash_algorithm=None):
        key = self._current(key_identifier)
        if isinstance(key, rsa.RSAPrivateKey):
            return key.sign(data, padding.PKCS1v15(), hashes.SHA384())
        return key.sign(data, ec.ECDSA(hashes.SHA256()))


class Rows:
    def __init__(self):
        self.providers = []

    def provider(self, kind='pkcs11', config=None):
        provider = HsmProvider(name=f'kept-{uuid.uuid4().hex[:8]}', type=kind)
        provider.set_config(config or HERE[kind])
        db.session.add(provider)
        db.session.commit()
        self.providers.append(provider.id)
        return provider.id

    def key(self, provider_id, identifier, key=None, **fields):
        row = HsmKey(provider_id=provider_id, key_identifier=identifier, label=f'k-{uuid.uuid4().hex[:8]}', **{
            'algorithm': 'EC-P256', 'key_type': 'asymmetric', 'purpose': 'signing',
            'public_key_pem': pem_of(key) if key is not None else None, **fields})
        db.session.add(row)
        db.session.commit()
        return row.id

    def ca(self, key_id, crt='', csr=None):
        name = f'Kept {uuid.uuid4().hex[:6]}'
        db.session.add(CA(refid=str(uuid.uuid4()), descr=name, serial=0, crt=crt, csr=csr, hsm_key_id=key_id))
        db.session.commit()
        return name

    def bound(self, kind='pkcs11', identifier='a1b2'):
        """(provider id, name) of a CA whose key the module holds under *identifier*."""
        Module.keys[identifier] = Module.keys.get(identifier) or ec_key()
        provider_id = self.provider(kind)
        return provider_id, self.ca(self.key(provider_id, identifier, Module.keys[identifier]))


@pytest.fixture
def rows(app, monkeypatch):
    for kind, real in REAL.items():
        monkeypatch.setitem(HsmService._provider_registry, kind, type(
            real.__name__, (Module,), {'erases_too': real.__dict__['erases_too']} if 'erases_too' in real.__dict__ else {}))
    Module.keys, Module.deleted, Module.hidden, Module.down = {}, [], set(), False
    made = Rows()
    with app.app_context():
        yield made
        db.session.rollback()
        ids = [k.id for k in HsmKey.query.filter(HsmKey.provider_id.in_(made.providers))]
        CA.query.filter(CA.hsm_key_id.in_(ids)).delete()
        HsmKey.query.filter(HsmKey.id.in_(ids)).delete()
        HsmProvider.query.filter(HsmProvider.id.in_(made.providers)).delete()
        db.session.commit()


def sign(client, key_id):
    return client.post(f'/api/v2/hsm/keys/{key_id}/sign', json={'data': base64.b64encode(b'tbs').decode()})

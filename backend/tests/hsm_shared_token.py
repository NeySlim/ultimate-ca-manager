"""One token several HSM providers open: software keys by identifier, and what the module was asked."""
import base64
import re
import uuid
from contextlib import contextmanager

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding as pad, rsa

from sqlalchemy import event
from sqlalchemy.engine import Engine

from models import CA, HsmKey, HsmProvider, db
from models.ssh import SSHCertificateAuthority
from services.hsm import HsmService, module_lane
from services.hsm.base_provider import (
    BaseHsmProvider, HsmKeyInfo, HsmKeyNotFoundError, HsmNoPublicKey, HsmOperationError, HsmSecretKey)

SPKI = serialization.PublicFormat.SubjectPublicKeyInfo
DIGESTS = {'sha256': hashes.SHA256(), 'sha384': hashes.SHA384(), 'sha512': hashes.SHA512()}


def pem_of(key, form=SPKI):
    text = key.public_key().public_bytes(serialization.Encoding.PEM, form).decode()
    return text.replace('RSA PUBLIC KEY', 'PUBLIC KEY')


_WRITES = re.compile(r'\s*(INSERT|UPDATE|DELETE|REPLACE)\b|.*\bFOR UPDATE\b', re.I | re.S)


@contextmanager
def _writes_noted():
    """Each connection knows whether its transaction has written, or locked a row."""
    def wrote(conn, _cursor, statement, *_args):
        if _WRITES.match(statement):
            conn.info['wrote'] = statement[:80]

    def over(conn):
        conn.info.pop('wrote', None)
    listened = (('before_cursor_execute', wrote), ('commit', over), ('rollback', over))
    for name, listener in listened:
        event.listen(Engine, name, listener)
    try:
        yield
    finally:
        for name, listener in listened:
            event.remove(Engine, name, listener)


def _write_held():
    """What the transaction of the module's caller has written and not committed, or None."""
    session = db.session()
    return session.connection().info.get('wrote') if session.in_transaction() else None


class Token(BaseHsmProvider):
    NATIVE_CALLS = False
    PARALLEL_CALLS = 16
    COUNTS_REFUSALS = False
    SIGNS_PSS = True

    @classmethod
    def reset(cls):
        cls.keys, cls.symmetric, cls.hidden, cls.calls, cls.held = {}, set(), set(), [], []
        cls.down = cls.before = cls.unreadable = None
        cls.secrets_first = cls.pss_only = False

    @classmethod
    def asked(cls, what):
        return [identifier for call, identifier in cls.calls if call == what]

    def _ask(self, what, identifier):
        self.calls.append((what, identifier))
        if what == 'delete':
            self.held.append(_write_held())
        if type(self).before:
            type(self).before(what, identifier)
        if what == 'public' and identifier in self.symmetric and identifier not in self.keys:
            raise HsmSecretKey('a symmetric key')
        if what != 'delete' and identifier not in self.keys:
            raise HsmKeyNotFoundError('no such key')

    def connect(self):
        if self.down:
            raise self.down
        return True

    def disconnect(self):
        pass

    def test_connection(self):
        return {'success': True, 'message': 'Connected'}

    def list_keys(self):
        self.list_errors = []
        pairs = [HsmKeyInfo(k, k, _label(key), 'asymmetric', 'signing', None if k in self.hidden else pem_of(key))
                 for k, key in self.keys.items()]
        secrets = [HsmKeyInfo(k, k, 'AES-256', 'symmetric', 'encryption') for k in self.symmetric]
        return secrets + pairs if self.secrets_first else pairs + secrets

    @classmethod
    def erases_too(cls, key_identifier, config, other_identifier, other_config):
        return key_identifier == other_identifier

    def generate_key(self, label, algorithm, purpose='signing', extractable=False):
        self.keys[label] = ec.generate_private_key(ec.SECP256R1())
        return HsmKeyInfo(label, label, algorithm, 'asymmetric', purpose, pem_of(self.keys[label]))

    def get_public_key(self, key_identifier):
        self._ask('public', key_identifier)
        if self.unreadable:
            raise self.unreadable
        if key_identifier in self.hidden:
            raise HsmNoPublicKey('no public half')
        return pem_of(self.keys[key_identifier])

    def delete_key(self, key_identifier):
        self._ask('delete', key_identifier)
        self.keys.pop(key_identifier, None)
        self.symmetric.discard(key_identifier)
        return True

    def sign(self, key_identifier, data, algorithm=None, hash_algorithm=None, padding=None):
        self._ask('sign', key_identifier)
        key, digest = self.keys[key_identifier], DIGESTS[hash_algorithm or 'sha256']
        if not isinstance(key, rsa.RSAPrivateKey):
            return key.sign(data, ec.ECDSA(digest))
        if padding != 'pss' and self.pss_only:
            raise HsmOperationError('mechanism not allowed for this key')
        return key.sign(data, pad.PSS(pad.MGF1(digest), digest.digest_size) if padding == 'pss' else pad.PKCS1v15(),
                        digest)


def _label(key):
    return f'RSA-{key.key_size}' if isinstance(key, rsa.RSAPrivateKey) else 'EC-P256'


class Rows:
    """Key rows on the token, each on a provider of its own unless one is given."""

    def __init__(self, app):
        self.app, self.providers = app, []

    def key(self, algorithm='EC-P256'):
        """A key of the token no row names yet: its identifier."""
        identifier = uuid.uuid4().hex
        Token.keys[identifier] = (rsa.generate_private_key(65537, 2048) if algorithm.startswith('RSA')
                                  else ec.generate_private_key(ec.SECP256R1()))
        return identifier

    def row(self, identifier=None, pem=True, provider_id=None, **fields):
        """(row id, identifier). *pem*: True, the key's own; else what the row holds."""
        identifier = identifier or self.key()
        real = Token.keys.get(identifier)
        with self.app.app_context():
            if provider_id is None:
                provider_id = self.provider()
            key = HsmKey(provider_id=provider_id, key_identifier=identifier, label=f'k-{uuid.uuid4().hex[:8]}', **{
                'algorithm': _label(real) if real else 'AES-256', 'key_type': 'asymmetric', 'purpose': 'signing',
                'public_key_pem': pem_of(real) if pem is True else pem, **fields})
            db.session.add(key)
            db.session.commit()
            return key.id, identifier

    def provider(self, provider_type='openbao', config=None):
        with self.app.app_context():
            provider = HsmProvider(name=f'token-{uuid.uuid4().hex[:8]}', type=provider_type)
            provider.set_config(config or {'url': 'https://bao.example.test', 'token': 't'})
            db.session.add(provider)
            db.session.commit()
            self.providers.append(provider.id)
            return provider.id

    def get(self, key_id, name):
        with self.app.app_context():
            key = db.session.get(HsmKey, key_id)
            return getattr(key, name) if key is not None else None

    def set(self, key_id, **values):
        with self.app.app_context():
            for name, value in values.items():
                setattr(db.session.get(HsmKey, key_id), name, value)
            db.session.commit()

    def clear(self):
        from tests.seeded_rows import delete_cas
        with self.app.app_context():
            db.session.rollback()
            ids = [k.id for k in HsmKey.query.filter(HsmKey.provider_id.in_(self.providers))]
            SSHCertificateAuthority.query.filter(SSHCertificateAuthority.hsm_key_id.in_(ids)).delete()
            for ca in CA.query.filter(CA.hsm_key_id.in_(ids)).order_by(CA.id.desc()).all():
                delete_cas(CA.query.filter_by(id=ca.id))
            HsmKey.query.filter(HsmKey.id.in_(ids)).delete()
            HsmProvider.query.filter(HsmProvider.id.in_(self.providers)).delete()
            db.session.commit()


@pytest.fixture
def rows(app, monkeypatch):
    for kind in ('openbao', 'pkcs11'):
        monkeypatch.setitem(HsmService._provider_registry, kind, Token)
    Token.reset()
    module_lane.forget()
    made = Rows(app)
    with _writes_noted():
        yield made
    held = Token.held
    Token.reset()
    made.clear()
    module_lane.forget()
    assert not any(held), 'the module was asked to delete while a write was held'


# -- the authorities that take a key

def root(key_id):
    from services.ca_service import CAService
    name = f'Root {uuid.uuid4().hex[:6]}'
    return CAService.create_internal_ca(descr=name, dn={'CN': name}, hsm_key_id=key_id)


def pending(key_id):
    from services.ca_service import CAService
    name = f'Pending {uuid.uuid4().hex[:6]}'
    return CAService.create_external_ca(descr=name, dn={'CN': name}, hsm_key_id=key_id)


def subordinate(key_id):
    from services.ca_service import CAService
    name = f'Sub {uuid.uuid4().hex[:6]}'
    parent = CAService.create_internal_ca(descr=f'{name} parent', dn={'CN': f'{name} parent'}, key_type='prime256v1')
    return CAService.create_internal_ca(descr=name, dn={'CN': name}, hsm_key_id=key_id, caref=parent.refid)


def ssh(key_id):
    from services.ssh_ca_service import SSHCAService
    return SSHCAService.import_hsm_ca(descr=f'ssh {uuid.uuid4().hex[:6]}', ca_type='user', hsm_key_id=key_id)


def attached(key_id):
    """A CA imported with its certificate alone, given the token key back."""
    from tests.test_ca_hsm_key_attach import _keyless_ca
    from flask import current_app
    from services.hsm.ca_key_attach import attach
    key = db.session.get(HsmKey, key_id)
    provider_id, identifier = key.provider_id, key.key_identifier
    ca_id, _cert = _keyless_ca(current_app, _ORIGINALS.get(identifier) or Token.keys[identifier],
                               f'Attached {uuid.uuid4().hex[:6]}')
    return attach(ca_id, provider_id, identifier)[0]


_ORIGINALS = {}


def sign_body():
    return {'data': base64.b64encode(b'to be signed').decode()}

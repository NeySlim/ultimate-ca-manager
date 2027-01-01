"""The key of a CA is not destroyed through another row of hsm_keys: a second provider on the same module, another
version of the same name, a row whose identifier names it by now."""
import base64
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from models import AuditLog, db
from models.hsm import HsmKey, HsmProvider
from services.hsm import HsmService
from services.hsm.base_provider import HsmKeyInfo
from tests.fixtures.hsm_shared_module import (  # noqa: F401
    BAO, CARD, HERE, KMS, REAL, VAULT, Module, azure, ec_key, kms, rows)


def refused(client, key_id, *said):
    """The deletion answers 409, says why, is audited, and the module was asked nothing."""
    before = dict(Module.keys)
    r = client.delete(f'/api/v2/hsm/keys/{key_id}')
    message = (r.get_json(silent=True) or {}).get('message', '')
    assert r.status_code == 409 and all(part in message for part in said), (r.status_code, message)
    assert Module.deleted == [] and Module.keys == before
    db.session.rollback()
    assert db.session.get(HsmKey, key_id) is not None
    entry = AuditLog.query.filter_by(action='hsm_key_deleted', resource_id=str(key_id)).order_by(AuditLog.id.desc()).first()
    assert entry is not None and entry.success is False


SAME = {'azure-keyvault': (azure('v1'), azure('v2')), 'google-kms': (kms(), kms()), 'openbao': ('ca', 'ca'),
        'pkcs11': ('a1b2', 'a1b2')}


@pytest.mark.parametrize('kind', sorted(SAME))
def test_a_second_provider_does_not_delete_the_key_of_a_ca(auth_client, rows, kind):
    held, other = SAME[kind]
    _provider, name = rows.bound(kind, held)
    refused(auth_client, rows.key(rows.provider(kind), other, Module.keys[held]), name)


@pytest.mark.parametrize('kind', sorted(SAME))
def test_nor_does_a_row_of_another_version_of_its_name(auth_client, rows, kind):
    """The name was rotated: what the module reads there is no longer the key of the CA, but both would go."""
    held, other = SAME[kind]
    provider_id, name = rows.bound(kind, held)
    Module.keys[other] = ec_key()
    if other == held:
        provider_id = rows.provider(kind)
    refused(auth_client, rows.key(provider_id, other, Module.keys[other]), name)


def test_nor_does_a_stale_row(auth_client, rows):
    _provider, name = rows.bound(identifier='a1b2')
    Module.keys['c3d4'] = Module.keys['a1b2']
    refused(auth_client, rows.key(rows.provider(), 'c3d4', ec_key()), name)


def test_nor_a_symmetric_row_of_the_same_identifier(auth_client, rows):
    _provider, name = rows.bound(identifier='a1b2')
    refused(auth_client, rows.key(rows.provider(), 'a1b2', key_type='symmetric', algorithm='AES-256'), name)


def test_the_ca_is_known_by_its_certificate_or_its_request(auth_client, rows):
    key = ec_key()
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Kept')])
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())
    request = base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode()
    name = rows.ca(rows.key(rows.provider(), 'a1b2'), csr=request)
    Module.keys['c3d4'] = key
    refused(auth_client, rows.key(rows.provider(), 'c3d4', key), name)


def test_what_the_module_does_not_tell_is_kept(auth_client, rows):
    rows.bound()
    Module.keys['c3d4'] = ec_key()
    key_id = rows.key(rows.provider(), 'c3d4', Module.keys['c3d4'])
    Module.hidden = {'all'}
    refused(auth_client, key_id, 'cannot tell')
    Module.hidden, Module.down = set(), True
    assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 500
    assert Module.deleted == [] and 'c3d4' in Module.keys


@pytest.mark.parametrize('kind, config', [('openbao', {**BAO, 'url': 'https://10.0.0.5:8200'}),
                                          ('pkcs11', {**CARD, 'module_path': '/usr/lib/two.so'})])
def test_a_place_that_may_be_the_same_is_refused(auth_client, rows, kind, config):
    held, other = SAME[kind]
    _provider, name = rows.bound(kind, held)
    Module.keys[other] = ec_key()
    refused(auth_client, rows.key(rows.provider(kind, config), other, Module.keys[other]), name, 'cannot tell')


ELSEWHERE = {'azure-keyvault': ({'vault_url': 'https://two.vault.azure.net'}, azure('v1', vault='two')),
             'google-kms': ({**KMS, 'project_id': 'other'}, kms(project='other')),
             'openbao': ({**BAO, 'mount_path': 'second'}, 'ca'), 'pkcs11': ({**CARD, 'token_label': 'another'}, 'a1b2')}


@pytest.mark.parametrize('kind', sorted(ELSEWHERE))
def test_a_key_of_no_ca_is_still_deleted(auth_client, rows, kind):
    held, _other = SAME[kind]
    provider_id, _name = rows.bound(kind, held)
    config, there = ELSEWHERE[kind]
    for where, identifier in ((provider_id, held.replace('ca', 'free').replace('a1b2', 'c3d4')),
                              (rows.provider(kind, config), there)):
        Module.keys[identifier] = ec_key()
        key_id = rows.key(where, identifier, Module.keys[identifier])
        assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204
        db.session.rollback()
        assert identifier in Module.deleted and db.session.get(HsmKey, key_id) is None


def test_with_no_ca_on_such_a_module_nothing_is_asked_first(auth_client, rows):
    rows.bound('openbao', 'ca')
    Module.keys['c3d4'], Module.hidden = ec_key(), {'all'}
    key_id = rows.key(rows.provider(), 'c3d4')
    assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204
    assert Module.deleted == ['c3d4']


def test_nor_does_the_service_delete_the_row_of_the_ca_itself(rows):
    from services.hsm.key_binding import HsmKeyBound
    provider_id, name = rows.bound()
    with pytest.raises(HsmKeyBound, match=name):
        HsmService.delete_key(HsmKey.query.filter_by(provider_id=provider_id).one().id)
    assert Module.deleted == []


def _meanwhile(app, rows, monkeypatch, method, key_id):
    """A CA is created on *key_id* by another request while the module answers *method*."""
    names, real = [], getattr(Module, method)

    def create():
        with app.app_context():
            names.append(rows.ca(key_id))

    def answering(self, *args):
        if not names:
            other = threading.Thread(target=create)
            other.start()
            other.join()
        return real(self, *args)
    monkeypatch.setattr(Module, method, answering)
    return names


def test_a_ca_created_while_the_module_names_the_key_keeps_it(app, auth_client, rows, monkeypatch):
    rows.bound()
    Module.keys['c3d4'] = ec_key()
    key_id, same = (rows.key(rows.provider(), 'c3d4', Module.keys['c3d4']) for _ in range(2))
    names = _meanwhile(app, rows, monkeypatch, 'get_public_key', same)
    refused(auth_client, key_id, 'Cannot delete key')
    assert names


def test_a_first_ca_created_while_the_module_opens_keeps_the_key(app, auth_client, rows, monkeypatch):
    """No CA was there, so the module was not asked which key it is: it cannot be told from the one of the new CA."""
    Module.keys['c3d4'], Module.keys['e5f6'] = ec_key(), ec_key()
    key_id, other = (rows.key(rows.provider(), i, Module.keys[i]) for i in ('c3d4', 'e5f6'))
    names = _meanwhile(app, rows, monkeypatch, 'connect', other)
    refused(auth_client, key_id, 'meanwhile')
    assert names and auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204


def test_a_ca_being_created_on_the_row_is_waited_for(app, auth_client, rows):
    """Its creation holds the lock of the row until its commit; the deletion reads the CAs after."""
    if db.engine.dialect.name != 'postgresql':
        pytest.skip('row locks are PostgreSQL behaviour')
    Module.keys['a1b2'] = ec_key()
    key_id = rows.key(rows.provider(), 'a1b2', Module.keys['a1b2'])
    HsmKey.query.filter_by(id=key_id).with_for_update().one()
    answers = []
    sender = threading.Thread(target=lambda: answers.append(
        auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code))
    sender.start()
    sender.join(2)
    assert sender.is_alive() and Module.deleted == []
    rows.ca(key_id)  # commits
    sender.join(60)
    assert answers == [409] and Module.deleted == []


# ---------------------------------------------------------------- a key just made

def test_the_new_key_of_a_failed_ca_still_leaves_the_module(rows):
    """Even when the module gives no public key for it, which is why the CA failed."""
    from services.ca.ca_creation import CACreationMixin
    provider_id, _name = rows.bound()
    Module.hidden = {'made'}
    with pytest.raises(Exception):
        CACreationMixin._resolve_signing_key(None, provider_id, None, 'made', 'EC-P256')
    assert len(Module.deleted) == 1 and list(Module.keys) == ['a1b2']
    assert HsmKey.query.filter_by(provider_id=provider_id).count() == 1


def test_an_unrecorded_key_goes_unless_its_name_is_that_of_a_ca(rows):
    rows.bound('azure-keyvault', azure('v1'))
    twin = db.session.get(HsmProvider, rows.provider('azure-keyvault'))
    for identifier in (azure('v2'), azure('v1', 'made')):
        Module.keys[identifier] = ec_key()
        HsmService._drop_unrecorded_key(twin, HsmKeyInfo(identifier, 'made', 'EC-P256', 'asymmetric', 'signing'))
    assert Module.deleted == [azure('v1', 'made')] and azure('v1') in Module.keys


# ---------------------------------------------------------------- what each type says

AZ, G, B, P = 'azure-keyvault', 'google-kms', 'openbao', 'pkcs11'


@pytest.mark.parametrize('kind, identifier, other, config, expected', [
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
    (B, 'ca', 'CA', BAO, False),
    (B, 'ca', 'ca', {**BAO, 'url': 'http://bao.example.test'}, None),
    (P, 'a1b2', 'A1B2', CARD, True),
    (P, 'a1b2', 'a1b2', {'library_path': '/usr/lib/one.so', 'token_label': 'card', 'pin': '1'}, True),
    (P, 'a1b2', 'a1b3', CARD, False),
    (P, 'a1b2', 'a1b2', {**CARD, 'token_label': 'x'}, False),
    (P, 'a1b2', 'a1b2', {**CARD, 'slot_index': 0}, None),
])
def test_what_a_deletion_takes(kind, identifier, other, config, expected):
    here, there = HERE[kind], config
    assert REAL[kind].erases_too(identifier, here, other, there) is expected
    assert REAL[kind].erases_too(other, there, identifier, here) is expected

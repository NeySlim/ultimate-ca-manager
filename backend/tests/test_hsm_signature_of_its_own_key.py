"""A row of hsm_keys gives out the signatures of its own key only, whatever its identifier names in the module by now."""
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from models import CA, AuditLog, db
from models.hsm import HsmKey
from services.hsm import HsmService
from services.hsm.base_provider import HsmKeyInfo, HsmOperationError
from services.hsm.hsm_private_key import load_hsm_private_key
from tests.fixtures.hsm_shared_module import Module, ec_key, pem_of, rows, sign  # noqa: F401


@pytest.mark.parametrize('former', [ec_key(), rsa.generate_private_key(65537, 2048)], ids=['EC', 'RSA'])
def test_a_stale_row_does_not_sign_with_the_key_of_a_ca(auth_client, rows, former):
    """The row holds the public key it was read with; its identifier names the key of the CA by now."""
    _provider, name = rows.bound(identifier='a1b2')
    Module.keys['c3d4'] = Module.keys['a1b2']
    stale = rows.key(rows.provider(), 'c3d4', former)
    r = sign(auth_client, stale)
    assert r.status_code == 409 and 'signature' not in (r.get_json().get('data') or {}), r.get_json()
    entry = AuditLog.query.filter_by(action='hsm_key_used_sign', resource_id=str(stale)).order_by(AuditLog.id.desc()).first()
    assert entry.success is False


@pytest.mark.parametrize('fields', [{'public_key_pem': 'not a public key'}, {'key_type': 'symmetric', 'purpose': 'all'}],
                         ids=['unreadable', 'said symmetric'])
def test_a_row_without_a_public_key_does_not_sign_beside_a_ca(auth_client, rows, fields):
    rows.bound(identifier='a1b2')
    Module.keys['c3d4'] = Module.keys['a1b2']
    r = sign(auth_client, rows.key(rows.provider(), 'c3d4', **fields))
    assert r.status_code == 409, r.get_json()


def test_with_no_ca_on_an_hsm_such_a_row_signs_as_before(auth_client, rows):
    if CA.query.filter(CA.hsm_key_id.isnot(None)).first():
        pytest.skip('another test left a CA on an HSM key')
    Module.keys['c3d4'] = ec_key()
    assert sign(auth_client, rows.key(rows.provider(), 'c3d4', public_key_pem='not a public key')).status_code == 200


@pytest.mark.parametrize('key', [ec_key(), rsa.generate_private_key(65537, 3072)], ids=['EC', 'RSA'])
def test_a_key_of_its_own_still_signs(auth_client, rows, key):
    rows.bound()
    Module.keys['c3d4'] = key
    r = sign(auth_client, rows.key(rows.provider(), 'c3d4', key))
    assert r.status_code == 200, r.get_json()


def test_a_key_the_service_binds_to_pss_still_signs(auth_client, rows, monkeypatch):
    key = rsa.generate_private_key(65537, 2048)
    Module.keys['c3d4'] = key
    monkeypatch.setattr(Module, 'sign', lambda self, *a, **k: key.sign(a[1], padding.PSS(
        padding.MGF1(hashes.SHA256()), padding.PSS.MAX_LENGTH), hashes.SHA256()))
    r = sign(auth_client, rows.key(rows.provider(), 'c3d4', key))
    assert r.status_code == 200, r.get_json()


def test_nor_does_a_ca_give_the_signature_of_another_key(rows):
    key_id = rows.key(rows.provider(), 'a1b2', ec_key())
    rows.ca(key_id)
    Module.keys['a1b2'] = ec_key()
    with pytest.raises(HsmOperationError, match='does not verify'):
        load_hsm_private_key(key_id).sign(b'tbs', ec.ECDSA(hashes.SHA256()))


def test_a_sync_reads_the_key_that_replaced_another_unless_it_is_of_a_ca(auth_client, rows, monkeypatch):
    """The way out of the refusal: a key rotated in the module signs again."""
    rotated, former = ec_key(), ec_key()
    provider_id = rows.provider()
    free, bound = rows.key(provider_id, 'c3d4', former), rows.key(provider_id, 'a1b2', former)
    rows.ca(bound)
    Module.keys.update({'c3d4': rotated, 'a1b2': rotated})
    monkeypatch.setattr(Module, 'list_keys', lambda self: [
        HsmKeyInfo(name, name, 'EC-P256', 'asymmetric', 'signing', pem_of(rotated)) for name in ('c3d4', 'a1b2')])
    assert sign(auth_client, free).status_code == 409
    HsmService.sync_keys(provider_id)
    assert db.session.get(HsmKey, free).public_key_pem == pem_of(rotated)
    assert db.session.get(HsmKey, bound).public_key_pem == pem_of(former)
    assert sign(auth_client, free).status_code == 200

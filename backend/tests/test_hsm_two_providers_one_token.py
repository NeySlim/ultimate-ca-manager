"""Two HSM providers opened on one SoftHSM token: the second one neither signs with the key of a CA nor erases it."""
import uuid

import pytest

from models import CA, HsmKey, db
from services.hsm import module_lane
from tests.hsm_module_support import hsm_ca, issue, module, needs_module  # noqa: F401 - fixture
from tests.hsm_shared_token import sign_body

pytestmark = [needs_module, pytest.mark.usefixtures('drop_new_config_rows', 'drop_new_cas_and_certificates')]


@pytest.fixture(autouse=True)
def _fresh_lanes():
    module_lane.forget()
    yield
    module_lane.forget()


@pytest.mark.parametrize('algorithm', ['EC-P256', 'RSA-2048'])
@pytest.mark.parametrize('unread', [False, True])
def test_the_ca_still_signs(app, auth_client, module, algorithm, unread):  # noqa: F811
    _provider_id, ca = hsm_ca(auth_client, module, algorithm)
    r = auth_client.post('/api/v2/hsm/providers', json={
        'name': f'twin-{uuid.uuid4().hex[:8]}', 'type': 'pkcs11', 'config': module.config()})
    twin = r.get_json()['data']['id']
    assert auth_client.post(f'/api/v2/hsm/providers/{twin}/sync').status_code == 200
    with app.app_context():
        first = db.session.get(HsmKey, db.session.get(CA, ca['id']).hsm_key_id)
        second = HsmKey.query.filter_by(provider_id=twin, key_identifier=first.key_identifier).one()
        if unread:
            first.public_key_pem = second.public_key_pem = None
        db.session.commit()
        second_id = second.id
    r = auth_client.post(f'/api/v2/hsm/keys/{second_id}/sign', json=sign_body())
    assert r.status_code == 409 and ca['descr'] in r.get_json()['message'], r.data
    r = auth_client.delete(f'/api/v2/hsm/keys/{second_id}')
    assert r.status_code == 409 and ca['descr'] in r.get_json()['message'], r.data
    assert issue(auth_client, ca['id']).status_code == 201
    # The way out the refusal names: the provider goes, the key stays
    assert auth_client.delete(f'/api/v2/hsm/providers/{twin}').status_code == 204
    assert issue(auth_client, ca['id']).status_code == 201


def test_a_key_of_no_ca_is_erased_beside_it(app, auth_client, module):  # noqa: F811
    provider_id, ca = hsm_ca(auth_client, module)
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={'label': 'free', 'algorithm': 'EC-P256'})
    key_id = r.get_json()['data']['id']
    assert auth_client.post(f'/api/v2/hsm/keys/{key_id}/sign', json=sign_body()).status_code == 200
    assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204
    with module.session() as session:
        from pkcs11 import Attribute, ObjectClass
        left = list(session.get_objects({Attribute.CLASS: ObjectClass.PRIVATE_KEY}))
        assert len(left) == 1
        left.clear()
    assert issue(auth_client, ca['id']).status_code == 201


def _key_row(app, ca_id):
    with app.app_context():
        key = db.session.get(HsmKey, db.session.get(CA, ca_id).hsm_key_id)
        return key.id, key.key_identifier, key.key_type


def _twin(app, client, module, identifier):
    """The row of the same key on a second provider."""
    r = client.post('/api/v2/hsm/providers', json={
        'name': f'twin-{uuid.uuid4().hex[:8]}', 'type': 'pkcs11', 'config': module.config()})
    twin = r.get_json()['data']['id']
    assert client.post(f'/api/v2/hsm/providers/{twin}/sync').status_code == 200
    with app.app_context():
        rows = HsmKey.query.filter_by(provider_id=twin, key_identifier=identifier).all()
        return [(row.id, row.key_type) for row in rows]


def test_a_secret_key_of_the_same_identifier_does_not_hide_the_pair(app, auth_client, module):  # noqa: F811
    from pkcs11 import Attribute, KeyType
    provider_id, ca = hsm_ca(auth_client, module)
    _key_id, identifier, _kind = _key_row(app, ca['id'])
    with module.session() as session:
        session.generate_key(KeyType.AES, 256, id=bytes.fromhex(identifier), label='beside', store=True,
                             template={Attribute.SENSITIVE: True})
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/sync').status_code == 200
    assert _key_row(app, ca['id'])[2] == 'asymmetric' and issue(auth_client, ca['id']).status_code == 201
    ((second, kind),) = _twin(app, auth_client, module, identifier)
    assert kind == 'asymmetric'
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    assert r.status_code == 409 and ca['descr'] in r.get_json()['message'], r.data
    assert issue(auth_client, ca['id']).status_code == 201


def test_a_pair_that_lost_its_public_half_is_not_erased(app, auth_client, module):  # noqa: F811
    """UCM read the public key once; the module holds the private key and no longer says whose it is."""
    from pkcs11 import Attribute, ObjectClass
    provider_id, _ca = hsm_ca(auth_client, module)
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={'label': 'free', 'algorithm': 'EC-P256'})
    key_id = r.get_json()['data']['id']
    with app.app_context():
        identifier = bytes.fromhex(db.session.get(HsmKey, key_id).key_identifier)

    def drop(kind):
        with module.session() as session:
            for found in list(session.get_objects({Attribute.CLASS: kind, Attribute.ID: identifier})):
                found.destroy()
    drop(ObjectClass.PUBLIC_KEY)
    r = auth_client.delete(f'/api/v2/hsm/keys/{key_id}')
    assert r.status_code == 409 and 'cannot tell' in r.get_json()['message'], r.data
    drop(ObjectClass.PRIVATE_KEY)
    assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204


def test_a_secret_key_is_said_to_be_one(app, auth_client, module):  # noqa: F811
    """What tells it from a pair that lost its public half, which may be the key of a CA."""
    from pkcs11 import Attribute, KeyType
    from services.hsm import HsmService
    from services.hsm.base_provider import HsmSecretKey
    provider_id, _ca = hsm_ca(auth_client, module)
    with module.session() as session:
        session.generate_key(KeyType.AES, 256, id=b'\xae\x55', label='secret', store=True,
                             template={Attribute.SENSITIVE: True})
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/sync').status_code == 200
    with app.app_context():
        key = HsmKey.query.filter_by(provider_id=provider_id, key_identifier='ae55').one()
        assert key.key_type == 'symmetric'
        with pytest.raises(HsmSecretKey):
            HsmService.read_public_key(key)
        key_id = key.id
    assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204

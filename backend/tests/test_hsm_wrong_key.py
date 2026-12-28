"""Nothing a module signs leaves before the authority's public key verifies it: a token can hold another
key under the same CKA_ID (restored backup, second token of a pair, key made again by hand)."""
import base64
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, CRLMetadata, Certificate, HsmKey, db
from services.hsm import HsmService, module_lane
from services.hsm.pkcs11_provider import Pkcs11Provider
from tests.hsm_module_support import ask_ocsp, hsm_ca, issue, module, needs_module  # noqa: F401

SAYS = 'The key in the module is not the key of this CA'
pytestmark = [needs_module, pytest.mark.usefixtures('drop_new_config_rows', 'drop_new_cas_and_certificates')]


@pytest.fixture(autouse=True)
def _fresh_lanes():
    module_lane.forget()
    yield
    module_lane.forget()


def _swap(module, app, ca_id, algorithm):  # noqa: F811
    """The CA's key replaced on the token by another of the same type, label and CKA_ID."""
    from pkcs11 import Attribute
    with app.app_context():
        key = db.session.get(HsmKey, db.session.get(CA, ca_id).hsm_key_id)
        identifier, label = key.key_identifier, key.label
    with Pkcs11Provider(module.config()) as hsm:
        hsm.delete_key(identifier)
        made = hsm.generate_key(label, algorithm)
        for obj in list(hsm._session.get_objects({Attribute.ID: bytes.fromhex(made.key_identifier)})):
            obj[Attribute.ID] = bytes.fromhex(identifier)
    return label


def _crls(app, ca_id):
    with app.app_context():
        return [(r.crl_number, r.crl_der) for r in
                CRLMetadata.query.filter_by(ca_id=ca_id).order_by(CRLMetadata.id)]


@pytest.mark.parametrize('algorithm', ['EC-P256', 'RSA-2048'])
def test_another_key_under_the_same_id_publishes_nothing(app, auth_client, client, module, algorithm):  # noqa: F811
    _provider_id, ca = hsm_ca(auth_client, module, algorithm)
    assert auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate").status_code == 200
    before = _crls(app, ca['id'])
    assert before
    assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'
    _swap(module, app, ca['id'], algorithm)

    with app.app_context():
        certificates = Certificate.query.count()
    r = issue(auth_client, ca['id'])
    assert r.status_code == 409 and SAYS in r.get_json()['message'], r.data
    with app.app_context():
        assert Certificate.query.count() == certificates
    r = auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate")
    assert r.status_code == 409 and SAYS in r.get_json()['message'], r.data
    assert _crls(app, ca['id']) == before
    served = client.get(f"/cdp/{ca['refid']}.crl")
    assert served.status_code == 200 and served.data == before[-1][1]
    assert ask_ocsp(app, client, ca['id']) == 'INTERNAL_ERROR'


def test_a_sync_that_reads_the_other_key_changes_nothing(app, auth_client, client, module):  # noqa: F811
    """The row then holds the public half of the key that signs: only the certificate tells them apart."""
    provider_id, ca = hsm_ca(auth_client, module)
    _swap(module, app, ca['id'], 'EC-P256')
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/sync')
    assert r.status_code == 200, r.data
    r = issue(auth_client, ca['id'])
    assert r.status_code == 409 and SAYS in r.get_json()['message'], r.data
    r = auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate")
    assert r.status_code == 409 and SAYS in r.get_json()['message'], r.data
    assert ask_ocsp(app, client, ca['id']) == 'INTERNAL_ERROR'


def test_a_free_key_is_checked_against_its_own_record(app, auth_client, module):  # noqa: F811
    provider_id, _ca = hsm_ca(auth_client, module)
    label = f'free-{uuid.uuid4().hex[:6]}'
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={
        'label': label, 'algorithm': 'EC-P256', 'purpose': 'signing'})
    if r.status_code == 404:
        r = auth_client.post('/api/v2/hsm/keys', json={
            'provider_id': provider_id, 'label': label, 'algorithm': 'EC-P256', 'purpose': 'signing'})
    assert r.status_code == 201, r.data
    key_id = r.get_json()['data']['id']
    path, body = f'/api/v2/hsm/keys/{key_id}/sign', {'data': base64.b64encode(b'payload').decode()}
    assert auth_client.post(path, json=body).status_code == 200
    from cryptography.hazmat.primitives.asymmetric import ec
    with app.app_context():
        db.session.get(HsmKey, key_id).public_key_pem = ec.generate_private_key(
            ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        db.session.commit()
    r = auth_client.post(path, json=body)
    assert r.status_code == 409, r.data
    assert f"not the key of HSM key '{label}'" in r.get_json()['message'] and 'signature' not in (r.get_json().get('data') or {})


def test_a_deleted_key_is_named(app, auth_client, client, module):  # noqa: F811
    _provider_id, ca = hsm_ca(auth_client, module)
    with app.app_context():
        identifier = db.session.get(HsmKey, db.session.get(CA, ca['id']).hsm_key_id).key_identifier
    with Pkcs11Provider(module.config()) as hsm:
        hsm.delete_key(identifier)
    r = issue(auth_client, ca['id'])
    assert r.status_code == 409 and 'no longer in HSM' in r.get_json()['message'], r.data
    assert r.get_json()['details']['cause'] == 'key_missing'
    assert ask_ocsp(app, client, ca['id']) == 'INTERNAL_ERROR'


def test_an_authority_with_nothing_to_verify_with_signs_nothing(app, auth_client, module, monkeypatch):  # noqa: F811
    from services.hsm.base_provider import HsmWrongKey
    from services.hsm.hsm_private_key import load_hsm_private_key
    _provider_id, ca = hsm_ca(auth_client, module)
    with app.app_context():
        key = load_hsm_private_key(db.session.get(CA, ca['id']).hsm_key_id)
        monkeypatch.setattr(HsmService, '_cached_public_key', staticmethod(lambda key: None))
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        with pytest.raises(HsmWrongKey):
            key.sign(b'tbs', ec.ECDSA(hashes.SHA256()))


def test_what_it_issues_verifies(app, auth_client, module):  # noqa: F811
    _provider_id, ca = hsm_ca(auth_client, module, 'RSA-2048')
    r = issue(auth_client, ca['id'])
    assert r.status_code == 201, r.data
    with app.app_context():
        issuer = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca['id']).crt))
        leaf = x509.load_pem_x509_certificate(base64.b64decode(
            db.session.get(Certificate, r.get_json()['data']['id']).crt))
    leaf.verify_directly_issued_by(issuer)


@pytest.mark.parametrize('scheme', ['pkcs1v15', 'pss'])
def test_a_raw_signature_may_use_either_rsa_padding(scheme):
    """No digest was declared: the provider chose. An authority always declares, and gets what it declared."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from services.hsm.hsm_service import _verifies
    key, digest = rsa.generate_private_key(65537, 2048), hashes.SHA384()
    chosen = padding.PKCS1v15() if scheme == 'pkcs1v15' else padding.PSS(padding.MGF1(digest), padding.PSS.MAX_LENGTH)
    signature = key.sign(b'data', chosen, digest)
    assert _verifies(key.public_key(), signature, b'data', None, False)
    assert not _verifies(key.public_key(), signature, b'other', None, False)
    assert _verifies(key.public_key(), signature, b'data', 'sha384', False) is (scheme == 'pkcs1v15')
    assert not _verifies(key.public_key(), signature, b'data', 'sha256', False)

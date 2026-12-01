"""The answers of the certificate routes the vitest mocks are built on (contracts/api/certificates_*.json,
eku_known.json): the detail GET /certificates/<id> of an issued certificate, EC and ML-DSA-65, GET /eku/known."""
import pytest

from tests.api_contract import assert_contract

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def test_the_detail_of_an_issued_certificate_is_the_mocks(auth_client, create_ca, create_cert):
    ca = create_ca(cn='Certificate contract CA')
    cert = create_cert(cn='web.contract.example.test', ca_id=ca['id'], key_type='EC', key_size=256,
                       san_dns=['web.contract.example.test', 'www.contract.example.test'])
    r = auth_client.get(f"/api/v2/certificates/{cert['id']}")
    assert r.status_code == 200, r.get_json()
    assert_contract('certificates_detail', r.get_json()['data'])


def test_the_detail_of_a_post_quantum_certificate_is_the_mocks(auth_client, create_ca, create_cert):
    ca = create_ca(cn='Post-quantum contract CA', keyAlgo='ML-DSA-65', keySize=None)
    cert = create_cert(cn='pq.contract.example.test', ca_id=ca['id'], key_type='ML-DSA-65')
    r = auth_client.get(f"/api/v2/certificates/{cert['id']}")
    assert r.status_code == 200, r.get_json()
    assert_contract('certificates_detail_pq', r.get_json()['data'])


def test_the_known_ekus_are_the_mocks(auth_client):
    r = auth_client.get('/api/v2/eku/known')
    assert r.status_code == 200, r.get_json()
    assert_contract('eku_known', r.get_json()['data'])

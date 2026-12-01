"""The answers of the CSR routes the vitest mocks are built on (contracts/api/csrs_*.json): a pending
row of GET /csrs, a signed row of GET /csrs/history and the detail GET /csrs/<id> of a pending request,
classical and ML-DSA-65."""
import ipaddress

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.api_contract import assert_contract
from tests.pqc_fixtures import fixture_bytes

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CSRS = '/api/v2/csrs'


def contract_csr(cn):
    """Every subject field the CSR pages show, and a SAN of three types."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, cn),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example'),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Operations'),
        x509.NameAttribute(NameOID.COUNTRY_NAME, 'FR'),
        x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, 'Ile-de-France'),
        x509.NameAttribute(NameOID.LOCALITY_NAME, 'Paris'),
        x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'ops@example.test'),
    ])
    sans = [x509.DNSName(cn), x509.IPAddress(ipaddress.ip_address('192.0.2.1')), x509.RFC822Name('ops@example.test')]
    csr = (x509.CertificateSigningRequestBuilder().subject_name(name)
           .add_extension(x509.SubjectAlternativeName(sans), critical=False).sign(key, hashes.SHA256()))
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def upload(auth_client, cn):
    r = auth_client.post(f'{CSRS}/upload', json={'pem': contract_csr(cn), 'name': f'CSR for {cn}'})
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()['data']['id']


def row_of(auth_client, route, cn, csr_id):
    r = auth_client.get(route, query_string={'search': cn})
    assert r.status_code == 200, r.get_json()
    return next(item for item in r.get_json()['data'] if item['id'] == csr_id)


def test_a_pending_row_of_the_list_is_the_mocks(auth_client):
    csr_id = upload(auth_client, 'pending.contract.example.test')
    assert_contract('csrs_list', row_of(auth_client, CSRS, 'pending.contract.example.test', csr_id))


def test_a_signed_row_of_the_history_is_the_mocks(auth_client, create_ca):
    ca = create_ca(cn='CSR contract CA')
    csr_id = upload(auth_client, 'signed.contract.example.test')
    r = auth_client.post(f'{CSRS}/{csr_id}/sign', json={'ca_id': ca['id'], 'validity_days': 30})
    assert r.status_code == 200, r.get_json()
    assert_contract('csrs_history', row_of(auth_client, f'{CSRS}/history', 'signed.contract.example.test', csr_id))


def test_the_detail_of_a_pending_request_is_the_mocks(auth_client):
    csr_id = upload(auth_client, 'detail.contract.example.test')
    r = auth_client.get(f'{CSRS}/{csr_id}')
    assert r.status_code == 200, r.get_json()
    assert_contract('csrs_detail', r.get_json()['data'])


def test_the_detail_of_a_post_quantum_request_is_the_mocks(auth_client):
    r = auth_client.post(f'{CSRS}/upload', json={'pem': fixture_bytes('mldsa65-csr.pem').decode()})
    assert r.status_code in (200, 201), r.get_json()
    r = auth_client.get(f"{CSRS}/{r.get_json()['data']['id']}")
    assert r.status_code == 200, r.get_json()
    assert_contract('csrs_detail_pq', r.get_json()['data'])

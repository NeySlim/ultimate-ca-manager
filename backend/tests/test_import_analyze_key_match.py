"""The analysis of a Smart Import names the key of each certificate and the place of each in its chain:
the dialog shows « Has matching key », « Root » and « Intermediate » from them."""
import json
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.api_contract import assert_contract
from tests.conftest import get_json


def _cert(cn, key, issuer=None, issuer_key=None, ca=False):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject if issuer else name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .sign(issuer_key or key, hashes.SHA256()))


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _cert_and_key(cn='analyze-pair.example.com'):
    key = ec.generate_private_key(ec.SECP256R1())
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return _pem(_cert(cn, key)) + key_pem.decode()


def _analyze(client, content):
    r = client.post('/api/v2/import/analyze', data=json.dumps({'content': content}), content_type='application/json')
    assert r.status_code == 200, r.data[:300]
    return get_json(r)['data']


def test_the_analysis_names_the_key_of_a_certificate_and_back(auth_client):
    data = _analyze(auth_client, _cert_and_key())
    cert = next(o for o in data['objects'] if o['type'] == 'certificate')
    key = next(o for o in data['objects'] if o['type'] == 'private_key')
    assert data['matching']['matched_pairs'] == [[key['index'], cert['index']]]
    assert (cert['matched_key_index'], key['matched_cert_index']) == (key['index'], cert['index'])


def test_the_analysis_places_each_certificate_in_its_chain(auth_client):
    root_key, int_key, leaf_key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
    root = _cert('Analyze Root', root_key, ca=True)
    inter = _cert('Analyze Intermediate', int_key, root, root_key, ca=True)
    leaf = _cert('analyze-leaf.example.com', leaf_key, inter, int_key)
    data = _analyze(auth_client, _pem(leaf) + _pem(inter) + _pem(root))
    assert {o['subject']: o['chain_position'] for o in data['objects']} == {
        'CN=analyze-leaf.example.com': 'leaf', 'CN=Analyze Intermediate': 'intermediate', 'CN=Analyze Root': 'root'}


def test_the_mocks_answer_of_import_analyze_is_the_servers(auth_client):
    assert_contract('import_analyze', _analyze(auth_client, _cert_and_key()))


def test_the_chains_carry_the_same_key_match_as_the_objects(auth_client):
    data = _analyze(auth_client, _cert_and_key('analyze-chain-match.example.com'))
    leaf = data['chains'][0]['leaf']
    assert leaf['matched_key_index'] is not None
    assert leaf == data['objects'][leaf['index']]

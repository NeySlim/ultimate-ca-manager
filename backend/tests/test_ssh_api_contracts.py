"""SSH CA and SSH certificate answers the interface reads, kept in contracts/api/ssh_*.json.

An edited CA answers the key type it was created with; a certificate names the fingerprint of
the CA that signed it; its extensions are a {name: value} map.
"""
from tests.api_contract import assert_contract
from tests.test_ssh import _create_ssh_ca, _generate_test_ssh_key, post_json, put_json
from tests.ssh_cleanup import ssh_rows_stay_in_their_module  # noqa: F401


def _sign(auth_client, ca_id):
    r = post_json(auth_client, '/api/v2/ssh/certificates', {
        'ca_id': ca_id, 'public_key': _generate_test_ssh_key(), 'cert_type': 'user',
        'principals': ['alice'], 'validity_seconds': 3600, 'extensions': ['permit-pty']})
    assert r.status_code == 201, r.data
    return r.get_json()['data']


def test_an_edited_ssh_ca_answers_the_key_type_it_was_created_with(auth_client):
    ca = _create_ssh_ca(auth_client, descr='Contract SSH CA', key_type='ecdsa-p384')
    listed = auth_client.get('/api/v2/ssh/cas').get_json()['data']
    assert_contract('ssh_cas_list', [c for c in listed if c['id'] == ca['id']])
    r = put_json(auth_client, f'/api/v2/ssh/cas/{ca["id"]}', {'descr': 'Contract SSH CA 2'})
    assert r.status_code == 200, r.data
    body = r.get_json()['data']
    assert_contract('ssh_cas_detail', body)
    assert body['key_type'] == 'ecdsa-p384'


def test_a_certificate_names_the_fingerprint_of_its_ca(auth_client):
    ca = _create_ssh_ca(auth_client, descr='Contract cert CA')
    cert = _sign(auth_client, ca['id'])
    detail = auth_client.get(f'/api/v2/ssh/certificates/{cert["id"]}').get_json()['data']
    assert detail['ca_fingerprint'] == ca['fingerprint']
    assert detail['extensions'] == {'permit-pty': ''}
    assert_contract('ssh_certificates_detail', detail)
    listed = auth_client.get(f'/api/v2/ssh/certificates?ca_id={ca["id"]}').get_json()['data']
    row = next(c for c in listed if c['id'] == cert['id'])
    assert row['ca_fingerprint'] == ca['fingerprint']
    assert_contract('ssh_certificates_list', [row])

"""
Contract of the routes the « Set up a PKI » assistant relies on, without any server code of its own:
the root's pointers turned on by PATCH take the protocol address in their three forms, an issuing CA
signed afterwards carries them in its certificate, one signed before does not, and a PATCH refused
for want of an address leaves the CA as it was.
"""
import json
import re

import pytest

from models import SystemConfig
from tests.conftest import assert_success

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

BASE = 'http://pki.wizard.example'


def _set_config(app, key, value):
    with app.app_context():
        from models import db
        row = SystemConfig.query.filter_by(key=key).first()
        if row:
            row.value = value
        else:
            db.session.add(SystemConfig(key=key, value=value))
        db.session.commit()


def _get_config(app, key):
    with app.app_context():
        row = SystemConfig.query.filter_by(key=key).first()
        return row.value if row else None


@pytest.fixture
def protocol_address(app, monkeypatch):
    """The protocol address as the assistant's first step leaves it; port 0 so no other source stands in."""
    monkeypatch.setenv('HTTP_PROTOCOL_PORT', '0')
    before = _get_config(app, 'protocol_base_url')
    _set_config(app, 'protocol_base_url', BASE)
    yield BASE
    _set_config(app, 'protocol_base_url', before or '')


@pytest.fixture
def no_address(app, monkeypatch):
    monkeypatch.setenv('HTTP_PROTOCOL_PORT', '0')
    before = _get_config(app, 'protocol_base_url')
    _set_config(app, 'protocol_base_url', '')
    yield
    _set_config(app, 'protocol_base_url', before or '')


def _post(client, body):
    return client.post('/api/v2/cas', data=json.dumps(body), content_type='application/json')


def _patch(client, ca_id, body):
    return client.patch(f'/api/v2/cas/{ca_id}', data=json.dumps(body), content_type='application/json')


def _root(client, name):
    # The assistant's body: no complianceProfile, no keyUsage, no digest
    return assert_success(_post(client, {
        'type': 'root', 'commonName': name, 'organization': 'Wizard Org', 'country': 'FR',
        'keyAlgo': 'ECDSA', 'keySize': 'prime256v1', 'validityYears': 10,
    }), status=201)


def _issuing(client, parent_id, name):
    return assert_success(_post(client, {
        'type': 'intermediate', 'parentCAId': parent_id, 'commonName': name, 'organization': 'Wizard Org',
        'country': 'FR', 'keyAlgo': 'ECDSA', 'keySize': 'prime256v1', 'validityYears': 5,
    }), status=201)


def _detail(client, ca_id):
    return assert_success(client.get(f'/api/v2/cas/{ca_id}'))


ALL_ON = {'cdp_enabled': True, 'ocsp_enabled': True, 'aia_ca_issuers_enabled': True}


def test_root_pointers_take_the_protocol_address_in_their_three_forms(auth_client, protocol_address):
    root = _root(auth_client, 'Wizard Root Forms')
    assert_success(_patch(auth_client, root['id'], ALL_ON))
    got = _detail(auth_client, root['id'])
    assert got['cdp_enabled'] and got['ocsp_enabled'] and got['aia_ca_issuers_enabled']
    assert len(got['cdp_urls']) == 1 and re.fullmatch(rf'{re.escape(BASE)}/cdp/[^/]+\.crl', got['cdp_urls'][0])
    assert got['ocsp_urls'] == [f'{BASE}/ocsp']
    assert len(got['aia_ca_issuers_urls']) == 1 and re.fullmatch(rf'{re.escape(BASE)}/ca/[^/]+\.cer', got['aia_ca_issuers_urls'][0])


def test_issuing_ca_signed_after_the_patch_carries_the_root_pointers(auth_client, protocol_address):
    root = _root(auth_client, 'Wizard Root After')
    assert_success(_patch(auth_client, root['id'], ALL_ON))
    published = _detail(auth_client, root['id'])
    issuing = _issuing(auth_client, root['id'], 'Wizard Issuing After')
    ext = _detail(auth_client, issuing['id'])['extensions']
    assert ext['crl_distribution_points']['urls'] == published['cdp_urls']
    assert ext['authority_info_access']['ocsp'] == published['ocsp_urls']
    assert ext['authority_info_access']['ca_issuers'] == published['aia_ca_issuers_urls']


def test_issuing_ca_signed_before_the_patch_lacks_ocsp_and_aia(auth_client, protocol_address):
    # The defect the assistant prevents: the child reads its parent's pointers once, at its signature
    root = _root(auth_client, 'Wizard Root Before')
    issuing = _issuing(auth_client, root['id'], 'Wizard Issuing Before')
    assert_success(_patch(auth_client, root['id'], ALL_ON))
    ext = _detail(auth_client, issuing['id'])['extensions']
    aia = ext.get('authority_info_access') or {}
    assert not aia.get('ocsp')
    assert not aia.get('ca_issuers')


def test_patch_refused_without_an_address_writes_nothing(auth_client, no_address):
    root = _root(auth_client, 'Wizard Root No Address')
    res = _patch(auth_client, root['id'], {'ocsp_enabled': True, 'cdp_enabled': True})
    assert res.status_code == 400, res.data[:300]
    assert 'Cannot auto-generate' in json.loads(res.data).get('message', json.dumps(json.loads(res.data)))
    got = _detail(auth_client, root['id'])
    assert got['ocsp_enabled'] is False
    assert not got['ocsp_urls']

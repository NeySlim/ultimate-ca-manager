"""The SCEP RA certificate under a CA in the CA/Browser Forum mode (#483): its Certificate Request
Agent EKU is no certificate profile of the Baseline Requirements (BR 7.1.2), so the RA is not turned
on there, the preflight names a profile that already has it, and SCEP without RA keeps serving."""
import json
import uuid

import pytest

from models import CA, db
from tests.test_cabf_mode import (  # noqa: F401 (fixtures)
    JSON, _issuing_ca, no_caa, protocol_base_url, signatures)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


def _create(client, ca_id, **fields):
    body = {'name': f'cabf-ra-{uuid.uuid4().hex[:8]}', 'ca_id': ca_id, 'auto_approve': True,
            'challenge_password': 'cabf-challenge', **fields}
    return client.post('/api/v2/scep/profiles', data=json.dumps(body), content_type=JSON)


def _patch(client, profile_id, **fields):
    return client.patch(f'/api/v2/scep/profiles/{profile_id}', data=json.dumps(fields), content_type=JSON)


def test_the_ra_is_not_turned_on_under_a_ca_in_the_mode(app, auth_client, create_ca, signatures):
    ca = _issuing_ca(app, auth_client, create_ca, key_algo='RSA')  # SCEP clients encrypt to RSA
    signatures.clear()
    r = _create(auth_client, ca['id'], ra_enabled=True)
    assert r.status_code == 400 and 'BR 7.1.2' in r.get_json()['message'], r.get_json()
    plain = _create(auth_client, ca['id'])  # SCEP without RA serves under the mode
    assert plain.status_code in (200, 201), plain.get_json()
    profile_id = plain.get_json()['data']['id']
    r = _patch(auth_client, profile_id, ra_enabled=True)
    assert r.status_code == 400 and 'BR 7.1.2' in r.get_json()['message'], r.get_json()
    assert signatures == []  # no RA certificate was asked of the gate


def test_a_profile_with_its_ra_does_not_move_to_a_ca_in_the_mode(app, auth_client, create_ca):
    plain = create_ca(cn=f'CABF RA plain {uuid.uuid4().hex[:6]}')
    r = _create(auth_client, plain['id'], ra_enabled=True)
    assert r.status_code in (200, 201), r.get_json()
    ca = _issuing_ca(app, auth_client, create_ca, key_algo='RSA')  # SCEP clients encrypt to RSA
    moved = _patch(auth_client, r.get_json()['data']['id'], ca_id=ca['id'])
    assert moved.status_code == 400 and 'BR 7.1.2' in moved.get_json()['message'], moved.get_json()


def test_the_preflight_names_a_profile_with_its_ra(app, auth_client, create_ca):
    plain = create_ca(cn=f'CABF RA preflight {uuid.uuid4().hex[:6]}')
    r = _create(auth_client, plain['id'], ra_enabled=True)
    assert r.status_code in (200, 201), r.get_json()
    found = auth_client.get(f'/api/v2/cas/{plain["id"]}/cabf-preflight').get_json()['data']['findings']
    (ra,) = [f for f in found if f['code'] == 'cabf.bound_scep_ra']
    assert ra['severity'] == 'warning' and ra['section'] == '7.1.2' and ra['params'] == {'count': 1}
    with app.app_context():
        assert db.session.get(CA, plain['id']).cabf_mode is False

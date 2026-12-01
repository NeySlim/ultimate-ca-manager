"""The global search says the state of each certificate it finds (revoked, expired, valid): the
palette shows it as the certificate lists do."""
import json
import uuid
from datetime import timedelta

import pytest

from models import Certificate, db
from tests.api_contract import assert_contract
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

TOKEN = 'srchstate' + uuid.uuid4().hex[:6]


@pytest.fixture(scope='module')
def certs(app, auth_client, create_ca, create_cert):
    ca = create_ca(cn=f'{TOKEN} CA')
    made = {name: create_cert(cn=f'{name}.{TOKEN}.example.com', ca_id=ca['id'])['id']
            for name in ('valid', 'expired', 'revoked')}
    r = auth_client.post(f"/api/v2/certificates/{made['revoked']}/revoke", data=json.dumps({'reason': 'superseded'}),
                         content_type='application/json')
    assert r.status_code == 200, r.data
    with app.app_context():
        cert = db.session.get(Certificate, made['expired'])
        cert.valid_to = utc_now() - timedelta(days=2)
        db.session.commit()
    return made


def _search(client):
    r = client.get(f'/api/v2/search?q={TOKEN}&limit=20')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_each_certificate_found_carries_its_state(auth_client, certs):
    states = {c['id']: c['status'] for c in _search(auth_client)['certificates']}
    assert states == {certs['valid']: 'valid', certs['expired']: 'expired', certs['revoked']: 'revoked'}


def test_the_mocks_answer_of_the_search_is_the_servers(auth_client, certs):
    assert_contract('search_global_states', _search(auth_client))

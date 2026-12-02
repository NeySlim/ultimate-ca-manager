"""Issuing, signing, renewing and importing within a CA scope (#464, lot B1).

A holder limited to AC1 issues, signs, renews and imports there. Toward AC2 the answer is 404
when it cannot read AC2 (as if AC2 did not exist) and 403 when it can read it but not write
there. An issuer UCM does not hold is refused to it: the row would be one it could not see.
An operation on a related pair that spans the two CAs is refused (403) and does nothing.
"""
import base64

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import Certificate, db
from tests.ca_scope_scene import D4, issue, new_csr, scene  # noqa: F401 (fixture)
from tests.dashboard_pem import self_signed

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(scope='module')
def limited(scene):  # noqa: F811
    return scene.extra['client']


@pytest.fixture(scope='module')
def reader(scene):  # noqa: F811
    """Every limitable permission on AC1, and reading AC2 (CA and certificates) without writing."""
    world = scene.world
    role = world.role(scoped=D4, ca_ids=[scene.ca1])
    user = world.user(custom_role=role)
    world.group(scoped=['read:cas', 'read:certificates', 'read:csrs'], ca_ids=[scene.ca2], members=[user])
    client, _ = world.login(user)
    return client


def _pem(auth_client, cert_id):
    r = auth_client.get(f'/api/v2/certificates/{cert_id}/export?format=pem')
    assert r.status_code == 200, r.data
    return r.data.decode()


def _import(client, pem, **form):
    return client.post('/api/v2/certificates/import', data={'pem_content': pem, **form},
                       content_type='multipart/form-data')


def _message(r):
    body = r.get_json() or {}
    return body.get('message') or body.get('detail') or body.get('error')


def test_signing_a_request_goes_to_ac1_only(scene, limited, reader):  # noqa: F811
    own = new_csr(limited, 'sign-scope.example.test')
    r = limited.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': scene.ca2, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (404, 'CA not found')
    other = new_csr(reader, 'sign-scope-reader.example.test')
    r = reader.post(f'/api/v2/csrs/{other}/sign', json={'ca_id': scene.ca2, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')
    r = limited.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': scene.ca1, 'validity_days': 30})
    assert r.status_code == 200, r.data


def test_signing_a_request_of_another_account_is_not_found(scene, limited):  # noqa: F811
    r = limited.post(f'/api/v2/csrs/{scene.pending_other}/sign', json={'ca_id': scene.ca1, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (404, 'CSR not found')


def test_bulk_signing_toward_ac2_is_refused_whole(scene, limited, reader):  # noqa: F811
    own = new_csr(limited, 'bulk-sign-scope.example.test')
    r = limited.post('/api/v2/csrs/bulk/sign', json={'ids': [own], 'ca_id': scene.ca2})
    assert (r.status_code, _message(r)) == (404, 'CA not found')
    r = reader.post('/api/v2/csrs/bulk/sign', json={'ids': [own], 'ca_id': scene.ca2})
    assert r.status_code == 403
    r = limited.post('/api/v2/csrs/bulk/sign', json={'ids': [own, scene.pending_other], 'ca_id': scene.ca1})
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data['success'] == [own]
    assert data['failed'] == [{'id': scene.pending_other, 'error': 'Not found'}]


def _revoked(app, *ids):
    with app.app_context():
        return [bool(db.session.get(Certificate, i).revoked) for i in ids]

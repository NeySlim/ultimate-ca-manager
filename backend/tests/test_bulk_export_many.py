"""The export of a list takes what the interface offers to export: 10,000 certificates in one file."""
import time
import uuid

import pytest

from models import Certificate, db
from tests.dashboard_pem import self_signed

from cryptography.hazmat.primitives.asymmetric import ec


@pytest.fixture
def many(app):
    """ids(n): n stored certificates."""
    def _make(count, crt=None):
        pem = crt or self_signed(ec.generate_private_key(ec.SECP256R1()))
        with app.app_context():
            db.session.execute(db.insert(Certificate), [
                dict(refid=str(uuid.uuid4()), descr=f'many {i}', crt=pem, created_by='many-export') for i in range(count)])
            db.session.commit()
            return [i for i, in db.session.query(Certificate.id).filter_by(created_by='many-export')]
    yield _make
    with app.app_context():
        Certificate.query.filter_by(created_by='many-export').delete(synchronize_session=False)
        db.session.commit()


def _export(client, ids, **kw):
    return client.post('/api/v2/certificates/bulk/export', json={'ids': ids, 'format': 'pem', **kw})


def test_ten_thousand_certificates_leave_in_one_file(auth_client, many):
    ids = many(10_000)
    start = time.perf_counter()
    r = _export(auth_client, ids)
    print(f'10,000 certificates exported in {time.perf_counter() - start:.2f} s')
    assert r.status_code == 200, r.data[:300]
    assert r.data.count(b'-----BEGIN CERTIFICATE-----') == 10_000 == int(r.headers['X-Exported-Count'])
    start = time.perf_counter()
    r = _export(auth_client, ids, format='p7b')
    print(f'10,000 certificates in P7B in {time.perf_counter() - start:.2f} s')
    assert r.status_code == 200 and r.headers['X-Exported-Count'] == '10000'


def test_what_cannot_be_read_is_counted_and_a_longer_list_is_refused_whole(auth_client, many):
    broken = set(many(150, crt='bm90IGEgY2VydGlmaWNhdGU='))
    r = _export(auth_client, many(101))
    assert (r.headers['X-Exported-Count'], r.headers['X-Skipped-Certificates-Count']) == ('101', str(len(broken)))
    r = _export(auth_client, list(range(1, 10_002)))
    assert r.status_code == 400 and '10000' in r.get_json()['message']


def test_a_bulk_change_keeps_its_smaller_batch(auth_client):
    for action in ('renew', 'revoke', 'delete'):
        r = auth_client.post(f'/api/v2/certificates/bulk/{action}', json={'ids': list(range(900_000, 900_101))})
        assert r.status_code == 400 and 'max 100 ' in r.get_json()['message'], action


def test_the_authorities_too(auth_client, create_ca):
    ca = create_ca(cn='Many export CA')
    r = auth_client.post('/api/v2/cas/bulk/export', json={'ids': [ca['id'], *range(900_000, 900_200)], 'format': 'pem'})
    assert r.status_code == 200 and r.headers['X-Exported-Count'] == '1'

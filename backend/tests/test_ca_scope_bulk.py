"""Bulk operations within a CA scope (#464, lot B1).

A batch mixing a certificate of AC1, one of AC2 and an id that names nothing: the AC2 id and the
absent one fail with the same message, so the answer never tells which ids exist elsewhere; the
AC1 one is handled; the AC2 row is left as it was.
"""
import pytest

from models import Certificate, db
from tests.ca_scope_scene import issue, new_csr, scene  # noqa: F401 (fixture)

ABSENT = 2_000_000_000


def _data(r):
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _state(app, cert_id):
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        return None if row is None else (row.revoked, row.serial_number, row.crt)


def _failures(data):
    return {f['id']: f['error'] for f in data['failed']}


def test_bulk_delete_of_requests(app, scene, auth_client):  # noqa: F811
    client = scene.extra['client']
    own = new_csr(client, 'bulk-del-own.example.test')
    other = new_csr(auth_client, f'{scene.marker}-bulk-del.example.test')
    data = _data(client.post('/api/v2/csrs/bulk/delete', json={'ids': [own, other, ABSENT]}))
    assert data['success'] == [own]
    assert _failures(data) == {other: 'Not found', ABSENT: 'Not found'}
    assert _state(app, other) is not None

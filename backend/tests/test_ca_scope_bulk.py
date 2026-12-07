"""Bulk operations within a CA scope (#464, lot B1).

A batch mixing a certificate of AC1, one of AC2 and an id that names nothing: the AC2 id and the
absent one fail with the same message, so the answer never tells which ids exist elsewhere; the
AC1 one is handled; the AC2 row is left as it was.
"""
import pytest

from models import Certificate, db
from tests.ca_scope_scene import issue, new_csr, scene  # noqa: F401 (fixture)

ABSENT = 2_000_000_000


@pytest.fixture
def batch(scene, auth_client):  # noqa: F811
    """A fresh certificate in each CA: (AC1 id, AC2 id)."""
    return (issue(auth_client, scene.ca1, 'bulk-in.example.test'),
            issue(auth_client, scene.ca2, f'{scene.marker}-bulk.example.test'))


def _data(r):
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _state(app, cert_id):
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        return None if row is None else (row.revoked, row.serial_number, row.crt)


def _failures(data):
    return {f['id']: f['error'] for f in data['failed']}


def test_bulk_revoke(app, scene, batch):  # noqa: F811
    in_ca, out_ca = batch
    before = _state(app, out_ca)
    data = _data(scene.extra['client'].post('/api/v2/certificates/bulk/revoke',
                                            json={'ids': [in_ca, out_ca, ABSENT], 'reason': 'superseded'}))
    assert data['success'] == [in_ca]
    assert _failures(data) == {out_ca: 'Not found', ABSENT: 'Not found'}
    assert _state(app, out_ca) == before


def test_bulk_renew(app, scene, batch):  # noqa: F811
    in_ca, out_ca = batch
    before = _state(app, out_ca)
    data = _data(scene.extra['client'].post('/api/v2/certificates/bulk/renew',
                                            json={'ids': [in_ca, out_ca, ABSENT]}))
    assert data['success'] == [in_ca]
    assert _failures(data) == {out_ca: 'Not found', ABSENT: 'Not found'}
    assert _state(app, out_ca) == before


def test_bulk_delete(app, scene, auth_client, batch):  # noqa: F811
    in_ca, out_ca = batch
    for cert in batch:
        assert auth_client.post(f'/api/v2/certificates/{cert}/revoke', json={'reason': 'superseded'}).status_code == 200
    data = _data(scene.extra['client'].post('/api/v2/certificates/bulk/delete', json={'ids': [in_ca, out_ca, ABSENT]}))
    assert data['success'] == [in_ca]
    assert _failures(data) == {out_ca: 'Not found', ABSENT: 'Not found'}
    assert _state(app, in_ca) is None and _state(app, out_ca) is not None


def test_bulk_export_leaves_out_what_is_outside(scene, batch):  # noqa: F811
    in_ca, out_ca = batch
    r = scene.extra['client'].post('/api/v2/certificates/bulk/export', json={'ids': [in_ca, out_ca, ABSENT]})
    assert r.status_code == 200, r.data
    assert r.headers['X-Exported-Count'] == '1'
    r = scene.extra['client'].post('/api/v2/certificates/bulk/export', json={'ids': [out_ca]})
    assert r.status_code == 404


def test_bulk_delete_of_requests(app, scene, auth_client):  # noqa: F811
    client = scene.extra['client']
    own = new_csr(client, 'bulk-del-own.example.test')
    other = new_csr(auth_client, f'{scene.marker}-bulk-del.example.test')
    data = _data(client.post('/api/v2/csrs/bulk/delete', json={'ids': [own, other, ABSENT]}))
    assert data['success'] == [own]
    assert _failures(data) == {other: 'Not found', ABSENT: 'Not found'}
    assert _state(app, other) is not None


def test_a_readable_certificate_not_writable_says_so(app, scene, batch):  # noqa: F811
    """Read on AC2 without write there: the caller knows the id, the batch says why."""
    world = scene.world
    from tests.ca_scope_scene import SCOPABLE
    user = world.user(custom_role=world.role(scoped=SCOPABLE, ca_ids=[scene.ca1]))
    world.group(scoped=['read:certificates'], ca_ids=[scene.ca2], members=[user])
    client, _ = world.login(user)
    _in_ca, out_ca = batch
    data = _data(client.post('/api/v2/certificates/bulk/revoke', json={'ids': [out_ca], 'reason': 'superseded'}))
    assert _failures(data) == {out_ca: 'Insufficient permissions for this CA'}

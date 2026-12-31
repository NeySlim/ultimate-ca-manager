"""An import never puts an earlier certificate in the place of the one in service: 409, nothing changed.
Earlier: it starts before and ends no later. A new short-lived certificate replaces a longer one."""
import pytest

from models import CA, AuditLog, Certificate, db
from services.cert import versions
from tests.test_import_replaced_is_revoked import _import, _key_pem, _pem, outside  # noqa: F401 (fixture)


def _held(app, cid):
    with app.app_context():
        row = db.session.get(Certificate, cid)
        return (row.crt, row.prv, row.descr, row.serial_number, row.renewed_at, row.renewed_times,
                len(versions.versions_of(cid)), AuditLog.query.filter_by(resource_type='certificate').count())


def _send(client, pem, **fields):
    return client.post('/api/v2/certificates/import', content_type='multipart/form-data',
                       data={'pem_content': pem, **fields})


@pytest.mark.parametrize('start, days', [(-10, 100), (-10, 375), (-400, 90)])
def test_an_earlier_certificate_is_refused(app, auth_client, outside, start, days):  # noqa: F811
    ca = outside[0]
    cid = _import(auth_client, _pem(ca.issue(start=0, days=365)))['id']
    before = _held(app, cid)
    r = _send(auth_client, _pem(ca.issue(start=start, days=days)), name='renamed')
    body = r.get_json()
    assert r.status_code == 409 and body['details']['code'] == 'newer_certificate_held', body
    assert f'ID {cid}' in body['message'] and 'Smart Import' in body['message']
    assert _held(app, cid) == before


@pytest.mark.parametrize('start, days', [(1, 90), (0, 90), (-10, 400), (1, 700)])
def test_any_other_replaces_it(app, auth_client, outside, start, days):  # noqa: F811
    """A 90-day one issued after a year-long one; same start; an earlier one that ends later."""
    ca = outside[0]
    cid = _import(auth_client, _pem(ca.issue(start=0, days=365)))['id']
    new = ca.issue(start=start, days=days)
    assert _import(auth_client, _pem(new))['id'] == cid
    assert _held(app, cid)[3] == str(new.serial_number) and _held(app, cid)[6] == 1


def test_the_cas_of_a_refused_file_are_not_stored(app, auth_client, outside):  # noqa: F811
    ca = outside[0]
    cid = _import(auth_client, _pem(ca.issue()))['id']
    before = _held(app, cid)
    r = _send(auth_client, _pem(ca.issue(start=-10, days=100)) + _pem(ca.cert), import_chain='true')
    assert r.status_code == 409, r.data
    assert _held(app, cid) == before
    with app.app_context():
        assert CA.query.filter_by(subject=ca.name.rfc4514_string()).count() == 0


def test_a_version_or_the_same_certificate_again_is_no_earlier_one(app, auth_client, outside):  # noqa: F811
    ca = outside[0]
    first, second = ca.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(first))['id']
    for cert in (second, second):
        assert _import(auth_client, _pem(cert))['id'] == cid
    assert _import(auth_client, _pem(first))['id'] != cid  # the version it is already
    assert _held(app, cid)[3] == str(second.serial_number)


def test_the_smart_import_stores_it_beside(app, auth_client, outside):  # noqa: F811
    """What the refusal advises: a record of its own, the one in service untouched."""
    ca = outside[0]
    cid = _import(auth_client, _pem(ca.issue()))['id']
    before, older = _held(app, cid), ca.issue(start=-10, days=100)
    r = auth_client.post('/api/v2/import/execute', json={'content': _pem(older)})
    assert r.status_code == 200, r.data
    assert _held(app, cid)[:7] == before[:7]
    with app.app_context():
        [row] = Certificate.query.filter_by(serial_number=str(older.serial_number)).all()
        assert row.version_of_id is None and row.id != cid

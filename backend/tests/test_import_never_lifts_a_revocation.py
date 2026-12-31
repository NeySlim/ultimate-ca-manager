"""No import lifts a revocation or a suspension: whatever is imported over or again, the certificate stays
revoked where it is shown, in the CRL and over OCSP."""
import pytest
from cryptography import x509

from models import Certificate, db
from tests.test_import_replaced_is_revoked import _hold, _import, _key_pem, _pem, outside  # noqa: F401 (fixture)
from tests.test_revocation_record_rule import _surfaces

REASONS = {'certificateHold': x509.ReasonFlags.certificate_hold, 'keyCompromise': x509.ReasonFlags.key_compromise}


@pytest.fixture(params=REASONS)
def reason(request):
    return request.param


def _revoke(client, cid, reason):
    r = client.post(f'/api/v2/certificates/{cid}/revoke', json={'reason': reason})
    assert r.status_code == 200, r.data


def _still_revoked(app, client, ca_id, cert, reason):
    flag = REASONS[reason]
    assert _surfaces(app, ca_id, cert) == ('revoked', flag, flag, 'revoked')
    with app.app_context():
        rows = [row.id for row in Certificate.query.filter_by(serial_number=str(cert.serial_number)).all()]
    assert rows
    for row_id in rows:
        shown = client.get(f'/api/v2/certificates/{row_id}').get_json()['data']
        assert (shown['revoked'], shown['revoke_reason']) == (True, reason)
    return rows


def _in_service(client, cid, cert):
    shown = client.get(f'/api/v2/certificates/{cid}').get_json()['data']
    assert (shown['serial_number'], bool(shown['revoked'])) == (str(cert.serial_number), False)


def test_replaced_then_imported_again_and_again(app, auth_client, outside, reason):  # noqa: F811
    ca = outside[0]
    ca_id = _hold(app, auth_client, ca)
    a, b, c = ca.issue(), ca.issue(start=1), ca.issue(start=2)
    cid = _import(auth_client, _pem(a))['id']
    _revoke(auth_client, cid, reason)
    for cert, live in ((b, b), (a, b), (a, b), (c, c), (a, c)):
        _import(auth_client, _pem(cert))
        [version] = _still_revoked(app, auth_client, ca_id, a, reason)
        assert version != cid
        _in_service(auth_client, cid, live)


def test_revoked_before_its_ca_was_in_ucm(app, auth_client, outside, reason):  # noqa: F811
    ca = outside[0]
    a, b = ca.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(a))['id']
    _revoke(auth_client, cid, reason)
    ca_id = _hold(app, auth_client, ca)
    for cert in (b, a):
        _import(auth_client, _pem(cert))
        _still_revoked(app, auth_client, ca_id, a, reason)
        _in_service(auth_client, cid, b)


def test_its_version_deleted(app, auth_client, outside, reason):  # noqa: F811
    ca = outside[0]
    ca_id = _hold(app, auth_client, ca)
    a, b = ca.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(a))['id']
    _revoke(auth_client, cid, reason)
    _import(auth_client, _pem(b))
    [version] = _still_revoked(app, auth_client, ca_id, a, reason)
    assert auth_client.delete(f'/api/v2/certificates/{version}').status_code in (200, 204)
    flag = REASONS[reason]
    assert _surfaces(app, ca_id, a) == ('revoked', flag, flag, 'revoked')
    # Smart Import stores it as a record of its own
    r = auth_client.post('/api/v2/import/execute', json={'content': _pem(a)})
    assert r.status_code == 200, r.data
    _still_revoked(app, auth_client, ca_id, a, reason)
    _in_service(auth_client, cid, b)


def test_an_older_one_refused_changes_nothing(app, auth_client, outside, reason):  # noqa: F811
    """The certificate in service is the revoked one."""
    ca = outside[0]
    ca_id = _hold(app, auth_client, ca)
    a = ca.issue()
    cid = _import(auth_client, _pem(a))['id']
    _revoke(auth_client, cid, reason)
    r = auth_client.post('/api/v2/certificates/import', content_type='multipart/form-data',
                         data={'pem_content': _pem(ca.issue(start=-10, days=100))})
    assert r.status_code == 409, r.data
    assert _still_revoked(app, auth_client, ca_id, a, reason) == [cid]

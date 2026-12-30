"""Issuing, or creating a CA, while the module refuses its PIN says so: 503, never a failure without a reason.
What needs no signature, a revocation, goes on."""
import json
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, RevokedSerial, db
from models.hsm import HsmKey
from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
from tests.test_compromised_key_every_door import _csr, _name, _sign, _upload
from tests.test_hsm_pin_refused import _another_login, ca, module, provider  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

SAID = 'The module refused the PIN'


def _refuse(module):  # noqa: F811
    module.pin = 'changed on the module'
    module.pins.clear()


def _told(r):
    assert r.status_code == 503 and SAID in r.get_json()['message'], (r.status_code, r.get_json())


def _failed_item(r):
    (failed,) = r.get_json()['data']['failed']
    assert SAID in failed['error'], failed


def _create(client, ca_id, cn=None):
    return client.post('/api/v2/certificates', json={'cn': cn or _name('pin'), 'ca_id': ca_id, 'validity_days': 30})


def _issued(client, ca_id):
    r = _create(client, ca_id)
    assert r.status_code == 201, r.data
    return r.get_json()['data']['id']


# Each door: what is prepared while the PIN is good, then the request made once it is not

def _web(client, ca):  # noqa: F811
    return lambda: _told(_create(client, ca['id']))


def _renewal(client, ca):  # noqa: F811
    cert_id = _issued(client, ca['id'])
    return lambda: _told(client.post(f'/api/v2/certificates/{cert_id}/renew', json={}))


def _bulk_renewal(client, ca):  # noqa: F811
    cert_id = _issued(client, ca['id'])
    return lambda: _failed_item(client.post('/api/v2/certificates/bulk/renew', json={'ids': [cert_id]}))


def _request(client, ca):  # noqa: F811
    csr_id = _upload(client, _csr(ec.generate_private_key(ec.SECP256R1()), _name('pin')))
    return lambda: _told(_sign(client, csr_id, ca['id']))


def _bulk_request(client, ca):  # noqa: F811
    csr_id = _upload(client, _csr(ec.generate_private_key(ec.SECP256R1()), _name('pin')))
    return lambda: _failed_item(client.post('/api/v2/csrs/bulk/sign', json={
        'ids': [csr_id], 'ca_id': ca['id'], 'validity_days': 30}))


def _intermediate(client, ca):  # noqa: F811
    return lambda: _told(client.post('/api/v2/cas', json={
        'type': 'intermediate', 'commonName': _name('Sub'), 'parentCAId': ca['id'], 'validityYears': 1}))


def _cross(client, ca):  # noqa: F811
    r = client.post('/api/v2/cas', json={'type': 'root', 'commonName': _name('Subject'), 'validityYears': 1})
    return lambda: _told(client.post(f"/api/v2/cas/{ca['id']}/cross-sign",
                                     json={'subject_ca_id': r.get_json()['data']['id']}))


def _tsa(client, ca):  # noqa: F811
    return lambda: _told(client.post('/api/v2/tsa/signer-certificate', json={
        'ca_id': ca['id'], 'cn': _name('tsa'), 'select': False}))


def _client_certificate(client, ca):  # noqa: F811
    return lambda: _told(client.post('/api/v2/mtls/certificates', json={'ca_id': ca['id'], 'name': 'pin'}))


def _client_certificate_of_a_user(client, ca):  # noqa: F811
    from models import User
    with client.application.app_context():
        user_id = User.query.filter_by(username='admin').one().id
    return lambda: _told(client.post(f'/api/v2/users/{user_id}/mtls/certificates', json={
        'mode': 'generate', 'ca_id': ca['id'], 'name': 'pin'}))


def _unread(client, ca):  # noqa: F811
    """The public key of the CA is asked to the module too."""
    with client.application.app_context():
        db.session.get(HsmKey, db.session.get(CA, ca['id']).hsm_key_id).public_key_pem = None
        db.session.commit()


def _web_unread(client, ca):  # noqa: F811
    _unread(client, ca)
    return _web(client, ca)


def _renewal_unread(client, ca):  # noqa: F811
    ask = _renewal(client, ca)
    _unread(client, ca)
    return ask


DOORS = [_web, _renewal, _bulk_renewal, _request, _bulk_request, _intermediate, _cross, _tsa,
         _client_certificate, _client_certificate_of_a_user, _web_unread, _renewal_unread]


@pytest.mark.parametrize('door', DOORS, ids=lambda d: d.__name__.strip('_'))
def test_the_reason_is_given(app, auth_client, module, provider, ca, door):  # noqa: F811
    ask = door(auth_client, ca)
    with app.app_context():
        before = Certificate.query.filter(Certificate.crt.isnot(None)).count(), CA.query.count()
    _refuse(module)
    ask()  # met here
    ask()  # and once suspended
    assert module.pins == ['1234']
    with app.app_context():
        assert (Certificate.query.filter(Certificate.crt.isnot(None)).count(), CA.query.count()) == before


@pytest.mark.parametrize('unread', [False, True])
def test_an_approver_is_told_and_the_request_waits(unread, app, auth_client, create_user, module, provider, ca):  # noqa: F811
    from models.policy import ApprovalRequest
    policy_id, client = _policy(app, ca['id'], 'pin'), _operator(app, create_user)
    try:
        r = _create(client, ca['id'])
        approval_id = r.get_json()['data']['approval_id']
        if unread:
            _unread(auth_client, ca)
        _refuse(module)
        r = auth_client.get(f'/api/v2/approvals/{approval_id}')
        assert r.status_code == 200 and (SAID in json.dumps(r.get_json())) is unread, r.get_json()  # read, not signed
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert SAID in json.dumps(r.get_json()), r.get_json()
        with app.app_context():
            assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
    finally:
        _drop_policy(app, policy_id)


@pytest.mark.parametrize('kind', ['root', 'external'])
@pytest.mark.parametrize('key', ['existing', 'new'])
def test_no_ca_is_created_on_that_module(app, auth_client, module, provider, kind, key):  # noqa: F811
    with app.app_context():
        key_id = HsmKey.query.filter_by(provider_id=provider).one().id
    on = {'hsm_key_id': key_id} if key == 'existing' else {
        'hsm_provider_id': provider, 'hsm_key_label': 'fresh', 'hsm_key_algorithm': 'RSA-2048'}
    _refuse(module)
    name = _name('Refused')
    for _ in range(2):
        _told(auth_client.post('/api/v2/cas', json={'type': kind, 'commonName': name, 'validityYears': 1, **on}))
    assert module.pins == ['1234']
    with app.app_context():
        assert CA.query.filter(CA.subject.contains(name)).count() == 0
        assert HsmKey.query.filter_by(provider_id=provider).count() == 1


def test_no_request_is_made_for_a_ca_on_that_module(app, auth_client, module, provider):  # noqa: F811
    from tests.test_compromised_key_ca_doors import _signed
    from tests.fixtures.cross_pki import new_key, pem
    from cryptography import x509
    with app.app_context():
        key_id = HsmKey.query.filter_by(provider_id=provider).one().id
    name = _name('Renewed')
    r = auth_client.post('/api/v2/cas', json={'type': 'external', 'commonName': name, 'hsm_key_id': key_id})
    ca_id = r.get_json()['data']['id']
    csr = x509.load_pem_x509_csr(auth_client.get(f'/api/v2/cas/{ca_id}/csr').data)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/certificate', json={'pem_content': pem(_signed(csr, name, new_key()))})
    assert r.status_code == 200, r.data
    _refuse(module)
    try:
        _told(auth_client.post(f'/api/v2/cas/{ca_id}/renew-csr', json={}))
    finally:
        with app.app_context():  # before the key it holds
            CA.query.filter_by(id=ca_id).delete()
            db.session.commit()


@pytest.mark.parametrize('door', [_web, _renewal, _request, _bulk_request, _intermediate, _tsa],
                         ids=lambda d: d.__name__.strip('_'))
def test_a_module_busy_with_another_login_asks_to_try_again(
        app, auth_client, module, provider, ca, door, monkeypatch):  # noqa: F811
    from services.hsm import pin_guard
    monkeypatch.setattr(pin_guard, 'LOGIN_LOCK_TIMEOUT', 0.1)
    monkeypatch.setattr(__name__ + '.SAID', 'busy with another login: try again')
    ask = door(auth_client, ca)
    with _another_login(provider, 20):
        ask()


def test_another_failure_of_the_module_keeps_its_generic_answer(app, auth_client, module, provider, ca):  # noqa: F811
    import pkcs11
    _refuse(module)
    module.refusal = pkcs11.exceptions.DeviceError
    r = _create(auth_client, ca['id'])
    assert (r.status_code, r.get_json()['message']) == (500, 'Failed to create certificate')


# ---- revocation ------------------------------------------------------------------------------------

@pytest.mark.parametrize('bulk', [False, True])
def test_a_certificate_is_still_revoked(app, auth_client, module, provider, ca, bulk):  # noqa: F811
    """The CRL waits for the module; the revocation is recorded."""
    cert_id = _issued(auth_client, ca['id'])
    _refuse(module)
    url, body = ('/api/v2/certificates/bulk/revoke', {'ids': [cert_id]}) if bulk else (
        f'/api/v2/certificates/{cert_id}/revoke', {})
    r = auth_client.post(url, json={'reason': 'keyCompromise', **body})
    assert r.status_code == 200, r.data
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        assert row.revoked and RevokedSerial.query.filter_by(caref=row.caref).count() == 1


def test_a_ca_is_still_revoked(app, auth_client, module, provider, ca):  # noqa: F811
    r = auth_client.post('/api/v2/cas', json={
        'type': 'intermediate', 'commonName': _name('Sub'), 'parentCAId': ca['id'], 'validityYears': 1})
    assert r.status_code == 201, r.data
    sub_id = r.get_json()['data']['id']
    _refuse(module)
    r = auth_client.post(f'/api/v2/cas/{sub_id}/revoke', json={'reason': 'keyCompromise'})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(CA, sub_id).revoked

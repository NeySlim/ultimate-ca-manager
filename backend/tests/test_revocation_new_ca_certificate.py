"""A new certificate on a revoked CA, one rule for every door: a key revoked as compromised is refused
(409), otherwise the new number is not revoked and the old one stays on the CRL of its issuer (RFC 5280 §3.3)."""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography import x509

from models import CA, AuditLog, RevokedSerial, db
from services.compromised_keys import PROBLEM_TYPE
from services.crl import CRLService
from services.ocsp_service import OCSPService
from tests.conftest import get_json
from tests.test_revocation_external_crl_ca import BASE, _ca_cert, _import, _issue, _key, _key_pem, _pem

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture
def root(auth_client):
    key = _key()
    cert = _ca_cert(f'Door Root {uuid.uuid4().hex[:8]}', key)
    return dict(_import(auth_client, cert, key), key=key, cert=cert)


@pytest.fixture
def sub(auth_client, root):
    key, name = _key(), f'Door Sub {uuid.uuid4().hex[:8]}'
    cert = _ca_cert(name, key, root['cert'], root['key'], days_ago=30)
    return dict(_import(auth_client, cert, key), key=key, cert=cert, cn=name)


def _again(root, sub, days_ago=1):
    return _ca_cert(sub['cn'], sub['key'], root['cert'], root['key'], days_ago=days_ago)


def _revoke(client, ca_id, reason):
    r = client.post(f'{BASE}/{ca_id}/revoke', json={'reason': reason})
    assert r.status_code == 200, r.data[:300]


def _install(client, sub, cert):
    return client.post(f"{BASE}/{sub['id']}/certificate", json={'pem_content': _pem(cert)})


def _ca_import(client, sub, cert):
    return client.post(f'{BASE}/import', data={'pem_content': _pem(cert), 'import_key': 'false'})


def _cert_import(client, sub, cert):
    return client.post('/api/v2/certificates/import', data={'pem_content': _pem(cert), 'import_key': 'false'})


DOORS = pytest.mark.parametrize('door', [_install, _ca_import, _cert_import], ids=['install', 'ca import', 'cert import'])


def _ocsp(ca_id, cert):
    return OCSPService().generate_response(db.session.get(CA, ca_id), cert.serial_number)[1]


@DOORS
def test_the_new_number_is_not_revoked_and_the_old_one_stays_so(app, auth_client, root, sub, door):
    _revoke(auth_client, sub['id'], 'superseded')
    new = _again(root, sub)
    r = door(auth_client, sub, new)
    assert r.status_code == 200, r.data[:400]
    assert get_json(r)['data']['revoked'] is False
    assert _issue(auth_client, sub['id']).status_code == 201
    with app.app_context():
        ca = db.session.get(CA, sub['id'])
        assert (ca.is_revoked, ca.revoked_at, ca.revoke_reason) == (False, None, None)
        listed = {e.serial_number for e in x509.load_der_x509_crl(CRLService.generate_crl(root['id']).crl_der)}
        assert sub['cert'].serial_number in listed and new.serial_number not in listed
        assert (_ocsp(root['id'], sub['cert']), _ocsp(root['id'], new)) == ('revoked', 'good')


@DOORS
def test_a_key_revoked_as_compromised_takes_no_new_certificate(app, auth_client, root, sub, door):
    _revoke(auth_client, sub['id'], 'keyCompromise')
    r = door(auth_client, sub, _again(root, sub))
    body = get_json(r)
    if door is _install:
        assert (r.status_code, body['type']) == (409, PROBLEM_TYPE), body
        assert 'new key' in body['message'] and body['details']['code'] == 'ca_key_compromised'
    else:  # its issuer is held here: kept beside, to be revoked (test_compromised_key_left_to_revoke.py)
        assert (r.status_code, body['data']['cross_certificate']['served']) == (201, False), body
    with app.app_context():
        ca = db.session.get(CA, sub['id'])
        assert ca.revoked is True and ca.certificate_serial == sub['cert'].serial_number
    # The very certificate it holds is no new one
    assert door(auth_client, sub, sub['cert']).status_code == 200


@DOORS
def test_a_number_its_issuer_revoked_arrives_revoked(app, auth_client, root, sub, door):
    _revoke(auth_client, sub['id'], 'superseded')
    new = _again(root, sub)
    with app.app_context():
        held = RevokedSerial.query.filter_by(caref=root['refid']).one()
        db.session.add(RevokedSerial(
            caref=root['refid'], serial_number=str(new.serial_number), revoked_at=held.revoked_at,
            revoke_reason='cessationOfOperation', valid_to=held.valid_to))
        db.session.commit()
    r = door(auth_client, sub, new)
    assert r.status_code == 200, r.data[:400]
    data = get_json(r)['data']
    assert (data['revoked'], data['revoke_reason']) == (True, 'cessationOfOperation')
    with app.app_context():
        assert db.session.get(CA, sub['id']).revoked is True  # its row, not only the record beside it
    if door is _install:
        with app.app_context():
            [entry] = AuditLog.query.filter_by(action='ca_certificate_installed', resource_id=str(sub['id'])).all()
            assert 'already revoked by its issuer: cessationOfOperation' in entry.details


@DOORS
def test_a_number_is_one_of_its_issuer(app, auth_client, root, sub, door):
    """RFC 5280 §4.1.2.2: the same number from another issuer is another certificate, not the one revoked."""
    key = _key()
    other = _ca_cert(f'Door Other {uuid.uuid4().hex[:8]}', key)
    _import(auth_client, other, key)
    _revoke(auth_client, sub['id'], 'superseded')
    new = _ca_cert(sub['cn'], sub['key'], other, key, days_ago=1, serial=sub['cert'].serial_number)
    # An import replaces the certificate of another issuer only when told to
    r = door(auth_client, sub, new) if door is _install else auth_client.post(
        f'{BASE}/import' if door is _ca_import else '/api/v2/certificates/import',
        data={'pem_content': _pem(new), 'import_key': 'false', 'cross_mode': 'replace'})
    assert r.status_code == 200, r.data[:400]
    assert get_json(r)['data']['revoked'] is False
    assert _issue(auth_client, sub['id']).status_code == 201


def test_a_compromised_ca_still_takes_the_key_of_the_certificate_it_holds(app, auth_client, root):
    """Its CRL is signed with that key: the certificate is no new one, and it stays revoked."""
    key = _key()
    cert = _ca_cert(f'Door Keyless {uuid.uuid4().hex[:8]}', key, root['cert'], root['key'])
    ca = _import(auth_client, cert)
    _revoke(auth_client, ca['id'], 'keyCompromise')
    r = auth_client.post(f'{BASE}/import', data={'pem_content': _pem(cert) + _key_pem(key), 'import_key': 'true'})
    assert r.status_code == 200, r.data[:300]
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        assert row.has_private_key and row.revoked and row.revoke_reason == 'keyCompromise'


def _smart(client, sub, cert):
    r = client.post('/api/v2/import/execute', json={'content': _pem(cert) + _key_pem(sub['key'])})
    return r.status_code, json.dumps(get_json(r))


def _new_ca(client, sub, cert):
    r = client.post(f'{BASE}/import', data={'pem_content': _pem(cert) + _key_pem(sub['key']), 'import_key': 'true'})
    return r.status_code, json.dumps(get_json(r))


def _new_certificate(client, sub, cert):
    r = client.post('/api/v2/certificates/import', data={
        'pem_content': _pem(cert) + _key_pem(sub['key']), 'import_key': 'true'})
    return r.status_code, json.dumps(get_json(r))


@pytest.mark.parametrize('door', [_smart, _new_ca, _new_certificate], ids=['smart', 'ca import', 'cert import'])
def test_a_ca_deleted_since_does_not_bring_its_compromised_key_back(app, auth_client, root, sub, door):
    _revoke(auth_client, sub['id'], 'keyCompromise')
    assert auth_client.delete(f"{BASE}/{sub['id']}").status_code in (200, 204)
    status, said = door(auth_client, sub, _again(root, sub))
    assert 'revoked as compromised' in said and status == (200 if door is _smart else 409), (status, said)
    with app.app_context():
        assert CA.query.filter_by(subject=sub['cert'].subject.rfc4514_string()).count() == 0
    # The certificate that was revoked still comes back, revoked (#343)
    assert door(auth_client, sub, sub['cert'])[0] in (200, 201)
    with app.app_context():
        assert CA.query.filter_by(subject=sub['cert'].subject.rfc4514_string()).one().revoked is True


def test_an_appliance_row_of_a_compromised_key_is_refused_and_told(app, auth_client, root, sub, monkeypatch):
    from tests.test_opnsense_import_pending import _ca_row, _import as _appliance, _typed
    _revoke(auth_client, sub['id'], 'keyCompromise')
    assert auth_client.delete(f"{BASE}/{sub['id']}").status_code in (200, 204)
    data = _appliance(auth_client, monkeypatch, [_ca_row(_again(root, sub), 'Burnt row', sub['key'])])
    assert data['imported']['cas'] == 0 and _typed(data, 'revoked as compromised') == (
        'refused', 'ca', 'compromised_key', None)
    data = _appliance(auth_client, monkeypatch, [_ca_row(sub['cert'], 'Burnt row', sub['key'])])
    assert data['imported']['cas'] == 1
    with app.app_context():
        assert CA.query.filter_by(subject=sub['cert'].subject.rfc4514_string()).one().revoked is True


def test_no_renewal_request_for_a_compromised_key(app, auth_client, root, sub):
    """The key fell with a cross-certificate; the CA itself is not revoked."""
    from models.compromised_key import remember_compromised_key
    from utils.spki_digest import public_key_sha256
    with app.app_context():
        remember_compromised_key(public_key_sha256(sub['key'].public_key()), 'external')
        db.session.commit()
    r = auth_client.post(f"{BASE}/{sub['id']}/renew-csr", json={})
    assert (r.status_code, get_json(r)['type']) == (409, PROBLEM_TYPE), r.data[:300]
    with app.app_context():
        assert db.session.get(CA, sub['id']).csr is None


def test_no_external_ca_on_a_compromised_hsm_key(app):
    from services.ca.ca_creation import CACreationMixin
    from services.ca_service import CAService
    from services.compromised_keys import CompromisedKey
    from models.compromised_key import remember_compromised_key
    from utils.spki_digest import public_key_sha256
    key, name = _key(), f'Burnt HSM {uuid.uuid4().hex[:6]}'
    held = SimpleNamespace(id=1, key_identifier='k', label='k')
    with app.app_context():
        remember_compromised_key(public_key_sha256(key.public_key()), 'external')
        db.session.commit()
        with patch.object(CACreationMixin, '_resolve_signing_key', staticmethod(lambda *a, **k: (key, None, held))), \
                pytest.raises(CompromisedKey):
            CAService.create_external_ca(descr=name, dn={'CN': name}, key_type='RSA-2048', hsm_key_id=1)
        assert CA.query.filter_by(descr=name).count() == 0

"""What a compromised key, the revocations kept of a deleted CA, a slow HSM, an approval and an import decide of
the same certificate, taken together. On SQLite and on PostgreSQL."""
import base64
import json
import uuid
from unittest.mock import patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, AuditLog, Certificate, RevokedSerial, db
from models.compromised_key import CompromisedKeyRecord
from models.crl import CRLMetadata
from models.kept_revocation import KeptRevocation
from models.policy import ApprovalRequest
from services import est_presented
from services.cert.issued_lookup import COMPROMISED_KEY, OK, protocol_renewal_status, renewal_withdrawn
from services.audit_service import AuditService
from services.crl import CRLService
from services.hsm.base_provider import HsmConnectionError
from tests.protocol_approval_support import approval_policy, requests_of
from tests.test_approval_ca_issuance import _sub
from tests.test_approval_terms import operator  # noqa: F401 - a fixture
from tests.test_ca_signature_keeps_no_connection import hsm_key  # noqa: F401 - a fixture
from tests.test_compromised_key_every_door import _issue, _name, _revoke
from tests.test_hsm_side_by_side import Service
from tests.test_revocation_external_crl_ca import _ca_cert, _import, _key, _key_pem, _pem
from utils.key_codec import load_pem_bytes

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture(autouse=True)
def nothing_left(app):
    with app.app_context():
        last = db.session.query(db.func.max(CompromisedKeyRecord.id)).scalar() or 0
    yield
    with app.app_context():
        db.session.rollback()
        CompromisedKeyRecord.query.filter(CompromisedKeyRecord.id > last).delete()
        KeptRevocation.query.delete()
        db.session.commit()


def _certificate(cert_id):
    row = db.session.get(Certificate, cert_id)
    return x509.load_pem_x509_certificate(base64.b64decode(row.crt))


def _entries(ca_id):
    return {e.serial_number for e in x509.load_der_x509_crl(CRLService.generate_crl(ca_id).crl_der)}


@pytest.fixture
def module(app, hsm_key):  # noqa: F811
    """``hsm_key``, the CRLs signed with it gone before its CA."""
    yield hsm_key
    with app.app_context():
        db.session.rollback()
        for ca in CA.query.filter_by(hsm_key_id=hsm_key.id):
            CRLMetadata.query.filter_by(ca_id=ca.id).delete()
            RevokedSerial.query.filter_by(caref=ca.refid).delete()
        db.session.commit()


@pytest.mark.parametrize('reason, status', [('keyCompromise', COMPROMISED_KEY), ('cACompromise', OK)])
def test_a_twin_of_another_ca_ends_the_renewals_of_the_key_for_its_own_compromise_only(
        app, auth_client, create_ca, reason, status):
    """cACompromise on an end certificate says the key of its issuer is out (RFC 5280 §5.3.1)."""
    key, cn = ec.generate_private_key(ec.SECP256R1()), _name('twin')
    mine, other = (create_ca(cn=f'Twin {uuid.uuid4().hex[:8]}') for _ in range(2))
    kept, twin = _issue(auth_client, mine['id'], key, cn), _issue(auth_client, other['id'], key, cn)
    _revoke(auth_client, twin, reason)
    with app.app_context():
        ca, cert = db.session.get(CA, mine['id']), _certificate(kept)
        assert protocol_renewal_status(ca, cert)[1] == status
        assert protocol_renewal_status(ca, cert, windows=True)[1] == status
        refused = status == COMPROMISED_KEY
        assert renewal_withdrawn(ca, cert) == (COMPROMISED_KEY if refused else None)
        assert (est_presented.no_longer_acts(ca, cert) is not None) is refused


def test_a_bundle_brings_back_a_ca_and_the_certificate_it_had_revoked(app, auth_client):
    """The rows are built before the CA is stored, hence before its kept revocations are back."""
    key, name = _key(), f'Bundle CA {uuid.uuid4().hex[:8]}'
    cert = _ca_cert(name, key)
    ca = _import(auth_client, cert, key)
    leaves = [_issue(auth_client, ca['id'], ec.generate_private_key(ec.SECP256R1()), _name('bundle')) for _ in range(2)]
    with app.app_context():
        pems = [base64.b64decode(db.session.get(Certificate, leaf).crt).decode() for leaf in leaves]
        revoked, valid = (_certificate(leaf).serial_number for leaf in leaves)
    _revoke(auth_client, leaves[0], 'keyCompromise')
    for leaf in leaves:
        with app.app_context():
            db.session.delete(db.session.get(Certificate, leaf))
            db.session.commit()
    assert auth_client.delete(f"/api/v2/cas/{ca['id']}").status_code == 204
    with app.app_context():
        assert [k.serial_number for k in KeptRevocation.query] == [str(revoked)]
        before = db.session.query(db.func.max(AuditLog.id)).scalar()
    r = auth_client.post('/api/v2/import/execute', data=json.dumps(
        {'content': _pem(cert) + _key_pem(key) + ''.join(pems), 'options': {}}), content_type='application/json')
    assert r.status_code == 200, r.data[:300]
    with app.app_context():
        back = CA.query.filter_by(subject=cert.subject.rfc4514_string()).one()
        rows = {int(c.serial_number): (bool(c.revoked), c.revoke_reason) for c in Certificate.query.filter_by(caref=back.refid)}
        assert rows == {revoked: (True, 'keyCompromise'), valid: (False, None)}
        assert _entries(back.id) == {revoked} and KeptRevocation.query.count() == 0
        actions = [a.action for a in AuditLog.query.filter(AuditLog.id > before).order_by(AuditLog.id)]
        assert actions.count('import_certificate') == 2 and 'import_ca' in actions
        assert AuditService.verify_integrity()['valid'] is True


def test_an_approved_ca_takes_back_what_its_name_and_key_revoked_once_it_exists(
        app, auth_client, operator, create_ca, module):  # noqa: F811
    parent = create_ca(cn=f'Back parent {uuid.uuid4().hex[:8]}', pathLength=2)
    asked = {'commonName': f'Back sub {uuid.uuid4().hex[:8]}', 'hsm_key_id': module.id}
    r = _sub(auth_client, parent, **asked)
    assert r.status_code == 201, r.data[:300]
    first = r.get_json()['data']['id']
    leaf = _issue(auth_client, first, ec.generate_private_key(ec.SECP256R1()), _name('back'))
    _revoke(auth_client, leaf)
    with app.app_context():
        serial = _certificate(leaf).serial_number
        db.session.delete(db.session.get(Certificate, leaf))
        db.session.commit()
    assert auth_client.delete(f'/api/v2/cas/{first}').status_code == 204

    def kept():
        with app.app_context():
            return [k.serial_number for k in KeptRevocation.query]
    assert kept() == [str(serial)]
    with approval_policy(app, parent['id'], f'back-{uuid.uuid4().hex[:6]}') as policy_id:
        r = _sub(operator, parent, **asked)
        assert r.get_json()['data'].get('approval_required') is True, r.data[:300]
        approval_id = requests_of(app, policy_id)[0][0]
        assert auth_client.get(f'/api/v2/approvals/{approval_id}').status_code == 200
        assert kept() == [str(serial)]  # reading what would be signed takes nothing
        commit = db.session.commit

        def lost():
            if any(isinstance(row, CA) for row in db.session.new):
                db.session.flush()  # the CA took them back, in a transaction that never ends
                assert KeptRevocation.query.count() == 0
                raise RuntimeError('database gone')
            commit()
        with patch.object(db.session, 'commit', side_effect=lost):
            body = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
        assert body['certificate_issued'] is False and kept() == [str(serial)], body
        with app.app_context():
            assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
        body = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
        assert body['certificate_issued'] is True, body
        assert kept() == []
        with app.app_context():
            ca = db.session.get(CA, body['certificate']['ca_id'])
            assert RevokedSerial.query.filter_by(caref=ca.refid).one().serial_number == str(serial)
            assert _entries(ca.id) == {serial}


def test_an_approved_revocation_says_its_versions_its_key_and_that_no_client_learns_of_it(
        app, auth_client, operator, create_ca, module):  # noqa: F811
    """The module of the CA is down: the revocation stands, and one answer says all three."""
    from services.ca_service import CAService
    with app.app_context():
        ca = CAService.create_internal_ca(descr='Says', dn={'CN': f'Says {uuid.uuid4().hex[:8]}'}, hsm_key_id=module.id)
        ca.cdp_enabled = True
        db.session.commit()
        ca_id = ca.id
    r = auth_client.post('/api/v2/certificates', json={
        'cn': _name('says'), 'ca_id': ca_id, 'validity_days': 30, 'key_type': 'EC', 'curve': 'P-256'})
    assert r.status_code == 201, r.data[:300]
    cert_id = r.get_json()['data']['id']
    with app.app_context():
        old = _certificate(cert_id).serial_number
    assert auth_client.post(f'/api/v2/certificates/{cert_id}/renew', json={'old_certificate': 'keep'}).status_code == 200
    with app.app_context():
        private = serialization.load_pem_private_key(
            load_pem_bytes(db.session.get(Certificate, cert_id).prv, context='test'), None)
    twin = _issue(auth_client, create_ca(cn=f'Says twin {uuid.uuid4().hex[:8]}')['id'], private, _name('says-twin'))
    with approval_policy(app, ca_id, f'says-{uuid.uuid4().hex[:6]}', operations=['revocation']) as policy_id:
        r = operator.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'keyCompromise'})
        assert r.get_json()['data'].get('approval_required') is True, r.data[:300]
        approval_id = requests_of(app, policy_id)[0][0]
        Service.refuse_login = HsmConnectionError('10.0.0.1 down')
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={})
        assert r.status_code == 200, r.data[:300]
        data = r.get_json()['data']
        done = data['certificate']
        assert data['status'] == 'approved' and done['revoked'] is True, data
        assert done['previous_revoked'] == []  # no CRL, no OCSP answer says it either
        assert [row['serial_number'] for row in done['previous_unpublished']] == [str(old)]
        assert [row['id'] for row in done['same_key_certificates']['certificates']] == [twin]
        assert (done['revocation_publication']['status'], done['revocation_publication']['cause']) == (
            'pending', 'hsm_unreachable')
        assert '10.0.0.1' not in r.get_data(as_text=True)
        with app.app_context():
            assert db.session.get(ApprovalRequest, approval_id).status == 'approved'
            rows = Certificate.query.filter((Certificate.id == cert_id) | (Certificate.version_of_id == cert_id))
            assert [bool(row.revoked) for row in rows] == [True, True]

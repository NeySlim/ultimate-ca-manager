"""An action that works without a body refuses one it cannot read: it is never decided, signed or
installed on defaults while the caller's reason or options are lost (#520)."""
import uuid
from datetime import timedelta

import pytest

from models import db, Certificate, KeyRecoveryRequest
from models.policy import ApprovalRequest
from models.scep import SCEPRequest
from models.truststore import TrustedCertificate
from utils.datetime_utils import utc_now
from utils.json_body import optional_json_object, optional_json_text

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

JSON = 'application/json'
UNREADABLE = [('{"note": "vu", ', JSON), ('{"note": "vu"}', 'text/plain'), ('note=vu', 'application/x-www-form-urlencoded'),
              (b'\xff\xfe', JSON), ('["x"]', JSON), ('"x"', JSON), ('0', JSON), ('[]', JSON)]


@pytest.mark.parametrize('body, kind', UNREADABLE)
def test_a_body_that_is_no_json_object_is_refused(app, body, kind):
    with app.test_request_context('/', method='POST', data=body, content_type=kind):
        data, refused = optional_json_object()
        assert data is None and refused[1] == 400


@pytest.mark.parametrize('body, kind', [(None, None), ('', JSON), ('  ', JSON), ('null', JSON), ('{}', JSON)])
def test_no_body_is_an_empty_one(app, body, kind):
    with app.test_request_context('/', method='POST', data=body, content_type=kind):
        assert optional_json_object() == ({}, None)
        assert optional_json_text('note') == ('', None)


@pytest.fixture
def rows(app):
    """A pending approval and a pending SCEP request, removed after the test."""
    with app.app_context():
        approval = ApprovalRequest(request_type='certificate', status='pending', required_approvals=2,
                                   expires_at=utc_now() + timedelta(days=1))
        scep = SCEPRequest(transaction_id=uuid.uuid4().hex, csr='AA==', status='pending', subject='CN=body')
        db.session.add_all([approval, scep])
        db.session.commit()
        ids = {'approval': approval.id, 'scep': scep.id}
    yield ids
    with app.app_context():
        ApprovalRequest.query.filter_by(id=ids['approval']).delete()
        SCEPRequest.query.filter_by(id=ids['scep']).delete()
        db.session.commit()


def _refused(client, url, method='post'):
    r = getattr(client, method)(url, data='{"reason": "vu", ', content_type=JSON)
    assert r.status_code == 400, r.data
    assert r.get_json()['message'] == 'Invalid JSON body'


@pytest.mark.parametrize('decision', ['approve', 'reject'])
def test_an_approval_and_a_scep_request_stay_pending(app, auth_client, rows, decision):
    _refused(auth_client, f"/api/v2/approvals/{rows['approval']}/{decision}")
    _refused(auth_client, f"/api/v2/scep/{rows['scep']}/{decision}")
    with app.app_context():
        approval = db.session.get(ApprovalRequest, rows['approval'])
        assert (approval.status, approval.get_approvals()) == ('pending', [])
        assert db.session.get(SCEPRequest, rows['scep']).status == 'pending'


def test_a_scep_rejection_without_a_body_keeps_the_default_reason(app, auth_client, rows):
    r = auth_client.post(f"/api/v2/scep/{rows['scep']}/reject")
    assert r.status_code == 200, r.data
    with app.app_context():
        req = db.session.get(SCEPRequest, rows['scep'])
        assert (req.status, req.rejection_reason) == ('rejected', 'Rejected by admin')


@pytest.mark.parametrize('decision', ['approve', 'reject'])
def test_a_key_recovery_stays_pending(app, auth_client, create_cert, monkeypatch, decision):
    monkeypatch.setenv('KEY_RECOVERY_DUAL_CONTROL', 'false')
    cert = create_cert(cn=f'body-{decision}.example.test')
    _refused(auth_client, f"/api/v2/certificates/{cert['id']}/key-recovery")
    r = auth_client.post(f"/api/v2/certificates/{cert['id']}/key-recovery", json={'reason': 'lost laptop'})
    rid = r.get_json()['data']['id']
    _refused(auth_client, f'/api/v2/key-recovery/{rid}/{decision}')
    with app.app_context():
        assert db.session.get(KeyRecoveryRequest, rid).status == 'pending'


def test_a_certificate_is_not_renewed_on_the_default_duration(app, auth_client, create_cert):
    cert_id = create_cert(cn='body-renew.example.test')['id']
    with app.app_context():
        before = db.session.get(Certificate, cert_id).crt
    _refused(auth_client, f'/api/v2/certificates/{cert_id}/renew')
    with app.app_context():
        assert db.session.get(Certificate, cert_id).crt == before


def test_a_ca_is_neither_reissued_nor_trusted(app, auth_client, create_ca):
    ca = create_ca(cn='body-ca.example.test')
    with app.app_context():
        before = TrustedCertificate.query.count()
    _refused(auth_client, f"/api/v2/cas/{ca['id']}/reissue-same-key")
    _refused(auth_client, f"/api/v2/truststore/add-from-ca/{ca['refid']}")
    with app.app_context():
        assert TrustedCertificate.query.count() == before


def test_an_ssh_host_is_not_revoked(auth_client):
    _refused(auth_client, '/api/v2/ssh/hosts/999999/revoke')  # read before the host is looked up


def test_no_update_and_no_maintenance_start(auth_client, monkeypatch):
    import api.v2.system.maintenance as maintenance
    import services.updates as updates

    def never(*args, **kw):
        raise AssertionError('started on an unreadable body')
    monkeypatch.setattr(updates, 'is_container_install', lambda: False)
    monkeypatch.setattr(updates, 'check_for_updates', never)
    _refused(auth_client, '/api/v2/system/updates/install')
    monkeypatch.setattr(maintenance, 'ha_enabled', lambda: True)
    monkeypatch.setattr(maintenance.cm, 'begin_manual', never)
    _refused(auth_client, '/api/v2/system/maintenance')


def test_a_ca_signs_no_csr_with_another_digest(auth_client, create_ca):
    ca = create_ca(cn='body-csr.example.test')
    _refused(auth_client, f"/api/v2/cas/{ca['id']}/renew-csr")


@pytest.mark.parametrize('method, url', [
    ('post', '/api/v2/audit/verify'), ('post', '/api/v2/discovery/bulk-resolve-dns'),
    ('post', '/api/v2/reports/pdf/generate'), ('post', '/api/v2/reports/send-test'),
    ('put', '/api/v2/reports/schedule'), ('patch', '/api/v2/settings/auto-renewal')])
def test_no_job_no_report_and_no_silent_success(auth_client, monkeypatch, method, url):
    from services import jobs

    def never(*args, **kw):
        raise AssertionError('started on an unreadable body')
    monkeypatch.setattr(jobs, 'start_job', never)
    _refused(auth_client, url, method)


def test_a_microsoft_ca_is_neither_synced_nor_tested(app, auth_client, monkeypatch):
    from models import MicrosoftCA
    from services.msca_service import MicrosoftCAService
    with app.app_context():
        row = MicrosoftCA(name=f'body-{uuid.uuid4().hex[:8]}', server='ca.example.test', ca_name='Body', auth_method='basic')
        db.session.add(row)
        db.session.commit()
        rid = row.id
    try:
        monkeypatch.setattr(MicrosoftCAService, 'admin_channel_available', lambda *a: True)
        _refused(auth_client, f'/api/v2/microsoft-cas/{rid}/inventory-sync')
        _refused(auth_client, f'/api/v2/microsoft-cas/{rid}/admin-channel/test')
        _refused(auth_client, f'/api/v2/microsoft-cas/{rid}/test')
    finally:
        with app.app_context():
            db.session.delete(db.session.get(MicrosoftCA, rid))
            db.session.commit()


def test_an_api_key_is_not_said_renamed(app, auth_client):
    from models import User
    from models.api_key import APIKey
    with app.app_context():
        key = APIKey(user_id=User.query.filter_by(username='admin').one().id, name='body-key',
                     key_hash=uuid.uuid4().hex, permissions='[]', is_active=True)
        db.session.add(key)
        db.session.commit()
        kid = key.id
    try:
        _refused(auth_client, f'/api/v2/account/apikeys/{kid}', 'patch')
    finally:
        with app.app_context():
            APIKey.query.filter_by(id=kid).delete()
            db.session.commit()


def test_no_dns_update_key_is_created(app, auth_client):
    from models import AcmeClientAccount
    from models.acme_dns_update import AcmeDnsUpdateKey
    with app.app_context():
        row = AcmeClientAccount(label=f'body-{uuid.uuid4().hex[:8]}', directory_url='https://ca.example.test/dir',
                                email='body@example.test', proxy_enabled=True)
        db.session.add(row)
        db.session.commit()
        rid, before = row.id, AcmeDnsUpdateKey.query.count()
    try:
        _refused(auth_client, f'/api/v2/acme/client/accounts/{rid}/dns-update-keys')
        with app.app_context():
            assert AcmeDnsUpdateKey.query.count() == before
    finally:
        with app.app_context():
            db.session.delete(db.session.get(AcmeClientAccount, rid))
            db.session.commit()

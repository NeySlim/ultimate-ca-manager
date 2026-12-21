"""A certificate issued by an approval (source 'approval') renews automatically once the
administrator selects that source (#510); the default sources leave it alone. An
issuance-only policy holds the scheduler's renewal of it. Runs on PostgreSQL too through
UCM_TEST_APP_PG_URL."""
import json
from datetime import timedelta

import pytest

from models import Certificate, SystemConfig, db
from models.policy import ApprovalRequest, CertificatePolicy
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates', 'drop_new_config_rows')

URL = '/api/v2/settings/auto-renewal'


def _json(client, method, url, payload=None):
    return getattr(client, method)(url, data=json.dumps(payload or {}), content_type='application/json')


@pytest.fixture
def renewal_config(app):
    """The stored auto-renewal configuration, put back after the test."""
    from services.auto_renewal_service import AutoRenewalService
    with app.app_context():
        previous = dict(AutoRenewalService.get_renewal_config())
    yield
    with app.app_context():
        AutoRenewalService.set_renewal_config(previous)


def _approved_certificate(app, auth_client, create_ca, create_user, name):
    """Issued by an operator under an issuance-only policy, then approved: (policy id, certificate id)."""
    ca = create_ca(cn=f'{name} CA')
    with app.app_context():
        pol = CertificatePolicy(name=f'{name}-{ca["id"]}', ca_id=ca['id'], requires_approval=True,
                                min_approvers=1, is_active=True, priority=100)
        pol.set_rules({})
        pol.set_operations(['issuance'])
        db.session.add(pol)
        db.session.commit()
        pid = pol.id
    user = create_user(role='operator')
    operator = app.test_client()
    assert _json(operator, 'post', '/api/v2/auth/login',
                 {'username': user['username'], 'password': 'TestPass123!'}).status_code == 200
    r = _json(operator, 'post', '/api/v2/certificates',
              {'cn': f'{name}.example.test', 'ca_id': ca['id'], 'validity_days': 30})
    assert r.status_code == 200 and r.get_json()['data'].get('approval_id'), r.get_json()
    approval_id = r.get_json()['data']['approval_id']
    r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve', {'comment': 'ok'})
    assert r.status_code == 200 and r.get_json()['data']['certificate_issued'] is True, r.get_json()
    with app.app_context():
        cert_id = db.session.get(ApprovalRequest, approval_id).certificate_id
        cert = db.session.get(Certificate, cert_id)
        assert cert.source == 'approval' and cert.prv
        # In the last third of a 90-day lifetime, 10 days left
        now = utc_now()
        cert.valid_from, cert.valid_to = now - timedelta(days=80), now + timedelta(days=10)
        db.session.commit()
    return pid, cert_id


def _drop_policy(app, pid):
    with app.app_context():
        for ap in ApprovalRequest.query.filter_by(policy_id=pid).all():
            db.session.delete(ap)
        db.session.commit()


def test_the_setting_accepts_and_stores_approval(app, auth_client, renewal_config):
    r = _json(auth_client, 'patch', URL, {'renewal_sources': ['manual', 'approval']})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['data']['renewal_sources'] == ['manual', 'approval']
    assert auth_client.get(URL).get_json()['data']['renewal_sources'] == ['manual', 'approval']
    with app.app_context():
        stored = SystemConfig.query.filter_by(key='auto_renewal_sources').one().value
        assert json.loads(stored) == ['manual', 'approval']


def test_the_default_sources_leave_approval_out(app, auth_client, renewal_config):
    """Selecting it is the administrator's choice: an unset setting does not renew approved certificates."""
    with app.app_context():
        SystemConfig.query.filter_by(key='auto_renewal_sources').delete()
        db.session.commit()
    assert auth_client.get(URL).get_json()['data']['renewal_sources'] == ['manual', 'scep', 'acme', 'est']


def test_an_approved_certificate_renews_when_its_source_is_selected(
        app, auth_client, create_ca, create_user, renewal_config, monkeypatch):
    """The ticket's scenario: approval required for issuance only; once 'approval' is a
    renewal source the scheduler renews the certificate without a new approval."""
    from services.auto_renewal_service import AutoRenewalService
    pid, cert_id = _approved_certificate(app, auth_client, create_ca, create_user, 'arsrc-sched')
    try:
        r = _json(auth_client, 'patch', URL, {'enabled': True, 'days_before_expiry': 30, 'renewal_sources': ['manual']})
        assert r.status_code == 200
        with app.app_context():
            assert cert_id not in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
            config = AutoRenewalService.get_renewal_config()
            assert AutoRenewalService.waiting_certificates(config)['source_excluded'] >= 1

        r = _json(auth_client, 'patch', URL, {'renewal_sources': ['manual', 'approval']})
        assert r.status_code == 200
        with app.app_context():
            picked = [c for c in AutoRenewalService.get_certificates_for_renewal() if c.id == cert_id]
            assert len(picked) == 1
            before = db.session.get(Certificate, cert_id).serial_number
            # This certificate only: rows other files left in the window are not this test's
            monkeypatch.setattr(AutoRenewalService, 'get_certificates_for_renewal', staticmethod(lambda: picked))
            stats = AutoRenewalService.run_auto_renewal()
            assert stats['renewed'] == 1 and stats['queued'] == 0, stats
            db.session.expire_all()
            assert db.session.get(Certificate, cert_id).serial_number != before
            assert ApprovalRequest.query.filter_by(policy_id=pid, status='pending').count() == 0
    finally:
        _drop_policy(app, pid)

"""Every date and time a GET of the API sends names its zone ('Z' or an offset): a browser reads
'2026-12-01T10:00:00' as its own local time (tests/iso_dates.py). Each argument-free GET route is
read over rows that hold each kind of time the routes once sent without zone."""
import json
from datetime import timedelta

import pytest

from models import db
from tests.iso_dates import naive_times
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

TS_OID = '1.3.6.1.5.5.7.3.8'
# Reads GitHub's releases: no network in a test
OFFLINE = {'/api/v2/system/updates/check'}


@pytest.fixture
def rows(app, auth_client, create_cert):
    """A Windows profile, an ACME client account, a decided key recovery, a vote on an approval,
    a time-stamping candidate and a revoked dedicated signer: one row per corrected time."""
    from models import (AcmeClientAccount, Certificate, KeyRecoveryRequest, SystemConfig,
                        WindowsEnrollmentProfile)
    from models.policy import ApprovalRequest
    from services.tsa_service import SIGNER_CONFIG_KEY
    create_cert(cn='zone-tsa-candidate', extra_ekus=[TS_OID])
    signer = create_cert(cn='zone-revoked-signer', extra_ekus=[TS_OID])
    now = utc_now()
    with app.app_context():
        record = db.session.get(Certificate, signer['id'])
        record.revoked = True
        config = SystemConfig.query.filter_by(key=SIGNER_CONFIG_KEY).first()
        if config is None:
            config = SystemConfig(key=SIGNER_CONFIG_KEY)
            db.session.add(config)
        previous_signer, config.value = config.value, record.refid
        profile = WindowsEnrollmentProfile(name='zone-profile', created_at=now, updated_at=now)
        account = AcmeClientAccount(directory_url='https://acme.zone.example/directory', label='zone',
                                    email='zone@example.com')
        recovery = KeyRecoveryRequest(cert_id=signer['id'], cert_cn='zone', reason='zone', status='rejected',
                                      requested_by='admin', requested_at=now, decided_by='admin', decided_at=now)
        approval = ApprovalRequest(request_type='certificate', requester_id=1, status='pending',
                                   required_approvals=2, expires_at=now + timedelta(days=1))
        approval.add_approval(user_id=1, username='admin', action='approve')
        db.session.add_all([profile, account, recovery, approval])
        db.session.commit()
        ids = (profile.id, account.id, recovery.id, approval.id)
    yield
    with app.app_context():
        WindowsEnrollmentProfile.query.filter_by(id=ids[0]).delete()
        AcmeClientAccount.query.filter_by(id=ids[1]).delete()
        KeyRecoveryRequest.query.filter_by(id=ids[2]).delete()
        ApprovalRequest.query.filter_by(id=ids[3]).delete()
        SystemConfig.query.filter_by(key=SIGNER_CONFIG_KEY).update({'value': previous_signer})
        db.session.commit()


def _get_routes(app):
    with app.app_context():
        return sorted({r.rule for r in app.url_map.iter_rules()
                       if 'GET' in r.methods and r.rule.startswith('/api/v2/') and not r.arguments} - OFFLINE)


def test_every_time_a_get_route_sends_names_its_zone(app, auth_client, rows):
    naive = {}
    for rule in _get_routes(app):
        r = auth_client.get(rule)
        body = r.get_json(silent=True) if r.is_json else None
        found = naive_times(body) if body is not None else []
        if found:
            naive[rule] = found[:3]
    assert naive == {}, json.dumps(naive, indent=1)


def test_the_seeded_times_are_read(auth_client, rows):
    """The rows reach the routes the corrected times leave by: the sweep above has something to read."""
    def data(url):
        return auth_client.get(url).get_json()['data']
    assert any(p['name'] == 'zone-profile' and p['created_at'] for p in data('/api/v2/windows-profiles'))
    assert any(a['label'] == 'zone' and a['created_at'] for a in data('/api/v2/acme/client/accounts'))
    assert any(r['cert_cn'] == 'zone' and r['decided_at'] for r in data('/api/v2/key-recovery')['requests'])
    assert any(v['timestamp'] for a in data('/api/v2/approvals') for v in a['approvals'])
    assert any(c['valid_to'] for c in data('/api/v2/tsa/signer-candidates'))
    assert data('/api/v2/tsa/config')['signer']['not_after']
    assert data('/api/v2/dashboard/activity')['activity'][0]['timestamp']

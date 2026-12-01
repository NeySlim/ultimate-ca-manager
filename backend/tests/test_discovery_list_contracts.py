"""The answers the discovery page's mocks are built on: the certificates found, their counts and
the scan runs, each in its { items, total } page (contracts/api/discovery_*.json)."""
import uuid
from datetime import timedelta

import pytest

from models import DiscoveredCertificate, ScanProfile, ScanRun, db
from tests.api_contract import assert_contract
from utils.datetime_utils import utc_now


@pytest.fixture
def profile(app):
    now = utc_now()
    with app.app_context():
        p = ScanProfile(name=f'Lab sweep {uuid.uuid4().hex[:6]}', targets='["192.0.2.0/24"]')
        db.session.add(p)
        db.session.flush()
        found = DiscoveredCertificate(
            target='192.0.2.10', port=443, scan_profile_id=p.id, status='unmanaged', sni_hostname='probe.example.net',
            subject='CN=probe.example.net', issuer='CN=Probe CA', serial_number='0a1b2c',
            not_before=now - timedelta(days=30), not_after=now + timedelta(days=20),
            fingerprint_sha256=uuid.uuid4().hex * 2, dns_hostname='web1.example.net',
            san_dns_names='["probe.example.net"]', san_ip_addresses='["192.0.2.10"]')
        run = ScanRun(scan_profile_id=p.id, started_at=now - timedelta(minutes=2), completed_at=now,
                      status='completed', total_targets=254, targets_scanned=254, certs_found=1, new_certs=1,
                      triggered_by='manual', triggered_by_user='admin')
        db.session.add_all([found, run])
        db.session.commit()
        ids = {'profile': p.id, 'found': found.id, 'run': run.id}
    yield ids
    with app.app_context():
        DiscoveredCertificate.query.filter_by(id=ids['found']).delete()
        ScanRun.query.filter_by(id=ids['run']).delete()
        ScanProfile.query.filter_by(id=ids['profile']).delete()
        db.session.commit()


def _data(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_the_certificates_found_are_a_page_of_items(auth_client, profile):
    data = _data(auth_client, f"/api/v2/discovery?profile_id={profile['profile']}")
    assert [i['id'] for i in data['items']] == [profile['found']] and data['total'] == 1
    assert_contract('discovery_list', data)


def test_the_counts_name_expired_and_expiring_soon(auth_client, profile):
    data = _data(auth_client, f"/api/v2/discovery/stats?profile_id={profile['profile']}")
    assert data == {'total': 1, 'managed': 0, 'unmanaged': 1, 'expired': 0, 'expiring_soon': 1, 'errors': 0}
    assert_contract('discovery_stats', data)


def test_the_runs_are_a_page_of_items(auth_client, profile):
    data = _data(auth_client, f"/api/v2/discovery/runs?profile_id={profile['profile']}")
    assert [i['id'] for i in data['items']] == [profile['run']] and data['total'] == 1
    assert_contract('discovery_runs', data)

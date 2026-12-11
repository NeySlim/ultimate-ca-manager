"""A certificate without expiry (notAfter 9999-12-31T23:59:59Z, #497) reads as such everywhere on the
server, and no scheduled job, alert, renewal or ARI window overflows on a row at 9999."""
import uuid
from datetime import datetime, timedelta

import pytest

from models import CA, Certificate, db
from utils.days_remaining import days_remaining, has_expired
from utils.validity import NO_EXPIRY_NOT_AFTER

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


@pytest.fixture
def forever(app, auth_client):
    """A root and a leaf without expiry, with its key (the scheduler's renewal candidates)."""
    root = auth_client.post('/api/v2/cas', json={
        'type': 'root', 'commonName': f'NE disp {uuid.uuid4().hex[:6]}', 'keyAlgo': 'EC', 'keySize': 256,
        'no_expiry': True})
    assert root.status_code == 201, root.get_json()
    cn = f'ne-{uuid.uuid4().hex[:8]}.example.test'
    leaf = auth_client.post('/api/v2/certificates', json={
        'cn': cn, 'ca_id': root.get_json()['data']['id'], 'san_dns': [cn], 'no_expiry': True})
    assert leaf.status_code == 201, leaf.get_json()
    return root.get_json()['data'], leaf.get_json()['data']


def test_days_remaining_says_nothing_and_it_never_expired():
    assert days_remaining(NO_EXPIRY_NOT_AFTER) is None and has_expired(NO_EXPIRY_NOT_AFTER) is False
    assert days_remaining(NO_EXPIRY_NOT_AFTER - timedelta(days=1)) > 2_000_000


def test_the_api_says_no_expiry(auth_client, forever):
    root, leaf = forever
    got = auth_client.get(f'/api/v2/certificates/{leaf["id"]}').get_json()['data']
    assert got['no_expiry'] is True and got['days_remaining'] is None
    assert got['valid_to'].startswith('9999-12-31T23:59:59') and got['status'] == 'valid'
    assert auth_client.get(f'/api/v2/cas/{root["id"]}').get_json()['data']['no_expiry'] is True


def test_scheduled_jobs_and_alerts_take_the_row(app, forever):
    _root, leaf = forever
    from services.auto_renewal_service import AutoRenewalService
    from services.expiry_alert_service import get_expiring_certificates
    from services.notification import NotificationService
    from services.reporting.formatters import collect_report_data
    with app.app_context():
        NotificationService.check_expiring_certificates()
        assert leaf['id'] not in [c['id'] for c in get_expiring_certificates(days=3650)]
        assert leaf['id'] not in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]
        AutoRenewalService.waiting_certificates(AutoRenewalService.get_renewal_config())
        data = collect_report_data()
        assert leaf['id'] not in [c.id for c in data['expiring_30']]


def test_ari_suggests_a_window_inside_9999(app, forever):
    _root, leaf = forever
    from services.acme.ari import build_renewal_info
    with app.app_context():
        info = build_renewal_info(db.session.get(Certificate, leaf['id']))
    start, end = (datetime.fromisoformat(info['suggestedWindow'][k].rstrip('Z')) for k in ('start', 'end'))
    assert start < end <= NO_EXPIRY_NOT_AFTER


@pytest.mark.parametrize('url', ['/api/v2/dashboard/stats', '/api/v2/dashboard/expiring-certs',
                                 '/api/v2/dashboard/system-status', '/api/v2/stats/overview',
                                 '/api/v2/certificates?per_page=100', '/api/v2/cas'])
def test_the_screens_load(auth_client, forever, url):
    assert auth_client.get(url).status_code == 200


def test_the_csv_inventory_says_no_expiry(app, forever):
    _root, leaf = forever
    from services.report_service import ReportService
    with app.app_context():
        report = ReportService.generate_report('certificate_inventory', {'format': 'csv'})
    import csv
    import io
    rows = {r['id']: r for r in csv.DictReader(io.StringIO(report['content']))}
    assert rows[str(leaf['id'])]['valid_to'] == 'No expiry'

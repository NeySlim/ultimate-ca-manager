"""The figures the overview reads beside the cards: the pending requests, revoked and SSH
certificates of /dashboard/stats, and the revocations per UTC day of /dashboard/certificate-trend."""
import json
import uuid

import pytest

from tests.api_contract import assert_contract
from tests.conftest import get_json
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _get(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return get_json(r)['data']


@pytest.fixture(scope='module')
def revoked_today(auth_client, create_ca, create_cert):
    ca = create_ca(cn=f'trend-{uuid.uuid4().hex[:6]} CA')
    cert = create_cert(cn=f'trend-{uuid.uuid4().hex[:6]}.example.com', ca_id=ca['id'])
    before = _get(auth_client, '/api/v2/dashboard/certificate-trend?days=7')['trend'][-1]['revoked']
    r = auth_client.post(f"/api/v2/certificates/{cert['id']}/revoke", data=json.dumps({'reason': 'superseded'}),
                         content_type='application/json')
    assert r.status_code == 200, r.data
    return before


def test_a_revocation_counts_on_its_utc_day(auth_client, revoked_today):
    trend = _get(auth_client, '/api/v2/dashboard/certificate-trend?days=7')['trend']
    assert len(trend) == 7 and trend[-1]['date'] == utc_now().date().isoformat()
    assert trend[-1]['revoked'] == revoked_today + 1


def test_the_stats_give_the_three_figures_the_strip_shows(auth_client, revoked_today):
    stats = _get(auth_client, '/api/v2/dashboard/stats')
    assert stats['revoked'] >= 1
    assert all(isinstance(stats[k], int) for k in ('pending_csrs', 'revoked', 'ssh_certificates', 'ssh_cas'))


def test_the_mocks_answers_of_the_overview_routes_are_the_servers(auth_client, revoked_today):
    assert_contract('dashboard_stats', _get(auth_client, '/api/v2/dashboard/stats'))
    assert_contract('dashboard_certificate_trend', _get(auth_client, '/api/v2/dashboard/certificate-trend?days=7'))


def test_a_failed_trend_is_an_error_never_a_quiet_window(auth_client, monkeypatch):
    """The Revocations card would read an empty trend as no revocation: a failure answers 500."""
    from api.v2 import dashboard

    def broken(column):
        raise RuntimeError('database gone')
    monkeypatch.setattr(dashboard, 'utc_day', broken)
    r = auth_client.get('/api/v2/dashboard/certificate-trend?days=7')
    assert r.status_code == 500, r.data
    assert 'trend' not in (get_json(r).get('data') or {})

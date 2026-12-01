"""The discovery views « Expired » and « Expiring within 30 days »: the list and the export narrowed
by the server to exactly what GET /discovery/stats counts (scan errors left out)."""
import json
import uuid
from datetime import timedelta

import pytest

from models import db, DiscoveredCertificate, ScanProfile
from tests.api_contract import assert_contract
from tests.conftest import get_json
from utils.datetime_utils import utc_now


@pytest.fixture
def found(app):
    tag = uuid.uuid4().hex[:8]
    now = utc_now().replace(microsecond=0)
    with app.app_context():
        profile = ScanProfile(name=f'expiry-{tag}', targets='["example.test"]')
        db.session.add(profile)
        db.session.commit()
        rows = {}
        for name, status, not_after in [
            ('expired', 'managed', now - timedelta(days=3)),
            ('soon', 'unmanaged', now + timedelta(days=10)),
            ('later', 'unmanaged', now + timedelta(days=200)),
            # A scan error is neither expired nor expiring, whatever date it kept
            ('error', 'error', now - timedelta(days=5)),
        ]:
            row = DiscoveredCertificate(
                target=f'{name}-{tag}.example.test', port=443, scan_profile_id=profile.id, status=status,
                subject=f'CN={name}-{tag}', issuer='CN=Issuer', serial_number=uuid.uuid4().hex[:16],
                not_before=now - timedelta(days=400), not_after=not_after,
                fingerprint_sha256=uuid.uuid4().hex * 2,
                scan_error='Connection refused' if status == 'error' else None)
            db.session.add(row)
            rows[name] = row
        db.session.commit()
        info = {'tag': tag, 'profile': profile.id, 'ids': {k: r.id for k, r in rows.items()}}
    yield info
    with app.app_context():
        DiscoveredCertificate.query.filter(DiscoveredCertificate.id.in_(info['ids'].values())).delete(
            synchronize_session=False)
        ScanProfile.query.filter_by(id=info['profile']).delete(synchronize_session=False)
        db.session.commit()


def _list(client, query):
    r = client.get(f'/api/v2/discovery?{query}')
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def _stats(client, profile):
    r = client.get(f'/api/v2/discovery/stats?profile_id={profile}')
    assert r.status_code == 200, r.data
    return get_json(r)['data']


@pytest.mark.parametrize('view,count,name', [('expired', 'expired', 'expired'), ('expiring', 'expiring_soon', 'soon')])
def test_a_view_lists_exactly_what_its_counter_counts(auth_client, found, view, count, name):
    stats = _stats(auth_client, found['profile'])
    page = _list(auth_client, f"profile_id={found['profile']}&expiry={view}")
    assert [i['id'] for i in page['items']] == [found['ids'][name]]
    assert page['total'] == stats[count] == 1


def test_the_export_follows_the_view(auth_client, found):
    r = auth_client.get(f"/api/v2/discovery/export?format=json&profile_id={found['profile']}&expiry=expired")
    assert r.status_code == 200, r.data
    assert [row['id'] for row in json.loads(r.data)] == [found['ids']['expired']]
    r = auth_client.get(f"/api/v2/discovery/export?format=csv&profile_id={found['profile']}&expiry=expiring")
    assert r.status_code == 200
    assert f"soon-{found['tag']}" in r.get_data(as_text=True)
    assert f"later-{found['tag']}" not in r.get_data(as_text=True)


def test_the_view_narrows_the_search_and_the_state_too(auth_client, found):
    page = _list(auth_client, f"search={found['tag']}&status=unmanaged&expiry=expiring")
    assert [i['id'] for i in page['items']] == [found['ids']['soon']]
    assert _list(auth_client, f"search={found['tag']}&status=managed&expiry=expiring")['total'] == 0


@pytest.mark.parametrize('route', ['/api/v2/discovery', '/api/v2/discovery/export'])
def test_an_unknown_view_is_refused(auth_client, route):
    r = auth_client.get(f'{route}?expiry=soonish')
    assert r.status_code == 400


def test_the_mocks_answers_of_the_discovery_routes_are_the_servers(auth_client, found):
    assert_contract('discovery_stats', _stats(auth_client, found['profile']))
    assert_contract('discovery_list_expired', _list(auth_client, f"profile_id={found['profile']}&expiry=expired"))

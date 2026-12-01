"""The certificates found are searched by their reverse DNS and SNI names too (#461)."""
import json
import uuid

import pytest

from models import db, DiscoveredCertificate


@pytest.fixture
def named(app):
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        rows = [
            DiscoveredCertificate(target='192.0.2.10', port=443, status='unmanaged',
                                  subject=f'CN=a-{tag}', dns_hostname=f'web-{tag}.example.test',
                                  fingerprint_sha256=uuid.uuid4().hex * 2),
            DiscoveredCertificate(target='192.0.2.11', port=443, status='unmanaged',
                                  subject=f'CN=b-{tag}', sni_hostname=f'api-{tag}.example.test',
                                  fingerprint_sha256=uuid.uuid4().hex * 2),
            DiscoveredCertificate(target='192.0.2.12', port=443, status='unmanaged',
                                  subject=f'CN=c-{tag}', fingerprint_sha256=uuid.uuid4().hex * 2),
        ]
        db.session.add_all(rows)
        db.session.commit()
        ids = [r.id for r in rows]
    yield {'tag': tag, 'ids': ids}
    with app.app_context():
        DiscoveredCertificate.query.filter(DiscoveredCertificate.id.in_(ids)).delete(
            synchronize_session=False)
        db.session.commit()


def _listed(client, search):
    r = client.get(f'/api/v2/discovery?search={search}&limit=50')
    assert r.status_code == 200, r.data
    return r.get_json()['data']['items']


def test_search_finds_the_reverse_dns_name(auth_client, named):
    items = _listed(auth_client, f"web-{named['tag']}")
    assert [i['subject'] for i in items] == [f"CN=a-{named['tag']}"]
    assert items[0]['dns_hostname'] == f"web-{named['tag']}.example.test"


def test_search_finds_the_sni_name(auth_client, named):
    items = _listed(auth_client, f"api-{named['tag']}")
    assert [i['subject'] for i in items] == [f"CN=b-{named['tag']}"]


def test_the_export_follows_a_search_by_name(auth_client, named):
    r = auth_client.get(f"/api/v2/discovery/export?format=json&search=web-{named['tag']}")
    assert r.status_code == 200
    rows = json.loads(r.data)
    assert [x['dns_hostname'] for x in rows] == [f"web-{named['tag']}.example.test"]
    r = auth_client.get(f"/api/v2/discovery/export?format=csv&search=web-{named['tag']}")
    assert f"web-{named['tag']}.example.test" in r.get_data(as_text=True)

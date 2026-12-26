"""PUT /system/audit/syslog changes what it is given: a key left out keeps its stored value."""
import pytest

from models import SystemConfig, db
from services.syslog_service import syslog_forwarder

URL = '/api/v2/system/audit/syslog'
FULL = {'enabled': False, 'host': 'logs.example.com', 'port': 6514, 'protocol': 'tcp', 'tls': True,
        'tls_verify': False, 'framing': 'octet', 'categories': ['certificate', 'ca']}


@pytest.fixture
def stored(app, auth_client):
    """A full forwarding stored, off so that nothing is sent; the rows and the forwarder put back after."""
    keys = SystemConfig.key.like('syslog_%')
    with app.app_context():
        rows = {r.key: r.value for r in SystemConfig.query.filter(keys)}
    kept = dict(syslog_forwarder.__dict__)
    assert auth_client.put(URL, json=FULL).status_code == 200
    yield
    with app.app_context():
        for row in SystemConfig.query.filter(keys):
            if row.key in rows:
                row.value = rows[row.key]
            else:
                db.session.delete(row)
        db.session.commit()
    syslog_forwarder._close()
    syslog_forwarder.__dict__.clear()
    syslog_forwarder.__dict__.update(kept)


@pytest.mark.parametrize('change', [
    {'categories': ['user']}, {'port': 1514}, {'tls_verify': True}, {'host': 'other.example.com'}, {'framing': 'line'},
])
def test_only_what_is_given_changes(auth_client, stored, change):
    r = auth_client.put(URL, json=change)
    assert r.status_code == 200, r.get_json()
    assert auth_client.get(URL).get_json()['data'] == {**FULL, **change}


def test_the_stored_values_are_merged_not_those_of_a_late_process(app, auth_client, stored):
    # Another process saved: this one's forwarder still holds the former target
    with app.app_context():
        SystemConfig.query.filter_by(key='syslog_host').one().value = 'moved.example.com'
        db.session.commit()
    data = auth_client.put(URL, json={'tls_verify': True}).get_json()['data']
    assert (data['host'], data['tls_verify']) == ('moved.example.com', True)


def test_the_merged_whole_is_checked(auth_client, stored):
    assert auth_client.put(URL, json={'host': ''}).status_code == 200
    refused = auth_client.put(URL, json={'enabled': True})
    assert refused.status_code == 400 and 'Host is required' in refused.get_json()['message']
    assert auth_client.get(URL).get_json()['data']['enabled'] is False


def test_another_transport_takes_its_own_framing_unless_told(auth_client, stored):
    """RFC 5425 §4.3: octet counting over TLS; a framing kept from a former transport would not be it."""
    assert auth_client.put(URL, json={'tls': False}).get_json()['data']['framing'] == 'line'
    assert auth_client.put(URL, json={'tls': True}).get_json()['data']['framing'] == 'octet'
    assert auth_client.put(URL, json={'tls': False, 'framing': 'octet'}).get_json()['data']['framing'] == 'octet'


@pytest.mark.parametrize('body', [
    {'port': None}, {'port': 'abc'}, {'port': True}, {'tls_verify': None}, {'tls': None}, {'enabled': None},
    {'tls_verify': 'false'}, {'protocol': None}, {'host': 5}, {'categories': 'ca'}, {'categories': [1]}, [1],
    {'enabled': 0}, {'tls': 1}, {'port': 514.0}, {'port': '9' * 5000}, {'port': 0},
    {'framing': None}, {'framing': ''}, {'framing': 0}, {'framing': False},
    {'host': 0}, {'host': False}, {'host': []}, {'categories': 0}, {'categories': ''}, {'categories': {}}, {'categories': False},
], ids=lambda body: str(body)[:40])
def test_a_value_of_another_type_is_refused_and_changes_nothing(auth_client, stored, body):
    before = auth_client.get(URL).get_json()['data']
    r = auth_client.put(URL, json=body)
    assert r.status_code == 400, r.data
    assert auth_client.get(URL).get_json()['data'] == before


def test_a_number_no_json_reader_takes_is_refused(auth_client, stored):
    before = auth_client.get(URL).get_json()['data']
    r = auth_client.put(URL, data='{"port": %s}' % ('9' * 5000), content_type='application/json')
    assert r.status_code == 400, r.data
    assert auth_client.get(URL).get_json()['data'] == before


@pytest.mark.parametrize('body, after', [
    ({'host': None}, {'host': ''}),
    ({'categories': None}, {'categories': syslog_forwarder.ALL_CATEGORIES}),
    ({'categories': []}, {'categories': syslog_forwarder.ALL_CATEGORIES}),
    ({'port': ' 1514 '}, {'port': 1514}),
], ids=str)
def test_what_clears_or_reads_as_documented(auth_client, stored, body, after):
    r = auth_client.put(URL, json=body)
    assert r.status_code == 200, r.get_json()
    assert auth_client.get(URL).get_json()['data'] == {**FULL, **after}

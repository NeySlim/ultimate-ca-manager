"""HSM provider answers the interface reads, kept in contracts/api/hsm_providers_*.json.

The list leaves the configuration out; only GET /hsm/providers/<id> names it, so the Config
tab of a provider reads that answer (HSMPage.atelier.test.jsx).
"""
import json

import pytest

from tests.api_contract import assert_contract

pytestmark = pytest.mark.usefixtures('drop_new_config_rows')


def _provider(auth_client, name):
    r = auth_client.post('/api/v2/hsm/providers', data=json.dumps({
        'name': name, 'type': 'openbao',
        'config': {'url': 'https://bao.example:8200', 'token': 'test-token', 'mount_path': 'pki-transit'},
    }), content_type='application/json')
    assert r.status_code == 201, r.data
    return r.get_json()['data']


def _failed_test(app, provider_id):
    """The state a failed connection test leaves: the list shows its error and module."""
    from models import HsmProvider, db
    from utils.datetime_utils import utc_now
    with app.app_context():
        row = db.session.get(HsmProvider, provider_id)
        row.status, row.error_message, row.last_tested_at = 'error', 'connection refused', utc_now()
        row.failure_cause, row.failing_since = 'unreachable', utc_now()
        row.module_info = json.dumps({'library': 'OpenBao', 'manufacturer': 'OpenBao', 'library_version': '2.4',
                                      'firmware_version': '2.4'})
        db.session.commit()


def test_only_the_provider_answer_names_its_configuration(app, auth_client):
    created = _provider(auth_client, 'Contract Bao')
    try:
        _failed_test(app, created['id'])
        listed = [p for p in auth_client.get('/api/v2/hsm/providers').get_json()['data'] if p['id'] == created['id']]
        assert 'openbao_url' not in listed[0] and 'openbao_mount_path' not in listed[0]
        assert_contract('hsm_providers_list', listed)
        detail = auth_client.get(f'/api/v2/hsm/providers/{created["id"]}').get_json()['data']
        assert (detail['openbao_url'], detail['openbao_mount_path']) == ('https://bao.example:8200', 'pki-transit')
        assert_contract('hsm_providers_detail', detail)
    finally:
        auth_client.delete(f'/api/v2/hsm/providers/{created["id"]}')

"""The answers several page mocks are built on (contracts/api/*.json): the global search, the
list of accounts, the sign-in page's two questions, the backup archives and the audit actions."""
import json
import uuid

import pytest

from tests.api_contract import assert_contract

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


def _data(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_the_search_answers_users_with_their_address_and_role(auth_client, create_user, create_ca, create_cert):
    tag = f'srch{uuid.uuid4().hex[:8]}'
    user = create_user(username=f'{tag}_alice', email=f'{tag}@example.test', full_name=f'Alice {tag}')
    ca = create_ca(cn=f'{tag} Root')
    cert = create_cert(cn=f'{tag}.example.test', ca_id=ca['id'])
    made = auth_client.post('/api/v2/templates', data=json.dumps(
        {'name': f'{tag} Code Signing', 'description': 'Signs code', 'template_type': 'custom'}),
        content_type='application/json')
    assert made.status_code in (200, 201), made.data
    template = made.get_json()['data']
    try:
        data = _data(auth_client, f'/api/v2/search?q={tag}')
        assert [u['id'] for u in data['users']] == [user['id']]
        assert 'subject' not in data['users'][0] and 'csrs' not in data
        assert cert['id'] in [c['id'] for c in data['certificates']]
        assert [c['id'] for c in data['cas']] == [ca['id']]
        assert [t['id'] for t in data['templates']] == [template['id']]
        assert_contract('search_global', {**data, 'certificates': [c for c in data['certificates'] if c['id'] == cert['id']]})
    finally:
        auth_client.delete(f"/api/v2/templates/{template['id']}")


def test_the_account_list_is_a_bare_list(auth_client, create_user):
    tag = f'list{uuid.uuid4().hex[:8]}'
    user = create_user(username=f'{tag}_alice', email=f'{tag}@example.test')
    r = auth_client.get(f'/api/v2/users?search={tag}')
    assert r.status_code == 200, r.data
    body = r.get_json()
    assert 'meta' not in body
    assert [u['id'] for u in body['data']] == [user['id']]
    assert_contract('users_list', body['data'])


def test_the_sign_in_page_questions(client):
    assert_contract('auth_email_configured', _data(client, '/api/v2/auth/email-configured'))
    methods = _data(client, '/api/v2/auth/methods')
    assert methods['webauthn_credentials'] == 0
    assert_contract('auth_methods', methods)


def test_the_backup_list_is_items_and_meta(auth_client):
    data = _data(auth_client, '/api/v2/system/backups')
    assert set(data) == {'items', 'meta'}
    assert_contract('system_backups', data)


def test_the_audit_actions_are_actions_and_categories(auth_client):
    data = _data(auth_client, '/api/v2/audit/actions')
    assert isinstance(data['actions'], list) and isinstance(data['categories'], dict)
    assert_contract('audit_actions', data)

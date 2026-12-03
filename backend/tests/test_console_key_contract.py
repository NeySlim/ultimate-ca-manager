"""What a fleet console reads with its key (#403): auth/verify and the key's own row, kept in contracts/api."""
import pytest

from auth.unified import AuthManager
from models import User
from tests.api_contract import assert_contract
from tests.ca_scope_scene import KeyClient


@pytest.fixture(scope='module')
def console(app):
    with app.app_context():
        owner = User.query.filter_by(username='admin').first().id
        made = AuthManager().create_api_key(owner, 'console-contract', ['read:instance'], expires_days=365)
    client = KeyClient(app, made['key'])
    client.key_id = made['id']
    return client


def test_verify_answer_for_a_key(console):
    r = console.get('/api/v2/auth/verify')
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['api_key']['expires_at'] is not None
    assert_contract('auth_verify_api_key', data)


def test_key_reads_its_own_row(console):
    r = console.get(f'/api/v2/account/apikeys/{console.key_id}')
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['allowed_networks'] == [] and data['expires_at'] is not None
    assert_contract('account_apikey', data)


def test_verify_holds_no_account_field(console):
    data = console.get('/api/v2/auth/verify').get_json()['data']
    for field in ('email', 'mfa', 'preferences', 'csrf_token'):
        assert field not in data and field not in data['user'], field

"""Every session answer names the account's custom role, as the lock screen of a reload does.

The sign-in answers and GET /auth/verify carry `custom_role_name` (null without one) beside the
built-in `role`: the interface keeps it for the greeting and the lock screen, so a lock shows the
role `locked_summary` names after a reload. Their shape is kept in contracts/api/auth_*.json.
"""
import uuid

import pytest

from models import User, db
from models.rbac import CustomRole
from tests.api_contract import assert_contract
from tests.test_session_lock_and_info import PASSWORD, _post, _verify


@pytest.fixture
def desk_user(app):
    """A viewer holding the custom role 'PKI desk <tag>'."""
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        role = CustomRole(name=f'PKI desk {tag}', description='Desk', permissions=['read:certificates'])
        db.session.add(role)
        db.session.flush()
        user = User(username=f'desk-{tag}', full_name='Claire Durand', email=f'desk-{tag}@example.test',
                    role='viewer', custom_role_id=role.id)
        user.set_password(PASSWORD)
        db.session.add(user)
        db.session.commit()
        info = {'id': user.id, 'username': user.username, 'role_id': role.id, 'role_name': role.name}
    yield info
    with app.app_context():
        from models.user import UserSession
        UserSession.query.filter_by(user_id=info['id']).delete()
        db.session.delete(db.session.get(User, info['id']))
        db.session.delete(db.session.get(CustomRole, info['role_id']))
        db.session.commit()


def _sign_in(app, username):
    c = app.test_client()
    r = _post(c, '/api/v2/auth/login/password', {'username': username, 'password': PASSWORD})
    assert r.status_code == 200, r.data
    return c, r.get_json()['data']


def test_the_sign_in_and_the_session_check_name_the_custom_role(app, desk_user):
    c, login = _sign_in(app, desk_user['username'])
    assert_contract('auth_login_password', login)
    assert login['user']['role'] == 'viewer'
    assert login['user']['custom_role_name'] == desk_user['role_name']

    verify = _verify(c)
    assert_contract('auth_verify', verify)
    assert verify['user']['role'] == 'viewer'
    assert verify['user']['custom_role_name'] == desk_user['role_name']


def test_the_lock_screen_of_a_reload_names_the_same_role(app, desk_user):
    c, login = _sign_in(app, desk_user['username'])
    assert _post(c, '/api/v2/auth/lock', {'reason': 'manual'}).status_code == 200
    assert _verify(c)['locked']['role'] == login['user']['custom_role_name']


def test_an_account_without_custom_role_names_none(app):
    c = app.test_client()
    r = _post(c, '/api/v2/auth/login', {'username': 'admin', 'password': 'changeme123'})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['user']['custom_role_name'] is None
    assert _verify(c)['user']['custom_role_name'] is None

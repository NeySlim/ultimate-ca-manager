"""The SSO role sync never demotes the last active administrator.

The sign-in succeeds, the admin role is kept and an audit entry says why, at each sign-in;
the guard lifts by itself once another active administrator exists. Played through the
LDAP and OIDC sign-in routes, not only the decision.
"""
import json
import uuid

import pytest

from api.v2.sso import sign_in_tests
from api.v2.sso.ldap_routes import decide_sso_account
from auth.last_admin import LAST_ACTIVE_ADMIN
from models import AuditLog, User, UserSSOIdentity, db
from models.rbac import CustomRole
from models.sso import SSOProvider, SSOSession
from tests.sso_identity_support import step_aside
from tests.test_saml_strict_validation import SP_BASE, idp_signer  # noqa: F401 (fixture)
from tests.test_sso_sign_in_test import OIDCIdP, _install_idp, _oidc_login, _set, oidc_provider  # noqa: F401

SKIPPED = 'role_change_skipped'
NOPASS = '!SSO_NO_PASSWORD!'
MAPPING = {'pki-admins': 'admin', 'pki-users': 'viewer'}


def _uid(prefix='la'):
    return f'{prefix}-{uuid.uuid4().hex[:10]}'


@pytest.fixture
def accounts(app):
    """``add(name, pid, external_id, role, active)`` makes an account bound to the provider;
    ``alone(user_id)`` leaves it the only active admin. Both undone after the test."""
    made, benched = [], []

    def add(name, pid=None, external_id=None, role='admin', active=True):
        with app.app_context():
            user = User(username=name, email=f'{name}@example.test', role=role, active=active,
                        password_hash=NOPASS)
            if pid is not None:
                row = UserSSOIdentity(provider_id=pid)
                row.bind(external_id)
                user.sso_identities.append(row)
            db.session.add(user)
            db.session.commit()
            made.append(user.id)
            return user.id

    def alone(user_id):
        with app.app_context():
            for user in User.query.filter(User.role == 'admin', User.active.is_(True),
                                          User.id != user_id):
                user.active = False
                benched.append(user.id)
            db.session.commit()

    add.alone = alone
    yield add
    with app.app_context():
        db.session.rollback()
        User.query.filter(User.id.in_(benched)).update({'active': True}, synchronize_session=False)
        db.session.commit()
        from api.v2.users.crud import _purge_user_dependencies
        for user_id in made:
            _purge_user_dependencies(user_id)
            user = db.session.get(User, user_id)
            if user is not None:
                db.session.delete(user)
        db.session.commit()


@pytest.fixture
def ldap(app, monkeypatch):
    """The only LDAP provider, syncing the role; ``login(username, uid, groups)`` posts the
    LDAP sign-in with a directory answer of those groups."""
    from api.v2.sso import ldap_routes
    with app.app_context():
        others = step_aside('ldap')
        row = SSOProvider(name=_uid('la-ldap'), provider_type='ldap', enabled=True,
                          ldap_server='ldap.example.test', ldap_base_dn='dc=example',
                          auto_create_users=True, default_role='viewer',
                          role_mapping=json.dumps(MAPPING), sync_role_on_login=True)
        db.session.add(row)
        db.session.commit()
        pid = row.id
    answer = {}
    monkeypatch.setattr(ldap_routes, '_ldap_authenticate_user',
                        lambda _p, username, _pw, before_bind=None: (dict(answer, username=username), None))

    def login(username, uid, groups):
        answer.clear()
        answer.update(dn=f'uid={username},dc=example', uid=uid, email=f'{username}@example.test',
                      groups=list(groups))
        return app.test_client().post('/api/v2/sso/ldap/login',
                                      json={'username': username, 'password': 'pw', 'provider_id': pid})

    login.pid = pid
    yield login
    with app.app_context():
        db.session.rollback()
        SSOSession.query.filter_by(provider_id=pid).delete()
        UserSSOIdentity.query.filter_by(provider_id=pid).delete()
        db.session.delete(db.session.get(SSOProvider, pid))
        db.session.commit()
        others.back()


def _role(app, user_id):
    with app.app_context():
        return db.session.get(User, user_id).role


def _audits(app, action, name):
    with app.app_context():
        return [a.details for a in AuditLog.query.filter_by(action=action, resource_name=name)
                .order_by(AuditLog.id)]


# -- 1. the last active admin keeps the role, at every sign-in, audited each time ------------

def test_ldap_sign_in_keeps_the_last_active_admin_and_audits_each_time(app, accounts, ldap):
    name, uid = _uid(), _uid('uid')
    user_id = accounts(name, ldap.pid, uid)
    accounts.alone(user_id)
    for n in (1, 2):
        r = ldap(name, uid, ['pki-users'])
        assert r.status_code == 200, r.data
        assert _role(app, user_id) == 'admin'
        entries = _audits(app, SKIPPED, name)
        assert len(entries) == n, entries
    assert LAST_ACTIVE_ADMIN in entries[-1] and 'viewer' in entries[-1]
    with app.app_context():
        provider_name = db.session.get(SSOProvider, ldap.pid).name
    assert provider_name in entries[-1]
    assert _audits(app, 'role_change', name) == []


def test_oidc_sign_in_keeps_the_last_active_admin(app, accounts, oidc_provider, monkeypatch):
    name, sub = _uid(), _uid('sub')
    _set(app, oidc_provider, role_mapping=json.dumps(MAPPING), sync_role_on_login=True)
    user_id = accounts(name, oidc_provider, sub)
    accounts.alone(user_id)
    _install_idp(monkeypatch, OIDCIdP(sub, {'sub': sub, 'preferred_username': name,
                                            'email': f'{name}@example.test', 'email_verified': True,
                                            'groups': ['pki-users']}))
    for n in (1, 2):
        _client, outcome = _oidc_login(app)
        assert outcome == ('accepted', None)
        assert _role(app, user_id) == 'admin'
        assert len(_audits(app, SKIPPED, name)) == n


# -- 2, 3. another admin lifts the guard, an inactive one does not ----------------------------

def test_another_active_admin_lets_the_sync_demote(app, accounts, ldap):
    name, uid = _uid(), _uid('uid')
    user_id = accounts(name, ldap.pid, uid)
    accounts.alone(user_id)
    assert ldap(name, uid, ['pki-users']).status_code == 200
    assert _role(app, user_id) == 'admin'
    accounts(_uid('second'))  # a second active admin: the guard lifts by itself
    assert ldap(name, uid, ['pki-users']).status_code == 200
    assert _role(app, user_id) == 'viewer'
    changes = _audits(app, 'role_change', name)
    assert len(changes) == 1 and 'admin' in changes[0] and 'viewer' in changes[0]
    assert len(_audits(app, SKIPPED, name)) == 1


def test_an_inactive_second_admin_does_not_count(app, accounts, ldap):
    name, uid = _uid(), _uid('uid')
    user_id = accounts(name, ldap.pid, uid)
    accounts.alone(user_id)
    accounts(_uid('second'), active=False)
    assert ldap(name, uid, ['pki-users']).status_code == 200
    assert _role(app, user_id) == 'admin'
    assert len(_audits(app, SKIPPED, name)) == 1


# -- 4. the custom role is applied even when the demotion is skipped --------------------------

def test_the_mapped_custom_role_is_applied_when_the_demotion_is_skipped(app, accounts, ldap):
    with app.app_context():
        custom = CustomRole(name=_uid('la-cr'), permissions=['read:certificates'])
        db.session.add(custom)
        db.session.commit()
        custom_id, custom_name = custom.id, custom.name
    try:
        _set(app, ldap.pid, role_mapping=json.dumps(
            {'pki-users': {'role': 'viewer', 'custom_role': custom_name}}))
        name, uid = _uid(), _uid('uid')
        user_id = accounts(name, ldap.pid, uid)
        accounts.alone(user_id)
        assert ldap(name, uid, ['pki-users']).status_code == 200
        with app.app_context():
            user = db.session.get(User, user_id)
            assert (user.role, user.custom_role_id, user.custom_role_source) == ('admin', custom_id, 'sso')
    finally:
        with app.app_context():
            User.query.filter_by(custom_role_id=custom_id).update(
                {'custom_role_id': None, 'custom_role_source': None}, synchronize_session=False)
            CustomRole.query.filter_by(id=custom_id).delete()
            db.session.commit()


# -- 5. the sign-in test reports the skip ------------------------------------------------------

def test_the_sign_in_test_report_names_the_skip(app, accounts, ldap):
    name, uid = _uid(), _uid('uid')
    user_id = accounts(name, ldap.pid, uid)
    accounts.alone(user_id)
    external = {'uid': uid, 'dn': f'uid={name},dc=example', 'groups': ['pki-users']}
    with app.app_context():
        provider = db.session.get(SSOProvider, ldap.pid)
        report = sign_in_tests._decision_report(
            decide_sso_account(provider, name, f'{name}@example.test', name, external))
    assert report['role'] == 'admin'
    assert report['role_change'] is None
    assert report['role_change_skipped'] == LAST_ACTIVE_ADMIN
    assert report['mapped_role'] == 'viewer'
    accounts(_uid('second'))
    with app.app_context():
        provider = db.session.get(SSOProvider, ldap.pid)
        report = sign_in_tests._decision_report(
            decide_sso_account(provider, name, f'{name}@example.test', name, external))
    assert report['role_change'] == ['admin', 'viewer'] and report['role_change_skipped'] is None


# -- 8. a failed lock or commit never demotes -------------------------------------------------

def test_a_failed_lock_keeps_the_role_and_the_sign_in(app, accounts, ldap, monkeypatch):
    from auth import last_admin
    name, uid = _uid(), _uid('uid')
    user_id = accounts(name, ldap.pid, uid)
    accounts(_uid('second'))

    def refused():
        raise RuntimeError('lock refused')
    monkeypatch.setattr(last_admin, 'lock_admin_set', refused)
    r = ldap(name, uid, ['pki-users'])
    assert r.status_code == 200, r.data
    assert _role(app, user_id) == 'admin'
    assert _audits(app, 'role_change', name) == []


def test_a_failed_commit_keeps_the_role_and_the_sign_in(app, accounts, ldap, monkeypatch):
    from api.v2.sso import ldap_routes
    name, uid = _uid(), _uid('uid')
    user_id = accounts(name, ldap.pid, uid)
    accounts(_uid('second'))
    real_apply = ldap_routes.apply_sso_account

    def commit_fails_inside(provider, decision):
        real_commit, calls = db.session.commit, []

        def first_fails():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('commit refused')
            return real_commit()
        monkeypatch.setattr(db.session, 'commit', first_fails, raising=False)
        try:
            return real_apply(provider, decision)
        finally:
            monkeypatch.setattr(db.session, 'commit', real_commit, raising=False)
    monkeypatch.setattr(ldap_routes, 'apply_sso_account', commit_fails_inside)
    r = ldap(name, uid, ['pki-users'])
    assert r.status_code == 200, r.data
    assert _role(app, user_id) == 'admin'
    assert _audits(app, 'role_change', name) == []

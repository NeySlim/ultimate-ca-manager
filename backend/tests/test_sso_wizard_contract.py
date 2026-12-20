"""The routes the SSO setup assistant relies on, as it calls them.

The assistant activates with a partial PUT, refuses a target moved without its secret, and runs the
LDAP trial through test-mapping. Covered elsewhere: a second provider of a type is a 400
(test_sso_routes.py::test_create_duplicate_type), and a sign-in test starts on a disabled provider
(test_sso_sign_in_test.py::test_oidc_parity_account[disabled-*]).
"""
import uuid

import pytest

from models import db
from models.sso import SSOProvider
from tests.sso_identity_support import step_aside

BIND_PASSWORD = 'wizard-bind-pw-Qr51'


@pytest.fixture
def own_provider(app):
    """``make(type, **fields)``: a disabled provider of that type, the type's holder stepped aside."""
    made, asides = [], []

    def make(provider_type, **fields):
        with app.app_context():
            asides.append(step_aside(provider_type))
            secret = fields.pop('secret', None)
            row = SSOProvider(name=f'wizard-{provider_type}-{uuid.uuid4().hex[:8]}',
                              provider_type=provider_type, enabled=False, **fields)
            if secret:
                row.ldap_bind_password = secret
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id

    yield make
    with app.app_context():
        for pid in made:
            row = db.session.get(SSOProvider, pid)
            if row is not None:
                db.session.delete(row)
        db.session.commit()
        for aside in reversed(asides):
            aside.back()


def _ldap(own_provider):
    return own_provider('ldap', ldap_server='ldap.example.test', ldap_port=389, ldap_start_tls=True,
                        ldap_bind_dn='cn=svc,dc=example,dc=test', ldap_base_dn='dc=example,dc=test',
                        secret=BIND_PASSWORD)


def test_put_enabled_alone_keeps_the_saved_secret(app, auth_client, own_provider):
    pid = _ldap(own_provider)
    r = auth_client.put(f'/api/v2/sso/providers/{pid}', json={'enabled': True})
    assert r.status_code == 200, r.data
    with app.app_context():
        row = db.session.get(SSOProvider, pid)
        assert row.enabled is True
        assert row.ldap_bind_password == BIND_PASSWORD
        assert row.ldap_server == 'ldap.example.test'


def test_put_new_server_without_password_is_secret_required_for_target(app, auth_client, own_provider):
    pid = _ldap(own_provider)
    r = auth_client.put(f'/api/v2/sso/providers/{pid}', json={'ldap_server': 'other.example.test',
                                                               'ldap_bind_password': ''})
    assert r.status_code == 400, r.data
    details = r.get_json().get('details') or {}
    assert details.get('code') == 'secret_required_for_target', r.data
    assert 'ldap_server' in details.get('fields', []), r.data
    with app.app_context():
        assert db.session.get(SSOProvider, pid).ldap_server == 'ldap.example.test'


def test_test_mapping_refuses_a_non_ldap_provider(auth_client, own_provider):
    pid = own_provider('oauth2', oauth2_client_id='cid', oauth2_auth_url='https://idp.example/authorize')
    r = auth_client.post(f'/api/v2/sso/providers/{pid}/test-mapping', json={'username': 'alice'})
    assert r.status_code == 400, r.data
    assert 'only available for LDAP' in r.get_json()['message'], r.data

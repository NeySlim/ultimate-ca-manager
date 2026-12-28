"""An SSO provider refuses a field nobody knows and a text where a boolean is expected, creation and update
alike: "false" switched the setting on. What the form, the assistant and a GET send still passes."""
import json
import re
import uuid
from pathlib import Path

import pytest

from models import db
from models.sso import SSOProvider
from tests.sso_identity_support import step_aside

URL = '/api/v2/sso/providers'
COMMON = ('enabled', 'is_default', 'auto_create_users', 'auto_update_users', 'sync_role_on_login', 'enforce_2fa')
SWITCHES = {
    'saml': COMMON + ('saml_sign_requests', 'saml_verify_ssl', 'saml_allow_idp_initiated'),
    'oauth2': COMMON + ('oauth2_verify_ssl', 'id_token_verify'),
    'ldap': COMMON + ('ldap_use_ssl', 'ldap_start_tls', 'ldap_verify_ssl', 'ldap_nested_groups'),
}
SECRET = 'hunter2-Qr51'
FORM = Path(__file__).resolve().parents[2] / 'frontend/src/pages/settings/sso/ssoProviderPayload.js'


@pytest.fixture
def alone(app):
    """No provider of the type before the test, none of its own left after."""
    with app.app_context():
        asides = [step_aside(kind) for kind in SSOProvider.TYPES]
        known = {p.id for p in SSOProvider.query}
        defaults = {p.id for p in SSOProvider.query.filter_by(is_default=True)}
    yield
    with app.app_context():
        db.session.rollback()
        for row in SSOProvider.query.filter(SSOProvider.id.notin_(known)):
            db.session.delete(row)
        SSOProvider.query.filter(SSOProvider.id.in_(defaults)).update({'is_default': True}, synchronize_session=False)
        db.session.commit()
        for aside in reversed(asides):
            aside.back()


def _body(kind, **more):
    return {'name': f'strict-{kind}-{uuid.uuid4().hex[:8]}', 'provider_type': kind, **more}


def _created(auth_client, kind, **more):
    r = auth_client.post(URL, json=_body(kind, **more))
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _refused(response, field):
    assert response.status_code == 400, response.data
    assert response.get_json()['details']['field'] == field, response.get_json()
    return response.get_json()['message']


@pytest.mark.parametrize('kind, field', [(k, f) for k, fields in SWITCHES.items() for f in fields])
def test_a_text_is_never_a_yes(app, auth_client, alone, kind, field):
    for value in ('false', 'true', 0, 1, None):
        assert 'true or false' in _refused(auth_client.post(URL, json=_body(kind, **{field: value})), field)
    path = f"{URL}/{_created(auth_client, kind)['id']}"
    before = auth_client.get(path).get_json()['data']
    for value in ('false', 'true', 0, 1, None):
        _refused(auth_client.put(path, json={'display_name': 'changed', field: value}), field)
    assert auth_client.get(path).get_json()['data'] == before


@pytest.mark.parametrize('typo, near', [('enforce_2fa_', 'enforce_2fa'), ('saml_allow_idp_initiate', 'saml_allow_idp_initiated'),
                                        ('ldap_verify_tls', 'ldap_verify_ssl')])
def test_a_misspelled_field_is_named(auth_client, alone, typo, near):
    path = f"{URL}/{_created(auth_client, 'saml')['id']}"
    for r in (auth_client.post(URL, json=_body('ldap', **{typo: False})), auth_client.put(path, json={typo: False})):
        assert near in _refused(r, typo)


@pytest.mark.parametrize('kind, field', [('oauth2', 'oauth2_client_secret'), ('ldap', 'ldap_bind_password')])
def test_a_secret_is_stored_and_never_shown(app, auth_client, alone, kind, field):
    r = auth_client.post(URL, json=_body(kind, **{field: [SECRET]}))
    _refused(r, field)
    assert SECRET.encode() not in r.data
    provider = _created(auth_client, kind, **{field: SECRET})
    path = f"{URL}/{provider['id']}"
    for body in ({field: ''}, {field: None}, {field: '***'}):
        assert auth_client.put(path, json=body).status_code == 200
    shown = auth_client.get(path, query_string={'include_secrets': 'true'}).get_json()['data'][field]
    from api.v2.sso.helpers import _decrypt_ldap_password
    with app.app_context():
        row = db.session.get(SSOProvider, provider['id'])
        assert (row.oauth2_client_secret if kind == 'oauth2' else _decrypt_ldap_password(row)) == SECRET
    assert shown


@pytest.mark.parametrize('kind', SSOProvider.TYPES)
def test_what_a_get_answers_can_be_sent_back(app, auth_client, alone, kind):
    """Also a row whose switches an earlier release left unset."""
    path = f"{URL}/{_created(auth_client, kind)['id']}"
    data = auth_client.get(path).get_json()['data']
    assert auth_client.put(path, json=data).status_code == 200
    unset = [c.name for c in SSOProvider.__table__.columns if c.nullable and str(c.type) == 'BOOLEAN']
    assert 'auto_create_users' in unset
    with app.app_context():
        db.session.execute(SSOProvider.__table__.update().where(SSOProvider.id == data['id']).values(
            {name: None for name in unset}))
        db.session.commit()
    data = auth_client.get(path).get_json()['data']
    assert (data['enabled'], data['auto_create_users']) == (False, False)  # as the sign-in reads them
    r = auth_client.put(path, json=data)
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('kind', SSOProvider.TYPES)
def test_every_field_of_the_form_passes_for_every_type(auth_client, alone, kind):
    """The form sends the fields of the three types at once (initialSsoForm, then ssoPayload)."""
    names = re.findall(r'^    (\w+): ', FORM.read_text().split('export function initialSsoForm')[1].split('\n  }\n')[0], re.M)
    assert len(names) > 55 and {'ldap_bind_password', 'oauth2_client_secret', 'saml_ca_bundle'} <= set(names)
    every = {f for fields in SWITCHES.values() for f in fields}
    values = {'provider_type': kind, 'name': f'form-{uuid.uuid4().hex[:8]}', 'default_role': '', 'ldap_port': 389,
              'attribute_mapping': {}, 'role_mapping': {}, 'saml_sp_cert_source': 'https',
              'ldap_required_groups': None if kind == 'ldap' else '',
              'oauth2_scopes': ['openid'] if kind == 'oauth2' else 'openid profile email'}
    if kind == 'oauth2':
        values.update(oauth2_tenants=[], oauth2_role_tenants=[])
    body = {n: values.get(n, False if n in every else '') for n in names}
    r = auth_client.post(URL, json=body)
    assert r.status_code == 200, r.data
    path = f"{URL}/{r.get_json()['data']['id']}"
    assert auth_client.put(path, json=body).status_code == 200


@pytest.mark.parametrize('value, status', [(636, 200), ('636', 200), (0, 400), (70000, 400), ('ldap', 400), (True, 400)])
def test_the_ldap_port_is_a_port(app, auth_client, alone, value, status):
    path = f"{URL}/{_created(auth_client, 'ldap')['id']}"
    assert auth_client.post(URL, json=_body('ldap', ldap_port=value)).status_code == 400  # the type is taken
    assert auth_client.put(path, json={'ldap_port': value}).status_code == status
    assert auth_client.get(path).get_json()['data']['ldap_port'] == (636 if status == 200 else 389)


@pytest.mark.parametrize('field', ['attribute_mapping', 'role_mapping'])
@pytest.mark.parametrize('value', ['{"mail": ', '[1]', 7])
def test_a_mapping_nobody_can_read_is_a_400(auth_client, alone, field, value):
    path = f"{URL}/{_created(auth_client, 'saml')['id']}"
    for r in (auth_client.post(URL, json=_body('ldap', **{field: value})), auth_client.put(path, json={field: value})):
        assert r.status_code == 400 and field in r.get_json()['message'], r.data
    assert auth_client.put(path, json={field: json.dumps({})}).status_code == 200
    for value in ('', None):
        assert auth_client.put(path, json={field: value}).status_code == 200 or field == 'role_mapping'
        assert auth_client.get(path).get_json()['data'][field] == {}


@pytest.mark.parametrize('sent, stored', [('openid  email', ['openid', 'email']), (['openid'], ['openid']),
                                          (None, ['openid', 'profile', 'email'])])
def test_scopes_are_a_list_whatever_form_they_take(auth_client, alone, sent, stored):
    provider = _created(auth_client, 'oauth2', oauth2_scopes=sent)
    assert provider['oauth2_scopes'] == stored
    r = auth_client.put(f"{URL}/{provider['id']}", json={'oauth2_scopes': sent})
    assert r.get_json()['data']['oauth2_scopes'] == stored
    _refused(auth_client.put(f"{URL}/{provider['id']}", json={'oauth2_scopes': [1]}), 'oauth2_scopes')

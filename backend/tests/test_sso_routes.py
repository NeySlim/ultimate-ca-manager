"""
SSO Routes Tests — /api/v2/sso/*

Tests SSO provider CRUD, sessions, SAML metadata/certificates,
available providers, SSO login initiation, callback, and LDAP login.

Uses shared fixtures from conftest.py:
  - app, client (unauthenticated), auth_client (admin session)
"""
import pytest
import json
from tests.conftest import get_json

@pytest.fixture(scope='module', autouse=True)
def _own_saml_provider(app):
    """One provider per type is allowed: a SAML row another file of the worker left would
    fail the CRUD tests, so the module starts without one and leaves none."""
    _clear_saml(app)
    yield
    _clear_saml(app)


def _clear_saml(app):
    from models import SSOProvider, db
    from models.sso import SSOSession
    with app.app_context():
        saml = [p.id for p in SSOProvider.query.filter_by(provider_type='saml')]
        SSOSession.query.filter(SSOSession.provider_id.in_(saml)).delete(synchronize_session=False)
        SSOProvider.query.filter_by(provider_type='saml').delete()
        db.session.commit()


_TEST_SAML = {
    'name': 'Test SAML', 'provider_type': 'saml', 'enabled': False, 'saml_entity_id': 'test',
    'saml_sso_url': 'https://idp.example.com/sso', 'saml_certificate': 'test',
}


@pytest.fixture
def no_saml(app):
    """xdist --dist load spreads a class over workers: each test sets up the SAML row it needs."""
    _clear_saml(app)
    yield
    _clear_saml(app)


@pytest.fixture
def named_saml(no_saml, auth_client):
    r = _post(auth_client, '/api/v2/sso/providers', _TEST_SAML)
    assert r.status_code in (200, 201), r.data
    return get_json(r)['data']


def _post(client, url, data=None):
    return client.post(
        url,
        data=json.dumps(data) if data else '{}',
        content_type='application/json',
    )


def _put(client, url, data=None):
    return client.put(
        url,
        data=json.dumps(data) if data else '{}',
        content_type='application/json',
    )


# ============================================================
# Auth Required
# ============================================================
class TestSSOAuthRequired:
    """Protected endpoints must return 401 without auth."""

    def test_list_providers_requires_auth(self, app):
        r = app.test_client().get('/api/v2/sso/providers')
        assert r.status_code == 401, r.data

    def test_create_provider_requires_auth(self, app):
        r = _post(app.test_client(), '/api/v2/sso/providers', {'name': 'x'})
        assert r.status_code == 401, r.data

    def test_get_provider_requires_auth(self, app):
        r = app.test_client().get('/api/v2/sso/providers/1')
        assert r.status_code == 401, r.data

    def test_update_provider_requires_auth(self, app):
        r = _put(app.test_client(), '/api/v2/sso/providers/1', {'name': 'x'})
        assert r.status_code == 401, r.data

    def test_delete_provider_requires_auth(self, app):
        r = app.test_client().delete('/api/v2/sso/providers/1')
        assert r.status_code == 401, r.data

    def test_toggle_provider_requires_auth(self, app):
        r = _post(app.test_client(), '/api/v2/sso/providers/1/toggle')
        assert r.status_code == 401, r.data

    def test_test_provider_requires_auth(self, app):
        r = _post(app.test_client(), '/api/v2/sso/providers/1/test')
        assert r.status_code == 401, r.data

    def test_test_mapping_requires_auth(self, app):
        r = _post(app.test_client(), '/api/v2/sso/providers/1/test-mapping')
        assert r.status_code == 401, r.data

    def test_sessions_requires_auth(self, app):
        r = app.test_client().get('/api/v2/sso/sessions')
        assert r.status_code == 401, r.data

    def test_saml_metadata_fetch_requires_auth(self, app):
        r = _post(app.test_client(), '/api/v2/sso/saml/metadata/fetch')
        assert r.status_code == 401, r.data

    def test_saml_certificates_requires_auth(self, app):
        r = app.test_client().get('/api/v2/sso/saml/certificates')
        assert r.status_code == 401, r.data


# ============================================================
# Provider CRUD — SAML
# ============================================================
class TestSSOProviderCRUDSaml:
    """Create / Read / Update / Toggle / Delete a SAML provider."""

    def test_create_saml_provider(self, auth_client, no_saml):
        r = _post(auth_client, '/api/v2/sso/providers', _TEST_SAML)
        assert r.status_code in (200, 201), f'Create SAML failed: {r.data}'
        data = get_json(r).get('data', {})
        assert data['name'] == 'Test SAML'
        assert data['provider_type'] == 'saml'
        assert data['enabled'] is False

    def test_list_providers_includes_saml(self, auth_client, named_saml):
        r = auth_client.get('/api/v2/sso/providers')
        assert r.status_code == 200
        providers = get_json(r).get('data', [])
        assert isinstance(providers, list)
        names = [p['name'] for p in providers]
        assert 'Test SAML' in names

    def test_get_provider_by_id(self, auth_client, named_saml):
        r = auth_client.get('/api/v2/sso/providers')
        providers = get_json(r).get('data', [])
        saml = next((p for p in providers if p['name'] == 'Test SAML'), None)
        assert saml is not None
        r = auth_client.get(f'/api/v2/sso/providers/{saml["id"]}')
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data['name'] == 'Test SAML'

    def test_get_provider_not_found(self, auth_client):
        r = auth_client.get('/api/v2/sso/providers/99999')
        assert r.status_code == 404

    def test_update_provider(self, auth_client, named_saml):
        r = auth_client.get('/api/v2/sso/providers')
        providers = get_json(r).get('data', [])
        saml = next((p for p in providers if p['name'] == 'Test SAML'), None)
        assert saml is not None
        r = _put(auth_client, f'/api/v2/sso/providers/{saml["id"]}', {
            'display_name': 'Updated SAML Display',
        })
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data['display_name'] == 'Updated SAML Display'

    def test_update_provider_by_type_name(self, auth_client, named_saml):
        r = _put(auth_client, '/api/v2/sso/providers/saml', {
            'display_name': 'Via Type Name',
        })
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data['display_name'] == 'Via Type Name'

    def test_update_provider_not_found(self, auth_client):
        r = _put(auth_client, '/api/v2/sso/providers/99999', {'name': 'x'})
        assert r.status_code == 404

    def test_update_provider_type_not_found(self, auth_client):
        r = _put(auth_client, '/api/v2/sso/providers/nonexistent_type', {'name': 'x'})
        assert r.status_code == 404

    def test_toggle_provider(self, auth_client, named_saml):
        r = auth_client.get('/api/v2/sso/providers')
        providers = get_json(r).get('data', [])
        saml = next((p for p in providers if p['name'] == 'Test SAML'), None)
        assert saml is not None
        original = saml['enabled']
        r = _post(auth_client, f'/api/v2/sso/providers/{saml["id"]}/toggle')
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data['enabled'] != original

    def test_toggle_provider_not_found(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/providers/99999/toggle')
        assert r.status_code == 404

    def test_delete_provider(self, auth_client):
        # Create a throwaway provider to delete
        r = _post(auth_client, '/api/v2/sso/providers', {
            'name': 'To Delete OIDC',
            'provider_type': 'oauth2',
            'enabled': False,
            'oauth2_client_id': 'del-client',
            'oauth2_client_secret': 'del-secret',
            'oauth2_auth_url': 'https://auth.example.com/authorize',
            'oauth2_token_url': 'https://auth.example.com/token',
            'oauth2_userinfo_url': 'https://auth.example.com/userinfo',
        })
        assert r.status_code in (200, 201)
        pid = get_json(r).get('data', {}).get('id')
        assert pid is not None
        r = auth_client.delete(f'/api/v2/sso/providers/{pid}')
        assert r.status_code == 200

    def test_delete_provider_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/sso/providers/99999')
        assert r.status_code == 404


# ============================================================
# Provider Validation
# ============================================================
class TestSSOProviderValidation:
    """Test input validation on create/update."""

    def test_create_missing_name(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/providers', {
            'provider_type': 'saml',
        })
        assert r.status_code == 400

    @pytest.mark.parametrize('name', ['', '   ', None, 5, ['x']])
    def test_create_refuses_a_name_that_is_not_blank_free_text(self, app, auth_client, name):
        from models import SSOProvider
        r = _post(auth_client, '/api/v2/sso/providers', {
            'name': name, 'provider_type': 'ldap', 'enabled': False,
            'ldap_server': 'ldap.example.com', 'ldap_base_dn': 'dc=example,dc=com',
        })
        with app.app_context():
            created = SSOProvider.query.filter_by(ldap_server='ldap.example.com').count()
            SSOProvider.query.filter_by(ldap_server='ldap.example.com').delete()
            SSOProvider.query.session.commit()
        assert r.status_code == 400, r.data
        assert 'Provider name' in get_json(r)['message'], r.data
        assert created == 0

    @pytest.mark.parametrize('name', ['', '   ', None, 5, ['x']])
    def test_update_refuses_a_name_that_is_not_blank_free_text(self, app, auth_client, name):
        # One provider per type: take the one the CRUD classes left, else make one of its own
        from models import SSOProvider, db
        listed = get_json(auth_client.get('/api/v2/sso/providers')).get('data', [])
        own = not listed
        if own:
            created = _post(auth_client, '/api/v2/sso/providers', {
                'name': 'Name Guard SAML', 'provider_type': 'saml', 'enabled': False,
                'saml_entity_id': 'name-guard', 'saml_sso_url': 'https://idp.example.com/sso',
                'saml_certificate': 'test',
            })
            assert created.status_code in (200, 201), created.data
            listed = [get_json(created)['data']]
        provider_id, kept_name = listed[0]['id'], listed[0]['name']
        r = _put(auth_client, f'/api/v2/sso/providers/{provider_id}', {'name': name})
        again = get_json(auth_client.get(f'/api/v2/sso/providers/{provider_id}'))['data']
        with app.app_context():
            row = db.session.get(SSOProvider, provider_id)
            if own:
                db.session.delete(row)
            else:
                row.name = kept_name
            db.session.commit()
        assert r.status_code == 400, r.data
        assert 'Provider name' in get_json(r)['message'], r.data
        assert again['name'] == kept_name

    def test_create_missing_type(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/providers', {
            'name': 'Missing Type',
        })
        assert r.status_code == 400

    def test_create_invalid_type(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/providers', {
            'name': 'Bad Type',
            'provider_type': 'kerberos',
        })
        assert r.status_code == 400

    def test_create_duplicate_name(self, app, auth_client, named_saml):
        """A complete provider of another type under a taken name: only the name can refuse it."""
        from models import SSOProvider, db
        try:
            r = _post(auth_client, '/api/v2/sso/providers', {
                'name': named_saml['name'], 'provider_type': 'oauth2', 'enabled': False,
                'oauth2_client_id': 'dup-name', 'oauth2_client_secret': 'dup-name',
                'oauth2_auth_url': 'https://auth.example.com/authorize',
                'oauth2_token_url': 'https://auth.example.com/token',
                'oauth2_userinfo_url': 'https://auth.example.com/userinfo',
            })
        finally:
            with app.app_context():
                SSOProvider.query.filter_by(provider_type='oauth2', oauth2_client_id='dup-name').delete()
                db.session.commit()
        assert r.status_code == 400, r.data
        assert get_json(r)['message'] == 'Provider name already exists', r.data

    def test_create_duplicate_type(self, auth_client):
        """Only one provider per type allowed: the one it needs is its own, removed afterwards."""
        listed = get_json(auth_client.get('/api/v2/sso/providers')).get('data', [])
        own = None
        if not any(p['provider_type'] == 'saml' for p in listed):
            r = _post(auth_client, '/api/v2/sso/providers', {
                'name': 'Duplicate type first', 'provider_type': 'saml', 'enabled': False,
                'saml_entity_id': 'dup', 'saml_sso_url': 'https://idp.example.com/sso',
                'saml_certificate': 'dup',
            })
            assert r.status_code in (200, 201), r.data
            own = get_json(r)['data']['id']
        try:
            r = _post(auth_client, '/api/v2/sso/providers', {
                'name': 'Another SAML', 'provider_type': 'saml', 'enabled': False,
                'saml_entity_id': 'dup2', 'saml_sso_url': 'https://idp.example.com/sso',
                'saml_certificate': 'dup2',
            })
            assert r.status_code == 400, r.data
            assert 'Only one provider per type' in get_json(r)['message'], r.data
        finally:
            if own is not None:
                assert auth_client.delete(f'/api/v2/sso/providers/{own}').status_code == 200


# ============================================================
# Test Provider Connection
# ============================================================
class TestSSOProviderTest:
    """Test the provider test endpoint."""

    def test_test_provider_not_found(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/providers/99999/test')
        assert r.status_code == 404

    def test_test_mapping_not_found(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/providers/99999/test-mapping')
        assert r.status_code == 404


# ============================================================
# Sessions
# ============================================================
class TestSSOSessions:
    """Test SSO sessions list endpoint."""

    def test_list_sessions(self, auth_client):
        r = auth_client.get('/api/v2/sso/sessions')
        assert r.status_code == 200
        data = get_json(r).get('data', [])
        assert isinstance(data, list)


# ============================================================
# SAML Metadata & Certificates
# ============================================================
class TestSAMLMetadata:
    """Test SAML metadata and certificate endpoints."""

    def test_fetch_metadata_missing_url(self, auth_client):
        r = _post(auth_client, '/api/v2/sso/saml/metadata/fetch', {})
        assert r.status_code == 400

    def test_fetch_metadata_unreachable_url(self, auth_client, monkeypatch):
        # The autouse resolver maps this host to TEST-NET-3, so a real request
        # waited out the route's 10 s timeout; the refusal is what is tested.
        import requests

        def refused(url, **kwargs):
            raise requests.exceptions.ConnectionError(f'cannot reach {url}')

        monkeypatch.setattr('api.v2.sso.sessions.safe_request_get', refused)
        r = _post(auth_client, '/api/v2/sso/saml/metadata/fetch', {
            'metadata_url': 'https://unreachable.invalid/metadata',
        })
        assert r.status_code == 400
        assert 'reachable' in get_json(r)['message']

    def test_fetch_metadata_uses_pinned_safe_request_get(self, auth_client, monkeypatch):
        """Metadata fetch must use DNS-pinned safe_request_get (rebinding defense)."""
        calls = []

        class _Resp:
            text = '<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata"/>'
            def raise_for_status(self):
                return None

        def fake_get(url, **kwargs):
            calls.append((url, kwargs))
            return _Resp()

        monkeypatch.setattr(
            'api.v2.sso.sessions.safe_request_get',
            fake_get,
        )
        monkeypatch.setattr(
            'api.v2.sso.sessions._parse_saml_metadata',
            lambda _text: {'entity_id': 'https://idp.example.com', 'sso_url': 'https://idp.example.com/sso'},
        )
        r = _post(auth_client, '/api/v2/sso/saml/metadata/fetch', {
            'metadata_url': 'https://93.184.216.34/metadata',
        })
        assert r.status_code == 200
        assert len(calls) == 1
        assert calls[0][0] == 'https://93.184.216.34/metadata'

    @pytest.fixture
    def saml_row(self, app):
        """A saved SAML provider with TLS verification on and no saved CA bundle."""
        from models import SSOProvider, db
        with app.app_context():
            SSOProvider.query.filter_by(provider_type='saml').delete()
            row = SSOProvider(name='rep24b-saml', provider_type='saml', saml_verify_ssl=True)
            db.session.add(row)
            db.session.commit()
            pid = row.id
        yield pid
        with app.app_context():
            SSOProvider.query.filter_by(id=pid).delete()
            db.session.commit()

    def _verify_sent(self, auth_client, monkeypatch, body):
        seen = []

        class _Resp:
            text = '<x/>'

            def raise_for_status(self):
                return None

        def fake_get(url, **kwargs):
            v = kwargs['verify']
            if isinstance(v, str):
                with open(v) as fh:
                    v = ('bundle', fh.read())
            seen.append(v)
            return _Resp()

        monkeypatch.setattr('api.v2.sso.sessions.safe_request_get', fake_get)
        monkeypatch.setattr('api.v2.sso.sessions._parse_saml_metadata', lambda _t: {})
        r = _post(auth_client, '/api/v2/sso/saml/metadata/fetch',
                  {'metadata_url': 'https://93.184.216.34/metadata', **body})
        assert r.status_code == 200, r.data
        return seen[0]

    def test_typed_skip_verify_beats_the_saved_setting(self, auth_client, monkeypatch, saml_row):
        assert self._verify_sent(auth_client, monkeypatch,
                                 {'provider_id': saml_row, 'verify_ssl': False}) is False

    def test_typed_ca_bundle_beats_the_saved_setting(self, auth_client, monkeypatch, saml_row):
        got = self._verify_sent(auth_client, monkeypatch,
                                {'provider_id': saml_row, 'verify_ssl': True, 'ca_bundle': 'PEM-TEXT'})
        assert got == ('bundle', 'PEM-TEXT')

    def test_saved_setting_applies_when_nothing_is_typed(self, auth_client, monkeypatch, saml_row, app):
        from models import SSOProvider, db
        assert self._verify_sent(auth_client, monkeypatch, {'provider_id': saml_row}) is True
        with app.app_context():
            SSOProvider.query.filter_by(id=saml_row).update({'saml_verify_ssl': False})
            db.session.commit()
        assert self._verify_sent(auth_client, monkeypatch, {'provider_id': saml_row}) is False

    def test_unknown_provider_id_uses_the_typed_values(self, auth_client, monkeypatch):
        assert self._verify_sent(auth_client, monkeypatch,
                                 {'provider_id': 987654, 'verify_ssl': False}) is False

    def test_ssl_error_message_names_the_setting_without_telling_to_tick_a_box(self, auth_client, monkeypatch):
        import requests

        def bad(url, **kwargs):
            raise requests.exceptions.SSLError('bad cert')

        monkeypatch.setattr('api.v2.sso.sessions.safe_request_get', bad)
        r = _post(auth_client, '/api/v2/sso/saml/metadata/fetch',
                  {'metadata_url': 'https://93.184.216.34/metadata'})
        assert r.status_code == 400
        assert "Enable 'Skip SSL Verification'" not in get_json(r)['message']
        assert 'turn SSL verification off' in get_json(r)['message']

    def test_saml_certificates_list(self, auth_client):
        r = auth_client.get('/api/v2/sso/saml/certificates')
        assert r.status_code == 200
        data = get_json(r).get('data', [])
        assert isinstance(data, list)
        # Should have at least the HTTPS cert entry
        if len(data) > 0:
            assert 'id' in data[0]
            assert 'label' in data[0]

    def test_sp_metadata_returns_xml(self, client):
        """GET /sso/saml/metadata is public, returns XML."""
        r = client.get('/api/v2/sso/saml/metadata')
        assert r.status_code == 200
        assert b'EntityDescriptor' in r.data or b'entityID' in r.data


# ============================================================
# Available Providers (Public)
# ============================================================
class TestSSOAvailable:
    """Public endpoint — no auth required."""

    def test_available_returns_200(self, client):
        r = client.get('/api/v2/sso/available')
        assert r.status_code == 200

    def test_available_returns_list(self, client):
        r = client.get('/api/v2/sso/available')
        data = get_json(r).get('data', [])
        assert isinstance(data, list)

    def test_available_provider_structure(self, client):
        """Enabled providers should have expected keys."""
        r = client.get('/api/v2/sso/available')
        data = get_json(r).get('data', [])
        for p in data:
            assert 'id' in p
            assert 'provider_type' in p
            assert 'display_name' in p


# ============================================================
# SSO Login Initiation
# ============================================================
class TestSSOLogin:
    """Test SSO login initiation endpoint."""

    def test_login_ldap_returns_error(self, client):
        """LDAP uses /sso/ldap/login, not /sso/login/ldap."""
        r = client.get('/api/v2/sso/login/ldap')
        assert r.status_code == 400

    def test_login_invalid_type(self, client):
        r = client.get('/api/v2/sso/login/kerberos')
        assert r.status_code in (400, 404)


# ============================================================
# SSO Callback
# ============================================================
class TestSSOCallback:
    """Test SSO callback endpoint."""

    def test_callback_invalid_type_redirects(self, client):
        r = client.get('/api/v2/sso/callback/kerberos')
        assert r.status_code == 302
        assert 'error' in r.headers.get('Location', '')

    def test_callback_oauth2_no_provider(self, client):
        """No enabled OAuth2 provider → redirect with error."""
        r = client.get('/api/v2/sso/callback/oauth2')
        assert r.status_code == 302


# ============================================================
# LDAP Login
# ============================================================
class TestLDAPLoginRoutes:
    """Test LDAP login endpoint."""

    def test_ldap_login_missing_credentials(self, client):
        r = _post(client, '/api/v2/sso/ldap/login', {})
        assert r.status_code == 400

    def test_ldap_login_missing_password(self, client):
        r = _post(client, '/api/v2/sso/ldap/login', {'username': 'alice'})
        assert r.status_code == 400

    def test_ldap_login_no_enabled_provider(self, client):
        """No enabled LDAP provider → 400."""
        r = _post(client, '/api/v2/sso/ldap/login', {
            'username': 'alice',
            'password': 'test123',
        })
        assert r.status_code == 400

    def test_ldap_login_error_is_generic(self, client):
        """Error messages should not reveal user existence."""
        r = _post(client, '/api/v2/sso/ldap/login', {
            'username': 'alice',
            'password': 'wrong',
        })
        if r.status_code == 401:
            msg = get_json(r).get('message', '').lower()
            assert 'not found' not in msg
            assert 'invalid password' not in msg

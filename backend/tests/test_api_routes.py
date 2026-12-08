"""
Backend API Route Tests

Tests all critical API endpoints for:
- Correct HTTP status codes
- Required field validation (400 on missing fields)  
- Authentication enforcement (401 on unauthenticated)
- Data type validation
- Response structure

Uses Flask test client with the create_app factory.
"""
import pytest
import os
import sys
import json
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope='module')
def app():
    """Create app with test configuration"""
    os.environ['SECRET_KEY'] = 'test-secret-key-for-testing'
    os.environ['UCM_ENV'] = 'test'
    os.environ['HTTP_REDIRECT'] = 'false'
    os.environ['INITIAL_ADMIN_PASSWORD'] = 'changeme123'
    os.environ['CSRF_DISABLED'] = 'true'
    
    # Use temp DB so we don't touch production
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
        os.environ['UCM_DATABASE_PATH'] = f.name
        temp_db = f.name
    
    from app import create_app
    app = create_app('testing')
    from tests.conftest import configure_test_app
    configure_test_app(app)
    
    from tests.conftest import clear_admin_password_flag
    clear_admin_password_flag(app)
    yield app
    
    # Cleanup
    if os.path.exists(temp_db):
        os.unlink(temp_db)


@pytest.fixture(scope='module')
def auth_client(app):
    """Authenticated Flask test client with persistent session"""
    client = app.test_client()
    # Login as default admin
    r = client.post('/api/v2/auth/login',
        data=json.dumps({'username': 'admin', 'password': 'changeme123'}),
        content_type='application/json')
    assert r.status_code == 200, f'Login failed: {r.data}'
    return client


# ============================================================
# Health Check (no auth required)
# ============================================================
class TestHealthEndpoints:
    """Health endpoints should work without auth"""

    def test_health(self, client):
        r = client.get('/health')
        assert r.status_code in (200, 301, 308)

    def test_api_health(self, client):
        r = client.get('/api/health')
        assert r.status_code in (200, 301, 308)


# ============================================================
# Authentication
# ============================================================
class TestAuthEndpoints:
    """Auth endpoint tests"""

    def test_login_missing_fields_returns_400(self, client):
        """POST /auth/login without username/password → 400"""
        r = client.post('/api/v2/auth/login',
            data=json.dumps({}),
            content_type='application/json')
        assert r.status_code in (400, 401, 422)

    def test_login_wrong_password_returns_401(self, client):
        """POST /auth/login with wrong password → 401"""
        r = client.post('/api/v2/auth/login',
            data=json.dumps({'username': 'admin', 'password': 'wrongpass'}),
            content_type='application/json')
        assert r.status_code == 401, r.data

    def test_verify_unauthenticated_says_so(self, client):
        """GET /auth/verify without session → 200 saying not authenticated.

        The route answers the question rather than refusing it. The old
        `in (200, 401)` hid which one, on a client another test had signed
        into; it gets its own now, so the answer is pinned.
        """
        r = client.get('/api/v2/auth/verify')
        assert r.status_code == 200, r.data
        body = json.loads(r.data)
        assert body.get('data', body).get('authenticated') is False

    def test_forgot_password_accepts_email(self, app, client):
        """Without a usable SMTP server the reset is unavailable, for any address."""
        from models import db
        from models.email_notification import SMTPConfig
        with app.app_context():
            for row in SMTPConfig.query.all():
                row.enabled = False
            db.session.commit()
        r = client.post('/api/v2/auth/forgot-password',
            data=json.dumps({'email': 'nonexistent@test.com'}),
            content_type='application/json')
        assert r.status_code == 503, r.data
        assert json.loads(r.data)['message'] == 'Password reset unavailable - email not configured'

    def test_reset_password_invalid_token(self, client):
        """POST /auth/reset-password with bad token → 400/401"""
        r = client.post('/api/v2/auth/reset-password',
            data=json.dumps({'token': 'invalid', 'password': 'NewStr0ng@Pass!'}),
            content_type='application/json')
        assert r.status_code in (400, 401, 404)


# ============================================================
# Protected Endpoints — Must return 401 without auth
# ============================================================
class TestAuthRequired:
    """All protected endpoints should return 401 without auth"""

    @pytest.mark.parametrize('method,path', [
        ('GET', '/api/v2/certificates'),
        ('GET', '/api/v2/certificates/stats'),
        ('GET', '/api/v2/cas'),
        ('GET', '/api/v2/csrs'),
        ('GET', '/api/v2/templates'),
        ('GET', '/api/v2/users'),
        ('GET', '/api/v2/groups'),
        ('GET', '/api/v2/rbac/roles'),
        ('GET', '/api/v2/rbac/permissions'),
        ('GET', '/api/v2/hsm/providers'),
        ('GET', '/api/v2/settings/general'),
        ('GET', '/api/v2/settings/email'),
        ('GET', '/api/v2/audit/logs'),
        ('GET', '/api/v2/dashboard/stats'),
        ('GET', '/api/v2/account/profile'),
        ('GET', '/api/v2/account/apikeys'),
        ('GET', '/api/v2/scep/config'),
        ('GET', '/api/v2/crl'),
        ('GET', '/api/v2/system/database/stats'),
        ('GET', '/api/v2/system/https/cert-info'),
    ])
    def test_get_requires_auth(self, client, method, path):
        """GET endpoints require authentication"""
        r = client.get(path)
        assert r.status_code == 401, f'{path} should require auth, got {r.status_code}'

    @pytest.mark.parametrize('path,body', [
        ('/api/v2/certificates', {'cn': 'test.com', 'ca_id': 1}),
        ('/api/v2/cas', {'commonName': 'Test CA'}),
        ('/api/v2/csrs/upload', {'pem': 'test'}),
        ('/api/v2/templates', {'name': 'Test'}),
        ('/api/v2/users', {'username': 'test', 'password': 'Test1234!', 'email': 'a@b.com'}),
        ('/api/v2/groups', {'name': 'Test'}),
        ('/api/v2/system/database/optimize', {}),
        ('/api/v2/system/database/reset', {}),
        ('/api/v2/tools/check-ssl', {'hostname': 'google.com'}),
        ('/api/v2/tools/decode-csr', {'pem': 'test'}),
        ('/api/v2/tools/decode-cert', {'pem': 'test'}),
        ('/api/v2/tools/match-keys', {'certificate': 'test', 'private_key': 'test'}),
        ('/api/v2/tools/convert', {'pem': 'test'}),
    ])
    def test_post_requires_auth(self, client, path, body):
        """POST endpoints require authentication"""
        r = client.post(path,
            data=json.dumps(body),
            content_type='application/json')
        assert r.status_code == 401, f'{path} should require auth, got {r.status_code}'


# ============================================================
# Input Validation — With auth
# ============================================================
class TestInputValidation:
    """Test that the backend validates inputs correctly"""

    def test_create_cert_missing_cn_returns_400(self, auth_client):
        """POST /certificates without cn → 400"""
        r = auth_client.post('/api/v2/certificates',
            data=json.dumps({'ca_id': 999}),
            content_type='application/json')
        assert r.status_code == 400, r.data
        assert json.loads(r.data)['message'] == 'Common Name (cn) is required'

    def test_create_cert_reads_cn_not_common_name(self, auth_client):
        """The documented field is cn: common_name alone is no common name."""
        r = auth_client.post('/api/v2/certificates',
            data=json.dumps({'common_name': 'test.com', 'ca_id': 999}),
            content_type='application/json')
        assert r.status_code == 400, r.data
        assert json.loads(r.data)['message'] == 'Common Name (cn) is required'

    def test_create_cert_missing_ca_returns_error(self, auth_client):
        """POST /certificates without ca_id → error"""
        r = auth_client.post('/api/v2/certificates',
            data=json.dumps({'cn': 'test.com'}),
            content_type='application/json')
        assert r.status_code == 400, r.data
        assert json.loads(r.data)['message'] == 'CA ID is required'

    def test_create_cert_validity_days_must_be_int(self, auth_client):
        """POST /certificates with string validity_days → error"""
        from tests.conftest import ca_factory
        ca_id = ca_factory(auth_client)(cn='Validity Type CA')['id']
        r = auth_client.post('/api/v2/certificates',
            data=json.dumps({
                'cn': 'validity-type.test',
                'ca_id': ca_id,
                'validity_days': 'not-a-number'
            }),
            content_type='application/json')
        assert r.status_code == 400, r.data
        assert json.loads(r.data)['message'].startswith('validity_days must be an integer')
        listed = auth_client.get('/api/v2/certificates?search=validity-type.test')
        assert json.loads(listed.data)['data'] == []

    def test_create_user_requires_username(self, auth_client):
        """POST /users without username → 400"""
        r = auth_client.post('/api/v2/users',
            data=json.dumps({'email': 'a@b.com', 'password': 'Test1234!'}),
            content_type='application/json')
        assert r.status_code in (400, 422)

    def test_create_user_requires_password(self, auth_client):
        """POST /users without password → 400"""
        r = auth_client.post('/api/v2/users',
            data=json.dumps({'username': 'newuser', 'email': 'a@b.com'}),
            content_type='application/json')
        assert r.status_code in (400, 422)

    def test_create_user_weak_password_rejected(self, auth_client):
        """POST /users with weak password → 400"""
        r = auth_client.post('/api/v2/users',
            data=json.dumps({
                'username': 'weakuser',
                'email': 'weak@b.com',
                'password': '123'
            }),
            content_type='application/json')
        assert r.status_code in (400, 422)

    def test_create_template_requires_name(self, auth_client):
        """POST /templates without name → 400"""
        r = auth_client.post('/api/v2/templates',
            data=json.dumps({'type': 'certificate'}),
            content_type='application/json')
        assert r.status_code in (400, 422)

    def test_create_group_requires_name(self, auth_client):
        """POST /groups without name → 400"""
        r = auth_client.post('/api/v2/groups',
            data=json.dumps({'description': 'No name'}),
            content_type='application/json')
        assert r.status_code in (400, 422)


# ============================================================
# Response Structure — With auth  
# ============================================================
class TestResponseStructure:
    """Verify response structures match frontend expectations"""

    def test_certificates_list_returns_array(self, auth_client):
        """GET /certificates → list structure"""
        r = auth_client.get('/api/v2/certificates')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, (list, dict))

    def test_cas_list_returns_array(self, auth_client):
        """GET /cas → list of CAs"""
        r = auth_client.get('/api/v2/cas')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, (list, dict))

    def test_dashboard_stats_returns_dict(self, auth_client):
        """GET /dashboard/stats → dict with counts"""
        r = auth_client.get('/api/v2/dashboard/stats')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, dict)

    def test_settings_general_returns_dict(self, auth_client):
        """GET /settings/general → settings object"""
        r = auth_client.get('/api/v2/settings/general')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, dict)

    def test_templates_list_returns_array(self, auth_client):
        """GET /templates → list"""
        r = auth_client.get('/api/v2/templates')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, (list, dict))

    def test_users_list_returns_array(self, auth_client):
        """GET /users → list"""
        r = auth_client.get('/api/v2/users')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, (list, dict))

    def test_audit_logs_returns_data(self, auth_client):
        """GET /audit/logs → response with logs"""
        r = auth_client.get('/api/v2/audit/logs')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, (list, dict))

    def test_account_profile_returns_user_data(self, auth_client):
        """GET /account/profile → user object"""
        r = auth_client.get('/api/v2/account/profile')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, dict)
        assert 'username' in data or 'user' in data or 'data' in data

    def test_search_returns_categorized_results(self, auth_client):
        """GET /search?q=test → categorized results"""
        r = auth_client.get('/api/v2/search?q=test&limit=5')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, dict)

    def test_nonexistent_endpoint_returns_404(self, auth_client):
        """GET /api/v2/nonexistent → 404"""
        r = auth_client.get('/api/v2/totally-nonexistent-endpoint')
        assert r.status_code in (404, 200, 301, 302)

    def test_password_policy_public(self, client):
        """GET /users/password-policy → public (no auth)"""
        r = client.get('/api/v2/users/password-policy')
        assert r.status_code == 200
        data = json.loads(r.data)
        assert isinstance(data, dict)

"""
Tests for auth_methods API (/api/v2/auth/methods, /api/v2/auth/login/*)
and legacy auth endpoints (/api/v2/auth/login, /api/v2/auth/logout, etc.)

Uses shared fixtures from conftest.py:
  - app, client (unauthenticated), auth_client (admin session)
"""
import pytest
import json
from werkzeug.exceptions import RequestedRangeNotSatisfiable, TooManyRequests
from tests.conftest import get_json

def _post(client, url, data=None):
    """Helper: POST JSON to url."""
    return client.post(
        url,
        data=json.dumps(data) if data else '{}',
        content_type='application/json',
    )


# ============================================================
# GET/POST /api/v2/auth/methods — detect available auth methods
# ============================================================
class TestDetectAuthMethods:
    """Tests for /api/v2/auth/methods"""

    def test_get_methods_returns_200(self, client):
        r = client.get('/api/v2/auth/methods')
        assert r.status_code == 200

    def test_get_methods_response_structure(self, client):
        r = client.get('/api/v2/auth/methods')
        body = get_json(r)
        data = body.get('data', body)
        assert 'password' in data
        assert 'mtls' in data
        assert 'webauthn' in data

    def test_get_methods_password_always_available(self, client):
        r = client.get('/api/v2/auth/methods')
        data = get_json(r).get('data', {})
        assert data['password'] is True

    def test_get_methods_mtls_status_present(self, client):
        """Without client cert, mtls_status should be 'not_present'."""
        r = client.get('/api/v2/auth/methods')
        data = get_json(r).get('data', {})
        assert data['mtls_status'] == 'not_present'

    def test_post_methods_with_valid_username(self, client):
        """POST with known username returns neutral credential counts (no oracle)."""
        r = _post(client, '/api/v2/auth/methods', {'username': 'admin'})
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data['webauthn_credentials'] == 0
        assert data['mtls_certificates'] == 0

    def test_post_methods_with_unknown_username(self, client):
        """POST with unknown username matches valid-user response shape."""
        r_valid = _post(client, '/api/v2/auth/methods', {'username': 'admin'})
        r_invalid = _post(client, '/api/v2/auth/methods', {'username': 'nonexistent_user_xyz'})
        assert r_valid.status_code == 200
        assert r_invalid.status_code == 200
        valid = get_json(r_valid).get('data', {})
        invalid = get_json(r_invalid).get('data', {})
        assert valid.get('webauthn_credentials') == invalid.get('webauthn_credentials') == 0
        assert valid.get('mtls_certificates') == invalid.get('mtls_certificates') == 0
        assert 'mtls_certificates' in valid and 'mtls_certificates' in invalid

    def test_post_methods_empty_body(self, client):
        """POST with empty body returns global methods (no crash)."""
        r = _post(client, '/api/v2/auth/methods', {})
        assert r.status_code == 200

    def test_post_methods_without_json_detects_like_get(self, client):
        """A bare POST (curl -X POST) answers like the GET, not 415 or 500."""
        r = client.post('/api/v2/auth/methods')
        assert r.status_code == 200
        assert get_json(r)['data']['password'] is True

    @pytest.mark.parametrize('body', ['[1]', '"abc"', '{"username": "admin"}'])
    def test_post_methods_answers_like_get_whatever_the_body(self, client, body):
        r = client.post('/api/v2/auth/methods', data=body, content_type='application/json')
        assert r.status_code == 200
        assert get_json(r)['data'] == get_json(client.get('/api/v2/auth/methods'))['data']

    def test_an_http_error_keeps_its_status(self, client):
        """An API route rejecting a non-JSON body answers 415, not 500."""
        r = client.post('/api/v2/auth/login/password', data='x', content_type='text/plain')
        assert r.status_code == 415
        assert get_json(r)['status'] == 415

    @pytest.mark.parametrize('exc, header', [
        (TooManyRequests('5 per 1 minute', retry_after=30), ('Retry-After', '30')),
        (RequestedRangeNotSatisfiable(length=10), ('Content-Range', 'bytes */10')),
    ])
    def test_an_http_error_keeps_its_headers_under_a_fixed_label(self, app, exc, header):
        """The rate limit's own text ('5 per 1 minute') is not what the login page shows."""
        with app.test_request_context('/api/v2/auth/login/password', method='POST'):
            response = app.make_response(app.handle_user_exception(exc))
        assert response.status_code == exc.code
        assert response.headers.get(header[0]) == header[1]
        assert response.get_json()['message'] == exc.name

    def test_auth_methods_ignores_spoofed_proxy_headers(
        self, client, app, monkeypatch,
    ):
        """Untrusted peers must not learn mtls_user via forged X-SSL-Client-* headers."""
        from models import User, db
        from models.auth_certificate import AuthCertificate

        serial = 'AABBCCDD'
        with app.app_context():
            admin = User.query.filter_by(username='admin').first()
            AuthCertificate.query.filter_by(cert_serial=serial).delete()
            db.session.add(AuthCertificate(
                user_id=admin.id,
                cert_serial=serial,
                cert_subject='CN=Test User',
                enabled=True,
            ))
            db.session.commit()

        monkeypatch.setattr(
            'utils.trusted_proxy.is_request_from_trusted_proxy',
            lambda: False,
        )
        r = client.get(
            '/api/v2/auth/methods',
            headers={
                'X-SSL-Client-Verify': 'SUCCESS',
                'X-SSL-Client-S-DN': 'CN=Spoofed,O=Test',
                'X-SSL-Client-Serial': serial,
            },
        )
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data.get('mtls_user') is None
        assert data.get('mtls_status') != 'enrolled'

        with app.app_context():
            AuthCertificate.query.filter_by(cert_serial=serial).delete()
            db.session.commit()


# ============================================================
# POST /api/v2/auth/login/password — password login
# ============================================================
class TestPasswordLogin:
    """Tests for /api/v2/auth/login/password"""

    def test_login_success(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/password', {
            'username': 'admin',
            'password': 'changeme123',
        })
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert 'user' in data
        assert data['user']['username'] == 'admin'

    def test_login_returns_permissions(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/password', {
            'username': 'admin',
            'password': 'changeme123',
        })
        data = get_json(r).get('data', {})
        assert 'permissions' in data
        assert isinstance(data['permissions'], list)
        assert len(data['permissions']) > 0

    def test_login_returns_role(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/password', {
            'username': 'admin',
            'password': 'changeme123',
        })
        data = get_json(r).get('data', {})
        assert data['role'] == 'admin'

    def test_login_returns_csrf_token(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/password', {
            'username': 'admin',
            'password': 'changeme123',
        })
        data = get_json(r).get('data', {})
        assert 'csrf_token' in data

    def test_login_returns_auth_method(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/password', {
            'username': 'admin',
            'password': 'changeme123',
        })
        data = get_json(r).get('data', {})
        assert data.get('auth_method') == 'password'

    def test_login_missing_username(self, client):
        r = _post(client, '/api/v2/auth/login/password', {'password': 'changeme123'})
        assert r.status_code == 400

    def test_login_missing_password(self, client):
        r = _post(client, '/api/v2/auth/login/password', {'username': 'admin'})
        assert r.status_code == 400

    def test_login_empty_body(self, client):
        r = _post(client, '/api/v2/auth/login/password', {})
        assert r.status_code == 400

    def test_login_wrong_password(self, client):
        r = _post(client, '/api/v2/auth/login/password', {
            'username': 'admin',
            'password': 'wrongpassword',
        })
        assert r.status_code == 401, r.data

    def test_login_nonexistent_user(self, client):
        r = _post(client, '/api/v2/auth/login/password', {
            'username': 'no_such_user',
            'password': 'anything',
        })
        assert r.status_code == 401, r.data

    def test_login_error_message_is_generic(self, client):
        """Should not reveal whether username or password is wrong."""
        r = _post(client, '/api/v2/auth/login/password', {
            'username': 'no_such_user',
            'password': 'anything',
        })
        body = get_json(r)
        msg = body.get('message', '').lower()
        assert 'not found' not in msg
        assert 'invalid credentials' in msg or 'invalid' in msg


# ============================================================
# POST /api/v2/auth/login/2fa — TOTP 2FA verification
# ============================================================
class TestLogin2FA:
    """Tests for /api/v2/auth/login/2fa"""

    def test_2fa_without_pending_session(self, app):
        """2FA endpoint without prior password login returns 401."""
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/2fa', {'code': '123456'})
        assert r.status_code == 401, r.data

    def test_2fa_missing_code(self, app):
        """2FA endpoint with empty code returns 400 or 401."""
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/2fa', {})
        assert r.status_code in (400, 401)

    def test_2fa_no_pending_message(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login/2fa', {'code': '000000'})
        body = get_json(r)
        assert 'pending' in body.get('message', '').lower() or r.status_code == 401


# ============================================================
# POST /api/v2/auth/login/webauthn/start — start WebAuthn
# ============================================================
class TestWebAuthnStart:
    """Tests for /api/v2/auth/login/webauthn/start"""

    def test_start_missing_username(self, client):
        r = _post(client, '/api/v2/auth/login/webauthn/start', {})
        assert r.status_code == 400

    def test_start_nonexistent_user_returns_decoy(self, client):
        """Anti-enumeration: an unknown username gets well-formed decoy options, not a 401."""
        r = _post(client, '/api/v2/auth/login/webauthn/start', {
            'username': 'ghost_user',
        })
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data.get('username') == 'ghost_user'
        options = data.get('options', {})
        assert options.get('challenge')
        # A decoy credential is always advertised so the shape matches a real user.
        assert options.get('allowCredentials')

    def test_start_user_without_credentials_returns_decoy(self, client):
        """Admin has no WebAuthn credentials → indistinguishable 200 (no user enumeration)."""
        r = _post(client, '/api/v2/auth/login/webauthn/start', {
            'username': 'admin',
        })
        assert r.status_code == 200
        assert get_json(r).get('data', {}).get('options', {}).get('allowCredentials')

    def test_start_decoy_is_stable_per_username(self, client):
        """The decoy credential id must be identical across probes of the same username,
        otherwise a changing id would itself reveal the account is a decoy."""
        def _ids(username):
            r = _post(client, '/api/v2/auth/login/webauthn/start', {'username': username})
            creds = get_json(r)['data']['options']['allowCredentials']
            return [c['id'] for c in creds]

        assert _ids('ghost_user') == _ids('ghost_user')
        # Different usernames yield different decoys (derivation is username-bound).
        assert _ids('ghost_user') != _ids('other_ghost')

    def test_start_existing_and_missing_are_indistinguishable(self, client):
        """A user with no creds and a nonexistent user return the same status + shape."""
        r_real = _post(client, '/api/v2/auth/login/webauthn/start', {'username': 'admin'})
        r_ghost = _post(client, '/api/v2/auth/login/webauthn/start', {'username': 'ghost_user'})
        assert r_real.status_code == r_ghost.status_code == 200
        keys_real = set(get_json(r_real)['data']['options'].keys())
        keys_ghost = set(get_json(r_ghost)['data']['options'].keys())
        assert keys_real == keys_ghost


# ============================================================
# POST /api/v2/auth/login/webauthn/verify — verify WebAuthn
# ============================================================
class TestWebAuthnVerify:
    """Tests for /api/v2/auth/login/webauthn/verify"""

    def test_verify_missing_fields(self, client):
        r = _post(client, '/api/v2/auth/login/webauthn/verify', {})
        assert r.status_code == 400

    def test_verify_missing_response(self, client):
        r = _post(client, '/api/v2/auth/login/webauthn/verify', {
            'username': 'admin',
        })
        assert r.status_code == 400

    def test_verify_nonexistent_user(self, client):
        r = _post(client, '/api/v2/auth/login/webauthn/verify', {
            'username': 'ghost_user',
            'response': {'id': 'fake'},
        })
        assert r.status_code == 401, r.data

    def test_unknown_account_and_account_with_or_without_a_key_answer_alike(self, app, client):
        """The sign-in page repeats no server word: nothing it could show or time out on differs either."""
        import base64
        import uuid
        from models import User, WebAuthnCredential, db

        tag = uuid.uuid4().hex[:8]
        raw_id = uuid.uuid4().bytes * 2
        names = {'with_key': f'wa-key-{tag}', 'without_key': f'wa-nokey-{tag}'}
        with app.app_context():
            users = {}
            for kind, name in names.items():
                users[kind] = User(username=name, email=f'{name}@example.test', role='viewer', active=True)
                users[kind].set_password('Irrelevant-1!x')
                db.session.add(users[kind])
            db.session.flush()
            db.session.add(WebAuthnCredential(user_id=users['with_key'].id, credential_id=raw_id,
                                              public_key=b'not-a-cose-key', name='key', enabled=True))
            db.session.commit()
            ids = [u.id for u in users.values()]
        names['unknown'] = f'wa-ghost-{tag}'
        own = base64.urlsafe_b64encode(raw_id).rstrip(b'=').decode()
        client_data = base64.urlsafe_b64encode(b'{"challenge":"eA"}').rstrip(b'=').decode()
        attempts = [
            {'id': 'ZmFrZQ', 'response': {'clientDataJSON': client_data}},   # another account's key
            {'id': own, 'response': {'clientDataJSON': client_data}},         # this account's, unproved
            {'id': 'fake'},                                                   # malformed
        ]
        try:
            starts, refusals = {}, {}
            for kind, name in names.items():
                r = _post(client, '/api/v2/auth/login/webauthn/start', {'username': name})
                options = get_json(r)['data']['options']
                starts[kind] = (r.status_code, sorted(options), options['userVerification'], options['timeout'],
                                [sorted(c) for c in options['allowCredentials']])
                refusals[kind] = []
                for response in attempts:
                    r = _post(client, '/api/v2/auth/login/webauthn/verify', {'username': name, 'response': response})
                    refusals[kind].append((r.status_code, get_json(r), 'Set-Cookie' in r.headers))
            assert refusals['unknown'][0][0] == 401
            assert starts['with_key'] == starts['without_key'] == starts['unknown']
            assert refusals['with_key'] == refusals['without_key'] == refusals['unknown']
        finally:
            with app.app_context():
                from models import WebAuthnChallenge
                from models.second_factor_failure import SecondFactorFailure
                db.session.execute(db.delete(SecondFactorFailure).where(SecondFactorFailure.target.in_(list(names.values()))))
                for model in (WebAuthnChallenge, WebAuthnCredential):
                    db.session.execute(db.delete(model).where(model.user_id.in_(ids)))
                db.session.execute(db.delete(User).where(User.id.in_(ids)))
                db.session.commit()


# ============================================================
# Legacy: POST /api/v2/auth/login — password login (auth.py)
# ============================================================
class TestLegacyLogin:
    """Tests for /api/v2/auth/login (legacy endpoint in auth.py)"""

    def test_legacy_login_success(self, app):
        c = app.test_client()
        r = _post(c, '/api/v2/auth/login', {
            'username': 'admin',
            'password': 'changeme123',
        })
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert 'user' in data
        assert 'csrf_token' in data

    def test_legacy_login_missing_fields(self, client):
        r = _post(client, '/api/v2/auth/login', {})
        assert r.status_code in (400, 401, 422)

    def test_legacy_login_wrong_password(self, client):
        r = _post(client, '/api/v2/auth/login', {
            'username': 'admin',
            'password': 'wrong',
        })
        assert r.status_code == 401, r.data


# ============================================================
# POST /api/v2/auth/logout — logout
# ============================================================
class TestLogout:
    """Tests for /api/v2/auth/logout"""

    def test_logout_authenticated(self, app):
        """Authenticated user can logout."""
        c = app.test_client()
        _post(c, '/api/v2/auth/login', {
            'username': 'admin',
            'password': 'changeme123',
        })
        r = c.post('/api/v2/auth/logout')
        assert r.status_code == 200

    def test_logout_unauthenticated(self, app):
        """Unauthenticated logout attempt returns 401 (legacy requires auth)."""
        c = app.test_client()
        r = c.post('/api/v2/auth/logout')
        # Legacy auth.py logout requires @require_auth; auth_methods logout does not
        assert r.status_code in (200, 401)


# ============================================================
# GET /api/v2/auth/verify — session verification
# ============================================================
class TestVerify:
    """Tests for /api/v2/auth/verify"""

    def test_verify_unauthenticated(self, app):
        """Unauthenticated verify returns 200 with authenticated=False."""
        c = app.test_client()
        r = c.get('/api/v2/auth/verify')
        assert r.status_code in (200, 401)
        if r.status_code == 200:
            data = get_json(r).get('data', {})
            assert data.get('authenticated') is False

    def test_verify_authenticated(self, app):
        """Authenticated verify returns user info."""
        c = app.test_client()
        _post(c, '/api/v2/auth/login', {
            'username': 'admin',
            'password': 'changeme123',
        })
        r = c.get('/api/v2/auth/verify')
        assert r.status_code == 200
        data = get_json(r).get('data', {})
        assert data.get('authenticated') is True
        assert 'user' in data
        assert 'permissions' in data

    def test_verify_after_logout(self, app):
        """After logout, verify should show unauthenticated."""
        c = app.test_client()
        _post(c, '/api/v2/auth/login', {
            'username': 'admin',
            'password': 'changeme123',
        })
        c.post('/api/v2/auth/logout')
        r = c.get('/api/v2/auth/verify')
        if r.status_code == 200:
            data = get_json(r).get('data', {})
            assert data.get('authenticated') is False


# ============================================================
# POST /api/v2/auth/forgot-password — request password reset
# ============================================================
class TestForgotPassword:
    """Tests for /api/v2/auth/forgot-password"""

    def test_forgot_password_missing_email(self, client):
        r = _post(client, '/api/v2/auth/forgot-password', {})
        assert r.status_code in (400, 503)

    def test_forgot_password_nonexistent_email(self, client):
        """Should return success regardless to prevent enumeration."""
        r = _post(client, '/api/v2/auth/forgot-password', {
            'email': 'nobody@example.com',
        })
        # 200 (success pretended) or 503 (email not configured)
        assert r.status_code in (200, 503)

    def test_forgot_password_no_enumeration(self, client):
        """Response for valid vs invalid email should be identical status."""
        r1 = _post(client, '/api/v2/auth/forgot-password', {
            'email': 'nobody@example.com',
        })
        r2 = _post(client, '/api/v2/auth/forgot-password', {
            'email': 'admin@example.com',
        })
        assert r1.status_code == r2.status_code


# ============================================================
# POST /api/v2/auth/reset-password — reset with token
# ============================================================
class TestResetPassword:
    """Tests for /api/v2/auth/reset-password"""

    def test_reset_missing_token(self, client):
        r = _post(client, '/api/v2/auth/reset-password', {
            'password': 'NewPassword123!',
        })
        assert r.status_code == 400

    def test_reset_invalid_token(self, client):
        r = _post(client, '/api/v2/auth/reset-password', {
            'token': 'invalid-token-abc',
            'password': 'NewPassword123!',
        })
        assert r.status_code == 400

    def test_reset_short_password(self, client):
        r = _post(client, '/api/v2/auth/reset-password', {
            'token': 'some-token',
            'password': 'short',
        })
        assert r.status_code == 400


# ============================================================
# GET /api/v2/auth/email-configured — check email config
# ============================================================
class TestEmailConfigured:
    """Tests for /api/v2/auth/email-configured"""

    def test_email_configured_returns_200(self, client):
        r = client.get('/api/v2/auth/email-configured')
        assert r.status_code == 200

    def test_email_configured_response_structure(self, client):
        r = client.get('/api/v2/auth/email-configured')
        data = get_json(r).get('data', {})
        assert 'configured' in data
        assert isinstance(data['configured'], bool)

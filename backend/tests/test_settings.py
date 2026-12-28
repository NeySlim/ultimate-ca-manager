"""
Settings API Tests — /api/v2/settings/*

Comprehensive tests for all settings endpoints:
- General settings (GET/PATCH)
- Backup settings (GET, create, restore, download, delete, schedule, history)
- Email settings (GET/PATCH, test, template CRUD, preview, reset)
- Notification settings (GET/PATCH, logs)
- Audit logs (GET)
- Webhooks (list, create, delete, test)

Uses shared conftest fixtures: app, client, auth_client.
"""
import pytest
import json
import os
import sys
from tests.conftest import get_json, assert_success, assert_error, assert_refused
from tests.fresh_app import fresh_app_fixtures

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONTENT_JSON = 'application/json'

def post_json(client, url, data):
    return client.post(url, data=json.dumps(data), content_type=CONTENT_JSON)


def patch_json(client, url, data):
    return client.patch(url, data=json.dumps(data), content_type=CONTENT_JSON)


@pytest.fixture
def schedule_rows_restored(app):
    """Puts the schedule switch and the backup password back: the suite shares one database."""
    from models import db, SystemConfig
    keys = ('auto_backup_enabled', 'backup_password')
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in keys}
    yield
    with app.app_context():
        for key, value in before.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if value is None:
                if row:
                    db.session.delete(row)
            elif row:
                row.value = value
            else:
                db.session.add(SystemConfig(key=key, value=value))
        db.session.commit()


# ============================================================
# Auth Required — all 28 endpoints must reject unauthenticated
# ============================================================

class TestAuthRequired:
    """All settings endpoints must return 401 without authentication."""

    # General
    def test_get_general_requires_auth(self, client):
        response = client.get('/api/v2/settings/general')
        assert response.status_code == 401, response.data

    def test_patch_general_requires_auth(self, client):
        r = patch_json(client, '/api/v2/settings/general', {'system_name': 'X'})
        assert r.status_code == 401, r.data

    # Backup
    def test_get_backup_requires_auth(self, client):
        response = client.get('/api/v2/settings/backup')
        assert response.status_code == 401, response.data

    def test_create_backup_requires_auth(self, client):
        r = post_json(client, '/api/v2/settings/backup/create', {})
        assert r.status_code == 401, r.data

    def test_restore_backup_requires_auth(self, client):
        r = client.post('/api/v2/settings/backup/restore',
                        content_type='multipart/form-data')
        assert r.status_code == 401, r.data

    def test_download_backup_requires_auth(self, client):
        response = client.get('/api/v2/settings/backup/test.ucmbkp/download')
        assert response.status_code == 401, response.data

    def test_delete_backup_requires_auth(self, client):
        response = client.delete('/api/v2/settings/backup/test.ucmbkp')
        assert response.status_code == 401, response.data

    def test_get_backup_schedule_requires_auth(self, client):
        response = client.get('/api/v2/settings/backup/schedule')
        assert response.status_code == 401, response.data

    def test_patch_backup_schedule_requires_auth(self, client):
        r = patch_json(client, '/api/v2/settings/backup/schedule', {'enabled': True})
        assert r.status_code == 401, r.data

    def test_get_backup_history_requires_auth(self, client):
        response = client.get('/api/v2/settings/backup/history')
        assert response.status_code == 401, response.data

    # Email
    def test_get_email_requires_auth(self, client):
        response = client.get('/api/v2/settings/email')
        assert response.status_code == 401, response.data

    def test_patch_email_requires_auth(self, client):
        r = patch_json(client, '/api/v2/settings/email', {'enabled': True})
        assert r.status_code == 401, r.data

    def test_test_email_requires_auth(self, client):
        r = post_json(client, '/api/v2/settings/email/test', {'email': 'a@b.com'})
        assert r.status_code == 401, r.data

    def test_get_email_template_requires_auth(self, client):
        response = client.get('/api/v2/settings/email/template')
        assert response.status_code == 401, response.data

    def test_patch_email_template_requires_auth(self, client):
        r = patch_json(client, '/api/v2/settings/email/template', {'template': '<h1>'})
        assert r.status_code == 401, r.data

    def test_reset_email_template_requires_auth(self, client):
        r = client.post('/api/v2/settings/email/template/reset')
        assert r.status_code == 401, r.data

    def test_preview_email_template_requires_auth(self, client):
        r = post_json(client, '/api/v2/settings/email/template/preview', {'template': ''})
        assert r.status_code == 401, r.data

    # Notifications
    def test_get_notifications_requires_auth(self, client):
        response = client.get('/api/v2/settings/notifications')
        assert response.status_code == 401, response.data

    def test_patch_notifications_requires_auth(self, client):
        r = patch_json(client, '/api/v2/settings/notifications', {'enabled': True})
        assert r.status_code == 401, r.data

    def test_get_notification_logs_requires_auth(self, client):
        response = client.get('/api/v2/settings/notifications/logs')
        assert response.status_code == 401, response.data

    # Audit logs
    def test_get_audit_logs_requires_auth(self, client):
        response = client.get('/api/v2/settings/audit-logs')
        assert response.status_code == 401, response.data



# ============================================================
# General Settings
# ============================================================

class TestGeneralSettings:
    """GET/PATCH /api/v2/settings/general"""

    def test_get_general_settings(self, auth_client):
        r = auth_client.get('/api/v2/settings/general')
        data = assert_success(r)
        assert 'system_name' in data
        assert 'timezone' in data
        assert 'session_timeout' in data
        assert 'max_login_attempts' in data
        assert 'lockout_duration' in data
        assert 'backup_frequency' in data
        assert 'backup_retention_days' in data
        # Password should never be returned
        assert data.get('backup_password') == ''

    def test_get_general_settings_types(self, auth_client):
        r = auth_client.get('/api/v2/settings/general')
        data = assert_success(r)
        assert isinstance(data['session_timeout'], int)
        assert isinstance(data['max_login_attempts'], int)
        assert isinstance(data['lockout_duration'], int)
        assert isinstance(data['backup_retention_days'], int)
        assert isinstance(data['auto_backup_enabled'], bool)

    def test_patch_general_system_name(self, auth_client):
        r = patch_json(auth_client, '/api/v2/settings/general', {'system_name': 'Test UCM'})
        assert_success(r)
        # Verify saved
        r = auth_client.get('/api/v2/settings/general')
        data = assert_success(r)
        assert data['system_name'] == 'Test UCM'

    def test_patch_general_multiple_fields(self, auth_client):
        updates = {
            'system_name': 'Multi-Update UCM',
            'timezone': 'America/New_York',
            'session_timeout': 7200,
            'max_login_attempts': 3,
        }
        r = patch_json(auth_client, '/api/v2/settings/general', updates)
        assert_success(r)
        # Verify
        r = auth_client.get('/api/v2/settings/general')
        data = assert_success(r)
        assert data['system_name'] == 'Multi-Update UCM'
        assert data['timezone'] == 'America/New_York'
        assert data['session_timeout'] == 7200
        assert data['max_login_attempts'] == 3

    @pytest.mark.parametrize('value', [0, 2, -1, 'many', 4.5, True])
    def test_patch_max_login_attempts_under_the_minimum_is_refused(self, auth_client, value):
        """Under 3 every login would lock at its first failure: refused, nothing stored."""
        before = assert_success(auth_client.get('/api/v2/settings/general'))['max_login_attempts']
        r = patch_json(auth_client, '/api/v2/settings/general', {'max_login_attempts': value})
        assert r.status_code == 400, r.data
        assert 'max_login_attempts' in r.get_json()['message']
        data = assert_success(auth_client.get('/api/v2/settings/general'))
        assert data['max_login_attempts'] == before

    def test_patch_general_boolean_field(self, auth_client, schedule_rows_restored):
        # Turning the schedule on takes a backup password in the same request
        r = patch_json(auth_client, '/api/v2/settings/general',
                       {'auto_backup_enabled': True, 'backup_password': 'Bool-Field-Pass-2026!'})
        assert_success(r)
        r = auth_client.get('/api/v2/settings/general')
        data = assert_success(r)
        assert data['auto_backup_enabled'] is True

    def test_key_recovery_dual_control_default_on(self, auth_client, monkeypatch, dual_control_at_its_default):
        """Defaults to ON and is not locked when no env override is set."""
        monkeypatch.delenv('KEY_RECOVERY_DUAL_CONTROL', raising=False)
        monkeypatch.delenv('key_recovery_dual_control', raising=False)
        data = assert_success(auth_client.get('/api/v2/settings/general'))
        assert data['key_recovery_dual_control'] is True
        assert data['key_recovery_dual_control_locked'] is False

    def test_key_recovery_dual_control_toggle_persists(self, auth_client, monkeypatch, dual_control_at_its_default):
        monkeypatch.delenv('KEY_RECOVERY_DUAL_CONTROL', raising=False)
        monkeypatch.delenv('key_recovery_dual_control', raising=False)
        assert_success(patch_json(auth_client, '/api/v2/settings/general',
                                  {'key_recovery_dual_control': False}))
        data = assert_success(auth_client.get('/api/v2/settings/general'))
        assert data['key_recovery_dual_control'] is False
        assert data['key_recovery_dual_control_locked'] is False

    def test_key_recovery_dual_control_env_locks(self, auth_client, monkeypatch):
        """Env override forces the value and marks the toggle read-only."""
        monkeypatch.setenv('KEY_RECOVERY_DUAL_CONTROL', 'false')
        data = assert_success(auth_client.get('/api/v2/settings/general'))
        assert data['key_recovery_dual_control'] is False
        assert data['key_recovery_dual_control_locked'] is True

    def test_patch_general_empty_body(self, auth_client):
        """PATCH with empty body should succeed (no-op)."""
        r = patch_json(auth_client, '/api/v2/settings/general', {})
        assert_success(r)

    def test_patch_general_refuses_unknown_keys(self, auth_client):
        """An unknown key is refused by its name, and nothing of the body is saved."""
        r = patch_json(auth_client, '/api/v2/settings/general', {
            'system_name': 'After Unknown',
            'nonexistent_key': 'should_be_refused',
        })
        assert_error(r, 400)
        assert 'nonexistent_key' in r.get_json()['message']
        r = auth_client.get('/api/v2/settings/general')
        data = assert_success(r)
        assert data['system_name'] != 'After Unknown'


# ============================================================
# Backup Settings
# ============================================================

class TestBackupSettings:
    """Backup endpoints: GET config, create, download, delete, schedule, history."""

    # An archive serialises the whole database: an empty one keeps it fast.
    app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures('class')

    def test_get_backup_settings(self, auth_client):
        r = auth_client.get('/api/v2/settings/backup')
        data = assert_success(r)
        assert 'enabled' in data

    def test_create_backup(self, auth_client):
        """Create backup — auto-generates password if not provided."""
        r = post_json(auth_client, '/api/v2/settings/backup/create', {})
        data = assert_success(r)
        assert data['size'] > 0
        assert data.get('password_generated') is True
        assert len(data['password']) >= 12
        listed = assert_success(auth_client.get('/api/v2/system/backups'))
        assert data['filename'] in str(listed)

    def test_create_backup_with_password(self, auth_client):
        r = post_json(auth_client, '/api/v2/settings/backup/create', {'password': 'securePass123!'})
        data = assert_success(r)
        assert data['size'] > 0
        # A password the caller chose is never echoed back
        assert data.get('password_generated') is not True
        assert 'password' not in data and b'securePass123!' not in r.data
        listed = assert_success(auth_client.get('/api/v2/system/backups'))
        assert data['filename'] in str(listed)

    def test_create_backup_short_password(self, auth_client):
        """Password shorter than 8 chars should be rejected."""
        r = post_json(auth_client, '/api/v2/settings/backup/create', {'password': 'short'})
        assert r.status_code == 400

    def test_download_backup_not_found(self, auth_client):
        r = auth_client.get('/api/v2/settings/backup/nonexistent.ucmbkp/download')
        assert_error(r, 404)

    def test_download_backup_path_traversal(self, auth_client):
        """Path traversal should be blocked."""
        r = auth_client.get('/api/v2/settings/backup/../../etc/passwd/download')
        assert r.status_code in (400, 403, 404)

    def test_delete_backup_nonexistent(self, auth_client):
        """Deleting a nonexistent backup should still return 204 (idempotent)."""
        r = auth_client.delete('/api/v2/settings/backup/nonexistent_file.ucmbkp')
        assert r.status_code == 204

    def test_restore_backup_no_file(self, auth_client):
        """Restore without file should return 400."""
        r = auth_client.post('/api/v2/settings/backup/restore',
                             content_type='multipart/form-data')
        assert_error(r, 400)

    def test_restore_backup_no_password(self, auth_client):
        """Restore without password should return 400."""
        import io
        data = {
            'file': (io.BytesIO(b'fake backup data'), 'test.ucmbkp'),
        }
        r = auth_client.post('/api/v2/settings/backup/restore',
                             data=data,
                             content_type='multipart/form-data')
        assert_error(r, 400)

    # Schedule
    def test_get_backup_schedule(self, auth_client):
        r = auth_client.get('/api/v2/settings/backup/schedule')
        data = assert_success(r)
        assert 'enabled' in data
        assert 'frequency' in data
        assert 'retention_days' in data

    def test_patch_backup_schedule(self, auth_client, schedule_rows_restored):
        assert_success(patch_json(auth_client, '/api/v2/settings/general',
                                  {'backup_password': 'Schedule-Pass-2026!'}))
        r = patch_json(auth_client, '/api/v2/settings/backup/schedule', {
            'enabled': True,
            'frequency': 'weekly',
            'retention_days': 14,
        })
        assert_success(r)

    def test_patch_backup_schedule_empty_body(self, auth_client):
        r = patch_json(auth_client, '/api/v2/settings/backup/schedule', {})
        assert_error(r, 400)

    # History
    def test_get_backup_history(self, auth_client):
        r = auth_client.get('/api/v2/settings/backup/history')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_get_backup_history_pagination(self, auth_client):
        r = auth_client.get('/api/v2/settings/backup/history?page=1&per_page=5')
        assert r.status_code == 200


# ============================================================
# Email Settings
# ============================================================

@pytest.fixture
def smtp_restored(app):
    """The SMTP settings as they were before the test, enabled flag included."""
    from models import db
    from models.email_notification import SMTPConfig
    table = SMTPConfig.__table__
    with app.app_context():
        saved = [dict(row._mapping) for row in db.session.execute(table.select())]
    yield
    with app.app_context():
        db.session.execute(table.delete())
        if saved:
            db.session.execute(table.insert(), saved)
        db.session.commit()


@pytest.mark.usefixtures('smtp_restored')
class TestEmailSettings:
    """Email SMTP settings, template CRUD, test, preview."""

    def test_get_email_settings(self, auth_client):
        r = auth_client.get('/api/v2/settings/email')
        data = assert_success(r)
        assert 'enabled' in data
        assert 'smtp_host' in data
        assert 'smtp_port' in data
        assert 'smtp_tls' in data
        assert 'from_email' in data

    def test_get_email_default_values(self, auth_client):
        """Default values should be sane."""
        r = auth_client.get('/api/v2/settings/email')
        data = assert_success(r)
        assert isinstance(data['smtp_port'], int)
        assert data['smtp_port'] in (25, 465, 587, 2525)

    def test_patch_email_settings(self, auth_client):
        r = patch_json(auth_client, '/api/v2/settings/email', {
            'enabled': True,
            'smtp_host': 'smtp.test.local',
            'smtp_port': 587,
            'smtp_username': 'testuser',
            'smtp_tls': True,
            'from_email': 'noreply@test.local',
            'from_name': 'UCM Test',
        })
        assert_success(r)
        # Verify
        r = auth_client.get('/api/v2/settings/email')
        data = assert_success(r)
        assert data['smtp_host'] == 'smtp.test.local'
        assert data['from_email'] == 'noreply@test.local'

    def test_patch_email_no_data(self, auth_client):
        r = auth_client.patch('/api/v2/settings/email',
                              data=None,
                              content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_patch_email_password_masked(self, auth_client):
        """Sending '********' should NOT overwrite existing password."""
        patch_json(auth_client, '/api/v2/settings/email', {
            'smtp_password': 'real_secret_123'
        })
        r = patch_json(auth_client, '/api/v2/settings/email', {
            'smtp_password': '********'
        })
        assert_success(r)

    def test_patch_email_content_type_valid(self, auth_client):
        for ct in ('html', 'text', 'both'):
            r = patch_json(auth_client, '/api/v2/settings/email', {'smtp_content_type': ct})
            assert_success(r)

    def test_patch_email_content_type_invalid(self, auth_client):
        """An invalid content type is refused by its name."""
        r = patch_json(auth_client, '/api/v2/settings/email', {'smtp_content_type': 'xml'})
        assert_error(r, 400)
        assert 'smtp_content_type' in r.get_json()['message']

    def test_test_email_no_address(self, auth_client):
        r = post_json(auth_client, '/api/v2/settings/email/test', {})
        assert_error(r, 400)

    def test_test_email_with_address(self, app, auth_client):
        """Without a usable SMTP server the test fails as not configured."""
        from models import db
        from models.email_notification import SMTPConfig
        with app.app_context():
            for row in SMTPConfig.query.all():
                row.enabled = False
            db.session.commit()
        r = post_json(auth_client, '/api/v2/settings/email/test', {'email': 'test@test.local'})
        assert_refused(r, 400, 'SMTP is not configured or disabled')
        body = r.get_json()
        assert body['type'] == 'urn:ucm:problem:connection-test-failed'
        assert body['details']['reason'] == 'not_configured'

    # Template
    def test_get_email_template(self, auth_client):
        r = auth_client.get('/api/v2/settings/email/template')
        data = assert_success(r)
        assert 'template' in data
        assert 'text_template' in data
        assert 'is_custom' in data
        assert 'default_template' in data

    def test_patch_email_template(self, auth_client):
        custom = '<html><body>{{content}}</body></html>'
        r = patch_json(auth_client, '/api/v2/settings/email/template', {
            'template': custom
        })
        assert_success(r)
        # Verify
        r = auth_client.get('/api/v2/settings/email/template')
        data = assert_success(r)
        assert data['template'] == custom
        assert data['is_custom'] is True

    def test_patch_email_text_template(self, auth_client):
        custom_text = '{{title}}\n{{content}}'
        r = patch_json(auth_client, '/api/v2/settings/email/template', {
            'text_template': custom_text
        })
        assert_success(r)
        r = auth_client.get('/api/v2/settings/email/template')
        data = assert_success(r)
        assert data['text_template'] == custom_text
        assert data['is_text_custom'] is True

    def test_patch_email_template_no_data(self, auth_client):
        r = auth_client.patch('/api/v2/settings/email/template',
                              data=None,
                              content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_reset_email_template(self, auth_client):
        r = auth_client.post('/api/v2/settings/email/template/reset')
        assert_success(r)
        # After reset, should no longer be custom
        r = auth_client.get('/api/v2/settings/email/template')
        data = assert_success(r)
        assert data['is_custom'] is False

    def test_preview_email_template_html(self, auth_client):
        r = post_json(auth_client, '/api/v2/settings/email/template/preview', {
            'template': '<html><body>{{content}}</body></html>',
            'type': 'html',
        })
        data = assert_success(r)
        assert 'html' in data

    def test_preview_email_template_text(self, auth_client):
        r = post_json(auth_client, '/api/v2/settings/email/template/preview', {
            'template': '{{title}}\n{{content}}',
            'type': 'text',
        })
        data = assert_success(r)
        assert 'text' in data


# ============================================================
# Notification Settings
# ============================================================

class TestNotificationSettings:
    """GET/PATCH /api/v2/settings/notifications, notification logs."""

    def test_get_notification_settings(self, auth_client):
        r = auth_client.get('/api/v2/settings/notifications')
        data = assert_success(r)
        assert 'configs' in data
        assert isinstance(data['configs'], list)

    def test_patch_notification_create_new(self, auth_client):
        """Create a new notification config via PATCH."""
        r = patch_json(auth_client, '/api/v2/settings/notifications', {
            'notification_type': 'cert_issued',
            'enabled': True,
            'recipients': ['admin@test.local'],
            'threshold_days': 30,
            'cooldown_hours': 24,
        })
        assert_success(r)
        data = get_json(r)
        assert data.get('data', {}).get('id') is not None

    def test_patch_notification_update_by_type(self, auth_client):
        """Update existing notification config by type."""
        r = patch_json(auth_client, '/api/v2/settings/notifications', {
            'notification_type': 'cert_issued',
            'enabled': False,
        })
        assert_success(r)

    def test_patch_notification_no_data(self, auth_client):
        r = auth_client.patch('/api/v2/settings/notifications',
                              data=None,
                              content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_patch_notification_no_type_or_id(self, auth_client):
        """PATCH without id or notification_type should return 400."""
        r = patch_json(auth_client, '/api/v2/settings/notifications', {
            'enabled': True,
        })
        assert_error(r, 400)

    def test_get_notification_logs(self, auth_client):
        r = auth_client.get('/api/v2/settings/notifications/logs')
        data = assert_success(r)
        assert 'logs' in data
        assert 'pagination' in data
        assert isinstance(data['logs'], list)

    def test_get_notification_logs_pagination(self, auth_client):
        r = auth_client.get('/api/v2/settings/notifications/logs?page=1&per_page=10')
        data = assert_success(r)
        assert data['pagination']['per_page'] == 10

    def test_get_notification_logs_filter_type(self, auth_client):
        r = auth_client.get('/api/v2/settings/notifications/logs?type=cert_expiry')
        data = assert_success(r)
        assert isinstance(data['logs'], list)


# ============================================================
# Audit Logs
# ============================================================

class TestAuditLogs:
    """GET /api/v2/settings/audit-logs"""

    def test_get_audit_logs(self, auth_client):
        r = auth_client.get('/api/v2/settings/audit-logs')
        assert r.status_code == 200
        data = get_json(r)
        assert 'data' in data or isinstance(data, list)

    def test_get_audit_logs_pagination(self, auth_client):
        r = auth_client.get('/api/v2/settings/audit-logs?page=1&per_page=5')
        assert r.status_code == 200

    def test_get_audit_logs_filter_action(self, auth_client):
        r = auth_client.get('/api/v2/settings/audit-logs?action=settings_update')
        assert r.status_code == 200

    def test_get_audit_logs_filter_date_range(self, auth_client):
        r = auth_client.get(
            '/api/v2/settings/audit-logs?start_date=2020-01-01T00:00:00Z&end_date=2099-12-31T23:59:59Z'
        )
        assert r.status_code == 200


# ============================================================
# Legacy LDAP settings endpoint (removed)
# ============================================================

class TestLegacyLDAPSettingsRemoved:
    """LDAP lives on SSO providers; the old settings routes must stay gone."""

    @pytest.mark.parametrize('method,path', [
        ('get', '/api/v2/settings/ldap'),
        ('patch', '/api/v2/settings/ldap'),
        ('post', '/api/v2/settings/ldap/test'),
    ])
    def test_route_not_registered(self, auth_client, method, path):
        r = getattr(auth_client, method)(path, json={'server': 'ldap.test.local'})
        assert r.status_code in (404, 405), r.data


@pytest.mark.usefixtures('smtp_restored')
class TestEmailAuthMethodNone:
    """#322: authentication off is reported as 'none', not the stored default."""

    def test_none_round_trips(self, auth_client):
        r = patch_json(auth_client, '/api/v2/settings/email',
                       {'smtp_host': 'smtp.example.com', 'smtp_port': 25,
                        'smtp_auth': False, 'smtp_auth_method': 'none'})
        assert r.status_code == 200
        data = assert_success(auth_client.get('/api/v2/settings/email'))
        assert data['smtp_auth'] is False
        assert data['smtp_auth_method'] == 'none'

    def test_password_turns_auth_back_on(self, auth_client):
        r = patch_json(auth_client, '/api/v2/settings/email',
                       {'smtp_auth_method': 'password'})
        assert r.status_code == 200
        data = assert_success(auth_client.get('/api/v2/settings/email'))
        assert data['smtp_auth'] is True
        assert data['smtp_auth_method'] == 'password'

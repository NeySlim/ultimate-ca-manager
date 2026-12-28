"""A setting stored with a value nobody can use never closes UCM: sign-in, session and the
settings screens go on, and the reader falls back to a usable value."""

import pytest

from models import SystemConfig, db

UNUSABLE = ('0', '-1', '-3', '', '   ', 'abc', '60m', '1e5', 'null', 'NaN', '99999999999999999999', None)

# Every number a route or a reader takes from system_config
NUMBERS = (
    'session_timeout', 'session_max_lifetime', 'max_login_attempts', 'lockout_duration',
    'min_password_length', 'max_password_length', 'hsts_max_age', 'key_recovery_approval_hours',
    'backup_retention_days', 'backup_max_total_mb', 'audit_retention_days',
    'ocsp_response_validity_hours', 'ocsp_responder_renew_days', 'http_protocol_port',
    'acme_public_port', 'acme_public_tls_cert_id', 'auto_renewal_days',
    'acme.client.renewal_days', 'acme.client.dns_propagation_timeout',
    'acme.client.dns_propagation_delay', 'acme.client.tls_alpn_port', 'acme.proxy.dns_update_port',
    'acme.proxy.acme_account_id', 'acme.issuing_ca_id',
    'est_validity_days', 'est_validity_seconds', 'est_retry_after_seconds',
    'scep_ca_id', 'scep_challenge_validity', 'scep_time_skew_minutes',
    'syslog_port', 'auto_update_hour',
    'deliveries.retention.succeeded_days', 'deliveries.retention.failed_days',
)
# The others: a garbled word or list
WORDS = (
    'auto_backup_enabled', 'backup_frequency', 'backup_kdf', 'timezone', 'date_format', 'show_time',
    'password_require_uppercase', 'password_require_lowercase', 'password_require_numbers',
    'password_require_special', 'hsts_enabled', 'hsts_include_subdomains', 'key_recovery_dual_control',
    'ocsp_responder_auto_renew', 'crl_auto_delete_expired_revoked', 'crl_auto_purge_stale_serials',
    'compliance_profile_default', 'instance_theme_family', 'instance_theme_mode',
    'auto_renewal_enabled', 'auto_renewal_sources', 'auto_renewal_notify_emails',
    'ct_enabled', 'ct_log_urls', 'ct_required', 'syslog_enabled', 'syslog_categories', 'syslog_framing',
    'est_enabled', 'est_labels', 'est_ca_refid', 'scep_enabled', 'scep_auto_approve',
    'tsa_enabled', 'tsa_policy_oid', 'tsa_ca_refid', 'acme.enabled', 'acme.revoke_on_renewal',
    'acme_caa_identifiers', 'acme.dns01_resolver_mode', 'acme.dns01_nameservers',
    'acme.client.environment', 'acme.client.key_type', 'acme.client.renewal_enabled',
)
SCREENS = (
    '/api/v2/settings/general', '/api/v2/settings/backup/schedule', '/api/v2/settings/auto-renewal',
    '/api/v2/settings/notifications', '/api/v2/settings/email', '/api/v2/settings/ct',
    '/api/v2/settings/public-endpoints', '/api/v2/system/audit/retention', '/api/v2/system/audit/syslog',
    '/api/v2/system/alerts/expiry', '/api/v2/system/updates/settings',
    '/api/v2/system/security/rate-limit', '/api/v2/reports/schedule', '/api/v2/mtls/settings',
    '/api/v2/acme/settings', '/api/v2/acme/eab-required', '/api/v2/acme/devices/settings',
    '/api/v2/acme/client/settings', '/api/v2/est/config', '/api/v2/scep/config', '/api/v2/tsa/config',
    '/api/v2/windows-profiles/settings', '/api/v2/users/password-policy',
)


@pytest.fixture
def stored(app):
    """Write rows straight to the table, as a restore or an older version did; put back after."""
    with app.app_context():
        before = {row.key: row.value for row in SystemConfig.query.all()}

    def write(**rows):
        with app.app_context():
            for key, value in rows.items():
                row = SystemConfig.query.filter_by(key=key).first()
                if row is None:
                    db.session.add(SystemConfig(key=key, value=value))
                else:
                    row.value = value
            db.session.commit()

    yield write
    with app.app_context():
        for row in SystemConfig.query.all():
            if row.key not in before:
                db.session.delete(row)
            elif row.value != before[row.key]:
                row.value = before[row.key]
        db.session.commit()


def _sign_in(app):
    client = app.test_client()
    r = client.post('/api/v2/auth/login', json={'username': 'admin', 'password': 'changeme123'})
    assert r.status_code == 200, r.data
    return client


def _usable(client, paths=SCREENS):
    r = client.get('/api/v2/auth/verify')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['authenticated'] is True
    for path in paths:
        r = client.get(path)
        assert r.status_code == 200, (path, r.data[:300])


@pytest.mark.parametrize('value', UNUSABLE)
def test_sign_in_and_every_screen_survive_the_same_bad_value_everywhere(app, stored, value):
    stored(**{key: value for key in NUMBERS + WORDS})
    _usable(_sign_in(app))


@pytest.mark.parametrize('key', NUMBERS)
def test_one_unusable_number_closes_nothing(app, stored, key):
    for value in UNUSABLE:
        stored(**{key: value})
        _usable(_sign_in(app), ('/api/v2/settings/general',))


@pytest.mark.parametrize('key,default', [('session_timeout', 28800), ('session_max_lifetime', 86400)])
@pytest.mark.parametrize('value', ['0', '-1', 'abc', ''])
def test_a_session_limit_nobody_can_use_reads_as_its_default(app, stored, key, default, value):
    stored(**{key: value})
    client = _sign_in(app)
    assert client.get('/api/v2/settings/general').get_json()['data'][key] == default


@pytest.mark.parametrize('field,value', [
    ('session_timeout', 0), ('session_timeout', -3), ('session_timeout', '60m'), ('session_timeout', 299),
    ('session_timeout', 86401), ('session_timeout', True), ('session_timeout', None), ('session_timeout', 300.5),
    ('session_max_lifetime', 0), ('session_max_lifetime', -1), ('session_max_lifetime', '1d'),
    ('session_max_lifetime', 3599), ('session_max_lifetime', 2592001),
    ('lockout_duration', '15min'), ('lockout_duration', 0), ('lockout_duration', 3601),
    ('max_login_attempts', 2), ('max_login_attempts', 21),
    ('min_password_length', '12 chars'), ('min_password_length', 5), ('min_password_length', 33),
    ('max_password_length', 0), ('max_password_length', 'long'),
    ('hsts_max_age', -1), ('hsts_max_age', 'abc'), ('ocsp_response_validity_hours', 169),
    ('ocsp_responder_renew_days', 0), ('key_recovery_approval_hours', 721),
    ('backup_retention_days', 0), ('backup_max_total_mb', -1), ('acme_public_port', 0),
    ('http_protocol_port', 80), ('http_protocol_port', 'abc'),
    ('enforce_2fa', 'false'), ('enforce_2fa', 0), ('password_require_special', 'no'),
    ('hsts_enabled', 'true'), ('hsts_include_subdomains', 1), ('auto_backup_enabled', 'false'),
    ('key_recovery_dual_control', 'off'), ('crl_auto_delete_expired_revoked', 'false'),
    ('crl_auto_purge_stale_serials', None), ('ocsp_responder_auto_renew', 'false'), ('show_time', 'false'),
    ('timezone', 'Mars/X'), ('timezone', 3), ('system_name', ['a']), ('metrics_token', 12),
])
def test_a_refused_value_names_its_field_and_nothing_is_saved(app, auth_client, stored, field, value):
    with app.app_context():
        before = {row.key: row.value for row in SystemConfig.query.all()}
    r = auth_client.patch('/api/v2/settings/general', json={'date_format': 'long', field: value})
    assert r.status_code == 400, r.data
    body = r.get_json()
    assert field in body['message']
    with app.app_context():
        assert {row.key: row.value for row in SystemConfig.query.all()} == before


def test_the_refusal_says_what_was_received_and_what_is_expected(auth_client):
    body = auth_client.patch('/api/v2/settings/general', json={'session_timeout': '60m'}).get_json()
    assert body['details'] == {
        'reason': 'invalid_value', 'field': 'session_timeout',
        'expected': 'a whole number between 300 and 86400', 'received': '"60m"'}
    assert body['message'] == 'session_timeout must be a whole number between 300 and 86400 (received "60m")'


def test_a_setting_that_does_not_exist_is_refused_with_the_close_name(app, auth_client, stored):
    r = auth_client.patch('/api/v2/settings/general', json={'session_timeou': 3600, 'date_format': 'long'})
    assert r.status_code == 400, r.data
    body = r.get_json()
    assert body['details']['reason'] == 'unknown_field'
    assert body['details']['field'] == 'session_timeou'
    assert body['details']['suggestion'] == 'session_timeout'
    with app.app_context():
        row = SystemConfig.query.filter_by(key='date_format').first()
        assert row is None or row.value != 'long'


def test_the_settings_read_can_be_sent_back_whole(auth_client, stored):
    data = auth_client.get('/api/v2/settings/general').get_json()['data']
    r = auth_client.patch('/api/v2/settings/general', json=data)
    assert r.status_code == 200, r.data
    after = auth_client.get('/api/v2/settings/general').get_json()['data']
    assert after == data


@pytest.mark.parametrize('sent', [3600, '3600', 3600.0])
def test_a_number_is_stored_as_a_whole_number(app, auth_client, stored, sent):
    assert auth_client.patch('/api/v2/settings/general', json={'session_timeout': sent}).status_code == 200
    with app.app_context():
        assert SystemConfig.query.filter_by(key='session_timeout').first().value == '3600'


@pytest.mark.parametrize('key,raw,used', [
    # Out of bounds: the nearest bound, never the looser default
    ('session_timeout', '60', 300), ('session_timeout', '999999', 86400), ('session_max_lifetime', '1', 3600),
    ('min_password_length', '40', 32), ('max_login_attempts', '1', 3), ('lockout_duration', '7200', 3600),
    ('backup_retention_days', '5000', 3650), ('scep_challenge_validity', '9000', 720),
    # Nothing near it: the default
    ('acme.client.tls_alpn_port', '70000', 443), ('http_protocol_port', '70000', 8080),
    # A purge never starts on a value nobody can use
    ('audit_retention_days', '3', 0), ('audit_retention_days', 'abc', 0), ('audit_retention_days', '0', 0),
    # Zero that means something
    ('http_protocol_port', '0', 0), ('hsts_max_age', '0', 0), ('auto_update_hour', '0', 0),
    ('session_timeout', '3600.0', 28800), ('session_timeout', ' 3600 ', 3600),
])
def test_what_a_stored_number_reads_as(app, stored, key, raw, used):
    from services.settings_registry import effective
    stored(**{key: raw})
    with app.app_context():
        assert effective(key) == used


def _readers():
    """What each service uses for a stored number: (setting, reader)."""
    from api.est_protocol import est_validity
    from api.v2.key_recovery import approval_hours
    from protocol_http_server import get_http_protocol_port
    from services.acme import ari, dns_selfcheck
    from services.acme.acme_client_service import get_stored_tls_alpn_port
    from services.acme_renewal_service import _configured_renewal_days
    from services.auto_renewal_service import AutoRenewalService
    from services.backup.schedule import get_schedule
    from services.ocsp_responder_renewal import _renew_threshold_days
    from services.ocsp_service import OCSPService
    from services.retention_service import RetentionPolicy
    from services.syslog_service import syslog_forwarder
    from services.updates import get_update_settings
    from utils.acme_public_url import _configured_acme_host_port
    from utils.hsts import build_hsts_header
    from utils.public_endpoints import get_acme_public_port

    def syslog_port():
        syslog_forwarder.load_from_db()
        return syslog_forwarder.config['port']

    return {
        'backup_retention_days': lambda: get_schedule()['retention_days'],
        'ocsp_response_validity_hours': OCSPService._configured_validity_hours,
        'ocsp_responder_renew_days': lambda: _renew_threshold_days(36500),
        'key_recovery_approval_hours': approval_hours,
        'acme.client.renewal_days': _configured_renewal_days,
        'auto_renewal_days': lambda: AutoRenewalService.get_renewal_config()['days_before_expiry'],
        'auto_renewal_days/ari': ari.configured_renew_before_days,
        'acme.client.dns_propagation_timeout': dns_selfcheck.dns_propagation_timeout,
        'acme.client.dns_propagation_delay': dns_selfcheck.dns_propagation_delay,
        'acme.client.tls_alpn_port': get_stored_tls_alpn_port,
        'syslog_port': syslog_port,
        'auto_update_hour': lambda: get_update_settings()['hour'],
        'audit_retention_days': RetentionPolicy.get_retention_days,
        'hsts_max_age': lambda: int(build_hsts_header().split('max-age=')[1].split(';')[0]),
        'acme_public_port': get_acme_public_port,
        'acme_public_port/urls': lambda: _configured_acme_host_port()[1],
        'http_protocol_port': get_http_protocol_port,
        'est_validity_days': lambda: est_validity()[0],
    }


READERS = (
    'backup_retention_days', 'ocsp_response_validity_hours', 'ocsp_responder_renew_days',
    'key_recovery_approval_hours', 'acme.client.renewal_days', 'auto_renewal_days', 'auto_renewal_days/ari',
    'acme.client.dns_propagation_timeout', 'acme.client.dns_propagation_delay', 'acme.client.tls_alpn_port',
    'syslog_port', 'auto_update_hour', 'audit_retention_days', 'hsts_max_age', 'acme_public_port',
    'acme_public_port/urls', 'http_protocol_port', 'est_validity_days')


@pytest.mark.parametrize('name', READERS)
def test_every_service_reads_the_same_number_as_the_registry(app, stored, monkeypatch, name):
    from services.settings_registry import SETTINGS
    monkeypatch.delenv('HTTP_PROTOCOL_PORT', raising=False)
    key = name.split('/')[0]
    for raw in ('-7', '0', '60m', '3.5', '99999999999'):
        stored(**{key: raw})
        with app.app_context():
            assert _readers()[name]() == SETTINGS[key].read(raw), raw


def test_a_session_file_outlives_a_maximum_duration_of_zero(app, stored, tmp_path, monkeypatch):
    import os
    import time
    from services.session_cleanup_task import SessionCleanupTask
    kept = tmp_path / 'session'
    kept.write_text('x')
    two_hours_ago = time.time() - 7200
    os.utime(kept, (two_hours_ago, two_hours_ago))
    stored(session_max_lifetime='0')
    monkeypatch.setitem(app.config, 'SESSION_TYPE', 'filesystem')
    monkeypatch.setitem(app.config, 'SESSION_FILE_DIR', str(tmp_path))
    with app.app_context():
        SessionCleanupTask.execute()
    assert kept.exists()


@pytest.mark.parametrize('raw,days', [('0', 0), ('-1', 0), ('abc', 30), ('45', 45)])
def test_no_archive_is_removed_on_a_retention_of_zero(app, stored, monkeypatch, raw, days):
    """The screen shows the default, but a stored 0 has always kept the archives."""
    from services.backup import schedule
    used = []
    monkeypatch.setattr(schedule, '_apply_retention', lambda n: used.append(n) or 0)
    stored(backup_retention_days=raw)
    with app.app_context():
        schedule.run_backup_retention()
    assert used == [days]


@pytest.mark.parametrize('raw', ['0', 'abc', '60m'])
def test_a_scep_challenge_outlives_an_unusable_validity(app, stored, raw):
    """Generated two hours ago, within the default day."""
    from datetime import timedelta
    from types import SimpleNamespace
    from api import scep_protocol
    from utils.datetime_utils import utc_now
    stored(scep_challenge_validity=raw)
    profile = SimpleNamespace(decrypted_challenge=lambda: 'c',
                              challenge_generated_at=utc_now() - timedelta(hours=2))
    with app.app_context():
        assert scep_protocol._profile_challenge_state(profile) == ('c', False)


def test_an_unusable_value_is_logged_once_with_its_setting(app, stored, caplog):
    from services import settings_registry
    settings_registry._reported.clear()
    stored(session_timeout='60m')
    with app.app_context(), caplog.at_level('WARNING', logger='services.settings_registry'):
        for _ in range(3):
            settings_registry.effective('session_timeout')
    said = [r.getMessage() for r in caplog.records]
    assert len(said) == 1 and 'session_timeout' in said[0] and "'60m'" in said[0] and '28800' in said[0]


def test_a_password_rule_nobody_can_read_stays_required(app, stored):
    from security.password_policy import load_policy_from_config
    stored(password_require_special='maybe', password_require_numbers=None, password_require_uppercase='false')
    with app.app_context():
        policy = load_policy_from_config()
    assert (policy.require_special, policy.require_digit, policy.require_uppercase) == (True, True, False)

"""Windows enrollment withdrawn (#511): the last profile deleted, then the switches, the SPN
and the template flags the administrator keeps ticked, in one transaction."""
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

from models import (AuditLog, CertificateTemplate, ClusterCommand, SharedFile, User,
                    WindowsEnrollmentProfile, WindowsProfileTemplate, db)
from models.rbac import CustomRole
from services import shared_files
from services.kerberos import keytab_format, negotiate_auth
from tests.keytab_support import keytab
from tests.windows_profile_support import profiles_kept, restore, snapshot
from utils.datetime_utils import utc_now

URL = '/api/v2/windows-profiles'
WITHDRAWAL = f'{URL}/withdrawal'
SHARED = ('xcep_enabled', 'wstep_enabled', 'kerberos_enabled', 'kerberos_spn')
SPN = 'HTTP/ucm.example.test@ONE.TEST'


@pytest.fixture
def no_profile(app, monkeypatch, tmp_path):
    """No Windows profile, the shared settings on and the served keytab in tmp_path; all put back."""
    monkeypatch.setattr(negotiate_auth, 'KEYTAB_PATH', tmp_path / 'kerberos.keytab')
    monkeypatch.setattr(negotiate_auth, '_gssapi_load', lambda target: (
        keytab_format.read_entries(open(target, 'rb').read())[0].principal, None))
    with profiles_kept(app):
        with app.app_context():
            saved = snapshot(SHARED)
            row = db.session.get(SharedFile, shared_files.KERBEROS_KEYTAB)
            saved_file = (row.content, row.updated_at, row.updated_by) if row is not None else None
            WindowsProfileTemplate.query.delete()
            WindowsEnrollmentProfile.query.delete()
            shared_files.drop_file(shared_files.KERBEROS_KEYTAB)
            for key in SHARED[:3]:
                _set(key, 'true')
            _set('kerberos_spn', SPN)
            db.session.commit()
        try:
            yield
        finally:
            with app.app_context():
                restore(saved)
                SharedFile.query.filter_by(name=shared_files.KERBEROS_KEYTAB).delete()
                if saved_file is not None:
                    db.session.add(SharedFile(name=shared_files.KERBEROS_KEYTAB, content=saved_file[0],
                                              updated_at=saved_file[1], updated_by=saved_file[2]))
                CertificateTemplate.query.filter(CertificateTemplate.name.like('wd-%')).delete(
                    synchronize_session=False)
                from models import Certificate
                Certificate.query.filter(Certificate.descr.like('wd-%')).delete(synchronize_session=False)
                db.session.commit()
            _clear_restart_signal()


def _set(key, value):
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=key).first()
    if row is None:
        db.session.add(SystemConfig(key=key, value=value))
    else:
        row.value = value


def _get(key):
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=key).first()
    return row.value if row is not None else None


def _restart_signal():
    from config.settings import DATA_DIR
    return Path(DATA_DIR) / '.restart_requested'


def _clear_restart_signal():
    if _restart_signal().exists():
        _restart_signal().unlink()


def _template(app, autoenroll=False, ad_subject=False):
    with app.app_context():
        row = CertificateTemplate(name=f'wd-{uuid.uuid4().hex[:8]}', template_type='client_auth',
                                  key_type='RSA-2048', digest='sha256', validity_days=30,
                                  dn_template='{}', extensions_template='{}', is_active=True,
                                  autoenroll_enabled=autoenroll, ad_derived_subject=ad_subject)
        db.session.add(row)
        db.session.commit()
        return row.id


def _profile(app, name='wd-only', default=True, **fields):
    with app.app_context():
        row = WindowsEnrollmentProfile(name=name, is_default=default, enabled=True, realm='ONE.TEST', **fields)
        db.session.add(row)
        db.session.commit()
        return row.id


def _client_with(app, auth_client, name, permissions, base='viewer'):
    r = auth_client.post('/api/v2/rbac/roles', json={'name': name, 'permissions': permissions})
    assert r.status_code == 200, r.data
    role_id = r.get_json()['data']['id']
    body = {'username': name.replace('-', '_'), 'password': 'TestPass123!', 'email': f'{name}@test.local',
            'role': base, 'custom_role_id': role_id}
    assert auth_client.post('/api/v2/users', json=body).status_code in (200, 201)
    c = app.test_client()
    assert c.post('/api/v2/auth/login', json={'username': body['username'],
                                              'password': body['password']}).status_code == 200
    return c, body['username'], role_id


@pytest.fixture
def limited(app, auth_client):
    """Clients holding part of what the withdrawal needs, removed afterwards."""
    made = []

    def make(permissions, base='viewer'):
        name = f'wd-{uuid.uuid4().hex[:6]}'
        client, username, role_id = _client_with(app, auth_client, name, permissions, base)
        made.append((username, role_id))
        return client
    yield make
    with app.app_context():
        for username, role_id in made:
            User.query.filter_by(username=username).delete()
            CustomRole.query.filter_by(id=role_id).delete()
        db.session.commit()


# Decision 1: the last profile, default or not, goes when no valid certificate depends on it

def test_the_last_profile_is_deleted_even_as_the_default_and_its_keytab_goes(app, auth_client, no_profile):
    pid = _profile(app)
    with app.app_context():
        profile = db.session.get(WindowsEnrollmentProfile, pid)
        profile.set_keytab(keytab('HTTP/ucm.example.test@ONE.TEST'))
        from services import windows_profiles
        windows_profiles.publish_keytab()
        db.session.commit()
        negotiate_auth.write_stored_keytab()
    assert negotiate_auth.KEYTAB_PATH.exists()
    r = auth_client.delete(f'{URL}/{pid}')
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        assert db.session.get(WindowsEnrollmentProfile, pid) is None
        assert shared_files.read_file(shared_files.KERBEROS_KEYTAB) is None
    assert not negotiate_auth.KEYTAB_PATH.exists()


def test_the_last_default_profile_with_a_valid_certificate_is_refused(app, auth_client, no_profile):
    from models import Certificate
    pid = _profile(app)
    with app.app_context():
        db.session.add(Certificate(refid=uuid.uuid4().hex, descr=f'wd-{uuid.uuid4().hex[:6]}',
                                   windows_profile_id=pid, crt='x', subject='CN=x', issuer='CN=x',
                                   valid_to=utc_now() + timedelta(days=30)))
        db.session.commit()
    r = auth_client.delete(f'{URL}/{pid}')
    assert r.status_code == 409
    assert 'revoke them first' in r.get_json()['message']


def test_the_default_stays_while_another_profile_remains(app, auth_client, no_profile):
    pid = _profile(app)
    with app.app_context():
        row = WindowsEnrollmentProfile(name='wd-other', is_default=False, enabled=True, realm='TWO.TEST')
        db.session.add(row)
        db.session.commit()
        other = row.id
    r = auth_client.delete(f'{URL}/{pid}')
    assert r.status_code == 409 and 'default' in r.get_json()['message']
    assert auth_client.delete(f'{URL}/{other}').status_code == 200
    assert auth_client.delete(f'{URL}/{pid}').status_code == 200


# Decision 3: the withdrawal

def test_the_withdrawal_waits_for_the_last_profile(app, auth_client, no_profile):
    pid = _profile(app)
    assert auth_client.get(WITHDRAWAL).get_json()['data']['profiles'] == 1
    r = auth_client.post(WITHDRAWAL, json={'template_ids': []})
    assert r.status_code == 409
    with app.app_context():
        assert _get('xcep_enabled') == 'true' and _get('kerberos_spn') == SPN
    assert auth_client.delete(f'{URL}/{pid}').status_code == 200
    data = auth_client.get(WITHDRAWAL).get_json()['data']
    assert data['profiles'] == 0 and data['settings_left'] is True


@pytest.mark.parametrize('key, value', [(None, None), ('xcep_enabled', 'true'), ('wstep_enabled', 'true'),
                                        ('kerberos_enabled', 'true'), ('kerberos_spn', SPN)])
def test_the_withdrawal_says_whether_a_shared_setting_is_left(app, auth_client, no_profile, key, value):
    with app.app_context():
        for k in SHARED:
            _set(k, '' if k == 'kerberos_spn' else 'false')
        if key:
            _set(key, value)
        db.session.commit()
    assert auth_client.get(WITHDRAWAL).get_json()['data']['settings_left'] is bool(key)


def test_the_withdrawal_lists_the_flagged_templates(app, auth_client, no_profile):
    auto = _template(app, autoenroll=True)
    ad = _template(app, ad_subject=True)
    plain = _template(app)
    data = auth_client.get(WITHDRAWAL).get_json()['data']
    listed = {t['id']: t for t in data['templates']}
    assert auto in listed and ad in listed and plain not in listed
    assert listed[auto]['autoenroll_enabled'] is True and listed[auto]['ad_derived_subject'] is False
    assert listed[ad]['ad_derived_subject'] is True
    assert data['templates_flagged'] == len(data['templates'])


def test_the_withdrawal_turns_everything_off_and_clears_only_the_ticked_templates(app, auth_client, no_profile):
    ticked = _template(app, autoenroll=True, ad_subject=True)
    kept = _template(app, autoenroll=True)
    _clear_restart_signal()
    with app.app_context():
        last = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    r = auth_client.post(WITHDRAWAL, json={'template_ids': [ticked]})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()['data']
    with app.app_context():
        assert [_get(k) for k in SHARED] == ['false', 'false', 'false', '']
        t = db.session.get(CertificateTemplate, ticked)
        assert (t.autoenroll_enabled, t.ad_derived_subject) == (False, False)
        assert db.session.get(CertificateTemplate, kept).autoenroll_enabled is True
        flagged_left = CertificateTemplate.query.filter(db.or_(
            CertificateTemplate.autoenroll_enabled.is_(True),
            CertificateTemplate.ad_derived_subject.is_(True))).count()
        assert body['templates_flagged'] == flagged_left >= 1
        # One line per effect: three switches, the SPN, the ticked template
        rows = AuditLog.query.filter(AuditLog.id > last, AuditLog.action == 'windows_enrollment_withdraw').all()
        assert len(rows) == 5
        assert any(SPN in r.details for r in rows)
    # WSTEP was on: the listener reloads to lift the TLS 1.2 cap
    assert _restart_signal().exists()


def test_without_wstep_on_the_listener_is_left_alone(app, auth_client, no_profile):
    with app.app_context():
        _set('wstep_enabled', 'false')
        db.session.commit()
    _clear_restart_signal()
    assert auth_client.post(WITHDRAWAL, json={}).status_code == 200
    assert not _restart_signal().exists()


def test_in_ha_the_withdrawal_queues_the_rolling_restart(app, auth_client, no_profile, monkeypatch):
    from services.cluster_commands import RESTART
    monkeypatch.setattr('utils.ha.ha_enabled', lambda: True)
    with app.app_context():
        last = db.session.query(db.func.max(ClusterCommand.id)).scalar() or 0
    try:
        r = auth_client.post(WITHDRAWAL, json={'template_ids': []})
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert [c.kind for c in ClusterCommand.query.filter(ClusterCommand.id > last)] == [RESTART]
    finally:
        with app.app_context():
            ClusterCommand.query.filter(ClusterCommand.id > last).delete()
            db.session.commit()


def test_an_unknown_template_changes_nothing(app, auth_client, no_profile):
    ticked = _template(app, autoenroll=True)
    r = auth_client.post(WITHDRAWAL, json={'template_ids': [ticked, 987654321]})
    assert r.status_code == 404
    with app.app_context():
        assert _get('xcep_enabled') == 'true' and _get('kerberos_spn') == SPN
        assert db.session.get(CertificateTemplate, ticked).autoenroll_enabled is True


@pytest.mark.parametrize('body', [{'template_ids': 'x'}, {'template_ids': [True]}, {'template_ids': ['1']}, []])
def test_a_malformed_body_is_a_400(auth_client, no_profile, body):
    assert auth_client.post(WITHDRAWAL, json=body).status_code == 400


@pytest.mark.parametrize('permissions, templates', [
    (['read:xcep', 'write:xcep', 'write:kerberos'], False),
    (['read:xcep', 'write:xcep', 'write:wstep'], False),
    (['read:xcep', 'write:xcep', 'write:wstep', 'write:kerberos'], True),
])
def test_the_withdrawal_needs_every_scope_it_writes(app, limited, no_profile, permissions, templates):
    """The scopes of the shared settings for the switches it turns off, and write:templates for a template cleared."""
    client = limited(permissions)
    ticked = _template(app, autoenroll=True)
    r = client.post(WITHDRAWAL, json={'template_ids': [ticked] if templates else []})
    assert r.status_code == 403
    with app.app_context():
        assert _get('xcep_enabled') == 'true'
        assert db.session.get(CertificateTemplate, ticked).autoenroll_enabled is True


def test_reading_the_withdrawal_needs_the_read_scope_of_windows_enrollment(viewer_client, no_profile):
    assert viewer_client.get(WITHDRAWAL).status_code == 403
    assert viewer_client.post(WITHDRAWAL, json={}).status_code == 403


# Decision 4: the health probe of AD connectors

def test_the_health_probe_is_skipped_without_a_connector(app):
    from models import ADConnectorConfig
    from tests.windows_profile_support import connectors_kept
    with connectors_kept(app):
        with app.app_context():
            WindowsEnrollmentProfile.query.update({'connector_id': None})
            ADConnectorConfig.query.delete()
            db.session.commit()
            status = app.scheduler.run_task_now('ad_connector_health')
        assert status['last_status'] == 'skipped'
        assert status['last_reason'] == 'not configured or disabled'


def test_a_cn_pattern_left_invalid_by_the_withdrawal_goes_with_its_flag(app, auth_client, no_profile):
    """A user template loses "subject from AD": its CN pattern would block every later save."""
    ticked = _template(app, autoenroll=True, ad_subject=True)
    with app.app_context():
        db.session.get(CertificateTemplate, ticked).subject_cn_pattern = '{username}'
        db.session.commit()
        last = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    listed = {t['id']: t for t in auth_client.get(WITHDRAWAL).get_json()['data']['templates']}
    assert listed[ticked]['loses_cn_pattern'] is True
    r = auth_client.post(WITHDRAWAL, json={'template_ids': [ticked]})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['data']['cn_patterns_cleared'] == [db_name(app, ticked)]
    with app.app_context():
        assert db.session.get(CertificateTemplate, ticked).subject_cn_pattern is None
        row = AuditLog.query.filter(AuditLog.id > last, AuditLog.resource_id == str(ticked)).one()
        assert 'subject_cn_pattern {username} cleared' in row.details
    r = auth_client.put(f'/api/v2/templates/{ticked}', json={'description': 'after the withdrawal'})
    assert r.status_code == 200, r.get_json()


def test_a_cn_pattern_still_valid_after_the_withdrawal_is_kept(app, auth_client, no_profile):
    ticked = _template(app, ad_subject=True)
    with app.app_context():
        t = db.session.get(CertificateTemplate, ticked)
        t.template_type, t.subject_cn_pattern = 'web_server', '{hostname}'
        db.session.commit()
    listed = {t['id']: t for t in auth_client.get(WITHDRAWAL).get_json()['data']['templates']}
    assert listed[ticked]['loses_cn_pattern'] is False
    r = auth_client.post(WITHDRAWAL, json={'template_ids': [ticked]})
    assert r.status_code == 200 and r.get_json()['data']['cn_patterns_cleared'] == []
    with app.app_context():
        assert db.session.get(CertificateTemplate, ticked).subject_cn_pattern == '{hostname}'


def db_name(app, template_id):
    with app.app_context():
        return db.session.get(CertificateTemplate, template_id).name


@pytest.mark.parametrize('ha', [False, True], ids=['single-node', 'ha'])
def test_a_keytab_file_left_after_the_last_profile_is_removed_at_start(app, no_profile, monkeypatch, caplog, ha):
    """No profile and no stored keytab: a file left on this node (a failed removal, a node down
    during the deletion) is removed, never adopted into a profile created again."""
    from config.settings import Config
    monkeypatch.setattr(Config, 'HA_MODE', ha)
    negotiate_auth.KEYTAB_PATH.write_bytes(keytab(SPN))
    with caplog.at_level('INFO', logger=negotiate_auth.logger.name):
        negotiate_auth.restore_keytab_at_start(app)
    assert not negotiate_auth.KEYTAB_PATH.exists()
    with app.app_context():
        assert WindowsEnrollmentProfile.query.count() == 0
        assert shared_files.read_file(shared_files.KERBEROS_KEYTAB) is None
    assert 'no Windows enrollment profile remains' in caplog.text
    assert 'upload it again' not in caplog.text


@pytest.mark.parametrize('permissions, listed', [(['read:xcep'], False), (['read:xcep', 'read:templates'], True)])
def test_the_flagged_templates_are_named_only_to_who_reads_templates(app, limited, no_profile, permissions, listed):
    flagged = _template(app, autoenroll=True)
    # Built-in role 'none': the custom role alone says what the account reads
    data = limited(permissions, base='none').get(WITHDRAWAL).get_json()['data']
    assert data['templates_flagged'] >= 1
    assert ('templates' in data) is listed
    if listed:
        assert flagged in {t['id'] for t in data['templates']}

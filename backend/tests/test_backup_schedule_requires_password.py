"""A scheduled backup is never switched on without a stored backup password.

Both routes that write the schedule refuse the transition into "on, no
password" (400, details.reason); a state already stored that way is left as it
is and does not block unrelated saves.
"""
import pytest

from models import db, SystemConfig

GENERAL = '/api/v2/settings/general'
SCHEDULE = '/api/v2/settings/backup/schedule'
GOOD_PASSWORD = 'Sched-Backup-Pass-2026!'
KEYS = ('auto_backup_enabled', 'backup_password', 'system_name')


def _set(key, value):
    row = SystemConfig.query.filter_by(key=key).first()
    if row:
        row.value = value
    else:
        db.session.add(SystemConfig(key=key, value=value))
    db.session.commit()


def _get(key):
    db.session.expire_all()
    row = SystemConfig.query.filter_by(key=key).first()
    return row.value if row else None


@pytest.fixture
def schedule_rows(app):
    """Starts with the schedule off and no password; puts the rows back after."""
    with app.app_context():
        before = {key: _get(key) for key in KEYS}
        _set('auto_backup_enabled', 'false')
        _set('backup_password', '')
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


def _details(response):
    return (response.get_json() or {}).get('details') or {}


def test_general_enable_without_password_is_refused(app, auth_client, schedule_rows):
    r = auth_client.patch(GENERAL, json={'auto_backup_enabled': True})
    assert r.status_code == 400, r.data
    assert _details(r) == {'reason': 'backup_password_required', 'field': 'backup_password'}
    with app.app_context():
        assert _get('auto_backup_enabled') == 'false'


def test_general_enable_with_password_in_same_request(app, auth_client, schedule_rows):
    r = auth_client.patch(GENERAL, json={'auto_backup_enabled': True,
                                         'backup_password': GOOD_PASSWORD})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _get('auto_backup_enabled') == 'true'
        assert _get('backup_password')


def test_general_enable_with_refused_password_stays_off(app, auth_client, schedule_rows):
    r = auth_client.patch(GENERAL, json={'auto_backup_enabled': True, 'backup_password': 'short'})
    assert r.status_code == 400, r.data
    with app.app_context():
        assert _get('auto_backup_enabled') == 'false'


def test_general_enable_with_stored_password(app, auth_client, schedule_rows):
    assert auth_client.patch(GENERAL, json={'backup_password': GOOD_PASSWORD}).status_code == 200
    r = auth_client.patch(GENERAL, json={'auto_backup_enabled': True})
    assert r.status_code == 200, r.data


def test_schedule_route_enable_without_password_is_refused(app, auth_client, schedule_rows):
    r = auth_client.patch(SCHEDULE, json={'enabled': True})
    assert r.status_code == 400, r.data
    assert _details(r)['reason'] == 'backup_password_required'
    with app.app_context():
        assert _get('auto_backup_enabled') == 'false'


def test_schedule_route_enable_with_stored_password(app, auth_client, schedule_rows):
    assert auth_client.patch(GENERAL, json={'backup_password': GOOD_PASSWORD}).status_code == 200
    r = auth_client.patch(SCHEDULE, json={'enabled': True})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['enabled'] is True


def test_clear_while_schedule_stays_on_is_refused(app, auth_client, schedule_rows):
    r = auth_client.patch(GENERAL, json={'auto_backup_enabled': True,
                                         'backup_password': GOOD_PASSWORD})
    assert r.status_code == 200, r.data
    r = auth_client.patch(GENERAL, json={'clear_backup_password': True})
    assert r.status_code == 400, r.data
    assert _details(r)['reason'] == 'backup_schedule_active'
    with app.app_context():
        assert _get('backup_password')
        assert _get('auto_backup_enabled') == 'true'


def test_clear_with_schedule_off_in_same_request(app, auth_client, schedule_rows):
    r = auth_client.patch(GENERAL, json={'auto_backup_enabled': True,
                                         'backup_password': GOOD_PASSWORD})
    assert r.status_code == 200, r.data
    r = auth_client.patch(GENERAL, json={'clear_backup_password': True,
                                         'auto_backup_enabled': False})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _get('backup_password') == ''
        assert _get('auto_backup_enabled') == 'false'


def test_inherited_state_does_not_block_other_settings(app, auth_client, schedule_rows):
    with app.app_context():
        _set('auto_backup_enabled', 'true')
    r = auth_client.patch(GENERAL, json={'system_name': 'Inherited schedule',
                                         'auto_backup_enabled': True})
    assert r.status_code == 200, r.data
    r = auth_client.patch(SCHEDULE, json={'enabled': True, 'frequency': 'weekly'})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _get('system_name') == 'Inherited schedule'
        assert _get('auto_backup_enabled') == 'true'

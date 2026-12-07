"""The instance's default theme (#485): a family and a mode for whoever chose none.

Read without a session (the sign-in page takes it), these two values and nothing else;
written with write:settings through the general settings, each value one of the
interface's own, the change audited. Both rows travel with a backup.
"""
import json

import pytest

from models import AuditLog, SystemConfig, db

pytestmark = pytest.mark.usefixtures('drop_new_users')

URL = '/api/v2/settings/general'
PUBLIC = '/api/v2/instance-theme'
KEYS = ('instance_theme_family', 'instance_theme_mode')


def _patch(client, body):
    return client.patch(URL, data=json.dumps(body), content_type='application/json')


def _stored(app):
    with app.app_context():
        db.session.expire_all()
        return {row.key: row.value for row in SystemConfig.query.filter(SystemConfig.key.in_(KEYS))}


def _set_rows(app, values):
    with app.app_context():
        SystemConfig.query.filter(SystemConfig.key.in_(KEYS)).delete(synchronize_session=False)
        for key, value in values.items():
            db.session.add(SystemConfig(key=key, value=value))
        db.session.commit()


@pytest.fixture(autouse=True)
def clean_rows(app):
    _set_rows(app, {})
    yield
    _set_rows(app, {})


def _login(app, create_user, role):
    user = create_user(role=role)
    client = app.test_client()
    r = client.post('/api/v2/auth/login', data=json.dumps({'username': user['username'], 'password': 'TestPass123!'}),
                    content_type='application/json')
    assert r.status_code == 200, r.data
    return client


def test_unset_it_is_atelier_following_the_browser(client):
    r = client.get(PUBLIC)
    assert r.status_code == 200
    assert r.get_json()['data'] == {'theme_family': 'atelier', 'theme_mode': 'system'}


def test_the_public_read_needs_no_session_and_carries_the_two_values_only(app, client, auth_client):
    assert _patch(auth_client, {'instance_theme_family': 'sunset', 'instance_theme_mode': 'dark',
                                'system_name': 'lab-theme-check'}).status_code == 200
    r = client.get(PUBLIC)
    assert r.status_code == 200
    assert r.get_json()['data'] == {'theme_family': 'sunset', 'theme_mode': 'dark'}
    assert 'lab-theme-check' not in r.get_data(as_text=True)


def test_an_administrator_sets_it_and_the_settings_read_it_back(app, auth_client):
    r = _patch(auth_client, {'instance_theme_family': 'phosphore', 'instance_theme_mode': 'light'})
    assert r.status_code == 200, r.data
    assert _stored(app) == {'instance_theme_family': 'phosphore', 'instance_theme_mode': 'light'}
    data = auth_client.get(URL).get_json()['data']
    assert (data['instance_theme_family'], data['instance_theme_mode']) == ('phosphore', 'light')


@pytest.mark.parametrize('family', ['atelier', 'aurore', 'sunset', 'metal', 'verre', 'encre', 'phosphore'])
def test_every_family_of_the_interface_is_accepted(app, auth_client, family):
    assert _patch(auth_client, {'instance_theme_family': family}).status_code == 200
    assert _stored(app)['instance_theme_family'] == family


@pytest.mark.parametrize('key, bad', [
    ('instance_theme_family', 'gray'), ('instance_theme_family', 'purple'), ('instance_theme_family', 'Sunset'),
    ('instance_theme_family', ''), ('instance_theme_family', None), ('instance_theme_family', ['sunset']),
    ('instance_theme_mode', 'auto'), ('instance_theme_mode', ''), ('instance_theme_mode', 1),
])
def test_a_value_outside_the_lists_is_refused_and_nothing_is_stored(app, auth_client, key, bad):
    other = {'instance_theme_family': 'sunset', 'instance_theme_mode': 'dark'}
    r = _patch(auth_client, {**other, key: bad})
    assert r.status_code == 400
    assert key in r.get_json()['message']
    assert _stored(app) == {}


def test_a_garbled_row_reads_as_the_default(app, client):
    _set_rows(app, {'instance_theme_family': 'purple', 'instance_theme_mode': 'sepia'})
    assert client.get(PUBLIC).get_json()['data'] == {'theme_family': 'atelier', 'theme_mode': 'system'}


def test_write_settings_is_enough_as_for_the_instance_name(app, create_user):
    operator = _login(app, create_user, 'operator')
    assert _patch(operator, {'instance_theme_family': 'metal'}).status_code == 200
    assert _stored(app) == {'instance_theme_family': 'metal'}


@pytest.mark.parametrize('role', ['viewer', 'auditor'])
def test_without_write_settings_it_is_refused(app, create_user, role):
    reader = _login(app, create_user, role)
    r = _patch(reader, {'instance_theme_family': 'sunset', 'instance_theme_mode': 'dark'})
    assert r.status_code == 403
    assert _stored(app) == {}


def test_without_a_session_it_is_refused(app, client):
    assert _patch(client, {'instance_theme_family': 'sunset'}).status_code == 401
    assert _stored(app) == {}


def _theme_audits(app):
    with app.app_context():
        return [e.details for e in AuditLog.query.filter_by(action='instance_theme_update').order_by(AuditLog.id)]


def test_a_change_is_audited_with_both_values_before_and_after(app, auth_client):
    before = len(_theme_audits(app))
    _patch(auth_client, {'instance_theme_family': 'verre'})
    entries = _theme_audits(app)
    assert len(entries) == before + 1
    assert entries[-1] == 'Instance theme changed from atelier, system to verre, system'
    _patch(auth_client, {'instance_theme_mode': 'light'})
    assert _theme_audits(app)[-1] == 'Instance theme changed from verre, system to verre, light'


def test_an_unchanged_theme_is_not_audited(app, auth_client):
    _patch(auth_client, {'instance_theme_family': 'encre', 'instance_theme_mode': 'dark'})
    before = len(_theme_audits(app))
    _patch(auth_client, {'instance_theme_family': 'encre', 'instance_theme_mode': 'dark', 'system_name': 'x'})
    assert len(_theme_audits(app)) == before


def test_both_rows_travel_with_a_backup(app):
    from services.backup import BackupService
    _set_rows(app, {'instance_theme_family': 'sunset', 'instance_theme_mode': 'dark'})
    with app.app_context():
        exported = BackupService()._export_configuration(True)['settings']
        assert {k: exported[k] for k in KEYS} == {'instance_theme_family': 'sunset', 'instance_theme_mode': 'dark'}
    _set_rows(app, {})
    with app.app_context():
        carried = {k: exported[k] for k in KEYS}
        BackupService()._restore_settings({'configuration': {'settings': carried}}, {'settings': 0})
        db.session.commit()
    assert _stored(app) == {'instance_theme_family': 'sunset', 'instance_theme_mode': 'dark'}


@pytest.fixture
def every_setting_restored(app):
    """The whole page save writes every setting it read: put them all back as they were."""
    with app.app_context():
        before = {row.key: (row.value, row.encrypted) for row in SystemConfig.query.all()}
    yield
    with app.app_context():
        for row in SystemConfig.query.all():
            if row.key not in before:
                db.session.delete(row)
            else:
                row.value, row.encrypted = before[row.key]
        db.session.commit()


def test_a_later_save_of_the_page_keeps_the_stored_theme(app, auth_client, every_setting_restored):
    """The settings page saves its whole read-back object: after a theme save, that object carries the new theme."""
    assert _patch(auth_client, {'instance_theme_family': 'encre', 'instance_theme_mode': 'dark'}).status_code == 200
    page = auth_client.get(URL).get_json()['data']
    page['system_name'] = 'lab-after-theme'
    assert page['instance_theme_family'] == 'encre'
    r = _patch(auth_client, page)
    assert r.status_code == 200, r.data
    assert _stored(app) == {'instance_theme_family': 'encre', 'instance_theme_mode': 'dark'}

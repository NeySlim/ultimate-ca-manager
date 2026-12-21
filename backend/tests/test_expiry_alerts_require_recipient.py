"""Certificate expiry alerts are never switched on without a recipient.

The two routes that write the `cert_expiring` row refuse the transition into
"on, no recipient" (400, details.reason); a row already stored that way is left
as it is, and the check reports it was skipped instead of "0 alerts sent".
"""
import json

import pytest

from models import db
from models.email_notification import NotificationConfig

URL = '/api/v2/system/alerts/expiry'
NOTIFICATIONS = '/api/v2/settings/notifications'


@pytest.fixture
def expiry_row(app):
    """The cert_expiring row, put back after the test; returns a setter."""
    with app.app_context():
        config = NotificationConfig.query.filter_by(type='cert_expiring').first()
        snapshot = None
        if config:
            snapshot = (config.enabled, config.alert_days, config.recipients)
        else:
            db.session.add(NotificationConfig(type='cert_expiring'))
            db.session.commit()

    def set_row(enabled, recipients):
        with app.app_context():
            row = NotificationConfig.query.filter_by(type='cert_expiring').first()
            row.enabled = enabled
            row.recipients = json.dumps(recipients)
            db.session.commit()

    def read_row():
        with app.app_context():
            db.session.expire_all()
            row = NotificationConfig.query.filter_by(type='cert_expiring').first()
            return row.enabled, json.loads(row.recipients or '[]')

    set_row.read = read_row
    yield set_row
    with app.app_context():
        row = NotificationConfig.query.filter_by(type='cert_expiring').first()
        if snapshot is None:
            db.session.delete(row)
        else:
            row.enabled, row.alert_days, row.recipients = snapshot
        db.session.commit()


def _reason(response):
    return ((response.get_json() or {}).get('details') or {}).get('reason')


def test_enable_with_empty_recipients_is_refused(auth_client, expiry_row):
    expiry_row(False, [])
    r = auth_client.put(URL, json={'enabled': True, 'recipients': []})
    assert r.status_code == 400, r.data
    assert r.get_json()['details'] == {'reason': 'recipients_required', 'field': 'recipients'}
    assert expiry_row.read() == (False, [])


def test_enable_on_row_without_recipient_is_refused(auth_client, expiry_row):
    expiry_row(False, [])
    r = auth_client.put(URL, json={'enabled': True})
    assert r.status_code == 400, r.data
    assert _reason(r) == 'recipients_required'


def test_blank_recipients_count_for_nothing(auth_client, expiry_row):
    expiry_row(True, ['ops@example.org'])
    r = auth_client.put(URL, json={'recipients': ['  ']})
    assert r.status_code == 400, r.data
    assert _reason(r) == 'recipients_required'
    assert expiry_row.read() == (True, ['ops@example.org'])


def test_enable_with_a_recipient(auth_client, expiry_row):
    expiry_row(False, [])
    r = auth_client.put(URL, json={'enabled': True, 'recipients': ['a@example.org']})
    assert r.status_code == 200, r.data
    assert expiry_row.read() == (True, ['a@example.org'])


def test_disable_with_no_recipient(auth_client, expiry_row):
    expiry_row(True, ['a@example.org'])
    r = auth_client.put(URL, json={'enabled': False, 'recipients': []})
    assert r.status_code == 200, r.data
    assert expiry_row.read() == (False, [])


def test_inherited_state_does_not_block_thresholds(auth_client, expiry_row):
    expiry_row(True, [])
    r = auth_client.put(URL, json={'alert_days': [30]})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['alert_days'] == [30]


def test_notifications_route_keeps_the_same_rule(auth_client, expiry_row):
    expiry_row(False, [])
    r = auth_client.patch(NOTIFICATIONS, json={'notification_type': 'cert_expiring', 'enabled': True})
    assert r.status_code == 400, r.data
    assert _reason(r) == 'recipients_required'
    assert expiry_row.read() == (False, [])
    r = auth_client.patch(NOTIFICATIONS, json={'notification_type': 'cert_expiring',
                                               'enabled': True, 'recipients': ['b@example.org']})
    assert r.status_code == 200, r.data


def test_check_reports_skipped_without_recipient(auth_client, expiry_row):
    expiry_row(True, [])
    r = auth_client.post('/api/v2/system/alerts/expiry/check')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['cert_expiring']['skipped'] == 'no_recipients'
    assert r.get_json()['message'] == 'No e-mail sent: expiry alerts have no recipient'


def test_check_reports_no_skip_when_alerts_are_off(auth_client, expiry_row):
    expiry_row(False, [])
    r = auth_client.post('/api/v2/system/alerts/expiry/check')
    assert r.status_code == 200, r.data
    assert 'skipped' not in r.get_json()['data']['cert_expiring']


def test_screen_payload_on_default_state_passes(auth_client, expiry_row):
    """The settings screen sends the whole object back: a threshold change on a fresh install passes."""
    expiry_row(True, [])
    payload = auth_client.get(URL).get_json()['data']
    payload['alert_days'] = [45, 7]
    r = auth_client.put(URL, json=payload)
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['alert_days'] == [45, 7]
    assert expiry_row.read() == (True, [])


def test_notifications_route_passes_unchanged_state(auth_client, expiry_row):
    expiry_row(True, [])
    r = auth_client.patch(NOTIFICATIONS, json={'notification_type': 'cert_expiring', 'enabled': True,
                                               'recipients': [], 'threshold_days': 20})
    assert r.status_code == 200, r.data


def test_removing_the_last_recipient_is_refused(auth_client, expiry_row):
    expiry_row(True, ['a@example.org'])
    payload = auth_client.get(URL).get_json()['data']
    payload['recipients'] = []
    r = auth_client.put(URL, json=payload)
    assert r.status_code == 400, r.data
    assert _reason(r) == 'recipients_required'


@pytest.fixture
def no_expiry_row(app):
    """No cert_expiring row; the stored one is put back afterwards."""
    with app.app_context():
        row = NotificationConfig.query.filter_by(type='cert_expiring').first()
        snapshot = None
        if row:
            snapshot = {c.name: getattr(row, c.name) for c in NotificationConfig.__table__.columns}
            db.session.delete(row)
            db.session.commit()
    yield
    with app.app_context():
        row = NotificationConfig.query.filter_by(type='cert_expiring').first()
        if row:
            db.session.delete(row)
            db.session.commit()
        if snapshot:
            db.session.add(NotificationConfig(**snapshot))
            db.session.commit()


def _stored_enabled(app):
    with app.app_context():
        return NotificationConfig.query.filter_by(type='cert_expiring').first().enabled


def test_new_row_starts_off_like_the_screen_shows_it(app, auth_client, no_expiry_row):
    """No row reads as off; the save that creates it (thresholds, no address) stays off and passes."""
    assert auth_client.get(URL).get_json()['data']['enabled'] is False
    r = auth_client.put(URL, json={**auth_client.get(URL).get_json()['data'], 'alert_days': [30]})
    assert r.status_code == 200, r.data
    assert _stored_enabled(app) is False


def test_new_row_from_thresholds_alone_stays_off(app, auth_client, no_expiry_row):
    r = auth_client.put(URL, json={'alert_days': [30]})
    assert r.status_code == 200, r.data
    assert _stored_enabled(app) is False


def test_new_row_turned_on_without_recipient_is_refused(auth_client, no_expiry_row):
    r = auth_client.put(URL, json={'enabled': True, 'recipients': []})
    assert r.status_code == 400, r.data
    assert _reason(r) == 'recipients_required'


def test_new_row_through_notifications_route(app, auth_client, no_expiry_row):
    r = auth_client.patch(NOTIFICATIONS, json={'notification_type': 'cert_expiring', 'recipients': []})
    assert r.status_code == 200, r.data
    assert _stored_enabled(app) is False
    r = auth_client.patch(NOTIFICATIONS, json={'notification_type': 'cert_expiring', 'enabled': True})
    assert r.status_code == 400, r.data
    assert _reason(r) == 'recipients_required'


def test_other_notification_rows_created_by_patch_keep_the_model_default(app, auth_client):
    """Only the expiry row starts off when a save creates it; the others keep the model default."""
    with app.app_context():
        row = NotificationConfig.query.filter_by(type='cert_revoked').first()
        snapshot = {c.name: getattr(row, c.name) for c in NotificationConfig.__table__.columns} if row else None
        if row:
            db.session.delete(row)
            db.session.commit()
    try:
        r = auth_client.patch(NOTIFICATIONS, json={'notification_type': 'cert_revoked', 'recipients': ['ops@example.test']})
        assert r.status_code == 200, r.data
        with app.app_context():
            assert NotificationConfig.query.filter_by(type='cert_revoked').first().enabled is True
    finally:
        with app.app_context():
            row = NotificationConfig.query.filter_by(type='cert_revoked').first()
            if row:
                db.session.delete(row)
                db.session.commit()
            if snapshot:
                db.session.add(NotificationConfig(**snapshot))
                db.session.commit()

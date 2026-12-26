"""A section shows what is in force: on an instance that never saved it, the first save of one value
leaves every other value as it was shown."""
import json

import pytest

from models import SystemConfig, db
from models.email_notification import NotificationConfig, SMTPConfig
from tests.api_contract import load_contract

SECTIONS = [
    ('/api/v2/settings/email', 'patch', {'smtp_host': 'relay.example.com'}),
    ('/api/v2/settings/general', 'patch', {'timezone': 'Europe/Paris'}),
    ('/api/v2/settings/ct', 'patch', {'auto_submit': True}),
    ('/api/v2/settings/auto-renewal', 'patch', {'days_before_expiry': 20}),
    ('/api/v2/system/alerts/expiry', 'put', {'include_revoked': True}),
    ('/api/v2/system/audit/syslog', 'put', {'port': 1514}),
    ('/api/v2/system/updates/settings', 'patch', {'channel': 'rc'}),
    ('/api/v2/scep/config', 'patch', {'getcacert_chain': True}),
    ('/api/v2/est/config', 'patch', {'response_include_chain': True}),
    ('/api/v2/tsa/config', 'patch', {'policy_oid': '1.2.3.5'}),
    ('/api/v2/acme/settings', 'patch', {'caa_enforce': True}),
    ('/api/v2/acme/client/settings', 'patch', {'debug_logging': True}),
    ('/api/v2/windows-profiles/settings', 'patch', {'xcep_enabled': True}),
    ('/api/v2/mtls/settings', 'put', {'required': False}),
]


@pytest.fixture
def blank(app):
    """No stored setting, no mail server: put back afterwards."""
    from services.syslog_service import syslog_forwarder
    tables = (SystemConfig, SMTPConfig, NotificationConfig)
    with app.app_context():
        held = [(m, [{c.key: getattr(row, c.key) for c in m.__mapper__.column_attrs} for row in m.query.all()])
                for m in tables]
        for m in tables:
            m.query.delete()
        db.session.commit()
        syslog_forwarder.load_from_db()
    yield
    with app.app_context():
        for m, rows in held:
            m.query.delete()
            db.session.flush()
            for row in rows:
                db.session.add(m(**row))
        db.session.commit()
        syslog_forwarder.load_from_db()


def _read(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _write(client, url, method, body):
    r = getattr(client, method)(url, data=json.dumps(body), content_type='application/json')
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('url,method,body', SECTIONS, ids=[s[0].split('/api/v2/')[1] for s in SECTIONS])
def test_first_save_changes_nothing_else(auth_client, blank, url, method, body):
    shown = _read(auth_client, url)
    _write(auth_client, url, method, body)
    after = _read(auth_client, url)
    # What only a stored row has (its id, its flags) was not shown before
    assert {k: after[k] for k in shown if k not in body} == {k: v for k, v in shown.items() if k not in body}
    assert {k: after[k] for k in body} == body


def test_a_cleared_sender_name_is_shown_cleared(auth_client, blank):
    url = '/api/v2/settings/email'
    _write(auth_client, url, 'patch', {'smtp_host': 'relay.example.com', 'from_name': ''})
    assert _read(auth_client, url)['from_name'] == ''


def test_a_missing_port_is_not_shown_as_587(app, auth_client, blank):
    """The sender refuses a row without a port: the section shows it missing."""
    url = '/api/v2/settings/email'
    _write(auth_client, url, 'patch', {'smtp_host': 'relay.example.com'})
    with app.app_context():
        SMTPConfig.query.first().smtp_port = None
        db.session.commit()
    assert _read(auth_client, url)['smtp_port'] is None


# The sections of contracts/api/settings_defaults.json, which the interface's tests draw from
DEFAULTS = {
    'general': '/api/v2/settings/general', 'email': '/api/v2/settings/email', 'ct': '/api/v2/settings/ct',
    'auto_renewal': '/api/v2/settings/auto-renewal', 'expiry': '/api/v2/system/alerts/expiry',
    'syslog': '/api/v2/system/audit/syslog', 'updates': '/api/v2/system/updates/settings',
    'scep': '/api/v2/scep/config', 'est': '/api/v2/est/config', 'tsa': '/api/v2/tsa/config',
    'acme': '/api/v2/acme/settings', 'acme_client': '/api/v2/acme/client/settings',
}


def test_the_server_gives_every_default_the_sections_show(auth_client, blank):
    """The interface holds no default of its own: each value it draws for a blank instance is here."""
    stored = load_contract('settings_defaults')['response']
    assert set(stored) == set(DEFAULTS)
    for section, url in DEFAULTS.items():
        answer = _read(auth_client, url)
        assert {k: answer.get(k, 'missing') for k in stored[section]} == stored[section], section

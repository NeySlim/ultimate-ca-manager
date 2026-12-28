"""A mail server that refuses one address of a message: that address is a failure of its own, named in
the send log and told again at the next pass, and "Check now" says what was not delivered."""
import json
import smtplib
from datetime import timedelta
from unittest.mock import MagicMock

import pytest

import services.email_service as email_service_module
from models import Certificate, db
from models.email_notification import NotificationConfig, NotificationLog
from services.email_service import EmailService
from tests.test_expiry_alert_thresholds import _SmtpConfig, _run, _set_validity, expiry_config  # noqa: F401
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

GOOD, BAD = 'ops@example.com', 'gone@example.com'
UNKNOWN = (550, b'5.1.1 user unknown')


class Relay:
    """An SMTP server refusing the addresses of ``refusing``, as smtplib reports it."""
    def __init__(self):
        self.refusing, self.down, self.accepted = {BAD}, False, []

    def connect(self, *_a, **_k):
        if self.down:
            raise ConnectionRefusedError(111, 'Connection refused')
        server = MagicMock()
        server.sendmail.side_effect = self.sendmail
        return server

    def sendmail(self, _from, to, _body):
        refused = {a: UNKNOWN for a in to if a in self.refusing}
        if len(refused) == len(to):
            raise smtplib.SMTPRecipientsRefused(refused)
        self.accepted.append([a for a in to if a not in refused])
        return refused


@pytest.fixture
def relay(app, monkeypatch):
    relay = Relay()
    monkeypatch.setattr(EmailService, 'get_smtp_config', staticmethod(lambda: _SmtpConfig()))
    monkeypatch.setattr(email_service_module.smtplib, 'SMTP', relay.connect)
    with app.app_context():
        before = db.session.query(db.func.max(Certificate.id)).scalar() or 0
    yield relay
    with app.app_context():  # out of every alert window for the tests that follow
        Certificate.query.filter(Certificate.id > before).update(
            {'valid_to': utc_now() + timedelta(days=3000)}, synchronize_session=False)
        db.session.commit()


@pytest.fixture
def two_recipients(app, expiry_config):  # noqa: F811
    with app.app_context():
        db.session.get(NotificationConfig, expiry_config).recipients = json.dumps([GOOD, BAD])
        db.session.commit()
    return expiry_config


def _log(app, refid):
    with app.app_context():
        return [(r.recipient, r.status, r.error_message, r.threshold_days) for r in NotificationLog.query.filter_by(
            type='cert_expiring', resource_id=refid).order_by(NotificationLog.id)]


def test_the_refused_address_is_a_failure_and_the_served_one_is_not(app, relay):
    with app.app_context():
        ok, message = result = EmailService.send_email([GOOD, BAD], 's', '<p>b</p>', notification_type='refusal-test')
        rows = {r.recipient: (r.status, r.error_message) for r in
                NotificationLog.query.filter_by(type='refusal-test')}
    assert ok and BAD in message and '550' in message
    assert result.refused == {BAD: 'Address refused: 550 5.1.1 user unknown'}
    assert rows == {GOOD: ('sent', None), BAD: ('failed', 'Address refused: 550 5.1.1 user unknown')}


def test_every_address_refused_is_a_failed_mail_naming_each(app, relay):
    relay.refusing = {GOOD, BAD}
    with app.app_context():
        result = EmailService.send_email([GOOD, BAD], 's', '<p>b</p>', notification_type='refusal-test-2')
        rows = {r.recipient: r.status for r in NotificationLog.query.filter_by(type='refusal-test-2')}
    assert result[0] is False
    assert set(result.refused) == {GOOD, BAD}
    assert rows == {GOOD: 'failed', BAD: 'failed'}


def test_the_threshold_stays_open_for_the_refused_address_only(app, create_cert, two_recipients, relay):
    refid = _set_validity(app, create_cert(cn='refused-address.example.com')['id'], days_left=20)
    _run(app)
    assert [(r[0], r[1]) for r in _log(app, refid)] == [(GOOD, 'sent'), (BAD, 'failed')]

    relay.accepted.clear()
    relay.refusing = set()
    _run(app)
    assert [BAD] in relay.accepted and not any(GOOD in to for to in relay.accepted)
    assert [(r[0], r[1]) for r in _log(app, refid)] == [(GOOD, 'sent'), (BAD, 'failed'), (BAD, 'sent')]

    relay.accepted.clear()
    _run(app)
    assert relay.accepted == [], 'the threshold is closed for both'


def test_an_address_added_later_is_not_told_the_past(app, create_cert, two_recipients, relay):
    relay.refusing = set()
    _set_validity(app, create_cert(cn='added-address.example.com')['id'], days_left=20)
    _run(app)
    with app.app_context():
        db.session.get(NotificationConfig, two_recipients).recipients = json.dumps([GOOD, BAD, 'new@example.com'])
        db.session.commit()
    relay.accepted.clear()
    _run(app)
    assert relay.accepted == []


def test_check_now_names_what_was_not_delivered(app, auth_client, create_cert, two_recipients, relay):
    _set_validity(app, create_cert(cn='check-now-refused.example.com')['id'], days_left=20)
    body = auth_client.post('/api/v2/system/alerts/expiry/check').get_json()
    assert body['data']['cert_expiring'] == {'checked': 1, 'notified': 1, 'failed': 0}
    assert body['data']['undelivered'] == [
        {'recipient': BAD, 'error': 'Address refused: 550 5.1.1 user unknown'}]
    assert '1 alerts sent' in body['message'] and BAD in body['message']

    relay.down = True
    body = auth_client.post('/api/v2/system/alerts/expiry/check').get_json()
    assert body['data']['cert_expiring']['failed'] == 1
    assert [u['recipient'] for u in body['data']['undelivered']] == [BAD]
    assert 'Connection refused' in body['data']['undelivered'][0]['error']


def test_a_relay_down_tells_everyone_at_the_next_pass(app, create_cert, two_recipients, relay):
    relay.refusing, relay.down = set(), True
    refid = _set_validity(app, create_cert(cn='relay-down.example.com')['id'], days_left=20)
    result = _run(app)
    assert result['cert_expiring']['failed'] == 1
    assert {u['recipient'] for u in result['undelivered']} == {GOOD, BAD}
    relay.down = False
    _run(app)
    assert relay.accepted == [[GOOD, BAD]]
    assert [(r[0], r[1]) for r in _log(app, refid)][-2:] == [(GOOD, 'sent'), (BAD, 'sent')]


def test_a_new_validity_period_forgets_the_refusals_of_the_last(app, create_cert, two_recipients, relay):
    cert = create_cert(cn='refused-renewed.example.com')
    _set_validity(app, cert['id'], days_left=20)
    _run(app)
    relay.refusing = set()
    refid = _set_validity(app, cert['id'], days_left=20, valid_from=utc_now() + timedelta(seconds=2))
    relay.accepted.clear()
    _run(app)
    assert relay.accepted == [[GOOD, BAD]]
    with app.app_context():
        assert Certificate.query.filter_by(refid=refid).count() == 1

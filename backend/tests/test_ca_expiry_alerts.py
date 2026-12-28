"""The end of a CA is told by e-mail and webhook, at thresholds of its own, once each, and never in a burst."""
import json
import uuid
from datetime import timedelta
from email import message_from_string

import pytest

from models import CA, Certificate, SystemConfig, db
from models.email_notification import NotificationConfig, NotificationLog
from services.notification.scheduler import EXPIRY_WEBHOOKS_MARK_KEY
from services.notification_service import NotificationService
from tests.test_email_refused_recipients import BAD, GOOD, relay  # noqa: F401
from tests.test_expiry_alert_thresholds import expiry_config  # noqa: F401
from utils.datetime_utils import utc_now

URL = '/api/v2/system/alerts/expiry'


@pytest.fixture
def mails(relay, monkeypatch):  # noqa: F811
    """(addresses, subject, html) of each message the relay took."""
    taken = []
    real = relay.sendmail

    def sendmail(sender, to, body):
        refused = real(sender, to, body)
        message = message_from_string(body)
        part = next(p for p in message.walk() if p.get_content_type() == 'text/html')
        taken.append(([a for a in to if a not in refused], ' '.join(message['Subject'].split()),
                      part.get_payload(decode=True).decode()))
        return refused
    relay.sendmail = sendmail
    relay.refusing = set()
    return taken


@pytest.fixture
def events(app, monkeypatch):
    from services.events import event_bus
    seen = []
    monkeypatch.setattr(event_bus, 'emit', lambda kind, payload, ca_refid=None, meta=None: seen.append(
        (kind, payload, ca_refid)) if kind.startswith('ca.') else None)
    return seen


@pytest.fixture
def only_these_cas(app, expiry_config):  # noqa: F811
    """Every CA and certificate already there is out of the alerts for the test, and the webhook mark
    is an hour old."""
    with app.app_context():
        far = utc_now() + timedelta(days=9000)
        kept = {ca.id: ca.valid_to for ca in CA.query.all()}
        CA.query.update({'valid_to': far}, synchronize_session=False)
        ends = dict(db.session.query(Certificate.id, Certificate.valid_to).filter(Certificate.valid_to.isnot(None)))
        Certificate.query.filter(Certificate.valid_to.isnot(None)).update({'valid_to': far}, synchronize_session=False)
        mark = SystemConfig.query.filter_by(key=EXPIRY_WEBHOOKS_MARK_KEY).first()
        old_mark = mark.value if mark else None
        if mark is None:
            mark = SystemConfig(key=EXPIRY_WEBHOOKS_MARK_KEY)
            db.session.add(mark)
        mark.value = (utc_now() - timedelta(hours=1)).isoformat()
        db.session.commit()
    yield
    with app.app_context():
        db.session.rollback()
        CA.query.filter(CA.id.notin_(list(kept))).delete(synchronize_session=False)
        for ca_id, valid_to in kept.items():
            CA.query.filter_by(id=ca_id).update({'valid_to': valid_to})
        for cert_id, valid_to in ends.items():
            Certificate.query.filter_by(id=cert_id).update({'valid_to': valid_to})
        NotificationConfig.query.filter_by(type='ca_expiring').delete()
        NotificationLog.query.filter_by(type='ca_expiring').delete()
        mark = SystemConfig.query.filter_by(key=EXPIRY_WEBHOOKS_MARK_KEY).first()
        mark.value = old_mark or utc_now().isoformat()
        db.session.commit()


def _ca(app, name, days_left, *, lived=1000, **fields):
    with app.app_context():
        now = utc_now()
        ca = CA(refid=str(uuid.uuid4()), descr=name, crt='placeholder', valid_from=now - timedelta(days=lived),
                valid_to=now + timedelta(days=days_left), created_at=now - timedelta(days=lived), **fields)
        db.session.add(ca)
        db.session.commit()
        return ca.refid


def _move(app, refid, days_left):
    with app.app_context():
        CA.query.filter_by(refid=refid).update({'valid_to': utc_now() + timedelta(days=days_left)})
        db.session.commit()


def _run(app):
    with app.app_context():
        return NotificationService.run_scheduled_checks()


def _told(app, refid):
    with app.app_context():
        return [(r.recipient, r.status, r.threshold_days) for r in NotificationLog.query.filter_by(
            type='ca_expiring', resource_type='ca', resource_id=refid).order_by(NotificationLog.id)]


def test_each_threshold_is_told_once(app, only_these_cas, mails):
    refid = _ca(app, 'Alert CA', 364)
    result = _run(app)
    assert result['ca_expiring'] == {'checked': 1, 'notified': 1, 'failed': 0}
    _run(app)
    assert _told(app, refid) == [('ops@example.com', 'sent', 365)]
    (to, subject, html), = mails
    assert to == ['ops@example.com'] and 'Alert CA' in subject and '364' in subject
    assert 'Alert CA' in html
    for days, threshold in ((179, 180), (89, 90), (29, 30), (13, 14), (6, 7), (0.5, 1)):
        _move(app, refid, days)
        _run(app)
        _run(app)
        assert _told(app, refid)[-1][2] == threshold
    assert len(mails) == 7


def test_thresholds_already_passed_make_one_message_for_every_ca(app, only_these_cas, mails, events):
    refids = [_ca(app, f'Late CA {i}', days) for i, days in enumerate((300, 100, 20, 3))]
    _run(app)
    (to, subject, html), = mails
    assert '4' in subject and all(f'Late CA {i}' in html for i in range(4))
    assert html.index('Late CA 3') < html.index('Late CA 0'), 'the first to end comes first'
    assert [_told(app, r) for r in refids] == [[('ops@example.com', 'sent', t)] for t in (365, 180, 30, 7)]
    assert events == [], 'a threshold passed before the last webhook pass is not announced again'


def test_a_short_ca_only_knows_the_thresholds_below_its_lifetime(app, only_these_cas, mails):
    short = _ca(app, 'Ninety days', 85, lived=5)
    year = _ca(app, 'One year', 364.9, lived=0.1)
    _run(app)
    assert _told(app, short) == [] and _told(app, year) == []
    _move(app, short, 29)
    _run(app)
    assert _told(app, short) == [('ops@example.com', 'sent', 30)]


def test_which_cas_are_told(app, only_these_cas, mails):
    """A trust anchor without a key and an offline CA too: what they signed fails with them."""
    keyless = _ca(app, 'Imported anchor', 20)
    offline = _ca(app, 'Offline root', 20, prv='k', offline=True)
    revoked = _ca(app, 'Revoked CA', 20, revoked=True)
    expired = _ca(app, 'Expired CA', -1)
    awaiting = _ca(app, 'Awaiting CA', 20)
    with app.app_context():
        CA.query.filter_by(refid=awaiting).update({'crt': ''})
        db.session.commit()
    _run(app)
    assert [bool(_told(app, r)) for r in (keyless, offline, revoked, expired, awaiting)] == [
        True, True, False, False, False]
    assert 'UCM holds no key' in mails[0][2]


def test_a_refused_address_is_told_again_and_the_other_is_not(app, only_these_cas, expiry_config, mails, relay):  # noqa: F811
    with app.app_context():
        db.session.get(NotificationConfig, expiry_config).recipients = json.dumps([GOOD, BAD])
        db.session.commit()
    refid = _ca(app, 'Refused CA', 20)
    relay.refusing = {BAD}
    result = _run(app)
    assert [u['recipient'] for u in result['undelivered']] == [BAD]
    relay.refusing = set()
    _ca(app, 'Second CA', 20)
    mails.clear()
    _run(app)
    # One message each, whatever the address is owed
    assert sorted((to, 'Refused CA' in html, 'Second CA' in html) for to, _s, html in mails) == [
        ([BAD], True, True), ([GOOD], False, True)]
    assert _told(app, refid) == [(GOOD, 'sent', 30), (BAD, 'failed', 30), (BAD, 'sent', 30)]


def test_a_renewed_ca_starts_again(app, only_these_cas, mails):
    refid = _ca(app, 'Renewed CA', 20)
    _run(app)
    with app.app_context():  # renewed since, keeping its first day: that send was for the previous end
        NotificationLog.query.filter_by(resource_id=refid).update({'sent_at': utc_now() - timedelta(days=500)})
        db.session.commit()
    _run(app)
    assert [t for _r, _s, t in _told(app, refid)] == [30, 30]


def test_the_names_are_text_in_the_message(app, only_these_cas, mails):
    _ca(app, '<b>bold</b> CA', 20)
    _run(app)
    assert '&lt;b&gt;bold&lt;/b&gt; CA' in mails[0][2] and '<b>bold</b>' not in mails[0][2]


def test_webhooks_announce_a_threshold_when_it_is_crossed(app, only_these_cas, events):
    refid = _ca(app, 'Hook CA', 180 - 0.5 / 24)  # the 180-day threshold was crossed half an hour ago
    _ca(app, 'Quiet CA', 200)
    imported = _ca(app, 'Just imported', 20)
    with app.app_context():
        CA.query.filter_by(refid=imported).update({'created_at': utc_now() - timedelta(minutes=5)})
        db.session.commit()
    _run(app)
    _run(app)
    assert sorted((kind, p['ca']['descr'], p['threshold_days'], p['days_left'], scope) for kind, p, scope in events) == [
        ('ca.expiring', 'Hook CA', 180, 180, refid), ('ca.expiring', 'Just imported', 30, 20, imported)]
    assert not any('PRIVATE' in json.dumps(p, default=str) for _k, p, _s in events)


def test_webhooks_announce_an_expired_ca_once(app, only_these_cas, events):
    refid = _ca(app, 'Ended CA', -0.5 / 24)
    _ca(app, 'Ended and revoked', -0.5 / 24, revoked=True)
    _run(app)
    _run(app)
    assert [(kind, p['ca']['descr'], scope) for kind, p, scope in events] == [('ca.expired', 'Ended CA', refid)]


def test_webhooks_leave_without_any_mail_setting(app, only_these_cas, events, expiry_config):  # noqa: F811
    with app.app_context():
        db.session.get(NotificationConfig, expiry_config).enabled = False
        db.session.commit()
    _ca(app, 'Hook only', 90 - 0.5 / 24)
    assert _run(app)['ca_expiring'] == {'checked': 0, 'notified': 0, 'failed': 0}
    assert [p['threshold_days'] for _k, p, _s in events] == [90]


def test_the_thresholds_are_a_setting(app, auth_client, only_these_cas, mails):
    assert auth_client.get(URL).get_json()['data']['ca_alert_days'] == [365, 180, 90, 30, 14, 7, 1]
    for bad in ('30', [0], [True], [9999], None):
        assert auth_client.put(URL, json={'ca_alert_days': bad}).status_code == 400, bad
    assert auth_client.put(URL, json={'ca_alert_days': [60, 400, 60]}).get_json()['data']['ca_alert_days'] == [400, 60]
    refid = _ca(app, 'Chosen CA', 100)
    _run(app)
    assert [t for _r, _s, t in _told(app, refid)] == [400]
    assert auth_client.put(URL, json={'ca_alert_days': []}).get_json()['data']['ca_alert_days'] == []
    _move(app, refid, 20)
    assert _run(app)['ca_expiring']['checked'] == 0
    assert auth_client.put(URL, json={'ca_alert_days': [30]}).get_json()['data']['ca_alert_days'] == [30]
    _run(app)
    assert [t for _r, _s, t in _told(app, refid)] == [400, 30]


def test_check_now_counts_them(app, auth_client, only_these_cas, mails):
    for i in range(3):
        _ca(app, f'Counted {i}', 20)
    body = auth_client.post(URL + '/check').get_json()
    assert body['data']['ca_expiring'] == {'checked': 3, 'notified': 3, 'failed': 0}
    assert '3 alerts sent' in body['message']

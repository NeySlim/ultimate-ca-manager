"""What UCM gives up on stays in the work queue until it succeeds or is dropped, and is told once:
auto-renewals, deployments, orders to a public CA, and the alert e-mails themselves."""
import json
import uuid
from datetime import timedelta

import pytest

from models import (AutoRenewalFailure, CA, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery,
                    DeployTarget, SystemConfig, db)
from models.acme_models import AcmeClientOrder
from models.email_notification import NotificationConfig, NotificationLog
from services import dashboard_aggregates as da
from services.auto_renewal_service import AutoRenewalService
from services.deploy import DeployService
from services.email_service import EmailService
from tests.ca_scope_b2_support import scoped  # noqa: F401
from tests.conftest import get_json
from tests.test_ca_expiry_alerts import mails  # noqa: F401
from tests.test_dashboard_queue import URL, _set
from tests.test_email_refused_recipients import relay  # noqa: F401
from tests.test_expiry_alert_thresholds import expiry_config  # noqa: F401
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

SETTINGS = ('auto_renewal_enabled', 'auto_renewal_sources', 'auto_renewal_days', 'auto_renewal_notify_emails',
            'auto_renewal_notify_on_failure', 'auto_renewal_notify_on_renewal')
OPS = 'ops@example.com'


@pytest.fixture(autouse=True)
def _whole_queue(monkeypatch):
    monkeypatch.setattr('api.v2.dashboard_overview.DASHBOARD_MAX_ROWS', 10_000)


@pytest.fixture
def events(app, monkeypatch):
    """(event, payload, refid of the CA) of each failure announced."""
    from services.events import event_bus
    seen = []
    monkeypatch.setattr(event_bus, 'emit', lambda kind, payload, ca_refid=None, meta=None: seen.append(
        (kind, payload, ca_refid)) if kind in ('certificate.auto_renewal_failed', 'deployment.failed') else None)
    return seen


def _rows(client, *kinds):
    r = client.get(URL, query_string=[('kind', k) for k in kinds])
    assert r.status_code == 200, r.data
    return get_json(r)['data']['items']


def _row(client, kind, object_id):
    found = [i for i in _rows(client, kind) if i['id'] == object_id]
    assert len(found) <= 1, found
    return found[0] if found else None


# ------------------------------------------------------------- auto-renewal

@pytest.fixture
def renewals(app, create_ca, create_cert, monkeypatch, expiry_config):  # noqa: F811
    """A certificate of a CA that can sign, taken by auto-renewal, whose renewal is refused while ``refusing``."""
    ca = create_ca(cn=f'Failing {uuid.uuid4().hex[:6]}')
    cert = create_cert(cn=f'failing-{uuid.uuid4().hex[:6]}.example.com', ca_id=ca['id'])
    state = type('State', (), {'id': cert['id'], 'refusing': 'The CA refused: name constraint'})()
    real = AutoRenewalService.renew_certificate

    def renew(row, **kw):
        return (False, state.refusing) if state.refusing else real(row, **kw)
    monkeypatch.setattr(AutoRenewalService, 'renew_certificate', staticmethod(renew))
    listing = AutoRenewalService.get_certificates_for_renewal
    monkeypatch.setattr(AutoRenewalService, 'get_certificates_for_renewal', staticmethod(
        lambda: [c for c in listing() if c.id == state.id]))
    with app.app_context():
        saved = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in SETTINGS}
        for key, value in (('enabled', 'true'), ('sources', '["manual"]'), ('days', '30'), ('notify_emails', None),
                           ('notify_on_failure', 'true')):
            _set(f'auto_renewal_{key}', value)
        Certificate.query.filter_by(id=state.id).update({
            'valid_from': utc_now() - timedelta(days=300), 'valid_to': utc_now() + timedelta(days=5)})
        db.session.commit()
    yield state
    with app.app_context():
        db.session.rollback()
        AutoRenewalFailure.query.delete()
        for key, value in saved.items():
            _set(key, value)
        db.session.commit()


def _pass(app):
    with app.app_context():
        return AutoRenewalService.run_auto_renewal()


def _update(app, cert_id, **fields):
    with app.app_context():
        Certificate.query.filter_by(id=cert_id).update(fields)
        db.session.commit()


def test_a_refused_auto_renewal_is_in_the_queue_with_its_cause(app, auth_client, renewals):
    assert _row(auth_client, 'auto_renewal_failed', renewals.id) is None
    _pass(app)
    row = _row(auth_client, 'auto_renewal_failed', renewals.id)
    assert (row['tier'], row['cause'], row['href_hint']) == (
        'critical', 'The CA refused: name constraint', f'/certificates/{renewals.id}')
    # One row per object, and the list behind it holds the same certificate
    assert [i['kind'] for i in _rows(auth_client, *da.RENEWAL_KINDS) if i['id'] == renewals.id] == ['auto_renewal_failed']
    listed = get_json(auth_client.get('/api/v2/certificates?renewal=auto_renewal_failed&per_page=100'))['data']
    assert renewals.id in [c['id'] for c in listed]


def test_it_stays_once_the_certificate_expired(app, auth_client, renewals):
    _pass(app)
    _update(app, renewals.id, valid_to=utc_now() - timedelta(days=3))
    _pass(app)
    assert _row(auth_client, 'auto_renewal_failed', renewals.id)['tier'] == 'critical'


@pytest.mark.parametrize('settle', [
    {'archived': True}, {'revoked': True}, {'serial_number': 'ABCDEF0123'}, {'source': 'msca'}])
def test_it_leaves_once_settled(app, auth_client, renewals, settle):
    """Archived, revoked, renewed by anyone, or no longer taken by auto-renewal: at once, no pass needed."""
    _pass(app)
    _update(app, renewals.id, **settle)
    assert _row(auth_client, 'auto_renewal_failed', renewals.id) is None
    with app.app_context():
        assert AutoRenewalFailure.query.filter_by(certificate_id=renewals.id).count() == 1
    renewals.refusing = None
    _pass(app)
    with app.app_context():
        assert AutoRenewalFailure.query.filter_by(certificate_id=renewals.id).count() == 0


def test_a_successful_pass_ends_it(app, auth_client, renewals):
    _pass(app)
    renewals.refusing = None
    assert _pass(app)['renewed'] == 1
    assert _row(auth_client, 'auto_renewal_failed', renewals.id) is None


def test_a_successor_issued_since_ends_it_and_an_older_twin_does_not(app, auth_client, renewals):
    _pass(app)
    with app.app_context():
        cert = db.session.get(Certificate, renewals.id)
        fields = {c.name: getattr(cert, c.name) for c in Certificate.__table__.columns
                  if c.name in ('descr', 'caref', 'crt', 'subject', 'subject_cn', 'san_dns', 'san_ip', 'source')}
        twin = Certificate(refid=str(uuid.uuid4()), valid_from=utc_now(), valid_to=cert.valid_to + timedelta(hours=1),
                           created_at=utc_now() - timedelta(days=2), **fields)
        db.session.add(twin)
        db.session.commit()
        twin_id = twin.id
    assert _row(auth_client, 'auto_renewal_failed', renewals.id) is not None
    _update(app, twin_id, created_at=utc_now() + timedelta(seconds=5))
    assert _row(auth_client, 'auto_renewal_failed', renewals.id) is None


def test_a_ca_that_cannot_sign_is_one_row_before_and_after_expiry(app, auth_client, renewals):
    _pass(app)
    with app.app_context():
        caref = db.session.get(Certificate, renewals.id).caref
        CA.query.filter_by(refid=caref).update({'offline': True})
        db.session.commit()
    kinds = lambda: [i['kind'] for i in _rows(auth_client, *da.RENEWAL_KINDS) if i['id'] == renewals.id]  # noqa: E731
    assert kinds() == ['auto_renewal_blocked']
    _update(app, renewals.id, valid_to=utc_now() - timedelta(hours=1))
    assert kinds() == ['auto_renewal_failed']


def test_it_is_told_once_to_the_expiry_recipients(app, renewals, relay, mails, events):  # noqa: F811
    """No address of its own: the expiry alerts have one."""
    _pass(app)
    _pass(app)
    assert [(to, subject) for to, subject, _html in mails] == [([OPS], 'UCM: 1 certificate renewals FAILED')]
    assert 'name constraint' in mails[0][2]
    assert [(k, p['certificate']['id'], p['error'], p['certificate']['caref'] == ca) for k, p, ca in events] == [
        ('certificate.auto_renewal_failed', renewals.id, 'The CA refused: name constraint', True)]
    assert 'PRIVATE KEY' not in json.dumps(events, default=str)


def test_its_mail_is_tried_again_until_someone_is_served(app, renewals, relay, mails):  # noqa: F811
    relay.down = True
    _pass(app)
    relay.down = False
    _pass(app)
    _pass(app)
    assert len(mails) == 1


def test_a_renewal_then_a_new_failure_is_a_new_one(app, renewals, relay, mails, events):  # noqa: F811
    _pass(app)
    renewals.refusing = None
    with app.app_context():
        _set('auto_renewal_notify_on_renewal', 'false')
        db.session.commit()
    _pass(app)
    _update(app, renewals.id, valid_to=utc_now() + timedelta(days=5), valid_from=utc_now() - timedelta(days=300))
    renewals.refusing = 'Again'
    _pass(app)
    assert len(mails) == 2 and len(events) == 2


# -------------------------------------------------------------- deployments

@pytest.fixture
def servers(app, scoped, expiry_config, monkeypatch):  # noqa: F811
    """Bindings of the certificate and CRL of CA1 to servers that refuse the connection while ``down``."""
    from services.deploy import ssh
    made = type('Made', (), {'down': True, 'targets': []})()

    def open_client(*_a, **_k):
        if made.down:
            raise ssh.DeploySSHError('Connection refused')
        from unittest.mock import MagicMock
        return MagicMock(), None
    monkeypatch.setattr(ssh, 'open_client', open_client)
    monkeypatch.setattr(ssh, 'push_files', lambda *_a, **_k: None)
    monkeypatch.setattr('services.deploy.service.decrypt_text', lambda value: value)
    monkeypatch.setattr(DeployService, 'resolve_crl_files', staticmethod(lambda binding: [('/crl', b'x', 0o644)]))

    def server(name, crl=False):
        with app.app_context():
            target = DeployTarget(name=f'{name}-{uuid.uuid4().hex[:6]}', host='h', username='u', private_key='k')
            db.session.add(target)
            db.session.flush()
            binding = (CRLDeployBinding(target_id=target.id, ca_id=scoped.ca1, crl_path='/crl') if crl
                       else DeployBinding(target_id=target.id, certificate_id=scoped.cert1, cert_path='/crt'))
            db.session.add(binding)
            db.session.commit()
            made.targets.append(target.id)
            return binding.id, target.name

    def push(binding_id, crl=False, attempts=4):
        """One delivery, on its last attempt."""
        with app.app_context():
            row = DeployDelivery(binding_id=binding_id, binding_type='crl' if crl else 'certificate',
                                 event_type='manual', attempts=attempts, next_attempt_at=utc_now())
            db.session.add(row)
            db.session.commit()
            return row.id

    def run():
        with app.app_context():
            DeployDelivery.query.filter_by(status='pending').update({'next_attempt_at': utc_now() - timedelta(minutes=1)})
            db.session.commit()
            return DeployService.process_pending_deliveries()
    made.server, made.push, made.run = server, push, run
    with app.app_context():
        DeployDelivery.query.delete()
        db.session.commit()
    yield made
    with app.app_context():
        db.session.rollback()
        DeployDelivery.query.delete()
        DeployBinding.query.filter(DeployBinding.target_id.in_(made.targets)).delete(synchronize_session=False)
        CRLDeployBinding.query.filter(CRLDeployBinding.target_id.in_(made.targets)).delete(synchronize_session=False)
        DeployTarget.query.filter(DeployTarget.id.in_(made.targets)).delete(synchronize_session=False)
        db.session.commit()


def test_a_deployment_given_up_is_a_row_until_it_succeeds(app, auth_client, scoped, servers):  # noqa: F811
    binding, name = servers.server('web')
    delivery = servers.push(binding, attempts=3)
    assert servers.run()['retry'] == 1
    assert _row(auth_client, 'deploy_failed', scoped.cert1) is None, 'an attempt still to come is not a failure'
    assert servers.run()['failed'] == 1
    row = _row(auth_client, 'deploy_failed', scoped.cert1)
    assert (row['tier'], row['cause'], row['targets'], row['deliveries'], row['href_hint']) == (
        'critical', 'Connection refused', [name], [delivery], f'/certificates/{scoped.cert1}')
    servers.down = False
    assert auth_client.post(f'/api/v2/deploy/deliveries/{delivery}/retry').status_code == 200
    assert _row(auth_client, 'deploy_failed', scoped.cert1) is None
    assert servers.run()['delivered'] == 1
    assert _row(auth_client, 'deploy_failed', scoped.cert1) is None


def test_two_servers_are_one_row_one_mail_and_two_events(app, auth_client, scoped, servers, relay, mails, events):  # noqa: F811
    (one, name1), (two, name2) = servers.server('web1'), servers.server('web2')
    servers.push(one, attempts=3), servers.push(two, attempts=3)
    servers.run()
    assert mails == [] and events == [], 'an attempt that will be made again is not told'
    servers.run()
    servers.run()
    row = _row(auth_client, 'deploy_failed', scoped.cert1)
    assert sorted(row['targets']) == [name1, name2] and len(row['deliveries']) == 2
    (to, subject, html), = mails
    assert to == [OPS] and '2 deployments' in subject and name1 in html and name2 in html
    assert [(k, p['target']['name'], p['error'], p['certificate']['id'], ca) for k, p, ca in events] == [
        ('deployment.failed', n, 'Connection refused', scoped.cert1, scoped.ref1) for n in (name1, name2)]


@pytest.mark.parametrize('body,told', [
    ({'enabled': False}, []), ({'enabled': True, 'recipients': ['servers@example.com']}, ['servers@example.com'])])
def test_a_kind_of_message_can_be_switched_off_or_sent_elsewhere(app, auth_client, servers, relay, mails, body, told):  # noqa: F811
    r = auth_client.patch('/api/v2/settings/notifications', json={'notification_type': 'deploy_failed', **body})
    assert r.status_code == 200, r.data
    try:
        servers.push(servers.server('web')[0])
        servers.run()
        assert [to for to, *_ in mails] == ([told] if told else [])
    finally:
        with app.app_context():
            NotificationConfig.query.filter_by(type='deploy_failed').delete()
            db.session.commit()


def test_what_ends_a_failed_deployment(app, auth_client, scoped, servers):  # noqa: F811
    binding, _name = servers.server('web')
    old, last = servers.push(binding), servers.push(binding)
    servers.run()
    seen = lambda: _row(auth_client, 'deploy_failed', scoped.cert1) is not None  # noqa: E731
    assert seen()

    def alter(model, row_id, **fields):
        with app.app_context():
            model.query.filter_by(id=row_id).update(fields)
            db.session.commit()
    alter(DeployBinding, binding, enabled=False)
    assert not seen()
    alter(DeployBinding, binding, enabled=True, attention_reason='successor_without_key')
    assert not seen(), 'the certificate left behind has its own row'
    alter(DeployBinding, binding, attention_reason=None)
    alter(DeployTarget, servers.targets[0], enabled=False)
    assert not seen()
    alter(DeployTarget, servers.targets[0], enabled=True)
    alter(Certificate, scoped.cert1, archived=True)
    assert not seen()
    alter(Certificate, scoped.cert1, archived=False)
    assert seen()
    alter(DeployDelivery, old, status='delivered', delivered_at=utc_now() + timedelta(minutes=1))
    assert not seen(), 'the older delivery was retried since and the files are there'
    alter(DeployDelivery, old, status='failed', delivered_at=None)
    servers.push(binding)
    assert not seen(), 'a newer delivery is on its way'


def test_a_failure_older_than_the_upgrade_is_not_dug_out(app, auth_client, scoped, servers):  # noqa: F811
    binding, _name = servers.server('web')
    delivery = servers.push(binding)
    servers.run()
    with app.app_context():
        DeployDelivery.query.filter_by(id=delivery).update({'failed_at': None})
        db.session.commit()
    assert _row(auth_client, 'deploy_failed', scoped.cert1) is None


def test_a_crl_not_deployed_is_the_row_of_its_ca(app, auth_client, scoped, servers, events):  # noqa: F811
    binding, name = servers.server('crl', crl=True)
    servers.push(binding, crl=True)
    servers.run()
    row = _row(auth_client, 'crl_deploy_failed', scoped.ca1)
    assert (row['tier'], row['targets'], row['href_hint']) == ('critical', [name], f'/crl-ocsp?ca={scoped.ca1}')
    assert [(k, p['ca']['id'], ca) for k, p, ca in events] == [('deployment.failed', scoped.ca1, scoped.ref1)]


def test_a_deployment_names_only_what_the_caller_may_read(app, auth_client, scoped, servers):  # noqa: F811
    binding, name = servers.server('secret-server')
    servers.push(binding)
    servers.run()
    dash = ('read:dashboard',)
    row = _row(scoped.client(permissions=dash, scoped=('read:certificates',)), 'deploy_failed', scoped.cert1)
    assert row is not None and not {'cause', 'targets', 'deliveries'} & set(row)
    assert _row(auth_client, 'deploy_failed', scoped.cert1)['targets'] == [name]
    other = scoped.client(permissions=dash, scoped=('read:certificates',), ca_ids=[scoped.ca2])
    assert _rows(other, 'deploy_failed') == []
    assert _rows(scoped.client(permissions=dash, scoped=('read:cas',)), 'deploy_failed') == []


# ------------------------------------------------- orders to a public CA

@pytest.fixture
def orders(app):
    made = []

    def order(**fields):
        with app.app_context():
            values = {'domains': json.dumps([f'{uuid.uuid4().hex[:8]}.example.com']), 'status': 'invalid',
                      'error_message': 'CAA record forbids issuance', **fields}
            row = AcmeClientOrder(**values)
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id, row.domains
    yield order
    with app.app_context():
        AcmeClientOrder.query.filter(AcmeClientOrder.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def test_a_first_order_that_failed_is_a_row_with_its_cause(app, auth_client, orders):
    kind = 'acme_client_order_failed'
    order_id, domains = orders()
    row = _row(auth_client, kind, order_id)
    assert (row['tier'], row['cause'], row['label']) == ('critical', 'CAA record forbids issuance', json.loads(domains)[0])
    assert _row(auth_client, kind, orders(status='pending')[0]) is not None
    assert _row(auth_client, kind, orders(status='error')[0]) is not None
    assert _row(auth_client, kind, orders(status='ready')[0]) is not None  # its CSR refused, waiting for another key
    for fields in ({'status': 'pending', 'error_message': None}, {'status': 'ready', 'error_message': None}, {'status': 'issued'}, {'is_proxy_order': True},
                   {'created_at': utc_now() - timedelta(days=8)}, {'renewal_of_order_id': order_id},
                   {'renewal_failures': 1}):
        assert _row(auth_client, kind, orders(**fields)[0]) is None, fields
    orders(status='pending', error_message=None, domains=domains)
    assert _row(auth_client, kind, order_id) is None, 'ordered again since'


def test_a_renewal_that_fails_names_its_cause(app, auth_client, orders):
    order_id, _ = orders(status='issued', renewal_failures=2, error_message='DNS provider refused')
    assert _row(auth_client, 'acme_client_renewal_failed', order_id)['cause'] == 'DNS provider refused'


def test_an_order_slowed_to_once_a_day_is_mailed_once(app, orders, relay, mails, expiry_config, monkeypatch):  # noqa: F811
    from services import acme_renewal_service as renewals_
    made = [orders(status='issued', renewal_enabled=True, renewal_failures=n) for n in (3, 4, 5)]
    ids, names = [i for i, _ in made], [json.loads(domains)[0] for _, domains in made]

    def refuse(order, **_kw):
        raise RuntimeError('DNS provider refused')
    monkeypatch.setattr(renewals_, 'renew_certificate', refuse)
    monkeypatch.setattr(renewals_, '_order_is_due', lambda order, *_a: order.id in ids)
    monkeypatch.setattr(renewals_, 'retry_upstream_revocations', lambda: 0)
    with app.app_context():
        renewals_.scheduled_acme_renewal()
        assert len(mails) == 1 and 'DNS provider refused' in mails[0][2]
        assert [name in mails[0][2] for name in names] == [False, True, False]
        renewals_.scheduled_acme_renewal()
        assert len(mails) == 2, 'the third order reaches the limit in its turn'
        renewals_.scheduled_acme_renewal()
    assert len(mails) == 2


# ------------------------------------------------- the alert e-mails

@pytest.fixture
def alerting(app, expiry_config):  # noqa: F811
    """A mail server ready to send, the expiry alerts on, and an empty send log."""
    from models.email_notification import SMTPConfig
    with app.app_context():
        rows = {row.id: row.enabled for row in NotificationConfig.query.filter(NotificationConfig.type != 'cert_expiring')}
        NotificationConfig.query.filter(NotificationConfig.type != 'cert_expiring').update({'enabled': False})
        smtp = SMTPConfig.query.first()
        kept = {c: getattr(smtp, c) for c in ('smtp_host', 'smtp_port', 'smtp_from', 'enabled')} if smtp else None
        if smtp is None:
            smtp = SMTPConfig()
            db.session.add(smtp)
        smtp.smtp_host, smtp.smtp_port, smtp.smtp_from, smtp.enabled = 'mail.example', 25, 'ucm@example.com', True
        NotificationLog.query.delete()
        saved = getattr(SystemConfig.query.filter_by(key='auto_renewal_enabled').first(), 'value', None)
        _set('auto_renewal_enabled', 'false')
        db.session.commit()
        smtp_id = smtp.id

    def change(recipients=None, **smtp_fields):
        with app.app_context():
            if recipients is not None:
                db.session.get(NotificationConfig, expiry_config).recipients = json.dumps(recipients)
            for key, value in smtp_fields.items():
                setattr(db.session.get(SMTPConfig, smtp_id), key, value)
            db.session.commit()
    yield change
    with app.app_context():
        db.session.rollback()
        NotificationLog.query.delete()
        for row_id, enabled in rows.items():
            NotificationConfig.query.filter_by(id=row_id).update({'enabled': enabled})
        if kept is None:
            SMTPConfig.query.filter_by(id=smtp_id).delete()
        else:
            SMTPConfig.query.filter_by(id=smtp_id).update(kept)
        _set('auto_renewal_enabled', saved)
        db.session.commit()


def _logged(app, *rows):
    with app.app_context():
        for recipient, status, error in rows:
            db.session.add(NotificationLog(type='x', recipient=recipient, status=status, error_message=error))
            db.session.flush()
        db.session.commit()


def _alert_row(client):
    rows = _rows(client, 'alert_email_failing')
    return rows and (rows[0]['tier'], rows[0]['reason'], rows[0]['label'], rows[0]['cause'])


def test_alerts_that_reach_nobody_are_in_the_queue(app, auth_client, alerting):
    assert _alert_row(auth_client) == []
    alerting(recipients=[' '])
    assert _alert_row(auth_client) == ('warning', 'no_recipient', '', None)
    alerting(recipients=[OPS], enabled=False)
    assert _alert_row(auth_client) == ('warning', 'no_server', OPS, None)
    alerting(enabled=True)
    _logged(app, (OPS, 'failed', 'Connection refused'))
    assert _alert_row(auth_client) == ('critical', 'refused', OPS, 'Connection refused')
    row, = _rows(auth_client, 'alert_email_failing')
    assert row['href_hint'] == '/settings?tab=email'


def test_a_relay_that_works_again_ends_it_and_a_refused_address_waits_for_its_own_mail(app, auth_client, alerting):
    alerting(recipients=[OPS, 'gone@example.com'])
    _logged(app, (OPS, 'failed', 'Connection refused'), ('gone@example.com', 'failed', 'Connection refused'),
            ('someone@example.com', 'sent', None))
    assert _alert_row(auth_client) == []
    _logged(app, ('gone@example.com', 'failed', 'Address refused: 550 unknown'), (OPS, 'sent', None))
    assert _alert_row(auth_client) == ('warning', 'refused', 'gone@example.com', 'Address refused: 550 unknown')
    _logged(app, ('gone@example.com', 'sent', None))
    assert _alert_row(auth_client) == []


def test_only_who_reads_the_settings_sees_it(app, scoped, alerting):  # noqa: F811
    alerting(recipients=[' '])
    blind = scoped.client(permissions=('read:dashboard',), scoped=('read:certificates',))
    data = get_json(blind.get(URL))['data']
    assert data['counts']['alert_email_failing'] == 0
    assert not [i for i in data['items'] if i['kind'] == 'alert_email_failing']


def test_alerts_switched_off_ask_for_nothing(app, auth_client, alerting, expiry_config):  # noqa: F811
    alerting(recipients=[], enabled=False)
    with app.app_context():
        db.session.get(NotificationConfig, expiry_config).enabled = False
        db.session.commit()
    assert _alert_row(auth_client) == []

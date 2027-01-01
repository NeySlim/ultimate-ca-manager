"""The work queue reads its union once, rebuilds no alias from one call to the next, and lists what it always
did: one row of every kind, with the items, order and totals written out."""
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event

from auth.permissions import CA_SCOPABLE_PERMISSIONS
from models import (AutoRenewalFailure, CA, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery,
                    DeployTarget, SystemConfig, db)
from models.acme_models import AcmeAccount, AcmeClientOrder, AcmeOrder
from models.crl import CRLMetadata
from models.hsm import CREDENTIALS_REFUSED, HsmProvider
from models.key_recovery import KeyRecoveryRequest
from models.policy import ApprovalRequest
from models.scep import SCEPRequest
from models.truststore import TrustedCertificate
from services import dashboard_aggregates as da
from services import dashboard_failures
from services.binding_attention import HTTPS_LEFT_BEHIND_KEY
from services.https_binding import BOUND_REFID_KEY
from tests.own_thread import on_this_thread
from utils.datetime_utils import utc_isoformat, utc_now

SETTINGS = {'auto_renewal_enabled': 'true', 'auto_renewal_sources': '["manual"]', 'auto_renewal_days': '30'}
ALL_ROWS = 1_000_000


def _unions(call):
    """(JIT setting, statement) of each statement call() runs that reads the union of the kinds."""
    seen = []

    @on_this_thread
    def listener(conn, cursor, statement, parameters, context, executemany):
        if "'acme_order_failed' AS kind" in statement:
            jit = None
            if conn.dialect.name == 'postgresql':
                with conn.connection.driver_connection.cursor() as other:
                    jit = other.execute('SHOW jit').fetchone()[0]
            seen.append((jit, statement))

    event.listen(db.engine, 'before_cursor_execute', listener)
    try:
        call()
    finally:
        event.remove(db.engine, 'before_cursor_execute', listener)
    return seen


def test_the_union_is_read_once_for_the_items_and_the_counts(app):
    with app.app_context():
        assert len(_unions(lambda: da.work_queue(db.session, 10))) == 1
        db.session.rollback()


def test_postgresql_reads_the_union_without_jit(app):
    """On a large table its cost starts the JIT, which took 24 of the 25 s of a call at 100,000 certificates."""
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('the JIT is PostgreSQL\'s')
        db.session.rollback()
        db.session.execute(db.text('SET LOCAL jit = on'))
        assert [jit for jit, _ in _unions(lambda: da.work_queue(db.session, 10))] == ['off']
        db.session.rollback()


def test_a_later_call_makes_no_alias(app, monkeypatch):
    """An alias copies every column of its table when first used: making them took half the time of a call."""
    with app.app_context():
        da.work_queue(db.session, 10)
        made = []
        for module in (da, dashboard_failures):
            real = module.aliased
            monkeypatch.setattr(module, 'aliased', lambda *a, _real=real, **kw: made.append(a) or _real(*a, **kw))
        da.work_queue(db.session, 10)
        db.session.rollback()
    assert made == []


@pytest.fixture
def every_kind(app, monkeypatch):
    """One row per kind, two approvals and two anchors: ``(now, CA ids, {name: id})``."""
    now = utc_now().replace(microsecond=0)
    tag, rows, ids = uuid.uuid4().hex[:8], [], {}
    day, far = timedelta(days=1), now + timedelta(days=3650)

    def add(name, row):
        db.session.add(row)
        db.session.flush()
        rows.append(row)
        ids[name] = row.id
        return row

    def ca(name, **kw):
        kw = {'prv': 'k', 'valid_to': far, **kw}
        return add(name, CA(refid=str(uuid.uuid4()), descr=name, crt='placeholder', subject=f'CN={name}-{tag}', **kw))

    def cert(name, days, ca_row, **kw):
        kw = {'source': 'manual', 'prv': 'k', 'valid_from': now - 300 * day, 'serial_number': str(uuid.uuid4().int), **kw}
        return add(name, Certificate(refid=str(uuid.uuid4()), descr=name, subject_cn=f'{name}-{tag}', crt='placeholder',
                                     caref=ca_row.refid, valid_to=now + days * day, revoked=False, archived=False, **kw))

    with app.app_context():
        saved = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None)
                 for k in (*SETTINGS, HTTPS_LEFT_BEHIND_KEY, BOUND_REFID_KEY)}
        ok, offline = ca('ok'), ca('offline', offline=True)
        ca('behind')
        ca('refused', cabf_mode=True)
        due = ca('due', cdp_enabled=True)
        ca('missing', cdp_enabled=True)
        ca('expiring', valid_to=now + 200 * day)
        add('crl', CRLMetadata(ca_id=due.id, crl_number=1, this_update=now - 8 * day, next_update=now - day,
                               crl_pem='-', crl_der=b'-'))
        account = add('account', AcmeAccount(jwk='{}', jwk_thumbprint=tag))
        add('order', AcmeOrder(account_id=account.account_id, status='invalid', created_at=now - 2 * day,
                               identifiers='[{"type": "dns", "value": "order.test"}]'))
        add('renewal', AcmeClientOrder(domains='["renewal.test"]', renewal_failures=2, last_error_at=now - 3 * day,
                                       error_message='dns'))
        add('first', AcmeClientOrder(domains=f'["first-{tag}.test"]', status='invalid', error_message='caa',
                                     created_at=now - 4 * day, updated_at=now - 4 * day))
        add('urgent', ApprovalRequest(request_type='certificate', status='pending', ca_id=ok.id,
                                      expires_at=now + timedelta(hours=2), created_at=now))
        add('calm', ApprovalRequest(request_type='renewal', status='pending', created_at=now - 5 * day))
        add('scep', SCEPRequest(transaction_id=tag, csr='-', status='pending', subject='CN=scep,O=x', created_at=now - 6 * day))
        add('recovery', KeyRecoveryRequest(cert_id=1, reason='lost', requested_by='admin', cert_cn='recovery',
                                           requested_at=now - 7 * day))
        cert('manual', 20, ok, source='import')
        cert('client', 5, ok, source='scep', prv=None)
        cert('blocked', 6, offline)
        declined = cert('declined', 7, ok)
        add('rejection', ApprovalRequest(request_type='renewal', status='rejected', created_at=now, request_data=json.dumps(
            {'certificate_id': declined.id, 'trigger': 'manual'})))
        failed = cert('failed', 8, ok)
        add('failure', AutoRenewalFailure(certificate_id=failed.id, serial_number=failed.serial_number, error='no answer'))
        target = add('target', DeployTarget(name=f'target-{tag}', host='h', username='u', private_key='k'))
        left, deployed = cert('left', 300, ok), cert('deployed', 400, ok)
        add('binding_left', DeployBinding(target_id=target.id, certificate_id=left.id, attention_reason='key_kept'))
        binding = add('binding', DeployBinding(target_id=target.id, certificate_id=deployed.id))
        crl_binding = add('crl_binding', CRLDeployBinding(target_id=target.id, ca_id=ok.id, crl_path='/x'))
        for name, one, kind in (('delivery', binding, DeployDelivery.BINDING_CERTIFICATE),
                                ('crl_delivery', crl_binding, DeployDelivery.BINDING_CRL)):
            add(name, DeployDelivery(binding_id=one.id, binding_type=kind, event_type='renewed', status='failed',
                                     failed_at=now - 9 * day, last_error='refused'))
        for name, days in (('anchor_soon', 40), ('anchor_lapsed', -10), ('anchor_long_lapsed', -500)):
            add(name, TrustedCertificate(name=name, certificate_pem='-', fingerprint_sha256=uuid.uuid4().hex * 2,
                                         not_after=now + days * day))
        add('suspended', HsmProvider(name=f'pin-{tag}', type='pkcs11', config='{}', failure_cause=CREDENTIALS_REFUSED,
                                     failing_since=now - 11 * day))
        add('failing', HsmProvider(name=f'down-{tag}', type='pkcs11', config='{}', failure_cause='unreachable',
                                   failing_since=now - 12 * day))
        for key, value in {**SETTINGS, HTTPS_LEFT_BEHIND_KEY: 'x', BOUND_REFID_KEY: left.refid}.items():
            _set(key, value)
        db.session.commit()
        ids['https'] = SystemConfig.query.filter_by(key=HTTPS_LEFT_BEHIND_KEY).one().id
        ids['alert'] = 1
        oldest = now - 13 * day
        # The three inputs read outside the union, each with its own tests
        monkeypatch.setattr('services.crl.content.cas_to_publish', lambda now=None: {ids['behind']: (2, oldest)})
        monkeypatch.setattr('services.cabf.revocation.cas_refusing_their_crl', lambda cas=None: [ids['refused']])
        monkeypatch.setattr('services.notification.reach.alert_problem', lambda: {
            'reason': 'refused', 'critical': False, 'addresses': ['a@x.test', 'b@x.test'], 'error': '550', 'at': now - 14 * day})
        try:
            yield now, ids
        finally:
            db.session.rollback()
            for row in reversed(rows):
                db.session.delete(row)
                db.session.flush()
            for key, value in saved.items():
                _set(key, value)
            db.session.commit()


def _set(key, value):
    row = SystemConfig.query.filter_by(key=key).first()
    if value is None:
        if row is not None:
            db.session.delete(row)
    elif row is None:
        db.session.add(SystemConfig(key=key, value=value))
    else:
        row.value = value


# (tier, kind, row, label when fixed, days from now), in the order of the queue
EXPECTED = [
    ('critical', 'revocation_unpublished', 'behind', 'behind', -13),
    ('critical', 'hsm_provider_failing', 'failing', None, -12),
    ('critical', 'hsm_provider_suspended', 'suspended', None, -11),
    ('critical', 'crl_deploy_failed', 'ok', 'ok', -9),
    ('critical', 'deploy_failed', 'deployed', None, -9),
    ('critical', 'acme_client_order_failed', 'first', None, -4),
    ('critical', 'acme_client_renewal_failed', 'renewal', 'renewal.test', -3),
    ('critical', 'acme_order_failed', 'order', 'order.test', -2),
    ('critical', 'crl_due', 'due', 'due', -1),
    ('critical', 'crl_missing', 'missing', 'missing', 0),
    ('critical', 'crl_refused', 'refused', 'refused', 0),
    ('critical', 'approval_pending', 'urgent', 'certificate', 2 / 24),
    ('critical', 'auto_renewal_blocked', 'blocked', None, 6),
    ('critical', 'auto_renewal_failed', 'failed', None, 8),
    ('critical', 'deploy_binding_left_behind', 'binding_left', None, 300),
    ('critical', 'https_binding_left_behind', 'https', 'left', 300),
    ('critical', 'truststore_expiring', 'anchor_lapsed', 'anchor_lapsed', -10),
    ('critical', 'truststore_expiring', 'anchor_long_lapsed', 'anchor_long_lapsed', -500),
    ('warning', 'alert_email_failing', 'alert', 'a@x.test, b@x.test', -14),
    ('warning', 'key_recovery_pending', 'recovery', 'recovery', -7),
    ('warning', 'scep_request_pending', 'scep', 'scep', -6),
    ('warning', 'approval_pending', 'calm', 'renewal', -5),
    ('warning', 'client_renewal_overdue', 'client', None, 5),
    ('warning', 'renewal_declined', 'declined', None, 7),
    ('warning', 'manual_renewal_due', 'manual', None, 20),
    ('warning', 'truststore_expiring', 'anchor_soon', 'anchor_soon', 40),
    ('warning', 'ca_expiring', 'expiring', 'expiring', 200),
]


def _written(now, ids, expected=EXPECTED):
    return [(tier, kind, ids[name], utc_isoformat(now + timedelta(days=days))) for tier, kind, name, _, days in expected]


def _read(items):
    return [(i['tier'], i['kind'], i['id'], i['due_at']) for i in items]


def _mine(answer, ids):
    """The items on this test's rows, in the order given: other files leave rows of their own."""
    own = {(kind, ids[name]) for _, kind, name, _, _ in EXPECTED}
    return [i for i in answer['items'] if (i['kind'], i['id']) in own]


def test_every_kind_is_listed_and_counted_as_written(app, every_kind):
    now, ids = every_kind
    assert {kind for _, kind, *_ in EXPECTED} == set(da.QUEUE_KINDS)
    answer = da.work_queue(db.session, ALL_ROWS, now=now)
    mine = _mine(answer, ids)
    assert _read(mine) == _written(now, ids)
    labels = {(kind, ids[name]): label for _, kind, name, label, _ in EXPECTED if label}
    assert {(i['kind'], i['id']): i['label'] for i in mine if (i['kind'], i['id']) in labels} == labels
    listed = {kind: sum(i['kind'] == kind for i in answer['items']) for kind in da.QUEUE_KINDS}
    assert answer['counts'] == listed and answer['total'] == len(answer['items'])
    unpublished = next(i for i in mine if i['kind'] == 'revocation_unpublished')
    assert (unpublished['count'], unpublished['can_publish']) == (2, True)


def test_the_items_are_in_order_whatever_order_the_page_is_read_in(app, every_kind, monkeypatch):
    """SQL promises no order out of a subquery: here the page comes out of its own last place first."""
    now, ids = every_kind
    written = [_read(da.work_queue(db.session, limit, now=now)['items']) for limit in (ALL_ROWS, 7)]
    real, turned = da.union_all, []

    def last_place_first(first, *others):
        if 'place' in first.selected_columns:
            turned.append(first)
            page = first.subquery()
            first = db.select(db.select(page).order_by(page.c.place.desc()).limit(ALL_ROWS).subquery())
        return real(first, *others)

    monkeypatch.setattr(da, 'union_all', last_place_first)
    assert [_read(da.work_queue(db.session, limit, now=now)['items']) for limit in (ALL_ROWS, 7)] == written
    assert len(turned) == 2


def test_a_limit_or_a_kind_shortens_the_items_and_not_the_counts(app, every_kind):
    now, ids = every_kind
    whole = da.work_queue(db.session, ALL_ROWS, now=now)
    for limit in (1, 5, len(whole['items']) - 1):
        cut = da.work_queue(db.session, limit, now=now)
        assert (cut['items'], cut['counts'], cut['total']) == (whole['items'][:limit], whole['counts'], whole['total'])
    for kinds in (['truststore_expiring'], ['crl_due', 'approval_pending'], []):
        kept = da.work_queue(db.session, ALL_ROWS, now=now, kinds=kinds)
        assert kept['items'] == [i for i in whole['items'] if i['kind'] in kinds]
        assert kept['counts'] == whole['counts']


def test_a_scope_keeps_the_rows_of_its_cas(app, every_kind):
    """#464: what belongs to no CA, or to another one, is neither listed nor counted."""
    now, ids = every_kind
    scope = frozenset((ids['ok'], ids['due']))
    answer = da.work_queue(db.session, ALL_ROWS, now=now,
                           scope=lambda permission: scope if permission in CA_SCOPABLE_PERMISSIONS else frozenset())
    names = {'ok', 'deployed', 'due', 'urgent', 'failed', 'binding_left', 'https', 'client', 'declined', 'manual'}
    expected = [row for row in EXPECTED if row[2] in names]
    assert _read(answer['items']) == _written(now, ids, expected)
    assert answer['total'] == len(expected)
    nothing = da.work_queue(db.session, ALL_ROWS, now=now, scope=lambda permission: frozenset())
    assert (nothing['items'], nothing['total']) == ([], 0)

"""Work-queue rules: one kind per certificate, precedence, and the auto-renewal window."""
import json
from datetime import timedelta

import pytest

from models import CA, Certificate, SystemConfig, db
from models.policy import ApprovalRequest
from services.dashboard_aggregates import client_renews, replacement_of
from tests.conftest import get_json
from tests.test_dashboard_queue import SETTINGS, URL, _ca, _cert, _find, _set, _uncapped_listing  # noqa: F401
from utils.datetime_utils import utc_now

# The served cross world below is not in the rules fixture's rows: it goes at the end of the module
pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def rules(app):
    """Auto-renewal on for 'manual' certificates, 30 days; rows removed afterwards."""
    keys = SETTINGS + ('auto_renewal_days',)
    created = {'cas': [], 'certs': [], 'requests': []}
    with app.app_context():
        saved = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in keys}
        _set('auto_renewal_enabled', 'true')
        _set('auto_renewal_sources', '["manual"]')
        _set('auto_renewal_days', '30')
        db.session.commit()

        def ca(name, **kw):
            row = _ca(name, **kw)
            created['cas'].append(row.id)
            return row

        def cert(name, days, **kw):
            row = _cert(name, utc_now() + timedelta(days=days), **kw)
            created['certs'].append(row.id)
            return row

        def reject(certificate, **data):
            row = ApprovalRequest(request_type='renewal', status='rejected', created_at=utc_now(),
                                  request_data=json.dumps({'certificate_id': certificate.id, **data}))
            db.session.add(row)
            db.session.flush()
            created['requests'].append(row.id)

        def days(value):
            _set('auto_renewal_days', str(value))
            db.session.commit()

        yield type('Rules', (), {'ca': staticmethod(ca), 'cert': staticmethod(cert),
                                 'reject': staticmethod(reject), 'days': staticmethod(days)})
        db.session.rollback()
        ApprovalRequest.query.filter(ApprovalRequest.id.in_(created['requests'])).delete(synchronize_session=False)
        Certificate.query.filter(Certificate.id.in_(created['certs'])).delete(synchronize_session=False)
        CA.query.filter(CA.id.in_(created['cas'])).delete(synchronize_session=False)
        for key, value in saved.items():
            _set(key, value)
        db.session.commit()


# Queue ids are not unique across kinds (a CA or a request may share the number)
CERT_KINDS = ('manual_renewal_due', 'client_renewal_overdue', 'auto_renewal_blocked', 'renewal_declined')


def _queue(client):
    """The certificate kinds only: other files' leftovers would fill the capped listing."""
    r = client.get(URL, query_string=[('kind', k) for k in CERT_KINDS])
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def _kinds(client, cert_id):
    return [i['kind'] for i in _queue(client)['items'] if i['id'] == cert_id]


def test_manual_refusal_does_not_hide_a_blocked_renewal(app, auth_client, rules):
    with app.app_context():
        ca = rules.ca('rules-offline-a', offline=True, prv='k')
        cert = rules.cert('rules-manual-refusal', 10, prv='k', caref=ca.refid)
        rules.reject(cert, trigger='manual')
        db.session.commit()
        assert _find(_queue(auth_client), 'auto_renewal_blocked', cert.id) is not None


def test_automatic_refusal_parks_a_blocked_renewal_as_declined(app, auth_client, rules):
    with app.app_context():
        ca = rules.ca('rules-offline-b', offline=True, prv='k')
        cert = rules.cert('rules-auto-refusal', 10, prv='k', caref=ca.refid)
        rules.reject(cert, trigger='auto')
        db.session.commit()
        queue = _queue(auth_client)
        assert _find(queue, 'renewal_declined', cert.id) is not None
        assert _find(queue, 'auto_renewal_blocked', cert.id) is None


def test_blocked_is_bounded_by_the_auto_renewal_days(app, auth_client, rules):
    with app.app_context():
        rules.days(7)
        ca = rules.ca('rules-offline-c', offline=True, prv='k')
        far = rules.cert('rules-not-yet-due', 25, prv='k', caref=ca.refid)
        near = rules.cert('rules-due', 5, prv='k', caref=ca.refid)
        db.session.commit()
        assert _kinds(auth_client, far.id) == []
        item = _find(_queue(auth_client), 'auto_renewal_blocked', near.id)
        assert item is not None and item['tier'] == 'critical'


def test_declined_then_reissued_identically_is_superseded(app, auth_client, rules):
    with app.app_context():
        ca = rules.ca('rules-ca-d', prv='k')
        old = rules.cert('rules-reissued', 10, prv='k', caref=ca.refid)
        rules.cert('rules-reissued', 300, prv='k', caref=ca.refid)
        rules.reject(old, trigger='manual')
        db.session.commit()
        assert _kinds(auth_client, old.id) == []


def test_a_certificate_in_two_kinds_appears_once_with_the_higher_precedence(app, auth_client, rules):
    with app.app_context():
        cert = rules.cert('rules-two-kinds', 5, source='scep')
        rules.reject(cert, trigger='manual')
        db.session.commit()
        assert _kinds(auth_client, cert.id) == ['renewal_declined']


def test_a_blocked_renewal_with_a_manual_refusal_appears_once(app, auth_client, rules):
    with app.app_context():
        ca = rules.ca('rules-offline-e', offline=True, prv='k')
        cert = rules.cert('rules-blocked-and-refused', 10, prv='k', caref=ca.refid)
        rules.reject(cert, trigger='manual')
        db.session.commit()
        assert _kinds(auth_client, cert.id) == ['auto_renewal_blocked']



def test_a_keyless_msca_certificate_is_a_manual_renewal(app, auth_client, rules):
    with app.app_context():
        cert = rules.cert('rules-msca', 10, source='msca')
        db.session.commit()
        assert _kinds(auth_client, cert.id) == ['manual_renewal_due']


def test_a_certificate_under_a_revoked_ca_is_no_manual_renewal(app, auth_client, rules):
    """Renewal refuses it (CA is revoked): the queue does not offer it (#479)."""
    with app.app_context():
        ca = rules.ca('rules-revoked-ca', revoked=True, revoked_at=utc_now(), revoke_reason='keyCompromise')
        under = rules.cert('rules-under-revoked', 10, source='msca', caref=ca.refid)
        sound = rules.cert('rules-not-under-revoked', 10, source='msca')
        db.session.commit()
        assert _kinds(auth_client, under.id) == []
        assert _kinds(auth_client, sound.id) == ['manual_renewal_due']


def test_blocked_waits_for_the_last_third_of_the_lifetime(app, auth_client, rules):
    # A 30-day certificate issued yesterday is inside auto_renewal_days=30, but the
    # scheduler only acts in the last third of the lifetime: no pass has failed yet.
    with app.app_context():
        ca = rules.ca('rules-offline-third', offline=True, prv='k')
        fresh = rules.cert('rules-30d-fresh', 29, prv='k', caref=ca.refid)
        fresh.valid_from = utc_now() - timedelta(days=1)
        late = rules.cert('rules-30d-late', 9, prv='k', caref=ca.refid)
        late.valid_from = utc_now() - timedelta(days=21)
        rules.days(30)
        db.session.commit()
        assert _kinds(auth_client, fresh.id) == []
        assert _kinds(auth_client, late.id) == ['auto_renewal_blocked']


def _root_and_sub(rules, tag, **sub_kw):
    """A revoked root and its sub CA, real certificates so the sub's walk up finds the root."""
    from tests.test_certificates_chain_revoked import _sign
    from cryptography.hazmat.primitives.asymmetric import ec
    kr, ks = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    r, s = f'Rules Root {tag}', f'Rules Sub {tag}'
    root = rules.ca(r, revoked=True, revoked_at=utc_now(), revoke_reason='keyCompromise', prv='k')
    root.crt, root.subject, root.issuer = _sign(r, kr, r, kr), f'CN={r}', f'CN={r}'
    sub = rules.ca(s, caref=root.refid, prv='k', **sub_kw)
    sub.crt, sub.subject, sub.issuer = _sign(s, ks, r, kr), f'CN={s}', f'CN={r}'
    db.session.flush()
    return root, sub


def test_a_certificate_under_a_revoked_ancestor_is_a_blocked_renewal(app, auth_client, rules):
    """Renewal refuses a CA under a revoked ancestor (revoked_in_chain), not only a revoked CA."""
    with app.app_context():
        _root, sub = _root_and_sub(rules, 'blocked')
        assert sub.revoked_in_chain and not sub.revoked
        cert = rules.cert('rules-under-revoked-root', 10, prv='k', caref=sub.refid)
        db.session.commit()
        assert _kinds(auth_client, cert.id) == ['auto_renewal_blocked']


def test_a_revoked_ca_on_a_served_cross_path_only_leaves_a_manual_renewal(app, auth_client, rules):
    """Renewal signs under the CA's own chain: a revoked CA seen only on the path a served
    cross-certificate presents does not stop it, so the certificate stays due."""
    from tests.fixtures.cross_world import build_world
    w = build_world(app, auth_client, served=True)
    with app.app_context():
        root_a = db.session.get(CA, w.a_id)
        root_a.revoked, root_a.revoked_at, root_a.revoke_reason = True, utc_now(), 'keyCompromise'
        leaf = db.session.get(Certificate, w.leaf_id)
        leaf.prv, leaf.source = None, 'msca'
        leaf.valid_from, leaf.valid_to = utc_now() - timedelta(days=300), utc_now() + timedelta(days=10)
        db.session.commit()
        assert not db.session.get(CA, w.int_id).revoked_in_chain
        assert _kinds(auth_client, w.leaf_id) == ['manual_renewal_due']


def test_a_crl_row_says_whether_this_ca_can_publish_one(auth_client, rules):
    """An offline CA, or one without a key, has no CRL to publish from here: the row says so."""
    far = utc_now() + timedelta(days=3650)
    asked = {name: rules.ca(f'rules-publish-{name}', cdp_enabled=True, valid_to=far, **kw).id for name, kw in {
        'online': {'prv': 'k'}, 'offline': {'prv': 'k', 'offline': True}, 'keyless': {}}.items()}
    db.session.commit()
    items = get_json(auth_client.get(URL, query_string={'kind': 'crl_missing'}))['data']['items']
    said = {i['id']: i['can_publish'] for i in items if i['id'] in asked.values()}
    assert said == {asked['online']: True, asked['offline']: False, asked['keyless']: False}
    others = get_json(auth_client.get(URL))['data']['items']
    assert not any('can_publish' in i for i in others if not i['kind'].startswith('crl_'))


# ---- certificates of the ACME proxy -----------------------------------------------------------------

@pytest.fixture
def proxied(rules):
    """cert(name, days) obtained by a client through the ACME proxy, under a public CA."""
    from models.acme_models import AcmeClientOrder
    orders = []

    def _make(name, days, **kw):
        row = rules.cert(name, days, source='acme_client', san_dns=json.dumps([f'{name}.test']), **kw)
        order = AcmeClientOrder(domains=json.dumps([f'{name}.test']), status='valid', is_proxy_order=True,
                                certificate_id=row.id)
        db.session.add(order)
        db.session.flush()
        orders.append(order.id)
        return row
    yield _make
    db.session.rollback()
    AcmeClientOrder.query.filter(AcmeClientOrder.id.in_(orders)).delete(synchronize_session=False)
    db.session.commit()


def _detail(client, cert_id):
    return get_json(client.get(f'/api/v2/certificates/{cert_id}'))['data']


@pytest.mark.parametrize('subject_cn', ['named', None])
def test_a_certificate_of_the_proxy_is_its_clients_to_renew(app, auth_client, proxied, subject_cn):
    with app.app_context():
        old = proxied('rules-proxy', 6)
        old.subject_cn = subject_cn
        db.session.commit()
        # Not renewed a week before its end: the client is late, never « no automation renews it »
        assert _kinds(auth_client, old.id) == ['client_renewal_overdue']
        detail = _detail(auth_client, old.id)
        assert (detail['client_renews'], detail['replaced_by_id']) == (True, None)
        later = proxied('rules-proxy', 20)  # short-lived too: a 28-day certificate replaces a 28-day one
        later.subject_cn, later.subject = subject_cn, 'CN=x,O=Another public CA'
        db.session.commit()
        assert _kinds(auth_client, old.id) == [] and _kinds(auth_client, later.id) == []
        assert _detail(auth_client, old.id)['replaced_by_id'] == later.id
        assert _detail(auth_client, later.id)['replaced_by_id'] is None


@pytest.mark.parametrize('change', [{'san_dns': '["other.test"]'}, {'revoked': True}, {'archived': True}, {'caref': 'local'}, {'source': 'import'}])
def test_another_name_or_a_dead_certificate_replaces_nothing(app, auth_client, rules, proxied, change):
    with app.app_context():
        old, other = proxied('rules-proxy-alone', 6), proxied('rules-proxy-alone', 80)
        for field, value in change.items():
            setattr(other, field, rules.ca('rules-proxy-local', prv='k').refid if value == 'local' else value)
        db.session.commit()
        assert _kinds(auth_client, old.id) == ['client_renewal_overdue']
        assert _detail(auth_client, old.id)['replaced_by_id'] is None


def test_the_last_certificate_of_a_name_always_stays_in_the_queue(app, auth_client, rules):
    """Obtained by UCM's client, no renewal order left: the earlier one is replaced, the last ones are to renew."""
    with app.app_context():
        rows = [rules.cert('rules-public', days, source='acme_client', prv='k', san_dns='["public.test"]') for days in (3, 9, 9)]
        rows[2].valid_to = rows[1].valid_to
        db.session.commit()
        assert [_kinds(auth_client, r.id) for r in rows] == [[], ['manual_renewal_due'], ['manual_renewal_due']]


def test_an_imported_certificate_is_never_replaced_by_its_names_alone(app, auth_client, rules):
    """The same name at two places (a public and a private CA): each one is to renew."""
    with app.app_context():
        rows = [rules.cert('rules-imported', days, source='import', san_dns='["www.test"]') for days in (3, 200)]
        rules.cert('rules-imported', 90, source='acme_client', san_dns='["www.test"]')
        db.session.commit()
        assert _kinds(auth_client, rows[0].id) == ['manual_renewal_due'] and replacement_of(rows[0]) is None


def test_a_certificate_of_a_local_ca_keeps_the_rule_of_its_ca(app, auth_client, rules):
    with app.app_context():
        ca = rules.ca('rules-local', prv='k')
        old = rules.cert('rules-local-pair', 5, source='acme_client', caref=ca.refid)
        rules.cert('rules-local-pair', 20, source='import', caref=ca.refid)
        rules.cert('rules-local-pair', 80, source='acme_client')
        db.session.commit()
        assert _kinds(auth_client, old.id) == ['manual_renewal_due']
        assert client_renews(old) is False and replacement_of(old) is None

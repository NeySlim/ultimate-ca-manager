"""Validation types, profiles and quotas of an EAB credential (#491, #477 points 2 and 3).

A type or a profile the credential does not allow refuses newOrder with ``unauthorized`` (RFC 8555
§6.7); a quota reached refuses newOrder and finalize with ``rateLimited`` and a Retry-After (§6.6).
NULL restricts nothing, and an account bound to no credential is never limited.
"""
import json
import os
import threading
import uuid
from datetime import datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from models import CA, Certificate, SystemConfig, db
from models.acme_models import AcmeEabCredential, AcmeEabIssuance, AcmeLocalDomain, AcmeOrder
from models.certificate_template import CertificateTemplate
from services.acme import eab_limits
from services.acme import profiles as acme_profiles
from services.acme.acme_service import AcmeService
from tests.test_acme_finalize_outcome import _finalize, _read
from tests.test_acme_server_rfc_conformance import BASE, _csr_pem, _new_account, _ready_order, _signed

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

API = '/api/v2/acme/eab-credentials'
UNAUTHORIZED = 'urn:ietf:params:acme:error:unauthorized'
RATE_LIMITED = 'urn:ietf:params:acme:error:rateLimited'
T0 = datetime(2026, 12, 10, 12, 0, 0)
POLICY = {'dv': '2.23.140.1.2.1', 'ov': '2.23.140.1.2.2'}


# --- fixtures -------------------------------------------------------------------------------------

def _template(name, oid):
    ext = {'key_usage': ['digitalSignature'], 'extended_key_usage': ['serverAuth']}
    if oid:
        ext['certificate_policies'] = [oid]
    tpl = CertificateTemplate(name=name, template_type='custom', key_type='RSA-2048', validity_days=30,
                              digest='sha256', extensions_template=json.dumps(ext))
    db.session.add(tpl)
    db.session.commit()
    return tpl.id


@pytest.fixture
def profiles(app):
    """ACME profiles 'dv' and 'ov' bound to templates of that type, 'plain' to none."""
    suffix = uuid.uuid4().hex[:6]
    with app.app_context():
        ids = {kind: _template(f'eab-{kind}-{suffix}', oid) for kind, oid in POLICY.items()}
        row = SystemConfig.query.filter_by(key=acme_profiles.CONFIG_KEY).first()
        if row is None:
            row = SystemConfig(key=acme_profiles.CONFIG_KEY, value='')
            db.session.add(row)
        row.value = json.dumps({
            'dv': {'validity_days': 30, 'template_id': ids['dv']},
            'ov': {'validity_days': 30, 'template_id': ids['ov']},
            'plain': {'validity_days': 30},
        })
        db.session.commit()
    yield ids
    with app.app_context():
        SystemConfig.query.filter_by(key=acme_profiles.CONFIG_KEY).delete()
        db.session.execute(db.text('UPDATE certificates SET template_id = NULL WHERE template_id IN (:a, :b)'),
                           {'a': ids['dv'], 'b': ids['ov']})
        CertificateTemplate.query.filter(CertificateTemplate.id.in_(ids.values())).delete(
            synchronize_session=False)
        db.session.commit()


@pytest.fixture
def served(app, create_ca, monkeypatch):
    """(account, domain): a domain issued by its own CA, CAA off."""
    import utils.caa_checker as caa
    monkeypatch.setattr(caa, 'check_caa_for_domains', lambda *a, **k: (True, 'test'))
    ca = create_ca(cn=f'EAB quota CA {uuid.uuid4().hex[:6]}')
    domain = f'q-{uuid.uuid4().hex[:8]}.example'
    with app.app_context():
        db.session.add(AcmeLocalDomain(domain=domain, issuing_ca_id=ca['id']))
        db.session.commit()
    return _new_account(app), domain


@pytest.fixture
def bind(app):
    """bind(account, **limits): an EAB credential used by *account*, with those limits."""
    kids = []

    def _bind(account, status='used', **limits):
        with app.app_context():
            cred = AcmeEabCredential(kid=f'eabq-{uuid.uuid4().hex}', hmac_key_b64='c2VjcmV0', status=status,
                                     used_by_account_id=account['account_id'], used_at=T0)
            for field, value in limits.items():
                setattr(cred, field, value)
            db.session.add(cred)
            db.session.commit()
            kids.append(cred.kid)
            return cred.id, cred.kid

    yield _bind
    with app.app_context():
        AcmeEabIssuance.query.filter(AcmeEabIssuance.eab_kid.in_(kids)).delete(synchronize_session=False)
        AcmeEabCredential.query.filter(AcmeEabCredential.kid.in_(kids)).delete(synchronize_session=False)
        db.session.commit()


@pytest.fixture
def clock(monkeypatch):
    """clock.at(datetime): the time the quotas read."""
    class Clock:
        now = T0

        def at(self, when):
            self.now = when

    c = Clock()
    monkeypatch.setattr(eab_limits, '_now', lambda: c.now)
    return c


def _new_order(client, account, domain, profile=None):
    payload = {'identifiers': [{'type': 'dns', 'value': domain}]}
    if profile is not None:
        payload['profile'] = profile
    return _signed(client, account, '/acme/new-order', payload)


def _ready(app, account, domain, profile):
    return _ready_order(app, account, [{'type': 'dns', 'value': domain}], profile=profile)


def _issued(client, account, order_id, response):
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['status'] == 'valid'


def _rate_limited(response, retry_after):
    assert response.status_code == 429, response.get_json()
    assert response.get_json()['type'] == RATE_LIMITED
    assert response.headers['Retry-After'] == str(retry_after)


def _ledger(app, kid):
    with app.app_context():
        return AcmeEabIssuance.query.filter_by(eab_kid=kid).count()


# --- validation types and profiles at newOrder ----------------------------------------------------

def test_an_eab_limited_to_dv_refuses_ov_and_accepts_dv(app, client, profiles, served, bind):
    account, domain = served
    bind(account, allowed_validation_types=['dv'])
    r = _new_order(client, account, domain, 'ov')
    assert r.status_code == 403, r.get_json()
    assert r.get_json()['type'] == UNAUTHORIZED
    assert 'OV' in r.get_json()['detail']
    plain = _new_order(client, account, domain, 'plain')
    assert plain.status_code == 403 and plain.get_json()['type'] == UNAUTHORIZED
    assert _new_order(client, account, domain, 'dv').status_code == 201


def test_null_types_and_profiles_accept_every_order(app, client, profiles, served, bind):
    account, domain = served
    bind(account)
    for profile in ('dv', 'ov', 'plain'):
        assert _new_order(client, account, domain, profile).status_code == 201, profile


def test_an_eab_limited_to_some_profiles_refuses_the_others(app, client, profiles, served, bind):
    account, domain = served
    bind(account, allowed_profiles=['dv', 'plain'])
    r = _new_order(client, account, domain, 'ov')
    assert r.status_code == 403 and r.get_json()['type'] == UNAUTHORIZED
    assert "'ov'" in r.get_json()['detail']
    assert _new_order(client, account, domain, 'dv').status_code == 201
    assert _new_order(client, account, domain, 'plain').status_code == 201


def test_an_empty_profile_list_refuses_every_order(app, client, profiles, served, bind):
    account, domain = served
    bind(account, allowed_profiles=[])
    assert _new_order(client, account, domain, 'dv').status_code == 403


def test_finalize_refuses_a_type_forbidden_since_the_order(app, client, profiles, served, bind):
    account, domain = served
    order_id = _ready(app, account, domain, 'ov')
    bind(account, allowed_validation_types=['dv'])
    r = _finalize(client, account, order_id, domain)
    assert r.status_code == 403, r.get_json()
    assert r.get_json()['type'] == UNAUTHORIZED
    assert _read(client, account, order_id)['status'] == 'invalid'


def test_the_type_of_a_profile_without_one_is_that_of_a_cabf_ca(app, profiles):
    class Ca:
        cabf_mode, cabf_validation_type = True, 'ov'

    with app.app_context():
        assert eab_limits.order_validation_type('dv') == 'dv'
        assert eab_limits.order_validation_type('ov', Ca()) == 'ov'
        assert eab_limits.order_validation_type('plain') == 'none'
        assert eab_limits.order_validation_type('plain', Ca()) == 'ov'
        Ca.cabf_validation_type = None
        assert eab_limits.order_validation_type('plain', Ca()) == 'dv'


def _ca_policy(app, domain, oid, enabled=True):
    with app.app_context():
        ca = db.session.get(CA, AcmeLocalDomain.query.filter_by(domain=domain).one().issuing_ca_id)
        ca.cps_enabled, ca.cps_uri, ca.cps_oid = enabled, 'https://pki.example/cps', oid
        db.session.commit()


def test_the_reserved_policy_of_the_ca_types_a_profile_without_one(app, client, profiles, served, bind):
    account, domain = served
    _ca_policy(app, domain, POLICY['ov'])
    _, kid = bind(account, allowed_validation_types=['none'])
    r = _new_order(client, account, domain, 'plain')
    assert r.status_code == 403 and r.get_json()['type'] == UNAUTHORIZED, r.get_json()
    assert 'OV' in r.get_json()['detail']
    with app.app_context():
        AcmeEabCredential.query.filter_by(kid=kid).one().allowed_validation_types = ['ov']
        db.session.commit()
    order_id = _ready(app, account, domain, 'plain')
    _issued(client, account, order_id, _finalize(client, account, order_id, domain))
    with app.app_context():
        assert AcmeEabIssuance.query.filter_by(eab_kid=kid).one().validation_type == 'ov'


def test_a_ca_policy_types_nothing_when_its_cps_is_off_or_the_template_or_mode_wins(app, profiles):
    class Ca:
        cabf_mode, cabf_validation_type = False, None
        cps_enabled, cps_uri, cps_oid = True, 'https://pki.example/cps', POLICY['ov']

    with app.app_context():
        assert eab_limits.order_validation_type('plain', Ca()) == 'ov'
        assert eab_limits.order_validation_type('dv', Ca()) == 'dv'
        Ca.cps_enabled = False
        assert eab_limits.order_validation_type('plain', Ca()) == 'none'
        Ca.cps_enabled, Ca.cps_uri = True, None
        assert eab_limits.order_validation_type('plain', Ca()) == 'none'
        Ca.cps_uri, Ca.cps_oid = 'https://pki.example/cps', '1.3.6.1.4.1.99999.1'
        assert eab_limits.order_validation_type('plain', Ca()) == 'none'
        Ca.cps_oid, Ca.cabf_mode = POLICY['ov'], True
        assert eab_limits.order_validation_type('plain', Ca()) == 'dv'


# --- quotas -----------------------------------------------------------------------------------------

def test_two_per_ten_minutes_refuses_the_third_until_the_window_moves(app, client, profiles, served, bind,
                                                                      clock):
    account, domain = served
    _, kid = bind(account, quotas=[{'count': 2, 'window_seconds': 600, 'validation_type': None}])
    first, second, third = (_ready(app, account, domain, 'dv') for _ in range(3))
    _issued(client, account, first, _finalize(client, account, first, domain))
    clock.at(T0 + timedelta(seconds=60))
    _issued(client, account, second, _finalize(client, account, second, domain))
    assert _ledger(app, kid) == 2

    clock.at(T0 + timedelta(seconds=100))
    # The first issuance leaves the window at T0 + 600
    _rate_limited(_new_order(client, account, domain, 'dv'), 500)
    _rate_limited(_finalize(client, account, third, domain), 500)
    assert _read(client, account, third)['status'] == 'ready'
    assert _ledger(app, kid) == 2

    clock.at(T0 + timedelta(seconds=600))
    assert _new_order(client, account, domain, 'dv').status_code == 201
    _issued(client, account, third, _finalize(client, account, third, domain))
    clock.at(T0 + timedelta(seconds=620))
    # Now the second (T0 + 60) is the oldest of two in the window
    _rate_limited(_new_order(client, account, domain, 'ov'), 40)


def test_quotas_per_type_are_independent(app, client, profiles, served, bind, clock):
    account, domain = served
    bind(account, quotas=[{'count': 1, 'window_seconds': 3600, 'validation_type': 'ov'},
                          {'count': 10, 'window_seconds': 3600, 'validation_type': 'dv'}])
    ov1, ov2, dv1 = (_ready(app, account, domain, p) for p in ('ov', 'ov', 'dv'))
    _issued(client, account, ov1, _finalize(client, account, ov1, domain))
    with app.app_context():
        row = db.session.get(Certificate, AcmeOrder.query.filter_by(order_id=ov1).one().certificate_id)
        assert row.validation_type == 'ov'
    _rate_limited(_finalize(client, account, ov2, domain), 3600)
    _rate_limited(_new_order(client, account, domain, 'ov'), 3600)
    _issued(client, account, dv1, _finalize(client, account, dv1, domain))
    assert _new_order(client, account, domain, 'dv').status_code == 201
    # 'plain' issues certificates of no type, which neither rule counts
    assert _new_order(client, account, domain, 'plain').status_code == 201


@pytest.mark.parametrize('how', ['signing fails', 'finalize raises'])
def test_a_failed_signing_is_not_counted(app, client, profiles, served, bind, clock, monkeypatch, how):
    account, domain = served
    _, kid = bind(account, quotas=[{'count': 1, 'window_seconds': 600, 'validation_type': None}])
    order_id = _ready(app, account, domain, 'dv')
    from services.cert_service import CertificateService
    kept = CertificateService.sign_csr, AcmeService._sign_certificate_with_ca
    if how == 'signing fails':
        def sign_csr(*a, **k):
            raise RuntimeError('signing key unavailable')
        monkeypatch.setattr(CertificateService, 'sign_csr', staticmethod(sign_csr))
    else:
        def sign(*a, **k):
            raise RuntimeError('lost')
        monkeypatch.setattr(AcmeService, '_sign_certificate_with_ca', sign)
    r = _finalize(client, account, order_id, domain)
    assert r.status_code == 500, r.get_json()
    assert _ledger(app, kid) == 0
    monkeypatch.setattr(CertificateService, 'sign_csr', staticmethod(kept[0]))
    monkeypatch.setattr(AcmeService, '_sign_certificate_with_ca', kept[1])
    again = _ready(app, account, domain, 'dv')
    _issued(client, account, again, _finalize(client, account, again, domain))
    assert _ledger(app, kid) == 1


def test_retry_after_waits_for_the_issuance_that_keeps_the_rule_full(app, bind, clock):
    """Three issued, the rule lowered to two since: the second oldest must leave the window."""
    cred_id, kid = bind({'account_id': 'nobody'}, quotas=[{'count': 2, 'window_seconds': 600,
                                                             'validation_type': None}])
    with app.app_context():
        for seconds in (500, 300, 100):
            db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type='dv',
                                           issued_at=T0 - timedelta(seconds=seconds)))
        db.session.commit()
        refusal = eab_limits.quota_refusal(db.session.get(AcmeEabCredential, cred_id), 'dv', T0)
    assert refusal.retry_after == 300
    assert '2 certificates every 10 minutes' in refusal.detail


def test_a_rule_of_one_is_worded_in_the_singular(app, bind, clock):
    cred_id, kid = bind({'account_id': 'nobody'}, quotas=[{'count': 1, 'window_seconds': 600, 'validation_type': None},
                                                          {'count': 1, 'window_seconds': 3600, 'validation_type': 'dv'}])
    with app.app_context():
        db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type='dv', issued_at=T0 - timedelta(seconds=100)))
        db.session.commit()
        refusal = eab_limits.quota_refusal(db.session.get(AcmeEabCredential, cred_id), 'dv', T0)
    assert refusal.detail.endswith('reached: 1 certificate every 10 minutes; 1 DV certificate every 1 hour')


def test_a_rule_without_validation_type_reads_as_a_noun_phrase(app, bind, clock):
    cred_id, kid = bind({'account_id': 'nobody'}, quotas=[{'count': 2, 'window_seconds': 600, 'validation_type': 'none'}])
    with app.app_context():
        for s in (100, 50):
            db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type='none', issued_at=T0 - timedelta(seconds=s)))
        db.session.commit()
        refusal = eab_limits.quota_refusal(db.session.get(AcmeEabCredential, cred_id), 'none', T0)
    assert refusal.detail.endswith('reached: 2 certificates without validation type every 10 minutes')


def test_an_unreadable_quota_refuses_issuance(app, client, profiles, served, bind):
    account, domain = served
    cred_id, _ = bind(account)
    with app.app_context():
        db.session.get(AcmeEabCredential, cred_id)._quotas = 'not json'
        db.session.commit()
    r = _new_order(client, account, domain, 'dv')
    assert r.status_code == 429 and r.get_json()['type'] == RATE_LIMITED


# --- quotas and approval ----------------------------------------------------------------------------

def _ca_of(app, domain):
    with app.app_context():
        return AcmeLocalDomain.query.filter_by(domain=domain).one().issuing_ca_id


def test_a_quota_reached_refuses_the_finalize_before_any_approval_request(app, client, profiles, served,
                                                                          bind, clock):
    from tests.protocol_approval_support import approval_policy, requests_of
    account, domain = served
    _, kid = bind(account, quotas=[{'count': 1, 'window_seconds': 600, 'validation_type': None}])
    with app.app_context():
        db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type='dv', issued_at=T0 - timedelta(seconds=100)))
        db.session.commit()
    order_id = _ready(app, account, domain, 'dv')
    with approval_policy(app, _ca_of(app, domain), f'eab-quota-held-{uuid.uuid4().hex[:6]}') as pid:
        _rate_limited(_finalize(client, account, order_id, domain), 500)
        assert _read(client, account, order_id)['status'] == 'ready'
        assert requests_of(app, pid) == []
    assert _ledger(app, kid) == 1


def test_a_quota_filled_while_the_request_waits_closes_it_at_approval(app, client, auth_client, profiles,
                                                                      served, bind, clock):
    from tests.protocol_approval_support import approval_policy, requests_of
    account, domain = served
    _, kid = bind(account, quotas=[{'count': 1, 'window_seconds': 600, 'validation_type': None}])
    order_id = _ready(app, account, domain, 'dv')
    with approval_policy(app, _ca_of(app, domain), f'eab-quota-wait-{uuid.uuid4().hex[:6]}') as pid:
        r = _finalize(client, account, order_id, domain)
        assert r.status_code == 200 and r.get_json()['status'] == 'processing', r.get_json()
        (approval_id, status, *_), = requests_of(app, pid, 'acme_order')
        assert status == 'pending'
        # Another order of the same EAB fills the quota while the request waits
        with app.app_context():
            db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type='dv', issued_at=T0))
            db.session.commit()
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['message'] == 'Request closed'
        assert requests_of(app, pid, 'acme_order')[0][1] == 'rejected'
        order = _read(client, account, order_id)
        assert order['status'] == 'invalid'
        assert order['error']['type'] == RATE_LIMITED
    assert _ledger(app, kid) == 1


# --- what does not change ---------------------------------------------------------------------------

def test_an_account_without_eab_is_unchanged(app, client, profiles, served):
    account, domain = served
    for profile in ('dv', 'ov', 'plain'):
        assert _new_order(client, account, domain, profile).status_code == 201
    order_id = _ready(app, account, domain, 'ov')
    _issued(client, account, order_id, _finalize(client, account, order_id, domain))
    with app.app_context():
        assert AcmeEabIssuance.query.filter_by(order_id=order_id).count() == 0


def test_a_revoked_eab_keeps_its_limits_as_it_keeps_its_domains(app, client, profiles, served, bind):
    account, domain = served
    bind(account, status='revoked', allowed_validation_types=['dv'])
    assert _new_order(client, account, domain, 'ov').status_code == 403
    assert _new_order(client, account, domain, 'dv').status_code == 201


def test_a_revoked_eab_without_limits_orders_as_before(app, client, profiles, served, bind):
    account, domain = served
    bind(account, status='revoked')
    assert _new_order(client, account, domain, 'ov').status_code == 201


# --- concurrency ------------------------------------------------------------------------------------

def test_concurrent_finalizes_never_exceed_the_quota(app, profiles, served, bind, monkeypatch):
    """Five finalizes at once on a quota of two, each in its own session: two certificates."""
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('row locks across connections: the PostgreSQL application suite')
    account, domain = served
    _, kid = bind(account, quotas=[{'count': 2, 'window_seconds': 600, 'validation_type': None}])
    orders = [_ready(app, account, domain, 'dv') for _ in range(5)]
    for order_id in orders:
        with app.app_context():
            order = AcmeOrder.query.filter_by(order_id=order_id).one()
            AcmeService(base_url=BASE).begin_order_processing(order)
    # Every finalize reads the ledger before any writes it, unless the row lock orders them
    counted = eab_limits._issued
    barrier = threading.Barrier(len(orders))

    def slow_issued(*a, **k):
        rows = counted(*a, **k)
        threading.Event().wait(0.3)
        return rows

    monkeypatch.setattr(eab_limits, '_issued', slow_issued)
    results, errors = [], []

    def run(order_id):
        try:
            with app.app_context():
                service = AcmeService(base_url=BASE)
                key = rsa.generate_private_key(65537, 2048)
                csr = _csr_pem(key, cn=domain, dns=[domain])
                service._finalizing_order_id = order_id  # as the finalize route marks it
                barrier.wait(timeout=30)
                ok, error = service.finalize_order(order_id, csr)
                results.append((ok, service._last_finalize_error_type, None if ok else error[:20]))
                db.session.remove()
        except Exception as e:  # noqa: BLE001 - reported below
            errors.append(e)

    threads = [threading.Thread(target=run, args=(o,)) for o in orders]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not errors, errors
    assert sorted(r[:2] for r in results) == [(False, 'rateLimited')] * 3 + [(True, None)] * 2, results
    assert _ledger(app, kid) == 2


# --- the API --------------------------------------------------------------------------------------

@pytest.fixture
def api_creds(app):
    made = []
    yield made
    with app.app_context():
        AcmeEabCredential.query.filter(AcmeEabCredential.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def _create(auth_client, made, body):
    r = auth_client.post(API, data=json.dumps(body), content_type='application/json')
    if r.status_code == 201:
        made.append(r.get_json()['data']['id'])
    return r


@pytest.mark.parametrize('body', [
    {'allowed_validation_types': ['dv', 'qv']},
    {'allowed_validation_types': 'dv'},
    {'allowed_validation_types': [1]},
    {'allowed_profiles': 'web'},
    {'allowed_profiles': [None]},
    {'quotas': {'count': 1}},
    {'quotas': [{'count': 0, 'window_seconds': 60}]},
    {'quotas': [{'count': -1, 'window_seconds': 60}]},
    {'quotas': [{'count': 1.5, 'window_seconds': 60}]},
    {'quotas': [{'count': True, 'window_seconds': 60}]},
    {'quotas': [{'count': 1, 'window_seconds': 0}]},
    {'quotas': [{'count': 1, 'window_seconds': 3650 * 86400 + 1}]},
    {'quotas': [{'count': 1}]},
    {'quotas': [{'count': 1, 'window_seconds': 60, 'validation_type': 'xv'}]},
    {'quotas': ['10 per hour']},
])
def test_invalid_limits_are_refused_on_create_and_on_edit(app, auth_client, api_creds, body):
    assert _create(auth_client, api_creds, body).status_code == 400
    r = _create(auth_client, api_creds, {'label': 'eab-api'})
    assert r.status_code == 201
    cred_id = r.get_json()['data']['id']
    p = auth_client.patch(f'{API}/{cred_id}', data=json.dumps(body), content_type='application/json')
    assert p.status_code == 400, p.get_json()
    after = auth_client.get(f'{API}/{cred_id}').get_json()['data']
    assert (after['allowed_validation_types'], after['allowed_profiles'], after['quotas']) == (None, None, None)


def test_limits_round_trip_and_null_lifts_them(app, auth_client, api_creds):
    r = _create(auth_client, api_creds, {
        'allowed_validation_types': ['DV', 'none', 'dv'], 'allowed_profiles': [' web ', 'web'],
        'quotas': [{'count': 10, 'window_seconds': 1}, {'count': 5, 'window_seconds': 3650 * 86400,
                                                          'validation_type': 'OV'}]})
    assert r.status_code == 201, r.get_json()
    data = r.get_json()['data']
    assert data['allowed_validation_types'] == ['dv', 'none']
    assert data['allowed_profiles'] == ['web']
    assert data['quotas'] == [{'count': 10, 'window_seconds': 1, 'validation_type': None},
                              {'count': 5, 'window_seconds': 3650 * 86400, 'validation_type': 'ov'}]
    cred_id = data['id']
    p = auth_client.patch(f'{API}/{cred_id}', data=json.dumps(
        {'allowed_validation_types': None, 'allowed_profiles': [], 'quotas': None}), content_type='application/json')
    assert p.status_code == 200, p.get_json()
    data = p.get_json()['data']
    assert (data['allowed_validation_types'], data['allowed_profiles'], data['quotas']) == (None, [], None)


def test_the_list_shows_each_quota_with_its_consumption(app, auth_client, api_creds, clock, monkeypatch):
    r = _create(auth_client, api_creds, {'label': f'eab-usage-{uuid.uuid4().hex[:6]}', 'quotas': [
        {'count': 10, 'window_seconds': 600}, {'count': 2, 'window_seconds': 3600, 'validation_type': 'ov'}]})
    cred_id, kid = r.get_json()['data']['id'], r.get_json()['data']['kid']
    with app.app_context():
        for minutes, kind in ((-70, 'ov'), (-30, 'ov'), (-5, 'dv'), (-1, 'dv')):
            db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type=kind,
                                           issued_at=T0 + timedelta(minutes=minutes)))
        db.session.commit()
    try:
        rows = auth_client.get(f'{API}?per_page=200').get_json()['data']
        usage = next(c for c in rows if c['id'] == cred_id)['quota_usage']
        assert [u['used'] for u in usage] == [2, 1]
        assert usage[0]['count'] == 10 and usage[1]['validation_type'] == 'ov'
    finally:
        with app.app_context():
            AcmeEabIssuance.query.filter_by(eab_kid=kid).delete()
            db.session.commit()


def test_deleting_a_credential_drops_its_issuances(app, auth_client, api_creds):
    r = _create(auth_client, api_creds, {'label': 'eab-delete'})
    cred_id, kid = r.get_json()['data']['id'], r.get_json()['data']['kid']
    with app.app_context():
        db.session.add(AcmeEabIssuance(eab_kid=kid, validation_type='dv', issued_at=T0))
        db.session.commit()
    assert auth_client.delete(f'{API}/{cred_id}').status_code == 200  # revoked
    assert auth_client.delete(f'{API}/{cred_id}').status_code == 204  # deleted
    assert _ledger(app, kid) == 0

"""An authorization granted by auto-approval serves only while its domain is auto-approved.

No challenge proved the control: once the domain is no longer auto-approved, it is revoked, and the
orders resting on it become invalid (RFC 8555 §7.1.6). One a challenge proved is reused to its term.
"""
import json
import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from models import Certificate, db
from models.acme_models import AcmeAuthorization, AcmeChallenge, AcmeLocalDomain, AcmeOrder
from services.acme.acme_service import AcmeService
from tests.acme_proof_support import proven_authorization
from tests.conftest import assert_success
from tests.protocol_approval_support import approval_policy, approve, requests_of
from tests.test_acme_server_rfc_conformance import (
    BASE, _b64u, _csr_pem, _issue_cert, _new_account, _signed,
)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

UNAUTHORIZED = 'urn:ietf:params:acme:error:unauthorized'


@pytest.fixture
def ca(create_ca):
    return create_ca(cn=f'Withdrawn {uuid.uuid4().hex[:8]}')


@pytest.fixture
def account(app):
    return _new_account(app)


@pytest.fixture
def domain(app, auth_client, ca):
    """An auto-approved local domain: ``(name, id)``."""
    name = f'w{uuid.uuid4().hex[:10]}.example.test'
    row = assert_success(auth_client.post('/api/v2/acme/local-domains', json={
        'domain': name, 'issuing_ca_id': ca['id'], 'auto_approve': True}), status=201)
    yield name, row['id']
    with app.app_context():
        AcmeLocalDomain.query.filter(AcmeLocalDomain.domain.like(f'%{name}')).delete(synchronize_session=False)
        db.session.commit()


def _untick(auth_client, domain, ca):
    assert_success(auth_client.put(f'/api/v2/acme/local-domains/{domain[1]}', json={'auto_approve': False}))


def _remove(auth_client, domain, ca):
    assert auth_client.delete(f'/api/v2/acme/local-domains/{domain[1]}').status_code in (200, 204)


def _narrower(auth_client, domain, ca):
    """A more specific entry decides for the name, without auto-approval."""
    assert_success(auth_client.post('/api/v2/acme/local-domains', json={
        'domain': f'www.{domain[0]}', 'issuing_ca_id': ca['id'], 'auto_approve': False}), status=201)


WITHDRAWALS = pytest.mark.parametrize('withdraw', [_untick, _remove, _narrower])


def _new_order(client, account, *names):
    r = _signed(client, account, '/acme/new-order', {'identifiers': [{'type': 'dns', 'value': n} for n in names]})
    assert r.status_code == 201, r.get_json()
    return r


def _path(url):
    return url.removeprefix(BASE)


def _read(client, account, url):
    return _signed(client, account, _path(url), None).get_json()


def _finalize(client, account, order, *names):
    key = rsa.generate_private_key(65537, 2048)
    csr = x509.load_pem_x509_csr(_csr_pem(key, dns=names).encode())
    return _signed(client, account, _path(order.get_json()['finalize']),
                   {'csr': _b64u(csr.public_bytes(serialization.Encoding.DER))})


def _prove(app, account, name):
    """An authorization whose http-01 challenge was offered, then validated."""
    with app.app_context():
        proven_authorization(account['account_id'], {'type': 'dns', 'value': name},
                             validated=utc_now() - timedelta(hours=1))
        db.session.commit()


def _born_valid(app, account, name):
    """An auto-approval as recorded up to 3.0: challenges listed valid from their creation."""
    with app.app_context():
        authz = AcmeAuthorization(
            account_id=account['account_id'], status='valid', wildcard=False,
            identifier=json.dumps({'type': 'dns', 'value': name}), expires=utc_now() + timedelta(days=6))
        db.session.add(authz)
        db.session.flush()
        for kind in ('dns-01', 'http-01', 'tls-alpn-01'):
            db.session.add(AcmeChallenge(authorization_id=authz.authorization_id, type=kind, status='valid',
                                         url=f'{BASE}/acme/challenge/{uuid.uuid4().hex}', validated=utc_now()))
        db.session.commit()


@WITHDRAWALS
def test_a_new_order_must_prove_the_control(app, client, auth_client, account, ca, domain, withdraw):
    www = f'www.{domain[0]}'
    assert _new_order(client, account, www).get_json()['status'] == 'ready'
    withdraw(auth_client, domain, ca)
    order = _new_order(client, account, www).get_json()
    assert order['status'] == 'pending'
    authz = _read(client, account, order['authorizations'][0])
    assert authz['status'] == 'pending' and {c['status'] for c in authz['challenges']} == {'pending'}


@WITHDRAWALS
def test_a_pre_authorization_is_not_returned_again(app, client, auth_client, account, ca, domain, withdraw):
    ask = {'identifier': {'type': 'dns', 'value': f'www.{domain[0]}'}}
    first = _signed(client, account, '/acme/new-authz', ask)
    assert first.get_json()['status'] == 'valid'
    withdraw(auth_client, domain, ca)
    again = _signed(client, account, '/acme/new-authz', ask)
    assert again.get_json()['status'] == 'pending' and again.headers['Location'] != first.headers['Location']


@WITHDRAWALS
def test_an_open_order_issues_nothing(app, client, auth_client, account, ca, domain, withdraw):
    www = f'www.{domain[0]}'
    order = _new_order(client, account, www)
    withdraw(auth_client, domain, ca)
    refused = _finalize(client, account, order, www)
    assert refused.status_code == 403, refused.get_json()
    assert refused.get_json()['type'] == 'urn:ietf:params:acme:error:orderNotReady'
    read = _read(client, account, order.headers['Location'])
    assert read['status'] == 'invalid' and read['error']['type'] == UNAUTHORIZED
    assert www in read['error']['detail'] and 'certificate' not in read
    assert _read(client, account, read['authorizations'][0])['status'] == 'revoked'


def test_reading_the_authorization_revokes_it_and_its_order(app, client, auth_client, account, ca, domain):
    order = _new_order(client, account, domain[0])
    _untick(auth_client, domain, ca)
    assert _read(client, account, order.get_json()['authorizations'][0])['status'] == 'revoked'
    with app.app_context():
        assert AcmeOrder.query.filter_by(order_id=order.headers['Location'].split('/')[-1]).one().status == 'invalid'


def test_an_order_half_proven_does_not_rest_on_the_other_half(app, client, auth_client, account, ca, domain):
    proven = f'proven-{uuid.uuid4().hex[:8]}.example.test'
    _prove(app, account, proven)
    order = _new_order(client, account, proven, domain[0])
    assert order.get_json()['status'] == 'ready'
    _untick(auth_client, domain, ca)
    assert _finalize(client, account, order, proven, domain[0]).status_code == 403
    # The proof itself is untouched
    assert _new_order(client, account, proven).get_json()['status'] == 'ready'


def test_a_proven_authorization_outlives_the_auto_approval(app, client, auth_client, account, ca, domain):
    """Both exist: the order takes the proven one, so withdrawing the auto-approval costs it nothing."""
    assert _new_order(client, account, domain[0]).get_json()['status'] == 'ready'
    _prove(app, account, domain[0])
    order = _new_order(client, account, domain[0])
    authz = _read(client, account, order.get_json()['authorizations'][0])
    assert [c['type'] for c in authz['challenges']] == ['http-01']
    _untick(auth_client, domain, ca)
    assert _new_order(client, account, domain[0]).get_json()['status'] == 'ready'
    issued = _finalize(client, account, order, domain[0])
    assert issued.status_code == 200 and issued.get_json()['status'] == 'valid', issued.get_json()


def test_another_ca_with_auto_approval_still_on_changes_nothing(app, client, auth_client, create_ca, account, ca, domain):
    order = _new_order(client, account, domain[0])
    other = create_ca(cn=f'Withdrawn other {uuid.uuid4().hex[:8]}')
    assert_success(auth_client.put(f'/api/v2/acme/local-domains/{domain[1]}', json={'issuing_ca_id': other['id']}))
    issued = _finalize(client, account, order, domain[0])
    assert issued.get_json()['status'] == 'valid', issued.get_json()
    with app.app_context():
        row = AcmeOrder.query.filter_by(order_id=order.headers['Location'].split('/')[-1]).one()
        assert db.session.get(Certificate, row.certificate_id).caref == other['refid']


def test_a_challenge_born_valid_proves_nothing(app, client, auth_client, account, ca, domain):
    _born_valid(app, account, domain[0])
    assert _new_order(client, account, domain[0]).get_json()['status'] == 'ready'
    _untick(auth_client, domain, ca)
    assert _new_order(client, account, domain[0]).get_json()['status'] == 'pending'


def test_an_order_held_for_approval_is_refused_when_approved(app, client, auth_client, account, ca, domain):
    with approval_policy(app, ca['id'], f'withdrawn {domain[0]}') as policy_id:
        order = _new_order(client, account, domain[0])
        assert _finalize(client, account, order, domain[0]).get_json()['status'] == 'processing'
        (approval_id, _status, _data, _cert), = requests_of(app, policy_id)
        _untick(auth_client, domain, ca)
        answer = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert 'certificate_issued' in answer.get_json()['data'], answer.get_json()
        assert not answer.get_json()['data']['certificate_issued']
        read = _read(client, account, order.headers['Location'])
        assert read['status'] == 'invalid' and read['error']['type'] == UNAUTHORIZED
        (_id, status, _data, cert_id), = requests_of(app, policy_id)
        assert status != 'approved' and cert_id is None


def test_an_order_held_on_a_proven_name_is_still_approved(app, client, auth_client, account, ca, domain):
    """Copied from the proof when the order was opened, as every reuse is."""
    _prove(app, account, domain[0])
    with approval_policy(app, ca['id'], f'proven {domain[0]}') as policy_id:
        order = _new_order(client, account, domain[0])
        assert _finalize(client, account, order, domain[0]).get_json()['status'] == 'processing'
        (approval_id, _status, _data, _cert), = requests_of(app, policy_id)
        _untick(auth_client, domain, ca)
        approve(auth_client, approval_id)
        assert _read(client, account, order.headers['Location'])['status'] == 'valid'


def test_an_unreadable_domain_table_revokes_nothing(app, account, domain, monkeypatch):
    from services.acme import domain_match
    with app.app_context():
        service = AcmeService(base_url=BASE)
        order = service.create_order(account['account_id'], [{'type': 'dns', 'value': domain[0]}])

        def locked(*_args):
            raise RuntimeError('database is locked')
        monkeypatch.setattr(domain_match, 'find', locked)
        with pytest.raises(RuntimeError):
            service.expire_order_if_needed(order)
        monkeypatch.undo()
        db.session.rollback()
        assert order.status == 'ready' and [a.status for a in order.authorizations] == ['valid']


class TestRevocationOfACertificate:
    """RFC 8555 §7.6: an account holding a proven authorization for each name may revoke."""

    def test_an_auto_approval_gives_no_right_once_withdrawn(self, app, client, auth_client, account, ca, domain):
        cert_id, der = _issue_cert(app, ca['refid'], dns=[domain[0]])
        assert _new_order(client, account, domain[0]).get_json()['status'] == 'ready'
        _untick(auth_client, domain, ca)
        r = _signed(client, account, '/acme/revoke-cert', {'certificate': _b64u(der), 'reason': 4})
        assert r.status_code == 403, r.get_json()
        with app.app_context():
            assert not db.session.get(Certificate, cert_id).revoked

    def test_a_proof_gives_it_on_an_auto_approved_domain_too(self, app, client, account, ca, domain):
        cert_id, der = _issue_cert(app, ca['refid'], dns=[domain[0]])
        _prove(app, account, domain[0])
        r = _signed(client, account, '/acme/revoke-cert', {'certificate': _b64u(der), 'reason': 4})
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert db.session.get(Certificate, cert_id).revoked

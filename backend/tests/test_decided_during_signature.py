"""What another connection commits while a certificate is being signed is applied to it: the issuer
taken offline or revoked, the renewed certificate revoked, the CSR deleted.

SQLite (WAL, one connection per thread) and PostgreSQL (UCM_TEST_APP_PG_URL) alike.
"""
import base64
from datetime import timedelta

import pytest
from sqlalchemy import delete, insert, text, update

from models import CA, Certificate, RevokedSerial, db
from services.ca.ca_signing import AlreadySuperseded, IssuerWithdrawn
from services.ca_service import CAService
from services.trust_store import TrustStoreService
from tests.test_approval_on_sign_and_renew import _operator, _policy
from tests.test_revocation_record_rule import _on_postgresql
from tests.test_unique_subject import (
    _csr, _csr_row, _database_on_two_connections, _issue, _key, _sign, _state)
from utils.datetime_utils import utc_now
from utils.serial_format import canonical_serial

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture
def two_connections(app, tmp_path):
    """Entered by the test once its rows are made: SQLite copies the database there."""
    return lambda: _database_on_two_connections(app, tmp_path / 'decided.db')


def _elsewhere(*statements):
    """Commit *statements* on another connection; a held database refuses at once (SQLite)."""
    with db.engine.connect() as other:
        if other.dialect.name == 'sqlite':
            other.execute(text('PRAGMA busy_timeout = 300'))
            other.commit()
        for statement in statements:
            other.execute(statement)
        other.commit()


def _during(monkeypatch, owner, name, act, static=True):
    """*act* runs once, after the first call of ``owner.name`` and before it returns."""
    real, calls = getattr(owner, name), []

    def wrapped(*args, **kwargs):
        result = real(*args, **kwargs)
        if not calls:
            calls.append(True)
            act()
        return result
    monkeypatch.setattr(owner, name, staticmethod(wrapped) if static else wrapped)
    return calls


def _set_ca(ca_id, **values):
    return lambda: _elsewhere(update(CA).where(CA.id == ca_id).values(**values))


def _chain(create_ca, name):
    """(root, intermediate it signed)."""
    root = create_ca(cn=f'{name} root')
    return root, create_ca(cn=f'{name} sub', type='intermediate', parentCAId=root['id'])


WITHDRAWN = {'offline': ('sub', {'offline': True}, 'is offline'),
             'revoked': ('sub', {'revoked': True}, 'is revoked'),
             'parent-revoked': ('root', {'revoked': True}, 'is revoked'),
             'recorded': ('sub', None, 'is revoked')}  # its issuer's record alone, the row unflagged


def _record_revoked(issuer, ca):
    def act():
        serial = db.session.query(CA.serial_number).filter(CA.id == ca['id']).scalar()
        _elsewhere(insert(RevokedSerial).values(caref=issuer['refid'], serial_number=canonical_serial(serial),
                                                revoked_at=utc_now(), valid_to=utc_now() + timedelta(days=9),
                                                revoke_reason='keyCompromise'))
    return act


def _withdrawal(create_ca, how):
    """(issuing CA, what the other connection does to it, the refusal's words)."""
    root, sub = _chain(create_ca, f'Withdrawn {how}')
    who, values, words = WITHDRAWN[how]
    if values is None:
        return sub, _record_revoked(root, sub), words
    return sub, _set_ca({'sub': sub, 'root': root}[who]['id'], **values), words


@pytest.mark.parametrize('how', sorted(WITHDRAWN))
@pytest.mark.parametrize('generated', [False, True], ids=['uploaded', 'ucm-key'])
def test_a_csr_is_not_signed_by_a_ca_withdrawn_meanwhile(
        app, auth_client, create_ca, monkeypatch, two_connections, how, generated):
    """A CSR whose key UCM generated too: its key is recorded already, so its signature holds no lock."""
    ca, act, words = _withdrawal(create_ca, how)
    if generated:
        made = auth_client.post('/api/v2/csrs', json={'cn': 'withdrawn.test', 'key_type': 'EC P-256'})
        csr_id = made.get_json()['data']['id']
    else:
        csr_id = _csr_row(app, _csr('withdrawn.test', _key()))
    with two_connections():
        before = _state(app, ca)
        calls = _during(monkeypatch, TrustStoreService, 'sign_csr', act)
        refused = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca['id'], 'validity_days': 30})
        assert calls
        assert refused.status_code == 409, refused.get_json()
        assert words in refused.get_json()['detail']
        assert _state(app, ca) == before
        with app.app_context():
            assert not db.session.get(Certificate, csr_id).crt


def test_bulk_signing_names_the_ca_withdrawn_meanwhile(app, auth_client, create_ca, monkeypatch, two_connections):
    ca, act, words = _withdrawal(create_ca, 'offline')
    csr_id = _csr_row(app, _csr('bulk-withdrawn.test', _key()))
    with two_connections():
        _during(monkeypatch, TrustStoreService, 'sign_csr', act)
        done = auth_client.post('/api/v2/csrs/bulk/sign', json={
            'ids': [csr_id], 'ca_id': ca['id'], 'validity_days': 30}).get_json()['data']
        assert done['success'] == [] and words in done['failed'][0]['error']


def test_the_unique_subject_option_turned_on_meanwhile_applies(
        app, auth_client, create_ca, monkeypatch, two_connections):
    ca = create_ca(cn='Unique meanwhile CA')
    assert _sign(auth_client, app, ca, _csr('twice.test', _key())).status_code == 200
    csr_id = _csr_row(app, _csr('twice.test', _key()))
    with two_connections():
        _during(monkeypatch, TrustStoreService, 'sign_csr', _set_ca(ca['id'], enforce_unique_subject=True))
        refused = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca['id'], 'validity_days': 30})
        assert refused.status_code == 409, refused.get_json()


def test_a_csr_deleted_meanwhile_is_a_409(app, auth_client, create_ca, monkeypatch, two_connections):
    ca = create_ca(cn='Deleted CSR CA')
    csr_id = _csr_row(app, _csr('deleted.test', _key()))
    with two_connections():
        _during(monkeypatch, TrustStoreService, 'sign_csr',
                lambda: _elsewhere(delete(Certificate).where(Certificate.id == csr_id)))
        refused = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca['id'], 'validity_days': 30})
        assert refused.status_code == 409, refused.get_json()
        assert 'deleted' in refused.get_json()['detail']


@pytest.mark.parametrize('how', sorted(WITHDRAWN))
def test_the_protocols_store_nothing_from_a_ca_withdrawn_meanwhile(
        app, create_ca, monkeypatch, two_connections, how):
    """EST and Windows enrollment (sign_csr_from_crypto)."""
    ca, act, words = _withdrawal(create_ca, how)
    with two_connections():
        before = _state(app, ca)
        _during(monkeypatch, TrustStoreService, 'sign_csr', act)
        with app.app_context(), pytest.raises(IssuerWithdrawn, match=words):
            CAService.sign_csr_from_crypto(db.session.get(CA, ca['id']), _csr('protocol.test', _key()),
                                           validity_days=30, source='est')
        assert _state(app, ca) == before


def test_a_certificate_revoked_meanwhile_is_not_renewed(app, create_ca, monkeypatch, two_connections):
    from cryptography import x509
    ca = create_ca(cn='Renewed revoked CA')
    with two_connections(), app.app_context():
        signer = db.session.get(CA, ca['id'])
        key = _key()
        CAService.sign_csr_from_crypto(signer, _csr('renewed.test', key), validity_days=30, source='est')
        row = Certificate.query.filter_by(caref=signer.refid).one()
        held = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        _during(monkeypatch, TrustStoreService, 'sign_csr', lambda: _elsewhere(
            update(Certificate).where(Certificate.id == row.id).values(revoked=True)))
        with pytest.raises(AlreadySuperseded):
            CAService.sign_csr_from_crypto(signer, _csr('renewed.test', key), validity_days=30,
                                           source='est', renewal_of=held, supersedes=row)
        assert Certificate.query.filter_by(caref=ca['refid']).count() == 1


@pytest.mark.parametrize('what', ['offline', 'revoked-certificate'])
def test_an_in_place_renewal_judges_again_before_it_stores(
        app, auth_client, create_ca, monkeypatch, two_connections, what):
    """The same key, recorded already, so another connection writes during the signature."""
    from services.cert import renewal
    if what == 'revoked-certificate' and _on_postgresql(app):
        pytest.skip('PostgreSQL holds the renewed row locked: the revocation waits for the renewal')
    ca = create_ca(cn=f'In place {what} CA')
    cert_id = _issue(auth_client, ca, 'inplace.test').get_json()['data']['id']
    act = (_set_ca(ca['id'], offline=True) if what == 'offline' else lambda: _elsewhere(
        update(Certificate).where(Certificate.id == cert_id).values(revoked=True)))
    with two_connections(), app.app_context():
        serial = db.session.get(Certificate, cert_id).serial_number
        _during(monkeypatch, renewal, '_apply_ct', act, static=False)
        with pytest.raises(renewal.RenewalError) as refused:
            renewal.renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=False)
        assert refused.value.status == 409
        assert ('offline' if what == 'offline' else 'revoked') in refused.value.message
        row = db.session.get(Certificate, cert_id)
        assert row.serial_number == serial
        assert bool(row.revoked) == (what == 'revoked-certificate')


def test_the_issue_form_stores_nothing_from_a_ca_withdrawn_meanwhile(
        app, auth_client, create_ca, monkeypatch, two_connections):
    if not _on_postgresql(app):
        pytest.skip('SQLite: the new key is recorded before the signature, which holds the database')
    from utils import ct_client
    ca, act, words = _withdrawal(create_ca, 'offline')
    with two_connections():
        before = _state(app, ca)
        calls = _during(monkeypatch, ct_client, 'apply_ct_policy', act, static=False)
        refused = _issue(auth_client, ca, 'form.test')
        assert calls
        assert refused.status_code == 409, refused.get_json()
        assert words in refused.get_json()['detail']
        assert _state(app, ca) == before


def test_a_cross_certificate_is_not_stored_under_a_ca_withdrawn_meanwhile(
        app, auth_client, create_ca, monkeypatch, two_connections):
    from models.ca_cross_certificate import CACrossCertificate
    ca, act, words = _withdrawal(create_ca, 'offline')
    subject = create_ca(cn='Cross signed meanwhile')
    with two_connections():
        calls = _during(monkeypatch, TrustStoreService, 'create_ca_certificate', act)
        refused = auth_client.post(f'/api/v2/cas/{ca["id"]}/cross-sign', json={'subject_ca_id': subject['id']})
        assert calls, refused.get_json()
        assert refused.status_code == 409, refused.get_json()
        assert words in refused.get_json()['detail']
        with app.app_context():
            assert CACrossCertificate.query.filter_by(ca_id=subject['id']).count() == 0


def _queued(app, operator, ca, kind):
    """The approval request an operator's action of *kind* opened."""
    if kind == 'csr':
        csr_id = _csr_row(app, _csr('queued-csr.test', _key()))
        answer = operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca['id'], 'validity_days': 30})
    else:
        answer = _issue(operator, ca, 'queued.test')
    return answer.get_json()['data']['approval_id']


@pytest.mark.parametrize('path', ['tsa', 'mtls', 'approval'])
def test_the_other_new_keys_store_nothing_from_a_ca_withdrawn_meanwhile(
        app, auth_client, create_ca, create_user, monkeypatch, two_connections, path):
    if not _on_postgresql(app):
        pytest.skip('SQLite: the new key is recorded before the signature, which holds the database')
    from services import tsa_signer_cert
    from services.cert_service import CertificateService
    from utils import ct_client
    ca, act, words = _withdrawal(create_ca, 'offline')
    if path == 'approval':
        _policy(app, ca['id'], 'withdrawn-approval')
        approval_id = _queued(app, _operator(app, create_user), ca, 'certificate')
    with two_connections():
        before = _state(app, ca)
        hook = (tsa_signer_cert, '_key_algo_label') if path == 'tsa' else (ct_client, 'apply_ct_policy')
        calls = _during(monkeypatch, *hook, act, static=False)
        if path == 'mtls':
            with app.app_context(), pytest.raises(ValueError, match=words):
                CertificateService.create_certificate(
                    descr='mtls', caref=ca['refid'], dn={'CN': 'mtls.test'}, cert_type='usr_cert',
                    key_type='2048', validity_days=30, username='admin')
        elif path == 'tsa':
            refused = auth_client.post('/api/v2/tsa/signer-certificate', json={'ca_id': ca['id']})
            assert refused.status_code == 409 and words in refused.get_json()['detail'], refused.get_json()
        else:
            answer = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
            assert answer['certificate_issued'] is False and words in answer['issue_error']
            assert answer['status'] == 'pending'
        assert calls
        assert _state(app, ca) == before

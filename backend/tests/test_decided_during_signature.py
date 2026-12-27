"""What another connection commits while a certificate is being signed is applied to it: the issuer
taken offline or revoked, the renewed certificate revoked, the CSR deleted.

SQLite (WAL, one connection per thread) and PostgreSQL (UCM_TEST_APP_PG_URL) alike.
"""
import base64
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from sqlalchemy import delete, event, insert, text, update

from models import CA, Certificate, RevokedSerial, db
from models.crl import CRLMetadata
from services.ca.ca_signing import IssuerWithdrawn, RenewedRevoked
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
             'listed': ('sub', None, 'is on hold'),  # by the CRL uploaded for its issuer
             'recorded': ('sub', None, 'is revoked')}  # its issuer's record alone, the row unflagged


def _record_revoked(issuer, ca):
    def act():
        serial = db.session.query(CA.serial_number).filter(CA.id == ca['id']).scalar()
        _elsewhere(insert(RevokedSerial).values(caref=issuer['refid'], serial_number=canonical_serial(serial),
                                                revoked_at=utc_now(), valid_to=utc_now() + timedelta(days=9),
                                                revoke_reason='keyCompromise'))
    return act


def _listed_on_hold(issuer, ca):
    def act():
        serial = int(db.session.query(CA.serial_number).filter(CA.id == ca['id']).scalar())
        name = x509.load_pem_x509_certificate(base64.b64decode(
            db.session.query(CA.crt).filter(CA.id == issuer['id']).scalar())).subject
        now, later = utc_now(), utc_now() + timedelta(days=9)
        entry = (x509.RevokedCertificateBuilder().serial_number(serial).revocation_date(now)
                 .add_extension(x509.CRLReason(x509.ReasonFlags.certificate_hold), False).build())
        crl = (x509.CertificateRevocationListBuilder().issuer_name(name).last_update(now).next_update(later)
               .add_revoked_certificate(entry).sign(_key(), hashes.SHA256()))
        _elsewhere(insert(CRLMetadata).values(
            ca_id=issuer['id'], crl_number=900, this_update=later, next_update=later, is_delta=False,
            is_external=True, crl_pem=crl.public_bytes(serialization.Encoding.PEM).decode(),
            crl_der=crl.public_bytes(serialization.Encoding.DER)))
    return act


def _withdrawal(create_ca, how):
    """(issuing CA, what the other connection does to it, the refusal's words)."""
    root, sub = _chain(create_ca, f'Withdrawn {how}')
    who, values, words = WITHDRAWN[how]
    if values is None:
        return sub, (_record_revoked if how == 'recorded' else _listed_on_hold)(root, sub), words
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
    ca = create_ca(cn='Renewed revoked CA')
    with two_connections(), app.app_context():
        signer = db.session.get(CA, ca['id'])
        key = _key()
        CAService.sign_csr_from_crypto(signer, _csr('renewed.test', key), validity_days=30, source='est')
        row = Certificate.query.filter_by(caref=signer.refid).one()
        held = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        _during(monkeypatch, TrustStoreService, 'sign_csr', lambda: _elsewhere(
            update(Certificate).where(Certificate.id == row.id).values(revoked=True)))
        with pytest.raises(RenewedRevoked):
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


def test_an_offline_root_stops_no_issuance_below_it(app, auth_client, create_ca, monkeypatch, two_connections):
    """A root kept offline above an online intermediate is how a hierarchy is meant to run (only a
    revocation above refuses): already offline, or taken offline during the signature."""
    root, sub = _chain(create_ca, 'Offline root')
    first, second = (_csr_row(app, _csr(f'below-{n}.test', _key())) for n in (1, 2))
    with two_connections():
        calls = _during(monkeypatch, TrustStoreService, 'sign_csr', _set_ca(root['id'], offline=True))
        for csr_id in (first, second):
            signed = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': sub['id'], 'validity_days': 30})
            assert signed.status_code == 200, signed.get_json()
        assert calls


@pytest.mark.parametrize('in_request', [True, False], ids=['request', 'scheduler'])
def test_the_ca_row_is_held_for_one_query_whatever_the_depth(app, create_ca, in_request):
    """What an issuance runs between the lock of the CA row and its commit: one query judges the whole
    chain. The unique subject option is read before the lock, never under it (the twins' lock order)."""
    root, sub = _chain(create_ca, f'Held {in_request}')
    deep = create_ca(cn=f'Held deep {in_request}', type='intermediate', parentCAId=sub['id'])
    seen = []

    def record(conn, cursor, statement, *args):
        seen.append(statement)

    def committed(conn):
        seen.append('COMMIT')
    with app.app_context():
        engine = db.engine
    event.listen(engine, 'before_cursor_execute', record)
    event.listen(engine, 'commit', committed)
    try:
        for ca in (root, deep):
            seen.clear()
            with app.test_request_context() if in_request else app.app_context():
                CAService.sign_csr_from_crypto(db.session.get(CA, ca['id']), _csr('held.test', _key()),
                                               validity_days=30, source='est')
            at = next(i for i, s in enumerate(seen) if s.startswith('UPDATE certificate_authorities SET serial'))
            under = [s for s in seen[at + 1:seen.index('COMMIT', at)] if not s.startswith('RELEASE')]
            assert len(under) == 1 and 'EXISTS' in under[0], under
            before = [s for s in seen[:at] if s.startswith('SELECT certificate_authorities.enforce_unique_subject')]
            assert len(before) == 1
    finally:
        event.remove(engine, 'before_cursor_execute', record)
        event.remove(engine, 'commit', committed)


# --- The RA of a SCEP profile ---------------------------------------------------------------------

def _ra_profile(client, ca, **fields):
    return client.post('/api/v2/scep/profiles', json={
        'name': f'withdrawn-{ca["id"]}', 'url_slug': f'withdrawn-{ca["id"]}', 'ca_id': ca['id'],
        'auto_approve': True, 'challenge_password': 'withdrawn-challenge', **fields})


def test_a_scep_profile_whose_ca_is_withdrawn_while_its_ra_is_signed_is_not_created(
        app, auth_client, create_ca, monkeypatch, two_connections):
    from models.scep import ScepProfile
    from services.scep import ra_cert
    ca, act, words = _withdrawal(create_ca, 'offline')
    with two_connections():
        before = _state(app, ca)
        _during(monkeypatch, ra_cert, '_issue', act, static=False)
        refused = _ra_profile(auth_client, ca, ra_enabled=True)
        assert refused.status_code == 503 and words in refused.get_json()['detail'], refused.get_json()
        assert _state(app, ca) == before
        with app.app_context():
            assert ScepProfile.query.filter_by(ca_refid=ca['refid']).count() == 0


@pytest.mark.parametrize('what', ['rotation', 'GetCACert'])
def test_the_ra_in_service_stays_when_its_ca_is_withdrawn_during_the_next_one(
        app, auth_client, client, create_ca, monkeypatch, two_connections, what):
    from models.scep_ra_cert import ScepRaCert
    from services.scep import ra_cert
    from utils.datetime_utils import utc_now as now
    ca, act, words = _withdrawal(create_ca, 'parent-revoked')
    profile = _ra_profile(auth_client, ca, ra_enabled=True).get_json()['data']
    with two_connections():
        with app.app_context():
            link = ScepRaCert.query.filter_by(profile_id=profile['id'], role='current').one()
            kept = link.certificate_id
            if what == 'GetCACert':  # due for its automatic replacement, still valid
                db.session.get(Certificate, kept).valid_to = now() + timedelta(days=10)
                db.session.commit()
        calls = _during(monkeypatch, ra_cert, '_issue', act, static=False)
        if what == 'rotation':
            answer = auth_client.post(f'/api/v2/scep/profiles/{profile["id"]}/ra/rotate')
            assert answer.status_code == 503 and words in answer.get_json()['detail'], answer.get_json()
        else:
            answer = client.get(f'/scep/{profile["url_slug"]}/pkiclient.exe?operation=GetCACert')
            assert answer.status_code == 200, answer.data
        assert calls
        with app.app_context():
            link = ScepRaCert.query.filter_by(profile_id=profile['id'], role='current').one()
            assert link.certificate_id == kept and not db.session.get(Certificate, kept).archived


# --- The routes whose new key holds SQLite during the signature: the refusal alone ----------------

@pytest.mark.parametrize('path', ['mtls', 'user-mtls', 'sub-ca'])
def test_a_ca_withdrawn_meanwhile_is_a_409_on(app, auth_client, create_ca, monkeypatch, path):
    from models import User
    from services.ca import ca_creation
    from services.cert.mixins import lifecycle
    ca = create_ca(cn=f'Refusal {path} CA')
    before = _state(app, ca)
    real = ca_creation.next_ca_serial

    def withdrawn(row):
        real(row)  # the count is staged, then refused: the route rolls it back
        raise IssuerWithdrawn('CA is offline: test')
    monkeypatch.setattr(ca_creation if path == 'sub-ca' else lifecycle, 'next_ca_serial', withdrawn)
    if path == 'sub-ca':
        refused = auth_client.post('/api/v2/cas', json={
            'type': 'intermediate', 'commonName': 'Refused sub', 'parentCAId': ca['id'],
            'keyAlgo': 'RSA', 'keySize': 2048, 'validityYears': 2})
    elif path == 'mtls':
        refused = auth_client.post('/api/v2/mtls/certificates', json={
            'password': 'changeme123', 'ca_id': ca['id'], 'name': 'refused'})
    else:
        with app.app_context():
            user_id = User.query.filter_by(username='admin').one().id
        refused = auth_client.post(f'/api/v2/users/{user_id}/mtls/certificates', json={
            'mode': 'generate', 'name': 'refused', 'ca_id': ca['id'], 'password': 'changeme123'})
    assert refused.status_code == 409, refused.get_json()
    assert 'is offline' in refused.get_json()['detail']
    assert _state(app, ca) == before

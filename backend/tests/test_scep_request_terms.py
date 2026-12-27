"""The manual SCEP queue: who approves a request reads what will be issued, and nothing else is signed."""
import base64
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID as E

from models import CA, AuditLog, SCEPRequest, db
from models.certificate_template import CertificateTemplate
from tests.test_certificate_one_name import _tag as tag
from tests.test_approval_terms import _csr_pem, _templates_removed  # noqa: F401
from tests.test_decided_during_signature import _during, two_connections  # noqa: F401 (fixture)
from tests.test_revocation_record_rule import _on_postgresql
from tests.test_scep_profile_on_approval import _ekus, _issued, _profile, _template

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
CHANGED = 'urn:ucm:problem:approval-terms-changed'


@pytest.fixture
def waiting(app, create_ca):
    """``(request id, template id)`` of a device asking for code signing besides the names it needs."""
    ca_id = create_ca(cn=f'SCEP terms {tag()} CA')['id']
    made = []

    def make(templated=False):
        template_id = _template(app, f'scep-terms-{tag()}') if templated else None
        profile_id = _profile(app, ca_id, f'terms{tag()}', template_id) if templated else None
        pem = _csr_pem('device.test', (x509.ExtendedKeyUsage([E.CLIENT_AUTH, E.CODE_SIGNING]), False),
                       (x509.SubjectAlternativeName([x509.DNSName('device.test'), x509.DNSName('other.test')]), False))
        der = x509.load_pem_x509_csr(pem.encode()).public_bytes(serialization.Encoding.DER)
        with app.app_context():
            row = SCEPRequest(transaction_id=f'txn-{tag()}', ca_refid=db.session.get(CA, ca_id).refid, status='pending',
                              csr=base64.b64encode(der).decode(), subject='CN=device.test', profile_id=profile_id)
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id, template_id
    yield make
    with app.app_context():
        SCEPRequest.query.filter(SCEPRequest.id.in_(made)).delete()
        from models.scep import ScepProfile
        ScepProfile.query.filter(ScepProfile.name.like('terms%')).delete()
        db.session.commit()


@pytest.fixture
def renewal_waiting(app, create_ca, monkeypatch):
    """``(request id, the questions asked)`` of a renewal whose certificate carries the SID of an account."""
    from services.ad_connector import lookup
    from tests.test_protocol_renewal_sid import _csr, _issue
    from tests.test_wstep_strong_cert_mapping import _clear_ad_connector, _configure_ad_connector
    ca_id, asked = create_ca(cn=f'SCEP directory {tag()} CA')['id'], []
    old, key = _issue(app, ca_id, f'{tag()}.test'.lower())
    cn = old.subject.rfc4514_string()[3:]
    _configure_ad_connector(app)
    monkeypatch.setattr(lookup, 'lookup_account_by_sid', lookup.kept(lambda _config, sid: asked.append(sid) or 'HOST$'))
    with app.app_context():
        row = SCEPRequest(
            transaction_id=f'txn-{tag()}', ca_refid=db.session.get(CA, ca_id).refid, status='pending', subject=f'CN={cn}',
            csr=base64.b64encode(_csr(key, cn).public_bytes(serialization.Encoding.DER)).decode(),
            renewal_of=base64.b64encode(old.public_bytes(serialization.Encoding.PEM)).decode())
        db.session.add(row)
        db.session.commit()
        request_id = row.id
    yield request_id, asked
    _clear_ad_connector(app)
    with app.app_context():
        SCEPRequest.query.filter_by(id=request_id).delete()
        db.session.commit()


def _read(client, request_id):
    r = client.get(f'/api/v2/scep/requests/{request_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _approve(client, request_id, **body):
    return client.post(f'/api/v2/scep/{request_id}/approve', json=body)


def test_what_a_device_asks_for_is_told_then_issued(app, auth_client, waiting):
    request_id, _ = waiting()
    terms = _read(auth_client, request_id)['terms']
    assert terms['names'] == ['CN:device.test', 'DNS:device.test', 'DNS:other.test']
    assert [(e['name'], e['sensitive']) for e in terms['extended_key_usage']] == [('clientAuth', False), ('codeSigning', True)]
    assert terms['validity_seconds'] == 365 * 86400
    assert _approve(auth_client, request_id, terms_digest=terms['digest']).status_code == 200
    assert _ekus(_issued(app, request_id)) == {E.CLIENT_AUTH, E.CODE_SIGNING}
    decided = _read(auth_client, request_id)
    assert decided['status'] == 'approved' and decided['terms'] is None and decided['terms_error'] is None


def _template_ekus(app, template_id, *ekus):
    with app.app_context():
        db.session.get(CertificateTemplate, template_id).extensions_template = json.dumps({'extended_key_usage': list(ekus)})
        db.session.commit()


def test_a_template_changed_since_the_reading_issues_nothing(app, auth_client, waiting):
    request_id, template_id = waiting(templated=True)
    digest = _read(auth_client, request_id)['terms']['digest']
    _template_ekus(app, template_id, 'codeSigning')
    r = _approve(auth_client, request_id, terms_digest=digest)
    assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
    now = _read(auth_client, request_id)
    assert now['status'] == 'pending' and now['cert_refid'] is None
    assert _approve(auth_client, request_id, terms_digest=now['terms']['digest']).status_code == 200


def test_the_ca_signs_only_what_was_read(app, auth_client, waiting, monkeypatch):
    from api.v2 import scep
    from utils.signature_watch import rehearsing
    request_id, template_id = waiting(templated=True)
    service = scep._issuing_service

    def changed_meanwhile(scep_req):
        if not rehearsing():
            db.session.get(CertificateTemplate, template_id).extensions_template = json.dumps(
                {'extended_key_usage': ['codeSigning']})
        return service(scep_req)
    monkeypatch.setattr(scep, '_issuing_service', changed_meanwhile)
    r = _approve(auth_client, request_id)
    assert r.status_code == 409 and r.get_json()['details']['changes'] == ['extended_key_usage'], r.data
    assert _read(auth_client, request_id)['status'] == 'pending'
    with app.app_context():
        entry = AuditLog.query.filter_by(action='scep_approve', resource_id=str(request_id)).order_by(AuditLog.id.desc()).first()
        assert entry.success is False and 'extended_key_usage' in entry.details


def test_a_request_that_cannot_be_issued_says_why(app, auth_client, waiting):
    request_id, template_id = waiting(templated=True)
    with app.app_context():
        row = db.session.get(SCEPRequest, request_id)
        CA.query.filter_by(refid=row.ca_refid).one().offline = True
        db.session.commit()
    read = _read(auth_client, request_id)
    assert read['terms'] is None and read['terms_error'] == 'The CA is offline: bring it back online first'
    assert _approve(auth_client, request_id).status_code == 409


def test_each_question_to_the_directory_is_asked_once_an_opening(app, auth_client, waiting, renewal_waiting):
    """The account of a renewal is read of the directory by each reading, once; the list never asks."""
    request_id, asked = renewal_waiting
    auth_client.get('/api/v2/scep/requests')
    assert asked == []
    terms = _read(auth_client, request_id)['terms']
    assert len(asked) == 1 and terms['digest']
    assert _approve(auth_client, request_id, terms_digest=terms['digest']).status_code == 200
    assert len(asked) == 2  # the reading before the signature, which has its answer


def test_a_request_intune_validated_is_not_told_refused_by_its_reading(app, monkeypatch):
    from services.scep import scep_service
    from utils.signature_watch import rehearsal
    told = []

    class Client:
        def send_failure_notification(self, *args, **kwargs):
            told.append(args[0])
    with rehearsal():
        scep_service.notify_intune_failure(Client(), 'txn', b'', 'taken')
    assert told == []
    scep_service.notify_intune_failure(Client(), 'txn', b'', 'taken')
    assert told == ['txn']


def test_a_page_that_could_not_read_is_sent_back_to_read(app, auth_client, waiting):
    request_id, _ = waiting()

    def offline(value):
        with app.app_context():
            CA.query.filter_by(refid=db.session.get(SCEPRequest, request_id).ca_refid).one().offline = value
            db.session.commit()
    offline(True)
    assert _read(auth_client, request_id)['terms'] is None
    offline(False)
    r = _approve(auth_client, request_id, terms_digest='')
    assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
    now = _read(auth_client, request_id)
    assert now['status'] == 'pending' and _approve(auth_client, request_id, terms_digest=now['terms']['digest']).status_code == 200


@pytest.mark.parametrize('policy', [False, True])
def test_a_held_request_of_a_page_that_could_not_read_is_not_issued(app, auth_client, waiting, monkeypatch, policy):
    """The digest reaches the approval queue as it was sent, empty included."""
    from api.v2 import policies, scep
    request_id, _ = waiting()
    sent = []
    if policy:
        monkeypatch.setattr(scep, '_held_by_policy', lambda _r: type('Held', (), {'id': 7}))
        monkeypatch.setattr(scep, '_vote_on_held', lambda _held, vote: vote())
    monkeypatch.setattr(policies, 'approve_approval_request',
                        lambda _id, _comment=None, as_read=None: sent.append(as_read) or ({}, 200))
    _approve(auth_client, request_id if policy else 0, terms_digest='')
    if not policy:
        auth_client.post('/api/v2/approvals/7/approve', json={'terms_digest': ''})
    assert sent == ['']


def test_a_key_that_does_not_load_is_told_when_approving(app, auth_client, waiting):
    request_id, _ = waiting()
    with app.app_context():
        CA.query.filter_by(refid=db.session.get(SCEPRequest, request_id).ca_refid).one().prv = base64.b64encode(b'not a key').decode()
        db.session.commit()
    said = 'The signing key of the CA cannot be loaded. Check the server logs.'
    assert _read(auth_client, request_id)['terms_error'] == said
    r = _approve(auth_client, request_id)
    assert r.status_code >= 400 and said in r.get_json()['detail'], r.data


def test_an_approval_that_meets_another_writer_is_to_be_tried_again(app, auth_client, waiting, monkeypatch, two_connections):
    from sqlalchemy import update
    from api.v2 import scep
    if _on_postgresql(app):
        pytest.skip('PostgreSQL holds rows, not the database')
    request_id, _ = waiting()
    held = []

    def writing():
        held.append(db.engine.connect())
        held[0].execute(update(SCEPRequest).values(status=SCEPRequest.status))  # a write left open
    with two_connections():
        _during(monkeypatch, scep, '_terms_read', writing, static=False)
        try:
            r = _approve(auth_client, request_id)
        finally:
            for connection in held:
                connection.rollback()
                connection.close()
        assert held and r.status_code == 503 and r.headers['Retry-After'], r.data
        assert _read(auth_client, request_id)['status'] == 'pending'


def test_a_digest_that_is_no_text_is_refused_and_a_missing_request_is_not_found(auth_client, waiting):
    assert _approve(auth_client, waiting()[0], terms_digest=5).status_code == 400
    assert auth_client.get('/api/v2/scep/requests/999999').status_code == 404

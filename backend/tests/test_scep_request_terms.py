"""The manual SCEP queue: who approves a request reads what will be issued, and nothing else is signed."""
import base64
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID as E

from models import CA, AuditLog, SCEPRequest, db
from models.certificate_template import CertificateTemplate
from tests.approval_names_support import tag
from tests.test_approval_terms import _csr_pem, _templates_removed  # noqa: F401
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
    with app.app_context():
        CA.query.filter_by(refid=db.session.get(SCEPRequest, request_id).ca_refid).one().offline = False
        db.session.commit()
    # The page still open read nothing: it is sent back to read, whatever a script may do without a digest
    r = _approve(auth_client, request_id, terms_digest='')
    assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
    now = _read(auth_client, request_id)
    assert now['status'] == 'pending' and _approve(auth_client, request_id, terms_digest=now['terms']['digest']).status_code == 200


@pytest.mark.parametrize('at_the_commit', [True, False])
def test_an_approval_that_meets_another_writer_is_to_be_tried_again(app, auth_client, waiting, monkeypatch, at_the_commit):
    import sqlite3
    from sqlalchemy.exc import OperationalError
    from services.scep.scep_service import SCEPService
    request_id, _ = waiting()
    locked = sqlite3.OperationalError('database is locked')
    locked.sqlite_errorcode = sqlite3.SQLITE_BUSY

    def busy(*_a, **_k):
        raise OperationalError('COMMIT', {}, locked)

    def issued_then_busy(*_a, **_k):
        monkeypatch.setattr(db.session, 'commit', busy)
        return 'never-kept'
    terms = _read(auth_client, request_id)['terms']
    with monkeypatch.context() as m:
        from api.v2 import scep
        from services import approval_terms
        m.setattr(scep, '_terms_read', lambda _id: approval_terms.Outcome(terms))
        m.setattr(SCEPService, '_auto_approve_request', issued_then_busy if at_the_commit else busy)
        r = _approve(auth_client, request_id)
        monkeypatch.undo()
    assert r.status_code == 503 and r.headers['Retry-After'], r.data
    assert _read(auth_client, request_id)['status'] == 'pending'


def test_a_digest_that_is_no_text_is_refused_and_a_missing_request_is_not_found(auth_client, waiting):
    assert _approve(auth_client, waiting()[0], terms_digest=5).status_code == 400
    assert auth_client.get('/api/v2/scep/requests/999999').status_code == 404

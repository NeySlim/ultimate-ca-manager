"""A database that does not take the certificate is no refusal of the request: Intune hears of no failure, and
no SQL reaches the device, Intune or the audit log. On SQLite and on PostgreSQL."""
import uuid

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from models import AuditLog, Certificate, SCEPRequest, db
from services.scep.scep_service import SCEPService
from tests.test_scep_renewal_challenge import ORIGINAL, _csr, _enroll, _message
from tests.test_scep_rfc8894_operations import _client_identity, _load_ca_material
from tests.test_scep_sent_twice import _status
from tests.test_unique_subject_before_publication import _Intune, _rsa
from utils import ct_client

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _busy(*_args, **_kwargs):
    raise OperationalError('INSERT INTO busy_table', {}, Exception('database is locked'))


@pytest.fixture(params=['the policies', 'the issuance', 'the certificate', 'the request', 'the count'])
def busy(request, monkeypatch):
    """Arms a database that answers "locked" at this step of the next issuance."""
    def arm():
        if request.param == 'the issuance':
            monkeypatch.setattr(ct_client, 'apply_ct_policy', _busy)
        elif request.param in ('the policies', 'the certificate', 'the request'):
            model = Certificate if request.param == 'the certificate' else SCEPRequest
            # The request is written a first time for the policies, undone, then with its certificate
            taken = [None] if request.param == 'the request' else []

            def insert(*_args):
                if taken:
                    return taken.pop()
                _busy()
            event.listen(model, 'before_insert', insert)
            request.addfinalizer(lambda: event.remove(model, 'before_insert', insert))
        else:
            monkeypatch.setattr(SCEPService, '_count_issuance', _busy)
    return arm


def _refused(app, ca, request, intune=None):
    with app.app_context():
        last = AuditLog.query.order_by(AuditLog.id.desc()).first()
        answer = SCEPService(ca['refid'], challenge_password=ORIGINAL, auto_approve=True,
                             intune_client=intune).process_pkcs_req(request, '127.0.0.1')[0]
        db.session.rollback()  # as the end of the request does
        told = [e.details for e in AuditLog.query.filter(AuditLog.id > (last.id if last else 0), AuditLog.username == 'scep')]
    assert _status(answer) == '2'
    for said in (answer, *(line.encode() for line in told)):
        assert b'busy_table' not in said and b'locked' not in said, said
    return told


def test_intune_hears_of_no_failure(app, create_ca, busy):
    ca = create_ca(cn=f'Busy {uuid.uuid4().hex[:6]}')
    key, intune = _rsa(), _Intune()
    signer, _ = _client_identity('busy.scep.test', key=key)
    with app.app_context():
        request = _message(_load_ca_material(ca['id'])[1], signer, key, 19, _csr(key, 'busy.scep.test', ORIGINAL))
    busy()
    _refused(app, ca, request, intune)
    assert intune.failure == []
    with app.app_context():
        assert Certificate.query.filter_by(caref=ca['refid']).count() == 0


def test_the_audit_of_a_renewal_says_it_without_sql(app, create_ca, busy, request):
    ca = create_ca(cn=f'Busy renewal {uuid.uuid4().hex[:6]}')
    old, new = _rsa(), _rsa()
    with app.app_context():
        row, ca_cert, _ = _load_ca_material(ca['id'])
        issued = _enroll(row, ca_cert, old, 'busy.renewed.test')
    busy()
    told = _refused(app, ca, _message(ca_cert, issued, old, 17, _csr(new, 'busy.renewed.test')))
    if 'the policies' in request.node.name:  # nothing was judged yet: no refusal to tell
        return
    assert len(told) == 1 and 'the database did not record the certificate' in told[0]

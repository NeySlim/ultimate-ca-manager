"""A device sends its SCEP request again while the CA key, slow, signs the first one: both get the one
certificate, and neither Intune nor the audit log hears of a failure. On SQLite and on PostgreSQL."""
import uuid

import pytest
from cryptography.hazmat.primitives.serialization import pkcs7

from models import AuditLog, Certificate
from services import compromised_keys
from services.scep.scep_service import SCEPService
from tests.test_scep_renewal_challenge import ORIGINAL, _csr, _enroll, _message
from tests.test_scep_rfc8894_operations import (
    PKI_STATUS_OID, _client_identity, _decrypt_response, _load_ca_material, _response_attributes)
from tests.test_unique_subject import unique_ca
from tests.test_unique_subject_before_publication import _Intune, _rsa
from utils import ct_client
from utils.db_transaction import release_connection

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(params=['the signature', 'the CT logs'])
def meanwhile(request, monkeypatch):
    """``meanwhile(act)``: *act* runs once, during this step of the next issuance."""
    owner, name = ((compromised_keys._GuardedKey, 'sign') if request.param == 'the signature'
                   else (ct_client, 'apply_ct_policy'))

    def arm(act):
        real = getattr(owner, name)

        def step(*args, **kwargs):
            monkeypatch.setattr(owner, name, real)
            release_connection()
            act()
            return real(*args, **kwargs)
        monkeypatch.setattr(owner, name, step)
    return arm


def _twice(app, ca, meanwhile, first, again, intune=None):
    """The answers to *first*, and to *again* sent while *first* is being issued."""
    answers = []

    def send(request):
        with app.app_context():
            answers.append(SCEPService(ca['refid'], challenge_password=ORIGINAL, auto_approve=True,
                                       intune_client=intune).process_pkcs_req(request, '127.0.0.1')[0])
    meanwhile(lambda: send(again))
    send(first)
    during, last = answers
    return last, during


def _status(answer):
    return _response_attributes(answer)[PKI_STATUS_OID]


def _serials(answers, key, signer):
    return {pkcs7.load_der_pkcs7_certificates(_decrypt_response(a, key, signer))[0].serial_number for a in answers}


def _refusals():
    return AuditLog.query.filter_by(username='scep', success=False).count()


@pytest.mark.parametrize('unique', [False, True], ids=['any-subject', 'unique-subject'])
def test_both_get_the_one_certificate(app, create_ca, meanwhile, unique):
    ca = unique_ca(app, create_ca, f'Sent twice {uuid.uuid4().hex[:6]}', on=unique)
    key, intune = _rsa(), _Intune()
    signer, _ = _client_identity('twice.sent.test', key=key)
    with app.app_context():
        ca_cert = _load_ca_material(ca['id'])[1]
    request = _message(ca_cert, signer, key, 19, _csr(key, 'twice.sent.test', ORIGINAL))
    answers = _twice(app, ca, meanwhile, request, request, intune)
    assert [_status(a) for a in answers] == ['0', '0']
    assert len(_serials(answers, key, signer)) == 1
    assert (len(intune.success), intune.failure) == (1, [])
    with app.app_context():
        assert Certificate.query.filter_by(caref=ca['refid']).count() == 1


def test_both_get_the_one_renewal(app, create_ca, meanwhile):
    ca = create_ca(cn=f'Renewed twice {uuid.uuid4().hex[:6]}')
    old, new = _rsa(), _rsa()
    with app.app_context():
        row, ca_cert, _ = _load_ca_material(ca['id'])
        issued = _enroll(row, ca_cert, old, 'renewed.sent.test')
        refused = _refusals()
    request = _message(ca_cert, issued, old, 17, _csr(new, 'renewed.sent.test'))
    answers = _twice(app, ca, meanwhile, request, request)
    assert [_status(a) for a in answers] == ['0', '0']
    assert len(_serials(answers, old, issued)) == 1
    with app.app_context():
        assert Certificate.query.filter_by(caref=ca['refid']).count() == 2
        assert _refusals() == refused


def test_another_key_on_the_transaction_is_still_refused(app, create_ca, meanwhile, monkeypatch):
    ca = create_ca(cn=f'Two keys {uuid.uuid4().hex[:6]}')
    with app.app_context():
        ca_cert = _load_ca_material(ca['id'])[1]
    requests, transaction = [], uuid.uuid4()
    with monkeypatch.context() as same:
        same.setattr(uuid, 'uuid4', lambda: transaction)
        for key in (_rsa(), _rsa()):
            signer, _ = _client_identity('keys.sent.test', key=key)
            requests.append(_message(ca_cert, signer, key, 19, _csr(key, 'keys.sent.test', ORIGINAL)))
    intune = _Intune()
    answers = _twice(app, ca, meanwhile, *requests, intune)
    assert [_status(a) for a in answers] == ['2', '0']
    assert (len(intune.success), intune.failure) == (1, [])
    with app.app_context():
        assert Certificate.query.filter_by(caref=ca['refid']).count() == 1


def test_a_failure_of_its_own_is_still_told(app, create_ca, monkeypatch):
    ca = create_ca(cn=f'Failed once {uuid.uuid4().hex[:6]}')
    key, intune = _rsa(), _Intune()
    signer, _ = _client_identity('failed.sent.test', key=key)
    with app.app_context():
        request = _message(_load_ca_material(ca['id'])[1], signer, key, 19, _csr(key, 'failed.sent.test', ORIGINAL))
        monkeypatch.setattr(ct_client, 'apply_ct_policy', lambda *a: (_ for _ in ()).throw(ValueError('no log')))
        answer = SCEPService(ca['refid'], challenge_password=ORIGINAL, auto_approve=True,
                             intune_client=intune).process_pkcs_req(request, '127.0.0.1')[0]
    assert _status(answer) == '2'
    assert (intune.success, len(intune.failure)) == ([], 1)

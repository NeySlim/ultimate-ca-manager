"""A renewal through a Microsoft CA keeps the certificate and the key it replaces."""
import base64

import pytest
from cryptography.hazmat.primitives import serialization

from models import Certificate, db
from models.compromised_key import CompromisedKeyRecord
from services.compromised_keys import COMPROMISED_RENEWAL, PROBLEM_TYPE
from tests.test_msca_lifecycle import _create_msca_cert, _make_key_csr_cert, get_json, post_json
from utils.key_codec import load_pem_bytes, store_pem_bytes
from utils.spki_digest import certificate_key_sha256

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
CERTS = '/api/v2/certificates'


def _pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


@pytest.fixture
def adcs(app, monkeypatch):
    """The connection signs what it is given: the answer the test sets, the request it received."""
    from services.msca_service import MicrosoftCAService
    seen = {}

    def submit(msca_id, csr_pem, template, csr_id=None, **_kw):
        seen['csr'] = csr_pem
        return {'status': 'issued', 'request_id': seen['request_id'], 'cert_pem': seen['answer']}

    monkeypatch.setattr(MicrosoftCAService, 'submit_csr', staticmethod(submit))
    return seen


def test_the_replaced_certificate_is_a_row_of_its_own_with_its_revocation(app, auth_client, adcs):
    cert_id, _, adcs['request_id'] = _create_msca_cert(app, 'msca-version.example.com')
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        old_crt, old_serial = row.crt, row.serial_number
        row.revoked, row.revoke_reason = True, 'superseded'
        db.session.commit()
    adcs['answer'] = _make_key_csr_cert('msca-version.example.com', days=730)[2]
    assert post_json(auth_client, f'{CERTS}/{cert_id}/renew', {}).status_code == 200
    listed = get_json(auth_client.get(f'{CERTS}/{cert_id}/versions'))['data']
    assert [(v['revoked'], v['revoke_reason'], v['old_certificate_policy']) for v in listed] == [(True, 'superseded', 'keep')]
    with app.app_context():
        old = db.session.get(Certificate, listed[0]['id'])
        assert (old.crt, old.serial_number, old.archived, old.version_of_id) == (old_crt, old_serial, True, cert_id)
        row = db.session.get(Certificate, cert_id)
        assert (row.revoked, row.renewed_times) == (False, 1)


def test_a_rekey_does_not_overwrite_a_key_ucm_holds(app, auth_client, adcs):
    cert_id, _, adcs['request_id'] = _create_msca_cert(app, 'msca-held.example.com', with_csr=False)
    key, _csr, cert_pem = _make_key_csr_cert('msca-held.example.com')
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        row.crt = base64.b64encode(cert_pem.encode()).decode()
        row.prv = store_pem_bytes(_pem(key))
        db.session.commit()
    adcs['answer'] = _make_key_csr_cert('msca-held.example.com', days=730)[2]
    assert post_json(auth_client, f'{CERTS}/{cert_id}/renew', {}).status_code == 200
    with app.app_context():
        for row in (db.session.get(Certificate, cert_id), Certificate.query.filter_by(version_of_id=cert_id).one()):
            assert load_pem_bytes(row.prv, context='test') == _pem(key)


def test_a_key_made_for_the_next_certificate_is_not_given_to_the_replaced_one(app, auth_client, adcs):
    cert_id, _, adcs['request_id'] = _create_msca_cert(app, 'msca-rekey.example.com', with_csr=False)
    adcs['answer'] = _make_key_csr_cert('msca-rekey.example.com', days=730)[2]
    assert post_json(auth_client, f'{CERTS}/{cert_id}/renew', {}).status_code == 200
    with app.app_context():
        assert db.session.get(Certificate, cert_id).prv
        old = Certificate.query.filter_by(version_of_id=cert_id).one()
        assert (old.prv, old.csr) == (None, None)


def test_only_keep_is_accepted_there(app, auth_client, adcs):
    cert_id, _, adcs['request_id'] = _create_msca_cert(app, 'msca-keep.example.com')
    r = post_json(auth_client, f'{CERTS}/{cert_id}/renew', {'old_certificate': 'now'})
    assert r.status_code == 400 and 'csr' not in adcs


@pytest.mark.parametrize('with_csr', [True, False])
def test_a_certificate_on_a_compromised_key_is_not_renewed_there_either(app, auth_client, adcs, with_csr):
    """A new key would leave the replaced certificate valid on the exposed one."""
    cert_id, _, adcs['request_id'] = _create_msca_cert(app, f'msca-burnt-{with_csr}.example.com', with_csr=with_csr)
    with app.app_context():
        crt = db.session.get(Certificate, cert_id).crt
        db.session.add(CompromisedKeyRecord(public_key_sha256=certificate_key_sha256(crt), source='external'))
        db.session.commit()
    adcs['answer'] = _make_key_csr_cert('msca-burnt.example.com', days=730)[2]
    r = post_json(auth_client, f'{CERTS}/{cert_id}/renew', {})
    assert (r.status_code, r.get_json()['type']) == (409, PROBLEM_TYPE), r.get_json()
    assert r.get_json()['message'].startswith(COMPROMISED_RENEWAL) and 'csr' not in adcs
    with app.app_context():
        assert db.session.get(Certificate, cert_id).crt == crt


def test_a_previous_version_is_not_renewed(app, auth_client, adcs):
    cert_id, _, adcs['request_id'] = _create_msca_cert(app, 'msca-earlier.example.com')
    adcs['answer'] = _make_key_csr_cert('msca-earlier.example.com', days=730)[2]
    assert post_json(auth_client, f'{CERTS}/{cert_id}/renew', {}).status_code == 200
    with app.app_context():
        old = Certificate.query.filter_by(version_of_id=cert_id).one().id
    adcs.pop('csr')
    r = post_json(auth_client, f'{CERTS}/{old}/renew', {})
    assert r.status_code == 409 and 'earlier certificate' in r.get_json()['message'], r.get_json()
    assert 'csr' not in adcs

"""Issuance under a CA on hold in its issuer's CRL is refused as a hold, not as a revocation (#494).

A revocation keeps its message; neither state ever signs.
"""
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from tests.test_revocation_external_crl_ca import (  # noqa: F401 (hierarchy is a fixture)
    _crl, _issue, _seconds_ago, _upload, hierarchy)

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')

HOLD = 'or a CA above it is on hold and can no longer sign until the hold is lifted'


@pytest.fixture(params=['hold', 'revoked'])
def blocked(request, auth_client, hierarchy):
    """The managed child CA, on hold or revoked for good by its key-less parent's CRL."""
    h = hierarchy
    reason = (x509.ReasonFlags.certificate_hold if request.param == 'hold'
              else x509.ReasonFlags.key_compromise)
    r = _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
        (h['child_cert'].serial_number, _seconds_ago(1), reason, None)]))
    assert r.status_code == 200, r.data[:300]
    return request.param, h['child']


def _expect(state, text, revoked_text):
    if state == 'hold':
        assert HOLD in text and 'revoked' not in text, text
    else:
        assert revoked_text in text and 'on hold' not in text, text


def _csr_pem():
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'csr-{uuid.uuid4().hex[:8]}.example.com')])
    csr = x509.CertificateSigningRequestBuilder().subject_name(name).sign(key, hashes.SHA256())
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def _upload_csr(auth_client):
    r = auth_client.post('/api/v2/csrs/upload', content_type='application/json',
                         data=json.dumps({'pem': _csr_pem(), 'name': f'494 {uuid.uuid4().hex[:6]}'}))
    assert r.status_code in (200, 201), r.data[:300]
    return r.get_json()['data']['id']


def test_api_issuance(auth_client, blocked):
    state, child = blocked
    r = _issue(auth_client, child['id'])
    assert r.status_code == 400
    _expect(state, r.get_data(as_text=True), 'CA is revoked and can no longer issue certificates')


def test_csr_signing_route(auth_client, blocked):
    state, child = blocked
    csr_id = _upload_csr(auth_client)
    r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', content_type='application/json',
                         data=json.dumps({'ca_id': child['id'], 'validity_days': 30}))
    assert r.status_code == 400
    _expect(state, r.get_data(as_text=True), 'CA is revoked and can no longer sign')


def test_csr_signing_service(app, auth_client, blocked):
    state, child = blocked
    csr_id = _upload_csr(auth_client)
    from services.cert.service import CertificateService
    with app.app_context():
        with pytest.raises(ValueError) as refused:
            CertificateService.sign_csr(csr_id, child['refid'], validity_days=30)
    _expect(state, str(refused.value), 'CA is revoked and can no longer sign')


def test_renewal(app, blocked):
    state, child = blocked
    from models import CA, db
    from services.cert.renewal import RenewalError, _signing_ca
    with app.app_context():
        with pytest.raises(RenewalError) as refused:
            _signing_ca(None, db.session.get(CA, child['id']))
    _expect(state, str(refused.value), 'CA is revoked and can no longer renew certificates')


def test_acme_chosen_ca(app, blocked):
    state, child = blocked
    from models import CA, db
    from services.acme.mixins.issuance import IssuingCAUnusable
    from services.acme.acme_service import AcmeService
    with app.app_context():
        with pytest.raises(IssuingCAUnusable) as refused:
            AcmeService._chosen_ca_refid(db.session.get(CA, child['id']), 'in the ACME settings',
                                         'the ACME settings')
    text = str(refused.value)
    _expect(state, text, 'is revoked and can no longer sign')
    assert 'choose a CA able to sign in the ACME settings' in text
    # Read as a server fault, whichever the cause
    assert AcmeService._is_request_failure(ValueError(text)) is False


def test_acme_hold_keeps_where_the_ca_was_chosen(app, blocked):
    state, child = blocked
    from models import CA, db
    from services.acme.mixins.issuance import IssuingCAUnusable
    from services.acme.acme_service import AcmeService
    with app.app_context():
        with pytest.raises(IssuingCAUnusable) as refused:
            AcmeService._chosen_ca_refid(db.session.get(CA, child['id']), 'for the ACME domain a.example.com',
                                         'the ACME domain settings')
    assert 'The ACME issuing CA chosen for the ACME domain a.example.com' in str(refused.value)


def test_windows_profile_refusals(app, blocked):
    state, child = blocked
    from types import SimpleNamespace
    from models import CA, db
    from services.windows_profiles import former_ca_refusal, revoked_issuing_ca_refusal
    word = 'is on hold' if state == 'hold' else 'is revoked'
    with app.app_context():
        ca = db.session.get(CA, child['id'])
        issuing = revoked_issuing_ca_refusal(SimpleNamespace(name='p494'), ca)
        former = former_ca_refusal(ca)
    assert word in issuing and 'p494' in issuing, issuing
    assert word in former, former


def test_cross_signing_a_blocked_subject(app, create_ca, blocked):
    state, child = blocked
    from models import CA, db
    from services.ca.cross_signing import CrossCertError, cross_sign
    issuer = create_ca(cn=f'494 cross issuer {uuid.uuid4().hex[:6]}')
    with app.app_context():
        with pytest.raises(CrossCertError) as refused:
            cross_sign(db.session.get(CA, issuer['id']), db.session.get(CA, child['id']))
    text = str(refused.value)
    assert ('on hold' in text) == (state == 'hold') and ('revoked' in text) == (state == 'revoked'), text

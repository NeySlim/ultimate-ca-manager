"""An ACME order never obtains a certificate without expiry (#497): a notAfter at
9999-12-31T23:59:59Z is malformed at newOrder and at finalize, whatever the profile's duration."""
import uuid
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from models import CA, Certificate, db
from services.acme import profiles as acme_profiles
from services.acme.requested_validity import window_error
from tests.test_acme_server_rfc_conformance import (  # noqa: F401
    _csr_pem, _finalize, _ready_order, _signed, account, no_caa,
)
from utils.datetime_utils import utc_now
from utils.validity import NO_EXPIRY_NOT_AFTER, seconds_before_no_expiry

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

REFUSAL = 'notAfter must be earlier than 9999-12-31T23:59:59Z'


@pytest.fixture
def forever_ca(app, auth_client):
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': f'AN {uuid.uuid4().hex[:8]}',
                                              'keyAlgo': 'EC', 'keySize': 256, 'no_expiry': True})
    assert r.status_code == 201, r.get_json()
    with app.app_context():
        return db.session.get(CA, r.get_json()['data']['id']).refid


@pytest.fixture
def endless_profile(monkeypatch):
    """A profile whose duration reaches just short of the no-expiry instant."""
    real = acme_profiles.issuance_params
    monkeypatch.setattr(acme_profiles, 'issuance_params', lambda name: {
        **real(name), 'validity_seconds': seconds_before_no_expiry() - 1})


def test_the_window_refuses_the_no_expiry_instant():
    now = utc_now()
    assert window_error(None, NO_EXPIRY_NOT_AFTER, seconds_before_no_expiry(now) - 1, now=now) == REFUSAL


@pytest.mark.parametrize('not_after', ['9999-12-31T23:59:59Z', '9999-12-31T23:30:00-01:00'])
def test_new_order_is_malformed(client, account, endless_profile, not_after):  # noqa: F811
    r = _signed(client, account, '/acme/new-order', {
        'identifiers': [{'type': 'dns', 'value': 'forever.example'}], 'notAfter': not_after})
    assert r.status_code == 400, r.get_json()
    assert r.get_json()['type'] == 'urn:ietf:params:acme:error:malformed'
    assert REFUSAL in r.get_json()['detail']


def test_finalize_is_malformed(app, account, forever_ca, endless_profile, no_caa):  # noqa: F811
    order_id = _ready_order(app, account, [{'type': 'dns', 'value': 'forever.example'}],
                            not_after=NO_EXPIRY_NOT_AFTER)
    ok, error, status, cert, error_type = _finalize(
        app, order_id, _csr_pem(rsa.generate_private_key(65537, 2048), dns=['forever.example']), forever_ca)
    assert not ok and cert is None
    assert REFUSAL in error
    assert error_type == 'malformed' and status == 'invalid'


def test_the_signer_refuses_the_instant_unless_asked(app, forever_ca):
    import base64
    from services.cert_service import CertificateService
    key = rsa.generate_private_key(65537, 2048)
    with app.app_context():
        row = Certificate(refid=f'ne-{uuid.uuid4().hex}', descr='ne', caref=forever_ca,
                          csr=base64.b64encode(_csr_pem(key, dns=['ne.example']).encode()).decode(),
                          cert_type='server_cert', source='acme', created_by='acme')
        db.session.add(row)
        db.session.flush()
        with pytest.raises(ValueError, match='9999-12-31T23:59:59Z'):
            CertificateService.sign_csr(cert_id=row.id, caref=forever_ca, validity_days=90,
                                        digest='sha256', username='acme', not_after=NO_EXPIRY_NOT_AFTER)
        # An explicit request without expiry still signs
        signed = CertificateService.sign_csr(cert_id=row.id, caref=forever_ca, validity_days=90,
                                             digest='sha256', username='acme',
                                             not_after=NO_EXPIRY_NOT_AFTER, no_expiry=True)
        assert signed is not None
        db.session.rollback()


def test_a_finite_window_under_it_still_issues(app, account, forever_ca, endless_profile, no_caa):  # noqa: F811
    na = utc_now().replace(microsecond=0) + timedelta(days=40 * 365)
    order_id = _ready_order(app, account, [{'type': 'dns', 'value': 'long.example'}], not_after=na)
    ok, error, _, cert, _ = _finalize(
        app, order_id, _csr_pem(rsa.generate_private_key(65537, 2048), dns=['long.example']), forever_ca)
    assert ok, error
    assert cert.not_valid_after_utc.replace(tzinfo=None) == na

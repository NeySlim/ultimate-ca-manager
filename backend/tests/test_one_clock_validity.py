"""notBefore and notAfter of an issued certificate come from one read of the clock: a second
passing between two reads would lengthen or shorten the granted span by that second."""
import base64
import json
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import utils.datetime_utils as datetime_utils
from models import CA, Certificate, db
from utils.datetime_utils import CERT_NOT_BEFORE_SKEW

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

SKEW = int(CERT_NOT_BEFORE_SKEW.total_seconds())


def _span(cert):
    return int((cert.not_valid_after_utc - cert.not_valid_before_utc).total_seconds())


@pytest.fixture
def two_clocks(monkeypatch):
    """The module's own utc_now reads *start*; the one cert_not_before() reads by default,
    a second later."""
    start = datetime_utils.utc_now().replace(microsecond=0)

    def split(module):
        monkeypatch.setattr(module, 'utc_now', lambda: start)
        monkeypatch.setattr(datetime_utils, 'utc_now', lambda: start + timedelta(seconds=1))
    return split


def _ca(app, create_ca, cn):
    ca = create_ca(cn=cn)
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        return ca['id'], x509.load_pem_x509_certificate(base64.b64decode(row.crt))


def test_a_created_certificate_spans_its_days_and_the_skew(app, auth_client, create_ca, two_clocks):
    import api.v2.certificates.cert_create as cert_create
    ca_id, _ = _ca(app, create_ca, 'One clock create CA')
    two_clocks(cert_create)
    r = auth_client.post('/api/v2/certificates', data=json.dumps(
        {'cn': 'one-clock.create.test', 'ca_id': ca_id, 'validity_days': 90}), content_type='application/json')
    assert r.status_code in (200, 201), r.data
    body = r.get_json()
    cert_id = body.get('data', body)['id']
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    assert _span(cert) == 90 * 86400 + SKEW


def test_the_trust_store_certificate_spans_its_days_and_the_skew(app, create_ca, two_clocks):
    import services.trust_store.certificate_creation_mixin as creation
    from services.hsm.ca_key_loader import get_ca_signing_key
    from services.trust_store import TrustStoreService
    ca_id, ca_cert = _ca(app, create_ca, 'One clock trust store CA')
    with app.app_context():
        ca_key = get_ca_signing_key(db.session.get(CA, ca_id))
        two_clocks(creation)
        cert_pem, _key = TrustStoreService.create_certificate(
            subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'one-clock.store.test')]),
            ca_cert=ca_cert, ca_private_key=ca_key, validity_days=30)
    assert _span(x509.load_pem_x509_certificate(cert_pem)) == 30 * 86400 + SKEW


def test_the_est_key_generator_spans_its_lifetime_and_the_skew(app, create_ca, two_clocks):
    from services import est_key_generator
    ca_id, ca_cert = _ca(app, create_ca, 'One clock EST CA')
    two_clocks(est_key_generator)
    with app.app_context():
        cert, _not_after = est_key_generator._issue(
            db.session.get(CA, ca_id), ca_cert, ec.generate_private_key(ec.SECP256R1()))
    assert _span(cert) == est_key_generator.LIFETIME_DAYS * 86400 + SKEW


def test_the_scep_ra_certificate_spans_its_lifetime_and_the_skew(app, create_ca, two_clocks):
    from services.scep import ra_cert
    ca_id, ca_cert = _ca(app, create_ca, 'One clock SCEP CA')
    two_clocks(ra_cert)
    with app.app_context():
        issued = ra_cert._issue(db.session.get(CA, ca_id), ca_cert,
                                ec.generate_private_key(ec.SECP256R1()), 'One clock RA')
    cert = issued[0] if isinstance(issued, tuple) else issued
    assert _span(cert) == ra_cert.LIFETIME_DAYS * 86400 + SKEW


def test_the_tsa_signer_spans_its_days_and_the_skew(app, create_ca, two_clocks):
    import services.tsa_signer_cert as tsa_signer_cert
    ca_id, _ = _ca(app, create_ca, 'One clock TSA CA')
    two_clocks(tsa_signer_cert)
    with app.app_context():
        row = tsa_signer_cert.issue_tsa_signer_certificate(ca=db.session.get(CA, ca_id), validity_days=30)
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    assert _span(cert) == 30 * 86400 + SKEW


def test_the_renewed_ocsp_responder_spans_its_lifetime_and_the_skew(app, create_ca, two_clocks):
    import services.ocsp_responder_renewal as responder
    from services.ocsp_responder_renewal import _renew_responder_cert
    from tests.test_approval_on_sign_and_renew import _cert_row, _drop_rows
    ca = create_ca(cn='One clock responder CA')
    cid = _cert_row(app, ca['id'], 'responder.one-clock.test')
    new_id = None
    try:
        with app.app_context():
            old = db.session.get(Certificate, cid)
            days = max(1, (old.valid_to - old.valid_from).days)
            two_clocks(responder)
            renewed = _renew_responder_cert(db.session.get(CA, ca['id']), old)
            db.session.commit()
            new_id = renewed.id
            cert = x509.load_pem_x509_certificate(base64.b64decode(renewed.crt))
            assert _span(cert) == days * 86400 + SKEW
    finally:
        _drop_rows(app, *(i for i in (cid, new_id) if i is not None))

"""CA/Browser Forum mode (#483): what each issuance path builds and signs under a CA in the mode.

ETUDE 5.1: a certificate the mode lets through passes pkilint's serverauth profile without ERROR;
ETUDE 5.2: a refusal names its requirement and the CA's real key never signed.
"""
import base64
import datetime
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtensionOID

from models import CA, Certificate, db
from services.cabf import schedule
from tests.test_cabf_mode import (  # noqa: F401 - fixtures
    JSON, _assert_conform, _csr_row, _issued, _issuing_ca, _mode_ca, _problem, dv_template, no_caa, signatures,
)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

DV = '2.23.140.1.2.1'
NO_REV_AVAIL = '2.5.29.56'


def _sign(app, ca, cert_id, **kwargs):
    from services.cert_service import CertificateService
    notices = []
    with app.app_context():
        CertificateService.sign_csr(cert_id=cert_id, caref=db.session.get(CA, ca['id']).refid,
                                    notices=notices, **kwargs)
    return _issued(app, cert_id), notices


def _policies(certificate):
    return [p.policy_identifier.dotted_string for p in
            certificate.extensions.get_extension_for_class(x509.CertificatePolicies).value]


def _period_seconds(certificate):
    return schedule.validity_seconds(certificate.not_valid_before_utc.replace(tzinfo=None),
                                     certificate.not_valid_after_utc.replace(tzinfo=None))


# ---- D1, D4: what a certificate without template carries -----------------------------------

@pytest.mark.parametrize('make', [lambda: ec.generate_private_key(ec.SECP256R1()),
                                  lambda: rsa.generate_private_key(65537, 2048)], ids=['p256', 'rsa2048'])
def test_d1_d4_a_certificate_without_template_carries_the_reserved_policy(app, auth_client, create_ca, make):
    """No CPS URI on the CA, no template (EST, SCEP, ACME without profile): the DV policy of the CA,
    no subscriber SKI, and RSA's key usage is digitalSignature alone."""
    ca = _issuing_ca(app, auth_client, create_ca)
    cert, _notices = _sign(app, ca, _csr_row(app, make(), ['www.example.com']), validity_days=90)
    _assert_conform(cert)
    assert _policies(cert) == [DV]
    assert ExtensionOID.SUBJECT_KEY_IDENTIFIER not in {e.oid for e in cert.extensions}
    usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    assert usage.digital_signature and not usage.key_encipherment


def test_d1_the_template_reserved_policy_wins_over_the_ca_type(app, auth_client, create_ca, dv_template):
    ca = _issuing_ca(app, auth_client, create_ca)
    with app.app_context():
        db.session.get(CA, ca['id']).cabf_validation_type = 'ov'
        db.session.commit()
    cert, _ = _sign(app, ca, _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com']),
                    validity_days=90, template_id=dv_template)
    assert _policies(cert)[0] == DV and '2.23.140.1.2.2' not in _policies(cert)


def test_d3_a_short_lived_certificate_keeps_its_pointers_and_no_norevavail(app, auth_client, create_ca):
    ca = _issuing_ca(app, auth_client, create_ca)
    cert, _ = _sign(app, ca, _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com']),
                    validity_days=3, validity_seconds=3 * 86400)
    oids = {e.oid.dotted_string for e in cert.extensions}
    assert ExtensionOID.CRL_DISTRIBUTION_POINTS.dotted_string in oids and NO_REV_AVAIL not in oids
    _assert_conform(cert)


# ---- D2: a configured duration is capped, an asked one refused -----------------------------

def test_d2_a_configured_duration_is_capped_under_the_should_with_a_notice(app, auth_client, create_ca):
    ca = _issuing_ca(app, auth_client, create_ca)
    cert, notices = _sign(app, ca, _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com']),
                          validity_days=300)
    assert _period_seconds(cert) == 199 * 86400
    assert any('6.3.2' in n and '199 days' in n for n in notices), notices
    _assert_conform(cert)


def test_d2_a_duration_the_operator_asked_beyond_the_maximum_is_refused(app, auth_client, create_ca, signatures,
                                                                        dv_template):
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com'])
    r = auth_client.post(f'/api/v2/csrs/{cert_id}/sign', content_type=JSON, data=json.dumps(
        {'ca_id': ca['id'], 'validity_days': 201, 'template_id': dv_template}))
    assert 'cabf.validity_period' in _problem(r)
    assert signatures == [] and _issued(app, cert_id) is None


@pytest.fixture
def clock(monkeypatch):
    """Every clock the trunk and the gate read, frozen at state['now'] (naive UTC)."""
    import services.trust_store.csr_operations_mixin as trunk
    import utils.datetime_utils as dt
    from services.cabf import checks
    state = {'now': dt.utc_now()}
    for module, name in ((checks, '_utc_now'), (dt, 'utc_now'), (trunk, 'utc_now')):
        monkeypatch.setattr(module, name, lambda: state['now'])
    return state


@pytest.mark.parametrize('when,days,period', [
    (datetime.datetime(2027, 3, 14, 23, 59), 180, 180 * 86400 + 15 * 60 + 1),
    (datetime.datetime(2027, 3, 15, 0, 0), 180, 99 * 86400),
], ids=['the-day-before', 'from-2027-03-15'])
def test_d2_a_profile_of_180_days_is_capped_from_2027_03_15(app, auth_client, create_ca, clock, when, days, period):
    """The ACME profile of 180 days valid the day before is capped, not refused, the night it changes."""
    ca = _issuing_ca(app, auth_client, create_ca)
    clock['now'] = when
    cert, notices = _sign(app, ca, _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com']),
                          validity_days=days)
    assert _period_seconds(cert) == period
    if period < days * 86400:
        assert any('99 days' in n and '100 days' in n for n in notices), notices
    else:
        assert not any('6.3.2' in n for n in notices), notices


# ---- K7: every path where UCM generates the key ------------------------------------------

def test_k7_a_csr_created_in_ucm_is_refused(app, auth_client, create_ca, signatures):
    from services.cabf import CabfRefused
    from services.cert_service import CertificateService
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    with app.app_context():
        row = CertificateService.generate_csr(descr='k7', dn={'CN': 'www.example.com'}, key_type='prime256v1',
                                              san_dns=['www.example.com'])
        with pytest.raises(CabfRefused) as caught:
            CertificateService.sign_csr(cert_id=row.id, caref=db.session.get(CA, ca['id']).refid,
                                        validity_days=90)
        db.session.rollback()
        assert db.session.get(Certificate, row.id).crt in (None, '')
    assert 'cabf.ca_generated_key' in {v.code for v in caught.value.violations} and signatures == []


def _signed_leaf(app, ca, imported_from='manual'):
    """A certificate the CA in the mode signed, whose key UCM now holds: imported with it
    ('manual'), or one UCM generated ('generated')."""
    from cryptography.hazmat.primitives import serialization
    key = ec.generate_private_key(ec.SECP256R1())
    cert_id = _csr_row(app, key, ['www.example.com'])
    _sign(app, ca, cert_id, validity_days=90)
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        row.prv = base64.b64encode(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())).decode()
        row.imported_from = imported_from
        db.session.commit()
    return cert_id


def test_renewal_in_place_keeps_the_subscriber_key_and_passes_the_linter(app, auth_client, create_ca):
    """5.1 for the renewal path: the subscriber's own key, renewed by the CA in the mode."""
    from services.cert.renewal import renew_certificate_in_place
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _signed_leaf(app, ca)
    before = _issued(app, cert_id)
    with app.app_context():
        renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=False, trigger='manual')
    after = _issued(app, cert_id)
    assert after.serial_number != before.serial_number
    _assert_conform(after)
    assert _policies(after) == [DV]
    assert ExtensionOID.SUBJECT_KEY_IDENTIFIER not in {e.oid for e in after.extensions}


@pytest.mark.parametrize('rekey,imported_from', [(True, 'manual'), (False, 'generated')],
                         ids=['new-key', 'key-ucm-generated-at-creation'])
def test_k7_a_renewal_with_a_key_ucm_generated_is_refused(app, auth_client, create_ca, signatures, rekey,
                                                          imported_from):
    from services.cabf import CabfRefused
    from services.cert.renewal import renew_certificate_in_place
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _signed_leaf(app, ca, imported_from)
    before = _issued(app, cert_id)
    signatures.clear()
    with app.app_context():
        with pytest.raises(CabfRefused) as caught:
            renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=rekey, trigger='manual')
        db.session.rollback()
    assert 'cabf.ca_generated_key' in {v.code for v in caught.value.violations} and signatures == []
    assert _issued(app, cert_id).serial_number == before.serial_number


def test_d2_a_renewal_is_capped_under_the_should(app, auth_client, create_ca):
    from services.cert.renewal import renew_certificate_in_place
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _signed_leaf(app, ca)
    with app.app_context():
        outcome = renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=False, trigger='manual',
                                             validity_days=300)
    assert _period_seconds(_issued(app, cert_id)) == 199 * 86400
    assert any('6.3.2' in n for n in outcome.get('notices') or ()), outcome


# ---- EST ----------------------------------------------------------------------------------

EST_USER, EST_PASSWORD = 'cabf-est', 'cabf-est-password'


@pytest.fixture
def est_ca(app, auth_client, create_ca):
    """EST bound to a subordinate in the mode; the previous configuration put back after."""
    from models.system_config import SystemConfig
    ca = _issuing_ca(app, auth_client, create_ca)
    values = {'est_enabled': 'true', 'est_username': EST_USER, 'est_password': EST_PASSWORD,
              'est_validity_days': '30'}
    with app.app_context():
        values['est_ca_refid'] = db.session.get(CA, ca['id']).refid
        previous = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in values}
        for key, value in values.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if row is None:
                db.session.add(SystemConfig(key=key, value=value))
            else:
                row.value = value
        db.session.commit()
    yield ca
    with app.app_context():
        for key, value in previous.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if value is None and row is not None:
                db.session.delete(row)
            elif row is not None:
                row.value = value
        db.session.commit()


def _est_post(client, path, csr):
    from cryptography.hazmat.primitives import serialization
    token = base64.b64encode(f'{EST_USER}:{EST_PASSWORD}'.encode()).decode()
    return client.post(f'/.well-known/est/{path}', content_type='application/pkcs10',
                       data=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)),
                       headers={'Authorization': f'Basic {token}'})


def _est_csr(key=None, name='www.example.com'):
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import NameOID
    key = key or ec.generate_private_key(ec.SECP256R1())
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(key, hashes.SHA256()))


@pytest.mark.parametrize('make', [lambda: ec.generate_private_key(ec.SECP256R1()),
                                  lambda: rsa.generate_private_key(65537, 2048)], ids=['p256', 'rsa2048'])
def test_est_simpleenroll_passes_the_linter(app, client, est_ca, make):
    from cryptography.hazmat.primitives.serialization import pkcs7
    r = _est_post(client, 'simpleenroll', _est_csr(make()))
    assert r.status_code == 200, r.data
    issued = pkcs7.load_der_pkcs7_certificates(base64.b64decode(r.data))[0]
    _assert_conform(issued)
    assert _policies(issued) == [DV]


def test_k7_est_serverkeygen_is_refused_with_the_requirement(app, client, est_ca, signatures):
    signatures.clear()
    with app.app_context():
        before = Certificate.query.count()
    r = _est_post(client, 'serverkeygen', _est_csr())
    assert r.status_code == 400 and b'6.1.1.3' in r.data, r.data
    assert signatures == []
    with app.app_context():
        assert Certificate.query.count() == before


def test_est_refuses_an_internal_name_with_its_section(app, client, est_ca, signatures):
    signatures.clear()
    r = _est_post(client, 'simpleenroll', _est_csr(name='printer.local'))
    assert r.status_code == 400 and b'4.2.2' in r.data, r.data
    assert signatures == []

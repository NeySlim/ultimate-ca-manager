"""CA/Browser Forum mode (#483): what each issuance path builds and signs under a CA in the mode.

A certificate the mode lets through passes pkilint's serverauth profile without ERROR;
a refusal names its requirement and the CA's real key never signed.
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
    JSON, _assert_conform, _csr_row, _issued, _issuing_ca, _mode_ca, _problem, dv_template, no_caa, protocol_base_url,
    signatures,
)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows', 'drop_new_users')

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


# ---- BR 7.1.2.7: what a certificate without template carries -----------------------------------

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


# ---- BR 6.3.2: a configured duration is capped, an asked one refused -----------------------------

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


# ---- BR 6.1.1.3: every path where UCM generates the key ------------------------------------------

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


def test_a_renewal_the_mode_refuses_answers_its_violations(app, auth_client, create_ca, signatures):
    """The renew route and bulk renewal name the refusal (BR 6.1.1.3: the route renews with a new key)."""
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _signed_leaf(app, ca)
    signatures.clear()
    r = auth_client.post(f'/api/v2/certificates/{cert_id}/renew', content_type=JSON, data=json.dumps({}))
    assert 'cabf.ca_generated_key' in _problem(r)
    r = auth_client.post('/api/v2/certificates/bulk/renew', content_type=JSON, data=json.dumps({'ids': [cert_id]}))
    assert r.status_code == 200, r.get_json()
    (failed,) = r.get_json()['data']['failed']
    assert failed['id'] == cert_id and 'BR 6.1.1.3' in failed['error'], failed
    assert signatures == []


def test_d2_a_renewal_is_capped_under_the_should(app, auth_client, create_ca):
    from services.cert.renewal import renew_certificate_in_place
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _signed_leaf(app, ca)
    with app.app_context():
        outcome = renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=False, trigger='manual',
                                             validity_days=300)
    assert _period_seconds(_issued(app, cert_id)) == 199 * 86400
    assert any('6.3.2' in n for n in outcome.get('notices') or ()), outcome



def test_d2_both_ends_of_a_renewal_come_from_one_clock(app, auth_client, create_ca, monkeypatch):
    """A second passing between the two reads of the clock never shortens the granted span."""
    from datetime import timedelta
    import services.cert.renewal as renewal
    import utils.datetime_utils as datetime_utils
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _signed_leaf(app, ca)
    start = datetime_utils.utc_now().replace(microsecond=0)
    monkeypatch.setattr(renewal, 'utc_now', lambda: start)
    monkeypatch.setattr(datetime_utils, 'utc_now', lambda: start + timedelta(seconds=1))
    with app.app_context():
        renewal.renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=False, trigger='manual',
                                           validity_days=300)
    assert _period_seconds(_issued(app, cert_id)) == 199 * 86400


def test_d2_both_ends_of_a_signed_csr_come_from_one_clock(app, auth_client, create_ca, monkeypatch):
    """A second passing between the two reads of the clock never lengthens the granted span past the SHOULD."""
    from datetime import timedelta
    import services.trust_store.csr_operations_mixin as trunk
    import utils.datetime_utils as datetime_utils
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com'])
    start = datetime_utils.utc_now().replace(microsecond=0)
    monkeypatch.setattr(datetime_utils, 'utc_now', lambda: start)
    monkeypatch.setattr(trunk, 'utc_now', lambda: start + timedelta(seconds=1))
    cert, _ = _sign(app, ca, cert_id, validity_days=300)
    assert _period_seconds(cert) == 199 * 86400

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


# ---- BR 7.1.2.2: cross-certificate; BR 7.1.2.8, 4.3.1.1: OCSP responder ---------------------------------------

def test_a4_a_ca_out_of_the_mode_is_not_cross_certified(app, auth_client, create_ca, signatures):
    from services.cabf import CabfRefused
    from services.ca.cross_signing import cross_sign
    issuer = _issuing_ca(app, auth_client, create_ca)
    other = create_ca(cn=f'Plain cross {uuid.uuid4().hex[:6]}')
    signatures.clear()
    with app.app_context():
        with pytest.raises(CabfRefused) as caught:
            cross_sign(db.session.get(CA, issuer['id']), db.session.get(CA, other['id']))
    assert 'cabf.cross_subject_not_in_mode' in {v.code for v in caught.value.violations} and signatures == []


def test_a4_the_refusal_names_the_subject_to_a_writer(app, create_ca, auth_client):
    """write:cas holds read:cas on every CA: a read:cas limited to the issuer has no effect (#504)."""
    from tests.ca_scope_support import World
    issuer = _issuing_ca(app, auth_client, create_ca)
    other = create_ca(cn=f'Plain scoped cross {uuid.uuid4().hex[:6]}')
    world = World(app)
    try:
        role = world.role(permissions=['write:cas'], scoped=['read:cas'], ca_ids=[issuer['id']])
        client, _ = world.login(world.user(custom_role=role))
        r = client.post(f"/api/v2/cas/{issuer['id']}/cross-sign", json={'subject_ca_id': other['id']})
    finally:
        world.clean()
    assert r.status_code == 400 and b'cabf.cross_subject_not_in_mode' in r.data, r.data
    assert other['descr'].encode() in r.data, r.data
    [found] = [v for v in r.get_json()['details']['violations'] if v['code'] == 'cabf.cross_subject_not_in_mode']
    assert found['params'] == {'ca': other['descr']}, found


def _responder_row(app, ca, key):
    """A delegated OCSP responder issued before the mode: SAN and CRL pointer, no key usage restriction."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    from services.hsm.ca_key_loader import get_ca_signing_key
    from utils.datetime_utils import utc_now
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        ca_cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        ca_key = get_ca_signing_key(row).cabf_wrapped_key  # the setup signs outside the gate
        now = utc_now()
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Test Org'),
                                         x509.NameAttribute(NameOID.COMMON_NAME, 'CABF OCSP responder')]))
                .issuer_name(ca_cert.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
                .add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False), True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.OCSP_SIGNING]), False)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName('ocsp.example.com')]), False)
                .add_extension(x509.CRLDistributionPoints([x509.DistributionPoint(
                    [x509.UniformResourceIdentifier('http://pki.example.com/ca.crl')], None, None, None)]), False)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                .sign(ca_key, hashes.SHA256()))
        prv = base64.b64encode(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption())).decode()
        cert_row = Certificate(refid=str(uuid.uuid4()), descr='CABF OCSP responder', caref=row.refid,
                               crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(),
                               prv=prv, cert_type='ocsp', subject_cn='CABF OCSP responder',
                               serial_number=str(cert.serial_number), valid_from=cert.not_valid_before,
                               valid_to=cert.not_valid_after)
        db.session.add(cert_row)
        db.session.commit()
        return cert_row.id


def test_a5_an_ocsp_responder_renewed_in_the_mode_takes_its_profile(app, auth_client, create_ca):
    """BR 7.1.2.8: no SAN, no CRL pointer, digitalSignature alone, id-pkix-ocsp-nocheck."""
    from cryptography.hazmat.primitives import serialization
    from services import ocsp_responder_renewal
    from services.cabf import lint
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _responder_row(app, ca, ec.generate_private_key(ec.SECP256R1()))
    with app.app_context():
        new = ocsp_responder_renewal._renew_responder_cert(db.session.get(CA, ca['id']),
                                                           db.session.get(Certificate, cert_id))
        renewed = x509.load_pem_x509_certificate(base64.b64decode(new.crt))
    oids = {e.oid for e in renewed.extensions}
    assert ExtensionOID.SUBJECT_ALTERNATIVE_NAME not in oids and ExtensionOID.CRL_DISTRIBUTION_POINTS not in oids
    assert ExtensionOID.OCSP_NO_CHECK in oids
    usage = renewed.extensions.get_extension_for_class(x509.KeyUsage).value
    assert usage.digital_signature and not usage.key_encipherment
    errors, _ = lint.lint(renewed.public_bytes(serialization.Encoding.DER))
    assert errors == []


def test_e4_the_scheduler_never_renews_the_responder_of_a_root(app, create_ca, signatures):
    """BR 4.3.1.1: a root's responder is renewed by an operator; the scheduler is refused."""
    from services import ocsp_responder_renewal
    from services.cabf import CabfRefused
    root = _mode_ca(app, create_ca)
    cert_id = _responder_row(app, root, ec.generate_private_key(ec.SECP256R1()))
    signatures.clear()
    with app.app_context():
        with pytest.raises(CabfRefused) as caught:
            ocsp_responder_renewal._renew_responder_cert(db.session.get(CA, root['id']),
                                                         db.session.get(Certificate, cert_id))
        db.session.rollback()
    assert 'cabf.root_without_operator' in {v.code for v in caught.value.violations} and signatures == []


# ---- SCEP and WSTEP -----------------------------------------------------------------------

def _scep_issue(app, ca, csr):
    from cryptography.hazmat.primitives import serialization
    from models.scep import SCEPRequest
    from services.scep.scep_service import SCEPService
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        svc = SCEPService(ca_refid=row.refid, auto_approve=True)
        req = SCEPRequest(transaction_id=uuid.uuid4().hex, ca_refid=row.refid,
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject=csr.subject.rfc4514_string())
        db.session.add(req)
        db.session.flush()
        try:
            refid = svc._auto_approve_request(req, csr)
            db.session.commit()
            issued = Certificate.query.filter_by(refid=refid).one()
            return x509.load_pem_x509_certificate(base64.b64decode(issued.crt))
        finally:
            db.session.rollback()


@pytest.mark.parametrize('make', [lambda: ec.generate_private_key(ec.SECP256R1()),
                                  lambda: rsa.generate_private_key(65537, 2048)], ids=['p256', 'rsa2048'])
def test_scep_issues_a_certificate_that_passes_the_linter(app, auth_client, create_ca, make):
    from tests.test_cabf_paths import _est_csr
    ca = _issuing_ca(app, auth_client, create_ca)
    cert = _scep_issue(app, ca, _est_csr(make()))
    _assert_conform(cert)
    assert _policies(cert) == [DV]
    assert ExtensionOID.SUBJECT_KEY_IDENTIFIER not in {e.oid for e in cert.extensions}


def test_scep_refuses_an_internal_name(app, auth_client, create_ca, signatures):
    from services.cabf import CabfRefused
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    with pytest.raises(CabfRefused) as caught:
        _scep_issue(app, ca, _est_csr(name='printer.local'))
    assert 'cabf.internal_domain_name' in {v.code for v in caught.value.violations} and signatures == []


def test_wstep_is_refused_for_its_microsoft_template_extension(app, auth_client, create_ca, signatures):
    """BR 7.1.2.11.5: the certificate template extension WSTEP always sets is outside the profile."""
    from services.cabf import CabfRefused
    from services.ca_service import CAService
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    with app.app_context():
        with pytest.raises(CabfRefused) as caught:
            CAService.sign_csr_from_crypto(ca=db.session.get(CA, ca['id']), csr=_est_csr(), validity_days=90,
                                           source='wstep', ms_certificate_template_oid='1.3.6.1.4.1.311.21.8.1.2')
        db.session.rollback()
    assert 'cabf.extension_not_allowed' in {v.code for v in caught.value.violations} and signatures == []


# ---- Certificate Transparency: a refused certificate never reaches a log -------------------

@pytest.fixture
def ct_on(app, monkeypatch):
    """CT with embedded SCTs on; every pre-certificate submission recorded, none answered."""
    from models.system_config import SystemConfig
    from utils import ct_client
    submitted = []

    def submit(log_url, chain, *args, **kwargs):
        submitted.append(chain)
        raise RuntimeError('no log in tests')
    monkeypatch.setattr(ct_client, 'submit_precert_to_ct_log', submit)
    values = {'ct_enabled': 'true', 'ct_embed_sct': 'true', 'ct_log_urls': json.dumps(['https://ct.example.com/'])}
    with app.app_context():
        previous = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in values}
        for key, value in values.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if row is None:
                db.session.add(SystemConfig(key=key, value=value))
            else:
                row.value = value
        db.session.commit()
    yield submitted
    with app.app_context():
        for key, value in previous.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if value is None and row is not None:
                db.session.delete(row)
            elif row is not None:
                row.value = value
        db.session.commit()


def test_a_refused_certificate_is_never_submitted_as_a_precertificate(app, auth_client, create_ca, ct_on):
    from services.cabf import CabfRefused
    ca = _issuing_ca(app, auth_client, create_ca)
    with pytest.raises(CabfRefused):
        _sign(app, ca, _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['printer.local']), validity_days=90)
    assert ct_on == []
    # The same flow with a conform certificate does submit: the spy sees what a log would
    _sign(app, ca, _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com']), validity_days=90)
    assert len(ct_on) >= 1


def test_a_scep_approval_the_mode_refuses_names_each_violation(app, auth_client, create_ca, signatures):
    """The SCEP queue's approval answers the mode's problem with its violations, as the direct routes."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID
    from models.scep import SCEPRequest
    ca = _issuing_ca(app, auth_client, create_ca)
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'printer.local')]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName('printer.local')]), critical=False)
           .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256()))
    with app.app_context():
        req = SCEPRequest(transaction_id=uuid.uuid4().hex, ca_refid=db.session.get(CA, ca['id']).refid,
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject=csr.subject.rfc4514_string())
        db.session.add(req)
        db.session.commit()
        req_id = req.id
    try:
        signatures.clear()
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', json={})
        body = r.get_json()
        assert r.status_code == 409 and body['type'] == 'urn:ucm:problem:cabf-refused', body
        assert 'cabf.internal_domain_name' in {v['code'] for v in body['details']['violations']}, body
        assert signatures == []
    finally:
        with app.app_context():
            SCEPRequest.query.filter_by(id=req_id).delete()
            db.session.commit()


# ---- Approval: the approved request replays the path, under the gate ------------------------

@pytest.mark.parametrize('name,issued', [('www.example.com', True), ('printer.local', False)],
                         ids=['conform', 'internal-name'])
def test_an_approved_csr_signing_is_issued_through_the_gate(app, auth_client, create_ca, create_user, signatures,
                                                           dv_template, name, issued):
    from tests.test_approval_on_sign_and_renew import _drop_policy, _json, _operator, _policy
    ca = _issuing_ca(app, auth_client, create_ca)
    pid = _policy(app, ca['id'], f'cabf-approval-{uuid.uuid4().hex[:6]}')
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), [name])
    try:
        operator = _operator(app, create_user)
        r = _json(operator, 'post', f'/api/v2/csrs/{cert_id}/sign',
                  {'ca_id': ca['id'], 'validity_days': 90, 'template_id': dv_template})
        assert r.status_code == 200 and r.get_json()['data'].get('approval_required') is True, r.get_json()
        signatures.clear()
        r = _json(auth_client, 'post', f"/api/v2/approvals/{r.get_json()['data']['approval_id']}/approve",
                  {'comment': 'ok'})
        cert = _issued(app, cert_id)
        if issued:
            assert r.status_code == 200 and r.get_json()['data']['certificate_issued'] is True, r.get_json()
            _assert_conform(cert)
        else:
            assert cert is None and signatures == [], r.get_json()
            assert '4.2.2' in json.dumps(r.get_json()), r.get_json()
            # The approver sees each violation, as the direct route's problem lists them
            refusal = r.get_json()['data']['issue_refusal']
            assert refusal['type'] == 'urn:ucm:problem:cabf-refused', refusal
            assert 'cabf.internal_domain_name' in {v['code'] for v in refusal['details']['violations']}, refusal
    finally:
        _drop_policy(app, pid)


def test_an_approved_duration_the_operator_typed_is_refused_beyond_the_maximum(app, auth_client, create_ca,
                                                                              create_user, signatures, dv_template):
    """The approval replays the request as the direct route judged it: a typed 365 days is refused, not capped."""
    from tests.test_approval_on_sign_and_renew import _drop_policy, _json, _operator, _policy
    ca = _issuing_ca(app, auth_client, create_ca)
    pid = _policy(app, ca['id'], f'cabf-approval-days-{uuid.uuid4().hex[:6]}')
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com'])
    try:
        operator = _operator(app, create_user)
        r = _json(operator, 'post', f'/api/v2/csrs/{cert_id}/sign',
                  {'ca_id': ca['id'], 'validity_days': 365, 'template_id': dv_template})
        assert r.get_json()['data'].get('approval_required') is True, r.get_json()
        signatures.clear()
        r = _json(auth_client, 'post', f"/api/v2/approvals/{r.get_json()['data']['approval_id']}/approve",
                  {'comment': 'ok'})
        assert _issued(app, cert_id) is None and signatures == [], r.get_json()
        refusal = r.get_json()['data']['issue_refusal']
        assert 'cabf.validity_period' in {v['code'] for v in refusal['details']['violations']}, refusal
    finally:
        _drop_policy(app, pid)


def test_an_approved_renewal_with_a_typed_duration_is_judged_as_typed(app, auth_client, create_ca, create_user):
    from tests.test_approval_on_sign_and_renew import _drop_policy, _json, _operator, _policy
    ca = _issuing_ca(app, auth_client, create_ca)
    pid = _policy(app, ca['id'], f'cabf-approval-renew-{uuid.uuid4().hex[:6]}')
    cert_id = _signed_leaf(app, ca)
    try:
        r = _json(_operator(app, create_user), 'post', f'/api/v2/certificates/{cert_id}/renew',
                  {'validity_days': 365})
        assert r.get_json()['data'].get('approval_required') is True, r.get_json()
        r = _json(auth_client, 'post', f"/api/v2/approvals/{r.get_json()['data']['approval_id']}/approve",
                  {'comment': 'ok'})
        refusal = r.get_json()['data']['issue_refusal']
        assert 'cabf.validity_period' in {v['code'] for v in refusal['details']['violations']}, refusal
    finally:
        _drop_policy(app, pid)


# ---- BR 6.3.2: a configuration beyond the maximum is not saved; the preflight lists what issues ----

def test_d2_an_est_validity_beyond_the_maximum_is_not_saved_under_the_mode(app, auth_client, est_ca):
    from models.system_config import SystemConfig
    r = auth_client.patch('/api/v2/est/config', content_type=JSON, data=json.dumps({'validity_days': 365}))
    assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['message'], r.get_json()
    with app.app_context():
        assert SystemConfig.query.filter_by(key='est_validity_days').first().value == '30'
    assert auth_client.patch('/api/v2/est/config', content_type=JSON,
                             data=json.dumps({'validity_days': 199})).status_code == 200


def test_d2_an_acme_profile_beyond_the_maximum_is_not_saved_under_the_mode(app, auth_client, create_ca):
    from models.system_config import SystemConfig
    from services.acme import profiles as acme_profiles
    ca = _issuing_ca(app, auth_client, create_ca)
    with app.app_context():
        refid = db.session.get(CA, ca['id']).refid
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None)
                  for k in ('acme.issuing_ca_id', acme_profiles.CONFIG_KEY)}
    try:
        r = auth_client.patch('/api/v2/acme/settings', content_type=JSON, data=json.dumps({
            'issuing_ca_id': refid, 'profiles': {'long': {'validity_days': 300}}}))
        assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert getattr(SystemConfig.query.filter_by(key='acme.issuing_ca_id').first(), 'value', None) \
                == before['acme.issuing_ca_id']
        r = auth_client.patch('/api/v2/acme/settings', content_type=JSON, data=json.dumps({
            'issuing_ca_id': refid, 'profiles': {'short': {'validity_days': 90}}}))
        assert r.status_code == 200, r.get_json()
    finally:
        with app.app_context():
            for key, value in before.items():
                row = SystemConfig.query.filter_by(key=key).first()
                if row is not None:
                    if value is None:
                        db.session.delete(row)
                    else:
                        row.value = value
            db.session.commit()


def test_an_est_validity_is_judged_for_the_ca_of_each_label(app, auth_client, est_ca, create_ca):
    """A label is an EST CA as the default is (RFC 7030 3.2.2): its mode refuses the duration too."""
    from models.system_config import SystemConfig
    plain = create_ca(cn=f'Plain EST {uuid.uuid4().hex[:6]}')
    with app.app_context():
        plain_refid, mode_refid = db.session.get(CA, plain['id']).refid, db.session.get(CA, est_ca['id']).refid
        default = SystemConfig.query.filter_by(key='est_ca_refid').first()
        default.value = plain_refid
        labels = SystemConfig.query.filter_by(key='est_labels').first()
        saved_labels = labels.value if labels else None
        db.session.commit()
    try:
        r = auth_client.patch('/api/v2/est/config', content_type=JSON,
                              data=json.dumps({'validity_days': 365, 'labels': {'web': mode_refid}}))
        assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['message'], r.get_json()
        assert auth_client.patch('/api/v2/est/config', content_type=JSON, data=json.dumps(
            {'validity_days': 199, 'labels': {'web': mode_refid}})).status_code == 200
        r = auth_client.patch('/api/v2/est/config', content_type=JSON, data=json.dumps({'validity_days': 365}))
        assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['message'], r.get_json()
    finally:
        with app.app_context():
            row = SystemConfig.query.filter_by(key='est_labels').first()
            if row is not None:
                if saved_labels is None:
                    db.session.delete(row)
                else:
                    row.value = saved_labels
            db.session.commit()


def test_an_acme_profile_is_judged_for_any_ca_when_no_default_is_chosen(app, auth_client, create_ca):
    """Without a default ACME CA any CA may sign (_select_signing_ca): one in the mode refuses the profile."""
    from models.system_config import SystemConfig
    from services.acme import profiles as acme_profiles
    _issuing_ca(app, auth_client, create_ca)
    keys = ('acme.issuing_ca_id', acme_profiles.CONFIG_KEY)
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in keys}
        row = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
        if row is not None:
            row.value = ''
            db.session.commit()
    try:
        r = auth_client.patch('/api/v2/acme/settings', content_type=JSON, data=json.dumps({
            'profiles': {'long': {'validity_days': 300}}}))
        assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['message'], r.get_json()
    finally:
        with app.app_context():
            for key, value in before.items():
                row = SystemConfig.query.filter_by(key=key).first()
                if row is not None:
                    if value is None:
                        db.session.delete(row)
                    else:
                        row.value = value
            db.session.commit()


def test_the_preflight_lists_what_issues_and_counts_what_the_mode_would_refuse(app, auth_client, est_ca):
    """EST bound to the CA, and a certificate it signed out of the mode."""
    from cryptography.hazmat.primitives import serialization
    from services.cabf import lint as cabf_lint
    with app.app_context():
        row = db.session.get(CA, est_ca['id'])
        enabled = row.cabf_enabled_at
        row.cabf_mode, row.cabf_enabled_at = False, None
        db.session.commit()
    try:
        cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['printer.local'])
        _sign(app, est_ca, cert_id, validity_days=90)  # out of the mode: signed as before
        assert cabf_lint.lint(_issued(app, cert_id).public_bytes(serialization.Encoding.DER))[0]
        r = auth_client.get(f"/api/v2/cas/{est_ca['id']}/cabf-preflight")
        assert r.status_code == 200, r.get_json()
        data = r.get_json()['data']
        codes = {f['code'] for f in data['findings']}
        assert {'cabf.bound_est', 'cabf.bound_est_validity'} <= codes, codes
        counted = data['issued_before_activation']
        assert counted['nonconform'] >= 1 and cert_id in counted['nonconform_ids'], counted
    finally:
        with app.app_context():
            row = db.session.get(CA, est_ca['id'])
            row.cabf_mode, row.cabf_enabled_at = True, enabled
            db.session.commit()

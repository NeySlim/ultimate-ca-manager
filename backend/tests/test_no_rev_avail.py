"""noRevAvail (#477, RFC 9608): a leaf whose notBefore through notAfter spans at most 604 800 s
(BR 1.6.1) carries the extension instead of CRL and OCSP pointers, on every leaf builder; its
revocation is a local state no CRL lists; a CA may keep publishing revocation for such leaves."""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtendedKeyUsageOID, ExtensionOID, NameOID

from models import CA, Certificate, RevokedSerial, db
from utils.ca_pointer_extensions import (NO_REV_AVAIL_OID, ShortLivedMustStaple, apply_short_lived,
                                         short_lived_window)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users', 'drop_new_config_rows')

DAY = 86400
CDP = 'http://pki.example.test/crl/short.crl'
OCSP = 'http://pki.example.test/ocsp'
ISSUERS = 'http://pki.example.test/ca/short.cer'
# The six leaf builders; acme and est reach the first (the CSR trunk) as their protocols do
SITES = ['form', 'sign', 'approval', 'service', 'renew', 'scep', 'acme', 'est']


def _json(client, method, url, payload=None):
    return getattr(client, method)(url, data=json.dumps(payload or {}), content_type='application/json')


def _ext(cert, oid):
    try:
        return cert.extensions.get_extension_for_oid(oid)
    except x509.ExtensionNotFound:
        return None


def _access(cert):
    aia = _ext(cert, ExtensionOID.AUTHORITY_INFORMATION_ACCESS)
    return [(d.access_method, d.access_location.value) for d in aia.value] if aia else []


def _assert_unrevocable(cert):
    ext = _ext(cert, NO_REV_AVAIL_OID)
    assert ext is not None and ext.critical is False and ext.value.value == b'\x05\x00'
    assert _ext(cert, ExtensionOID.CRL_DISTRIBUTION_POINTS) is None
    assert _ext(cert, ExtensionOID.FRESHEST_CRL) is None
    assert _access(cert) == [(AuthorityInformationAccessOID.CA_ISSUERS, ISSUERS)]


def _assert_revocable(cert):
    assert _ext(cert, NO_REV_AVAIL_OID) is None
    assert [p.full_name[0].value for p in _ext(cert, ExtensionOID.CRL_DISTRIBUTION_POINTS).value] == [CDP]
    assert _access(cert) == [(AuthorityInformationAccessOID.OCSP, OCSP),
                             (AuthorityInformationAccessOID.CA_ISSUERS, ISSUERS)]


def _publishing_ca(app, create_ca, label, derogation=False):
    ca = create_ca(cn=f'{label} {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = row.ocsp_enabled = row.aia_ca_issuers_enabled = True
        row.set_cdp_urls([CDP])
        row.set_ocsp_urls([OCSP])
        row.set_aia_urls([ISSUERS])
        row.short_lived_revocation = derogation
        db.session.commit()
    return ca


def _row_cert(app, cert_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert_id).crt))


def _cn(site):
    return f'nra-{site}-{uuid.uuid4().hex[:8]}.example.test'


def _created(app, ca_id, days):
    from services.cert_service import CertificateService
    cn = _cn('svc')
    with app.app_context():
        row = CertificateService.create_certificate(
            descr=cn, caref=db.session.get(CA, ca_id).refid, dn={'CN': cn}, cert_type='server_cert',
            key_type='2048', validity_days=days, username='admin')
        db.session.commit()
        return row.id


def _issue_at(app, client, ca, site, days, **extra):
    """The id of the certificate the leaf builder of *site* issues for *days* days."""
    from tests.test_approval_on_sign_and_renew import _csr_row
    if site == 'form':
        cn = _cn(site)
        r = _json(client, 'post', '/api/v2/certificates',
                  {'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn], 'validity_days': days, **extra})
        assert r.status_code == 201, r.get_json()
        return r.get_json()['data']['id']
    if site == 'sign':
        csr_id = _csr_row(app, _cn(site))
        r = _json(client, 'post', f'/api/v2/csrs/{csr_id}/sign', {'ca_id': ca['id'], 'validity_days': days})
        assert r.status_code == 200, r.get_json()
        return csr_id
    if site == 'approval':
        from tests.test_approval_template_issuance import _issue_from_request
        _cert, (row_id, *_rest) = _issue_from_request(app, None, {
            'cn': _cn(site), 'ca_id': ca['id'], 'cert_type': 'server', 'validity_days': days})
        return row_id
    if site == 'service':
        return _created(app, ca['id'], days)
    if site == 'acme':
        from services.cert.service import CertificateService
        csr_id = _csr_row(app, _cn(site))
        with app.app_context():
            CertificateService.sign_csr(cert_id=csr_id, caref=db.session.get(CA, ca['id']).refid,
                                        validity_days=days, source='acme')
        return csr_id
    if site == 'est':
        from services.ca_service import CAService
        key = ec.generate_private_key(ec.SECP256R1())
        csr = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, _cn(site))]))
               .sign(key, hashes.SHA256()))
        with app.app_context():
            pem, _serial = CAService.sign_csr_from_crypto(db.session.get(CA, ca['id']), csr, validity_days=days,
                                                          source='est', cert_type='device_cert')
            db.session.commit()
            serial = x509.load_pem_x509_certificate(pem.encode()).serial_number
            return Certificate.query.filter_by(serial_number=str(serial)).one().id
    if site == 'mtls':
        r = _json(client, 'post', '/api/v2/mtls/certificates',
                  {'password': 'changeme123', 'ca_id': ca['id'], 'name': _cn(site)[:30], 'validity_days': days})
        assert r.status_code == 201, r.get_json()
        return r.get_json()['data']['certificate_id']
    if site == 'renew':
        cert_id = _created(app, ca['id'], 90)
        r = _json(client, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_days': days})
        assert r.status_code == 200, r.get_json()
        return cert_id
    from models.scep import SCEPRequest
    from services.scep.scep_service import SCEPService
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, _cn(site))]))
           .sign(key, hashes.SHA256()))
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        req = SCEPRequest(transaction_id=f'nra-{uuid.uuid4().hex[:8]}', ca_refid=row.refid,
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject=csr.subject.rfc4514_string())
        db.session.add(req)
        db.session.flush()
        refid = SCEPService(ca_refid=row.refid, auto_approve=True)._auto_approve_request(
            req, csr, validity_days=days)
        db.session.commit()
        return Certificate.query.filter_by(refid=refid).one().id


@pytest.fixture
def drop_new_mtls(app):
    from models.auth_certificate import AuthCertificate
    with app.app_context():
        floor = db.session.query(db.func.max(AuthCertificate.id)).scalar() or 0
    yield
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.id > floor).delete()
        db.session.commit()


def _builder(days, *extensions, seconds=None):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'nra.example.test')])
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(start)
               .not_valid_after(start + timedelta(seconds=seconds if seconds is not None else days * DAY)))
    builder = builder.add_extension(x509.CRLDistributionPoints([x509.DistributionPoint(
        [x509.UniformResourceIdentifier(CDP)], None, None, None)]), critical=False)
    builder = builder.add_extension(x509.AuthorityInformationAccess([
        x509.AccessDescription(AuthorityInformationAccessOID.OCSP, x509.UniformResourceIdentifier(OCSP)),
        x509.AccessDescription(AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(ISSUERS)),
    ]), critical=False)
    for value in extensions:
        builder = builder.add_extension(value, critical=False)
    return builder, key


def _signed(builder, key):
    return builder.sign(key, hashes.SHA256())


class TestTheFunction:
    def test_six_days_drop_the_pointers_and_add_the_extension_last(self):
        builder, key = _builder(6)
        cert = _signed(apply_short_lived(builder, None), key)
        _assert_unrevocable(cert)
        assert cert.extensions[-1].oid == NO_REV_AVAIL_OID

    def test_seven_days_are_left_as_they_were(self):
        builder, key = _builder(7)
        assert apply_short_lived(builder, None) is builder

    def test_the_threshold_counts_both_ends(self):
        start = datetime(2026, 12, 1)
        assert short_lived_window(start, start + timedelta(seconds=604799))
        assert not short_lived_window(start, start + timedelta(seconds=604800))

    def test_an_aia_with_only_ocsp_is_dropped(self):
        key = ec.generate_private_key(ec.SECP256R1())
        builder, _ = _builder(1)
        builder._extensions = [e for e in builder._extensions if e.oid != ExtensionOID.AUTHORITY_INFORMATION_ACCESS]
        builder = builder.add_extension(x509.AuthorityInformationAccess([x509.AccessDescription(
            AuthorityInformationAccessOID.OCSP, x509.UniformResourceIdentifier(OCSP))]), critical=False)
        cert = _signed(apply_short_lived(builder, None), key)
        assert _ext(cert, ExtensionOID.AUTHORITY_INFORMATION_ACCESS) is None
        assert _ext(cert, NO_REV_AVAIL_OID) is not None

    @pytest.mark.parametrize('value', [
        x509.BasicConstraints(ca=True, path_length=0),
        x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]),
        x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]),
        x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]),
        x509.ExtendedKeyUsage([x509.ObjectIdentifier('1.3.6.1.5.5.7.3.36')]),
        x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                      data_encipherment=False, key_agreement=False, key_cert_sign=False, crl_sign=False,
                      encipher_only=False, decipher_only=False),
        x509.UnrecognizedExtension(x509.ObjectIdentifier('1.3.6.1.5.5.7.1.3'), b'\x30\x00'),
    ], ids=['ca', 'timeStamping', 'codeSigning', 'emailProtection', 'documentSigning',
            'contentCommitment', 'qcStatements'])
    def test_a_ca_or_a_durable_signature_keeps_its_pointers(self, value):
        builder, key = _builder(1, value)
        assert _ext(_signed(apply_short_lived(builder, None), key), NO_REV_AVAIL_OID) is None
        assert apply_short_lived(builder, None) is builder

    def test_a_ca_that_publishes_for_short_lived_leaves_changes_nothing(self):
        builder, _ = _builder(1)
        assert apply_short_lived(builder, type('Ca', (), {'short_lived_revocation': True})()) is builder

    def test_must_staple_is_refused(self):
        builder, _ = _builder(1, x509.TLSFeature([x509.TLSFeatureType.status_request]))
        with pytest.raises(ShortLivedMustStaple):
            apply_short_lived(builder, None)

    def test_a_long_leaf_loses_a_stray_extension(self):
        stray = x509.UnrecognizedExtension(NO_REV_AVAIL_OID, b'\x05\x00')
        builder, key = _builder(30, stray)
        assert _ext(_signed(apply_short_lived(builder, None), key), NO_REV_AVAIL_OID) is None

    def test_the_ct_pre_certificate_carries_what_the_leaf_carries(self, monkeypatch):
        from utils import ct_client
        seen = []
        monkeypatch.setattr(ct_client, 'collect_precert_scts', lambda chain, urls=None: seen.append(chain) or [])
        builder, key = _builder(1)
        leaf = _signed(apply_short_lived(builder, None), key)
        ct_client.embed_scts_in_certificate(leaf, leaf, key, ['http://ct.example.test'])
        precert = x509.load_pem_x509_certificate(seen[0][0].encode())
        _assert_unrevocable(precert)


@pytest.mark.usefixtures('drop_new_mtls')
class TestEveryLeafBuilder:
    @pytest.mark.parametrize('site', SITES)
    def test_six_days_carry_no_revocation_pointer(self, app, auth_client, create_ca, site):
        ca = _publishing_ca(app, create_ca, f'NRA six {site}')
        cert_id = _issue_at(app, auth_client, ca, site, 6)
        _assert_unrevocable(_row_cert(app, cert_id))
        with app.app_context():
            assert db.session.get(Certificate, cert_id).no_rev_avail is True

    @pytest.mark.parametrize('site', SITES)
    def test_seven_days_are_issued_as_before(self, app, auth_client, create_ca, site):
        ca = _publishing_ca(app, create_ca, f'NRA seven {site}')
        seven = _row_cert(app, _issue_at(app, auth_client, ca, site, 7))
        thirty = _row_cert(app, _issue_at(app, auth_client, ca, site, 30))
        _assert_revocable(seven)
        assert [e.oid for e in seven.extensions] == [e.oid for e in thirty.extensions]

    @pytest.mark.parametrize('site', SITES)
    def test_a_ca_in_derogation_keeps_the_pointers_of_six_days(self, app, auth_client, create_ca, site):
        ca = _publishing_ca(app, create_ca, f'NRA derogation {site}', derogation=True)
        cert_id = _issue_at(app, auth_client, ca, site, 6)
        _assert_revocable(_row_cert(app, cert_id))
        with app.app_context():
            assert db.session.get(Certificate, cert_id).no_rev_avail is False

    def test_a_code_signing_certificate_of_six_days_keeps_its_pointers(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA code signing')
        _assert_revocable(_row_cert(app, _issue_at(app, auth_client, ca, 'form', 6, cert_type='code_signing')))

    def test_an_mtls_enrolment_signs_with_non_repudiation_and_keeps_its_pointers(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA mTLS enrolment')
        cert = _row_cert(app, _issue_at(app, auth_client, ca, 'mtls', 6))
        assert cert.extensions.get_extension_for_class(x509.KeyUsage).value.content_commitment is True
        _assert_revocable(cert)

    def test_a_three_day_intermediate_ca_gets_no_extension(self, app, create_ca):
        from services.hsm.ca_key_loader import get_ca_signing_key
        from services.trust_store.trust_store_service import TrustStoreService
        ca = _publishing_ca(app, create_ca, 'NRA parent')
        key = ec.generate_private_key(ec.SECP256R1())
        csr = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'NRA sub CA')]))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .sign(key, hashes.SHA256()))
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            pem = TrustStoreService.sign_csr(
                csr_pem=csr.public_bytes(serialization.Encoding.PEM),
                ca_cert=x509.load_pem_x509_certificate(base64.b64decode(row.crt)),
                ca_private_key=get_ca_signing_key(row), validity_days=3, cert_type='intermediate_ca',
                cdp_urls=[CDP], ocsp_urls=[OCSP], aia_ca_issuers_urls=[ISSUERS],
                policy_scope={'ca_id': row.id, 'template_id': None, 'digest_explicit': False})
        sub = x509.load_pem_x509_certificate(pem)
        assert sub.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is True
        _assert_revocable(sub)

    def test_a_sub_ca_request_asking_for_it_does_not_get_it(self, app, create_ca):
        """RFC 9608 section 2: MUST NOT be present in CA public key certificates."""
        from services.hsm.ca_key_loader import get_ca_signing_key
        from services.trust_store.trust_store_service import TrustStoreService
        ca = _publishing_ca(app, create_ca, 'NRA parent asked')
        key = ec.generate_private_key(ec.SECP256R1())
        csr = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'NRA sub CA asked')]))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .add_extension(x509.UnrecognizedExtension(NO_REV_AVAIL_OID, b'\x05\x00'), critical=False)
               .sign(key, hashes.SHA256()))
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            pem = TrustStoreService.sign_csr(
                csr_pem=csr.public_bytes(serialization.Encoding.PEM),
                ca_cert=x509.load_pem_x509_certificate(base64.b64decode(row.crt)),
                ca_private_key=get_ca_signing_key(row), validity_days=30, cert_type='intermediate_ca',
                cdp_urls=[CDP], ocsp_urls=[OCSP], aia_ca_issuers_urls=[ISSUERS],
                policy_scope={'ca_id': row.id, 'template_id': None, 'digest_explicit': False})
        sub = x509.load_pem_x509_certificate(pem)
        assert sub.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is True
        assert _ext(sub, NO_REV_AVAIL_OID) is None


class TestRenewal:
    def test_a_short_original_renewed_for_thirty_days_gets_its_pointers_back(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA renew back')
        cert_id = _created(app, ca['id'], 6)
        _assert_unrevocable(_row_cert(app, cert_id))
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_days': 30})
        assert r.status_code == 200, r.get_json()
        _assert_revocable(_row_cert(app, cert_id))
        with app.app_context():
            assert db.session.get(Certificate, cert_id).no_rev_avail is False

    def test_a_long_original_renewed_for_six_days_loses_them(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA renew short')
        cert_id = _created(app, ca['id'], 30)
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_days': 6})
        assert r.status_code == 200, r.get_json()
        _assert_unrevocable(_row_cert(app, cert_id))
        with app.app_context():
            assert db.session.get(Certificate, cert_id).no_rev_avail is True

    def test_the_short_serial_it_replaces_is_never_put_on_a_crl(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA renew superseded')
        cert_id = _created(app, ca['id'], 6)
        old_serial = _row_cert(app, cert_id).serial_number
        signed = _crl_count(app, ca['id'])
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_days': 6})
        assert r.status_code == 200, r.get_json()
        assert _crl_count(app, ca['id']) == signed  # nothing new to publish
        with app.app_context():
            assert RevokedSerial.query.filter_by(caref=db.session.get(CA, ca['id']).refid).count() == 0
        assert old_serial not in _crl_serials(app, ca['id'])


def _crl_count(app, ca_id):
    from models.crl import CRLMetadata
    with app.app_context():
        return CRLMetadata.query.filter_by(ca_id=ca_id).count()


def _crl_serials(app, ca_id, delta=False):
    from services.crl_service import CRLService
    with app.app_context():
        meta = (CRLService.generate_delta_crl if delta else CRLService.generate_crl)(ca_id)
        return [entry.serial_number for entry in x509.load_pem_x509_crl(meta.crl_pem.encode())]


def _revoke(client, cert_id):
    r = _json(client, 'post', f'/api/v2/certificates/{cert_id}/revoke', {'reason': 'keyCompromise'})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.mark.usefixtures('drop_new_mtls')
class TestLocalRevocation:
    def _ca(self, app, create_ca, label):
        ca = _publishing_ca(app, create_ca, label)
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            row.delta_crl_enabled = True
            db.session.commit()
        return ca

    def test_a_short_certificate_revoked_stays_off_the_crl_and_its_delta(self, app, auth_client, create_ca):
        ca = self._ca(app, create_ca, 'NRA revoked')
        short_id = _created(app, ca['id'], 6)
        long_id = _created(app, ca['id'], 30)
        _revoke(auth_client, long_id)  # signs the base CRL the delta follows
        signed = _crl_count(app, ca['id'])
        answer = _revoke(auth_client, short_id)
        assert _crl_count(app, ca['id']) == signed  # nothing new to publish
        assert answer['data']['revoked'] is True and answer['data']['no_rev_avail'] is True
        assert 'no CRL lists' in answer['message'] and 'OCSP responder answers revoked' in answer['message']
        short, long_ = (_row_cert(app, i).serial_number for i in (short_id, long_id))
        delta, full = _crl_serials(app, ca['id'], delta=True), _crl_serials(app, ca['id'])
        assert long_ in full
        assert short not in full and short not in delta
        with app.app_context():
            row = db.session.get(Certificate, short_id)
            assert row.revoked is True and row.revoke_reason == 'keyCompromise'
            assert RevokedSerial.query.filter_by(certificate_id=short_id).count() == 0
        detail = auth_client.get(f'/api/v2/certificates/{short_id}').get_json()['data']
        assert detail['revoked'] is True and detail['revocation_published'] is False
        assert detail['ocsp_answers_revocation'] is True
        # The responder of a CA UCM signs for answers revoked: not a revocation that may be lifted
        assert detail['local_revocation_lift'] is None
        assert auth_client.get(f'/api/v2/certificates/{long_id}').get_json()['data']['revocation_published'] is True

    def test_a_row_renewed_long_meanwhile_is_recorded(self, app, create_ca, monkeypatch):
        """noRevAvail is read under the row's lock: a long certificate written in place since is
        recorded for the CRL, never revoked without a record."""
        from sqlalchemy import text
        import services.cert.mixins.lifecycle as lifecycle
        from services.cert_service import CertificateService
        ca = self._ca(app, create_ca, 'NRA raced')
        short_id = _created(app, ca['id'], 6)
        original = lifecycle.deadlock_savepoint

        def renewed_meanwhile():
            db.session.execute(text('UPDATE certificates SET no_rev_avail = :f WHERE id = :i'),
                               {'f': False, 'i': short_id})
            return original()
        monkeypatch.setattr(lifecycle, 'deadlock_savepoint', renewed_meanwhile)
        with app.app_context():
            CertificateService.revoke_certificate(short_id, reason='keyCompromise', username='admin')
            db.session.commit()
            assert RevokedSerial.query.filter_by(certificate_id=short_id).count() == 1

    def test_a_record_left_for_it_is_not_listed_either(self, app, create_ca):
        from services.crl.query import CRLQueryMixin
        ca = self._ca(app, create_ca, 'NRA stray record')
        short_id = _created(app, ca['id'], 6)
        with app.app_context():
            row = db.session.get(Certificate, short_id)
            db.session.add(RevokedSerial(caref=row.caref, serial_number=row.serial_number, certificate_id=row.id,
                                         revoked_at=datetime.utcnow(), revoke_reason='keyCompromise',
                                         valid_to=datetime.utcnow() + timedelta(days=6)))
            db.session.commit()
            assert CRLQueryMixin.get_revoked_certificates(ca['id']) == []

    def test_an_acme_client_renewal_records_no_replaced_short_serial(self, app, create_ca):
        from types import SimpleNamespace
        from services.acme_renewal_service import _record_replaced_serial
        ca = self._ca(app, create_ca, 'NRA ACME replaced')
        ids = {days: _created(app, ca['id'], days) for days in (6, 30)}
        with app.app_context():
            for cert_id in ids.values():
                row = db.session.get(Certificate, cert_id)
                _record_replaced_serial(SimpleNamespace(
                    id=row.id, pem=base64.b64decode(row.crt), serial=row.serial_number, valid_to=row.valid_to,
                    caref=row.caref, revoked=False, revoke_reason=None))
            recorded = {r.certificate_id for r in RevokedSerial.query.filter_by(caref=row.caref)}
        assert recorded == {ids[30]}

    def test_under_a_ca_ucm_signs_for_the_lift_is_refused(self, app, auth_client, create_ca):
        """Its OCSP responder may have answered revoked: only a certificateHold is ever lifted
        (RFC 6960 section 2.2, RFC 5280 section 5.3.1)."""
        from services.ocsp_service import OCSPService
        ca = self._ca(app, create_ca, 'NRA lift refused')
        short_id = _created(app, ca['id'], 6)
        _revoke(auth_client, short_id)
        r = _json(auth_client, 'post', f'/api/v2/certificates/{short_id}/lift-local-revocation',
                  {'confirm': True})
        assert r.status_code == 409, r.get_json()
        assert 'OCSP responder answers revoked' in r.get_json()['message']
        with app.app_context():
            assert db.session.get(Certificate, short_id).revoked is True
            assert OCSPService._status_for_serial(db.session.get(CA, ca['id']),
                                                  _row_cert(app, short_id).serial_number)[1] == 'revoked'

    def test_its_deletion_is_refused_as_its_lift_is(self, app, auth_client, create_ca):
        """No record survives the row: deleting it would turn the responder's revoked to unknown."""
        from services.ocsp_service import OCSPService
        ca = self._ca(app, create_ca, 'NRA delete refused')
        short_id = _created(app, ca['id'], 6)
        _revoke(auth_client, short_id)
        r = _json(auth_client, 'post', '/api/v2/certificates/bulk/delete', {'ids': [short_id]})
        assert r.get_json()['data']['success'] == [], r.get_json()
        r = auth_client.delete(f'/api/v2/certificates/{short_id}')
        assert r.status_code == 409, r.get_json()
        assert 'OCSP responder answers revoked' in r.get_json()['message']
        with app.app_context():
            assert OCSPService._status_for_serial(db.session.get(CA, ca['id']),
                                                  _row_cert(app, short_id).serial_number)[1] == 'revoked'

    def test_its_local_revocation_may_be_lifted(self, app, auth_client, create_ca):
        """Under a CA UCM signs nothing for, no CRL and no OCSP answer carries it."""
        ca = self._ca(app, create_ca, 'NRA lift')
        short_id = _created(app, ca['id'], 6)
        with app.app_context():
            db.session.get(CA, ca['id']).prv = None
            db.session.commit()
        _revoke(auth_client, short_id)
        detail = auth_client.get(f'/api/v2/certificates/{short_id}').get_json()['data']
        assert detail['local_revocation_lift'] == 'local' and detail['ocsp_answers_revocation'] is False
        r = _json(auth_client, 'post', f'/api/v2/certificates/{short_id}/lift-local-revocation',
                  {'confirm': True})
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert db.session.get(Certificate, short_id).revoked is False

    def test_the_responder_answers_revoked_when_asked_all_the_same(self, app, auth_client, create_ca):
        from services.ocsp_service import OCSPService
        ca = self._ca(app, create_ca, 'NRA responder')
        short_id = _created(app, ca['id'], 6)
        _revoke(auth_client, short_id)
        with app.app_context():
            assert OCSPService._status_for_serial(db.session.get(CA, ca['id']),
                                                  _row_cert(app, short_id).serial_number)[1] == 'revoked'

    def test_its_mtls_login_is_refused(self, app, auth_client, create_ca):
        from services.certificate_parser import CertificateParser
        from services.mtls_auth_service import MTLSAuthService
        ca = self._ca(app, create_ca, 'NRA mTLS')
        cn = _cn('mtls-login')
        r = _json(auth_client, 'post', '/api/v2/certificates',
                  {'cn': cn, 'ca_id': ca['id'], 'cert_type': 'client', 'validity_days': 6})
        assert r.status_code == 201, r.get_json()
        cert_id = r.get_json()['data']['id']
        cert = _row_cert(app, cert_id)
        assert _ext(cert, NO_REV_AVAIL_OID) is not None
        r = _json(auth_client, 'post', '/api/v2/users/1/mtls/certificates', {
            'mode': 'import', 'name': cn[:30], 'password': 'changeme123',
            'pem': cert.public_bytes(serialization.Encoding.PEM).decode()})
        assert r.status_code == 201, r.get_json()
        with app.app_context():
            assert MTLSAuthService.authenticate_certificate(CertificateParser.extract_certificate_info(cert))[0]
        _revoke(auth_client, cert_id)
        with app.app_context():
            user, _, err = MTLSAuthService.authenticate_certificate(CertificateParser.extract_certificate_info(cert))
        assert user is None and err == 'Certificate has been revoked'


class TestMustStaple:
    def test_refused_on_six_days(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA staple')
        cn = _cn('staple')
        r = _json(auth_client, 'post', '/api/v2/certificates', {
            'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn], 'validity_days': 6, 'ocsp_must_staple': True})
        assert r.status_code == 400 and 'Must-Staple' in r.get_json()['message'], r.get_json()

    def test_issued_on_seven_days_and_under_a_derogation(self, app, auth_client, create_ca):
        for ca, days in ((_publishing_ca(app, create_ca, 'NRA staple seven'), 7),
                         (_publishing_ca(app, create_ca, 'NRA staple derogation', derogation=True), 6)):
            cert = _row_cert(app, _issue_at(app, auth_client, ca, 'form', days, ocsp_must_staple=True))
            assert _ext(cert, ExtensionOID.TLS_FEATURE) is not None

    def test_refused_at_the_approval(self, app, create_ca):
        from tests.test_approval_template_issuance import _issue_from_request
        ca = _publishing_ca(app, create_ca, 'NRA staple approval')
        with pytest.raises(ValueError, match='Must-Staple'):
            _issue_from_request(app, None, {'cn': _cn('staple-approval'), 'ca_id': ca['id'], 'cert_type': 'server',
                                            'validity_days': 6, 'ocsp_must_staple': True})

    def test_refused_at_the_renewal(self, app, auth_client, create_ca):
        from services.cert_service import CertificateService
        ca = _publishing_ca(app, create_ca, 'NRA staple renewal')
        cn = _cn('staple-renew')
        with app.app_context():
            row = CertificateService.create_certificate(
                descr=cn, caref=db.session.get(CA, ca['id']).refid, dn={'CN': cn}, cert_type='server_cert',
                key_type='2048', validity_days=30, username='admin', ocsp_must_staple=True)
            db.session.commit()
            cert_id = row.id
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_days': 6})
        assert r.status_code == 400 and 'Must-Staple' in r.get_json()['message'], r.get_json()


def _foreign_pem(days, no_rev_avail=True):
    key = ec.generate_private_key(ec.SECP256R1())
    cn = _cn('import')
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now)
               .not_valid_after(now + timedelta(days=days)))
    if no_rev_avail:
        builder = builder.add_extension(x509.UnrecognizedExtension(NO_REV_AVAIL_OID, b'\x05\x00'), critical=False)
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


class TestTheStoredFlag:
    def test_an_import_sets_it_and_the_detail_names_the_extension(self, app, auth_client):
        pem = _foreign_pem(2)
        cn = x509.load_pem_x509_certificate(pem.encode()).subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
        r = auth_client.post('/api/v2/certificates/import', data={'pem_content': pem},
                             content_type='multipart/form-data')
        assert r.status_code in (200, 201), r.get_json()
        cert_id = r.get_json()['data']['id']
        with app.app_context():
            assert db.session.get(Certificate, cert_id).no_rev_avail is True
        detail = auth_client.get(f'/api/v2/certificates/{cert_id}').get_json()['data']
        assert detail['no_rev_avail'] is True
        named = [e for e in detail['extensions']['other_extensions'] if e['oid'] == '2.5.29.56']
        assert named and named[0]['name'] == 'noRevAvail' and named[0]['critical'] is False
        items = auth_client.get(f'/api/v2/certificates?search={cn}').get_json()['data']
        assert [i['no_rev_avail'] for i in items if i['id'] == cert_id] == [True]

    def test_a_valid_one_is_deleted_without_revocation(self, app, auth_client, create_ca):
        ca = _publishing_ca(app, create_ca, 'NRA delete')
        short_id, long_id = _created(app, ca['id'], 6), _created(app, ca['id'], 30)
        assert auth_client.delete(f'/api/v2/certificates/{long_id}').status_code == 409
        assert auth_client.delete(f'/api/v2/certificates/{short_id}').status_code in (200, 204)

    def test_it_follows_the_certificate(self, app):
        with app.app_context():
            row = Certificate(refid=str(uuid.uuid4()), descr='nra-follow', source='manual',
                              crt=base64.b64encode(_foreign_pem(2).encode()).decode())
            assert row.no_rev_avail is True
            row.crt = base64.b64encode(_foreign_pem(2, no_rev_avail=False).encode()).decode()
            assert row.no_rev_avail is False
            row.crt = base64.b64encode(_foreign_pem(2).encode()).decode()
            row.crt = None  # without a certificate the row says nothing of it
            assert row.no_rev_avail is False

    def test_a_backup_leaves_it_to_the_certificate(self):
        from services.backup.manifest import SECTIONS
        assert 'no_rev_avail' in SECTIONS['certificates'].exclude

    def test_the_trust_store_parser_names_it(self):
        from services.trust_store.parsing_mixin import ParsingMixin
        details = ParsingMixin.parse_certificate_details(_foreign_pem(2).encode())
        assert details['extensions']['noRevAvail'] == {'critical': False, 'oid': '2.5.29.56',
                                                       'display_name': 'No revocation available'}

    def test_a_custom_extension_cannot_set_it(self):
        from utils.custom_extensions import validate_custom_extensions
        entries, err = validate_custom_extensions([{'oid': '2.5.29.56', 'value': '0500'}])
        assert entries is None and '2.5.29.56 is the noRevAvail extension' in err


class TestTheCaSetting:
    def test_read_and_written_by_the_api(self, app, auth_client, create_ca):
        ca = create_ca(cn=f'NRA setting {uuid.uuid4().hex[:6]}')
        assert ca['short_lived_revocation'] is False
        r = _json(auth_client, 'patch', f'/api/v2/cas/{ca["id"]}', {'short_lived_revocation': True})
        assert r.status_code == 200, r.get_json()
        assert auth_client.get(f'/api/v2/cas/{ca["id"]}').get_json()['data']['short_lived_revocation'] is True
        r = _json(auth_client, 'patch', f'/api/v2/cas/{ca["id"]}', {'shortLivedRevocation': False})
        assert r.status_code == 200
        with app.app_context():
            assert db.session.get(CA, ca['id']).short_lived_revocation is False

    def test_only_a_boolean(self, auth_client, create_ca):
        ca = create_ca(cn=f'NRA setting bool {uuid.uuid4().hex[:6]}')
        r = _json(auth_client, 'patch', f'/api/v2/cas/{ca["id"]}', {'short_lived_revocation': 'yes'})
        assert r.status_code == 400 and 'shortLivedRevocation' in r.get_json()['message']

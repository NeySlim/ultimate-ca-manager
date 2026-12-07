"""The RA certificate of a SCEP profile (#481): issued by the profile's CA on first use with
digitalSignature and keyEncipherment and the Certificate Request Agent EKU, replaced near its
end, when the CA certificate changes or when revoked, the replaced one kept as `previous` for
decryption; revoked with its profile; one current pointer whatever the concurrency."""
import base64
import datetime
import threading
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, ObjectIdentifier

from models import CA, AuditLog, Certificate, db
from models.scep import ScepProfile
from models.scep_ra_cert import ScepRaCert
from services.scep import ra_cert
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

AGENT = ObjectIdentifier('1.3.6.1.4.1.311.20.2.1')


@pytest.fixture(scope='module')
def ca_id(create_ca):
    return create_ca(cn='SCEP RA root')['id']


@pytest.fixture
def profile_id(app, ca_id):
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        tag = uuid.uuid4().hex[:8]
        profile = ScepProfile(name=f'ra-{tag}', url_slug=f'ra-{tag}', ca_refid=ca.refid,
                              ra_enabled=True)
        db.session.add(profile)
        db.session.commit()
        pid = profile.id
        db.session.remove()
    return pid


def _ca_cert(ca_id):
    return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))


def _ra(profile_id, **kwargs):
    return ra_cert.ra_for_profile(db.session.get(ScepProfile, profile_id), **kwargs)


def _link(profile_id, role='current'):
    return ScepRaCert.query.filter_by(profile_id=profile_id, role=role).one_or_none()


def _row(profile_id, role='current'):
    return db.session.get(Certificate, _link(profile_id, role).certificate_id)


def _near_end(profile_id, days=10):
    row = _row(profile_id)
    row.valid_to = utc_now() + datetime.timedelta(days=days)
    db.session.commit()
    return row.id


def _audits(profile_id, action):
    return AuditLog.query.filter_by(action=action, resource_type='scep',
                                    resource_id=str(profile_id)).all()


class TestTheCertificate:

    def test_issued_on_first_use_with_the_ra_extensions(self, app, ca_id, profile_id):
        with app.app_context():
            assert _link(profile_id) is None
            key, cert = _ra(profile_id)
            ca_cert = _ca_cert(ca_id)
            cert.verify_directly_issued_by(ca_cert)
            usage = cert.extensions.get_extension_for_class(x509.KeyUsage)
            assert usage.critical
            assert {name for name in ('digital_signature', 'content_commitment', 'key_encipherment',
                                      'data_encipherment', 'key_agreement', 'key_cert_sign', 'crl_sign')
                    if getattr(usage.value, name)} == {'digital_signature', 'key_encipherment'}
            eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage)
            assert list(eku.value) == [AGENT] and not eku.critical
            assert ExtendedKeyUsageOID.SERVER_AUTH not in eku.value
            basic = cert.extensions.get_extension_for_class(x509.BasicConstraints)
            assert basic.critical and basic.value.ca is False
            assert isinstance(key, rsa.RSAPrivateKey) and key.key_size == 3072
            assert key.public_key().public_numbers() == cert.public_key().public_numbers()
            profile = db.session.get(ScepProfile, profile_id)
            assert cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == \
                f'SCEP RA {profile.name}'
            assert cert.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME) == \
                ca_cert.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
            lifetime = cert.not_valid_after_utc - cert.not_valid_before_utc
            assert datetime.timedelta(days=364) < lifetime <= datetime.timedelta(days=366)
            assert cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value \
                .key_identifier == ca_cert.extensions.get_extension_for_class(
                    x509.SubjectKeyIdentifier).value.digest
            link, row = _link(profile_id), _row(profile_id)
            assert row.source == 'scep_ra' and row.caref == db.session.get(CA, ca_id).refid
            assert link.serial_number == row.serial_number == str(cert.serial_number)
            assert not row.revoked and not row.archived
            (entry,) = _audits(profile_id, 'scep_ra.issued')
            assert entry.username == 'system:scep-ra' and entry.success

    def test_it_carries_the_cdp_and_aia_of_its_ca(self, app, ca_id, profile_id):
        fields = ('cdp_enabled', 'cdp_url', 'ocsp_enabled', 'ocsp_url',
                  'aia_ca_issuers_enabled', 'aia_ca_issuers_url')
        with app.app_context():
            ca = db.session.get(CA, ca_id)
            kept = {f: getattr(ca, f) for f in fields}
            ca.cdp_enabled = ca.ocsp_enabled = ca.aia_ca_issuers_enabled = True
            ca.set_cdp_urls(['http://pki.example.test/crl/{ca_refid}.crl'])
            ca.set_ocsp_urls(['http://pki.example.test/ocsp'])
            ca.set_aia_urls(['http://pki.example.test/ca/{ca_refid}.crt'])
            db.session.commit()
            try:
                cert = _ra(profile_id)[1]
            finally:
                ca = db.session.get(CA, ca_id)
                for f, v in kept.items():
                    setattr(ca, f, v)
                db.session.commit()
            (point,) = cert.extensions.get_extension_for_class(x509.CRLDistributionPoints).value
            assert point.full_name[0].value == f'http://pki.example.test/crl/{ca.url_ref}.crl'
            aia = {(d.access_method._name, d.access_location.value) for d in
                   cert.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value}
            assert aia == {('OCSP', 'http://pki.example.test/ocsp'),
                           ('caIssuers', f'http://pki.example.test/ca/{ca.url_ref}.crt')}

    def test_the_key_is_encrypted_at_rest(self, app, profile_id, encryption_enabled):
        with app.app_context():
            key, cert = _ra(profile_id)
            stored = _row(profile_id).prv
            assert encryption_enabled.key_encryption.is_encrypted(stored)
            assert ra_cert._load(_row(profile_id))[1] == cert
            db.session.remove()

    def test_reused_while_it_serves(self, app, profile_id):
        with app.app_context():
            first = _ra(profile_id)[1]
            assert _ra(profile_id)[1] == first
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 1


class TestRotation:

    def _rotated(self, profile_id, first):
        second = _ra(profile_id)[1]
        assert second.serial_number != first.serial_number
        previous = _link(profile_id, 'previous')
        assert previous is not None and previous.serial_number == str(first.serial_number)
        assert _link(profile_id).serial_number == str(second.serial_number)
        return second

    def test_less_than_30_days_before_its_end(self, app, profile_id):
        with app.app_context():
            first_key, first = _ra(profile_id)
            old_id = _near_end(profile_id)
            second = self._rotated(profile_id, first)
            old = db.session.get(Certificate, old_id)
            assert old.archived is True and not old.revoked
            new_key = ra_cert._load(_row(profile_id))[0]
            assert new_key.public_key().public_numbers() != first_key.public_key().public_numbers()
            assert _row(profile_id).valid_to - utc_now() > datetime.timedelta(days=300)
            (entry,) = _audits(profile_id, 'scep_ra.rotated')
            assert 'less than 30 days remain' in entry.details and entry.username == 'system:scep-ra'
            assert second != first

    def test_when_the_ca_certificate_changed(self, app, ca_id, profile_id):
        with app.app_context():
            first = _ra(profile_id)[1]
            link = _link(profile_id)
            link.issuer_fingerprint = '0' * 64
            db.session.commit()
            self._rotated(profile_id, first)
            assert _link(profile_id).issuer_fingerprint == ra_cert._fingerprint(_ca_cert(ca_id))
            assert 'the CA certificate changed' in _audits(profile_id, 'scep_ra.rotated')[0].details

    def test_when_revoked(self, app, profile_id):
        from services.cert_service import CertificateService
        with app.app_context():
            first = _ra(profile_id)[1]
            CertificateService.revoke_certificate(_row(profile_id).id, reason='keyCompromise',
                                                  username='admin')
            self._rotated(profile_id, first)
            assert 'it was revoked' in _audits(profile_id, 'scep_ra.rotated')[0].details

    def test_when_its_key_cannot_be_read(self, app, profile_id):
        with app.app_context():
            first = _ra(profile_id)[1]
            row = _row(profile_id)
            row.prv = 'ENC:not-a-fernet-token'
            db.session.commit()
            self._rotated(profile_id, first)

    @pytest.mark.parametrize('field, shift, said', [
        ('valid_to', -1, 'it has expired'),
        ('valid_from', 1, 'it is not yet valid'),
    ])
    def test_out_of_its_validity_says_so(self, app, profile_id, field, shift, said):
        with app.app_context():
            first = _ra(profile_id)[1]
            row = _row(profile_id)
            setattr(row, field, utc_now() + datetime.timedelta(minutes=shift))
            db.session.commit()
            self._rotated(profile_id, first)
            assert said in _audits(profile_id, 'scep_ra.rotated')[0].details

    def test_a_second_rotation_keeps_only_the_last_previous(self, app, profile_id):
        with app.app_context():
            first = _ra(profile_id)[1]
            _near_end(profile_id)
            second = _ra(profile_id)[1]
            _near_end(profile_id)
            third = self._rotated(profile_id, second)
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 2
            assert {third.serial_number, second.serial_number} == {
                int(link.serial_number) for link in ScepRaCert.query.filter_by(profile_id=profile_id)}
            assert first.serial_number not in {third.serial_number, second.serial_number}

    def test_a_second_rotation_revokes_the_ra_it_drops(self, app, profile_id):
        with app.app_context():
            _ra(profile_id)
            first_id = _row(profile_id).id
            _near_end(profile_id)
            _ra(profile_id)
            assert not db.session.get(Certificate, first_id).revoked
            _ra(profile_id, force=True, username='alice')
            first = db.session.get(Certificate, first_id, populate_existing=True)
            assert first.revoked and first.revoke_reason == 'superseded'
            assert not _row(profile_id, 'previous').revoked and not _row(profile_id).revoked

    def test_forced_rotation_is_audited_under_its_requester(self, app, profile_id):
        with app.app_context():
            first = _ra(profile_id)[1]
            second = _ra(profile_id, force=True, username='alice')[1]
            assert second.serial_number != first.serial_number
            (entry,) = _audits(profile_id, 'scep_ra.rotate_now')
            assert entry.username == 'alice' and 'rotation requested' in entry.details

    def test_issue_then_rotation_each_tell_the_bus(self, app, profile_id, monkeypatch):
        from services.events import event_bus
        seen = []
        monkeypatch.setattr(event_bus, 'emit', lambda t, p, ref=None, meta=None: seen.append((t, p)))
        with app.app_context():
            _ra(profile_id)
            first_id = _row(profile_id).id
            _near_end(profile_id)
            _ra(profile_id)
            second_id = _row(profile_id).id
        assert [(t, p['certificate']['id']) for t, p in seen if t.startswith('certificate.')] == [
            ('certificate.issued', first_id), ('certificate.renewed', second_id)]

    def test_counted_as_an_issuance_of_the_ca(self, app, ca_id, profile_id):
        with app.app_context():
            before = db.session.get(CA, ca_id).serial or 0
            _ra(profile_id)
            assert (db.session.get(CA, ca_id, populate_existing=True).serial or 0) == before + 1


class TestFailures:

    def test_a_failed_rotation_keeps_the_valid_ra_serving(self, app, profile_id):
        with app.app_context():
            first = _ra(profile_id)[1]
            _near_end(profile_id)
            with patch.object(ra_cert, '_issue', side_effect=ValueError('CA offline')):
                assert _ra(profile_id)[1] == first
            (entry,) = _audits(profile_id, 'scep_ra.rotated')
            assert not entry.success and 'CA offline' in entry.details
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 1

    def test_a_revoked_ra_is_never_served_when_no_other_can_be_issued(self, app, profile_id):
        from services.cert_service import CertificateService
        with app.app_context():
            _ra(profile_id)
            CertificateService.revoke_certificate(_row(profile_id).id, reason='keyCompromise',
                                                  username='admin')
            with patch.object(ra_cert, '_issue', side_effect=ValueError('CA offline')):
                with pytest.raises(ra_cert.RaUnavailable, match='CA offline'):
                    _ra(profile_id)

    def test_a_failed_first_issuance_writes_no_ra(self, app, profile_id):
        with app.app_context():
            with patch.object(ra_cert, '_issue', side_effect=ValueError('CA offline')):
                with pytest.raises(ra_cert.RaUnavailable):
                    _ra(profile_id)
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 0
            assert not _audits(profile_id, 'scep_ra.issued')[0].success

    def test_a_failed_forced_rotation_is_said(self, app, profile_id):
        with app.app_context():
            _ra(profile_id)
            with patch.object(ra_cert, '_issue', side_effect=ValueError('CA offline')):
                with pytest.raises(ra_cert.RaUnavailable):
                    _ra(profile_id, force=True, username='alice')

    @pytest.fixture
    def offline_ca(self, app, ca_id):
        with app.app_context():
            db.session.get(CA, ca_id).offline = True
            db.session.commit()
        yield
        with app.app_context():
            db.session.get(CA, ca_id).offline = False
            db.session.commit()

    def test_no_key_is_generated_for_a_ca_that_cannot_sign(self, app, profile_id, offline_ca):
        with app.app_context(), patch.object(ra_cert.key_algorithms, 'generate') as generate:
            with pytest.raises(ra_cert.RaUnavailable, match='offline'):
                _ra(profile_id)
            generate.assert_not_called()

    def test_automatic_failures_are_audited_once_an_hour(self, app, profile_id, offline_ca):
        later = utc_now() + datetime.timedelta(hours=2)
        with app.app_context():
            for _ in range(3):
                with pytest.raises(ra_cert.RaUnavailable):
                    _ra(profile_id)
            assert len(_audits(profile_id, 'scep_ra.issued')) == 1
            with patch.object(ra_cert, 'utc_now', return_value=later):
                with pytest.raises(ra_cert.RaUnavailable):
                    _ra(profile_id)
            assert len(_audits(profile_id, 'scep_ra.issued')) == 2

    def test_every_failed_forced_rotation_is_audited(self, app, profile_id):
        with app.app_context():
            _ra(profile_id)
            with patch.object(ra_cert, '_issue', side_effect=ValueError('CA offline')):
                for _ in range(2):
                    with pytest.raises(ra_cert.RaUnavailable):
                        _ra(profile_id, force=True, username='alice')
            assert [e.success for e in _audits(profile_id, 'scep_ra.rotate_now')] == [False, False]

    def test_an_offline_ca_issues_no_ra(self, app):
        key = rsa.generate_private_key(65537, 2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'offline RA CA')])
        now = datetime.datetime.now(datetime.timezone.utc)
        from cryptography.hazmat.primitives import hashes
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .sign(key, hashes.SHA256()))
        ca = SimpleNamespace(id=0, refid='offline', descr='offline', offline=True, offline_reason=None,
                             is_pending=False, hsm_key_id=None, prv=None, signature_scheme=None,
                             revoked_in_chain=False)
        from services.ca.ca_signing import CAOfflineError
        with app.app_context(), pytest.raises(CAOfflineError):
            ra_cert._issue(ca, cert, rsa.generate_private_key(65537, 3072), 'SCEP RA x')


class TestConcurrency:

    def test_two_first_requests_at_once_keep_one_pointer(self, app, ca_id, profile_id):
        original = ra_cert._issue
        competitor = {}

        def racing_issue(ca, issuer, key, cn, ca_key=None):
            # Another worker stores its RA and pointer between our read and our insert
            from sqlalchemy import insert
            other_key = rsa.generate_private_key(65537, 3072)
            other, not_after = original(ca, issuer, other_key, cn)
            row = ra_cert._certificate_row(ca, other, other_key, not_after, cn)
            with db.engine.begin() as conn:
                values = {c.name: getattr(row, c.name) for c in Certificate.__table__.columns
                          if getattr(row, c.name) is not None}
                cert_id = conn.execute(insert(Certificate.__table__).values(**values)).inserted_primary_key[0]
                conn.execute(insert(ScepRaCert.__table__).values(
                    profile_id=profile_id, certificate_id=cert_id, serial_number=row.serial_number,
                    issuer_fingerprint=ra_cert._fingerprint(issuer), role='current', created_at=utc_now()))
            competitor['cert'] = other
            competitor['ours'] = original(ca, issuer, key, cn, ca_key=ca_key)
            return competitor['ours']

        with app.app_context():
            counted = db.session.get(CA, ca_id).serial or 0
            with patch.object(ra_cert, '_issue', side_effect=racing_issue):
                _key, cert = _ra(profile_id)
            assert cert == competitor['cert']
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 1
            ours = competitor['ours'][0]
            assert Certificate.query.filter_by(serial_number=str(ours.serial_number)).count() == 0
            assert (db.session.get(CA, ca_id, populate_existing=True).serial or 0) == counted
            assert _audits(profile_id, 'scep_ra.issued') == []

    def test_two_rotations_at_once_keep_one_current(self, app, profile_id):
        original = ra_cert._issue
        competitor = {}

        def racing_issue(ca, issuer, key, cn, ca_key=None):
            # Another worker rotates the RA between our read and our write
            from sqlalchemy import insert, update
            other_key = rsa.generate_private_key(65537, 3072)
            other, not_after = original(ca, issuer, other_key, cn)
            row = ra_cert._certificate_row(ca, other, other_key, not_after, cn)
            table = ScepRaCert.__table__
            with db.engine.begin() as conn:
                values = {c.name: getattr(row, c.name) for c in Certificate.__table__.columns
                          if getattr(row, c.name) is not None}
                cert_id = conn.execute(insert(Certificate.__table__).values(**values)).inserted_primary_key[0]
                conn.execute(update(table).where(table.c.profile_id == profile_id,
                                                 table.c.role == 'current').values(role='previous'))
                conn.execute(insert(table).values(
                    profile_id=profile_id, certificate_id=cert_id, serial_number=row.serial_number,
                    issuer_fingerprint=ra_cert._fingerprint(issuer), role='current', created_at=utc_now()))
            competitor['cert'] = other
            competitor['ours'] = original(ca, issuer, key, cn, ca_key=ca_key)
            return competitor['ours']

        with app.app_context():
            first = _ra(profile_id)[1]
            _near_end(profile_id)
            db.session.remove()
            with patch.object(ra_cert, '_issue', side_effect=racing_issue):
                _key, cert = _ra(profile_id)
            assert cert == competitor['cert']
            assert _link(profile_id).serial_number == str(cert.serial_number)
            assert _link(profile_id, 'previous').serial_number == str(first.serial_number)
            ours = competitor['ours'][0]
            assert Certificate.query.filter_by(serial_number=str(ours.serial_number)).count() == 0
            assert _audits(profile_id, 'scep_ra.rotated') == []

    def test_two_nodes_rotating_at_once_on_postgresql(self, app, profile_id):
        """Both read the expiring RA, then both write: one current, the loser serves the winner's."""
        with app.app_context():
            if db.engine.dialect.name != 'postgresql':
                pytest.skip('the application runs on SQLite (UCM_TEST_APP_PG_URL not set)')
            first = _ra(profile_id)[1]
            _near_end(profile_id)
            db.session.remove()
        original = ra_cert._issue
        both_read, outcome = threading.Barrier(2, timeout=30), {}

        def issue_after_both_read(*args, **kwargs):
            issued = original(*args, **kwargs)
            both_read.wait()
            return issued

        def rotate(name):
            with app.app_context():
                try:
                    outcome[name] = _ra(profile_id)[1].serial_number
                except Exception as e:  # noqa: BLE001 - the outcome is what the test reads
                    db.session.rollback()
                    outcome[name] = repr(e)
                db.session.remove()

        with patch.object(ra_cert, '_issue', side_effect=issue_after_both_read):
            threads = [threading.Thread(target=rotate, args=(n,)) for n in ('a', 'b')]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        assert outcome['a'] == outcome['b'] and isinstance(outcome['a'], int), outcome
        with app.app_context():
            assert _link(profile_id).serial_number == str(outcome['a'])
            assert _link(profile_id, 'previous').serial_number == str(first.serial_number)
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 2
            assert Certificate.query.filter(Certificate.source == 'scep_ra',
                                            Certificate.subject_cn == _row(profile_id).subject_cn).count() == 2
            assert len(_audits(profile_id, 'scep_ra.rotated')) == 1


class TestDecryptCandidates:

    def _roles(self, profile_id):
        return [c.role for c in ra_cert.decrypt_candidates(db.session.get(ScepProfile, profile_id))]

    def test_a_profile_without_ra_has_the_ca_alone(self, app, ca_id, profile_id):
        with app.app_context():
            profile = db.session.get(ScepProfile, profile_id)
            _ra(profile_id)
            profile.ra_enabled = False
            db.session.commit()
            (candidate,) = ra_cert.decrypt_candidates(profile)
            assert candidate.role == 'ca' and candidate.certificate == _ca_cert(ca_id)
            assert candidate.key.public_key().public_numbers() == \
                _ca_cert(ca_id).public_key().public_numbers()

    def test_current_previous_then_the_ca(self, app, profile_id):
        with app.app_context():
            assert self._roles(profile_id) == ['ca']  # nothing is issued here
            first = _ra(profile_id)[1]
            assert self._roles(profile_id) == ['current', 'ca']
            _near_end(profile_id)
            second = _ra(profile_id)[1]
            candidates = ra_cert.decrypt_candidates(db.session.get(ScepProfile, profile_id))
            assert [(c.role, c.certificate) for c in candidates[:2]] == [
                ('current', second), ('previous', first)]

    def test_a_revoked_previous_decrypts_nothing(self, app, profile_id):
        from services.cert_service import CertificateService
        with app.app_context():
            _ra(profile_id)
            _near_end(profile_id)
            _ra(profile_id)
            CertificateService.revoke_certificate(_row(profile_id, 'previous').id,
                                                  reason='keyCompromise', username='admin')
            assert self._roles(profile_id) == ['current', 'ca']

    def test_an_expired_previous_decrypts_nothing(self, app, profile_id):
        with app.app_context():
            _ra(profile_id)
            _near_end(profile_id)
            _ra(profile_id)
            _row(profile_id, 'previous').valid_to = utc_now() - datetime.timedelta(minutes=1)
            db.session.commit()
            assert self._roles(profile_id) == ['current', 'ca']

    def test_a_revoked_current_decrypts_nothing(self, app, profile_id):
        from services.cert_service import CertificateService
        with app.app_context():
            _ra(profile_id)
            CertificateService.revoke_certificate(_row(profile_id).id, reason='keyCompromise',
                                                  username='admin')
            assert self._roles(profile_id) == ['ca']

    def test_a_ca_whose_key_is_not_local_rsa_is_no_candidate(self, app, profile_id):
        from utils.key_codec import store_pem_bytes
        ec_key = ec.generate_private_key(ec.SECP256R1())
        ec_prv = store_pem_bytes(ec_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        with app.app_context():
            profile = db.session.get(ScepProfile, profile_id)
            ca = CA.query.filter_by(refid=profile.ca_refid).one()
            hsm = SimpleNamespace(id=ca.id, crt=ca.crt, prv=None, hsm_key_id=7, signature_scheme=None)
            assert ra_cert.decrypt_candidates(profile, ca=hsm) == []
            not_rsa = SimpleNamespace(id=ca.id, crt=ca.crt, prv=ec_prv, hsm_key_id=None, signature_scheme=None)
            assert ra_cert.decrypt_candidates(profile, ca=not_rsa) == []


class TestRemoval:

    def test_deleting_the_profile_revokes_its_ras(self, app, auth_client, profile_id):
        with app.app_context():
            _ra(profile_id)
            _near_end(profile_id)
            _ra(profile_id)
            ids = [link.certificate_id for link in ScepRaCert.query.filter_by(profile_id=profile_id)]
        r = auth_client.delete(f'/api/v2/scep/profiles/{profile_id}')
        assert r.status_code == 200, r.data
        with app.app_context():
            assert db.session.get(ScepProfile, profile_id) is None
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 0
            for cert_id in ids:
                row = db.session.get(Certificate, cert_id)
                assert row.revoked and row.revoke_reason == 'cessationOfOperation', cert_id

    def test_deleting_the_profile_leaves_none_of_its_ras_valid(self, app, auth_client, profile_id):
        with app.app_context():
            ids = []
            for _ in range(3):
                _ra(profile_id, force=bool(ids), username='alice')
                ids.append(_row(profile_id).id)
        r = auth_client.delete(f'/api/v2/scep/profiles/{profile_id}')
        assert r.status_code == 200, r.data
        with app.app_context():
            assert all(db.session.get(Certificate, i).revoked for i in ids), ids

    def test_a_revocation_that_fails_keeps_the_profile(self, app, auth_client, profile_id):
        from services.cert_service import CertificateService
        with app.app_context():
            _ra(profile_id)
            cert_id = _row(profile_id).id
        with patch.object(CertificateService, 'revoke_certificate', side_effect=RuntimeError('no')):
            r = auth_client.delete(f'/api/v2/scep/profiles/{profile_id}')
        assert r.status_code == 500 and b'could not be revoked' in r.data
        with app.app_context():
            assert db.session.get(ScepProfile, profile_id) is not None
            assert _link(profile_id).certificate_id == cert_id
            assert not db.session.get(Certificate, cert_id).revoked

    def test_a_profile_removed_by_the_orm_takes_its_pointers(self, app, profile_id):
        """SQLite runs no ON DELETE CASCADE: a reused profile id must find no RA."""
        with app.app_context():
            _ra(profile_id)
            db.session.delete(db.session.get(ScepProfile, profile_id))
            db.session.commit()
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 0

    def test_a_deleted_ra_certificate_takes_its_pointer(self, app, profile_id):
        from services.cert_service import CertificateService
        with app.app_context():
            _ra(profile_id)
            cert_id = _row(profile_id).id
            CertificateService.revoke_certificate(cert_id, reason='superseded', username='admin')
            assert CertificateService.delete_certificate(cert_id) is not False
            assert ScepRaCert.query.filter_by(profile_id=profile_id).count() == 0


def test_the_ra_raises_no_expiry_alert(app, profile_id):
    """It renews by itself: no dashboard entry, no e-mail, as the EST key generator."""
    import json
    from models.email_notification import NotificationConfig
    from services.expiry_alert_service import get_expiring_certificates
    from services.notification.scheduler import NotificationSchedulerMixin
    with app.app_context():
        _ra(profile_id)
        row_id = _near_end(profile_id, days=20)  # longer than 7 days: not short-lived (#477)
        assert row_id not in {c['id'] for c in get_expiring_certificates(days=30)}
        config = NotificationConfig.query.filter_by(type='cert_expiring').first()
        previous = None
        if not config:
            config = NotificationConfig(type='cert_expiring')
            db.session.add(config)
        else:
            previous = (config.enabled, config.get_alert_days(), config.recipients, config.include_revoked)
        config.enabled = True
        config.set_alert_days([1, 7, 30])
        config.include_revoked = False
        config.recipients = json.dumps(['ops@example.test'])
        db.session.commit()
        try:
            due = NotificationSchedulerMixin.check_expiring_certificates()
            assert row_id not in [entry['cert'].id for entry in due]
        finally:
            if previous is None:
                db.session.delete(config)
            else:
                config.enabled, days, config.recipients, config.include_revoked = previous
                config.set_alert_days(days)
            db.session.commit()

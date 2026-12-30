"""Keys revoked as compromised are kept whatever CA issued them (migration 129): a certificate
of an external ACME CA, revoked as compromised then deleted, keeps its key refused."""
import uuid
from unittest.mock import MagicMock, patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from models import Certificate, db
from models.compromised_key import CompromisedKeyRecord, remember_compromised_key
from services.acme import compromised_keys
from services.acme.compromised_keys import COMPROMISED_CSR
from services.cert_service import CertificateService
from tests.acme_fake_ca import key_pem
from tests.test_acme_renewal_in_place import Bench, _restore_config, _set_config
from utils.spki_digest import public_key_sha256


@pytest.fixture
def bench(app):
    with app.app_context():
        email = _set_config('acme.client.email', 'compromised@example.com')
        revoke = _set_config('acme.revoke_on_renewal', 'true')
        b = Bench(f'compromised-{uuid.uuid4().hex[:8]}.example.com')
        yield b
        b.cleanup()
        CompromisedKeyRecord.query.filter_by(
            public_key_sha256=public_key_sha256(b.key.public_key())).delete()
        db.session.commit()
        _restore_config('acme.revoke_on_renewal', revoke)
        _restore_config('acme.client.email', email)


def _csr(key, name):
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())


def _record(bench):
    db.session.expire_all()
    return CompromisedKeyRecord.query.filter_by(
        public_key_sha256=public_key_sha256(bench.key.public_key())).one_or_none()


def _request(auth_client, bench):
    client = MagicMock()
    with patch('services.acme.acme_client_service.AcmeClientService.for_issuance', return_value=client):
        answer = auth_client.post('/api/v2/acme/client/request', json={
            'domains': [bench.name], 'email': 'x@example.com', 'challenge_type': 'http-01',
            'key_source': 'csr', 'csr_pem': _csr(bench.key, bench.name)})
    return answer, client


def test_an_external_ca_key_revoked_as_compromised_then_deleted_is_refused(app, auth_client, bench):
    assert db.session.get(Certificate, bench.cert_id).caref is None  # no CA of this installation
    answer = auth_client.post(f'/api/v2/certificates/{bench.cert_id}/revoke', json={'reason': 'keyCompromise'})
    assert answer.status_code == 200, answer.get_json()
    record = _record(bench)
    assert record is not None and record.source == 'acme_client' and record.cert_refid == bench.refid
    assert auth_client.delete(f'/api/v2/certificates/{bench.cert_id}').status_code == 204
    assert db.session.get(Certificate, bench.cert_id) is None and _record(bench) is not None
    answer, client = _request(auth_client, bench)
    assert answer.status_code == 409 and answer.get_json()['message'] == COMPROMISED_CSR
    client.create_order.assert_not_called()


def test_a_row_revoked_before_the_table_leaves_its_key_at_deletion(bench):
    row = db.session.get(Certificate, bench.cert_id)
    db.session.execute(Certificate.__table__.update().where(Certificate.id == row.id)
                       .values(revoked=True, revoke_reason='key_compromise'))
    db.session.commit()
    assert _record(bench) is None
    assert CertificateService.delete_certificate(bench.cert_id, username='admin')
    assert compromised_keys.key_revoked_as_compromised(bench.key.public_key())
    assert _record(bench).source == 'acme_client'


def test_a_renewal_in_place_keeps_the_compromised_key_it_overwrites(bench):
    row = db.session.get(Certificate, bench.cert_id)
    row.revoked, row.revoke_reason = True, 'keyCompromise'
    db.session.commit()
    assert bench.renew()[0]
    assert bench.client.revoke_certificate.call_args.kwargs == {'reason': 1}
    assert _record(bench).source == 'acme_client'
    assert compromised_keys.key_revoked_as_compromised(bench.key.public_key())


def test_a_renewal_keeps_the_compromised_key_before_the_ca_is_asked(bench):
    row = db.session.get(Certificate, bench.cert_id)
    row.revoked, row.revoke_reason = True, 'keyCompromise'
    db.session.commit()
    bench.client.create_order = MagicMock(return_value=(False, 'rate limited by the CA', None))
    try:
        bench.renew()
    except Exception:
        pass
    assert _record(bench).source == 'acme_client'


@pytest.mark.parametrize('caref, source, kept', [(True, 'acme_client', 'local'), (False, 'manual', 'external'),
                                                 (False, 'acme_client', 'acme_client'), (False, 'msca', 'msca')])
def test_the_source_says_who_issued_the_certificate(bench, create_ca, caref, source, kept):
    row = db.session.get(Certificate, bench.cert_id)
    row.source = source
    if caref:
        row.caref = create_ca()['refid']
    db.session.commit()
    CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    assert _record(bench).source == kept


def test_a_replacing_restore_never_prunes_the_compromised_keys():
    from services.backup.manifest import SECTIONS
    from services.backup.restore.replace import DEPENDENT_TABLES, MERGED_ONLY
    assert set(MERGED_ONLY) <= set(SECTIONS) and all(MERGED_ONLY.values())
    assert 'compromised_keys' in MERGED_ONLY and 'compromised_keys' not in DEPENDENT_TABLES


@pytest.mark.parametrize('reason', ['superseded', 'certificateHold', 'unspecified'])
def test_another_reason_records_nothing(bench, reason):
    CertificateService.revoke_certificate(bench.cert_id, reason=reason, username='admin')
    assert _record(bench) is None


def test_a_key_is_recorded_once(bench):
    digest = public_key_sha256(bench.key.public_key())
    CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    twin = CertificateService.import_certificate(
        descr=bench.name, cert_pem=bench.ca.issue(bench.key.public_key(), [bench.name]).split(
            '-----END CERTIFICATE-----\n', 1)[0] + '-----END CERTIFICATE-----\n',
        key_pem=key_pem(bench.key), username='system', source='acme_client')
    bench.extra_certs.append(twin.id)
    CertificateService.revoke_certificate(twin.id, reason='keyCompromise', username='admin')
    assert remember_compromised_key(digest, 'local')
    db.session.commit()
    assert CompromisedKeyRecord.query.filter_by(public_key_sha256=digest).count() == 1


def test_a_key_that_cannot_be_read_never_fails_the_revocation(bench):
    with patch('utils.spki_digest.x509.load_pem_x509_certificate', side_effect=RuntimeError('FIPS provider')):
        CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    db.session.expire_all()
    assert db.session.get(Certificate, bench.cert_id).revoked is True
    assert _record(bench) is None


def test_a_record_that_cannot_be_written_never_fails_the_revocation(bench):
    with patch('models.compromised_key._insert_absent', side_effect=RuntimeError('no table')):
        CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    db.session.expire_all()
    assert db.session.get(Certificate, bench.cert_id).revoked is True
    assert _record(bench) is None


def test_a_deleted_certificate_leaves_the_table_alone(bench):
    CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    before = CompromisedKeyRecord.query.count()
    assert CertificateService.delete_certificate(bench.cert_id, username='admin')
    assert CompromisedKeyRecord.query.count() == before


def test_a_backup_carries_the_compromised_keys(app, bench):
    from services.backup.export_generic import IdentityIndex, export_section
    from services.backup.restore.apply import apply_section
    from services.backup.restore.plan import RestorePlan
    CertificateService.revoke_certificate(bench.cert_id, reason='keyCompromise', username='admin')
    digest = public_key_sha256(bench.key.public_key())
    rows = [r for r in export_section('compromised_keys', IdentityIndex()) if r['public_key_sha256'] == digest]
    assert len(rows) == 1 and rows[0]['source'] == 'acme_client' and 'id' not in rows[0]
    CompromisedKeyRecord.query.filter_by(public_key_sha256=digest).delete()
    db.session.commit()
    apply_section('compromised_keys', rows, RestorePlan.build({'compromised_keys': rows}))
    db.session.commit()
    assert _record(bench).cert_refid == bench.refid


def test_a_start_records_the_keys_revoked_before_it_serves(app, tmp_path, monkeypatch):
    """No request is answered, nor scheduled task run, between the start and the register."""
    import base64
    import uuid
    from datetime import datetime
    from config.settings import TestingConfig
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from tests import pg_app_harness
    from tests.fresh_app import fresh_app
    if pg_app_harness.ENABLED:  # one database for the two starts
        from utils.db_url import sqlalchemy_url
        schema = f'{pg_app_harness.SCHEMA}_{len(pg_app_harness._schemas)}'
        pg_app_harness._new_schema(pg_app_harness._marker[0].cursor(), schema)
        monkeypatch.setattr(pg_app_harness, '_creating_session_app', [True])
        monkeypatch.setenv('DATABASE_URL', pg_app_harness.app_url(schema))
        monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', sqlalchemy_url(pg_app_harness.app_url(schema)))
    elif ':memory:' in TestingConfig.SQLALCHEMY_DATABASE_URI:
        monkeypatch.setattr(TestingConfig, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path}/starts.db')
    key, refid, revoked_at = ec.generate_private_key(ec.SECP256R1()), str(uuid.uuid4()), datetime(2026, 1, 2)
    name = x509.Name([])
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(revoked_at)
                   .not_valid_after(datetime(2028, 1, 2)).sign(key, hashes.SHA256()))
    pem = certificate.public_bytes(serialization.Encoding.PEM)
    with fresh_app() as before, before.app_context():
        db.session.execute(Certificate.__table__.insert().values(
            refid=refid, descr='before the start', crt=base64.b64encode(pem).decode(), serial_number='1', revoked=True,
            revoked_at=revoked_at, revoke_reason='keyCompromise', source='import'))
        db.session.commit()
        assert not compromised_keys.key_revoked_as_compromised(key.public_key())
    with fresh_app() as started, started.app_context():
        assert compromised_keys.key_revoked_as_compromised(key.public_key())
        db.session.execute(Certificate.__table__.delete().where(Certificate.refid == refid))
        CompromisedKeyRecord.query.filter_by(cert_refid=refid).delete()
        db.session.commit()


def test_a_register_that_cannot_be_written_does_not_stop_the_start(app, monkeypatch):
    from models import compromised_key
    from tests.fresh_app import fresh_app

    def fails():
        raise RuntimeError('locked')
    monkeypatch.setattr(compromised_key, 'remember_revoked_keys', fails)
    with fresh_app() as started:
        assert started.test_client().get('/api/health').status_code < 500

"""BR 6.1.1.3, last paragraph: a CA in CA/Browser Forum mode never accepts a request for a key
UCM generated, whatever row held it since and whatever path brings the request (#483)."""
import base64
import json
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, db
from models.generated_key import GeneratedKeyRecord, key_generated_by_ucm, remember_generated_key
from tests.test_cabf_mode import (  # noqa: F401 - fixtures
    JSON, _csr_row, _issuing_ca, no_caa, protocol_base_url, signatures,
)
from tests.test_cabf_paths import _est_csr, _est_post, est_ca  # noqa: F401 - fixture

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


def _private_key(app, cert_id):
    from security.encryption import decrypt_private_key
    with app.app_context():
        pem = base64.b64decode(decrypt_private_key(db.session.get(Certificate, cert_id).prv))
    return serialization.load_pem_private_key(pem, None)


def _refused_in_mode(app, ca, key):
    """The codes a CA in the mode answers a CSR of *key* with, uploaded as the subscriber's own."""
    from services.cabf import CabfRefused
    from services.cert_service import CertificateService
    cert_id = _csr_row(app, key, ['www.example.com'])
    with app.app_context():
        with pytest.raises(CabfRefused) as caught:
            CertificateService.sign_csr(cert_id=cert_id, caref=db.session.get(CA, ca['id']).refid,
                                        validity_days=90)
        db.session.rollback()
    return {v.code for v in caught.value.violations}


def test_a_key_replaced_by_a_rekey_is_still_refused(app, auth_client, create_ca, signatures):
    from services.cert.renewal import renew_certificate_in_place
    plain = create_ca(cn=f'Generated key plain {uuid.uuid4().hex[:6]}')
    r = auth_client.post('/api/v2/certificates', content_type=JSON, data=json.dumps({
        'cn': 'www.example.com', 'ca_id': plain['id'], 'validity_days': 90, 'key_type': 'EC',
        'curve': 'P-256', 'san_dns': ['www.example.com']}))
    assert r.status_code in (200, 201), r.get_json()
    cert_id = r.get_json()['data']['id']
    first = _private_key(app, cert_id)
    with app.app_context():
        renew_certificate_in_place(db.session.get(Certificate, cert_id), rekey=True, trigger='manual')
    assert _private_key(app, cert_id).public_key() != first.public_key()
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    assert 'cabf.ca_generated_key' in _refused_in_mode(app, ca, first)
    assert signatures == []


def test_a_csr_created_in_ucm_and_deleted_is_still_refused(app, auth_client, create_ca, signatures):
    from services.cert_service import CertificateService
    with app.app_context():
        row = CertificateService.generate_csr(descr='genkey-deleted', dn={'CN': 'www.example.com'},
                                              key_type='prime256v1', san_dns=['www.example.com'])
        row_id = row.id
    key = _private_key(app, row_id)
    with app.app_context():
        db.session.delete(db.session.get(Certificate, row_id))
        db.session.commit()
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    assert 'cabf.ca_generated_key' in _refused_in_mode(app, ca, key)
    assert signatures == []


def test_every_key_handed_to_the_issuing_context_is_kept(app):
    from services.cabf import ucm_generated_keys
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        with ucm_generated_keys(key.public_key()):
            pass
        db.session.commit()
    with app.app_context():
        assert key_generated_by_ucm(key.public_key())


def test_a_ca_key_ucm_generated_is_kept(app, create_ca):
    from cryptography import x509
    ca = create_ca(cn=f'Generated key CA {uuid.uuid4().hex[:6]}')
    with app.app_context():
        certificate = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca['id']).crt))
        assert key_generated_by_ucm(certificate.public_key())


def test_est_simpleenroll_with_a_key_ucm_generated_is_refused(app, client, est_ca, signatures):
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        assert remember_generated_key(key.public_key())
        db.session.commit()
    signatures.clear()
    r = _est_post(client, 'simpleenroll', _est_csr(key))
    assert r.status_code == 400 and b'6.1.1.3' in r.data, r.data
    assert signatures == []


def test_a_key_is_kept_once(app):
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        assert remember_generated_key(key.public_key()) and remember_generated_key(key.public_key())
        db.session.commit()
        from utils.spki_digest import public_key_sha256
        assert GeneratedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).count() == 1


def test_the_callers_own_flush_failure_is_not_swallowed(app):
    """Only the savepoint's insertion may lose a race: the caller's pending rows fail as the caller's."""
    from sqlalchemy.exc import IntegrityError
    from utils.spki_digest import public_key_sha256
    taken = ec.generate_private_key(ec.SECP256R1()).public_key()
    with app.app_context():
        assert remember_generated_key(taken)
        db.session.commit()
        db.session.add(GeneratedKeyRecord(public_key_sha256=public_key_sha256(taken)))  # the caller's duplicate
        with pytest.raises(IntegrityError):
            remember_generated_key(ec.generate_private_key(ec.SECP256R1()).public_key())
        db.session.rollback()


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _not_refused(app, key):
    from services.cabf.issuance import generated_key_violations
    with app.app_context():
        assert not key_generated_by_ucm(key.public_key())
        assert generated_key_violations(key.public_key()) == []


def test_a_key_uploaded_to_a_csr_is_not_refused(app, auth_client):
    """BR 6.1.1.3 forbids keys the CA generated: a key the subscriber uploads is its own."""
    from tests.test_cabf_mode import _csr_row
    key = ec.generate_private_key(ec.SECP256R1())
    row_id = _csr_row(app, key, ['www.example.com'])
    r = auth_client.post(f'/api/v2/csrs/{row_id}/key', content_type=JSON, data=json.dumps({'key': _key_pem(key)}))
    assert r.status_code == 200, r.get_json()
    _not_refused(app, key)


def test_a_key_uploaded_to_a_certificate_is_not_refused(app, auth_client, create_ca):
    from cryptography import x509
    from tests.fixtures.cross_pki import make_cert
    key = ec.generate_private_key(ec.SECP256R1())
    cert = make_cert('www.example.com', key, 'Some issuer', ec.generate_private_key(ec.SECP256R1()), ca=False)
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='genkey-upload', source='manual', imported_from='manual',
                          serial_number=str(cert.serial_number),
                          crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode())
        db.session.add(row)
        db.session.commit()
        row_id = row.id
    assert isinstance(cert, x509.Certificate)
    r = auth_client.post(f'/api/v2/certificates/{row_id}/key', content_type=JSON,
                         data=json.dumps({'key': _key_pem(key)}))
    assert r.status_code == 200, r.get_json()
    _not_refused(app, key)


def test_a_failure_other_than_a_race_is_not_swallowed(app, monkeypatch):
    """Fail-closed: a key that could not be recorded is never reported as kept."""
    from sqlalchemy.exc import OperationalError

    def broken(statement, *args, **kwargs):
        raise OperationalError('INSERT', {}, Exception('disk I/O error'))
    with app.app_context():
        monkeypatch.setattr(db.session, 'execute', broken)
        with pytest.raises(OperationalError):
            remember_generated_key(ec.generate_private_key(ec.SECP256R1()).public_key())
        db.session.rollback()


@pytest.mark.parametrize('origin, said', [('generated', 'generated by UCM'),
                                          ('presumed', 'held by UCM before 3.7, presumed generated')])
def test_the_refusal_names_the_origin_of_the_key(app, origin, said):
    from services.cabf.issuance import generated_key_violations
    from utils.spki_digest import public_key_sha256
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    with app.app_context():
        db.session.add(GeneratedKeyRecord(public_key_sha256=public_key_sha256(key), origin=origin))
        db.session.commit()
        (violation,) = generated_key_violations(key)
    assert violation.code == 'cabf.ca_generated_key' and said in str(violation)


def test_a_key_ucm_generates_is_recorded_as_generated(app):
    from utils.spki_digest import public_key_sha256
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    with app.app_context():
        remember_generated_key(key)
        db.session.commit()
        assert GeneratedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key)).one().origin == 'generated'


def test_an_unreadable_key_fails_the_caller(app):
    """Fail-closed: a key whose digest cannot be computed is never reported as kept."""
    with app.app_context():
        with pytest.raises(Exception):
            remember_generated_key(object())
        db.session.rollback()


# ---- HA rolling update: keys a node older than 3.7 generated after step 192 ran -------------------

@pytest.mark.parametrize('entry', ['activation', 'creation'])
def test_a_key_an_older_node_generated_during_the_update_is_recorded_on_entry(app, auth_client, create_ca,
                                                                               monkeypatch, entry):
    """A 3.6 node records nothing: its generated keys since step 192 are recorded once the mode is entered."""
    from datetime import timedelta
    import models.generated_key as generated_key
    from utils.datetime_utils import utc_now
    monkeypatch.setattr(generated_key, 'recording_began_at', lambda: utc_now() - timedelta(days=1))
    monkeypatch.setattr('utils.ha.ha_enabled', lambda: True)
    plain = create_ca(cn=f'Older node {uuid.uuid4().hex[:6]}')
    r = auth_client.post('/api/v2/certificates', content_type=JSON, data=json.dumps({
        'cn': 'www.example.com', 'ca_id': plain['id'], 'validity_days': 90, 'key_type': 'EC',
        'curve': 'P-256', 'san_dns': ['www.example.com']}))
    assert r.status_code in (200, 201), r.get_json()
    key = _private_key(app, r.get_json()['data']['id'])
    with app.app_context():
        from models import SystemConfig
        from utils.spki_digest import public_key_sha256
        SystemConfig.query.filter_by(key=generated_key.OLDER_NODES_RECORDED).delete()
        GeneratedKeyRecord.query.filter_by(  # as an older node left it
            public_key_sha256=public_key_sha256(key.public_key())).delete()
        db.session.commit()
        assert not key_generated_by_ucm(key.public_key())
    if entry == 'activation':
        target = create_ca(cn=f'Enters {uuid.uuid4().hex[:6]}')
        r = auth_client.patch(f"/api/v2/cas/{target['id']}", content_type=JSON, data=json.dumps({'cabfMode': True}))
        assert r.status_code == 200, r.get_json()
    else:
        _issuing_ca(app, auth_client, create_ca)
    with app.app_context():
        assert generated_key.generated_key_origin(key.public_key()) == 'presumed'
        assert SystemConfig.query.filter_by(key=generated_key.OLDER_NODES_RECORDED).count() == 1


def test_a_single_node_presumes_no_key_uploaded_after_the_upgrade(app, auth_client, create_ca, monkeypatch):
    """Without HA no older node ran after step 192: a subscriber key uploaded since stays unrecorded."""
    from datetime import timedelta
    import models.generated_key as generated_key
    from utils.datetime_utils import utc_now
    monkeypatch.setattr(generated_key, 'recording_began_at', lambda: utc_now() - timedelta(days=1))
    plain = create_ca(cn=f'Single node {uuid.uuid4().hex[:6]}')
    r = auth_client.post('/api/v2/certificates', content_type=JSON, data=json.dumps({
        'cn': 'upload.example.com', 'ca_id': plain['id'], 'validity_days': 90, 'key_type': 'EC',
        'curve': 'P-256', 'san_dns': ['upload.example.com']}))
    assert r.status_code in (200, 201), r.get_json()
    key = _private_key(app, r.get_json()['data']['id'])
    with app.app_context():
        from models import SystemConfig
        from utils.spki_digest import public_key_sha256
        SystemConfig.query.filter_by(key=generated_key.OLDER_NODES_RECORDED).delete()
        GeneratedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).delete()
        db.session.commit()
    target = create_ca(cn=f'Enters {uuid.uuid4().hex[:6]}')
    r = auth_client.patch(f"/api/v2/cas/{target['id']}", content_type=JSON, data=json.dumps({'cabfMode': True}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        assert generated_key.generated_key_origin(key.public_key()) is None
        assert SystemConfig.query.filter_by(key=generated_key.OLDER_NODES_RECORDED).count() == 1


def test_a_key_is_remembered_after_another_writer_commits(app, tmp_path):
    """SQLite in WAL: the record is a write first, so it waits for the other writer instead of
    failing on the snapshot a read taken meanwhile would hold (a renewal racing the scheduler)."""
    import sqlite3
    import threading
    from tests.test_backup_cross_installation import _bound_to

    path = tmp_path / 'keys.db'
    with _bound_to(app, f'sqlite:///{path}'):
        other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        assert other.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
        other.execute('BEGIN IMMEDIATE')
        other.execute("INSERT INTO generated_keys (public_key_sha256, origin) VALUES (?, 'generated')",
                      ('f' * 64,))
        committer = threading.Timer(0.5, other.execute, ('COMMIT',))
        committer.start()
        key = ec.generate_private_key(ec.SECP256R1()).public_key()
        try:
            with app.app_context():
                assert remember_generated_key(key) is True
                db.session.commit()
                assert key_generated_by_ucm(key)
                assert GeneratedKeyRecord.query.count() == 2
                db.session.remove()
        finally:
            committer.join()
            other.close()

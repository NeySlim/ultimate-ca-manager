"""A key recovery request opens one key: a renewal between the request, its approval and the download
never hands another one out."""
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.serialization import pkcs12

import api.v2.key_recovery as key_recovery
from models import Certificate, KeyRecoveryRequest, db
from services.cert import versions
from services.cert.renewal import renew_certificate_in_place
from tests.test_key_recovery_claim import (  # noqa: F401  (fixture)
    PW, _approved, _dual_control_off, _post, _status,
)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _renew(app, cid):
    with app.app_context():
        renew_certificate_in_place(db.session.get(Certificate, cid), username='t', trigger='test')


def _serial(app, cid):
    with app.app_context():
        return int(db.session.get(Certificate, cid).serial_number)


def _held(bundle):
    key, cert, _ = pkcs12.load_key_and_certificates(bundle, PW['password'].encode())
    assert key.public_key() == cert.public_key()
    return cert.serial_number


def test_a_renewal_after_the_approval_leaves_the_key_asked_for(app, auth_client, create_cert):
    cid = create_cert(cn='recover-renewed.example.test')['id']
    asked = _serial(app, cid)
    rid = _approved(auth_client, cid)
    _renew(app, cid)
    r = _post(auth_client, f'/api/v2/key-recovery/{rid}/recover', PW)
    assert r.status_code == 200, r.data
    assert _held(r.data) == asked != _serial(app, cid)


def test_the_request_outlives_the_record(app, auth_client, create_cert):
    """It names the certificate it was made for, which stays when the renewed one is deleted."""
    from services.cert_service import CertificateService
    cid = create_cert(cn='recover-deleted.example.test')['id']
    asked = _serial(app, cid)
    rid = _approved(auth_client, cid)
    _renew(app, cid)
    with app.app_context():
        version = Certificate.query.filter_by(version_of_id=cid).one().id
        CertificateService.revoke_certificate(cid, reason='superseded', username='t', revoke_previous=False)
        assert CertificateService.delete_certificate(cid, username='t')
    assert auth_client.get(f'/api/v2/key-recovery/{rid}').get_json()['data']['cert_id'] == version
    assert _held(_post(auth_client, f'/api/v2/key-recovery/{rid}/recover', PW).data) == asked


def test_a_renewal_before_the_approval_too(app, auth_client, create_cert):
    cid = create_cert(cn='recover-pending.example.test')['id']
    asked = _serial(app, cid)
    rid = _post(auth_client, f'/api/v2/certificates/{cid}/key-recovery', {'reason': 'r'}).get_json()['data']['id']
    _renew(app, cid)
    assert _post(auth_client, f'/api/v2/key-recovery/{rid}/approve').status_code == 200
    assert _held(_post(auth_client, f'/api/v2/key-recovery/{rid}/recover', PW).data) == asked


def test_a_renewal_while_the_key_is_being_handed_out(app, auth_client, create_cert, monkeypatch):
    """Committed between the last check and the claim: the key read after it is still the one asked for."""
    cid = create_cert(cn='recover-race.example.test')['id']
    asked = _serial(app, cid)
    rid = _approved(auth_client, cid)
    real = key_recovery._claim

    def renewed_first(*args, **kw):
        monkeypatch.setattr(key_recovery, '_claim', real)
        renew_certificate_in_place(db.session.get(Certificate, cid), username='t', trigger='test')
        return real(*args, **kw)
    monkeypatch.setattr(key_recovery, '_claim', renewed_first)
    r = _post(auth_client, f'/api/v2/key-recovery/{rid}/recover', PW)
    assert r.status_code == 200, r.data
    assert _held(r.data) == asked


def test_a_key_that_left_with_its_version_is_not_replaced_by_another(app, auth_client, create_cert):
    cid = create_cert(cn='recover-gone.example.test')['id']
    rid = _approved(auth_client, cid)
    _renew(app, cid)
    with app.app_context():
        [version] = versions.versions_of(cid)
        # The request names the record, whose key is another one by now
        req = db.session.get(KeyRecoveryRequest, rid)
        req.cert_id, req.cert_refid = cid, db.session.get(Certificate, cid).refid
        db.session.delete(version)
        db.session.commit()
    r = _post(auth_client, f'/api/v2/key-recovery/{rid}/recover', PW)
    assert r.status_code == 410, r.data
    assert _status(app, rid) == 'approved'


def test_a_request_without_a_digest_falls_with_a_renewal(app, auth_client, create_cert):
    cid = create_cert(cn='recover-legacy.example.test')['id']
    rid = _approved(auth_client, cid)
    _renew(app, cid)
    with app.app_context():
        record, req = db.session.get(Certificate, cid), db.session.get(KeyRecoveryRequest, rid)
        req.cert_id, req.cert_refid, req.cert_sha256 = cid, record.refid, None
        req.requested_at = record.renewed_at - timedelta(minutes=5)
        db.session.commit()
    assert _post(auth_client, f'/api/v2/key-recovery/{rid}/recover', PW).status_code == 410

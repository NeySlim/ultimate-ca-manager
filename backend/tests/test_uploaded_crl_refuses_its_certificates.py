"""A certificate the CRL uploaded for its CA revokes opens no session, is enrolled on no account and
does not pass EST; a CRL that is absent or cannot be read refuses nobody."""
import pytest
from cryptography.hazmat.primitives import serialization

from models import CA, Certificate, db
from models.auth_certificate import AuthCertificate
from models.crl import CRLMetadata
from tests.test_external_crl_revocations_kept import (  # noqa: F401  (fixture)
    KC, LIFTED, _leaf, _pem, _upload, keyless,
)


def _login(app, leaf):
    return app.test_client().post('/api/v2/auth/login/mtls', environ_overrides={
        'peercert': leaf.public_bytes(serialization.Encoding.DER)}).status_code


def _enrol(client, leaf):
    return client.post('/api/v2/mtls/enroll-import', json={'pem': _pem(leaf), 'name': 'laptop'}).status_code


class TestACertificateTheUploadedCRLNames:

    def test_opens_no_session(self, app, auth_client, keyless):
        leaf = keyless[3]
        assert _enrol(auth_client, leaf) == 201
        assert _login(app, leaf) == 200
        _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
        assert _login(app, leaf) == 401

    def test_opens_no_session_when_enrolled_without_its_pem(self, app, auth_client, keyless):
        leaf = keyless[3]
        assert _enrol(auth_client, leaf) == 201
        with app.app_context():
            enrolment = AuthCertificate.query.order_by(AuthCertificate.id.desc()).first()
            enrolment.cert_pem = None
            Certificate.query.filter_by(serial_number=str(leaf.serial_number)).delete()
            db.session.commit()
        assert _login(app, leaf) == 200
        _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
        assert _login(app, leaf) == 401

    def test_is_not_enrolled(self, app, auth_client, keyless):
        leaf = keyless[3]
        _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
        assert _enrol(auth_client, leaf) == 400

    def test_is_not_enrolled_by_an_administrator(self, app, auth_client, keyless):
        leaf = keyless[3]
        with app.app_context():
            from models import User
            user_id = User.query.filter_by(username='admin').one().id
        url = f'/api/v2/users/{user_id}/mtls/certificates'
        _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
        r = auth_client.post(url, json={'mode': 'import', 'pem': _pem(leaf), 'name': 'laptop'})
        assert (r.status_code, 'revoked' in r.get_json()['message']) == (400, True), r.data

    def test_is_not_assigned(self, app, auth_client, keyless):
        leaf = keyless[3]
        r = auth_client.post('/api/v2/certificates/import', data={'pem_content': _pem(leaf), 'name': 'assign'})
        assert r.status_code in (200, 201), r.data
        _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
        with app.app_context():
            row = Certificate.query.filter_by(serial_number=str(leaf.serial_number)).one()
            row.cert_type = 'usr_cert'
            db.session.commit()
            cert_id = row.id
        r = auth_client.post('/api/v2/mtls/assign', json={'cert_id': cert_id})
        assert (r.status_code, 'revoked' in r.get_json()['message']) == (400, True), r.data

    def test_does_not_pass_est(self, app, client, auth_client, keyless, create_ca):
        from models.system_config import SystemConfig
        from tests.test_est_rfc7030 import _make_csr, _post_csr, _set_config
        leaf, signer = keyless[3], create_ca(cn='EST signer')
        with app.app_context():
            _set_config('est_enabled', 'true')
            _set_config('est_ca_refid', db.session.get(CA, signer['id']).refid)

        def enroll():
            return _post_csr(client, 'simpleenroll', _make_csr('x.revoked.test')[0],
                             client_cert_pem=_pem(leaf)).status_code
        try:
            before = enroll()
            _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
            assert (before, enroll()) == (200, 403)
        finally:
            with app.app_context():
                SystemConfig.query.filter(SystemConfig.key.in_(['est_enabled', 'est_ca_refid'])).delete()
                db.session.commit()

    @pytest.mark.parametrize('state', ['unreadable', 'absent', 'lifted'])
    def test_nobody_else_is_refused(self, app, auth_client, keyless, state):
        leaf = keyless[3]
        assert _enrol(auth_client, leaf) == 201
        if state != 'absent':
            _upload(auth_client, keyless, [
                (leaf.serial_number, LIFTED if state == 'lifted' else KC), (0x1007, KC)], 47)
        if state == 'unreadable':
            with app.app_context():
                CRLMetadata.query.filter_by(ca_id=keyless[2]).update({'crl_der': b'broken'})
                db.session.commit()
        assert _login(app, leaf) == 200
        assert _enrol(auth_client, _leaf(keyless[0], keyless[1], 'another')) == 201

"""A certificate the CRL uploaded for its CA revokes opens no session, is enrolled on no account and
does not pass EST; a CRL that is absent or cannot be read refuses nobody."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, RevokedSerial, db
from models.auth_certificate import AuthCertificate
from models.crl import CRLMetadata
from tests.test_external_crl_revocations_kept import (  # noqa: F401  (fixture)
    KC, LIFTED, _break, _leaf, _pem, _upload, keyless,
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
            own = leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
            return _post_csr(client, 'simpleenroll', _make_csr(own)[0],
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
            _break(app, keyless[2], crl_der=b'broken', crl_pem='broken')
        assert _login(app, leaf) == 200
        assert _enrol(auth_client, _leaf(keyless[0], keyless[1], 'another')) == 201


def test_a_record_of_the_same_key_answers_the_same(app, auth_client, keyless):
    """Two CA records of one subject and key are one issuer."""
    from services.cert.issued_lookup import REVOKED, UNKNOWN, issued_certificate_status
    leaf = keyless[3]
    with app.app_context():
        ca = db.session.get(CA, keyless[2])
        twin = CA(refid=f'twin-{ca.id}', descr='twin', crt=ca.crt, subject=ca.subject, issuer=ca.issuer)
        db.session.add(twin)
        db.session.commit()
        twin_id = twin.id
        assert issued_certificate_status(twin, leaf)[1] == UNKNOWN
    _upload(auth_client, keyless, [(leaf.serial_number, KC)], 47)
    with app.app_context():
        assert issued_certificate_status(db.session.get(CA, twin_id), leaf)[1] == REVOKED


@pytest.mark.parametrize('named_by', ['issuer', 'namesake', 'record of the namesake'])
def test_without_its_pem_any_ca_of_its_issuer_name_closes_it(app, auth_client, keyless, named_by):
    """As the revocation records do: nothing tells the namesakes apart."""
    import base64
    from tests.test_external_crl import _make_offline_root
    leaf = keyless[3]
    name = keyless[1].subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value
    assert _enrol(auth_client, leaf) == 201
    key, cert = _make_offline_root(name)
    with app.app_context():
        # Stored directly: an import of the same name takes the first one's record
        namesake = CA(refid=f'namesake-{keyless[2]}', descr='namesake', crt=base64.b64encode(_pem(cert).encode()).decode(),
                      subject=cert.subject.rfc4514_string(), issuer=cert.issuer.rfc4514_string())
        db.session.add(namesake)
        db.session.flush()
        other = (key, cert, namesake.id)
        AuthCertificate.query.order_by(AuthCertificate.id.desc()).first().cert_pem = None
        Certificate.query.filter_by(serial_number=str(leaf.serial_number)).delete()
        db.session.commit()
    assert _login(app, leaf) == 200
    if named_by == 'record of the namesake':
        with app.app_context():
            db.session.add(RevokedSerial(caref=f'namesake-{keyless[2]}', serial_number=str(leaf.serial_number),
                                         revoke_reason='keyCompromise', valid_to=datetime(2090, 1, 1)))
            db.session.commit()
    else:
        _upload(auth_client, other if named_by == 'namesake' else keyless, [(leaf.serial_number, KC)], 47)
    assert _login(app, leaf) == 401


class TestAnIntermediateTheCRLOfItsRootNames:

    @pytest.fixture
    def intermediate(self, auth_client, keyless):
        root_key, root_cert, _, _ = keyless
        now, key = datetime.now(timezone.utc), ec.generate_private_key(ec.SECP256R1())
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(
                    x509.NameOID.COMMON_NAME, f'Intermediate {x509.random_serial_number()}')]))
                .issuer_name(root_cert.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=900))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
                               critical=False)
                .sign(root_key, hashes.SHA256()))
        pem = _pem(cert) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        r = auth_client.post('/api/v2/cas/import', data={'pem_content': pem, 'name': 'Intermediate'})
        assert r.status_code in (200, 201), r.data
        return cert, r.get_json()['data']['id'], _leaf(key, cert, 'below')

    def _issue(self, client, ca_id, cn):
        return client.post('/api/v2/certificates', json={
            'cn': cn, 'ca_id': ca_id, 'validity_days': 30}).status_code

    def test_neither_signs_in_nor_issues(self, app, auth_client, keyless, intermediate):
        cert, ca_id, leaf = intermediate
        assert _enrol(auth_client, leaf) == 201
        assert (_login(app, leaf), self._issue(auth_client, ca_id, 'a.below.test')) == (200, 201)
        _upload(auth_client, keyless, [(cert.serial_number, KC)], 47)
        assert _login(app, leaf) == 401
        assert self._issue(auth_client, ca_id, 'b.below.test') >= 400
        assert auth_client.get(f'/api/v2/cas/{ca_id}').get_json()['data']['revoked_in_chain'] is True
        # Still revocable in UCM: the uploaded CRL is not UCM's own decision
        with app.app_context():
            assert not db.session.get(CA, ca_id).is_revoked

    def test_the_list_of_cas_asks_once(self, app, auth_client, keyless, intermediate):
        """One statement for the whole list where no parent has an uploaded CRL."""
        from sqlalchemy import event
        seen = []

        def counted(_conn, _cursor, statement, *_):
            if 'crl_metadata' in statement:
                seen.append(statement)
        with app.app_context():
            engine = db.engine
            CRLMetadata.query.filter_by(is_external=True).update({'is_external': False})
            db.session.commit()
        event.listen(engine, 'before_cursor_execute', counted)
        try:
            assert auth_client.get('/api/v2/cas?per_page=100').status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', counted)
        assert len(seen) == 1


class TestACrossCertificateTheCRLOfItsIssuerNames:

    @pytest.fixture
    def crosses(self, app, keyless, create_ca):
        """Three cross-certificates of one CA, signed by the key-less one."""
        import base64
        from models.ca_cross_certificate import CACrossCertificate
        ca_id, now = create_ca(cn='Crossed')['id'], datetime.now(timezone.utc).replace(tzinfo=None)
        with app.app_context():
            caref, serials = db.session.get(CA, keyless[2]).refid, []
            for n in range(3):
                cert = _leaf(keyless[0], keyless[1], f'cross-{n}')
                serials.append(cert.serial_number)
                db.session.add(CACrossCertificate(
                    ca_id=ca_id, crt=base64.b64encode(_pem(cert).encode()).decode(),
                    fingerprint_sha256=cert.fingerprint(hashes.SHA256()).hex(), subject='CN=x', issuer='CN=y',
                    issuer_caref=caref, serial_number=str(cert.serial_number), served=n == 0,
                    valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=9)))
            db.session.commit()
        return ca_id, serials

    def _servable(self, app, ca_id):
        from models.ca_cross_certificate import CACrossCertificate
        from services.ca import cross_certs
        with app.app_context():
            rows = CACrossCertificate.query.filter_by(ca_id=ca_id).order_by(CACrossCertificate.id).all()
            return [row.servable for row in rows], cross_certs.served_for(db.session.get(CA, ca_id)) is not None

    def test_is_not_served(self, app, auth_client, keyless, crosses):
        ca_id, serials = crosses
        assert self._servable(app, ca_id) == ([True, True, True], True)
        _upload(auth_client, keyless, [(serials[0], KC), (0x1007, KC)], 47)
        assert self._servable(app, ca_id) == ([False, True, True], False)
        # Lifted or left out by a newer one: served again, nothing was written
        _upload(auth_client, keyless, [(serials[0], LIFTED)], 48, datetime.now(timezone.utc) + timedelta(seconds=2))
        assert self._servable(app, ca_id) == ([True, True, True], True)

    def test_a_list_reads_the_crl_once_per_issuer(self, app, auth_client, keyless, crosses):
        from sqlalchemy import event
        from models.ca_cross_certificate import CACrossCertificate
        _upload(auth_client, keyless, [(crosses[1][0], KC)], 47)
        seen = []

        def counted(_conn, _cursor, statement, *_):
            seen.append(statement)
        with app.test_request_context('/'):
            rows = CACrossCertificate.query.filter_by(ca_id=crosses[0]).order_by(CACrossCertificate.id).all()
            assert rows[0].servable is False
            event.listen(db.engine, 'before_cursor_execute', counted)
            try:
                assert [row.servable for row in rows] == [False, True, True]
            finally:
                event.remove(db.engine, 'before_cursor_execute', counted)
        assert seen == []

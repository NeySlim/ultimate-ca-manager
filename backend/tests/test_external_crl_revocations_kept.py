"""What the CRL uploaded for a key-less or offline CA revokes: the first CRL UCM signs for that CA
still carries it (RFC 5280 §3.3)."""
import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, Certificate, OCSPResponse, RevokedSerial, db
from models.auth_certificate import AuthCertificate
from models.crl import CRLMetadata
from tests.test_external_crl import _build_crl, _import_root_cert_only, _make_offline_root, _upload_pem

KC, HOLD = x509.ReasonFlags.key_compromise, x509.ReasonFlags.certificate_hold
LIFTED = x509.ReasonFlags.remove_from_crl
WHEN = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=3)
PASSWORD = 'Offline-Pass-2026!'


def _leaf(root_key, root_cert, cn):
    now, key = datetime.now(timezone.utc), ec.generate_private_key(ec.SECP256R1())
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
            .issuer_name(root_cert.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
                           critical=False)
            .sign(root_key, hashes.SHA256()))


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture
def keyless(app, auth_client):
    root_key, root_cert = _make_offline_root()
    ca = _import_root_cert_only(auth_client, root_cert)
    with app.app_context():
        floor = db.session.query(db.func.max(AuthCertificate.id)).scalar() or 0
    yield root_key, root_cert, ca['id'], _leaf(root_key, root_cert, 'laptop')
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.id > floor).delete()
        db.session.commit()


def _upload(client, keyless, entries, number, at=None):
    r = _upload_pem(client, keyless[2], _build_crl(
        keyless[0], keyless[1], entries=[(s, WHEN, reason) for s, reason in entries],
        number=number, this_update=at))
    assert r.status_code == 200, r.data


def _break(app, ca_id, **columns):
    with app.app_context():
        CRLMetadata.query.filter_by(ca_id=ca_id).update(columns)
        db.session.commit()


def _import_key(client, keyless):
    key = keyless[0].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode()
    r = client.post(f'/api/v2/cas/{keyless[2]}/key', json={'key': key})
    assert r.status_code == 200, r.data


def _sign(client, app, ca_id):
    """The entries of the CRL UCM signs now, by serial."""
    r = client.post(f'/api/v2/crl/{ca_id}/regenerate')
    assert r.status_code == 200, r.data
    from services.crl_service import CRLService
    with app.app_context():
        row = CRLService.get_latest_crl(ca_id)
        assert not row.is_external
        return {e.serial_number: e for e in x509.load_der_x509_crl(row.crl_der)}


def _reason(entry):
    try:
        return entry.extensions.get_extension_for_class(x509.CRLReason).value.reason
    except x509.ExtensionNotFound:
        return None


def _ocsp(app, ca_id, serial):
    from services.ocsp_service import OCSPService
    with app.app_context():
        return OCSPService._status_for_serial(db.session.get(CA, ca_id), serial)[1:]


def _offline(client, ca_id):
    r = client.post(f'/api/v2/cas/{ca_id}/offline', json={
        'password': PASSWORD, 'mode': 'password_protected', 'reason': 'x'})
    assert r.status_code == 200, r.data


def _online(client, ca_id):
    r = client.post(f'/api/v2/cas/{ca_id}/restore', json={'password': PASSWORD})
    assert r.status_code == 200, r.data


class TestTheFirstCRLSignedHereCarriesTheUploadedOne:

    def test_after_the_key_is_imported(self, app, auth_client, keyless):
        serial = keyless[3].serial_number
        _upload(auth_client, keyless, [(serial, KC), (0x1007, None), (0x1008, HOLD)], 47)
        _import_key(auth_client, keyless)
        for _ in range(2):  # and the one after it
            entries = _sign(auth_client, app, keyless[2])
            assert set(entries) == {serial, 0x1007, 0x1008}
            assert entries[serial].revocation_date_utc == WHEN
            assert [_reason(entries[s]) for s in (serial, 0x1007, 0x1008)] == [KC, None, HOLD]
        assert _ocsp(app, keyless[2], serial) == ('revoked', WHEN.replace(tzinfo=None), KC)

    def test_after_an_offline_ca_comes_back(self, app, auth_client, create_ca):
        ca_id = create_ca(cn='Offline then back')['id']
        with app.app_context():
            from utils.key_codec import load_pem_bytes
            row = db.session.get(CA, ca_id)
            key = serialization.load_pem_private_key(load_pem_bytes(row.prv, context='t'), None)
            cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        _offline(auth_client, ca_id)
        _upload(auth_client, (key, cert, ca_id), [(0x2001, KC)], 40)
        _online(auth_client, ca_id)
        assert set(_sign(auth_client, app, ca_id)) == {0x2001}
        assert _ocsp(app, ca_id, 0x2001)[0] == 'revoked'

    def test_the_invalidity_date_is_kept(self, app, auth_client, keyless):
        since = WHEN - timedelta(days=30)
        entry = (x509.RevokedCertificateBuilder().serial_number(0x3001).revocation_date(WHEN)
                 .add_extension(x509.CRLReason(KC), critical=False)
                 .add_extension(x509.InvalidityDate(since.replace(tzinfo=None)), critical=False).build())
        now = datetime.now(timezone.utc)
        crl = (x509.CertificateRevocationListBuilder().issuer_name(keyless[1].subject)
               .last_update(now).next_update(now + timedelta(days=7)).add_revoked_certificate(entry)
               .add_extension(x509.CRLNumber(5), critical=False).sign(keyless[0], hashes.SHA256()))
        r = _upload_pem(auth_client, keyless[2], crl.public_bytes(serialization.Encoding.PEM))
        assert r.status_code == 200, r.data
        _import_key(auth_client, keyless)
        kept = _sign(auth_client, app, keyless[2])[0x3001]
        value = kept.extensions.get_extension_for_class(x509.InvalidityDate).value
        assert value.invalidity_date == since.replace(tzinfo=None)

    def test_an_unreadable_uploaded_crl_is_never_signed_over(self, app, auth_client, keyless):
        _upload(auth_client, keyless, [(0x3002, KC)], 47)
        _break(app, keyless[2], crl_der=b'broken', crl_pem='broken')
        _import_key(auth_client, keyless)
        r = auth_client.post(f'/api/v2/crl/{keyless[2]}/regenerate')
        assert (r.status_code, '#47' in r.get_json()['message']) == (409, True), r.data
        with app.app_context():
            assert CRLMetadata.query.filter_by(ca_id=keyless[2], is_external=False).count() == 0

    def test_the_pem_answers_for_a_der_that_does_not_read(self, app, auth_client, keyless):
        _upload(auth_client, keyless, [(0x3005, KC)], 47)
        _break(app, keyless[2], crl_der=b'broken')
        _import_key(auth_client, keyless)
        assert set(_sign(auth_client, app, keyless[2])) == {0x3005}

    def test_an_entry_of_another_issuer_is_left_out(self, app, auth_client, keyless):
        """An indirect CRL: certificateIssuer holds for the entries after it too (RFC 5280 §5.3.3)."""
        def entry(serial, issuer=None):
            builder = x509.RevokedCertificateBuilder().serial_number(serial).revocation_date(WHEN)
            if issuer is not None:
                builder = builder.add_extension(x509.CertificateIssuer([x509.DirectoryName(issuer)]), critical=True)
            return builder.build()
        other = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Another issuer')])
        now = datetime.now(timezone.utc)
        crl = (x509.CertificateRevocationListBuilder().issuer_name(keyless[1].subject)
               .last_update(now).next_update(now + timedelta(days=7)).add_extension(x509.CRLNumber(5), critical=False))
        for one in (entry(0x3101), entry(0x3102, other), entry(0x3103), entry(0x3104, keyless[1].subject)):
            crl = crl.add_revoked_certificate(one)
        r = _upload_pem(auth_client, keyless[2],
                        crl.sign(keyless[0], hashes.SHA256()).public_bytes(serialization.Encoding.PEM))
        assert r.status_code == 200, r.data
        assert _ocsp(app, keyless[2], 0x3103)[0] == 'unknown'
        _import_key(auth_client, keyless)
        assert set(_sign(auth_client, app, keyless[2])) == {0x3101, 0x3104}

    def test_a_crl_signed_by_an_earlier_release_without_them_is_made_good(self, app, auth_client, keyless):
        """Final revocations only: a suspension may have been lifted since."""
        _upload(auth_client, keyless, [(0x3003, KC), (0x3004, HOLD), (0x3006, KC)], 47)
        _import_key(auth_client, keyless)
        _sign(auth_client, app, keyless[2])
        with app.app_context():
            caref = db.session.get(CA, keyless[2]).refid
            # One of them is known already: the others are still looked for
            RevokedSerial.query.filter(RevokedSerial.caref == caref,
                                       RevokedSerial.serial_number != str(0x3006)).delete()
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            db.session.add(OCSPResponse(ca_id=keyless[2], cert_serial='3003', response_der=b'x', status='good',
                                        this_update=now, next_update=now + timedelta(days=1)))
            db.session.commit()
        assert set(_sign(auth_client, app, keyless[2])) == {0x3003, 0x3006}
        with app.app_context():
            assert OCSPResponse.query.filter_by(ca_id=keyless[2]).count() == 0

    def test_ten_thousand_entries_take_no_statement_each(self, app, auth_client, keyless):
        from sqlalchemy import event
        _upload(auth_client, keyless, [(0x500000 + n, KC) for n in range(10000)], 47)
        _import_key(auth_client, keyless)
        count = []
        with app.app_context():
            engine = db.engine

        def counted(*_):
            count.append(1)
        event.listen(engine, 'before_cursor_execute', counted)
        try:
            assert len(_sign(auth_client, app, keyless[2])) == 10000
        finally:
            event.remove(engine, 'before_cursor_execute', counted)
        assert len(count) < 200


class TestSuspensions:

    def test_a_hold_a_newer_uploaded_crl_lifted_is_not_revoked(self, app, auth_client, keyless):
        early = datetime.now(timezone.utc) - timedelta(hours=2)
        _upload(auth_client, keyless, [(0x4001, HOLD), (0x4002, HOLD)], 47, early)
        _upload(auth_client, keyless, [(0x4002, LIFTED)], 48)
        assert _ocsp(app, keyless[2], 0x4002)[0] == 'unknown'
        _import_key(auth_client, keyless)
        assert _sign(auth_client, app, keyless[2]) == {}
        for serial in (0x4001, 0x4002):
            assert _ocsp(app, keyless[2], serial)[0] == 'unknown'

    def test_a_hold_kept_here_is_lifted_by_the_next_uploaded_crl(self, app, auth_client, keyless):
        """Its record and the certificate marked from it; a hold set in UCM stays."""
        from services.cert.issued_lookup import apply_persisted_revocations
        leaf, own = keyless[3], _leaf(keyless[0], keyless[1], 'held-here')
        for cert in (leaf, own):
            r = auth_client.post('/api/v2/certificates/import',
                                 data={'pem_content': _pem(cert), 'name': f'h-{cert.serial_number}'})
            assert r.status_code in (200, 201), r.data
        _upload(auth_client, keyless, [(leaf.serial_number, HOLD), (0x4003, KC)], 47)
        _import_key(auth_client, keyless)
        assert set(_sign(auth_client, app, keyless[2])) == {leaf.serial_number, 0x4003}

        def row(cert):
            return Certificate.query.filter_by(serial_number=str(cert.serial_number)).one()
        with app.app_context():
            apply_persisted_revocations()
            db.session.commit()
            assert row(leaf).revoked
            own_id = row(own).id
        r = auth_client.post(f'/api/v2/certificates/{own_id}/revoke', json={'reason': 'certificateHold'})
        assert r.status_code == 200, r.data
        _offline(auth_client, keyless[2])
        _upload(auth_client, keyless, [(0x4003, KC)], 90, datetime.now(timezone.utc) + timedelta(seconds=2))
        assert _ocsp(app, keyless[2], leaf.serial_number)[0] == 'good'
        with app.app_context():
            assert not row(leaf).revoked
            assert row(leaf).revoke_reason is None
            assert row(own).revoked
        _online(auth_client, keyless[2])
        assert set(_sign(auth_client, app, keyless[2])) == {own.serial_number, 0x4003}


    def _recorded_hold(self, app, auth_client, keyless):
        """The laptop on hold by an uploaded CRL, recorded and marked, its CA offline again."""
        from services.cert.issued_lookup import apply_persisted_revocations
        leaf = keyless[3]
        r = auth_client.post('/api/v2/certificates/import', data={'pem_content': _pem(leaf), 'name': 'held'})
        assert r.status_code in (200, 201), r.data
        _upload(auth_client, keyless, [(leaf.serial_number, HOLD)], 47)
        _import_key(auth_client, keyless)
        _sign(auth_client, app, keyless[2])
        with app.app_context():
            apply_persisted_revocations()
            db.session.commit()
        _offline(auth_client, keyless[2])
        return leaf

    def test_a_hold_kept_here_is_made_final_by_the_next_uploaded_crl(self, app, auth_client, keyless):
        leaf = self._recorded_hold(app, auth_client, keyless)
        final = WHEN + timedelta(days=1)
        r = _upload_pem(auth_client, keyless[2], _build_crl(
            keyless[0], keyless[1], entries=[(leaf.serial_number, final, KC)], number=90,
            this_update=datetime.now(timezone.utc) + timedelta(seconds=2)))
        assert r.status_code == 200, r.data
        expected = final.replace(tzinfo=None)
        assert _ocsp(app, keyless[2], leaf.serial_number) == ('revoked', expected, KC)
        with app.app_context():
            row = Certificate.query.filter_by(serial_number=str(leaf.serial_number)).one()
            record = RevokedSerial.query.filter_by(serial_number=str(leaf.serial_number)).one()
            assert (row.revoked, row.revoke_reason, row.revoked_at) == (True, 'keyCompromise', expected)
            assert (record.revoke_reason, record.revoked_at) == ('keyCompromise', expected)

    def test_a_hold_the_row_has_on_its_own_date_is_not_lifted(self, app, auth_client, keyless):
        leaf = self._recorded_hold(app, auth_client, keyless)
        with app.app_context():
            Certificate.query.filter_by(serial_number=str(leaf.serial_number)).update(
                {'revoked_at': datetime(2026, 1, 2)})
            db.session.commit()
        _upload(auth_client, keyless, [], 90, datetime.now(timezone.utc) + timedelta(seconds=2))
        with app.app_context():
            assert Certificate.query.filter_by(serial_number=str(leaf.serial_number)).one().revoked


class TestADecisionMadeHere:

    def _held(self, app, auth_client, keyless, here, uploaded, deleted=False):
        """The entry of a certificate revoked here for *here* and uploaded as *uploaded*."""
        leaf = keyless[3]
        r = auth_client.post('/api/v2/certificates/import', data={'pem_content': _pem(leaf), 'name': 'both'})
        assert r.status_code in (200, 201), r.data
        with app.app_context():
            cert_id = Certificate.query.filter_by(serial_number=str(leaf.serial_number)).one().id
        r = auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': here})
        assert r.status_code == 200, r.data
        if deleted:
            assert auth_client.delete(f'/api/v2/certificates/{cert_id}').status_code in (200, 204)
        _upload(auth_client, keyless, [(leaf.serial_number, uploaded)], 47)
        _import_key(auth_client, keyless)
        entries = _sign(auth_client, app, keyless[2])
        assert set(entries) == {leaf.serial_number}
        entry = entries[leaf.serial_number]
        assert _ocsp(app, keyless[2], leaf.serial_number)[2] == _reason(entry)
        return entry

    @pytest.mark.parametrize('deleted', [False, True])
    @pytest.mark.parametrize('uploaded', [KC, HOLD])
    def test_keeps_its_date_and_reason(self, app, auth_client, keyless, uploaded, deleted):
        entry = self._held(app, auth_client, keyless, 'superseded', uploaded, deleted)
        assert _reason(entry) is x509.ReasonFlags.superseded
        assert entry.revocation_date_utc > WHEN

    def test_a_hold_gives_way_to_a_final_revocation(self, app, auth_client, keyless):
        entry = self._held(app, auth_client, keyless, 'certificateHold', KC)
        assert (_reason(entry), entry.revocation_date_utc) == (KC, WHEN)

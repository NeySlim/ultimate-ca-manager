"""The entries of an external CRL are revocations of the CA's register: the inventory, OCSP and mTLS
answer them, the first CRL UCM signs carries them, and a CRL that drops one is refused (RFC 5280 §3.3, §5)."""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from models import CA, AuditLog, Certificate, RevokedSerial, db
from models.crl import CRLMetadata
from models.revoked_serial import NO_KNOWN_EXPIRY
from services.crl import CRLService, register
from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.conftest import get_json
from tests.test_revocation_external_crl_ca import BASE, _ca_cert, _crl, _import, _key, _key_pem, _upload

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
R = x509.ReasonFlags


def _ago(**delta):
    return datetime.now(timezone.utc).replace(microsecond=0) - timedelta(**delta)


def _leaf(root_key, root_cert, days=90, key=None):
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'leaf {uuid.uuid4().hex[:8]}')]))
            .issuer_name(root_cert.subject).public_key((key or _key()).public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=100)).not_valid_after(now + timedelta(days=days))
            .sign(root_key, hashes.SHA256()))


def _stored(app, root, leaf):
    with app.app_context():
        row = Certificate(
            refid=f'reg-{uuid.uuid4().hex[:12]}', descr=leaf.subject.rfc4514_string(), caref=root['refid'],
            crt=base64.b64encode(leaf.public_bytes(serialization.Encoding.PEM)).decode(),
            serial_number=str(leaf.serial_number), subject=leaf.subject.rfc4514_string(),
            issuer=leaf.issuer.rfc4514_string(), revoked=False,
            valid_from=leaf.not_valid_before_utc.replace(tzinfo=None),
            valid_to=leaf.not_valid_after_utc.replace(tzinfo=None))
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.fixture
def root(auth_client):
    key = _key()
    cert = _ca_cert(f'Register Root {uuid.uuid4().hex[:8]}', key)
    return dict(_import(auth_client, cert), key=key, cert=cert)


def _entries_of(crl_row):
    return {e.serial_number: e for e in x509.load_der_x509_crl(crl_row.crl_der)}


def _give_key(app, root):
    """The key imported later."""
    with app.app_context():
        ca = db.session.get(CA, root['id'])
        ca.prv = base64.b64encode(_key_pem(root['key']).encode()).decode()
        db.session.commit()


def _record(root, serial):
    return RevokedSerial.query.filter_by(caref=root['refid'], serial_number=str(serial)).one_or_none()


def test_the_entries_revoke_the_inventory_ocsp_and_mtls(app, auth_client, root):
    leaf, unknown = _leaf(root['key'], root['cert']), x509.random_serial_number()
    cert_id, when, invalid = _stored(app, root, leaf), _ago(hours=5), _ago(days=9)
    r = _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=7, entries=[
        (leaf.serial_number, when, R.key_compromise, invalid), (unknown, when, R.superseded, None)]))
    assert r.status_code == 200, r.data[:300]
    detail = get_json(auth_client.get(f'/api/v2/certificates/{cert_id}'))['data']
    assert detail['revoked'] is True and detail['revoke_reason'] == 'keyCompromise'
    listed = get_json(auth_client.get('/api/v2/certificates?status=revoked&per_page=100'))['data']
    assert cert_id in [c['id'] for c in listed]
    with app.app_context():
        naive = when.replace(tzinfo=None)
        known, other = _record(root, leaf.serial_number), _record(root, unknown)
        assert (known.revoked_at, known.revoke_reason, known.invalidity_at, known.certificate_id) == (
            naive, 'keyCompromise', invalid.replace(tzinfo=None), cert_id)
        assert known.valid_to == leaf.not_valid_after_utc.replace(tzinfo=None) and known.published
        assert (other.revoked_at, other.revoke_reason, other.valid_to) == (naive, 'superseded', NO_KNOWN_EXPIRY)
        assert other.to_dict()['valid_to'] is None
        from services.cert.issued_lookup import REVOKED, issued_certificate_status
        ca = db.session.get(CA, root['id'])
        assert issued_certificate_status(ca, leaf)[1] == REVOKED
        assert [a.resource_id for a in AuditLog.query.filter_by(action='cert_revoked', resource_id=str(cert_id))]


def test_the_login_with_a_certificate_its_uploaded_crl_revokes_is_refused(app, auth_client, root):
    from models import User
    from models.auth_certificate import AuthCertificate
    from services.mtls_auth_service import MTLSAuthService
    leaf = _leaf(root['key'], root['cert'])
    _stored(app, root, leaf)
    with app.app_context():
        user = User(username=f'reg{uuid.uuid4().hex[:8]}', email=f'{uuid.uuid4().hex[:8]}@example.com', role='viewer')
        user.set_password('Register-Pass-42!')
        db.session.add(user)
        db.session.flush()
        db.session.add(AuthCertificate(
            user_id=user.id, cert_serial=format(leaf.serial_number, 'x'), cert_subject=leaf.subject.rfc4514_string(),
            cert_issuer=leaf.issuer.rfc4514_string(), cert_pem=leaf.public_bytes(serialization.Encoding.PEM),
            cert_fingerprint=leaf.fingerprint(hashes.SHA256()).hex(), enabled=True))
        db.session.commit()
        pem = leaf.public_bytes(serialization.Encoding.PEM).decode()
        assert _login(MTLSAuthService, pem) == user.id
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (leaf.serial_number, _ago(hours=1), R.key_compromise, None)])).status_code == 200
    with app.app_context():
        assert _login(MTLSAuthService, pem) is None


def _login(service, pem):
    from services.certificate_parser import CertificateParser
    info = CertificateParser.extract_certificate_info(x509.load_pem_x509_certificate(pem.encode()))
    user = service.authenticate_certificate(info)[0]
    return user.id if user is not None else None


def test_the_first_crl_ucm_signs_carries_every_entry_above_the_uploaded_number(app, auth_client, root):
    serials = [x509.random_serial_number() for _ in range(3)]
    when = _ago(days=30)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=40, entries=[
        (serials[0], when, R.key_compromise, _ago(days=31)), (serials[1], when, None, None),
        (serials[2], when, R.certificate_hold, None)])).status_code == 200
    _give_key(app, root)
    with app.app_context():
        signed = CRLService.generate_crl(root['id'])
        entries = _entries_of(signed)
        assert signed.crl_number > 40 and not signed.is_external
        assert set(entries) == set(serials)
        assert entries[serials[0]].revocation_date_utc == when
        assert entries[serials[0]].extensions.get_extension_for_class(x509.InvalidityDate).value.invalidity_date
        assert entries[serials[2]].extensions.get_extension_for_class(x509.CRLReason).value.reason == R.certificate_hold


def _forget_register(row_id, root):
    """A CRL served by the release before: its entries were never recorded."""
    RevokedSerial.query.filter_by(caref=root['refid']).delete()
    db.session.get(CRLMetadata, row_id).entries_recorded = None
    db.session.commit()


def _served(root):
    return CRLMetadata.query.filter_by(ca_id=root['id']).order_by(CRLMetadata.crl_number.desc()).first()


@pytest.mark.parametrize('by', ['scheduler', 'signature'])
def test_a_crl_served_before_the_upgrade_is_taken_up(app, auth_client, root, by):
    leaf = _leaf(root['key'], root['cert'])
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (leaf.serial_number, _ago(hours=1), R.key_compromise, None)])).status_code == 200
    cert_id = _stored(app, root, leaf)
    with app.app_context():
        _forget_register(_served(root).id, root)
    if by == 'signature':
        _give_key(app, root)
        with app.app_context():
            assert leaf.serial_number in _entries_of(CRLService.generate_crl(root['id']))
    else:
        from services.crl_scheduler_task import CRLSchedulerTask
        with app.app_context():
            CRLSchedulerTask.execute()
    with app.app_context():
        assert _record(root, leaf.serial_number) is not None
        assert db.session.get(Certificate, cert_id).revoked is True


def test_a_recording_cut_short_is_finished_before_a_crl_is_signed(app, auth_client, root, monkeypatch):
    serials = sorted(x509.random_serial_number() for _ in range(5))
    monkeypatch.setattr(register, 'BATCH', 2)
    batch, calls = register._record_batch, []

    def cut(*args):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError('cut')
        return batch(*args)
    monkeypatch.setattr(register, '_record_batch', cut)
    r = _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (s, _ago(hours=1), R.superseded, None) for s in serials]))
    assert r.status_code == 200
    with app.app_context():
        assert RevokedSerial.query.filter_by(caref=root['refid']).count() == 2
    _give_key(app, root)
    with app.app_context():
        assert set(_entries_of(CRLService.generate_crl(root['id']))) == set(serials)


def _unreadable(app, root, pem='not a CRL'):
    """The CRL served can no longer be read, its entries never recorded; returns its row id."""
    with app.app_context():
        row = _served(root)
        _forget_register(row.id, root)
        row = db.session.get(CRLMetadata, row.id)
        row.crl_der, row.crl_pem = b'not a CRL', pem if pem is not None else row.crl_pem
        db.session.commit()
        from services.crl import external
        external._ENTRY_CACHE.clear()
        return row.id


def _uploaded(app, auth_client, root, serial=77, number=5):
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=number, entries=[
        (serial, _ago(hours=1), R.superseded, None)])).status_code == 200


def test_nothing_is_signed_over_an_external_crl_that_cannot_be_read(app, auth_client, root):
    """The refusal names its cause and the way out: a newer CRL, taken although the CA holds its key."""
    from services.crl import failures
    from services.crl_scheduler_task import CRLSchedulerTask
    _uploaded(app, auth_client, root)
    _give_key(app, root)
    newer = _crl(root['key'], root['cert'], number=6, entries=[(77, _ago(hours=1), R.superseded, None)])
    assert _upload(auth_client, root['id'], newer).status_code == 409  # UCM signs its CRLs
    row_id = _unreadable(app, root)
    with app.app_context():
        with pytest.raises(ValueError, match='cannot be read'):
            CRLService.generate_crl(root['id'])
        assert _served(root).id == row_id
        assert db.session.get(CA, root['id']).crl_failure == failures.CRL_UNREADABLE
        run = CRLSchedulerTask.execute()
        assert run['status'] == 'failed' and 'not recorded' in run['reason']
    r = auth_client.post(f"/api/v2/crl/{root['id']}/regenerate")
    assert r.status_code == 500 and 'cannot be read' in get_json(r)['message']
    assert 'Upload a newer complete CRL' in get_json(r)['message']
    assert get_json(auth_client.get(f"/api/v2/crl/{root['id']}"))['data']['signing_block'] == 'crl_unreadable'

    assert _upload(auth_client, root['id'], newer).status_code == 200
    with app.app_context():
        assert db.session.get(CA, root['id']).crl_failure is None
        assert 77 in _entries_of(CRLService.generate_crl(root['id']))


def test_a_newer_crl_replaces_an_unreadable_one_which_the_audit_names(app, auth_client, root):
    _uploaded(app, auth_client, root)
    _unreadable(app, root)
    with app.app_context():
        with pytest.raises(register.RegisterIncomplete):
            register.record_pending_crls(db.session.get(CA, root['id']))
    kept = x509.random_serial_number()
    r = _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=6, entries=[
        (kept, _ago(hours=1), R.superseded, None)]))
    assert r.status_code == 200 and get_json(r)['data']['unreadable_crls'] == 1
    assert 'could not be read' in get_json(r)['message']

    def named():
        return [a.details for a in AuditLog.query.filter_by(action='external_crl_unreadable', resource_type='ca',
                                                            resource_id=str(root['id']))]
    with app.app_context():
        told = named()
        assert len(told) == 1 and '#5' in told[0] and '#6' in told[0]
        assert root['id'] not in register.cas_with_pending_crls()
        assert _record(root, kept) is not None
        # A restore reads every uploaded CRL again: the one set aside does not come back in the way
        from services.backup.restore.revocations import read_uploaded_crls_again
        read_uploaded_crls_again()
        db.session.commit()
        register.record_pending_crls(db.session.get(CA, root['id']))
        assert root['id'] not in register.cas_with_pending_crls()


def test_an_unreadable_der_is_read_from_its_pem(app, auth_client, root):
    _uploaded(app, auth_client, root)
    row_id = _unreadable(app, root, pem=None)
    with app.app_context():
        from services.crl.external import _served_entries
        assert set(_served_entries(root['id'], row_id)) == {77}
        assert register.record_pending_crls(db.session.get(CA, root['id'])) == 1
        assert _record(root, 77) is not None


def _signed_again(root, crl_pem, edit):
    """*crl_pem* with the entries *edit* rewrote, signed again: what no builder of ours writes."""
    from asn1crypto import crl as asn1_crl
    from cryptography.hazmat.primitives.asymmetric import padding
    loaded = asn1_crl.CertificateList.load(x509.load_pem_x509_crl(crl_pem).public_bytes(serialization.Encoding.DER))
    edit(loaded['tbs_cert_list']['revoked_certificates'])
    loaded['signature'] = root['key'].sign(loaded['tbs_cert_list'].dump(force=True), padding.PKCS1v15(), hashes.SHA256())
    return x509.load_der_x509_crl(loaded.dump(force=True)).public_bytes(serialization.Encoding.PEM)


def test_an_entry_of_unknown_reason_loses_no_other(app, auth_client, root):
    """Taken by a release that did not read the reasons: it stays revoked, and the others with it."""
    first, odd, last = 71, 72, 73
    _uploaded(app, auth_client, root)
    der = x509.load_pem_x509_crl(_crl(root['key'], root['cert'], number=5, entries=[
        (s, _ago(hours=1), R.privilege_withdrawn if s == odd else R.superseded, None)
        for s in (first, odd, last)])).public_bytes(serialization.Encoding.DER)
    reason = bytes.fromhex('0603551d1504030a01')
    assert der.count(reason + b'\x09') == 1
    crl = x509.load_der_x509_crl(der.replace(reason + b'\x09', reason + b'\x07'))
    with app.app_context():
        row = _served(root)
        _forget_register(row.id, root)
        row = db.session.get(CRLMetadata, row.id)
        row.crl_der = crl.public_bytes(serialization.Encoding.DER)
        db.session.commit()
        register.record_pending_crls(db.session.get(CA, root['id']))
        assert {s: _record(root, s).revoke_reason for s in (first, odd, last)} == {
            first: 'superseded', odd: 'unspecified', last: 'superseded'}


@pytest.mark.parametrize('digits', [120, 5000])
def test_a_serial_too_long_for_the_register_stops_nothing(app, auth_client, root, caplog, digits):
    kept, long_one = x509.random_serial_number(), 10 ** digits
    crl = _crl(root['key'], root['cert'], number=5, entries=[
        (kept, _ago(hours=1), R.superseded, None), (72, _ago(hours=1), R.superseded, None)])

    def lengthen(entries):
        entries[1]['user_certificate'] = long_one
    with caplog.at_level('WARNING'):
        r = _upload(auth_client, root['id'], _signed_again(root, crl, lengthen))
    assert r.status_code == 200, r.data[:300]
    assert 'too long' in caplog.text
    _give_key(app, root)
    with app.app_context():
        assert root['id'] not in register.cas_with_pending_crls()
        assert [record.serial_number for record in RevokedSerial.query.filter_by(caref=root['refid'])] == [str(kept)]
        assert set(_entries_of(CRLService.generate_crl(root['id']))) == {kept}
        # Nor the deletion of the CA, which keeps what its CRLs list
        from services.crl.kept import to_keep
        CRLMetadata.query.filter_by(ca_id=root['id'], is_external=True).update({'entries_recorded': None})
        db.session.commit()
        assert {one.serial for one in to_keep(db.session.get(CA, root['id']))} == {kept}


def test_a_hold_leaves_with_the_crl_that_lists_it_no_more_and_a_local_hold_stays(app, auth_client, root):
    leaf, local = _leaf(root['key'], root['cert']), _leaf(root['key'], root['cert'])
    cert_id, local_id = _stored(app, root, leaf), _stored(app, root, local)
    held = (leaf.serial_number, _ago(hours=2), R.certificate_hold, None)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=1, entries=[held])).status_code == 200
    r = auth_client.post(f'/api/v2/certificates/{local_id}/revoke', data=json.dumps({'reason': 'certificateHold'}),
                         content_type='application/json')
    assert r.status_code == 200, r.data[:300]
    again = (leaf.serial_number, _ago(hours=1), R.certificate_hold, None)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=2, entries=[again])).status_code == 200
    with app.app_context():
        assert db.session.get(Certificate, cert_id).revoke_reason == 'certificateHold'
        assert _record(root, leaf.serial_number).revoked_at == again[1].replace(tzinfo=None)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=3)).status_code == 200
    with app.app_context():
        assert db.session.get(Certificate, cert_id).revoked is False
        assert _record(root, leaf.serial_number) is None
        assert db.session.get(Certificate, local_id).revoked is True
        assert _record(root, local.serial_number) is not None


def test_a_suspension_is_told_once_and_its_lift_too(app, auth_client, root, monkeypatch):
    from services import webhook_service
    told = []
    monkeypatch.setattr(webhook_service, 'emit_cert_revoked', lambda cert, **_: told.append(('revoked', cert['id'])))
    monkeypatch.setattr(webhook_service, 'emit_cert_unheld', lambda cert, **_: told.append(('unheld', cert['id'])))
    leaf = _leaf(root['key'], root['cert'])
    cert_id, held = _stored(app, root, leaf), (leaf.serial_number, _ago(hours=2), R.certificate_hold, None)

    def audits(action):
        with app.app_context():
            return AuditLog.query.filter_by(action=action, resource_id=str(cert_id)).count()
    for number in (1, 2, 3):
        assert _upload(auth_client, root['id'], _crl(
            root['key'], root['cert'], number=number, entries=[held])).status_code == 200
    assert (audits('cert_revoked'), told) == (1, [('revoked', cert_id)])
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=4)).status_code == 200
    assert (audits('certificate_unheld'), told[1:]) == (1, [('unheld', cert_id)])
    # Made final by a later CRL, it is told again
    for number, reason in ((5, R.certificate_hold), (6, R.key_compromise)):
        assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=number, entries=[
            (*held[:2], reason, None)])).status_code == 200
    assert (audits('cert_revoked'), told[2:]) == (3, [('revoked', cert_id)] * 2)


def test_a_lift_the_install_undoes_is_not_told(app, auth_client, root, monkeypatch):
    """The audit of a lift is in the transaction of the CRL that makes it."""
    from services.crl import external
    leaf = _leaf(root['key'], root['cert'])
    cert_id = _stored(app, root, leaf)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=1, entries=[
        (leaf.serial_number, _ago(hours=2), R.certificate_hold, None)])).status_code == 200
    follow = register.follow_holds

    def fail(*args):
        assert follow(*args) == [cert_id]
        raise RuntimeError('cut')
    monkeypatch.setattr(register, 'follow_holds', fail)
    with app.app_context():
        with pytest.raises(RuntimeError, match='cut'):
            external.ExternalCRLMixin.install_external_crl(root['id'], _crl(root['key'], root['cert'], number=2))
        db.session.rollback()
        assert db.session.get(Certificate, cert_id).revoked is True
        assert AuditLog.query.filter_by(action='certificate_unheld', resource_id=str(cert_id)).count() == 0


def test_a_revocation_taken_up_from_an_older_crl_drops_the_cached_good_answers(app, auth_client, root):
    from models import OCSPResponse
    leaf = _leaf(root['key'], root['cert'])
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (leaf.serial_number, _ago(hours=1), R.key_compromise, None)])).status_code == 200
    with app.app_context():
        _forget_register(_served(root).id, root)
        now = _ago().replace(tzinfo=None)
        db.session.add(OCSPResponse(ca_id=root['id'], cert_serial=f'{leaf.serial_number:x}:sha256', status='good',
                                    response_der=b'good', this_update=now, next_update=now + timedelta(hours=24)))
        db.session.commit()
        register.record_pending_crls(db.session.get(CA, root['id']))
        assert OCSPResponse.query.filter_by(ca_id=root['id']).count() == 0


def test_the_hold_of_the_served_crl_is_not_lifted_in_ucm(app, auth_client, root):
    leaf = _leaf(root['key'], root['cert'])
    cert_id = _stored(app, root, leaf)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (leaf.serial_number, _ago(hours=2), R.certificate_hold, None)])).status_code == 200
    r = auth_client.post(f'/api/v2/certificates/{cert_id}/unhold', data='{}', content_type='application/json')
    assert r.status_code == 409 and 'upload a newer CRL' in get_json(r)['message']


def test_a_ca_on_hold_stays_on_hold_once_ucm_signs_the_crl(app, auth_client, root):
    child_key = _key()
    child_cert = _ca_cert(f'Register Child {uuid.uuid4().hex[:8]}', child_key, root['cert'], root['key'])
    child = _import(auth_client, child_cert, child_key)
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (child_cert.serial_number, _ago(hours=2), R.certificate_hold, None)])).status_code == 200
    _give_key(app, root)
    with app.app_context():
        assert child_cert.serial_number in _entries_of(CRLService.generate_crl(root['id']))
        ca = db.session.get(CA, child['id'])
        assert ca.on_hold and ca.chain_block() == 'hold' and not ca.is_revoked


def test_a_cross_certificate_the_crl_lists_is_revoked_and_no_longer_served(app, auth_client, root):
    from models.ca_cross_certificate import CACrossCertificate
    own_key = _key()
    own = _import(auth_client, _ca_cert(f'Register Own {uuid.uuid4().hex[:8]}', own_key), own_key)
    cross = _ca_cert('Register Cross', own_key, root['cert'], root['key'])
    with app.app_context():
        db.session.add(CACrossCertificate(
            ca_id=own['id'], crt=base64.b64encode(cross.public_bytes(serialization.Encoding.PEM)).decode(),
            fingerprint_sha256=cross.fingerprint(hashes.SHA256()).hex(), subject=cross.subject.rfc4514_string(),
            issuer=cross.issuer.rfc4514_string(), issuer_caref=root['refid'], serial_number=str(cross.serial_number),
            valid_from=cross.not_valid_before_utc.replace(tzinfo=None),
            valid_to=cross.not_valid_after_utc.replace(tzinfo=None), served=True))
        db.session.commit()
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (cross.serial_number, _ago(hours=2), R.key_compromise, None)])).status_code == 200
    with app.app_context():
        row = CACrossCertificate.query.filter_by(ca_id=own['id']).one()
        assert (row.revoked, row.served, row.revoke_reason) == (True, False, 'keyCompromise')
        assert _record(root, cross.serial_number).valid_to == cross.not_valid_after_utc.replace(tzinfo=None)


# ----------------------------------------------------------- a CRL that drops a known revocation

def _refusal(r):
    assert r.status_code == 409, r.data[:300]
    return get_json(r)['details']['missing_revocations']


def test_a_crl_without_a_known_revocation_is_refused_named_and_installed_on_confirmation(app, auth_client, root):
    leaf, kept = _leaf(root['key'], root['cert']), _leaf(root['key'], root['cert'])
    cert_id, kept_id = _stored(app, root, leaf), _stored(app, root, kept)
    for one in (cert_id, kept_id):
        assert auth_client.post(f'/api/v2/certificates/{one}/revoke', data=json.dumps({'reason': 'keyCompromise'}),
                                content_type='application/json').status_code == 200
    crl = _crl(root['key'], root['cert'], number=1, entries=[(kept.serial_number, _ago(hours=1), R.superseded, None)])
    refused = _upload(auth_client, root['id'], crl)
    report = _refusal(refused)
    assert report['count'] == 1
    item = report['items'][0]
    assert (item['kind'], item['id'], item['serial_number']) == ('certificate', cert_id, format(leaf.serial_number, 'x'))
    assert item['revoked_at'] and item['reason'] == 'keyCompromise'
    assert format(leaf.serial_number, 'x') in get_json(refused)['message']
    with app.app_context():
        assert _served(root) is None
    # A confirmation of another list confirms nothing
    assert _upload(auth_client, root['id'], crl, confirm_missing='0' * 32).status_code == 409
    done = _upload(auth_client, root['id'], crl, confirm_missing=report['fingerprint'])
    assert done.status_code == 200 and get_json(done)['data']['missing_count'] == 1
    left = get_json(auth_client.get(f"{BASE}/{root['id']}/crl/missing"))['data']
    assert left['count'] == 1 and left['items'][0]['id'] == cert_id
    csv = auth_client.get(f"{BASE}/{root['id']}/crl/missing?format=csv")
    assert csv.mimetype == 'text/csv' and format(leaf.serial_number, 'x') in csv.get_data(as_text=True)
    # What the next CRL must carry: the revocation already listed too
    whole_list = get_json(auth_client.get(f"{BASE}/{root['id']}/crl/missing?all=true"))['data']['items']
    assert {item['id'] for item in whole_list} == {cert_id, kept_id}
    # The list stays until a CRL carries the serial, whatever its date
    whole = _crl(root['key'], root['cert'], number=2, entries=[
        (kept.serial_number, _ago(hours=1), R.superseded, None),
        (leaf.serial_number, _ago(days=2), R.key_compromise, None)])
    assert _upload(auth_client, root['id'], whole).status_code == 200
    assert get_json(auth_client.get(f"{BASE}/{root['id']}/crl/missing"))['data']['count'] == 0


def test_the_list_names_a_certificate_only_to_who_may_read_it(app, auth_client, root, world):  # noqa: F811
    leaf = _leaf(root['key'], root['cert'])
    cert_id = _stored(app, root, leaf)
    auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', data=json.dumps({'reason': 'keyCompromise'}),
                     content_type='application/json')

    def item(*permissions):
        user = world.login(world.user(custom_role=world.role(permissions=permissions)))[0]
        return get_json(user.get(f"{BASE}/{root['id']}/crl/missing"))['data']['items'][0]
    named, bare = item('read:crl', 'read:certificates'), item('read:crl')
    assert (named['id'], bare['id'], bare['name']) == (cert_id, None, None) and named['name']
    assert bare['serial_number'] == named['serial_number'] and bare['kind'] == 'certificate'


def test_a_hold_does_not_stand_for_a_final_revocation(app, auth_client, root):
    leaf = _leaf(root['key'], root['cert'])
    cert_id = _stored(app, root, leaf)
    auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', data=json.dumps({'reason': 'keyCompromise'}),
                     content_type='application/json')
    report = _refusal(_upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (leaf.serial_number, _ago(hours=1), R.certificate_hold, None)])))
    assert report['count'] == 1


def test_an_entry_of_unknown_expiry_is_named_once_and_its_record_kept(app, auth_client, root):
    serial = x509.random_serial_number()
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=1, entries=[
        (serial, _ago(days=400), R.superseded, None)])).status_code == 200
    second = _crl(root['key'], root['cert'], number=2)
    report = _refusal(_upload(auth_client, root['id'], second))
    assert report['items'][0]['expiry_known'] is False and report['items'][0]['kind'] == 'unknown'
    assert _upload(auth_client, root['id'], second, confirm_missing=report['fingerprint']).status_code == 200
    # Its certificate may have expired: nothing more is asked, and the register keeps it
    assert get_json(auth_client.get(f"{BASE}/{root['id']}/crl/missing"))['data']['count'] == 0
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=3)).status_code == 200
    with app.app_context():
        assert _record(root, serial) is not None


def test_an_expired_revocation_is_not_asked_of_the_crl(app, auth_client, root):
    leaf = _leaf(root['key'], root['cert'], days=-1)
    with app.app_context():
        db.session.add(RevokedSerial(
            caref=root['refid'], serial_number=str(leaf.serial_number), revoked_at=_ago(days=9).replace(tzinfo=None),
            revoke_reason='keyCompromise', valid_to=_ago(days=1).replace(tzinfo=None)))
        db.session.commit()
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'])).status_code == 200


def test_the_expiry_of_a_certificate_imported_later_is_taken_up(app, auth_client, root):
    leaf = _leaf(root['key'], root['cert'])
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], entries=[
        (leaf.serial_number, _ago(hours=1), R.superseded, None)])).status_code == 200
    r = auth_client.post('/api/v2/certificates/import', data={
        'pem_content': leaf.public_bytes(serialization.Encoding.PEM).decode(), 'name': 'later'})
    assert r.status_code in (200, 201), r.data[:300]
    with app.app_context():
        record = _record(root, leaf.serial_number)
        row = Certificate.query.filter_by(serial_number=str(leaf.serial_number)).one()
        assert row.revoked is True
        assert record.valid_to == leaf.not_valid_after_utc.replace(tzinfo=None)


def test_a_large_crl_is_recorded_by_batches(app, auth_client, root, monkeypatch):
    now = _ago(hours=1)
    entries = [x509.RevokedCertificateBuilder().serial_number(n).revocation_date(now).build()
               for n in range(1, 5001)]
    crl = (x509.CertificateRevocationListBuilder(revoked_certificates=entries)
           .issuer_name(root['cert'].subject).last_update(now).next_update(now + timedelta(days=9))
           .add_extension(x509.CRLNumber(1), critical=False).sign(root['key'], hashes.SHA256()))
    yields = []
    monkeypatch.setattr(register.time, 'sleep', lambda seconds: yields.append(seconds))
    assert _upload(auth_client, root['id'], crl.public_bytes(serialization.Encoding.PEM)).status_code == 200
    with app.app_context():
        assert RevokedSerial.query.filter_by(caref=root['refid']).count() == 5000
        assert len([y for y in yields if y == 0]) >= 5000 // register.BATCH
    _give_key(app, root)
    with app.app_context():
        assert len(_entries_of(CRLService.generate_crl(root['id']))) == 5000


def test_the_hold_made_by_the_crl_of_a_twin_ends_with_the_crl_of_the_other(app, auth_client, root):
    """Two records of one CA share its key, its register and its CRLs."""
    assert _upload(auth_client, root['id'], _crl(root['key'], root['cert'], number=1, entries=[
        (88, _ago(hours=2), R.certificate_hold, None)])).status_code == 200
    with app.app_context():
        first = db.session.get(CA, root['id'])
        twin = CA(refid=str(uuid.uuid4()), descr=f'{first.descr} twin', serial=0, crt=first.crt, prv=None,
                  subject=first.subject, issuer=first.issuer, serial_number=first.serial_number, ski=first.ski,
                  valid_from=first.valid_from, valid_to=first.valid_to, imported_from='manual')
        db.session.add(twin)
        db.session.commit()
        twin_id = twin.id
        assert _record(root, 88) is not None
    assert _upload(auth_client, twin_id, _crl(root['key'], root['cert'], number=2)).status_code == 200
    with app.app_context():
        assert _record(root, 88) is None


def test_an_unreadable_crl_is_not_set_aside_for_another_unreadable_one(app, auth_client, root):
    for number in (5, 6):
        _uploaded(app, auth_client, root, number=number)
    with app.app_context():
        for row in CRLMetadata.query.filter_by(ca_id=root['id']):
            row.crl_der, row.crl_pem, row.entries_recorded = b'not a CRL', 'not a CRL', None
        db.session.commit()
        with pytest.raises(register.RegisterIncomplete):
            register.record_pending_crls(db.session.get(CA, root['id']))
        db.session.rollback()
        assert CRLMetadata.query.filter(CRLMetadata.ca_id == root['id'],
                                        CRLMetadata.entries_recorded.is_(True)).count() == 0


def test_a_hold_decided_in_ucm_is_looked_up_in_no_kept_crl(app, auth_client, root, monkeypatch):
    """Every kept CRL would be read again at each upload, the CA locked meanwhile."""
    local = _leaf(root['key'], root['cert'])
    local_id = _stored(app, root, local)
    r = auth_client.post(f'/api/v2/certificates/{local_id}/revoke', data=json.dumps({'reason': 'certificateHold'}),
                         content_type='application/json')
    assert r.status_code == 200, r.data[:300]
    asked = []
    real = register._uploads_that_held
    monkeypatch.setattr(register, '_uploads_that_held', lambda ca, holds: asked.append(holds) or real(ca, holds))
    for number in (1, 2):
        assert _upload(auth_client, root['id'],
                       _crl(root['key'], root['cert'], number=number)).status_code == 200
    assert not asked
    with app.app_context():
        assert _record(root, local.serial_number) is not None

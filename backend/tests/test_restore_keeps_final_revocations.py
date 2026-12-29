"""A replacing restore over a live instance loses no definitive revocation made since the archive: the
certificate or CA it puts back stays revoked, the record of one it removes stays, the report names them
and the next CRL lists them under a higher number (RFC 5280 §3.3, §5.2.3). SQLite and PostgreSQL."""
import base64
from datetime import datetime

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import db
from tests.test_restore_recorded_revocations import _record
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _orphans, _restore, _snapshot, _user, target,
)

SINCE = datetime(2026, 2, 3, 4, 5, 6)


def _revoke(row, reason='keyCompromise', record=True):
    row.revoked, row.revoke_reason, row.revoked_at = True, reason, SINCE
    if record:
        made = _record(row, reason)
        made.revoked_at = SINCE
    db.session.flush()


def _revoked_leaf(issuer, refid):
    row = _certificate_row(refid, issuer)
    _revoke(row)
    return row


def _serial(row):
    return x509.load_pem_x509_certificate(base64.b64decode(row.crt)).serial_number


def _next_crl(refid):
    from models import CA
    from services.crl import CRLService
    ca = CA.query.filter_by(refid=refid).one()
    row = CRLService.generate_crl(ca.id)
    return row.crl_number, {e.serial_number for e in x509.load_der_x509_crl(row.crl_der)}


def _named(results):
    kept = results['kept_revocations']
    return kept['count'], ' '.join(kept['names'])


@pytest.mark.parametrize('record', [True, False], ids=['recorded', 'row alone'])
def test_a_certificate_the_archive_holds_valid_stays_revoked(target, record):
    from models import Certificate
    _user('keeps-admin')
    issuer = _authority_row('keeps-ca')
    row = _certificate_row('keeps-put-back', issuer)
    serial = _serial(row)
    blob = _snapshot()
    _revoke(row, record=record)
    db.session.commit()
    before, _ = _next_crl('keeps-ca')

    results = _restore(blob)

    row = Certificate.query.filter_by(refid='keeps-put-back').one()
    assert (row.revoked, row.revoke_reason, row.revoked_at) == (True, 'keyCompromise', SINCE)
    count, names = _named(results)
    assert count == 1 and format(serial, 'x') in names and 'keeps-put-back' in names
    number, listed = _next_crl('keeps-ca')
    assert number > before and serial in listed


@pytest.mark.parametrize('record', [True, False], ids=['recorded', 'row alone'])
def test_a_certificate_the_archive_does_not_hold_leaves_its_revocation(target, record):
    from models import Certificate, RevokedSerial
    _user('leaves-admin')
    issuer = _authority_row('leaves-ca')
    blob = _snapshot()
    row = _certificate_row('leaves-since', issuer)
    serial = _serial(row)
    _revoke(row, record=record)
    db.session.commit()

    results = _restore(blob)

    assert Certificate.query.filter_by(refid='leaves-since').count() == 0
    kept = RevokedSerial.query.filter_by(caref='leaves-ca').one()
    assert (kept.revoke_reason, kept.revoked_at, kept.certificate_id) == ('keyCompromise', SINCE, None)
    assert _named(results)[0] == 1 and 'leaves-since' in _named(results)[1]
    assert serial in _next_crl('leaves-ca')[1]
    assert _orphans() == []


def test_a_ca_the_archive_holds_valid_stays_revoked(target):
    from models import CA, RevokedSerial
    from services.ca.ca_operations import CAOperationsMixin
    from tests.test_restore_replace_dependents import _stored_certificate, _stored_key
    from tests.test_revocation_external_crl_ca import _ca_cert, _key
    _user('sub-admin')
    root, root_key, root_cert = _authority_row('sub-root')
    key = _key()
    cert = _ca_cert('Restored Sub', key, root_cert, root_key)
    sub = CA(refid='sub-ca', descr='sub-ca', url_slug='sub-ca', caref=root.refid, crt=_stored_certificate(cert),
             prv=_stored_key(key), subject=cert.subject.rfc4514_string(), issuer=cert.issuer.rfc4514_string(),
             serial_number=str(cert.serial_number), valid_to=cert.not_valid_after_utc.replace(tzinfo=None))
    db.session.add(sub)
    blob = _snapshot()
    CAOperationsMixin.revoke_ca(sub.id, reason='cessationOfOperation')

    results = _restore(blob)

    sub = CA.query.filter_by(refid='sub-ca').one()
    assert sub.revoked is True and sub.revoke_reason == 'cessationOfOperation' and sub.is_revoked
    assert RevokedSerial.query.filter_by(caref='sub-root', serial_number=str(cert.serial_number)).count() == 1
    assert _named(results)[0] == 1 and 'sub-ca' in _named(results)[1]
    assert cert.serial_number in _next_crl('sub-root')[1]


def test_a_ca_whose_row_lost_its_flag_takes_its_issuer_record_back(target):
    """The archive holds the sub-CA valid and the instance holds only its record: revoked then deleted."""
    from models import CA, AuditLog, RevokedSerial
    from tests.test_restore_replace_dependents import _stored_certificate
    from tests.test_revocation_external_crl_ca import _ca_cert, _key
    _user('gone-sub-admin')
    root, root_key, root_cert = _authority_row('gone-sub-root')
    cert = _ca_cert('Deleted Sub', _key(), root_cert, root_key)
    sub = CA(refid='gone-sub', descr='gone-sub', url_slug='gone-sub', caref=root.refid,
             crt=_stored_certificate(cert), subject=cert.subject.rfc4514_string(),
             issuer=cert.issuer.rfc4514_string(), serial_number=str(cert.serial_number),
             valid_to=cert.not_valid_after_utc.replace(tzinfo=None))
    db.session.add(sub)
    blob = _snapshot()
    db.session.delete(sub)
    db.session.add(RevokedSerial(caref=root.refid, serial_number=str(cert.serial_number), revoked_at=SINCE,
                                 revoke_reason='cACompromise', valid_to=cert.not_valid_after_utc.replace(tzinfo=None)))
    db.session.commit()

    _restore(blob)

    sub = CA.query.filter_by(refid='gone-sub').one()
    assert (sub.revoked, sub.revoke_reason, sub.revoked_at) == (True, 'cACompromise', SINCE)
    assert AuditLog.query.filter_by(action='ca_revoked', resource_id=str(sub.id)).count() == 1


def test_a_cross_certificate_revoked_since_stays_so(target):
    from models import CA
    from models.ca_cross_certificate import CACrossCertificate
    _user('cross-admin')
    issuer, _, _ = _authority_row('cross-issuer')
    own, _, _ = _authority_row('cross-own')
    cross = CACrossCertificate(ca_id=own.id, crt=own.crt, fingerprint_sha256='c' * 64, subject=own.subject,
                               issuer=issuer.subject, issuer_caref=issuer.refid, serial_number='909090',
                               valid_to=issuer.valid_to, served=True)
    db.session.add(cross)
    blob = _snapshot()
    cross.revoked, cross.revoked_at, cross.revoke_reason, cross.served = True, SINCE, 'keyCompromise', False
    db.session.commit()

    _restore(blob)

    own = CA.query.filter_by(refid='cross-own').one()
    cross = CACrossCertificate.query.filter_by(ca_id=own.id).one()
    assert (cross.revoked, cross.revoke_reason, cross.served) == (True, 'keyCompromise', False)


def test_a_milder_record_of_the_archive_does_not_lower_the_reason_here(target):
    from models import RevokedSerial
    _user('milder-admin')
    issuer = _authority_row('milder-ca')
    row = _certificate_row('milder', issuer)
    record = _record(row, 'superseded')
    blob = _snapshot()
    record.revoke_reason, record.revoked_at = 'keyCompromise', SINCE
    db.session.commit()

    results = _restore(blob)

    record = RevokedSerial.query.filter_by(caref='milder-ca').one()
    assert (record.revoke_reason, record.revoked_at) == ('keyCompromise', SINCE)
    assert results['kept_revocations']['count'] == 0  # the archive knows the certificate is revoked


def test_a_hold_and_a_removed_ca_follow_the_archive(target):
    from models import CA, RevokedSerial
    _user('follows-admin')
    issuer = _authority_row('follows-ca')
    row = _certificate_row('follows-hold', issuer)
    blob = _snapshot()
    _revoke(row, 'certificateHold')
    late = _authority_row('follows-late')
    _revoke(_certificate_row('follows-late-leaf', late))
    db.session.commit()

    results = _restore(blob)

    assert CA.query.filter_by(refid='follows-late').count() == 0
    assert RevokedSerial.query.count() == 0
    assert results['kept_revocations'] == {'count': 0, 'names': [], 'gone': [{'ca': 'follows-late', 'count': 1}]}


def test_a_revoked_cross_certificate_of_an_issuer_imported_again_keeps_its_entry(target):
    """Its row names the issuer's former record: the replacement that removes it leaves the revocation."""
    import hashlib
    from datetime import timedelta
    from cryptography.hazmat.primitives import hashes
    from models import RevokedSerial
    from models.ca_cross_certificate import CACrossCertificate
    from tests.test_backup_cross_installation import _stored_certificate
    _user('dangling-admin')
    _issuer, key, certificate = _authority_row('dangling-issuer')
    own, own_key, own_certificate = _authority_row('dangling-own')
    blob = _snapshot()
    now = datetime.utcnow()
    made = (x509.CertificateBuilder().subject_name(own_certificate.subject).issuer_name(certificate.subject)
            .public_key(own_key.public_key()).serial_number(990099).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    db.session.add(CACrossCertificate(
        ca_id=own.id, crt=_stored_certificate(made), subject=made.subject.rfc4514_string(),
        fingerprint_sha256=hashlib.sha256(made.public_bytes(serialization.Encoding.DER)).hexdigest(),
        issuer=made.issuer.rfc4514_string(), issuer_caref='deleted-since', serial_number='990099', valid_from=made.not_valid_before,
        valid_to=made.not_valid_after, revoked=True, revoked_at=SINCE, revoke_reason='superseded', served=False))
    db.session.commit()

    _restore(blob)

    assert CACrossCertificate.query.count() == 0
    assert RevokedSerial.query.filter_by(caref='dangling-issuer').one().serial_number == '990099'
    assert 990099 in _next_crl('dangling-issuer')[1]


def test_the_revocations_of_a_removed_ca_come_back_with_it(target):
    """Made after the backup, removed by the replacement, imported again: its CRL still lists them."""
    from models import CA, RevokedSerial
    from models.kept_revocation import KeptRevocation
    _user('returns-admin')
    _authority_row('returns-ca')
    blob = _snapshot()
    late = _authority_row('returns-late')
    serial = _serial(_revoked_leaf(late, 'returns-leaf'))
    db.session.commit()
    columns = {c.key: getattr(late[0], c.key) for c in CA.__table__.columns if c.key != 'id'}

    _restore(blob)
    assert [k.serial_number for k in KeptRevocation.query] == [str(serial)]
    kept_blob = _snapshot()

    # The archive carries them, and a replacement by an older one keeps them
    KeptRevocation.query.delete()
    db.session.commit()
    _restore(kept_blob)
    _restore(blob)
    assert [k.serial_number for k in KeptRevocation.query] == [str(serial)]

    db.session.add(CA(**columns))
    db.session.commit()
    assert KeptRevocation.query.count() == 0
    assert RevokedSerial.query.filter_by(caref='returns-late').one().serial_number == str(serial)
    assert serial in _next_crl('returns-late')[1]


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_an_archive_taken_after_the_deletion_gives_them_to_the_ca_that_is_here(target, mode):
    from models import CA, RevokedSerial
    from services.ca_service import CAService
    _user('gives-admin')
    late = _authority_row('gives-late')
    serial = _serial(_revoked_leaf(late, 'gives-leaf'))
    db.session.commit()
    columns = {c.key: getattr(late[0], c.key) for c in CA.__table__.columns if c.key != 'id'}
    from models import Certificate
    Certificate.query.filter_by(refid='gives-leaf').delete()
    CAService.delete_ca(late[0].id)
    blob = _snapshot(*(('users', 'kept_revocations') if mode == 'replace' else ()))
    from models.kept_revocation import KeptRevocation
    KeptRevocation.query.delete()
    db.session.add(CA(**columns))
    db.session.commit()
    assert RevokedSerial.query.count() == 0

    _restore(blob, mode=mode)

    assert RevokedSerial.query.filter_by(caref='gives-late').one().serial_number == str(serial)
    assert KeptRevocation.query.count() == 0


def test_the_message_the_report_and_the_audit_name_them():
    from services.backup.restore_report import restore_audit_details, restore_info_lines, with_restore_warnings
    results = {'sections_carried': ['certificates'], 'kept_revocations': {
        'count': 7, 'names': ['a', 'b', 'c', 'd', 'e'], 'gone': [{'ca': 'Late CA', 'count': 2}]}}
    line = '7 revocation(s) the backup does not carry were kept: a; b; c; d; e and 2 more'
    gone = 'CAs removed by the restore, their revocations kept in case the CA comes back: Late CA (2)'
    for text in (with_restore_warnings('Restored.', results), restore_audit_details('f', results),
                 '\n'.join(restore_info_lines(results))):
        assert line in text and gone in text


# -- a revocation follows its certificate, never the row that held it -------------------------------

def _awaiting_ca(refid, issuer=None):
    """A CA whose request waits for its external certificate; returns ``(row, key)``."""
    from models import CA
    from tests.test_restore_replace_dependents import _stored_key
    from tests.test_revocation_external_crl_ca import _key
    key = _key()
    row = CA(refid=refid, descr=refid, url_slug=refid, crt='', prv=_stored_key(key), subject=f'CN={refid}',
             csr='-----BEGIN CERTIFICATE REQUEST-----\n-----END CERTIFICATE REQUEST-----\n')
    db.session.add(row)
    db.session.flush()
    return row, key


def _give_certificate(row, key, issuer, cn):
    """Another certificate installed on the CA *row*, signed by *issuer*."""
    from tests.test_restore_replace_dependents import _stored_certificate
    from tests.test_revocation_external_crl_ca import _ca_cert
    root, root_key, root_cert = issuer
    cert = _ca_cert(cn, key, root_cert, root_key)
    row.crt, row.serial_number = _stored_certificate(cert), str(cert.serial_number)
    row.subject, row.issuer, row.caref = cert.subject.rfc4514_string(), cert.issuer.rfc4514_string(), root.refid
    row.valid_to = cert.not_valid_after_utc.replace(tzinfo=None)
    db.session.commit()
    return cert


@pytest.mark.parametrize('reason', ['superseded', 'keyCompromise'])
def test_a_pending_request_does_not_come_back_revoked(target, reason):
    """Backed up, signed, revoked, restored: the revocation is of the certificate signed meanwhile."""
    from models import Certificate, CompromisedKeyRecord, RevokedSerial
    _user('csr-admin')
    issuer = _authority_row('csr-ca')
    row = _certificate_row('csr-row', issuer)
    signed, serial, column = row.crt, _serial(row), row.serial_number
    row.crt, row.serial_number, row.csr = None, None, 'Y3Ny'
    blob = _snapshot()
    row.crt, row.serial_number = signed, column
    _revoke(row, reason)
    from models.compromised_key import remember_if_compromised
    remember_if_compromised(row)
    db.session.commit()
    known = CompromisedKeyRecord.query.count()

    _restore(blob)

    row = Certificate.query.filter_by(refid='csr-row').one()
    assert (row.revoked, row.revoked_at, row.revoke_reason, row.invalidity_at) == (False, None, None, None)
    assert row.crt is None and row.serial_number is None
    assert RevokedSerial.query.filter_by(caref='csr-ca').one().serial_number == str(serial)
    assert serial in _next_crl('csr-ca')[1]
    # The key compromised meanwhile stays refused
    assert CompromisedKeyRecord.query.count() == known == (1 if reason == 'keyCompromise' else 0)

    # Signed again: the new certificate is valid
    from tests.test_restore_replace_dependents import _stored_certificate
    from tests.test_backup_cross_installation import _leaf
    from services.cert.issued_lookup import row_revoked
    _, again = _leaf('csr-again.example.test', issuer[1], issuer[2])
    row.crt, row.serial_number = _stored_certificate(again), str(again.serial_number)
    db.session.commit()
    assert not row_revoked(row) and again.serial_number not in _next_crl('csr-ca')[1]


def test_a_ca_awaiting_its_certificate_does_not_come_back_revoked(target):
    from models import CA, RevokedSerial
    from services.ca.ca_operations import CAOperationsMixin
    _user('await-admin')
    issuer = _authority_row('await-root')
    sub, key = _awaiting_ca('await-sub')
    blob = _snapshot()
    first = _give_certificate(sub, key, issuer, 'await-sub')
    CAOperationsMixin.revoke_ca(sub.id, reason='superseded')

    _restore(blob)

    sub = CA.query.filter_by(refid='await-sub').one()
    assert (sub.crt, sub.revoked, sub.revoked_at, sub.revoke_reason) == ('', False, None, None)
    assert not sub.serial_number and not sub.is_revoked
    assert RevokedSerial.query.filter_by(caref='await-root').one().serial_number == str(first.serial_number)
    second = _give_certificate(sub, key, (CA.query.filter_by(refid='await-root').one(), *issuer[1:]), 'await-sub')
    assert not CA.query.filter_by(refid='await-sub').one().is_revoked
    listed = _next_crl('await-root')[1]
    assert first.serial_number in listed and second.serial_number not in listed


@pytest.mark.parametrize('archive', ['3.14', 'without the revocation columns'])
def test_a_renewed_ca_goes_back_to_its_certificate_not_revoked(target, archive):
    from models import CA, RevokedSerial
    from services.ca.ca_operations import CAOperationsMixin
    from tests.test_backup_hostile_corpus import _reseal
    from tests.test_backup_cross_installation import PASSWORD, _service
    _user('renew-admin')
    issuer = _authority_row('renew-root')
    sub, key = _awaiting_ca('renew-sub')
    old = _give_certificate(sub, key, issuer, 'renew-sub')
    blob = _snapshot()
    if archive != '3.14':
        data = _service()._decrypt_framed(blob, PASSWORD)[1]
        for row in data['certificate_authorities']:
            for column in ('revoked', 'revoked_at', 'revoke_reason', 'invalidity_at'):
                row.pop(column, None)
        blob = _reseal(blob, data)
    new = _give_certificate(sub, key, issuer, 'renew-sub')
    CAOperationsMixin.revoke_ca(sub.id, reason='superseded')

    results = _restore(blob)

    sub = CA.query.filter_by(refid='renew-sub').one()
    assert sub.certificate_serial == old.serial_number
    assert not sub.revoked and sub.revoked_at is None and not sub.is_revoked
    assert RevokedSerial.query.filter_by(caref='renew-root').one().serial_number == str(new.serial_number)
    listed = _next_crl('renew-root')[1]
    assert new.serial_number in listed and old.serial_number not in listed
    assert _named(results)[0] == 1


def test_a_merge_keeps_the_revoked_certificate_a_ca_got_since(target):
    from models import CA
    from services.ca.ca_operations import CAOperationsMixin
    _user('merge-sub-admin')
    issuer = _authority_row('merge-sub-root')
    sub, key = _awaiting_ca('merge-sub')
    blob = _snapshot()
    cert = _give_certificate(sub, key, issuer, 'merge-sub')
    CAOperationsMixin.revoke_ca(sub.id, reason='superseded')

    _restore(blob, mode='merge')

    sub = CA.query.filter_by(refid='merge-sub').one()
    assert sub.certificate_serial == cert.serial_number and sub.revoked and sub.revoke_reason == 'superseded'

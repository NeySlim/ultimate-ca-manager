"""An older archive restored over an instance, in either mode: what was revoked for good since stays
revoked (RFC 5280 §3.3), a suspension follows the archive, and the report says what was kept."""
from datetime import datetime

import pytest

from models import CA, Certificate, RevokedSerial, db
from tests.test_restore_recorded_revocations import _record, _revoked, _serial, _state
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixtures)
    _authority_row, _certificate_row, _restore, _snapshot, _user, app, target,
)

SINCE = datetime(2026, 2, 3)


@pytest.fixture
def since(target):  # noqa: F811
    """An archive taken with its CA and one valid certificate."""
    _user('since-admin')
    issuer = _authority_row('since-ca')
    row = _certificate_row('since-laptop', issuer)
    db.session.commit()
    return issuer, row


def _listed(refid='since-ca'):
    from services.crl_service import CRLService
    from services.cert.serial_resolution import resolve_record_serial
    db.session.expire_all()
    ca = CA.query.filter_by(refid=refid).one()
    return {resolve_record_serial(r): r.revoke_reason for r in CRLService.get_revoked_certificates(ca.id)}


@pytest.mark.parametrize('mode', ['replace', 'merge'])
@pytest.mark.parametrize('recorded', [True, False])
def test_a_certificate_revoked_since(since, mode, recorded):
    row, serial = since[1], _serial(since[1])
    blob = _snapshot()
    _revoked(row, 'keyCompromise')
    if recorded:
        _record(row, 'keyCompromise')
    db.session.commit()
    _restore(blob, mode=mode)
    assert _state('since-laptop')[:2] == (True, 'keyCompromise')
    assert _listed() == {serial: 'keyCompromise'}


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_ca_revoked_since(target, mode):  # noqa: F811
    _user('since-admin')
    ca = _authority_row('since-sub')[0]
    db.session.commit()
    blob = _snapshot()
    ca.revoked, ca.revoke_reason, ca.revoked_at = True, 'cACompromise', SINCE
    db.session.commit()
    results = _restore(blob, mode=mode)
    db.session.expire_all()
    ca = CA.query.filter_by(refid='since-sub').one()
    assert (ca.revoked, ca.revoke_reason, ca.revoked_at) == (True, 'cACompromise', SINCE)
    if mode == 'replace':
        assert results['revocations_kept'] == {'count': 1, 'names': ['since-sub']}


@pytest.mark.parametrize('recorded', [True, False])
def test_a_certificate_issued_then_revoked_since(since, recorded):
    """Its row goes, its serial stays on the CRL."""
    blob = _snapshot()
    late = _certificate_row('since-late', since[0])
    _revoked(late, 'superseded')
    if recorded:
        _record(late, 'superseded')
    serial = _serial(late)
    db.session.commit()
    results = _restore(blob, mode='replace')
    assert Certificate.query.filter_by(refid='since-late').first() is None
    assert _listed() == {serial: 'superseded'}
    assert results['revocations_kept']['count'] == 1


def test_a_suspension_follows_the_archive(since):
    blob = _snapshot()
    _revoked(since[1], 'certificateHold')
    _record(since[1], 'certificateHold')
    db.session.commit()
    results = _restore(blob, mode='replace')
    assert _state('since-laptop') == (False, None, [])
    assert results['revocations_kept'] == {'count': 0, 'names': []}


def test_a_suspension_of_the_archive_made_final_since(since):
    _revoked(since[1], 'certificateHold')
    record = _record(since[1], 'certificateHold')
    db.session.commit()
    blob = _snapshot()
    for holder in (since[1], record):
        holder.revoke_reason, holder.revoked_at = 'keyCompromise', SINCE
    db.session.commit()
    results = _restore(blob, mode='replace')
    assert _state('since-laptop') == (True, 'keyCompromise', ['keyCompromise'])
    assert RevokedSerial.query.filter_by(caref='since-ca').one().revoked_at == SINCE
    assert results['revocations_kept'] == {'count': 1, 'names': ['since-laptop']}


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_revocation_follows_its_serial_not_its_row(since, mode):
    """The row renewed in place since, its new certificate revoked: the archived one is valid."""
    issuer, row = since
    archived = _serial(row)
    blob = _snapshot()
    donor = _certificate_row('since-donor', issuer)
    crt, serial_number, renewed = donor.crt, donor.serial_number, _serial(donor)
    db.session.delete(donor)
    db.session.flush()
    row.crt, row.serial_number = crt, serial_number
    _revoked(row, 'keyCompromise')
    _record(row, 'keyCompromise')
    db.session.commit()
    _restore(blob, mode=mode)
    db.session.expire_all()
    row = Certificate.query.filter_by(refid='since-laptop').one()
    assert (_serial(row), bool(row.revoked)) == (archived, False)
    assert _listed() == {renewed: 'keyCompromise'}


def test_a_ca_the_archive_does_not_carry_goes_with_its_revocations(since):
    blob = _snapshot()
    late = _certificate_row('since-other', _authority_row('since-late-ca'))
    _revoked(late, 'keyCompromise')
    _record(late, 'keyCompromise')
    db.session.commit()
    results = _restore(blob, mode='replace')
    assert CA.query.filter_by(refid='since-late-ca').first() is None
    assert RevokedSerial.query.filter_by(caref='since-late-ca').count() == 0
    assert results['revocations_kept']['count'] == 0


def test_what_the_archive_already_carries_is_not_reported(since):
    _revoked(since[1], 'keyCompromise')
    _record(since[1], 'keyCompromise')
    db.session.commit()
    results = _restore(_snapshot(), mode='replace')
    assert _state('since-laptop')[0] is True
    assert results['revocations_kept'] == {'count': 0, 'names': []}


def test_the_message_and_the_audit_line_say_it():
    from services.backup.restore_report import restore_audit_details, with_restore_warnings
    results = {'sections_carried': ['certificates'],
               'revocations_kept': {'count': 7, 'names': ['a', 'b', 'c', 'd', 'e']}}
    assert with_restore_warnings('Done', results) == (
        'Done. 7 revocations not in the backup were kept: a; b; c; d; e and 2 more.')
    assert 'revocations kept: 7' in restore_audit_details('x', results)


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_request_signed_then_revoked_since_is_a_request_again(since, mode):
    """The serial keeps its revocation; the certificate signed next is not born revoked."""
    row = since[1]
    crt, serial_number, serial = row.crt, row.serial_number, _serial(row)
    row.crt, row.serial_number, row.csr = '', None, 'cmVxdWVzdA=='
    db.session.commit()
    blob = _snapshot()
    row.crt, row.serial_number = crt, serial_number
    _revoked(row, 'keyCompromise')
    _record(row, 'keyCompromise')
    db.session.commit()
    _restore(blob, mode=mode)
    db.session.expire_all()
    row = Certificate.query.filter_by(refid='since-laptop').one()
    assert (row.crt or '', bool(row.revoked), row.revoke_reason, row.revoked_at) == ('', False, None, None)
    assert _listed() == {serial: 'keyCompromise'}


def _cross(since):
    """A cross-certificate of another CA, signed by the CA of *since* and served."""
    import hashlib
    from models.ca_cross_certificate import CACrossCertificate
    donor, subject = _certificate_row('since-cross', since[0]), _authority_row('since-crossed')[0]
    row = CACrossCertificate(
        ca_id=subject.id, crt=donor.crt, fingerprint_sha256=hashlib.sha256(donor.crt.encode()).hexdigest(),
        subject='CN=x', issuer=since[0][0].subject, issuer_caref='since-ca', serial_number=str(_serial(donor)),
        valid_from=donor.valid_from, valid_to=donor.valid_to, served=True)
    db.session.add(row)
    db.session.delete(donor)
    db.session.commit()
    return row


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_cross_certificate_revoked_since(since, mode):
    from models.ca_cross_certificate import CACrossCertificate
    from services.ca import cross_certs
    row = _cross(since)
    blob = _snapshot()
    cross_certs.revoke(row, reason='keyCompromise')
    db.session.commit()
    when = row.revoked_at
    _restore(blob, mode=mode)
    db.session.expire_all()
    row = CACrossCertificate.query.one()
    assert (row.revoked, row.revoke_reason, row.revoked_at, row.served) == (True, 'keyCompromise', when, False)


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_suspension_does_not_revoke_a_cross_certificate_for_good(since, mode):
    """Its revocation is permanent, a suspension its issuer recorded is not."""
    from models.ca_cross_certificate import CACrossCertificate
    row = _cross(since)
    db.session.add(RevokedSerial(caref='since-ca', serial_number=row.serial_number, revoked_at=SINCE,
                                 revoke_reason='certificateHold', valid_to=row.valid_to))
    db.session.commit()
    _restore(_snapshot(), mode=mode)
    db.session.expire_all()
    row = CACrossCertificate.query.one()
    assert (row.revoked, row.served) == (False, True)


def _intermediate_certificate(issuer, key, name):
    from datetime import timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]))
            .issuer_name(issuer[2].subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=900))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(issuer[1], hashes.SHA256()))


@pytest.mark.parametrize('mode', ['replace', 'merge'])
@pytest.mark.parametrize('archived', ['renewed since', 'pending', 'before the columns'])
def test_the_revocation_of_a_ca_follows_its_certificate(since, mode, archived):
    from cryptography.hazmat.primitives.asymmetric import ec
    from services.ca_service import CAService
    from tests.test_backup_cross_installation import PASSWORD, _service, _stored_certificate, _stored_key
    from tests.test_backup_hostile_corpus import _reseal
    issuer, key = since[0], ec.generate_private_key(ec.SECP256R1())
    before, after = (_intermediate_certificate(issuer, key, 'since-sub') for _ in range(2))

    def install(ca, cert):
        ca.crt, ca.serial_number = _stored_certificate(cert), str(cert.serial_number)
        ca.valid_from, ca.valid_to = cert.not_valid_before, cert.not_valid_after
    sub = CA(refid='since-sub', descr='since-sub', url_slug='since-sub', caref='since-ca', prv=_stored_key(key),
             crt='', subject=before.subject.rfc4514_string(), issuer=before.issuer.rfc4514_string())
    if archived == 'pending':
        sub.csr = 'cmVxdWVzdA=='
    else:
        install(sub, before)
    db.session.add(sub)
    db.session.commit()
    blob = _snapshot()
    if archived == 'before the columns':
        # An old archive says nothing of the revocation nor of the serial
        data = _service()._decrypt_framed(blob, PASSWORD)[1]
        for row in data['certificate_authorities']:
            for column in ('revoked', 'revoked_at', 'revoke_reason', 'invalidity_at', 'serial_number'):
                row.pop(column, None)
        blob = _reseal(blob, data)
    install(sub, after)
    db.session.commit()
    CAService.revoke_ca(sub.id, reason='cACompromise')
    _restore(blob, mode=mode)
    db.session.expire_all()
    sub = CA.query.filter_by(refid='since-sub').one()
    assert (sub.revoked, sub.revoked_at, sub.revoke_reason, sub.is_revoked) == (False, None, None, False)
    assert sub.is_pending is (archived == 'pending')
    assert sub.serial_number == (str(before.serial_number) if archived == 'renewed since' else None)
    assert _listed() == {after.serial_number: 'cACompromise'}


@pytest.mark.parametrize('recorded', [True, False])
def test_a_ca_the_archive_carries_under_another_refid(since, recorded):
    """Deleted then imported again since: one issuer, its revocations stay under the archived record."""
    issuer, row = since
    ca, serial = issuer[0], _serial(row)
    blob = _snapshot()
    facts = {name: getattr(ca, name) for name in ('crt', 'prv', 'subject', 'issuer', 'serial_number',
                                                  'valid_from', 'valid_to')}
    db.session.delete(row)
    db.session.flush()
    db.session.delete(ca)
    db.session.flush()
    again = CA(refid='since-ca-again', descr='since-ca-again', url_slug='since-ca-again', **facts)
    db.session.add(again)
    db.session.flush()
    late = _certificate_row('since-late', (again, issuer[1], issuer[2]))
    other = _serial(late)
    _revoked(late, 'superseded')
    if recorded:
        _record(late, 'superseded')
    db.session.add(RevokedSerial(caref=again.refid, serial_number=str(serial), revoked_at=SINCE,
                                 revoke_reason='keyCompromise', valid_to=facts['valid_to']))
    db.session.commit()
    results = _restore(blob, mode='replace')
    assert CA.query.filter_by(refid='since-ca-again').first() is None
    assert _listed() == {serial: 'keyCompromise', other: 'superseded'}
    assert _state('since-laptop')[:2] == (True, 'keyCompromise')
    assert results['revocations_kept']['count'] == 2


def test_a_moved_revocation_gives_way_to_the_final_one_of_the_archive(target):  # noqa: F811
    """One final record per serial; over a suspension there, it is added and answers."""
    from services.backup.restore.revocations import add_moved_revocations
    _authority_row('since-ca')

    def record(serial, reason):
        return dict(caref='since-ca', serial_number=str(serial), revoked_at=SINCE, revoke_reason=reason,
                    valid_to=datetime(2090, 1, 1))
    db.session.add_all([RevokedSerial(**record(501, 'superseded')), RevokedSerial(**record(502, 'certificateHold'))])
    db.session.commit()
    add_moved_revocations([record(n, 'keyCompromise') for n in (501, 502, 503)])
    reasons = [(r.serial_number, r.revoke_reason) for r in RevokedSerial.query.order_by(
        RevokedSerial.serial_number, RevokedSerial.id)]
    assert reasons == [('501', 'superseded'), ('502', 'certificateHold'), ('502', 'keyCompromise'),
                       ('503', 'keyCompromise')]
    assert _listed() == {501: 'superseded', 502: 'keyCompromise', 503: 'keyCompromise'}

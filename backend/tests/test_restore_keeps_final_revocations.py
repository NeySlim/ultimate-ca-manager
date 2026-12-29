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
        'Done. 7 revocations made since the backup were kept: a; b; c; d; e and 2 more.')
    assert 'revocations kept: 7' in restore_audit_details('x', results)

"""An archive made before a renewal, restored over the renewed certificate: the record takes back the
certificate this instance holds as an earlier version (a serial is unique under its CA)."""
from datetime import datetime

import pytest

from models import Certificate, KeyRecoveryRequest, RevokedSerial, db
from models.policy import ApprovalRequest
from services.cert import versions
from tests.test_restore_recorded_revocations import _record
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _leaf, _restore, _snapshot, _stored_certificate, _stored_key, _user, target,
)
from utils.datetime_utils import utc_now


def _renewed(row, issuer):
    """The record of *row* renewed, as the routine does it."""
    _ca, ca_key, ca_certificate = issuer
    captured = versions.capture(row)
    key, certificate = _leaf(f'{row.refid}.example.test', ca_key, ca_certificate)
    row.crt, row.prv = _stored_certificate(certificate), _stored_key(key)
    row.serial_number, row.renewed_at = format(certificate.serial_number, 'x'), utc_now()
    version = versions.store(row, captured, versions.Choice(versions.KEEP), utc_now())
    db.session.commit()
    return version


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_the_record_takes_back_the_certificate_an_earlier_version_held(target, mode):  # noqa: F811
    _user('version-back-admin')
    issuer = _authority_row('version-back-ca')
    row = _certificate_row('version-back', issuer)
    db.session.commit()
    serial, crt = row.serial_number, row.crt
    blob = _snapshot()
    _renewed(row, issuer)
    assert row.serial_number != serial

    _restore(blob, mode=mode)

    db.session.expire_all()
    [only] = Certificate.query.filter(Certificate.caref == 'version-back-ca').all()
    assert (only.refid, only.serial_number, only.crt, only.archived) == ('version-back', serial, crt, False)


@pytest.mark.parametrize('recorded', [True, False])  # False: under a CA UCM holds no record for
def test_a_merge_keeps_the_revocation_and_the_request_of_the_version(target, recorded):  # noqa: F811
    issuer = _authority_row('version-kept-ca')
    row = _certificate_row('version-kept', issuer)
    db.session.commit()
    blob = _snapshot()
    version = _renewed(row, issuer)
    if recorded:
        _record(version, 'superseded')
    version.revoked, version.revoke_reason, version.revoked_at = True, 'superseded', datetime(2026, 3, 4, 5, 6, 7)
    db.session.add(KeyRecoveryRequest(cert_id=version.id, cert_refid=version.refid, reason='r', status='pending',
                                      requested_by='t', requested_at=utc_now()))
    db.session.add(ApprovalRequest(request_type='certificate', status='approved', certificate_id=version.id))
    db.session.commit()

    _restore(blob, mode='merge')

    db.session.expire_all()
    [only] = Certificate.query.filter(Certificate.caref == 'version-kept-ca').all()
    assert {r.certificate_id for r in ApprovalRequest.query.filter_by(status='approved')} == {only.id}
    assert (only.refid, only.revoked, only.revoke_reason) == ('version-kept', True, 'superseded')
    assert {r.certificate_id for r in RevokedSerial.query.filter_by(serial_number=only.serial_number)} <= {only.id, None}
    asked = KeyRecoveryRequest.query.filter_by(requested_by='t').one()
    assert (asked.cert_id, asked.cert_refid) == (only.id, only.refid)


def test_an_archive_made_after_the_renewal_brings_both_back(target):  # noqa: F811
    issuer = _authority_row('version-both-ca')
    row = _certificate_row('version-both', issuer)
    db.session.commit()
    before = (row.serial_number, row.crt, row.prv)
    version = _renewed(row, issuer)
    after, held, version_ref = row.serial_number, version.serial_number, version.refid
    blob = _snapshot()
    # This instance is behind: the record still holds the certificate the archive has as a version
    db.session.delete(version)
    db.session.flush()
    row.serial_number, row.crt, row.prv = before
    row.renewed_at = None
    db.session.commit()

    _restore(blob, mode='merge')

    db.session.expire_all()
    found = {c.refid: (c.serial_number, c.version_of_id) for c in Certificate.query.filter(Certificate.caref == 'version-both-ca')}
    record = Certificate.query.filter_by(refid='version-both').one()
    assert found == {'version-both': (after, None), version_ref: (held, record.id)}


def test_the_link_follows_a_record_restored_under_another_id(target):  # noqa: F811
    issuer = _authority_row('version-moved-ca')
    row = _certificate_row('version-moved', issuer)
    db.session.commit()
    version = _renewed(row, issuer)
    taken, version_ref = row.id, version.refid
    blob = _snapshot()
    db.session.delete(version)
    db.session.delete(row)
    db.session.flush()
    other = _certificate_row('version-taken', issuer)
    db.session.flush()
    Certificate.query.filter_by(id=other.id).update({'id': taken})
    db.session.commit()

    _restore(blob, mode='merge')

    db.session.expire_all()
    record = Certificate.query.filter_by(refid='version-moved').one()
    assert record.id != taken
    assert Certificate.query.filter_by(refid=version_ref).one().version_of_id == record.id


def test_a_replacement_does_not_give_the_old_certificate_the_revocation_of_the_new_one(target):  # noqa: F811
    """A final revocation belongs to its serial: the certificate the archive brings back was never revoked."""
    _user('version-other-admin')
    issuer = _authority_row('version-other-ca')
    row = _certificate_row('version-other', issuer)
    db.session.commit()
    serial = row.serial_number
    blob = _snapshot()
    _renewed(row, issuer)
    revoked = row.serial_number
    _record(row, 'keyCompromise')
    row.revoked, row.revoke_reason, row.revoked_at = True, 'keyCompromise', datetime(2026, 3, 4, 5, 6, 7)
    db.session.commit()

    _restore(blob, mode='replace')

    db.session.expire_all()
    [only] = Certificate.query.filter(Certificate.caref == 'version-other-ca').all()
    assert (only.serial_number, only.revoked, only.revoke_reason) == (serial, False, None)
    assert RevokedSerial.query.filter_by(serial_number=revoked).one().revoke_reason == 'keyCompromise'

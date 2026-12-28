"""An archive made before a renewal, restored over the renewed certificate: a replacement gives the record
back the certificate this instance holds as an earlier version (a serial is unique under its CA), a merge
leaves it on the renewed one. A planned revocation cancelled here comes back only in a replacement."""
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


def test_a_replacement_takes_back_the_certificate_an_earlier_version_held(target):  # noqa: F811
    _user('version-back-admin')
    issuer = _authority_row('version-back-ca')
    row = _certificate_row('version-back', issuer)
    db.session.commit()
    serial, crt = row.serial_number, row.crt
    blob = _snapshot()
    version = _renewed(row, issuer)
    db.session.add(ApprovalRequest(request_type='certificate', status='approved', certificate_id=version.id))
    db.session.commit()
    assert row.serial_number != serial

    results = _restore(blob, mode='replace')

    db.session.expire_all()
    [only] = Certificate.query.filter(Certificate.caref == 'version-back-ca').all()
    assert (only.refid, only.serial_number, only.crt, only.archived) == ('version-back', serial, crt, False)
    assert 'kept_certificates' not in results


@pytest.mark.parametrize('recorded', [True, False])  # False: under a CA UCM holds no record for
def test_a_merge_leaves_the_record_on_its_renewed_certificate(target, recorded):  # noqa: F811
    """The certificate in service and its key stay; the archive's is the earlier version held here, with
    its revocation and the requests that name it."""
    from services.backup.restore_report import with_restore_warnings
    issuer = _authority_row('version-kept-ca')
    row = _certificate_row('version-kept', issuer)
    asked_at = datetime(2026, 1, 2, 3, 4, 5)
    db.session.add(KeyRecoveryRequest(cert_id=row.id, cert_refid=row.refid, reason='r', status='pending',
                                      requested_by='t', requested_at=asked_at))
    db.session.add(ApprovalRequest(request_type='certificate', status='approved', certificate_id=row.id))
    db.session.commit()
    blob = _snapshot()
    version = _renewed(row, issuer)
    KeyRecoveryRequest.query.update({'cert_id': version.id, 'cert_refid': version.refid})
    if recorded:
        _record(version, 'superseded')
    version.revoked, version.revoke_reason, version.revoked_at = True, 'superseded', datetime(2026, 3, 4, 5, 6, 7)
    db.session.commit()
    here = {c.id: (c.refid, c.serial_number, c.crt, c.prv, c.version_of_id, c.revoked, c.revoke_reason)
            for c in Certificate.query}
    version_id, version_ref, new_serial = version.id, version.refid, row.serial_number

    for _ in range(2):  # a second merge changes nothing more
        results = _restore(blob, mode='merge')
        db.session.expire_all()
        assert {c.id: (c.refid, c.serial_number, c.crt, c.prv, c.version_of_id, c.revoked, c.revoke_reason)
                for c in Certificate.query} == here
        assert [r.certificate_id for r in ApprovalRequest.query] == [version_id]
        assert [(r.cert_id, r.cert_refid) for r in KeyRecoveryRequest.query] == [(version_id, version_ref)]
        assert {r.certificate_id for r in RevokedSerial.query} == ({version_id} if recorded else {None})
        [line] = results['kept_certificates']
        assert 'version-kept' in line and new_serial in line and 'stays an earlier certificate' in line
        assert '1 certificate(s) or key(s) held here were kept over the backup: ' + line in with_restore_warnings('Done.', results)


def test_a_merge_takes_the_revocation_the_archive_has_of_the_version(target):  # noqa: F811
    issuer = _authority_row('version-graver-ca')
    row = _certificate_row('version-graver', issuer)
    row.revoked, row.revoke_reason, row.revoked_at = True, 'keyCompromise', datetime(2026, 3, 4, 5, 6, 7)
    _record(row, 'keyCompromise')
    db.session.commit()
    blob = _snapshot()
    RevokedSerial.query.delete()
    row.revoked, row.revoke_reason, row.revoked_at = False, None, None
    version = _renewed(row, issuer)

    _restore(blob, mode='merge')

    db.session.expire_all()
    held = db.session.get(Certificate, version.id)
    assert (held.revoked, held.revoke_reason, held.revoked_at) == (True, 'keyCompromise', datetime(2026, 3, 4, 5, 6, 7))
    assert RevokedSerial.query.one().certificate_id == version.id
    assert not Certificate.query.filter_by(refid='version-graver').one().revoked


def test_a_merge_leaves_a_certificate_renewed_when_no_version_was_kept(target):  # noqa: F811
    """Renewed by a release that kept no earlier certificate: the one in service and its key still stay."""
    issuer = _authority_row('version-none-ca')
    row = _certificate_row('version-none', issuer)
    db.session.commit()
    blob = _snapshot()
    db.session.delete(_renewed(row, issuer))
    db.session.commit()
    here = (row.serial_number, row.crt, row.prv)

    results = _restore(blob, mode='merge')

    db.session.expire_all()
    [only] = Certificate.query.filter(Certificate.caref == 'version-none-ca').all()
    assert (only.serial_number, only.crt, only.prv) == here
    assert 'was not restored' in results['kept_certificates'][0]


@pytest.mark.parametrize('mode', ['merge', 'replace'])
@pytest.mark.parametrize('planned', [(versions.AFTER_DAYS, datetime(2027, 6, 1)), (versions.AFTER_DEPLOYMENT, None)],
                         ids=['on a date', 'after deployment'])
def test_a_cancelled_planned_revocation(target, mode, planned):  # noqa: F811
    """A merge never puts it back; a replacement does, and the report names it."""
    from services.backup.restore_report import with_restore_warnings
    _user('version-plan-admin')
    issuer = _authority_row('version-plan-ca')
    version = _renewed(_certificate_row('version-plan', issuer), issuer)
    version.old_certificate_policy, version.planned_revocation_at = planned
    db.session.commit()
    version_id, blob = version.id, _snapshot()
    unchanged = _restore(blob, mode=mode)
    assert 'planned_revocations' not in unchanged  # planned here as in the archive
    assert versions.cancel_planned_revocation(version_id)
    db.session.commit()

    results = _restore(blob, mode=mode)

    db.session.expire_all()
    held = Certificate.query.filter(Certificate.version_of_id.isnot(None)).one()
    state = (held.old_certificate_policy, held.planned_revocation_at)
    if mode == 'merge':
        assert state == (versions.KEEP, None) and 'planned_revocations' not in results
        return
    assert state == planned
    said = with_restore_warnings('Done.', results)
    assert '1 planned revocation(s) put back by the restore: version-plan' in said
    assert ('on 2027-06-01' if planned[1] else 'after its replacement is deployed') in said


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

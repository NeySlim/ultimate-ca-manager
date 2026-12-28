"""What a restore must not undo: the SSH revocations of the KRL in both modes, the suspensions an uploaded
CRL still lists, the votes a merge finds voided. SQLite and PostgreSQL."""
import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509

from models import db
from models.ssh import SSHCertificate, SSHCertificateAuthority, SSHRevocationTombstone
from services.backup.restore_report import with_restore_warnings
from services.ssh_ca_service import SSHCAService
from services.ssh_cert import SSHCertificateService
from services.ssh_krl_service import _revocation_lines
from tests.test_restore_merge_kept_states import _pubkey
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _orphans, _restore, _snapshot, _user, target,
)


def _ssh_ca(name):
    return SSHCAService.create_ca(descr=name, ca_type='user', key_type='ed25519', username='t',
                                  allow_any_principal=True, allow_custom_key_id=True).id


def _signed(ca_id, name, **more):
    return SSHCertificateService.sign_certificate(ca_id, _pubkey(), 'user', ['p'], key_id=name, **more).id


def _revoke(cert_id):
    SSHCertificateService.revoke_certificate(cert_id, reason='keyCompromise', username='t')


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_no_ssh_revocation_leaves_the_krl(target, mode):  # noqa: F811
    """Known valid by the archive, made after it, or deleted here without expiry: each keeps its line."""
    _user('krl-admin')
    ca_id = _ssh_ca('krl-ca')
    archived, stone = _signed(ca_id, 'krl-archived'), _signed(ca_id, 'krl-stone', no_expiry=True)
    blob = _snapshot()
    late, valid = _signed(ca_id, 'krl-late'), _signed(ca_id, 'krl-valid')
    for cert_id in (archived, late, stone):
        _revoke(cert_id)
    SSHCertificateService.delete_certificate(stone)
    lines = sorted(set(_revocation_lines(ca_id)))
    assert len(lines) == 3

    results = _restore(blob, mode=mode)

    here = SSHCertificateAuthority.query.filter_by(descr='krl-ca').one().id
    assert sorted(set(_revocation_lines(here))) == lines
    held = {c.key_id: c.revoked for c in SSHCertificate.query}
    assert held['krl-archived'] is True and held['krl-stone'] is True
    if mode == 'replace':
        assert 'krl-late' not in held and 'krl-valid' not in held  # the rows follow the archive
    said = with_restore_warnings('Done.', results)
    assert '3 SSH revocation(s) the backup does not carry were kept in the KRL: ' in said
    assert all(name in said for name in ('krl-archived', 'krl-late', 'krl-stone')) and 'krl-valid' not in said
    assert _orphans() == []

    # The archive that knows them has nothing to say
    again = _restore(_snapshot(), mode=mode)
    assert again['kept_ssh_revocations'] == {'kept': [], 'gone': []}
    assert sorted(set(_revocation_lines(here))) == lines


def test_an_ssh_ca_a_replacement_removes_is_named_with_its_krl(target):  # noqa: F811
    _user('krl-gone-admin')
    _signed(_ssh_ca('krl-stays'), 'krl-stays-cert')
    blob = _snapshot()
    gone = _ssh_ca('krl-gone')
    _revoke(_signed(gone, 'krl-gone-cert'))
    endless = _signed(gone, 'krl-gone-endless', no_expiry=True)
    _revoke(endless)
    SSHCertificateService.delete_certificate(endless)

    results = _restore(blob)

    assert SSHCertificateAuthority.query.filter_by(descr='krl-gone').count() == 0
    assert SSHRevocationTombstone.query.count() == 0
    assert '1 SSH CA(s) removed by the restore, with their KRL: krl-gone (2)' in with_restore_warnings('Done.', results)
    assert _orphans() == []


def test_an_expired_ssh_certificate_leaves_no_tombstone(target):  # noqa: F811
    _user('krl-expired-admin')
    ca_id = _ssh_ca('krl-expired')
    blob = _snapshot()
    cert_id = _signed(ca_id, 'krl-expired-cert')
    _revoke(cert_id)
    SSHCertificate.query.filter_by(id=cert_id).update({'valid_to': datetime(2026, 1, 1)})
    db.session.commit()

    results = _restore(blob)

    assert results['kept_ssh_revocations']['kept'] == [] and SSHRevocationTombstone.query.count() == 0


def test_a_suspension_of_an_uploaded_crl_is_read_again_after_a_replacement(target):  # noqa: F811
    from models import CA, Certificate, RevokedSerial
    from services.crl import CRLService
    from services.crl.register import cas_with_pending_crls, record_pending_crls
    from tests.test_revocation_external_crl_ca import _crl
    _user('hold-admin')
    issuer = _authority_row('hold-ca')
    ca, key, _certificate = issuer
    prv, ca.prv = ca.prv, None  # its CRL comes from the machine that holds the key
    row = _certificate_row('hold-leaf', issuer)
    db.session.commit()
    serial, ca_id = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).serial_number, ca.id
    blob = _snapshot()
    made = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=2)
    cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    CRLService.install_external_crl(ca_id, _crl(key, cert, number=7, entries=[
        (serial, made, x509.ReasonFlags.certificate_hold, None)]), username='t')
    assert Certificate.query.filter_by(refid='hold-leaf').one().revoke_reason == 'certificateHold'

    _restore(blob)

    assert RevokedSerial.query.count() == 0 and cas_with_pending_crls() == [ca_id]
    ca = db.session.get(CA, ca_id)
    record_pending_crls(ca)  # the scheduler's pass
    assert Certificate.query.filter_by(refid='hold-leaf').one().revoke_reason == 'certificateHold'
    ca.prv = prv
    db.session.commit()
    signed = x509.load_der_x509_crl(CRLService.generate_crl(ca_id).crl_der)
    assert [e.serial_number for e in signed] == [serial]


@pytest.mark.parametrize('here,archived,after', [
    (datetime(2026, 5, 1), None, datetime(2026, 5, 1)),
    (datetime(2026, 5, 1), datetime(2026, 4, 1), datetime(2026, 5, 1)),
    (datetime(2026, 4, 1), datetime(2026, 5, 1), datetime(2026, 5, 1)),
    (None, datetime(2026, 5, 1), datetime(2026, 5, 1))])
def test_a_merge_never_gives_back_a_voided_vote(target, here, archived, after):  # noqa: F811
    from models import User
    _user('votes-admin')
    voter = _user('votes-voter')
    voter.approvals_void_before = archived
    blob = _snapshot()
    voter.approvals_void_before = here
    db.session.commit()

    _restore(blob, mode='merge')
    assert User.query.filter_by(username='votes-voter').one().approvals_void_before == after

    _restore(blob)  # a replacement follows the archive
    assert User.query.filter_by(username='votes-voter').one().approvals_void_before == archived

"""An archive written by 3.13, restored over an instance of this release that lived on: a replacement and a
merge lose no revocation, and the next CRLs and KRL list them. SQLite and PostgreSQL.

The fixture: a signing CA (three certificates, one revoked), an offline CA (two, an uploaded CRL #4 of 3.13,
which kept no record of its entries), an SSH CA (two certificates without expiry, one revoked)."""
from datetime import datetime
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, RevokedSerial, db
from models.crl import CRLMetadata
from models.ssh import SSHCertificate, SSHCertificateAuthority
from services.crl import CRLService
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _orphans, _restore, target,
)

ARCHIVE = Path(__file__).parent / 'fixtures' / 'backup_3_13.ucmbkp'
OFFLINE_KEY = ec.derive_private_key(313001002, ec.SECP256R1())
R = x509.ReasonFlags


def _cert(refid):
    return Certificate.query.filter_by(refid=refid).one()


def _ca(refid):
    return CA.query.filter_by(refid=refid).one()


def _listed(refid):
    row = CRLService.generate_crl(_ca(refid).id)
    return {e.serial_number for e in x509.load_der_x509_crl(row.crl_der)}


def _uploaded(number, entries):
    issuer = x509.Name.from_rfc4514_string('CN=Frozen Offline CA')
    builder = (x509.CertificateRevocationListBuilder().issuer_name(issuer).last_update(datetime(2026, 3, number))
               .next_update(datetime(2055, 1, 1)).add_extension(x509.CRLNumber(number), critical=False))
    for serial, reason in entries:
        builder = builder.add_revoked_certificate(
            x509.RevokedCertificateBuilder().serial_number(serial).revocation_date(datetime(2026, 1, 20))
            .add_extension(x509.CRLReason(reason), critical=False).build())
    return builder.sign(OFFLINE_KEY, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def _lives_on():
    """After the archive: revocations of each kind, a renewal, a CA of its own."""
    from services.cert import versions
    from services.cert_service import CertificateService
    from services.ssh_cert import SSHCertificateService
    from tests.test_backup_cross_installation import _leaf, _stored_certificate, _stored_key
    from utils.datetime_utils import utc_now
    CertificateService.revoke_certificate(_cert('frozen-valid').id, reason='superseded', username='t')
    SSHCertificateService.revoke_certificate(
        SSHCertificate.query.filter_by(key_id='frozen-ssh-valid').one().id, reason='keyCompromise', username='t')
    CRLService.install_external_crl(_ca('frozen-offline').id, _uploaded(5, [
        (3001, R.superseded), (3999, R.superseded), (3002, R.certificate_hold)]), username='t')
    row, signing = _cert('frozen-renewed'), _ca('frozen-signing')
    captured = versions.capture(row)
    key, new = _leaf('frozen-renewed.example.test', ec.derive_private_key(313001001, ec.SECP256R1()),
                     x509.load_pem_x509_certificate(__import__('base64').b64decode(signing.crt)))
    row.crt, row.prv, row.serial_number = _stored_certificate(new), _stored_key(key), str(new.serial_number)
    row.renewed_at = utc_now()
    versions.store(row, captured, versions.Choice(versions.KEEP), utc_now())
    late = _authority_row('late-ca')
    leaf = _certificate_row('late-leaf', late)
    db.session.commit()
    CertificateService.revoke_certificate(leaf.id, reason='keyCompromise', username='t')
    return row.serial_number


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_3_13_archive_over_an_instance_that_lived_on(target, mode):  # noqa: F811
    from models.kept_revocation import KeptRevocation
    from services.crl.register import record_pending_crls
    from services.ssh_krl_service import _revocation_lines
    blob = ARCHIVE.read_bytes()
    _restore(blob)
    assert {c.refid: c.revoked for c in Certificate.query if c.caref == 'frozen-signing'} == {
        'frozen-renewed': False, 'frozen-valid': False, 'frozen-revoked': True}
    renewed = _lives_on()

    results = _restore(blob, mode=mode)

    assert _orphans() == []
    assert _cert('frozen-valid').revoke_reason == 'superseded' and _cert('frozen-revoked').revoked
    assert _listed('frozen-signing') == {2002, 2003}
    lines = _revocation_lines(SSHCertificateAuthority.query.filter_by(descr='frozen-ssh').one().id)
    assert len(set(lines)) == 2
    if mode == 'replace':
        assert _cert('frozen-renewed').serial_number == '2001'
        assert CA.query.filter_by(refid='late-ca').count() == 0 and KeptRevocation.query.count() == 1
    else:
        assert _cert('frozen-renewed').serial_number == renewed and results['kept_certificates']
        assert len(_listed('late-ca')) == 1

    # The uploaded CRL is the one served: its entries are in the register again, the suspension included
    offline = _ca('frozen-offline')
    assert CRLMetadata.query.filter_by(ca_id=offline.id).order_by(CRLMetadata.crl_number.desc()).first().crl_number == 5
    record_pending_crls(offline)
    assert {r.serial_number: r.revoke_reason for r in RevokedSerial.query.filter_by(caref='frozen-offline')} == {
        '3001': 'superseded', '3999': 'superseded', '3002': 'certificateHold'}
    assert _cert('frozen-listed').revoked and _cert('frozen-held').revoke_reason == 'certificateHold'

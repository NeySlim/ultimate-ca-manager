"""A merge never empties a certificate or a key held here, nor replaces it by an older one, renewed or not:
an external certificate received, a CSR signed, a certificate imported over another, a key given back to its
CA. The report names what is kept; a replacement follows the archive. SQLite and PostgreSQL."""
import base64
from datetime import datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, CAPreviousCertificate, Certificate, CertificateTemplate, db
from models.hsm import HsmKey, HsmProvider
from services.backup.restore_report import with_restore_warnings
from services.ca import previous_certs
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _restore, _snapshot, _stored_certificate, _stored_key, _user, target,
)

SAID = 'certificate(s) or key(s) held here were kept over the backup: '


def _again(row, issuer_key=None, key=None, days=0):
    """Another certificate for the name of *row*, starting *days* from its own."""
    held = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    key = key or ec.generate_private_key(ec.SECP256R1())
    start = held.not_valid_before_utc + timedelta(days=days)
    return key, (x509.CertificateBuilder().subject_name(held.subject).issuer_name(held.issuer)
                 .public_key(key.public_key()).serial_number(x509.random_serial_number())
                 .not_valid_before(start).not_valid_after(start + timedelta(days=300))
                 .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                 .sign(issuer_key or key, hashes.SHA256()))


def _put(row, certificate, key=None):
    row.crt, row.serial_number = _stored_certificate(certificate), format(certificate.serial_number, 'x')
    row.valid_from = certificate.not_valid_before_utc.replace(tzinfo=None)
    row.valid_to = certificate.not_valid_after_utc.replace(tzinfo=None)
    if key is not None:
        row.prv = _stored_key(key)


def _held(row):
    return row.crt, row.prv, row.serial_number, row.valid_from


def _merged(blob, model, refid):
    results = _restore(blob, mode='merge')
    db.session.expire_all()
    said = with_restore_warnings('Done.', results)
    return model.query.filter_by(refid=refid).one(), results.get('kept_certificates', []), said


def test_a_csr_signed_since_keeps_its_certificate(target):  # noqa: F811
    template = CertificateTemplate(name='kept-template', template_type='web_server', key_type='EC-P256',
                                   validity_days=30, dn_template='{}', extensions_template='{}')
    db.session.add(template)
    row = _certificate_row('csr-signed', _authority_row('csr-signed-ca'))
    signed = _held(row)
    row.crt = row.serial_number = row.valid_from = None
    blob = _snapshot()
    row.crt, row.prv, row.serial_number, row.valid_from = signed
    row.template_id = template.id
    db.session.commit()

    row, [line], said = _merged(blob, Certificate, 'csr-signed')

    assert _held(row) == signed and row.template_id is not None
    assert f'1 {SAID}{line}' in said and 'csr-signed' in line and 'has no certificate for it' in line


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_an_external_ca_completed_since(target, mode):  # noqa: F811
    _user('external-admin')
    ca, _key, _certificate = _authority_row('external-done')
    done = _held(ca)
    ca.crt = ''
    blob = _snapshot()
    ca.crt = done[0]
    db.session.commit()
    if mode == 'replace':
        assert 'kept_certificates' not in _restore(blob, mode='replace')
        db.session.expire_all()
        assert CA.query.filter_by(refid='external-done').one().crt == ''
        return
    ca, [line], _said = _merged(blob, CA, 'external-done')
    assert _held(ca) == done and 'external-done' in line


@pytest.mark.parametrize('days, kept', [(5, True), (-5, False)])
def test_a_certificate_imported_over_another_is_compared_by_date(target, days, kept):  # noqa: F811
    issuer = _authority_row('imported-ca')
    row = _certificate_row('imported', issuer)
    archived = _held(row)[2]
    blob = _snapshot()
    key, certificate = _again(row, issuer[1], days=days)
    _put(row, certificate, key)
    db.session.commit()
    here = _held(row)

    row, lines, _said = _merged(blob, Certificate, 'imported')

    assert (_held(row) == here) is kept and (row.serial_number == archived) is not kept
    assert [f"the backup's {archived} is older" in line for line in lines] == ([True] if kept else [])


def test_the_archive_renewed_later_wins_whatever_its_dates(target):  # noqa: F811
    issuer = _authority_row('later-ca')
    row = _certificate_row('later', issuer)
    row.renewed_at = datetime(2026, 5, 1)
    archived, blob = row.serial_number, _snapshot()
    key, certificate = _again(row, issuer[1], days=1)
    _put(row, certificate, key)
    row.renewed_at = datetime(2026, 4, 1)
    db.session.commit()
    assert _merged(blob, Certificate, 'later')[0].serial_number == archived


@pytest.mark.parametrize('model', [CA, Certificate])
def test_a_key_given_back_since_stays(target, model):  # noqa: F811
    issuer = _authority_row('key-back')
    row = issuer[0] if model is CA else _certificate_row('key-back', issuer)
    key, row.prv = row.prv, None
    if model is CA:
        row.offline, row.offline_mode = True, 'delete'
    blob = _snapshot()
    row.prv = key
    if model is CA:
        row.offline, row.offline_mode = False, None
    db.session.commit()

    row, [line], _said = _merged(blob, model, 'key-back')

    assert row.prv == key and 'key-back (its key: the backup has none)' == line
    assert model is Certificate or (row.offline, row.offline_mode) == (False, None)


@pytest.mark.parametrize('certificate', ['the same', 'received since'])
def test_a_ca_put_on_an_hsm_key_since_stays_on_it(target, certificate):  # noqa: F811
    ca, _key, _certificate = _authority_row('on-hsm')
    crt, ca.prv = ca.crt, None
    ca.crt = crt if certificate == 'the same' else ''
    blob = _snapshot()
    provider = HsmProvider(name='kept-hsm', type='pkcs11', config='{}')
    db.session.add(provider)
    db.session.flush()
    key = HsmKey(provider_id=provider.id, key_identifier='kept', label='kept', algorithm='EC-P256',
                 key_type='asymmetric', purpose='signing')
    db.session.add(key)
    db.session.flush()
    ca.crt, ca.hsm_key_id = crt, key.id
    db.session.commit()
    key_id = key.id

    ca, [line], _said = _merged(blob, CA, 'on-hsm')

    assert (ca.crt, ca.hsm_key_id) == (crt, key_id) and 'on-hsm' in line


def test_a_ca_replaced_since_stays_and_the_archive_revokes_the_earlier_one(target):  # noqa: F811
    """By the replacement recorded here, not by the dates: another CA may date a new certificate back."""
    ca, key, _certificate = _authority_row('ca-replaced')
    ca.revoked, ca.revoke_reason, ca.revoked_at = True, 'superseded', datetime(2026, 3, 4, 5, 6, 7)
    blob = _snapshot()
    ca.revoked, ca.revoke_reason, ca.revoked_at = False, None, None
    _key, certificate = _again(ca, key=key, days=-3)
    previous_certs.keep(ca, certificate, previous_certs.REINSTALLED)
    _put(ca, certificate)
    db.session.commit()
    here = _held(ca)

    ca, [line], _said = _merged(blob, CA, 'ca-replaced')

    assert _held(ca) == here and not ca.revoked and 'is older' in line
    previous = CAPreviousCertificate.query.one()
    assert (previous.revoked, previous.revoke_reason) == (True, 'superseded')


def test_a_ca_behind_takes_the_certificate_the_archive_replaced_it_with(target):  # noqa: F811
    ca, key, first = _authority_row('ca-behind')
    before = _held(ca)
    _key, certificate = _again(ca, key=key, days=-3)
    previous_certs.keep(ca, certificate, previous_certs.REINSTALLED)
    _put(ca, certificate)
    later, blob = ca.serial_number, _snapshot()
    CAPreviousCertificate.query.delete()
    _put(ca, first)
    db.session.commit()
    assert _held(ca)[2] == before[2]

    ca, lines, _said = _merged(blob, CA, 'ca-behind')

    assert ca.serial_number == later and not lines and ca.prv
    assert CAPreviousCertificate.query.one().crt == before[0]


@pytest.mark.parametrize('model', [CA, Certificate])
def test_a_later_certificate_without_its_key_does_not_take_the_key_held(target, model):  # noqa: F811
    issuer = _authority_row('keyless')
    row = issuer[0] if model is CA else _certificate_row('keyless', issuer)
    here = _held(row)
    _key, certificate = _again(row, issuer[1] if model is Certificate else None, days=0.5)
    _put(row, certificate)
    row.prv = None
    blob = _snapshot()
    row.crt, row.prv, row.serial_number, row.valid_from = here
    db.session.commit()

    row, [line], _said = _merged(blob, model, 'keyless')

    assert _held(row) == here and 'comes without its key' in line


def test_the_same_certificate_is_written_as_the_archive_has_it(target):  # noqa: F811
    ca, _key, _certificate = _authority_row('ca-same')
    blob = _snapshot()
    ca.descr = 'renamed here'
    db.session.commit()
    ca, lines, _said = _merged(blob, CA, 'ca-same')
    assert ca.descr == 'ca-same' and ca.prv and not lines

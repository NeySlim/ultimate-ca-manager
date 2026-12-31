"""A certificate revoked or suspended, then replaced by an import: whichever archive is restored over it, made
before its revocation, before its replacement or after, it stays revoked in its row, in the CRL and over OCSP.
One case apart, import or not: a replacing restore puts a suspension back as the archive had it."""
import base64

import pytest
from cryptography import x509

from models import Certificate, db
from services.cert import versions
from services.cert.issued_lookup import apply_persisted_revocation
from services.cert_service import CertificateService
from tests.test_import_never_lifts_a_revocation import REASONS
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _leaf, _restore, _snapshot, _stored_certificate, _stored_key, _user, target,
)
from tests.test_revocation_record_rule import _surfaces

pytestmark = pytest.mark.usefixtures('app')


def _import_over(row, issuer):
    """What the import route does to the record it updates."""
    _ca, ca_key, ca_certificate = issuer
    key, new = _leaf(f'{row.refid}.example.test', ca_key, ca_certificate)
    replaced = versions.capture_for_import(row, new)
    row.crt, row.prv, row.serial_number = _stored_certificate(new), _stored_key(key), str(new.serial_number)
    row.revoked, row.revoked_at, row.revoke_reason, row.invalidity_at, row.archived = False, None, None, None, False
    versions.store_imported(row, replaced)
    apply_persisted_revocation(row)
    db.session.commit()
    return new


@pytest.mark.parametrize('mode', ['merge', 'replace'])
@pytest.mark.parametrize('made', ['before the revocation', 'before the replacement', 'after the replacement'])
@pytest.mark.parametrize('reason', REASONS)
def test_it_stays_revoked(app, target, reason, made, mode):  # noqa: F811
    if (reason, made, mode) == ('certificateHold', 'before the revocation', 'replace'):
        pytest.skip('a suspension follows the archive: test_a_suspension_follows_the_archive_that_replaces')
    _user('imported-over-admin')
    issuer = _authority_row('imported-over-ca')
    row = _certificate_row('imported-over', issuer)
    db.session.commit()
    old = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    archives = {'before the revocation': _snapshot()}
    CertificateService.revoke_certificate(row.id, reason, username='t')
    archives['before the replacement'] = _snapshot()
    new = _import_over(db.session.get(Certificate, row.id), issuer)
    archives['after the replacement'] = _snapshot()

    _restore(archives[made], mode=mode)

    db.session.expire_all()
    from models import CA
    ca_id = CA.query.filter_by(refid='imported-over-ca').one().id
    flag = REASONS[reason]
    assert _surfaces(app, ca_id, old) == ('revoked', flag, flag, 'revoked')
    db.session.expire_all()
    [held] = Certificate.query.filter_by(serial_number=str(old.serial_number)).all()
    from services.cert.issued_lookup import effective_revocation
    assert (held.revoked, held.revoke_reason, effective_revocation(held).revoke_reason) == (True, reason, reason)
    in_service = Certificate.query.filter_by(serial_number=str(new.serial_number)).all()
    assert [bool(r.revoked) for r in in_service] == ([] if mode == 'replace' and not made.startswith('after') else [False])


@pytest.mark.parametrize('imported', [True, False])
def test_a_suspension_follows_the_archive_that_replaces(app, target, imported):  # noqa: F811
    _user('imported-over-admin')
    issuer = _authority_row('imported-over-ca')
    row = _certificate_row('imported-over', issuer)
    db.session.commit()
    old = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    before = _snapshot()
    CertificateService.revoke_certificate(row.id, 'certificateHold', username='t')
    if imported:
        _import_over(db.session.get(Certificate, row.id), issuer)

    _restore(before, mode='replace')

    from models import CA
    assert _surfaces(app, CA.query.filter_by(refid='imported-over-ca').one().id, old) == ('good', None, None, 'ok')

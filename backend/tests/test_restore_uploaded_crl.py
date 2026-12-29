"""A backup carries the uploaded CRL each CA serves, and a suspension made by an uploaded CRL ends with it, a
restore in between or not. One decided in UCM is never lifted by a CRL. SQLite and PostgreSQL."""
import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509

from models import db
from services.backup.errors import BackupSchemaError
from tests.test_backup_cross_installation import PASSWORD, _service
from tests.test_backup_hostile_corpus import _reseal
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _authority_row, _certificate_row, _restore, _snapshot, _stored_certificate, _user, target,
)
from tests.test_revocation_external_crl_ca import _ca_cert, _crl, _key

R = x509.ReasonFlags
UNKNOWN, FINAL = 987654321, 123456789
DATED = 20261229101500  # a date and time, as some CAs number their CRLs


def _ago(**delta):
    return datetime.now(timezone.utc).replace(microsecond=0) - timedelta(**delta)


def _naive(when):
    return when.replace(tzinfo=None)


def _root(refid):
    """A CA whose key is not in UCM: ``(row, key, certificate)``."""
    issuer = _authority_row(refid)
    issuer[0].prv = None
    db.session.commit()
    return issuer


def _upload(issuer, number, *entries, this_update=None):
    from models import CA
    from services.crl import CRLService
    ca = CA.query.filter_by(refid=issuer[0] if isinstance(issuer[0], str) else issuer[0].refid).one()
    return CRLService.install_external_crl(ca.id, _crl(issuer[1], issuer[2], entries, number, this_update))


def _held(serial, when):
    return serial, when, R.certificate_hold, None


def _served(refid):
    from models import CA
    from models.crl import CRLMetadata
    ca = CA.query.filter_by(refid=refid).one()
    return CRLMetadata.query.filter_by(ca_id=ca.id, is_delta=False).order_by(CRLMetadata.crl_number.desc()).first()


def _serial(row):
    return x509.load_pem_x509_certificate(base64.b64decode(row.crt)).serial_number


def _records(refid):
    from models import RevokedSerial
    db.session.expire_all()
    return {int(r.serial_number): (r.revoke_reason, r.revoked_at) for r in RevokedSerial.query.filter_by(caref=refid)}


def _certificate(refid):
    from models import Certificate
    db.session.expire_all()
    return Certificate.query.filter_by(refid=refid).one()


def _new_server():
    """Nothing of the PKI is left here, its numbering included."""
    from models import CA, Certificate, OCSPResponse, RevokedSerial
    from models.crl import CRLMetadata, CRLNumberCounter
    from models.kept_revocation import KeptRevocation
    for model in (OCSPResponse, CRLMetadata, CRLNumberCounter, RevokedSerial, Certificate, KeptRevocation, CA):
        model.query.delete()
    db.session.commit()


def test_a_new_server_serves_the_uploaded_crl_and_follows_the_next_one(target):
    from services.crl.external import ExternalCRLConflict
    _user('fresh-admin')
    issuer = _root('fresh-root')
    leaf = _certificate_row('fresh-leaf', issuer)
    serial, when = _serial(leaf), _ago(hours=5)
    entries = [_held(serial, when), _held(UNKNOWN, when), (FINAL, when, R.superseded, None)]
    named = 'fresh-root', issuer[1], issuer[2]
    _upload(issuer, 1)
    der = _upload(issuer, 7, *entries).crl_der
    blob = _snapshot()
    _new_server()

    results = _restore(blob)

    row = _served('fresh-root')
    assert (row.crl_number, row.is_external, bytes(row.crl_der), row.revoked_count) == (7, True, bytes(der), 3)
    assert results['uploaded_crls'] == 1
    assert _certificate('fresh-leaf').revoke_reason == 'certificateHold'
    with pytest.raises(ExternalCRLConflict):
        _upload(named, 7, *entries)
    db.session.rollback()

    _upload(named, 8, (FINAL, when, R.superseded, None))
    assert set(_records('fresh-root')) == {FINAL}
    assert _certificate('fresh-leaf').revoked is False


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_restore_does_not_bring_back_a_suspension_the_served_crl_ended(target, mode):
    from models import CA, AuditLog
    _user('same-admin')
    issuer = _root('same-root')
    named = 'same-root', issuer[1], issuer[2]
    leaf, moved = _certificate_row('same-leaf', issuer), _certificate_row('same-moved', issuer)
    local = _certificate_row('same-local', issuer)
    sub_key = _key()
    sub_cert = _ca_cert('same-sub', sub_key, issuer[2], issuer[1])
    db.session.add(CA(refid='same-sub', descr='same-sub', url_slug='same-sub', caref='same-root',
                      crt=_stored_certificate(sub_cert), subject=sub_cert.subject.rfc4514_string(),
                      issuer=sub_cert.issuer.rfc4514_string(), serial_number=str(sub_cert.serial_number)))
    first, later, here = _ago(days=3), _ago(days=1), _naive(_ago(days=2))
    held, again, own = _serial(leaf), _serial(moved), _serial(local)
    _hold_here(local, here)
    _upload(issuer, 1, *(_held(s, first) for s in (held, again, UNKNOWN, sub_cert.serial_number)))
    assert CA.query.filter_by(refid='same-sub').one().chain_block() == 'hold'
    blob = _snapshot()
    _upload(named, 2, _held(again, later))
    assert set(_records('same-root')) == {again, own}

    _restore(blob, mode=mode)

    assert _records('same-root') == {again: ('certificateHold', _naive(later)), own: ('certificateHold', here)}
    assert _served('same-root').crl_number == 2
    leaf = _certificate('same-leaf')
    assert (leaf.revoked, leaf.revoked_at, leaf.revoke_reason) == (False, None, None)
    assert _certificate('same-moved').revoked_at == _naive(later) and _certificate('same-local').revoked is True
    from models.ca import clear_request_caches
    clear_request_caches()
    assert CA.query.filter_by(refid='same-sub').one().chain_block() is None
    assert AuditLog.query.filter_by(action='certificate_unheld', resource_id=str(leaf.id)).count() >= 1

    _upload(named, 3)
    assert set(_records('same-root')) == {own}


def _hold_here(row, when):
    """A suspension decided in UCM."""
    from models import RevokedSerial
    row.revoked, row.revoked_at, row.revoke_reason = True, when, 'certificateHold'
    db.session.add(RevokedSerial(caref=row.caref, serial_number=str(_serial(row)), revoked_at=when,
                                 revoke_reason='certificateHold', valid_to=row.valid_to, certificate_id=row.id))
    db.session.commit()


def test_a_suspension_decided_in_ucm_outlives_the_crl_ucm_signed(target):
    """UCM signed a CRL with it, then the key left: the uploaded CRL that lacks it lifts nothing."""
    from services.crl import CRLService
    issuer = _authority_row('own-root')
    leaf = _certificate_row('own-leaf', issuer)
    when = _naive(_ago(hours=3))
    _hold_here(leaf, when)
    signed = CRLService.generate_crl(issuer[0].id)
    assert _serial(leaf) in {e.serial_number for e in x509.load_der_x509_crl(signed.crl_der)}
    issuer[0].prv = None
    db.session.commit()

    _upload(issuer, signed.crl_number + 1, this_update=_ago(seconds=-5))

    assert _records('own-root') == {_serial(leaf): ('certificateHold', when)}
    assert _certificate('own-leaf').revoked is True


@pytest.mark.parametrize('here,served', [(3, 3), (1, 2)], ids=['newer here', 'older here'])
def test_a_restore_never_serves_an_older_crl(target, here, served):
    from models.crl import CRLMetadata
    _user('order-admin')
    issuer = _root('order-root')
    named = 'order-root', issuer[1], issuer[2]
    _upload(issuer, 2, _held(UNKNOWN, _ago(hours=9)), this_update=_ago(hours=6))
    blob = _snapshot()
    CRLMetadata.query.delete()
    from models.crl import CRLNumberCounter
    CRLNumberCounter.query.delete()
    db.session.commit()
    _upload(named, here, this_update=_ago(hours=4 if here > 2 else 8))

    _restore(blob)

    assert _served('order-root').crl_number == served
    # The archived one is kept beside a newer one: it says which suspensions were its own
    assert CRLMetadata.query.count() == 2
    assert (UNKNOWN in _records('order-root')) == (served == 2)
    _restore(blob)
    assert CRLMetadata.query.count() == 2


def _edited(blob, edit):
    data = _service()._decrypt_framed(blob, PASSWORD)[1]
    edit(data)
    return _reseal(blob, data)


def test_an_archive_older_than_the_section_is_read(target):
    _user('old-admin')
    issuer = _root('old-root')
    _upload(issuer, 4, (FINAL, _ago(hours=2), R.superseded, None))
    blob = _edited(_snapshot(), lambda data: data.pop('uploaded_crls'))

    results = _restore(blob)

    assert results['uploaded_crls'] == 0 and _served('old-root').crl_number == 4
    assert set(_records('old-root')) == {FINAL}


@pytest.mark.parametrize('pem', ['unreadable', 'of another CA'])
def test_a_crl_that_is_not_the_cas_is_left_out_and_said(target, pem):
    _user('foreign-admin')
    issuer = _root('foreign-root')
    _upload(issuer, 4)
    other = _authority_row('foreign-other')

    def replace(data):
        data['uploaded_crls'][0]['crl_pem'] = (
            'garbage' if pem == 'unreadable' else _crl(other[1], other[2], number=4).decode())
    blob = _edited(_snapshot(), replace)
    _new_server()

    results = _restore(blob)

    assert _served('foreign-root') is None and results['uploaded_crls'] == 0
    assert any('foreign-root' in warning and 'CRL #4' in warning for warning in results['warnings'])


def test_only_the_uploaded_crl_served_travels(target):
    from services.crl import CRLService
    issuer, signing = _root('only-root'), _authority_row('only-signing')
    for number in (1, 2):
        _upload(issuer, number)
    CRLService.generate_crl(signing[0].id)
    data = _service()._decrypt_framed(_snapshot(), PASSWORD)[1]
    assert [(row['crl_number'], row['ca_id_ref']) for row in data['uploaded_crls']] == [(2, {'refid': 'only-root'})]


def test_a_suspension_decided_in_ucm_after_an_uploaded_one_ended_is_its_own(target):
    issuer = _root('twice-root')
    leaf = _certificate_row('twice-leaf', issuer)
    named, when = ('twice-root', issuer[1], issuer[2]), _naive(_ago(hours=1))
    _upload(named, 1, _held(_serial(leaf), _ago(hours=9)))
    _upload(named, 2)
    assert _records('twice-root') == {}
    _hold_here(_certificate('twice-leaf'), when)

    _upload(named, 3)

    assert _records('twice-root') == {_serial(_certificate('twice-leaf')): ('certificateHold', when)}


def test_a_suspension_follows_the_archive_where_ucm_signs_the_crl(target):
    """The CRL served is UCM's own, signed without the suspension: it ends in UCM, not by that CRL."""
    from models import CA, RevokedSerial
    from services.crl import CRLService
    from tests.test_restore_replace_dependents import _stored_key
    _user('signs-admin')
    issuer = _root('signs-root')
    when = _ago(hours=9)
    _upload(issuer, 1, _held(UNKNOWN, when), this_update=_ago(hours=8))
    ca = CA.query.filter_by(refid='signs-root').one()
    ca.prv = _stored_key(issuer[1])
    blob = _snapshot()
    RevokedSerial.query.delete()
    db.session.commit()
    CRLService.generate_crl(ca.id)

    _restore(blob)

    assert _records('signs-root') == {UNKNOWN: ('certificateHold', _naive(when))}


def test_the_numbering_goes_on_from_the_crl_of_an_archive_without_counters(target):
    from services.crl.external import ExternalCRLConflict
    _user('floor-admin')
    issuer = _root('floor-root')
    _upload(issuer, 7)
    blob = _edited(_snapshot(), lambda data: data.pop('crl_number_counters'))
    _new_server()
    _restore(blob)
    from models.crl import CRLNumberCounter
    assert CRLNumberCounter.query.one().last_number == 7
    with pytest.raises(ExternalCRLConflict):
        _upload(('floor-root', *issuer[1:]), 6)


def test_a_crl_whose_number_and_date_disagree_is_left_out(target):
    from models.crl import CRLMetadata, CRLNumberCounter
    _user('odd-admin')
    issuer = _root('odd-root')
    _upload(issuer, 1, this_update=_ago(hours=1))
    blob = _snapshot()
    CRLMetadata.query.delete()
    CRLNumberCounter.query.delete()
    db.session.commit()
    _upload(('odd-root', *issuer[1:]), 2, this_update=_ago(hours=3))

    _restore(blob)

    assert [row.crl_number for row in CRLMetadata.query] == [2]


def _gone(refid):
    from models import CA
    from services.ca_service import CAService
    assert CAService.delete_ca(CA.query.filter_by(refid=refid).one().id)
    db.session.expire_all()


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_ca_deleted_since_does_not_come_back_with_a_crl_older_than_its_last(target, mode):
    """The numbering outlives the CA: a CRL published here after the archived one stays the last word."""
    _user('gone-admin')
    issuer = _root('gone-root')
    named = 'gone-root', issuer[1], issuer[2]
    _upload(issuer, 7, this_update=_ago(hours=6))
    blob = _snapshot()
    _upload(named, 9, (FINAL, _ago(hours=5), R.key_compromise, None), this_update=_ago(hours=4))
    _gone('gone-root')

    results = _restore(blob, mode=mode)

    assert _served('gone-root') is None and results['uploaded_crls'] == 0
    assert any('gone-root' in told and 'CRL #7' in told and '#9 is the last' in told for told in results['warnings'])


def test_the_last_crl_of_a_ca_deleted_since_comes_back_with_it(target):
    _user('last-admin')
    issuer = _root('last-root')
    _upload(issuer, 7)
    blob = _snapshot()
    _gone('last-root')
    assert _restore(blob)['uploaded_crls'] == 1 and _served('last-root').crl_number == 7


def test_a_new_server_serves_the_crl_whatever_the_archived_counter(target):
    """The counter of the archive says what the source allocated, not what was published here."""
    _user('ahead-admin')
    issuer = _root('ahead-root')
    _upload(issuer, 7)
    blob = _edited(_snapshot(), lambda data: data['crl_number_counters'][0].update(last_number=12))
    _new_server()
    assert _restore(blob)['uploaded_crls'] == 1 and _served('ahead-root').crl_number == 7


def _signed(issuer, *extensions):
    from cryptography.hazmat.primitives import hashes, serialization
    now = _ago(hours=1)
    builder = (x509.CertificateRevocationListBuilder().issuer_name(issuer[2].subject).last_update(now)
               .next_update(now + timedelta(days=7)))
    for extension, critical in extensions:
        builder = builder.add_extension(extension, critical=critical)
    return builder.sign(issuer[1], hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


def test_a_crl_without_a_number_keeps_the_one_ucm_gave_it(target):
    _user('plain-admin')
    issuer = _root('plain-root')
    from models import CA
    from services.crl import CRLService
    CRLService.install_external_crl(CA.query.filter_by(refid='plain-root').one().id, _signed(issuer).encode())
    number = _served('plain-root').crl_number
    blob = _snapshot()
    _new_server()
    assert _restore(blob)['uploaded_crls'] == 1 and _served('plain-root').crl_number == number


@pytest.mark.parametrize('edit', [
    {'crl_number': 900000}, {'crl_number': True}, 'delta', 0, -4, 2 ** 63, 10 ** 30], ids=str)
def test_a_crl_that_is_not_what_the_archive_says_is_left_out(target, edit):
    from models.crl import CRLNumberCounter
    _user('false-admin')
    issuer = _root('false-root')
    _upload(issuer, 4)
    if edit == 'delta':
        edit = {'crl_pem': _signed(issuer, (x509.CRLNumber(4), False), (x509.DeltaCRLIndicator(3), True))}
    elif isinstance(edit, int):  # a CRL without a number, which UCM numbers
        edit = {'crl_pem': _signed(issuer), 'crl_number': edit}
    blob = _edited(_snapshot(), lambda data: data['uploaded_crls'][0].update(edit))
    _new_server()

    results = _restore(blob)

    assert _served('false-root') is None and results['uploaded_crls'] == 0
    assert CRLNumberCounter.query.one().last_number == 4
    assert any('uploaded_crls' in told for told in results['warnings'])


@pytest.mark.parametrize('number', [2 ** 31, 2 ** 63 - 1], ids=str)
def test_a_crl_without_a_number_keeps_any_number_ucm_can_hold(target, number):
    _user('wide-admin')
    issuer = _root('wide-root')
    _upload(issuer, 4)
    edit = {'crl_pem': _signed(issuer), 'crl_number': number}
    blob = _edited(_snapshot(), lambda data: data['uploaded_crls'][0].update(edit))
    _new_server()
    assert _restore(blob)['uploaded_crls'] == 1 and _served('wide-root').crl_number == number


def test_a_crl_numbered_by_date_comes_back(target):
    from models.crl import CRLNumberCounter
    _user('dated-admin')
    issuer = _root('dated-root')
    _upload(issuer, DATED)
    blob = _snapshot()
    _new_server()
    assert _restore(blob)['uploaded_crls'] == 1 and _served('dated-root').crl_number == DATED
    assert CRLNumberCounter.query.one().last_number == DATED


def test_a_crl_without_a_number_after_a_dated_one_comes_back_under_its_own(target):
    from models import CA
    from services.crl import CRLService
    _user('next-admin')
    issuer = _root('next-root')
    _upload(issuer, DATED, this_update=_ago(hours=2))
    CRLService.install_external_crl(CA.query.filter_by(refid='next-root').one().id, _signed(issuer).encode())
    assert _served('next-root').crl_number == DATED + 1
    blob = _snapshot()
    _new_server()
    assert _restore(blob)['uploaded_crls'] == 1 and _served('next-root').crl_number == DATED + 1


def test_a_ca_given_its_key_back_signs_above_a_dated_crl(target):
    from models import CA
    from models.crl import CRLMetadata
    from services.crl import CRLService
    from tests.test_restore_replace_dependents import _stored_key
    issuer = _root('back-root')
    _upload(issuer, DATED, (FINAL, _ago(hours=3), R.superseded, None), this_update=_ago(hours=2))
    ca = CA.query.filter_by(refid='back-root').one()
    ca.prv, ca.cdp_enabled, ca.delta_crl_enabled = _stored_key(issuer[1]), True, True
    db.session.commit()

    CRLService.generate_crl(ca.id)

    signed = CRLMetadata.query.filter_by(is_external=False).order_by(CRLMetadata.crl_number).all()
    assert [(row.crl_number, row.is_delta, row.base_crl_number) for row in signed] == [
        (DATED + 1, False, None), (DATED + 2, True, DATED + 1)]
    for row in signed:
        crl = x509.load_der_x509_crl(row.crl_der)
        assert crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number == row.crl_number
    assert crl.extensions.get_extension_for_class(x509.DeltaCRLIndicator).value.crl_number == DATED + 1


@pytest.mark.parametrize('number', [2 ** 63, -1, 10 ** 30], ids=str)
def test_an_archived_counter_ucm_cannot_keep_is_refused_and_nothing_changes(target, number):
    from models import CA
    from models.crl import CRLMetadata, CRLNumberCounter
    _user('bound-admin')
    issuer = _root('bound-root')
    _upload(issuer, 4, this_update=_ago(hours=2))
    blob = _edited(_snapshot(), lambda data: data['crl_number_counters'][0].update(last_number=number))
    _upload(('bound-root', *issuer[1:]), 5, (FINAL, _ago(hours=1), R.superseded, None))
    CA.query.filter_by(refid='bound-root').update({'descr': 'renamed here'})
    db.session.commit()

    with pytest.raises(BackupSchemaError, match=r'counter 0 .*Nothing has been changed'):
        _restore(blob)

    db.session.rollback()
    db.session.expire_all()
    assert CA.query.one().descr == 'renamed here'
    assert CRLNumberCounter.query.one().last_number == 5
    assert sorted(row.crl_number for row in CRLMetadata.query) == [4, 5]
    assert set(_records('bound-root')) == {FINAL}


def test_an_archived_counter_at_the_limit_is_kept(target):
    from models.crl import CRLNumberCounter
    _user('top-admin')
    _upload(_root('top-root'), 4)
    blob = _edited(_snapshot(), lambda data: data['crl_number_counters'][0].update(last_number=2 ** 63 - 1))
    _new_server()
    _restore(blob)
    assert CRLNumberCounter.query.one().last_number == 2 ** 63 - 1

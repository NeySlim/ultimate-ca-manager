"""What the CRLs served miss, read for many CAs at once: the answer of one CA alone, in a number of
statements that does not grow with the CAs, and a certificate whose issuer was deleted then imported again."""
import base64
import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from sqlalchemy import event

from models import CA, Certificate, RevokedSerial, db
from models.ca_cross_certificate import CACrossCertificate
from models.ca_previous_certificate import CAPreviousCertificate
from models.crl import CRLMetadata
from services.crl import CRLService, content
from tests.test_revocation_external_crl_ca import _ca_cert, _crl, _key, _key_pem
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(scope='module')
def key():
    return _key()


def _stored(cert):
    return base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()


def _ca(key, cert, parent=None, name=None, **columns):
    row = CA(refid=f'unl-{uuid.uuid4().hex[:12]}', descr=name or cert.subject.rfc4514_string(), crt=_stored(cert),
             prv=base64.b64encode(_key_pem(key).encode()).decode(), subject=cert.subject.rfc4514_string(),
             issuer=cert.issuer.rfc4514_string(), serial_number=str(cert.serial_number), cdp_enabled=True,
             caref=parent.refid if parent is not None else None,
             valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
             valid_to=cert.not_valid_after_utc.replace(tzinfo=None), **columns)
    db.session.add(row)
    db.session.flush()
    return row


def _root(key, *entries):
    """A root and the CRL it serves, which lists *entries*."""
    cert = _ca_cert(f'Unlisted {uuid.uuid4().hex[:8]}', key)
    row = _ca(key, cert)
    crl = x509.load_pem_x509_crl(_crl(key, cert, entries=entries))
    db.session.add(CRLMetadata(
        ca_id=row.id, crl_number=1, this_update=crl.last_update_utc.replace(tzinfo=None),
        next_update=crl.next_update_utc.replace(tzinfo=None), crl_pem='-', revoked_count=len(entries),
        crl_der=crl.public_bytes(serialization.Encoding.DER), is_delta=False, is_external=False))
    db.session.flush()
    return row, cert


def _revoked(caref, reason='superseded', days=30):
    serial = x509.random_serial_number()
    db.session.add(RevokedSerial(caref=caref, serial_number=str(serial), revoked_at=utc_now(), revoke_reason=reason,
                                 valid_to=utc_now() + timedelta(days=days)))
    db.session.flush()
    return serial


def _cross(key, issuer, issuer_cert, model=CACrossCertificate, **columns):
    """A revoked certificate of another CA's key signed by *issuer*, without a record."""
    own = _ca(key, _ca_cert(f'Crossed {uuid.uuid4().hex[:8]}', key))
    cert = _ca_cert(f'Crossed {uuid.uuid4().hex[:8]}', key, issuer_cert, key)
    if model is CACrossCertificate:
        columns['subject'] = cert.subject.rfc4514_string()
    columns = {'issuer_caref': issuer.refid, **columns}
    db.session.add(model(
        ca_id=own.id, crt=_stored(cert), fingerprint_sha256=cert.fingerprint(hashes.SHA256()).hex(),
        issuer=cert.issuer.rfc4514_string(), serial_number=str(cert.serial_number), revoked=True,
        revoked_at=utc_now(), revoke_reason='keyCompromise', valid_to=cert.not_valid_after_utc.replace(tzinfo=None),
        **columns))
    db.session.flush()
    return cert.serial_number


def _answers(cas):
    content._ANSWERS.clear()
    rows = content.served_rows()
    return content.cas_with_unlisted(cas, CA.query.order_by(CA.id).all(), rows)


def _statements(run):
    seen = []

    def count(conn, cursor, statement, *_):
        seen.append(statement)
    event.listen(db.engine, 'before_cursor_execute', count)
    try:
        return run(), len(seen)
    finally:
        event.remove(db.engine, 'before_cursor_execute', count)


def test_many_cas_read_together_answer_as_one_alone(app, key, monkeypatch):
    with app.app_context():
        expected = {}
        listed = x509.random_serial_number()
        silent, _ = _root(key, (listed, utc_now(), x509.ReasonFlags.superseded, None))
        db.session.add(RevokedSerial(caref=silent.refid, serial_number=str(listed), revoked_at=utc_now(),
                                     revoke_reason='superseded', valid_to=utc_now() + timedelta(days=3)))
        held, _ = _root(key)
        _revoked(held.refid, 'certificateHold')
        expired, _ = _root(key)
        _revoked(expired.refid, days=-1)
        plain, _ = _root(key)
        _revoked(plain.refid), _revoked(plain.refid)
        expected[plain.id] = 2
        parent, parent_cert = _root(key)
        _ca(key, _ca_cert(f'Child {uuid.uuid4().hex[:8]}', key, parent_cert, key), parent, revoked=True,
            revoked_at=utc_now(), revoke_reason='cACompromise')
        expected[parent.id] = 1
        twin, twin_cert = _root(key)
        copy = _ca(key, twin_cert)
        _revoked(copy.refid)
        expected[twin.id] = 1
        for model in (CACrossCertificate, CAPreviousCertificate):
            for columns in ({}, {'issuer_caref': 'deleted-since'}):
                issuer, issuer_cert = _root(key)
                _cross(key, issuer, issuer_cert, model, **columns)
                expected[issuer.id] = 1
        # RFC 9608: no CRL lists a noRevAvail certificate; another without a record beside it is missed
        mixed, _ = _root(key)
        for flag in (True, None):
            serial = _revoked(mixed.refid)
            if flag is None:
                RevokedSerial.query.filter_by(caref=mixed.refid, serial_number=str(serial)).delete()
            db.session.add(Certificate(refid=f'unl-{uuid.uuid4().hex[:12]}', descr='x', caref=mixed.refid,
                                       serial_number=str(serial), revoked=True, revoked_at=utc_now(),
                                       revoke_reason='superseded', no_rev_avail=flag,
                                       valid_to=utc_now() + timedelta(days=3)))
        _revoked(mixed.refid)
        expected[mixed.id] = 2
        db.session.commit()
        cas = [db.session.get(CA, i) for i in (silent.id, held.id, expired.id, *expected)]
        alone = {}
        for ca in cas:
            alone.update(_answers([ca]))
        monkeypatch.setattr(content, 'FEW', 0)
        together = _answers(cas)
        assert {i: count for i, (count, _) in together.items()} == expected
        assert together == alone
        content._ANSWERS.clear()


def test_the_statements_do_not_grow_with_the_cas(app, key, monkeypatch):
    monkeypatch.setattr(content, 'FEW', 0)
    with app.app_context():
        cas = [_root(key)[0] for _ in range(12)]
        for ca in cas:
            _revoked(ca.refid)
        db.session.commit()
        few, three = _statements(lambda: _answers(cas[:3]))
        many, twelve = _statements(lambda: _answers(cas))
        assert (len(few), len(many)) == (3, 12)
        assert twelve == three
        content._ANSWERS.clear()


@pytest.mark.parametrize('model', [CACrossCertificate, CAPreviousCertificate])
def test_the_first_crl_of_an_issuer_imported_again_lists_the_certificate_it_revoked(app, key, model):
    """The link names the CA deleted since: the signature finds the one that holds its key now."""
    with app.app_context():
        issuer, cert = _root(key)
        serial = _cross(key, issuer, cert, model, issuer_caref='deleted-since')
        homonym, _ = _root(_key())
        homonym.subject = issuer.subject
        db.session.commit()
        assert [known.serial for known in content.missing_from_served_crl(issuer)] == [serial]
        assert model.query.filter_by(serial_number=str(serial)).one().issuer_caref == 'deleted-since', 'a read writes'
        assert content.missing_from_served_crl(homonym) == []
        signed = CRLService.generate_crl(issuer.id)
        assert serial in {e.serial_number for e in x509.load_der_x509_crl(signed.crl_der)}
        assert model.query.filter_by(serial_number=str(serial)).one().issuer_caref == issuer.refid

"""A CA deleted then back, by any door, still lists what it revoked (RFC 5280 §3.3): its final revocations
of unexpired certificates are kept for its name and key, as its CRL number is. SQLite and PostgreSQL."""
import json
import uuid
from datetime import timedelta

import pytest
from cryptography import x509

from models import CA, AuditLog, Certificate, RevokedSerial, db
from models.kept_revocation import KeptRevocation
from services.crl import CRLService, kept
from tests.conftest import get_json
from tests.test_revocation_external_crl_ca import BASE, _ca_cert, _import, _issue, _key, _key_pem, _pem
from tests.test_revocation_new_ca_certificate import _ocsp
from utils.crl_issuer import crl_issuer_key
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture(autouse=True)
def nothing_kept(app):
    yield
    with app.app_context():
        KeptRevocation.query.delete()
        db.session.commit()


@pytest.fixture
def ca(auth_client):
    key, name = _key(), f'Kept CA {uuid.uuid4().hex[:8]}'
    cert = _ca_cert(name, key)
    return dict(_import(auth_client, cert, key), key=key, cert=cert)


def _leaf(client, ca_id):
    r = _issue(client, ca_id)
    assert r.status_code == 201, r.data[:300]
    return get_json(r)['data']


def _gone_leaf(client, ca, reason):
    """A certificate revoked for *reason*, then deleted; returns its serial."""
    leaf = _leaf(client, ca['id'])
    r = client.post(f"/api/v2/certificates/{leaf['id']}/revoke", json={'reason': reason})
    assert r.status_code == 200, r.data[:300]
    serial = int(leaf['serial_number'])
    assert client.delete(f"/api/v2/certificates/{leaf['id']}").status_code in (200, 204)
    return serial


def _delete(client, ca_id):
    r = client.delete(f'{BASE}/{ca_id}')
    assert r.status_code == 204, r.data[:300]


def _signed(ca_id):
    row = CRLService.generate_crl(ca_id)
    return row.crl_number, {e.serial_number: e for e in x509.load_der_x509_crl(row.crl_der)}


def _kept(cert):
    return {row.serial_number: row for row in KeptRevocation.query.filter_by(issuer_key=crl_issuer_key(cert))}


def _by_ca_import(client, ca, monkeypatch):
    return _import(client, ca['cert'], ca['key'])['id']


def _by_cert_import(client, ca, monkeypatch):
    r = client.post('/api/v2/certificates/import', data={
        'pem_content': _pem(ca['cert']) + _key_pem(ca['key']), 'import_key': 'true'})
    assert r.status_code in (200, 201), r.data[:300]


def _by_smart_import(client, ca, monkeypatch):
    r = client.post('/api/v2/import/execute', data=json.dumps({
        'content': _pem(ca['cert']) + _key_pem(ca['key']), 'options': {}}), content_type='application/json')
    assert r.status_code == 200, r.data[:300]


def _by_opnsense(client, ca, monkeypatch):
    from tests.test_opnsense_import_pending import _ca_row, _import as _appliance
    assert _appliance(client, monkeypatch, [_ca_row(ca['cert'], 'Back', ca['key'])])['imported']['cas'] == 1


@pytest.mark.parametrize('back', [_by_ca_import, _by_cert_import, _by_smart_import, _by_opnsense],
                         ids=['ca import', 'cert import', 'smart import', 'opnsense'])
def test_the_crl_of_a_ca_that_came_back_lists_what_it_revoked(app, auth_client, ca, back, monkeypatch):
    serial = _gone_leaf(auth_client, ca, 'keyCompromise')
    held = _gone_leaf(auth_client, ca, 'certificateHold')
    with app.app_context():
        before, _ = _signed(ca['id'])
        was = RevokedSerial.query.filter_by(serial_number=str(serial)).one()
        facts = (was.revoked_at, was.revoke_reason, was.valid_to, was.public_key_sha256, was.published)
        audited = AuditLog.query.count()
    _delete(auth_client, ca['id'])
    with app.app_context():
        assert set(_kept(ca['cert'])) == {str(serial)}  # a hold may be lifted: it goes with the CA
        [entry] = AuditLog.query.filter(AuditLog.action == 'ca_deleted').order_by(AuditLog.id.desc()).limit(1)
        assert '1 final revocation(s) kept' in entry.details
    back(auth_client, ca, monkeypatch)
    with app.app_context():
        row = CA.query.filter_by(subject=ca['cert'].subject.rfc4514_string()).one()
        record = RevokedSerial.query.filter_by(caref=row.refid).one()
        assert (record.revoked_at, record.revoke_reason, record.valid_to, record.public_key_sha256,
                record.published) == facts
        assert not _kept(ca['cert'])
        number, entries = _signed(row.id)
        assert number > before and set(entries) == {serial}
        assert entries[serial].extensions.get_extension_for_class(x509.CRLReason).value.reason \
            == x509.ReasonFlags.key_compromise

        class Leaf:
            serial_number = serial
        assert _ocsp(row.id, Leaf) == 'revoked'
        assert held not in entries


def test_a_certificate_imported_again_under_it_is_revoked(app, auth_client, ca):
    leaf = _leaf(auth_client, ca['id'])
    with app.app_context():
        import base64
        pem = base64.b64decode(db.session.get(Certificate, leaf['id']).crt).decode()
    auth_client.post(f"/api/v2/certificates/{leaf['id']}/revoke", json={'reason': 'superseded'})
    auth_client.delete(f"/api/v2/certificates/{leaf['id']}")
    _delete(auth_client, ca['id'])
    _import(auth_client, ca['cert'], ca['key'])
    r = auth_client.post('/api/v2/certificates/import', data={'pem_content': pem, 'import_key': 'false'})
    assert r.status_code in (200, 201), r.data[:300]
    assert get_json(r)['data']['revoked'] is True


def test_another_record_of_the_key_takes_them_at_once(app, auth_client, ca):
    """A record of the same name and key without its key does not hold the deletion (one that publishes does)."""
    import base64
    serial = _gone_leaf(auth_client, ca, 'keyCompromise')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        twin_cert = _ca_cert(row.common_name, ca['key'], days_ago=9)
        twin = CA(refid=str(uuid.uuid4()), descr='Twin', subject=row.subject, issuer=row.issuer,
                  crt=base64.b64encode(_pem(twin_cert).encode()).decode(), serial_number=str(twin_cert.serial_number),
                  valid_to=row.valid_to)
        db.session.add(twin)
        db.session.commit()
        twin_refid = twin.refid
    _delete(auth_client, ca['id'])
    with app.app_context():
        assert RevokedSerial.query.filter_by(caref=twin_refid).one().serial_number == str(serial)
        assert not _kept(ca['cert'])


def test_an_expired_one_is_neither_kept_nor_taken_back(app, auth_client, ca):
    serial, late = _gone_leaf(auth_client, ca, 'superseded'), _gone_leaf(auth_client, ca, 'superseded')
    with app.app_context():
        RevokedSerial.query.filter_by(serial_number=str(serial)).update({'valid_to': utc_now() - timedelta(days=1)})
        db.session.commit()
    _delete(auth_client, ca['id'])
    with app.app_context():
        assert set(_kept(ca['cert'])) == {str(late)}
        KeptRevocation.query.update({'valid_to': utc_now() - timedelta(seconds=5)})
        db.session.commit()
    back = _import(auth_client, ca['cert'], ca['key'])
    with app.app_context():
        assert RevokedSerial.query.filter_by(caref=back['refid']).count() == 0 and not _kept(ca['cert'])


def test_what_an_uploaded_crl_not_recorded_yet_revokes_is_kept(app, auth_client):
    """An external CRL served before the register read it (upgrade step 214)."""
    from models.crl import CRLMetadata
    from tests.test_revocation_external_crl_ca import _crl, _upload
    key, name = _key(), f'Kept Offline {uuid.uuid4().hex[:8]}'
    cert = _ca_cert(name, key)
    ca = _import(auth_client, cert)
    _upload(auth_client, ca['id'], _crl(key, cert, [(777001, utc_now() - timedelta(days=1), None, None)]))
    with app.app_context():
        RevokedSerial.query.filter_by(caref=ca['refid']).delete()
        CRLMetadata.query.filter_by(ca_id=ca['id']).update({'entries_recorded': None})
        db.session.commit()
    _delete(auth_client, ca['id'])
    with app.app_context():
        assert set(_kept(cert)) == {'777001'}


@pytest.mark.parametrize('by', ['crl', 'task'])
def test_a_revocation_kept_while_the_ca_came_back_is_taken_next(app, auth_client, ca, by):
    """A deletion and an import that did not see each other: the CRL signed next, or the scheduler, takes it."""
    with app.app_context():
        db.session.add(KeptRevocation(issuer_key=crl_issuer_key(ca['cert']), serial_number='4242',
                                      revoked_at=utc_now(), revoke_reason='superseded',
                                      valid_to=utc_now() + timedelta(days=9)))
        db.session.commit()
        if by == 'task':
            from services.crl_scheduler_task import CRLSchedulerTask
            assert CRLSchedulerTask._record_external_crls() == []
            assert RevokedSerial.query.filter_by(caref=ca['refid']).one().serial_number == '4242'
        else:
            assert 4242 in _signed(ca['id'])[1]
        assert not _kept(ca['cert'])


def test_a_graver_reason_kept_replaces_the_one_of_the_register(app, auth_client, ca):
    from services.crl.kept import take_back
    with app.app_context():
        for serial, here, kept in ((51, 'certificateHold', 'superseded'), (52, 'keyCompromise', 'superseded')):
            db.session.add(RevokedSerial(caref=ca['refid'], serial_number=str(serial), revoked_at=utc_now(),
                                         revoke_reason=here, valid_to=utc_now() + timedelta(days=9)))
            db.session.add(KeptRevocation(issuer_key=crl_issuer_key(ca['cert']), serial_number=str(serial),
                                          revoked_at=utc_now(), revoke_reason=kept,
                                          valid_to=utc_now() + timedelta(days=9)))
        db.session.commit()
        take_back(db.session.get(CA, ca['id']))
        db.session.commit()
        db.session.expire_all()
        assert {r.serial_number: r.revoke_reason for r in RevokedSerial.query.filter_by(caref=ca['refid'])} == {
            '51': 'superseded', '52': 'keyCompromise'}


def test_the_deletion_says_how_many_it_keeps(app, auth_client, ca):
    _gone_leaf(auth_client, ca, 'superseded')
    _gone_leaf(auth_client, ca, 'certificateHold')
    assert get_json(auth_client.get(f"{BASE}/{ca['id']}/delete-tree"))['data']['kept_revocations'] == 1
    r = auth_client.get(f"{BASE}/kept-revocations?ids={ca['id']},999999999,{10 ** 30},-1")
    assert r.status_code == 200 and get_json(r)['data'] == {'kept_revocations': 1}
    for wrong in ('', '?ids=', '?ids=a', '?ids=' + ','.join(map(str, range(1, 102)))):
        assert auth_client.get(f'{BASE}/kept-revocations{wrong}').status_code == 400


def test_the_count_needs_the_right_to_delete(viewer_client, ca):
    assert viewer_client.get(f"{BASE}/kept-revocations?ids={ca['id']}").status_code == 403


def test_keeping_many_revocations_compiles_one_short_statement(app, ca):
    """Values compiled into the statement, batch after batch, held SQLite's write lock for ten seconds."""
    from sqlalchemy import event
    seen = []

    def listen(_conn, _cursor, statement, _parameters, _context, many):
        if statement.startswith(f'INSERT INTO {KeptRevocation.__tablename__}'):
            seen.append((statement, many))
    with app.app_context():
        now, end = utc_now(), utc_now() + timedelta(days=30)
        db.session.add_all([RevokedSerial(caref=ca['refid'], serial_number=str(n), revoked_at=now, valid_to=end,
                                          revoke_reason='superseded') for n in range(7000, 7000 + 2 * kept.BATCH)])
        db.session.commit()
        event.listen(db.engine, 'before_cursor_execute', listen)
        try:
            assert kept.keep_revocations(db.session.get(CA, ca['id'])) == 2 * kept.BATCH
        finally:
            event.remove(db.engine, 'before_cursor_execute', listen)
        assert KeptRevocation.query.count() == 2 * kept.BATCH
        db.session.rollback()
    assert len({statement for statement, _many in seen}) == 1 and all(many for _statement, many in seen), seen[0][0][:300]

"""PostgreSQL: real concurrent transactions on what a CA revoked. Whatever the order, no request fails,
the CRL served last lists every revocation, each serial has one record, and nothing deadlocks."""
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509

from models import CA, RevokedSerial, db
from models.ca_previous_certificate import CAPreviousCertificate
from models.crl import CRLMetadata
from models.kept_revocation import KeptRevocation
from services.crl import CRLService
from tests.test_revocation_external_crl_ca import BASE, _ca_cert, _crl, _import, _key, _key_pem, _pem, _upload
from tests.test_revocation_record_rule import _on_postgresql

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
ROUNDS = pytest.mark.parametrize('turn', range(6))


@pytest.fixture(autouse=True)
def postgresql(app):
    if not _on_postgresql(app):
        pytest.skip('SQLite serializes writers')
    yield
    with app.app_context():
        KeptRevocation.query.delete()
        db.session.commit()


def _together(app, turn, *steps):
    """Each step on a session of its own, released at once; the first to start moves with *turn*."""
    import time
    gate, outcome = threading.Barrier(len(steps)), {}

    def run(position, step):
        with app.app_context():
            try:
                gate.wait(30)
                time.sleep(0.004 * ((position + turn) % len(steps)) * (turn // len(steps)))
                outcome[step.__name__] = step()
                db.session.commit()
            except Exception as e:  # noqa: BLE001  told by the assertions
                db.session.rollback()
                outcome[step.__name__] = e
            finally:
                db.session.remove()
    threads = [threading.Thread(target=run, args=(i, step)) for i, step in enumerate(steps)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads), outcome
    assert not any('deadlock' in str(e).lower() for e in outcome.values()), outcome
    return outcome


def _served(ca_id):
    row = CRLMetadata.query.filter_by(ca_id=ca_id, is_delta=False).order_by(CRLMetadata.crl_number.desc()).first()
    return {e.serial_number for e in x509.load_der_x509_crl(row.crl_der)}


def _one_record_each(refid):
    serials = [r.serial_number for r in RevokedSerial.query.filter_by(caref=refid)]
    assert len(serials) == len(set(serials)), serials
    return {int(serial) for serial in serials}


@ROUNDS
def test_a_ca_and_its_replaced_certificates_revoked_while_it_is_replaced_again(app, auth_client, turn):
    from services.ca.previous_certs import fingerprint_of
    from services.ca_service import CAService
    from services.import_service import ImportConflict, extract_cert_info, update_ca_from_import
    tag, root_key, key = uuid.uuid4().hex[:8], _key(), _key()
    root_cert = _ca_cert(f'Race Root {tag}', root_key)
    root = _import(auth_client, root_cert, root_key)
    certs = [_ca_cert(f'Race Sub {tag}', key, root_cert, root_key, days_ago=age) for age in (40, 30, 20, 10)]
    for cert in certs[:3]:
        sub = _import(auth_client, cert, key)
    replaced = [fingerprint_of(cert) for cert in certs[:2]]

    def revoke_the_ca():
        CAService.revoke_ca(sub['id'], reason='superseded', username='t', certificates=replaced)

    def replace():
        return update_ca_from_import(db.session.get(CA, sub['id']), certs[3], _pem(certs[3]).encode(),
                                     extract_cert_info(certs[3]), username='t')

    def sign():
        return CRLService.generate_crl(root['id']).crl_number

    outcome = _together(app, turn, revoke_the_ca, replace, sign)

    assert outcome['revoke_the_ca'] is None and isinstance(outcome['sign'], int), outcome
    assert not isinstance(outcome['replace'], Exception) or isinstance(outcome['replace'], ImportConflict), outcome
    with app.app_context():
        CRLService.generate_crl(root['id'])
        listed, row = _served(root['id']), db.session.get(CA, sub['id'])
        assert {certs[0].serial_number, certs[1].serial_number} <= listed
        assert _one_record_each(root['refid']) == listed
        current = int(row.serial_number)
        assert row.revoked is (current in listed)  # the certificate revoked is the one that was held
        assert len(listed & {certs[2].serial_number, certs[3].serial_number}) == 1
        assert all(p.revoked is (int(p.serial_number) in listed) for p in CAPreviousCertificate.query.filter_by(ca_id=row.id))


@ROUNDS
def test_a_crl_uploaded_while_the_key_comes_back_and_signs(app, auth_client, turn):
    """Accepted, its entries are on the CRL UCM signs next; refused, UCM signs already."""
    import base64
    from services.crl.external import ExternalCRLConflict
    from services.import_service import lock_ca_row
    key, cert_serials = _key(), [x509.random_serial_number() for _ in range(300)]
    cert = _ca_cert(f'Race Offline {uuid.uuid4().hex[:8]}', key)
    ca = _import(auth_client, cert)
    made = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=1)
    first = _crl(key, cert, number=3, entries=[(s, made, None, None) for s in cert_serials[:100]],
                 this_update=made)
    assert _upload(auth_client, ca['id'], first).status_code in (200, 201)
    second = _crl(key, cert, number=4, entries=[(s, made, None, None) for s in cert_serials])

    def upload():
        return CRLService.install_external_crl(ca['id'], second, username='t').crl_number

    def sign():
        row = lock_ca_row(ca['id'])
        row.prv = base64.b64encode(_key_pem(key).encode()).decode()
        db.session.commit()
        return CRLService.generate_crl(ca['id']).crl_number

    outcome = _together(app, turn, upload, sign)

    assert isinstance(outcome['sign'], int), outcome
    accepted = not isinstance(outcome['upload'], Exception)
    assert accepted or isinstance(outcome['upload'], ExternalCRLConflict), outcome
    known = set(cert_serials if accepted else cert_serials[:100])
    with app.app_context():
        served = CRLMetadata.query.filter_by(ca_id=ca['id'], is_delta=False).order_by(CRLMetadata.crl_number.desc()).first()
        assert len({r.crl_number for r in CRLMetadata.query.filter_by(ca_id=ca['id'])}) == \
            CRLMetadata.query.filter_by(ca_id=ca['id']).count()
        assert _served(ca['id']) >= known, (served.crl_number, outcome)
        CRLService.generate_crl(ca['id'])
        assert _served(ca['id']) == known == _one_record_each(ca['refid'])


@ROUNDS
def test_a_ca_deleted_while_it_is_imported_again(app, auth_client, turn):
    """Neither transaction sees the other: its revocations are in one register or kept, and listed next."""
    from services.ca_service import CAService
    from services.crl.kept import take_back_all
    key = _key()
    cert = _ca_cert(f'Race Back {uuid.uuid4().hex[:8]}', key)
    ca = _import(auth_client, cert, key)
    with app.app_context():
        db.session.add(RevokedSerial(caref=ca['refid'], serial_number='616161', revoked_at=datetime(2026, 1, 1),
                                     revoke_reason='superseded', valid_to=datetime(2050, 1, 1)))
        db.session.commit()
        columns = {c.key: getattr(db.session.get(CA, ca['id']), c.key) for c in CA.__table__.columns if c.key != 'id'}
    back = {**columns, 'refid': str(uuid.uuid4()), 'url_slug': None}

    def delete():
        return CAService.delete_ca(ca['id'])

    def come_back():
        db.session.add(CA(**back))
        db.session.commit()
        return True

    outcome = _together(app, turn, delete, come_back)

    assert outcome['come_back'] is True, outcome
    with app.app_context():
        if outcome['delete'] is not True:  # the twin that came first publishes for the key: refused, as before
            assert isinstance(outcome['delete'], ValueError) and 'same subject and key' in str(outcome['delete'])
            assert RevokedSerial.query.filter_by(caref=ca['refid']).count() == 1
            return
        take_back_all()
        db.session.commit()
        assert RevokedSerial.query.filter_by(caref=back['refid']).one().serial_number == '616161'
        CRLService.generate_crl(CA.query.filter_by(refid=back['refid']).one().id)
        assert _served(CA.query.filter_by(refid=back['refid']).one().id) == {616161}

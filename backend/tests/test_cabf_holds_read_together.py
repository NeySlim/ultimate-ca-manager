"""Which CAs in CA/Browser Forum mode hold a suspension is asked of the database once for all of them, and only
the CAs holding one have the entries of their CRL read (#483)."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event

from models import CA, Certificate, db
from models.revoked_serial import RevokedSerial
from services.cabf.revocation import cas_refusing_their_crl
from tests.own_thread import on_this_thread
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

HOLD = {'revoked': True, 'revoke_reason': 'certificateHold'}


@pytest.fixture
def cas(app, create_ca):
    """Six CAs of six keys in the mode."""
    ids = [create_ca(cn=f'Hold {i} {uuid.uuid4().hex[:8]}')['id'] for i in range(6)]
    with app.app_context():
        CA.query.filter(CA.id.in_(ids)).update({'cabf_mode': True})
        db.session.commit()
        yield [db.session.get(CA, i) for i in ids]
        db.session.rollback()
        RevokedSerial.query.filter(RevokedSerial.caref.in_(
            db.select(CA.refid).where(CA.id.in_(ids)))).delete(synchronize_session=False)
        db.session.commit()


def _add(model, caref, **columns):
    now = utc_now()
    columns = {'valid_to': now + timedelta(days=90), 'revoked_at': now, **columns}
    if model is not CA:
        columns['serial_number'] = uuid.uuid4().hex
    if model is not RevokedSerial:
        columns = {'refid': str(uuid.uuid4()), 'descr': 'held', **columns}
    row = model(caref=caref, **columns)
    db.session.add(row)
    db.session.commit()
    return row


def _twin(ca, crt=None):
    """Another record under the subject of *ca*, of the same key unless *crt* says otherwise."""
    return _add(CA, None, subject=ca.subject, crt=crt or ca.crt, revoked_at=None)


def _statements(call):
    seen = []

    @on_this_thread
    def listener(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)
    event.listen(db.engine, 'before_cursor_execute', listener)
    try:
        call()
    finally:
        event.remove(db.engine, 'before_cursor_execute', listener)
    return len(seen)


def test_more_cas_without_a_suspension_cost_no_more_statements(cas):
    assert cas_refusing_their_crl(cas) == []
    for some in (cas, cas[:1]):  # certificates, records, CAs: no key is read
        assert _statements(lambda: cas_refusing_their_crl(some)) == 3


def test_a_suspension_costs_the_reading_of_its_own_ca_only(cas):
    _add(Certificate, cas[2].refid, **HOLD)
    assert cas_refusing_their_crl(cas) == [cas[2].id]
    assert _statements(lambda: cas_refusing_their_crl(cas)) == _statements(lambda: cas_refusing_their_crl(cas[2:3]))


def test_every_way_a_crl_lists_a_suspension_is_seen(cas):
    _add(Certificate, cas[0].refid, **HOLD)
    _add(RevokedSerial, cas[1].refid, revoke_reason='certificateHold')
    _add(CA, cas[2].refid, crt=cas[5].crt, **HOLD)
    _add(Certificate, _twin(cas[3]).refid, **HOLD)
    _add(Certificate, cas[4].refid, revoked=True, revoke_reason='removeFromCRL')  # not lifted yet
    _add(Certificate, _twin(cas[5], crt=cas[0].crt).refid, **HOLD)  # the same name, another key
    assert cas_refusing_their_crl(cas) == [ca.id for ca in cas[:5]]
    assert cas_refusing_their_crl(cas[1:3]) == [cas[1].id, cas[2].id]
    assert cas_refusing_their_crl([]) == []


def test_a_namesake_without_a_recorded_subject_is_seen_too(cas):
    cas[0].subject = None
    _add(Certificate, _twin(cas[0]).refid, **HOLD)
    assert cas_refusing_their_crl(cas) == [cas[0].id]


def test_what_is_revoked_for_good_or_expired_refuses_nothing(cas):
    _add(Certificate, cas[0].refid, revoked=True, revoke_reason='keyCompromise')
    _add(Certificate, cas[1].refid, **HOLD, valid_to=utc_now() - timedelta(days=1))
    _add(Certificate, cas[2].refid, revoked=False, revoke_reason='certificateHold')
    assert cas_refusing_their_crl(cas) == []

"""An approved key recovery stands until its deadline (#520): the setting read at the approval, or seven
days from the decision when the approval holds none. Past it the request reads `expired`, in Python as in
SQL, the key does not leave, and nothing makes that approval valid again."""
import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event

import api.v2.key_recovery as key_recovery
from models import AuditLog, Certificate, KeyRecoveryRequest, SystemConfig, db
from models.key_recovery import UNDATED_APPROVAL_HOURS
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')

KEY = 'key_recovery_approval_hours'
SETTINGS = '/api/v2/settings/general'
URL = '/api/v2/key-recovery'
PW = {'password': 'recover-pw-123'}
STATES = ('pending', 'approved', 'recovered', 'expired', 'rejected', 'cancelled')
HOUR = timedelta(hours=1)
TICK = timedelta(microseconds=1)


def _config(app, **values):
    with app.app_context():
        for key, value in values.items():
            SystemConfig.query.filter_by(key=key).delete()
            if value is not None:
                db.session.add(SystemConfig(key=key, value=value))
        db.session.commit()


@pytest.fixture(autouse=True)
def _settings(app):
    _config(app, key_recovery_dual_control='false', **{KEY: None})
    yield
    _config(app, key_recovery_dual_control=None, **{KEY: None})


@pytest.fixture(scope='module')
def cert_id(app, create_cert):
    return create_cert(cn='recovery-expiry.example.test')['id']


@pytest.fixture
def row_of(app, cert_id):
    """``make(status, **columns)``: a stored request; removed after the test."""
    made = []

    def make(status='approved', cert=None, **columns):
        with app.app_context():
            held = db.session.get(Certificate, cert or cert_id)
            row = KeyRecoveryRequest(cert_id=held.id, cert_refid=held.refid, cert_cn='expiry', reason='r',
                                     status=status, requested_by='expiry-test', **columns)
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id
    yield make
    with app.app_context():
        KeyRecoveryRequest.query.filter(KeyRecoveryRequest.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def _post(client, url, body=None):
    return client.post(url, data=json.dumps(body or {}), content_type='application/json')


def _open(client, cert_id):
    r = _post(client, f'/api/v2/certificates/{cert_id}/key-recovery', {'reason': 'lost laptop'})
    assert r.status_code == 201, r.data
    return r.get_json()['data']


def _approved(client, cert_id):
    r = _post(client, f"{URL}/{_open(client, cert_id)['id']}/approve")
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _set(app, rid, **columns):
    with app.app_context():
        KeyRecoveryRequest.query.filter_by(id=rid).update(columns)
        db.session.commit()


def _row(app, rid):
    with app.app_context():
        db.session.expire_all()
        row = db.session.get(KeyRecoveryRequest, rid)
        db.session.expunge(row)
        return row


def _time(text):
    return datetime.fromisoformat(text.rstrip('Z'))


def _denials(app, rid):
    with app.app_context():
        return [(a.success, a.details) for a in AuditLog.query.filter_by(
            action='key_recovery.recover_denied', resource_type='key_recovery', resource_id=str(rid))]


def _is_refused_as_expired(app, rid, r):
    assert r.status_code == 409, r.data
    assert 'approval expired, open a new request' in r.get_json()['message'].lower()
    denials = _denials(app, rid)
    assert len(denials) == 1 and denials[0][0] is False and 'approval_expired' in str(denials[0][1])
    row = _row(app, rid)
    assert (row.status, row.recovered_by, row.recovered_at) == ('approved', None, None)


# -- 1. the setting ------------------------------------------------------------------------------

@pytest.mark.parametrize('sent,stored', [(1, '1'), (720, '720'), ('24', '24'), (48.0, '48')])
def test_the_setting_is_read_back_as_stored(app, auth_client, sent, stored):
    assert auth_client.get(SETTINGS).get_json()['data'][KEY] == 168
    assert auth_client.patch(SETTINGS, json={KEY: sent}).status_code == 200
    with app.app_context():
        assert SystemConfig.query.filter_by(key=KEY).one().value == stored
    assert auth_client.get(SETTINGS).get_json()['data'][KEY] == int(stored)


@pytest.mark.parametrize('sent,needle', [
    (0, 'between 1 and 720'), (721, 'between 1 and 720'), (-1, 'between 1 and 720'), ('', 'a whole number'),
    (None, 'a whole number'), ('never', 'a whole number'), (1.5, 'a whole number'), (True, 'a whole number'), ([24], 'a whole number'),
    (float('inf'), 'a whole number')])
def test_a_duration_out_of_bounds_is_refused_and_not_stored(app, auth_client, sent, needle):
    r = auth_client.patch(SETTINGS, json={KEY: sent})
    assert r.status_code == 400 and KEY in r.get_json()['message'] and needle in r.get_json()['message'], r.data
    with app.app_context():
        assert SystemConfig.query.filter_by(key=KEY).first() is None


@pytest.mark.parametrize('stored', ['', 'soon', '0', '721', '-5', '24.5', None])
def test_an_unreadable_stored_duration_reads_as_the_default(app, auth_client, cert_id, stored):
    _config(app, **{KEY: stored})
    assert auth_client.get(SETTINGS).get_json()['data'][KEY] == 168
    got = _approved(auth_client, cert_id)
    assert _time(got['expires_at']) - _time(got['decided_at']) == 168 * HOUR


# -- 2. set at the approval ----------------------------------------------------------------------

def test_the_deadline_is_set_at_the_approval_from_the_setting(app, auth_client, cert_id):
    _config(app, **{KEY: '24'})
    opened = _open(auth_client, cert_id)
    assert opened['status'] == 'pending' and opened['expires_at'] is None
    got = _post(auth_client, f"{URL}/{opened['id']}/approve").get_json()['data']
    row = _row(app, got['id'])
    assert row.expires_at - row.decided_at == 24 * HOUR
    assert _time(got['expires_at']) == row.expires_at and got['expires_at'].endswith('Z')
    # Another value is for the approvals that follow
    _config(app, **{KEY: '48'})
    assert _row(app, got['id']).expires_at == row.expires_at
    later = _approved(auth_client, cert_id)
    assert _time(later['expires_at']) - _time(later['decided_at']) == 48 * HOUR


def test_a_longer_duration_does_not_revive_an_expired_approval(app, auth_client, cert_id):
    _config(app, **{KEY: '1'})
    rid = _approved(auth_client, cert_id)['id']
    decided = utc_now() - 2 * HOUR
    _set(app, rid, decided_at=decided, expires_at=decided + HOUR)
    assert auth_client.patch(SETTINGS, json={KEY: 720}).status_code == 200
    assert auth_client.get(f'{URL}/{rid}').get_json()['data']['status'] == 'expired'
    _is_refused_as_expired(app, rid, _post(auth_client, f'{URL}/{rid}/recover', PW))


# -- 3 and 4. what is expired, in Python and in SQL ----------------------------------------------

def _cases(now):
    """(status, decided_at, expires_at) -> state."""
    undated = timedelta(hours=UNDATED_APPROVAL_HOURS)
    return [
        ('approved', now - HOUR, now + HOUR, 'approved'),
        ('approved', now - HOUR, now, 'approved'),            # valid up to the deadline, that instant included
        ('approved', now - HOUR, now - TICK, 'expired'),
        ('approved', now - 700 * HOUR, now + HOUR, 'approved'),
        ('approved', None, now + HOUR, 'approved'),
        ('approved', None, now - HOUR, 'expired'),
        ('approved', now - undated, None, 'approved'),
        ('approved', now - undated - TICK, None, 'expired'),
        ('approved', None, None, 'expired'),
        ('recovered', now - 900 * HOUR, now - 800 * HOUR, 'recovered'),
        ('recovered', None, None, 'recovered'),
        ('rejected', now - 900 * HOUR, None, 'rejected'),
        ('cancelled', now - 900 * HOUR, now - 800 * HOUR, 'cancelled'),
        ('pending', None, None, 'pending'),
    ]


@pytest.mark.parametrize('hours', [None, '1', '720'])
def test_python_and_sql_say_the_same(app, row_of, hours):
    """Whatever the setting: an approval without a deadline stands seven days."""
    _config(app, **{KEY: hours})
    now = utc_now()
    want = {row_of(status, decided_at=decided, expires_at=expires, requested_at=now - 1000 * HOUR): state
            for status, decided, expires, state in _cases(now)}
    with app.app_context():
        rows = KeyRecoveryRequest.query.filter(KeyRecoveryRequest.id.in_(want)).all()
        assert {r.id: r.state(now) for r in rows} == want
        assert {r.id: r.to_dict(now)['status'] for r in rows} == want
        assert dict(db.session.query(KeyRecoveryRequest.id, KeyRecoveryRequest.state_column(now)).filter(
            KeyRecoveryRequest.id.in_(want)).all()) == want
        for state in STATES:
            ids = {i for i, in db.session.query(KeyRecoveryRequest.id).filter(
                KeyRecoveryRequest.id.in_(want), KeyRecoveryRequest.in_state(state, now))}
            assert ids == {i for i, s in want.items() if s == state}, state


def test_the_deadline_sent_is_the_one_applied(app, auth_client, row_of):
    now = utc_now().replace(microsecond=0)
    undated = now - 24 * HOUR
    sent = {
        row_of(decided_at=undated): undated + 168 * HOUR,
        row_of(decided_at=now, expires_at=now + HOUR): now + HOUR,
        row_of(): None,
        row_of('recovered', decided_at=undated, recovered_at=now): undated + 168 * HOUR,
        row_of('recovered', decided_at=undated, expires_at=now, recovered_at=now): now,
        row_of('pending'): None,
        row_of('rejected', decided_at=now): None,
        row_of('cancelled', decided_at=now): None,
    }
    for rid, deadline in sent.items():
        got = auth_client.get(f'{URL}/{rid}').get_json()['data']['expires_at']
        assert (got and _time(got)) == deadline, rid
    # Read, never written
    assert _row(app, next(iter(sent))).expires_at is None


# -- 5. the list ---------------------------------------------------------------------------------

@pytest.fixture
def one_of_each(row_of):
    now = utc_now()
    return {row_of(status, decided_at=decided, expires_at=expires): state for status, decided, expires, state in (
        ('cancelled', now, None, 'cancelled'), ('approved', now - 200 * HOUR, None, 'expired'),
        ('rejected', now, None, 'rejected'), ('approved', now, now + HOUR, 'approved'),
        ('recovered', now, now - HOUR, 'recovered'), ('approved', now - 2 * HOUR, now - HOUR, 'expired'),
        ('pending', None, None, 'pending'))}


@pytest.mark.parametrize('status', STATES)
def test_the_filter_reads_the_state(auth_client, one_of_each, status):
    body = auth_client.get(URL, query_string={'status': status}).get_json()
    rows = body['data']['requests']
    assert {r['status'] for r in rows} == {status}
    assert body['meta']['total'] == len(rows)
    assert {r['id'] for r in rows} & set(one_of_each) == {i for i, s in one_of_each.items() if s == status}
    paged = auth_client.get(URL, query_string={'status': status, 'per_page': 1}).get_json()
    assert len(paged['data']['requests']) == 1 and paged['meta']['total'] == body['meta']['total']


def test_the_sort_by_status_places_the_expired_after_the_recovered(auth_client, one_of_each):
    rows = auth_client.get(URL, query_string={'sort_by': 'status', 'sort_order': 'asc'}).get_json()['data']['requests']
    mine = [r['status'] for r in rows if r['id'] in one_of_each]
    assert mine == ['pending', 'approved', 'recovered', 'expired', 'expired', 'rejected', 'cancelled']


def test_the_list_costs_the_same_queries_whatever_its_length(app, auth_client, row_of):
    def queries():
        seen = []

        def count(_conn, _cursor, statement, *_rest):
            seen.append(statement)
        with app.app_context():
            engine = db.engine
        event.listen(engine, 'before_cursor_execute', count)
        try:
            assert auth_client.get(URL).status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', count)
        return len(seen)
    row_of(decided_at=utc_now())
    before = queries()
    for _ in range(5):
        row_of(decided_at=utc_now() - 200 * HOUR)
    assert queries() == before


def test_a_limited_account_lists_the_expired_of_its_cas_only(scoped, row_of):  # noqa: F811
    old = utc_now() - 200 * HOUR
    mine, other = row_of(cert=scoped.cert1, decided_at=old), row_of(cert=scoped.cert2, decided_at=old)
    client = scoped.client(scoped=('read:certificates', 'read:key_recovery', 'write:key_recovery'))
    body = client.get(URL, query_string={'status': 'expired'}).get_json()
    ids = {r['id'] for r in body['data']['requests']}
    assert mine in ids and other not in ids and body['meta']['total'] == len(ids)
    assert _post(client, f'{URL}/{other}/recover', PW).status_code == 404


# -- 6. the download -----------------------------------------------------------------------------

@pytest.mark.parametrize('columns', [
    {'expires_at': -TICK}, {'expires_at': None, 'decided_at': -(168 * HOUR) - TICK},
    {'expires_at': None, 'decided_at': None}], ids=['past', 'undated', 'no-decision-date'])
def test_an_expired_approval_hands_nothing_out_even_to_an_administrator(app, auth_client, cert_id, monkeypatch, columns):
    rid = _approved(auth_client, cert_id)['id']
    now = utc_now()
    _set(app, rid, **{k: v and now + v for k, v in columns.items()})

    def read(*_args, **_kw):
        raise AssertionError('the key was read')
    monkeypatch.setattr(key_recovery, 'load_pem_bytes', read)
    monkeypatch.setattr(key_recovery, '_requested_certificate', read)
    _is_refused_as_expired(app, rid, _post(auth_client, f'{URL}/{rid}/recover', PW))


def test_the_key_leaves_up_to_the_deadline_that_instant_included(app, auth_client, cert_id, monkeypatch):
    rid = _approved(auth_client, cert_id)['id']
    deadline = _row(app, rid).expires_at
    monkeypatch.setattr(key_recovery, 'utc_now', lambda: deadline + TICK)
    assert _post(auth_client, f'{URL}/{rid}/recover', PW).status_code == 409
    monkeypatch.setattr(key_recovery, 'utc_now', lambda: deadline)
    r = _post(auth_client, f'{URL}/{rid}/recover', PW)
    assert r.status_code == 200 and r.data[:1] == b'\x30', r.data
    got = auth_client.get(f'{URL}/{rid}').get_json()['data']
    assert got['status'] == 'recovered' and _time(got['expires_at']) == deadline


def test_an_approval_that_expires_between_the_read_and_the_claim_is_not_taken(app, auth_client, cert_id, monkeypatch):
    rid = _approved(auth_client, cert_id)['id']
    real = key_recovery._requested_certificate

    def meanwhile(req):
        with db.engine.begin() as conn:
            table = KeyRecoveryRequest.__table__
            conn.execute(table.update().where(table.c.id == rid).values(expires_at=utc_now() - TICK))
        return real(req)

    def read(*_args, **_kw):
        raise AssertionError('the key was read')
    monkeypatch.setattr(key_recovery, '_requested_certificate', meanwhile)
    monkeypatch.setattr(key_recovery, 'load_pem_bytes', read)
    _is_refused_as_expired(app, rid, _post(auth_client, f'{URL}/{rid}/recover', PW))


def test_a_failed_build_gives_the_approval_back_with_its_deadline(app, auth_client, cert_id, monkeypatch):
    rid = _approved(auth_client, cert_id)['id']
    deadline = _row(app, rid).expires_at

    def broken(**_kw):
        raise ValueError('no bundle')
    monkeypatch.setattr(key_recovery.pkcs12, 'serialize_key_and_certificates', broken)
    assert _post(auth_client, f'{URL}/{rid}/recover', PW).status_code == 500
    monkeypatch.undo()
    row = _row(app, rid)
    assert (row.status, row.expires_at) == ('approved', deadline)
    monkeypatch.setattr(key_recovery, 'utc_now', lambda: deadline + TICK)
    _is_refused_as_expired(app, rid, _post(auth_client, f'{URL}/{rid}/recover', PW))


def test_a_build_that_ends_past_the_deadline_gives_the_approval_back_expired(app, auth_client, cert_id, monkeypatch):
    rid = _approved(auth_client, cert_id)['id']

    def broken(**_kw):
        _set(app, rid, expires_at=utc_now() - TICK)
        raise ValueError('no bundle')
    monkeypatch.setattr(key_recovery.pkcs12, 'serialize_key_and_certificates', broken)
    assert _post(auth_client, f'{URL}/{rid}/recover', PW).status_code == 500
    row = _row(app, rid)
    assert row.status == 'approved' and row.is_expired() and row.recovered_at is None


# -- 7 and 8. decisions --------------------------------------------------------------------------

@pytest.mark.parametrize('decision', ['approve', 'reject'])
def test_an_expired_approval_is_not_decided_again(app, auth_client, row_of, decision):
    rid = row_of(decided_at=utc_now() - 200 * HOUR)
    r = _post(auth_client, f'{URL}/{rid}/{decision}')
    assert r.status_code == 409 and 'expired' in r.get_json()['message'], r.data
    assert _row(app, rid).status == 'approved' and _row(app, rid).expires_at is None


def test_a_new_request_on_the_certificate_recovers_its_key(app, auth_client, cert_id):
    old = _approved(auth_client, cert_id)['id']
    _set(app, old, expires_at=utc_now() - HOUR)
    new = _approved(auth_client, cert_id)['id']
    assert _post(auth_client, f'{URL}/{new}/recover', PW).status_code == 200
    assert auth_client.get(f'{URL}/{old}').get_json()['data']['status'] == 'expired'


def test_a_pending_request_does_not_expire(auth_client, row_of):
    rid = row_of('pending', requested_at=utc_now() - 9000 * HOUR)
    assert auth_client.get(f'{URL}/{rid}').get_json()['data']['status'] == 'pending'
    assert _post(auth_client, f'{URL}/{rid}/approve').get_json()['data']['status'] == 'approved'

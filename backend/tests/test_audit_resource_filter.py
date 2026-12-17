"""GET /api/v2/audit/logs?resource_id= (#503): the entries of one resource, found by index, on
SQLite and on PostgreSQL (run with UCM_TEST_APP_PG_URL for the latter). The history of a
certificate keeps its entries whatever happens to other certificates, and an id SQLite handed
out again shows nothing of the certificate that held it before."""
import json
import random
import uuid
from datetime import timedelta, timezone

import pytest
from sqlalchemy import text

from models import AuditLog, Certificate, db
from services.audit.query import AuditQueryMixin
from services.audit_service import AuditService

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

LOGS = '/api/v2/audit/logs'


def _entries(auth_client, **params):
    query = '&'.join(f'{k}={v}' for k, v in params.items())
    r = auth_client.get(f'{LOGS}?{query}')
    assert r.status_code == 200, r.data
    body = json.loads(r.data)
    return body['data'], body['meta']['total']


def _log(app, resource_type, resource_id, action='probe'):
    with app.app_context():
        entry = AuditService.log_action(action, resource_type=resource_type, resource_id=resource_id,
                                        username='probe')
        assert entry is not None
        return entry.id


def test_the_filter_keeps_the_entries_of_one_resource_only(app, auth_client):
    base = 900000 + uuid.uuid4().int % 90000
    mine = [_log(app, 'certificate', base), _log(app, 'certificate', str(base))]
    for other in ((f'{base}1'), f'{base},{base + 1}', f'1{base}'):
        _log(app, 'certificate', other)
    _log(app, 'ca', base)
    rows, total = _entries(auth_client, resource_type='certificate', resource_id=base)
    assert sorted(r['id'] for r in rows) == sorted(mine) and total == 2
    rows, total = _entries(auth_client, resource_id=base)
    assert total == 3 and {r['resource_type'] for r in rows} == {'certificate', 'ca'}


def test_the_export_takes_the_same_filter(app, auth_client):
    base = 800000 + uuid.uuid4().int % 90000
    mine = _log(app, 'certificate', base)
    _log(app, 'certificate', base + 1)
    r = auth_client.get(f'/api/v2/audit/export?format=json&resource_type=certificate&resource_id={base}')
    assert r.status_code == 200, r.data
    assert [e['id'] for e in json.loads(r.data)] == [mine]


def test_the_history_of_a_certificate_outlives_150_operations_on_others(app, auth_client, create_cert):
    cert = create_cert()
    base = 700000 + uuid.uuid4().int % 90000
    for i in range(150):
        _log(app, 'certificate', base + i, action='cert_exported')
    # The newest 100 entries of every certificate no longer hold it
    rows, _ = _entries(auth_client, resource_type='certificate', per_page=100)
    assert not [r for r in rows if r['resource_id'] == str(cert['id'])]
    rows, total = _entries(auth_client, resource_type='certificate', resource_id=cert['id'], per_page=100)
    assert total >= 1 and all(r['resource_id'] == str(cert['id']) for r in rows)
    assert 'certificate_created' in [r['action'] for r in rows]


def _hand_the_last_id_out_again(cert_id):
    """What a certificates table without AUTOINCREMENT did (before step 197): the next certificate
    takes the id of the last one deleted. The suite's own tables never do it by themselves."""
    assert (db.session.query(db.func.max(Certificate.id)).scalar() or 0) < cert_id
    if db.engine.dialect.name == 'sqlite':
        db.session.execute(text("UPDATE sqlite_sequence SET seq = :n WHERE name = 'certificates'"),
                           {'n': cert_id - 1})
    else:
        db.session.execute(text("SELECT setval(pg_get_serial_sequence('certificates', 'id'), :n)"),
                           {'n': cert_id - 1})
    db.session.commit()


def test_a_reused_id_shows_nothing_of_the_certificate_that_held_it(app, auth_client, create_cert):
    old = create_cert()
    r = auth_client.post(f"/api/v2/certificates/{old['id']}/revoke", content_type='application/json',
                         data=json.dumps({'reason': 'superseded'}))
    assert r.status_code == 200, r.data
    r = auth_client.delete(f"/api/v2/certificates/{old['id']}")
    assert r.status_code in (200, 204), r.data
    with app.app_context():
        _hand_the_last_id_out_again(old['id'])
    new = create_cert()
    assert new['id'] == old['id']
    r = auth_client.get(f"/api/v2/certificates/{new['id']}")
    created_at = json.loads(r.data)['data']['created_at']
    assert created_at

    everything, _ = _entries(auth_client, resource_type='certificate', resource_id=new['id'])
    # Without a cut, the old certificate's revocation and deletion read as the newcomer's
    assert {'cert_revoked', 'cert_deleted'} <= {e['action'] for e in everything}
    rows, _ = _entries(auth_client, resource_type='certificate', resource_id=new['id'],
                       date_from=created_at.replace('+', '%2B'))
    actions = [e['action'] for e in rows]
    assert actions and not [a for a in actions if 'revok' in a or 'delet' in a]
    assert 'certificate_created' in actions
    assert len(rows) < len(everything)


@pytest.mark.parametrize('zone, bound', [('Asia/Tokyo', 'date_from'), ('America/New_York', 'date_to')])
def test_an_aware_bound_is_read_in_utc_whatever_the_session_zone(app, zone, bound):
    """PostgreSQL reads a naive column against an aware bound in the session zone: the bound is
    made naive UTC first, so a session outside UTC selects the same rows."""
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('SQLite ignores the zone of a bound')
        rid = f'tz-{uuid.uuid4().hex}'
        entry_id = _log(app, 'certificate', rid)
        stamp = db.session.get(AuditLog, entry_id).timestamp
        shift = timedelta(minutes=30) if bound == 'date_to' else -timedelta(minutes=30)
        limit = (stamp + shift).replace(tzinfo=timezone.utc)
        try:
            db.session.execute(text(f"SET LOCAL TIME ZONE '{zone}'"))
            rows = AuditQueryMixin._filtered_query(resource_id=rid, **{bound: limit}).all()
            assert [r.id for r in rows] == [entry_id]
        finally:
            db.session.rollback()


def test_a_resource_id_of_1024_wide_characters_is_written(app, auth_client):
    """The index holds a resource_id of at most 1024 bytes: 1024 characters of four bytes each,
    random so they do not compress, exceed a PostgreSQL index row and stay out of it."""
    rng = random.Random(503)
    wide = ''.join(chr(rng.randrange(0x20000, 0x2A6DF)) for _ in range(1024))
    entry_id = _log(app, 'certificate', wide)
    with app.app_context():
        assert db.session.get(AuditLog, entry_id).resource_id == wide
    short = f'{uuid.uuid4().hex}\u00e9'
    mine = _log(app, 'certificate', short)
    with app.app_context():
        rows = AuditQueryMixin._filtered_query(resource_type='certificate', resource_id=short).all()
        assert [r.id for r in rows] == [mine]


def _plan(query):
    statement = query.with_entities(AuditLog.id).statement
    sql = str(statement.compile(dialect=db.engine.dialect, compile_kwargs={'literal_binds': True}))
    with db.engine.connect() as conn:
        if db.engine.dialect.name == 'sqlite':
            return ' '.join(str(row[-1]) for row in conn.exec_driver_sql(f'EXPLAIN QUERY PLAN {sql}'))
        conn.exec_driver_sql('SET enable_seqscan = off')
        try:
            return ' '.join(row[0] for row in conn.exec_driver_sql(f'EXPLAIN {sql}'))
        finally:
            conn.exec_driver_sql('RESET enable_seqscan')


def test_the_filter_reads_the_resource_index(app):
    with app.app_context():
        query = AuditQueryMixin._filtered_query(resource_type='certificate', resource_id='42')
        assert 'ix_audit_logs_resource' in _plan(query)


def _mark(app, entry_id):
    with app.app_context():
        db.session.execute(text("UPDATE audit_logs SET foreign_resource = :t WHERE id = :i"),
                           {'t': True, 'i': entry_id})
        db.session.commit()


def test_an_entry_naming_no_object_here_is_left_out_of_a_resource_unless_asked(app, auth_client):
    """An entry a restore marks (foreign_resource) names an id of another installation: the history
    of the object holding that id here leaves it out; include_foreign=true brings it back."""
    base = 600000 + uuid.uuid4().int % 90000
    own = _log(app, 'certificate', base)
    foreign = _log(app, 'certificate', base)
    _mark(app, foreign)
    rows, total = _entries(auth_client, resource_type='certificate', resource_id=base)
    assert [r['id'] for r in rows] == [own] and total == 1
    assert rows[0]['foreign_resource'] is False
    rows, total = _entries(auth_client, resource_type='certificate', resource_id=base, include_foreign='true')
    assert sorted(r['id'] for r in rows) == sorted([own, foreign]) and total == 2
    assert {r['id']: r['foreign_resource'] for r in rows}[foreign] is True
    # The journal itself still lists it, marked
    rows, _ = _entries(auth_client, search='probe', resource_type='certificate', per_page=100)
    assert {r['id']: r['foreign_resource'] for r in rows}.get(foreign) is True
    r = auth_client.get(f'/api/v2/audit/export?format=json&resource_type=certificate&resource_id={base}')
    assert [e['id'] for e in json.loads(r.data)] == [own]
    r = auth_client.get(f'/api/v2/audit/export?format=json&resource_type=certificate&resource_id={base}'
                        '&include_foreign=true')
    assert sorted(e['id'] for e in json.loads(r.data)) == sorted([own, foreign])

"""WebSocket and the CA scope (#464).

A socket whose account reads certificates on some CAs only joins one room per CA instead of
the scope room, so it hears the events of its CAs and no other. A resource room about a
certificate or a CA is joined only when both privileged permissions cover that CA. A CA taken
out of the scope ends the socket at its revalidation, as a permission withdrawn does.
"""
import pytest

from models import CA, Certificate, db
from models.ca_scope import CustomRoleCAScope
from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.test_websocket_realtime import _named, _rooms, _session_client, _socket
from websocket import emitters, events


@pytest.fixture
def clock(monkeypatch):
    now = [50_000.0]
    monkeypatch.setattr(events, '_monotonic', lambda: now[0])
    return now


@pytest.fixture
def two_cas(app, world):  # noqa: F811
    """CA1 and CA2, a certificate in each, and an account reading CA1 only."""
    ca1, ca2 = world.ca(), world.ca()
    with app.app_context():
        refs = {c: db.session.get(CA, c).refid for c in (ca1, ca2)}
        certs = [Certificate(refid=f'ws-scope-{c}', descr='ws', caref=refs[c], crt='-') for c in (ca1, ca2)]
        db.session.add_all(certs)
        db.session.commit()
        cert_ids = [c.id for c in certs]
    role = world.role(scoped=['read:certificates', 'read:cas'], ca_ids=[ca1])
    user = world.user(custom_role=role)
    yield {'ca1': ca1, 'ca2': ca2, 'refs': refs, 'certs': cert_ids, 'role': role, 'user': user}
    with app.app_context():
        Certificate.query.filter(Certificate.id.in_(cert_ids)).delete(synchronize_session=False)
        db.session.commit()


def _issued(ca):
    emitters.on_certificate_issued(7, 'host.test', ca, 'Issuer', '2030-01-01T00:00:00Z')


def test_a_limited_socket_hears_its_ca_and_not_the_other(app, world, two_cas):  # noqa: F811
    reader = world.user(role='viewer')
    with _socket(app, _session_client(app, two_cas['user'])) as limited, \
            _socket(app, _session_client(app, reader)) as everywhere:
        assert limited.is_connected()
        rooms = _rooms(limited)
        assert f"scope:certificates:ca:{two_cas['ca1']}" in rooms and f"scope:cas:ca:{two_cas['ca1']}" in rooms
        assert 'scope:certificates' not in rooms and f"scope:certificates:ca:{two_cas['ca2']}" not in rooms
        limited.get_received()
        everywhere.get_received()
        with app.app_context():
            _issued(two_cas['refs'][two_cas['ca1']])   # the event bus names the CA by refid
            _issued(two_cas['ca2'])                     # a route by id
        assert [e['type'] for e in _named(limited.get_received(), 'event')] == ['certificate.issued']
        # A holder of read:certificates on every CA hears both, once each
        assert len(_named(everywhere.get_received(), 'event')) == 2


def test_a_resource_room_of_another_ca_is_refused(app, two_cas):
    cert1, cert2 = two_cas['certs']
    with _socket(app, _session_client(app, two_cas['user'])) as ws:
        ws.get_received()
        ws.emit('subscribe', {'rooms': [f'cert:{cert2}', f"ca:{two_cas['ca2']}", f'cert:{cert1}',
                                        f"ca:{two_cas['ca1']}", 'user:1', 'cert:abc']})
        (answer,) = _named(ws.get_received(), 'subscribed')
        assert answer['rooms'] == [f'cert:{cert1}', f"ca:{two_cas['ca1']}"]


def test_a_ca_taken_out_of_the_scope_ends_the_socket(app, two_cas, clock):
    with _socket(app, _session_client(app, two_cas['user'])) as ws:
        assert ws.is_connected()
        with app.app_context():
            CustomRoleCAScope.query.filter_by(role_id=two_cas['role']).update({'ca_id': two_cas['ca2']})
            db.session.commit()
        clock[0] += events.DEFAULT_REVALIDATE_SECONDS
        assert events.revalidate_due_sockets(app) == 1
        assert not ws.is_connected()


def test_a_ca_added_joins_its_room_and_a_global_grant_leaves_the_ca_rooms(app, two_cas, clock):
    from models.rbac import CustomRole
    with _socket(app, _session_client(app, two_cas['user'])) as ws:
        with app.app_context():
            db.session.add(CustomRoleCAScope(role_id=two_cas['role'], ca_id=two_cas['ca2']))
            db.session.commit()
        clock[0] += events.DEFAULT_REVALIDATE_SECONDS
        assert events.revalidate_due_sockets(app) == 0
        assert f"scope:certificates:ca:{two_cas['ca2']}" in _rooms(ws)
        with app.app_context():
            db.session.get(CustomRole, two_cas['role']).permissions = ['read:certificates']
            db.session.commit()
        clock[0] += events.DEFAULT_REVALIDATE_SECONDS
        assert events.revalidate_due_sockets(app) == 0 and ws.is_connected()
        rooms = _rooms(ws)
        assert 'scope:certificates' in rooms
        assert not {r for r in rooms if r.startswith('scope:certificates:ca:')}


@pytest.mark.usefixtures('drop_new_cas_and_certificates')
def test_a_bulk_revocation_reads_its_ca_once_for_the_rooms(app, auth_client, create_ca, monkeypatch):
    """One event per certificate, one CA query for the whole operation (_ca_number's cache)."""
    import threading

    from sqlalchemy import event

    from tests.ca_scope_scene import issue
    ca_id = create_ca(cn='ws-bulk-budget')['id']
    ids = [issue(auth_client, ca_id, f'ws-bulk-{i}.example.test') for i in range(4)]
    inside, statements, calls, mine = [False], [], [], threading.get_ident()
    real = emitters._ca_number

    def counted(value):
        calls.append(value)
        inside[0] = True
        try:
            return real(value)
        finally:
            inside[0] = False

    def hook(conn, cursor, statement, *rest):
        # Reads only: the lookup's savepoint adds SAVEPOINT and RELEASE, not a read
        if inside[0] and threading.get_ident() == mine and statement.lstrip().upper().startswith('SELECT'):
            statements.append(statement)

    monkeypatch.setattr(emitters, '_ca_number', counted)
    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', hook)
        try:
            r = auth_client.post('/api/v2/certificates/bulk/revoke', json={'ids': ids, 'reason': 'superseded'})
        finally:
            event.remove(db.engine, 'before_cursor_execute', hook)
    assert r.status_code == 200 and sorted(r.get_json()['data']['success']) == sorted(ids), r.data
    assert len([c for c in calls if isinstance(c, str)]) >= len(ids)
    assert len(statements) <= 1, statements


def test_the_ca_room_hears_no_certificate_of_another_ca(app, world, two_cas):  # noqa: F811
    """A partner on AC2 is named in the scope room only; a partner on AC1 stays named in AC1's room."""
    cert1, cert2 = two_cas['certs']
    reader = world.user(role='viewer')
    with _socket(app, _session_client(app, two_cas['user'])) as limited, \
            _socket(app, _session_client(app, reader)) as everywhere:
        limited.get_received()
        everywhere.get_received()
        with app.app_context():
            for previous in (cert2, cert1):
                emitters.on_certificate_binding_left_behind(7, previous, {'type': 'https'},
                                                            ca=two_cas['refs'][two_cas['ca1']])
        heard = [e['data']['previous_id'] for e in _named(limited.get_received(), 'event')]
        assert heard == [None, cert1]
        assert [e['data']['previous_id'] for e in _named(everywhere.get_received(), 'event')] == [cert2, cert1]


def test_an_unreadable_partner_query_leaves_the_session_usable(app, monkeypatch, two_cas):
    """A failed lookup names no partner and, on PostgreSQL, does not leave the transaction aborted."""
    import sqlalchemy as sa
    missing = sa.table('ws_scope_no_such_table', sa.column('id'))
    cert1, cert2 = two_cas['certs']
    with app.app_context():
        monkeypatch.setattr(db, 'select', lambda *a: sa.select(missing.c.id))
        data = emitters._for_ca_room({'previous_id': cert1}, two_cas['ca1'])
        monkeypatch.undo()
        assert data == {'previous_id': None}
        assert db.session.execute(sa.text('SELECT 1')).scalar() == 1
        assert db.session.get(Certificate, cert2) is not None


def test_an_unreadable_ca_lookup_leaves_the_outer_transaction_committable(app, two_cas):
    """_ca_number's read fails inside its savepoint: the caller's flushed INSERT still commits."""
    import threading

    from sqlalchemy import event
    mine, inside = threading.get_ident(), [False]

    def broken(conn, cursor, statement, parameters, context, executemany):
        if inside[0] and threading.get_ident() == mine and statement.lstrip().upper().startswith('SELECT'):
            return 'SELECT * FROM zz_no_such_table', ()
        return statement, parameters

    with app.app_context():
        pending = Certificate(refid='ws-scope-savepoint', descr='ws', caref=two_cas['refs'][two_cas['ca1']], crt='-')
        db.session.add(pending)
        db.session.flush()
        event.listen(db.engine, 'before_cursor_execute', broken, retval=True)
        inside[0] = True
        try:
            assert emitters._ca_number(two_cas['refs'][two_cas['ca2']]) is None
        finally:
            inside[0] = False
            event.remove(db.engine, 'before_cursor_execute', broken)
        db.session.commit()
        saved = pending.id
    with app.app_context():
        try:
            assert db.session.get(Certificate, saved) is not None
        finally:
            Certificate.query.filter_by(id=saved).delete()
            db.session.commit()

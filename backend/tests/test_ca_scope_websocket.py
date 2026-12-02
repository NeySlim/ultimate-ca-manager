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

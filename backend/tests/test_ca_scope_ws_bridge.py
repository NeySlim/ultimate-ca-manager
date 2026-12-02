"""The event bus bridge to the WebSocket rooms of a CA (#464).

The bus names the CA of every certificate event; the bridge passes it on, so a socket limited to
CA1 hears CA1's revocations, renewals and deletions and none of CA2's, and CA events reach the
room of their own CA. An event without a CA reaches the global holders only.
"""
from services.events.subscribers import ws_subscriber
from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.test_ca_scope_websocket import two_cas  # noqa: F401 (fixture)
from tests.test_websocket_realtime import _named, _session_client, _socket

CERTIFICATE_EVENTS = ('certificate.revoked', 'certificate.unheld', 'certificate.renewed', 'certificate.deleted',
                      'certificate.binding_left_behind')


def _types(ws):
    return [e['type'] for e in _named(ws.get_received(), 'event')]


def test_certificate_events_reach_the_room_of_their_ca(app, two_cas):  # noqa: F811
    refs = two_cas['refs']
    with _socket(app, _session_client(app, two_cas['user'])) as ws:
        ws.get_received()
        with app.app_context():
            for event in CERTIFICATE_EVENTS:
                for ca in (two_cas['ca1'], two_cas['ca2']):
                    ws_subscriber(event, {'certificate': {'id': 7, 'subject': 'CN=x', 'caref': refs[ca]}},
                                  refs[ca], {'actor': 't'})
            ws_subscriber('certificate.revoked', {'certificate': {'id': 8, 'subject': 'CN=y'}}, None, {})
        heard = _types(ws)
    assert sorted(heard) == sorted(_wire(e) for e in CERTIFICATE_EVENTS)


def test_ca_events_reach_the_room_of_their_own_ca(app, two_cas):  # noqa: F811
    with _socket(app, _session_client(app, two_cas['user'])) as ws:
        ws.get_received()
        with app.app_context():
            for ca in (two_cas['ca1'], two_cas['ca2']):
                ws_subscriber('ca.updated', {'ca': {'id': ca, 'descr': 'x'}}, None, {'changes': {}})
                ws_subscriber('ca.deleted', {'ca': {'id': ca, 'descr': 'x'}}, None, {'actor': 't'})
            from websocket import emitters
            emitters.on_crl_regenerated(two_cas['ca2'], 'x', '', 0)
            emitters.on_crl_regenerated(two_cas['ca1'], 'x', '', 0)
        heard = _types(ws)
    assert sorted(heard) == sorted(['ca.updated', 'ca.deleted', 'crl.regenerated'])


def _wire(event):
    from websocket.event_types import EventType
    by_bus = {'certificate.revoked': EventType.CERTIFICATE_REVOKED, 'certificate.unheld': EventType.CERTIFICATE_UNHELD,
              'certificate.renewed': EventType.CERTIFICATE_RENEWED, 'certificate.deleted': EventType.CERTIFICATE_DELETED,
              'certificate.binding_left_behind': EventType.CERTIFICATE_BINDING_LEFT_BEHIND}
    return getattr(by_bus[event], 'value', by_bus[event])

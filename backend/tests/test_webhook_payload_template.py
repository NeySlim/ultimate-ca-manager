"""The payload template of a webhook (#526). The bodies are read on the wire, by an HTTP server that
receives what UCM posts: what is parsed, compared and signed is what a receiver gets."""
import hashlib
import hmac
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from models import AuditLog, WebhookDelivery, db
from services import webhook_service as ws
from services.webhook_service import WebhookEndpoint, WebhookService
from utils.datetime_utils import utc_now

WH = '/api/v2/webhooks'
TICKET = '{"title": "UCM: {{event}}", "desp": "{{summary}}", "tags": ["UCM"]}'
HOSTILE = 'a "quoted" \\ back\\\\slash\nline\r\ttab {{event}} {{data|json}} \u2028 é 漢 \U0001f512 </script>'
SECRET = 'a-signing-secret-long-enough'


class _Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.got.append((dict(self.headers), body))
        self.send_response(self.server.answer)
        self.end_headers()

    def log_message(self, *_args):
        pass


@pytest.fixture
def receiver(monkeypatch):
    server = HTTPServer(('127.0.0.1', 0), _Receiver)
    server.got, server.answer = [], 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f'http://127.0.0.1:{server.server_port}/'
    # The guard refuses the loopback: only the address changes, the request is the one UCM makes
    monkeypatch.setattr('utils.ssrf_protection.safe_request_post',
                        lambda _url, **kwargs: requests.post(here, **kwargs))
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def hook(app, auth_client):
    """``make(**fields)``: a webhook created through the API; removed with its deliveries."""
    made = []

    def make(events=('certificate.issued',), **fields):
        r = auth_client.post(WH, json={'name': f'tpl-{uuid.uuid4().hex[:8]}', 'secret': SECRET,
                                       'url': 'https://receiver.example.net/hook', 'events': list(events), **fields})
        assert r.status_code == 201, r.data
        made.append(r.get_json()['data']['id'])
        return r.get_json()['data']
    with app.app_context():
        WebhookDelivery.query.delete()
        db.session.commit()
    yield make
    with app.app_context():
        WebhookDelivery.query.delete()
        WebhookEndpoint.query.filter(WebhookEndpoint.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def _short(value):
    return str(value)[:24] if isinstance(value, str) else None


def _send(app, event='certificate.issued', payload=None):
    with app.app_context():
        ws._emit(event, payload if payload is not None else {'certificate': {'common_name': 'www.example.net'}})
        return WebhookService.process_pending_deliveries(limit=500)


def _signed(headers, body):
    return headers['X-UCM-Signature'] == 'sha256=' + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


def _deliveries(app):
    with app.app_context():
        return [d.to_dict() for d in WebhookDelivery.query.order_by(WebhookDelivery.id)]


def _due_again(app):
    with app.app_context():
        WebhookDelivery.query.update({'next_attempt_at': utc_now()})
        db.session.commit()
        return WebhookService.process_pending_deliveries(limit=500)


# -- the body ------------------------------------------------------------------------------------

@pytest.mark.parametrize('fields', [{}, {'payload_template': None}, {'payload_template': ''},
                                    {'payload_template': ' \n\t'}])
def test_without_a_template_the_body_is_the_former_one_byte_for_byte(app, hook, receiver, fields):
    assert hook(**fields)['payload_template'] is None
    payload = {'certificate': {'id': 7, 'common_name': 'é "x"', 'revoked': False, 'nothing': None}}
    _send(app, payload=payload)
    (headers, body), = receiver.got
    stamp = json.loads(body)['timestamp']
    assert body == (b'{"event": "certificate.issued", "timestamp": "' + stamp.encode() + b'", "data": '
                    b'{"certificate": {"id": 7, "common_name": "\\u00e9 \\"x\\"", "revoked": false, "nothing": null}}}')
    assert headers['Content-Type'] == 'application/json' and headers['X-UCM-Event'] == 'certificate.issued'
    assert _signed(headers, body)


def test_the_example_of_the_ticket_works_as_written(app, hook, receiver):
    assert hook(payload_template=TICKET)['payload_template'] == TICKET
    assert _send(app)['delivered'] == 1
    (headers, body), = receiver.got
    assert json.loads(body) == {'title': 'UCM: certificate.issued', 'tags': ['UCM'],
                                'desp': 'Certificate www.example.net was issued'}
    assert headers['Content-Type'] == 'application/json' and headers['X-UCM-Event'] == 'certificate.issued'
    assert _signed(headers, body)


def test_a_hostile_value_neither_breaks_the_json_nor_is_rendered_again(app, hook, receiver):
    hook(payload_template='{"cn": "CN={{data.certificate.common_name}}!", "same": "{{ data.certificate.common_name | jsonstr }}", '
                          '"value": {{data.certificate.common_name|json}}, "s": "{{summary}}", "all": {{data|json}}, '
                          '"text": "{{data}}"}')
    payload = {'certificate': {'common_name': HOSTILE}}
    _send(app, payload=payload)
    (headers, body), = receiver.got
    got = json.loads(body)
    assert got['cn'] == f'CN={HOSTILE}!' and got['same'] == got['value'] == HOSTILE
    assert got['all'] == payload and json.loads(got['text']) == payload
    assert '"quoted" \\ back' in got['s'] and '{{event}}' in got['s'] and '\n' not in got['s']
    assert set(got) == {'cn', 'same', 'value', 's', 'all', 'text'}
    assert _signed(headers, body)


def test_a_template_in_another_script_between_blanks_is_signed_as_received(app, hook, receiver):
    hook(payload_template=' \n\t{"titre": "Événement {{event}} 证书 🔒"}\r\n ')
    _send(app)
    (headers, body), = receiver.got
    assert body.startswith(b' \n\t{') and body.endswith(b'}\r\n ')
    assert json.loads(body.decode('utf-8')) == {'titre': 'Événement certificate.issued 证书 🔒'}
    assert _signed(headers, body)


def test_values_keep_their_type_with_json_and_read_as_text_without(app, hook, receiver):
    hook(payload_template='{"n": {{data.n|json}}, "b": {{data.b|json}}, "l": {{data.l|json}}, "o": {{data.o|json}}, '
                          '"tn": "{{data.n}}", "tb": "{{data.b}}", "tl": "{{data.l}}", "first": "{{data.l.0}}", '
                          '"in": "{{data.o.k}}", "b64": "{{data.s|b64}}", "url": "{{data.s|urlencode}}", "at": "{{timestamp}}"}')
    _send(app, payload={'n': 5, 'b': True, 'l': ['a', 'b'], 'o': {'k': 1.5}, 's': 'é &'})
    got = json.loads(receiver.got[0][1])
    at = got.pop('at')
    with app.app_context():
        queued = WebhookDelivery.query.one().event_timestamp
    assert got == {'n': 5, 'b': True, 'l': ['a', 'b'], 'o': {'k': 1.5}, 'tn': '5', 'tb': 'true', 'tl': '["a", "b"]',
                   'first': 'a', 'in': '1.5', 'b64': 'w6kgJg==', 'url': '%C3%A9%20%26'}
    assert at == queued and at.endswith('Z')


@pytest.mark.parametrize('path', ['data.nope', 'data.certificate.nope', 'data.certificate.common_name.deeper',
                                  'data.l.7', 'data.l.x', 'data.null', 'data.l.99999999999999999999'])
def test_a_field_the_event_does_not_carry_is_empty_or_null(app, hook, receiver, path):
    hook(payload_template='{"text": "[{{%s}}]", "value": {{%s|json}}}' % (path, path))
    result = _send(app, payload={'certificate': {'common_name': 'x'}, 'l': [1], 'null': None})
    assert (result['delivered'], result['failed'], result['retry']) == (1, 0, 0)
    assert json.loads(receiver.got[0][1]) == {'text': '[]', 'value': None}


def test_nothing_of_the_endpoint_can_be_named(app, auth_client, hook, receiver):
    made = hook(payload_template='{"d": {{data|json}}, "s": "{{summary}}"}', auth_type='bearer', auth_token='tok-3n',
                custom_headers={'X-Key': 'hdr-7q'})
    for name in ('secret', 'auth_token', 'custom_headers', 'headers', 'url', 'endpoint', 'name', 'data.__class__.x|raw'):
        r = auth_client.put(f"{WH}/{made['id']}", json={'payload_template': '{"x": "{{%s}}"}' % name})
        assert r.status_code == 400, name
    hook_events = _send(app)
    assert hook_events['delivered'] == 1
    headers, body = receiver.got[0]
    assert headers['Authorization'] == 'Bearer tok-3n' and headers['X-Key'] == 'hdr-7q'
    assert not any(s in body for s in (b'tok-3n', b'hdr-7q', SECRET.encode()))


def _rendered(template, data):
    from services.webhook_payload import render
    return render(template, 'certificate.issued', '2026-12-01T10:00:00Z', data)


def test_a_body_stops_growing_at_its_bound(app, hook, receiver, monkeypatch):
    from services import webhook_payload as wp
    around = len('{"é": ""}'.encode())
    fits = {'x': 'y' * (wp.MAX_BODY_BYTES - around)}
    assert len(_rendered('{"é": "{{ data.x }}"}', fits).encode()) == wp.MAX_BODY_BYTES
    with pytest.raises(ValueError, match=str(wp.MAX_BODY_BYTES)):
        _rendered('{"é": "{{ data.x }}"}', {'x': fits['x'] + 'y'})
    fits = {'x': 'y' * (wp.MAX_BODY_BYTES // 2)}
    asked = []
    monkeypatch.setattr(wp, '_field', lambda data, path, read=wp._field: asked.append(path) or read(data, path))
    with pytest.raises(ValueError, match=str(wp.MAX_BODY_BYTES)):
        _rendered('[' + ', '.join(['{{data|json}}'] * 200) + ']', fits)
    assert len(asked) == 2  # given up at the value that goes over, before the body is put together
    # The delivery says why, and another one leaves
    hook(payload_template='[' + ', '.join(['{{data|json}}'] * 200) + ']')
    hook()
    result = _send(app, payload=fits)
    assert (result['delivered'], result['retry']) == (1, 1) and len(receiver.got) == 1
    assert str(wp.MAX_BODY_BYTES) in _deliveries(app)[0]['last_error']


def test_a_real_event_of_a_thousand_names_fits_twice(app, create_cert, hook, receiver, drop_new_cas_and_certificates):
    from services.webhook_payload import MAX_BODY_BYTES
    hook(payload_template='{"a": {{data|json}}, "b": "{{data}}"}')
    names = [f'{i:04d}.{"n" * 45}.example.net' for i in range(1000)]
    create_cert(cn=names[0], san_dns=names)
    with app.app_context():
        assert WebhookService.process_pending_deliveries(limit=500)['delivered'] == 1
    body = receiver.got[0][1]
    assert json.loads(body)['a']['certificate']['san_count'] >= 1000
    assert len(body) < MAX_BODY_BYTES


def test_a_value_that_is_not_json_does_not_leave():
    with pytest.raises(ValueError):
        _rendered('{"a": {{data.x|json}}}', {'x': float('nan')})


# -- a delivery that is tried again, the test ----------------------------------------------------

def test_a_new_attempt_follows_the_current_template(app, auth_client, hook, receiver):
    made = hook(payload_template='{"v": "one"}')
    receiver.answer = 500
    assert _send(app)['retry'] == 1
    receiver.answer = 200
    assert auth_client.put(f"{WH}/{made['id']}", json={'payload_template': '{"v": "two {{event}}"}'}).status_code == 200
    assert _due_again(app)['delivered'] == 1
    assert [json.loads(b) for _h, b in receiver.got] == [{'v': 'one'}, {'v': 'two certificate.issued'}]
    assert all(_signed(*got) for got in receiver.got)
    assert auth_client.put(f"{WH}/{made['id']}", json={'payload_template': None}).status_code == 200
    rid = _deliveries(app)[0]['id']
    assert auth_client.post(f"{WH}/{made['id']}/deliveries/{rid}/retry").status_code == 200
    assert _due_again(app)['delivered'] == 1
    assert set(json.loads(receiver.got[-1][1])) == {'event', 'timestamp', 'data'}


@pytest.mark.parametrize('broken', ['{"a": {{nope}}}', '{"a": "{{event}"}', '{"a": {{summary}}}', 'plain', '[' * 60000,
                                    '{"{{data.certificate.common_name}}": 1}', '{"a": {{data|raw}}}',
                                    '{"a": "' + '{{event}}' * 201 + '"}'], ids=_short)
def test_a_template_that_cannot_be_rendered_fails_its_delivery_only(app, hook, receiver, broken):
    bad = hook(payload_template=TICKET)
    good = hook()
    with app.app_context():
        # An edit of the database or an archive: the API refuses it
        db.session.get(WebhookEndpoint, bad['id']).payload_template = broken
        db.session.commit()
    result = _send(app)
    assert (result['attempted'], result['delivered'], result['retry']) == (2, 1, 1)
    assert len(receiver.got) == 1
    rows = {d['endpoint_id']: d for d in _deliveries(app)}
    assert rows[good['id']]['status'] == 'delivered'
    assert 'payload template' in rows[bad['id']]['last_error'].lower()
    with app.app_context():
        WebhookDelivery.query.filter_by(endpoint_id=bad['id']).update({'attempts': 4})
        db.session.commit()
    assert _due_again(app)['failed'] == 1


def test_the_test_button_sends_the_template(app, auth_client, hook, receiver):
    made = hook(payload_template='{"t": "{{event}}", "s": "{{summary}}", "n": "{{data.endpoint_name}}", '
                                 '"cn": "{{data.certificate.common_name}}"}')
    assert auth_client.post(f"{WH}/{made['id']}/test").status_code == 200
    headers, body = receiver.got[0]
    assert json.loads(body) == {'t': 'test', 's': 'This is a test webhook from UCM', 'n': made['name'], 'cn': ''}
    assert _signed(headers, body)
    with app.app_context():
        db.session.get(WebhookEndpoint, made['id']).payload_template = '{'
        db.session.commit()
    r = auth_client.post(f"{WH}/{made['id']}/test")
    assert r.status_code == 400 and 'payload template' in r.get_json()['message'].lower()
    assert len(receiver.got) == 1


# -- what is refused at the save -----------------------------------------------------------------

@pytest.mark.parametrize('template,needle', [
    ('not json', 'valid JSON'),
    ('{"a": {{summary}}}', 'valid JSON'),                    # a bare value: |json is missing
    ('{"a": {{data.certificate.id}}}', 'valid JSON'),
    ('{"a": "{{summary|json}}"}', 'valid JSON'),             # quoted twice
    ('{"a": "{{summary|raw}}"}', 'valid JSON'),
    ('{"a": "{{data.x|raw}}"}', 'valid JSON'),
    ('{"a": "\\{{data.x}}"}', 'valid JSON'),
    ('{"a": "\\u00{{data.x}}"}', 'valid JSON'),
    ('{"a": "\\u00{{data.x|b64}}"}', 'valid JSON'),
    ('{"a": "\\u00{{event}}"}', 'valid JSON'),
    ('{{{data.x|json}}: 1}', 'name of a field'),
    ('{"{{summary}}": 1}', 'name of a field'),
    ('{"a": 1, "x-{{data.x|b64}}-y": 1}', 'name of a field'),
    ('{"a": [{"b": {"{{event|raw}}": 1}}]}', 'name of a field'),
    ('[[{"{{timestamp}}": {"a": 1}}]]', 'name of a field'),
    ('{"a": "' + '{{event}}' * 201 + '"}', '200'),
    ('{"a": NaN}', 'valid JSON'),
    ('{"a": 1,}', 'valid JSON'),
    ('[' * 30000 + ']' * 30000, 'valid JSON'),
    ('{"a": "{{nope}}"}', 'nope'),
    ('{"a": "{{event.x}}"}', 'event.x'),
    ('{"a": "{{certificate.common_name}}"}', 'certificate.common_name'),
    ('{"a": "{{event|upper}}"}', 'upper'),
    ('{"a": "{{event}"}', 'Malformed'),
    ('{"a": "{{data..x}}"}', 'Malformed'),
    ('{"a": "{{data.x.}}"}', 'Malformed'),
    ('{"a": "{{}}"}', 'Malformed'),
    ('{"a": "\ud800"}', 'valid'),
    ('{"a": "' + 'x' * 65536 + '"}', '65536'),
    (12, 'text'), (True, 'text'), (['{}'], 'text'), ({'a': 1}, 'text'),
], ids=_short)
def test_a_wrong_template_is_refused_and_nothing_is_saved(app, auth_client, hook, template, needle):
    r = auth_client.post(WH, json={'name': 'tpl-refused', 'url': 'https://receiver.example.net/', 'payload_template': template})
    assert r.status_code == 400 and needle in r.get_json()['message'], r.data
    assert r.get_json()['details'] == {'field': 'payload_template'}
    made = hook(payload_template=TICKET)
    r = auth_client.put(f"{WH}/{made['id']}", json={'name': 'tpl-renamed', 'payload_template': template})
    assert r.status_code == 400 and needle in r.get_json()['message'], r.data
    with app.app_context():
        assert WebhookEndpoint.query.filter(WebhookEndpoint.name.in_(['tpl-refused', 'tpl-renamed'])).count() == 0
    assert auth_client.get(f"{WH}/{made['id']}").get_json()['data']['payload_template'] == TICKET


@pytest.mark.parametrize('template', ['[]', '"{{summary}}"', '{{data|json}}', '{"{event}": "{{event}}"}', '{"a": "' + '{{event}}' * 200 + '"}', '{"a": "}} { {"}',
                                      '{"a": "' + 'x' * (65536 - 9) + '"}', '{"e": "{{ event }}", "s": {{summary | JSON }}}'],
                         ids=_short)
def test_a_valid_template_is_accepted(hook, template):
    assert hook(payload_template=template)['payload_template'] == template


def test_an_update_without_the_field_keeps_it_and_null_clears_it(auth_client, hook):
    made = hook(payload_template=TICKET)
    url = f"{WH}/{made['id']}"
    assert auth_client.put(url, json={'enabled': False}).get_json()['data']['payload_template'] == TICKET
    assert any(h['payload_template'] == TICKET for h in auth_client.get(WH).get_json()['data'] if h['id'] == made['id'])
    assert auth_client.put(url, json={'payload_template': ''}).get_json()['data']['payload_template'] is None


def test_a_reader_of_the_settings_cannot_write_one(app, auth_client, viewer_client, hook):
    made = hook()
    assert viewer_client.put(f"{WH}/{made['id']}", json={'payload_template': TICKET}).status_code == 403
    assert viewer_client.post(WH, json={'name': 'x', 'url': 'https://x.example/', 'payload_template': TICKET}).status_code == 403
    assert auth_client.get(f"{WH}/{made['id']}").get_json()['data']['payload_template'] is None


def test_a_change_of_template_is_audited_without_its_text(app, auth_client, hook):
    made = hook(payload_template=TICKET)
    url = f"{WH}/{made['id']}"
    auth_client.put(url, json={'payload_template': TICKET, 'enabled': False})  # unchanged: no entry
    auth_client.put(url, json={'payload_template': '{"token": "in-clear"}'})
    auth_client.put(url, json={'payload_template': None})
    with app.app_context():
        rows = AuditLog.query.filter_by(resource_type='webhook', resource_id=str(made['id'])).filter(
            AuditLog.action.like('webhook.payload_template%')).order_by(AuditLog.id).all()
        assert [r.action for r in rows] == ['webhook.payload_template_set'] * 2 + ['webhook.payload_template_removed']
        assert all(r.success and r.resource_name == made['name'] for r in rows)
        assert not any('in-clear' in (r.details or '') for r in rows)


# -- the summary ---------------------------------------------------------------------------------

CERT = {'id': 4, 'common_name': 'www.example.net', 'valid_to': '2027-03-04T05:06:07Z', 'serial_number': '1f'}
CA = {'id': 2, 'descr': 'Issuing CA', 'common_name': 'Issuing CA G1', 'refid': 'r'}
REQUEST = {'id': 12, 'request_type': 'certificate', 'request_summary': {'cn': 'www.example.net'}}
ORDER = {'id': 3, 'primary_domain': 'www.example.net'}
UPDATE = {'current_version': '3.12', 'latest_version': '3.13'}
SUMMARIES = [
    ('certificate.issued', lambda: ws.emit_cert_issued(CERT), 'Certificate www.example.net was issued'),
    ('certificate.revoked', lambda: ws.emit_cert_revoked(CERT, 'superseded'),
     'Certificate www.example.net was revoked (superseded)'),
    ('certificate.unheld', lambda: ws.emit_cert_unheld(CERT), 'The hold on certificate www.example.net was lifted'),
    ('certificate.renewed', lambda: ws.emit_cert_renewed(CERT),
     'Certificate www.example.net was renewed, valid until 2027-03-04'),
    ('certificate.expiring', lambda: ws.emit_cert_expiring(CERT, days_left=1),
     'Certificate www.example.net expires in 1 day (2027-03-04)'),
    ('certificate.expired', lambda: ws.emit_cert_expired(CERT), 'Certificate www.example.net expired (2027-03-04)'),
    ('certificate.imported', lambda: ws.emit_cert_imported(CERT), 'Certificate www.example.net was imported'),
    ('certificate.deleted', lambda: ws.emit_cert_deleted(CERT), 'Certificate www.example.net was deleted'),
    ('certificate.binding_left_behind', lambda: ws._emit('certificate.binding_left_behind', {
        'certificate': CERT, 'binding': {'type': 'deploy', 'target_name': 'edge'}}),
     'The renewal of certificate www.example.net left deployment target edge on the previous certificate'),
    ('ca.created', lambda: ws.emit_ca_created(CA), 'CA Issuing CA was created'),
    ('ca.updated', lambda: ws.emit_ca_updated(CA), 'CA Issuing CA was updated'),
    ('ca.deleted', lambda: ws.emit_ca_deleted(CA), 'CA Issuing CA was deleted'),
    ('certificate.auto_renewal_failed', lambda: ws.emit_cert_auto_renewal_failed(CERT, 'The CA is offline'),
     'Auto-renewal of certificate www.example.net failed: The CA is offline'),
    ('deployment.failed', lambda: ws.emit_deployment_failed(
        {'certificate': CERT, 'target': {'id': 1, 'name': 'web01'}, 'error': 'Connection refused'}),
     'Deployment of certificate www.example.net to web01 failed: Connection refused'),
    ('deployment.failed', lambda: ws.emit_deployment_failed({'ca': CA, 'target': {'name': 'web01'}, 'error': 'x'}),
     'Deployment of the CRL of CA Issuing CA to web01 failed: x'),
    ('ca.expiring', lambda: ws.emit_ca_expiring({**CA, 'valid_to': '2027-03-04T00:00:00Z'}, 90, 90),
     'CA Issuing CA expires in 90 days (2027-03-04)'),
    ('ca.expired', lambda: ws.emit_ca_expired({**CA, 'valid_to': '2027-03-04T00:00:00Z'}),
     'CA Issuing CA expired (2027-03-04)'),
    ('csr.submitted', lambda: ws.emit_csr_submitted(CERT), 'CSR www.example.net was submitted'),
    ('csr.approved', lambda: ws.emit_csr_approved(REQUEST), 'Approval request 12 for www.example.net was approved'),
    ('csr.approved', lambda: ws.emit_csr_approved(
        {**REQUEST, 'request_summary': {'cn': 'b.example.net', 'label': 'b.example.net, a.example.net +3'}}),
     'Approval request 12 for b.example.net, a.example.net +3 was approved'),
    ('csr.rejected', lambda: ws.emit_csr_rejected(REQUEST, 'wrong name'),
     'Approval request 12 for www.example.net was rejected: wrong name'),
    ('template.created', lambda: ws.emit_template_created({'id': 1, 'name': 'Web'}),
     'Certificate template Web was created'),
    ('template.updated', lambda: ws.emit_template_updated({'id': 1, 'name': 'Web'}),
     'Certificate template Web was updated'),
    ('acme.preflight', lambda: ws.emit_acme_preflight(['a.example', 'b.example'], False, 'dry', []),
     'ACME preflight for a.example, b.example failed'),
    ('acme_order.renewal_failed', lambda: ws.emit_acme_renewal_failed(ORDER, 2, 'DNS\ntimeout', False),
     'ACME renewal of www.example.net failed: DNS timeout'),
    ('acme_order.revocation_failed', lambda: ws.emit_acme_revocation_failed(ORDER, '1f', 'refused', 1),
     'Revocation of the replaced certificate 1f of www.example.net failed at its CA: refused'),
    ('system.update_available', lambda: ws.emit_update_available(UPDATE), 'UCM 3.13 is available (installed: 3.12)'),
    ('system.update_initiated', lambda: ws.emit_update_initiated(UPDATE), 'The update of UCM from 3.12 to 3.13 has started'),
    ('system.update_installed', lambda: ws.emit_update_installed(UPDATE), 'UCM was updated from 3.12 to 3.13'),
    ('system.update_failed', lambda: ws.emit_update_failed({**UPDATE, 'error': 'bad checksum'}),
     'The update of UCM to 3.13 failed: bad checksum'),
    ('crl.updated', lambda: ws._emit('crl.updated', {'crl': {'id': 1, 'ca_id': 2, 'crl_number': 9}}),
     'CRL 9 was published'),
    ('some.new_event', lambda: ws._emit('some.new_event', {'x': 1}), 'UCM event: some.new_event'),
]


def test_every_event_has_its_own_summary(app, hook, receiver):
    assert {e for e, _f, _s in SUMMARIES} >= set(WebhookService.ALL_EVENTS)
    hook(events=['*'], payload_template='{"e": "{{event}}", "s": "{{summary}}"}')
    with app.app_context():
        for _event, emit, _said in SUMMARIES:
            emit()
        WebhookService.process_pending_deliveries(limit=500)
    got = [json.loads(b) for _h, b in receiver.got]
    assert {g['e']: g['s'] for g in got} == {e: s for e, _f, s in SUMMARIES}


def test_a_certificate_without_expiry_has_no_end_date_in_its_summary():
    from services.webhook_payload import summary
    for event in ('certificate.renewed', 'certificate.expiring', 'certificate.expired'):
        said = summary(event, {'certificate': {**CERT, 'valid_to': '9999-12-31T23:59:59Z', 'no_expiry': True}})
        assert 'www.example.net' in said and '9999' not in said, said


def test_an_expiring_event_carries_the_fields_the_reference_lists(app, create_cert, hook, receiver,
                                                                  drop_new_cas_and_certificates):
    from datetime import timedelta
    from pathlib import Path
    from models import Certificate
    from services.expiry_alert_service import _emit_expiry_webhooks
    cert = create_cert(cn='expiring-fields.example.com')
    hook(events=['certificate.expiring'], payload_template='{{data|json}}')
    with app.app_context():
        db.session.get(Certificate, cert['id']).valid_to = utc_now() + timedelta(days=5)
        db.session.commit()
        _emit_expiry_webhooks(expiring=True)
        WebhookService.process_pending_deliveries(limit=500)
    got = next(d for d in (json.loads(b) for _h, b in receiver.got) if d['certificate'].get('id') == cert['id'])
    fields = {'id', 'serial_number', 'common_name', 'subject', 'valid_to', 'days_until_expiry', 'issuer_ca_id', 'revoked'}
    assert set(got['certificate']) == fields
    reference = (Path(__file__).parents[2] / 'docs/API_REFERENCE.md').read_text(encoding='utf-8')
    said = next(line for line in reference.splitlines() if line.startswith('| `certificate.expiring` |'))
    assert all(f'`{field}`' in said for field in fields)


ODD = [{}, {'certificate': None}, {'certificate': 'x'}, {'certificate': []}, {'ca': 3}, {'domains': 5}, {'order': {}},
       {'csr': {'request_summary': 'x'}}, {'update': None}, [], None, 'text',
       {'certificate': {'common_name': {'a': 1}, 'valid_to': 12}, 'days_left': 'x', 'binding': 'y'}]


@pytest.mark.parametrize('payload', ODD)
def test_a_payload_without_the_usual_fields_still_has_a_summary(payload):
    from services.webhook_payload import summary
    for event in [*WebhookService.ALL_EVENTS, 'crl.updated', 'test', 'other', '']:
        said = summary(event, payload)
        assert isinstance(said, str) and said and 'None' not in said, (event, said)


def test_the_summary_reads_the_fields_real_events_carry(app, auth_client, create_ca, create_cert, hook, receiver,
                                                        drop_new_cas_and_certificates):
    hook(events=['*'], payload_template='{"e": "{{event}}", "s": "{{summary}}", '
                                        '"cn": {{data.certificate.common_name|json}}, "ca": {{data.ca.common_name|json}}}')
    ca = create_ca(cn='Payload Template CA')
    cert = create_cert(cn='payload.example.com', ca_id=ca['id'])
    assert auth_client.post(f"/api/v2/certificates/{cert['id']}/revoke", json={'reason': 'superseded'}).status_code == 200
    with app.app_context():
        WebhookService.process_pending_deliveries(limit=500)
    got = {g['e']: g for g in (json.loads(b) for _h, b in receiver.got)}
    assert 'Payload Template CA' in got['ca.created']['s'] and got['ca.created']['ca'] == 'Payload Template CA'
    assert got['certificate.issued']['s'] == 'Certificate payload.example.com was issued'
    assert got['certificate.issued']['cn'] == 'payload.example.com' and got['certificate.issued']['ca'] is None
    assert got['certificate.revoked']['s'] == 'Certificate payload.example.com was revoked (superseded)'

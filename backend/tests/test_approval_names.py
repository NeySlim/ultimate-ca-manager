"""What an approver reads of a request is written by UCM from what will be issued: every name, CN and SAN
of any type, and the one that brought the policy; nothing else of the operator's body. Each name is judged
apart, and the strictest approval governs."""
import base64
import datetime
import json
import logging
import types
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_names
from services.approval_gate import NamesApprovalConflict, PairApprovalConflict
from services.policy_service import PolicyEvaluationService
from tests.protocol_approval_support import approve, requests_of
from tests.test_certificate_one_name import (  # noqa: F401
    _asked, _cert, _csr, _pem, _policy, _stored, _tag, groups, key, lax, scoped_ca)

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


def _directory(leaf, *above):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn) for cn in (*above, leaf)])


FORGED = {
    'names': ['CN:harmless.example'], 'trigger_names': ['CN:harmless.example'], 'label': 'harmless.example',
    'common_names': ['harmless.example', 'other.example'], 'posed_names': ['CN=harmless.example'],
    'csr': 'harmless.example', 'protocol': 'acme', 'identity': 'account harmless', 'operation': 'enroll',
    'trigger': 'auto', 'requested_by': 'harmless', 'serial_number': '1', 'reason': 'superseded', 'reason_only': True,
    'csr_id': 1, 'certificate_id': 1, 'target_ca_id': 1, 'extra_san': {'san_dns': ['harmless.example']},
    'invalidity_at': '2020-01-01T00:00:00Z'}
SANS = {'san_dns': ['db.prod.test', 'www.sandbox.test'], 'san_ip': ['192.0.2.7'], 'san_email': ['ops@example.test'],
        'san_uri': ['https://example.test/a:b'], 'san_upn': ['bob@corp.test']}
SAN_ENTRIES = ['DNS:db.prod.test', 'DNS:www.sandbox.test', 'IP:192.0.2.7', 'Email:ops@example.test',
               'URI:https://example.test/a:b', 'UPN:bob@corp.test']


@pytest.fixture
def operator(app, create_user):
    name = f'names-{_tag()}'
    create_user(username=name, password='Operator-Pass-123!', role='operator')
    client = app.test_client()
    assert client.post('/api/v2/auth/login', json={'username': name, 'password': 'Operator-Pass-123!'}).status_code == 200
    client.username = name
    return client


def _summary(client, approval_id):
    r = client.get(f'/api/v2/approvals/{approval_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _queued(r):
    assert r.status_code == 200, r.data
    return r.get_json()['data']['approval_id']


# --- the operator's body

def test_the_form_s_request_shows_what_will_be_issued_whatever_the_body_claims(app, scoped_ca, operator, auth_client,
                                                                              monkeypatch):
    from services import policy_notifications
    ca_id, pid = scoped_ca
    said = []
    monkeypatch.setattr(policy_notifications, '_dispatch', lambda _p, _k, _r, details: said.append(details))
    with app.app_context():
        db.session.get(CertificatePolicy, pid).notify_on_violation = True
        db.session.commit()
    approval_id = _queued(operator.post('/api/v2/certificates', json={
        **FORGED, **SANS, 'cn': 'bob.sandbox.test', 'ca_id': ca_id, 'email': 'bob@example.test'}))
    read = _summary(auth_client, approval_id)
    summary = read['request_summary']
    assert summary['names'] == ['CN:bob.sandbox.test', *SAN_ENTRIES, 'DNS:bob.sandbox.test', 'Email:bob@example.test']
    assert summary['trigger_names'] == ['DNS:db.prod.test']
    assert summary['label'] == 'bob.sandbox.test, db.prod.test +6'
    assert read['requester_username'] == operator.username
    assert read['requester_comment'] == 'Certificate request: bob.sandbox.test, db.prod.test +6'
    for field in ('protocol', 'identity', 'operation', 'csr', 'trigger', 'serial_number', 'reason', 'csr_id',
                  'certificate_id', 'target_ca_id', 'invalidity_at'):
        assert summary[field] is None, field
    assert summary['posed_names'] == summary['extra_san'] == [] and summary['reason_only'] is False
    assert [(d['subject'], d['requester']) for d in said] == [('bob.sandbox.test, db.prod.test +6', operator.username)]
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        assert row.naming()['request_summary']['label'] == summary['label']
        assert set(json.loads(row.request_data)) <= {*approval_names.CERTIFICATE_FIELDS, 'trigger_names'}
        assert b'harmless' not in row.request_data.encode()


@pytest.mark.parametrize('cert_type', ['server', 'client', 'combined', 'email'])
def test_the_names_shown_are_those_issued(app, scoped_ca, operator, auth_client, cert_type):
    ca_id, _pid = scoped_ca
    approval_id = _queued(operator.post('/api/v2/certificates', json={
        **SANS, 'cn': 'bob.prod.test', 'ca_id': ca_id, 'email': 'bob@example.test', 'cert_type': cert_type}))
    names = _summary(auth_client, approval_id)['request_summary']['names']
    issued = approve(auth_client, approval_id)
    with app.app_context():
        row = db.session.get(Certificate, issued['certificate']['id'])
        assert set(approval_names.stored_names(row.crt)) == set(names)


@pytest.mark.parametrize('body', [
    {'cn': {'a': 1}}, {'cn': ['a.prod.test']}, {'organization': ['x']}, {'email': {'a': 1}}, {'cert_type': {'a': 1}},
    {'description': {'a': 1}}, {'template_id': {'a': 1}}, {'key_type': ['RSA']}, {'key_size': [2048]}, {'curve': 3},
    {'validity_days': {'a': 1}}, {'validity_days': 'many'}, {'validity_days': 0}, {'validity_seconds': {'a': 1}}, {'extra_ekus': {'a': 1}}, {'san_dns': {'a': 1}},
    {'san_dns': [{'a': 1}]}, {'san_uri': [7]}, {'approval_comment': {'a': 1}}, {'approval_comment': ['x']}])
def test_the_form_refuses_a_value_that_is_not_of_its_type(app, scoped_ca, operator, body):
    ca_id, pid = scoped_ca
    r = operator.post('/api/v2/certificates', json={'cn': 'bob.prod.test', 'ca_id': ca_id, **body})
    assert r.status_code == 400, r.data
    assert requests_of(app, pid) == []


def test_every_route_that_queues_refuses_a_comment_that_is_not_a_text(app, scoped_ca, operator, auth_client, create_ca,
                                                                      key):
    ca_id, pid = scoped_ca
    sub_id = create_ca(cn=f'Names sub {_tag()}', type='intermediate', parentCAId=ca_id)['id']
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='x', caref=db.session.get(CA, ca_id).refid,
                          crt=_stored(_cert(key, _directory('db.prod.test'))), subject='CN=db.prod.test')
        request = Certificate(refid=str(uuid.uuid4()), descr='x', csr=_stored(_csr(key, _directory('db.prod.test'))),
                              subject='CN=db.prod.test')
        db.session.add_all([row, request])
        db.session.commit()
        cert_id, csr_id = row.id, request.id
    for path, body in ((f'csrs/{csr_id}/sign', {'ca_id': ca_id}), ('csrs/bulk/sign', {'ids': [csr_id], 'ca_id': ca_id}),
                       (f'certificates/{cert_id}/renew', {}), (f'certificates/{cert_id}/revoke', {'reason': 'superseded'}),
                       (f'cas/{sub_id}/revoke', {'reason': 'superseded'})):
        for comment in ({'a': 1}, ['x'], 7):
            r = auth_client.post(f'/api/v2/{path}', json={**body, 'approval_comment': comment})
            assert r.status_code == 400 and 'approval_comment' in r.get_json()['message'], (path, r.data)
    for body in ({'template_id': {'a': 1}}, {'cert_type': {'a': 1}}, {'template_id': [1]}):
        for path, base in ((f'csrs/{csr_id}/sign', {}), ('csrs/bulk/sign', {'ids': [csr_id]})):
            assert auth_client.post(f'/api/v2/{path}', json={'ca_id': ca_id, **base, **body}).status_code == 400, body
    assert requests_of(app, pid) == []


@pytest.mark.parametrize('route', ['cross', 'user'])
def test_the_other_routes_that_queue_refuse_it_too(app, create_ca, monkeypatch, route):
    import inspect

    from flask import g

    from api.v2 import user_certificates
    from api.v2.cas import cross_certificates
    ca_id = create_ca(cn=f'Names route {_tag()}')['id']
    row = types.SimpleNamespace(id=1, revoked=False)
    monkeypatch.setattr(cross_certificates, '_ca_and_row', lambda *_a: (db.session.get(CA, ca_id), row, None))
    monkeypatch.setattr(user_certificates, 'db', types.SimpleNamespace(session=types.SimpleNamespace(get=lambda *_a: row)))
    monkeypatch.setattr(user_certificates, '_can_access_cert', lambda *_a: True)
    monkeypatch.setattr(user_certificates, '_get_certificate_for_auth_cert', lambda *_a: row)
    view, args = ((cross_certificates.revoke_cross_certificate, (ca_id, 1)) if route == 'cross'
                  else (user_certificates.revoke_user_certificate, (1,)))
    with app.test_request_context(json={'reason': 'superseded', 'approval_comment': {'a': 1}}):
        g.current_user = types.SimpleNamespace(id=None, username='one', role='operator')
        response = app.make_response(inspect.unwrap(view)(*args))
    assert response.status_code == 400 and 'approval_comment' in response.get_json()['message']


def test_a_request_queued_by_3_12_is_read_without_its_claims_and_still_approved(app, scoped_ca, auth_client, create_user):
    ca_id, pid = scoped_ca
    with app.app_context():
        row = ApprovalRequest(request_type='certificate', policy_id=pid, ca_id=ca_id, status='pending', required_approvals=1,
                              requester_id=None, request_data=json.dumps(
                                  {**FORGED, 'cn': 'bob.sandbox.test', 'ca_id': ca_id, 'san_dns': ['db.prod.test'],
                                   'organization': None, 'cert_type': 'server', 'validity_days': 30}))
        db.session.add(row)
        db.session.commit()
        approval_id = row.id
    read = _summary(auth_client, approval_id)
    assert read['request_summary']['names'] == ['CN:bob.sandbox.test', 'DNS:db.prod.test', 'DNS:bob.sandbox.test']
    assert read['request_summary']['trigger_names'] == [] and read['request_summary']['label'] == 'bob.sandbox.test +1'
    assert 'harmless' not in json.dumps(read)
    with app.app_context():
        assert 'harmless' not in json.dumps(db.session.get(ApprovalRequest, approval_id).naming())
    from api.v2.policies import _requester_name
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        assert _requester_name(row, json.loads(row.request_data)) == 'system'
    approve(auth_client, approval_id)


def test_requests_queued_without_their_names_read_them_from_what_they_act_on(app, scoped_ca, key):
    ca_id, _pid = scoped_ca
    subject = _directory('bob.sandbox.test', 'db.prod.test')
    both = ['CN:bob.sandbox.test', 'CN:db.prod.test']
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='x', crt=_stored(_cert(key, subject)), csr=_stored(_csr(key, subject)))
        db.session.add(row)
        db.session.commit()
        for request_type, data, names in (
                ('csr', {'csr_id': row.id, 'extra_san': {'san_dns': ['more.test']}}, [*both, 'DNS:more.test']),
                ('renewal', {'certificate_id': row.id}, both), ('revocation', {'certificate_id': row.id}, both),
                ('est_enroll', {'csr': _pem(_csr(key, subject))}, both),
                ('acme_order', {'cn': 'dev', 'posed_names': ['CN=dev', 'DNS:dev.test', 'email:a@b.test'], 'csr': 'x'},
                 ['CN:dev', 'DNS:dev.test', 'Email:a@b.test']),
                ('revocation', {'certificate_id': 0, 'cn': 'gone'}, ['CN:gone']),
                ('ca_revocation', {'cn': 'x', 'target_ca_id': ca_id}, [f'CN:{db.session.get(CA, ca_id).common_name}']),
                ('ca_revocation', {'cn': {'a': 1}, 'target_ca_id': 0}, [])):
            assert approval_names.of_request(request_type, data)[0] == names, request_type
        odd = ApprovalRequest(request_type='certificate', request_data=json.dumps(
            {'cn': {'a': 1}, 'cert_type': ['x'], 'validity_days': {'a': 1}, 'extra_ekus': [{'a': 1}], 'key_usage': 'x'}))
        summary = odd.to_dict()['request_summary']
        assert not any(isinstance(v, dict) or v == ['x'] or v == [{'a': 1}] for v in summary.values()), summary
        assert odd.naming()['request_summary']['cn'] is None


# --- every kind of request

def _with_every_san(key):
    from ipaddress import ip_address
    from utils.upn_san import build_upn_other_name
    san = x509.SubjectAlternativeName([
        x509.DNSName('db.prod.test'), x509.IPAddress(ip_address('192.0.2.7')), x509.RFC822Name('ops@example.test'),
        x509.UniformResourceIdentifier('https://example.test/a:b'), build_upn_other_name('bob@corp.test')])
    entries = ['CN:bob.sandbox.test', 'DNS:db.prod.test', 'IP:192.0.2.7', 'Email:ops@example.test',
               'URI:https://example.test/a:b', 'UPN:bob@corp.test']
    subject = _directory('bob.sandbox.test')
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).add_extension(san, critical=False).sign(key, hashes.SHA256())
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30)).add_extension(san, critical=False).sign(key, hashes.SHA256()))
    return csr, cert, entries


@pytest.mark.parametrize('kind', ['csr', 'renewal', 'revocation', 'est', 'scep', 'wstep', 'acme'])
def test_every_kind_of_request_shows_every_name_and_the_one_that_brought_the_policy(app, scoped_ca, key, kind):
    from api.v2.csrs import _approval_for_csr
    from services.approval_gate import queue_renewal, queue_revocation
    ca_id, pid = scoped_ca
    csr, cert, entries = _with_every_san(key)
    with app.test_request_context():
        ca = db.session.get(CA, ca_id)
        user = types.SimpleNamespace(id=None, username='one')
        row = Certificate(refid=str(uuid.uuid4()), descr='x', caref=ca.refid, crt=_stored(cert), csr=_stored(csr),
                          subject='CN=bob.sandbox.test', serial_number=str(cert.serial_number))
        db.session.add(row)
        db.session.commit()
        if kind == 'csr':
            _approval_for_csr(user, ca, row, {}, 86400, 'server_cert', [], extra_san={'san_dns': ['added.test']})
            entries = [*entries, 'DNS:added.test']
        elif kind == 'renewal':
            queue_renewal(user, row, validity_days=30)
        elif kind == 'revocation':
            queue_revocation(user, row, reason='superseded')
        else:
            _asked(kind, app, ca, csr, csr.subject)
    with app.app_context():
        summary = ApprovalRequest.query.filter_by(policy_id=pid).one().to_dict()['request_summary']
    assert set(summary['names']) == set(entries) and summary['trigger_names'] == ['DNS:db.prod.test']
    assert summary['label'] == f'bob.sandbox.test, db.prod.test +{len(entries) - 2}'


@pytest.mark.parametrize('kind', ['csr', 'est', 'scep', 'wstep', 'acme'])
def test_a_signed_request_shows_the_organisation_of_its_subject(app, scoped_ca, key, kind):
    from api.v2.csrs import _approval_for_csr
    ca_id, pid = scoped_ca
    subject = x509.Name([x509.NameAttribute(oid, v) for oid, v in (
        (NameOID.ORGANIZATION_NAME, 'Example'), (NameOID.ORGANIZATIONAL_UNIT_NAME, 'Ops'),
        (NameOID.ORGANIZATIONAL_UNIT_NAME, 'Web'), (NameOID.COMMON_NAME, 'db.prod.test'))])
    csr = _csr(key, subject)
    with app.test_request_context():
        ca = db.session.get(CA, ca_id)
        if kind == 'csr':
            row = Certificate(refid=str(uuid.uuid4()), descr='x', caref=ca.refid, csr=_stored(csr), subject='CN=db.prod.test')
            db.session.add(row)
            db.session.commit()
            _approval_for_csr(types.SimpleNamespace(id=None, username='one'), ca, row, {}, 86400, 'server_cert', [])
        else:
            _asked(kind, app, ca, csr, subject)
        summary = ApprovalRequest.query.filter_by(policy_id=pid).one().to_dict()['request_summary']
    assert (summary['organization'], summary['organizational_unit']) == (['Example'], ['Ops', 'Web'])


def test_a_wstep_request_shows_the_names_ucm_sets_not_those_of_the_csr(app, scoped_ca, key):
    from services.wstep.approval import make_gate
    ca_id, pid = scoped_ca
    with app.app_context():
        make_gate(db.session.get(CA, ca_id), operation='issue', profile=None, identity='user:one')(
            csr=_csr(key, _directory('claimed.test')), template=None, subject=_directory('host.prod.test'),
            san=x509.SubjectAlternativeName([x509.DNSName('host.prod.test'), x509.DNSName('host.corp.test')]))
        summary = ApprovalRequest.query.filter_by(policy_id=pid).one().to_dict()['request_summary']
    assert summary['names'] == ['CN:host.prod.test', 'DNS:host.prod.test', 'DNS:host.corp.test']


def test_a_wstep_renewal_shows_the_subject_ucm_sets_and_the_sans_of_the_csr(app, scoped_ca, key):
    from services.wstep.approval import make_gate
    ca_id, pid = scoped_ca
    csr = _with_every_san(key)[0]
    with app.app_context():
        make_gate(db.session.get(CA, ca_id), operation='renew', profile=None)(
            csr=csr, template=None, subject=_directory('host.prod.test'), san=None, signing_cert=_cert(key, _directory('x')))
        summary = ApprovalRequest.query.filter_by(policy_id=pid).one().to_dict()['request_summary']
    assert summary['cn'] == 'host.prod.test' and 'CN:bob.sandbox.test' not in summary['names']
    assert summary['names'][0] == 'CN:host.prod.test' and 'UPN:bob@corp.test' in summary['names']


@pytest.mark.parametrize('names, covered, text', [
    (['CN:a.test'], [], 'a.test'), (['CN:a.test', 'DNS:A.test'], ['DNS:A.test'], 'a.test'),
    (['CN:a.test', 'DNS:b.test'], [], 'a.test +1'), (['CN:a.test', 'DNS:b.test'], ['DNS:b.test'], 'a.test, b.test'),
    (['CN:a.test', *(f'DNS:n{i}.test' for i in range(1000))], ['DNS:n700.test'], 'a.test, n700.test +999')])
def test_the_label_always_names_what_brought_the_policy(names, covered, text):
    assert approval_names.label('a.test', names, covered) == text


def test_an_address_in_the_subject_is_a_name():
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Bob'), x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'bob@b.test')])
    assert approval_names.names_of(subject) == ['CN:Bob', 'Email:bob@b.test']


def test_a_name_is_shown_on_one_line_without_a_hidden_character():
    assert approval_names.names_of(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'a\nCN:b\u202ec')])) == ['CN:a\ufffdCN:b\ufffdc']


@pytest.mark.parametrize('blank', ['\u3164', '\u2800', '\u115f', '\uffa0', '\ufe0f', '\u200b', '\u00a0'])
def test_no_name_shown_holds_a_blank(app, blank):
    row = ApprovalRequest(request_type='certificate', request_data=json.dumps({'cn': f'a{blank}b', 'san_dns': [f'c{blank}']}))
    with app.app_context():
        for summary in (row.to_dict()['request_summary'], row.naming()['request_summary']):
            assert summary['cn'] == 'a\ufffdb' and blank not in json.dumps(summary, ensure_ascii=False)


def test_the_scep_queue_names_everything_and_the_policy_that_holds(app, client, auth_client, scoped_ca, key):
    from models import SCEPRequest
    from services.scep.scep_service import SCEPService
    ca_id, pid = scoped_ca
    csr, _cert_, entries = _with_every_san(key)
    with app.test_request_context():
        refid = db.session.get(CA, ca_id).refid
        rows = [SCEPRequest(transaction_id=_tag(), ca_refid=refid, status='pending', subject='CN=bob.sandbox.test',
                            csr=body) for body in (base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(), 'AAAA')]
        db.session.add_all(rows)
        db.session.commit()
        SCEPService(ca_refid=refid)._approval_gate(rows[0], csr, False)
        held, unread = (r.id for r in rows)
    try:
        listed = {r['id']: r for r in auth_client.get('/api/v2/scep/requests?per_page=100').get_json()['data']}
        for row in (listed[held], auth_client.get(f'/api/v2/scep/requests/{held}').get_json()['data']):
            assert set(row['names']) == set(entries)
            with app.app_context():
                approval = ApprovalRequest.query.filter_by(policy_id=pid).one()
                assert row['held_by'] == {'approval_id': approval.id, 'policy_name': approval.policy.name,
                                          'trigger_names': ['DNS:db.prod.test']}
        assert listed[unread]['names'] == [] and listed[unread]['held_by'] is None
    finally:
        with app.app_context():
            SCEPRequest.query.filter(SCEPRequest.id.in_([held, unread])).delete(synchronize_session=False)
            db.session.commit()


# --- the names judged and shown are those issued

def _issued_names(app, cert):
    return set(approval_names.object_names(cert))


@pytest.fixture
def protected(app):
    """Puts a policy over `*.prod.test` on a CA; yields a function returning its id."""
    from contextlib import ExitStack
    from tests.protocol_approval_support import approval_policy
    with ExitStack() as stack:
        def write(ca_id):
            pid = stack.enter_context(approval_policy(app, ca_id, f'names-issued-{_tag()}', operations=['issuance', 'renewal']))
            with app.app_context():
                db.session.get(CertificatePolicy, pid).rules = json.dumps({'san_restrictions': {'dns_pattern': '*.prod.test'}})
                db.session.commit()
            return pid
        yield write


def test_an_est_renewal_without_san_is_judged_by_the_names_it_keeps(app, client, est_config, protected, auth_client):  # noqa: F811
    from cryptography.hazmat.primitives import serialization
    from tests.test_est_rfc7030_conformance import _issued
    with app.app_context():
        _set_config('est_enabled', 'true')
        ca_id = CA.query.filter_by(refid=est_config['refid']).one().id
    csr, _ = _make_csr('est-kept', san_names=('db.prod.test', 'www.sandbox.test'))
    leaf = _issued(_post_csr(client, 'simpleenroll', csr, headers=_basic_auth()))
    pid = protected(ca_id)
    again, _ = _make_csr('est-kept')
    pem = leaf.public_bytes(serialization.Encoding.PEM).decode()
    assert _post_csr(client, 'simplereenroll', again, client_cert_pem=pem).status_code == 202
    (approval_id, _s, _d, _c), = requests_of(app, pid)
    summary = _summary(auth_client, approval_id)['request_summary']
    assert summary['names'] == ['CN:est-kept', 'DNS:db.prod.test', 'DNS:www.sandbox.test']
    assert summary['trigger_names'] == ['DNS:db.prod.test']
    approve(auth_client, approval_id)
    renewed = _issued(_post_csr(client, 'simplereenroll', again, client_cert_pem=pem))
    assert _issued_names(app, renewed) == set(summary['names'])


def test_a_wstep_renewal_without_san_is_judged_by_the_names_it_keeps(app, client, wstep_config, protected, auth_client):  # noqa: F811
    from cryptography.hazmat.primitives.asymmetric import rsa
    from services.ca_service import CAService
    from tests.test_protocol_approval_wstep import _issued_cert_from_rstr, _pending, _query_rst
    from tests.test_wstep_renew_tls import _cmc_renewal, _post, _rst
    old_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = _directory('wstep-kept')
    with app.app_context():
        pem, _serial = CAService.sign_csr_from_crypto(
            ca=db.session.get(CA, wstep_config['id']), csr=_csr(old_key, subject), validity_days=30, source='wstep',
            override_san=[x509.DNSName('db.prod.test'), x509.DNSName('www.sandbox.test')])
    old = x509.load_pem_x509_certificate(pem.encode())
    pid = protected(wstep_config['id'])
    bare = _csr(rsa.generate_private_key(public_exponent=65537, key_size=2048), subject)
    request_id = _pending(_post(client, _rst(_cmc_renewal(bare, [(old_key, old)])), tls_cert=old))
    (approval_id, _s, _d, _c), = requests_of(app, pid)
    summary = _summary(auth_client, approval_id)['request_summary']
    assert summary['names'] == ['CN:wstep-kept', 'DNS:db.prod.test', 'DNS:www.sandbox.test']
    approve(auth_client, approval_id)
    renewed = _issued_cert_from_rstr(_post(client, _query_rst(request_id), tls_cert=old).data)
    assert _issued_names(app, renewed) == set(summary['names'])


@pytest.mark.parametrize('protocol', ['est', 'acme', 'wstep'])
def test_the_names_the_signature_adds_are_shown(app, scoped_ca, key, protocol):
    """A CN that is a host name becomes a DNS name, a request without subject takes its first SAN as CN."""
    ca_id, pid = scoped_ca
    bare = (x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).add_extension(
        x509.SubjectAlternativeName([x509.DNSName('db.prod.test')]), critical=True).sign(key, hashes.SHA256()))
    with app.test_request_context():
        ca = db.session.get(CA, ca_id)
        for csr in (_csr(key, _directory('db.prod.test')), bare):
            _asked(protocol, app, ca, csr, csr.subject)
        rows = ApprovalRequest.query.filter_by(policy_id=pid).order_by(ApprovalRequest.id).all()
        assert [r.to_dict()['request_summary']['names'] for r in rows] == [['CN:db.prod.test', 'DNS:db.prod.test']] * 2


# --- each name judged apart

def _of_form(cn, sans):
    return {'cn': cn, 'san_list': sans}


@pytest.mark.parametrize('names', [_of_form('bob.sandbox.test', ['db.prod.test']), _of_form('db.prod.test', ['bob.sandbox.test']),
                                   _of_form('Bob', ['bob.sandbox.test', 'db.prod.test'])])
def test_a_laxer_name_never_replaces_the_stricter_approval(app, lax, groups, names):  # noqa: F811
    ca_id, pid, write = lax
    write({'min_approvers': 2}, {})
    with app.app_context():
        assert PolicyEvaluationService.check_approval_required(ca_id, **names).id == pid
    write({'min_approvers': 2, 'approval_group_id': groups[0]}, {'approval_group_id': groups[1]})
    with app.app_context(), pytest.raises(NamesApprovalConflict):
        PolicyEvaluationService.check_approval_required(ca_id, **names)


def test_the_first_policy_by_priority_among_those_that_cover_a_name_judges_it(app, lax):  # noqa: F811
    ca_id, pid, write = lax
    write({'min_approvers': 2, 'rules': json.dumps({'san_restrictions': {'dns_pattern': '*.sandbox.test'}})}, {})
    with app.app_context():
        assert PolicyEvaluationService.check_approval_required(ca_id, cn='bob.sandbox.test').id != pid


def _governing(*policies, names):
    made = [CertificatePolicy(name=str(i), min_approvers=votes, approval_group_id=group, rules=json.dumps(
        {'san_restrictions': {'dns_pattern': pattern}} if pattern else {})) for i, (pattern, votes, group) in enumerate(policies)]
    try:
        return made.index(PolicyEvaluationService.governing_policy(made, names[0], names[1:]))
    except NamesApprovalConflict:
        return 'refused'


PROD, SANDBOX = '*.prod.test', '*.sandbox.test'


@pytest.mark.parametrize('policies, governs', [
    ([(PROD, 1, 1), (None, 1, 2)], 0),               # two groups: the pattern governs
    ([(PROD, 1, 1), (None, 3, None)], 0),            # neither covers the other
    ([(PROD, 1, None), (None, 2, None)], 1),         # the general one asks for more
    ([(PROD, 1, None), (None, 1, 2)], 1),
    ([(PROD, 2, 1), (None, 1, None)], 0),
    ([(PROD, 1, 1), (SANDBOX, 2, 1), (None, 1, 2)], 1),
    ([(PROD, 1, 1), (SANDBOX, 1, 2), (None, 1, 1)], 'refused'),
    ([(PROD, 1, 1), (SANDBOX, 1, 2)], 'refused'),
    ([(None, 1, 2), (PROD, 5, 1)], 0)])              # first by priority, a general policy judges every name
def test_a_policy_without_a_pattern_refuses_no_request(app, policies, governs):
    with app.app_context():
        assert _governing(*policies, names=['Payroll server', 'db.prod.test', 'bob.sandbox.test']) == governs


def test_the_form_answers_a_conflict_as_such(app, lax, groups, operator):  # noqa: F811
    ca_id, _pid, write = lax
    write({'approval_group_id': groups[0]}, {'approval_group_id': groups[1]})
    r = operator.post('/api/v2/certificates', json={'cn': 'bob.sandbox.test', 'san_dns': ['db.prod.test'], 'ca_id': ca_id})
    assert r.status_code == 409 and 'different policies' in r.get_json()['message'], r.data


def test_a_thousand_names_are_judged_at_a_bounded_cost(monkeypatch):
    policies = [types.SimpleNamespace(id=i, min_approvers=1, approval_group_id=None, get_rules=lambda i=i: reads.append(i) or {
        'san_restrictions': {'dns_pattern': f'*.zone{i}.test'}}) for i in range(20)]
    reads, compared = [], []
    real = PolicyEvaluationService._dns_pattern_covers
    monkeypatch.setattr(PolicyEvaluationService, '_dns_pattern_covers',
                        staticmethod(lambda p, n: compared.append(1) or real(p, n)))
    sans = [f'h{i}.zone{i % 20}.test' for i in range(1000)]
    assert PolicyEvaluationService.governing_policy(policies, 'x.test', sans) is policies[0]
    assert len(reads) == 20 and len(compared) <= 20 * 21  # every policy found, the rest is not read
    compared.clear()
    assert PolicyEvaluationService.governing_policy(policies, None, ['a.other.test'] * 1000) is None
    assert len(compared) == 20  # a name given twice is judged once


def test_the_conflict_of_a_partner_is_not_swallowed(app, lax, groups, key):  # noqa: F811
    """A pair is revoked by one request: its partner's names bring no less than its own."""
    from services.approval_gate import queue_revocation, revocation_policy_for
    ca_id, _pid, write = lax
    write({'approval_group_id': groups[0]}, {'approval_group_id': groups[1]})
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        free, torn = (Certificate(refid=str(uuid.uuid4()), descr='x', caref=refid, crt=_stored(_cert(key, _directory(*cns))))
                      for cns in (('free.test',), ('bob.sandbox.test', 'db.prod.test')))
        db.session.add_all([free, torn])
        db.session.commit()
        with pytest.raises(PairApprovalConflict):
            queue_revocation(types.SimpleNamespace(id=None, username='one'), free, reason='superseded', partner=torn)
        assert revocation_policy_for(torn) is not None


def test_a_pair_shows_the_names_of_both(app, scoped_ca, key):  # noqa: F811
    from services.approval_gate import queue_revocation
    ca_id, pid = scoped_ca
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        rows = [Certificate(refid=str(uuid.uuid4()), descr='x', caref=refid, crt=_stored(_cert(key, _directory(cn))),
                            subject=f'CN={cn}') for cn in ('free.test', 'db.prod.test')]
        db.session.add_all(rows)
        db.session.commit()
        queue_revocation(types.SimpleNamespace(id=None, username='one'), rows[0], reason='superseded', partner=rows[1])
        summary = ApprovalRequest.query.filter_by(policy_id=pid).one().to_dict()['request_summary']
    assert summary['names'] == ['CN:free.test', 'CN:db.prod.test'] and summary['trigger_names'] == ['CN:db.prod.test']


from tests.ca_scope_b2_support import scoped  # noqa: E402,F401


@pytest.mark.parametrize('operation', ['revocation', 'renewal'])
def test_a_partner_of_another_ca_is_named_to_who_may_read_it(app, scoped_ca, key, scoped, auth_client, operation):  # noqa: F811
    """A pair may span two CAs: who decides for the first alone learns that a second certificate goes with it."""
    from services.approval_gate import queue_renewal, queue_revocation
    _ca, pid = scoped_ca
    with app.app_context():
        db.session.get(CertificatePolicy, pid).ca_id = None
        refids = [db.session.get(CA, c).refid for c in (scoped.ca1, scoped.ca2)]
        rows = [Certificate(refid=str(uuid.uuid4()), descr='x', caref=refid, crt=_stored(_cert(key, _directory(cn))),
                            subject=f'CN={cn}', serial_number=str(uuid.uuid4().int)) for cn, refid in zip(
                                ('db.prod.test', 'hidden.prod.test'), refids)]
        db.session.add_all(rows)
        db.session.commit()
        one = types.SimpleNamespace(id=None, username='one')
        _policy_, approval = (queue_revocation(one, rows[0], reason='superseded', partner=rows[1])
                              if operation == 'revocation' else queue_renewal(one, rows[0], partner=rows[1]))
        approval_id = approval.id
        assert 'hidden' not in json.dumps([approval.to_dict(), approval.naming()])
    limited = scoped.client(scoped=('read:approvals', 'write:approvals', 'read:certificates'))
    for read in (_summary(limited, approval_id),
                 next(r for r in limited.get('/api/v2/approvals').get_json()['data'] if r['id'] == approval_id)):
        assert 'hidden' not in json.dumps(read)
        assert read['request_summary']['related_certificate'] == {'names': None, 'trigger_names': []}
    summary = _summary(auth_client, approval_id)['request_summary']
    assert summary['names'] == ['CN:db.prod.test'] and summary['label'] == 'db.prod.test'
    assert summary['related_certificate'] == {'names': ['CN:hidden.prod.test'], 'trigger_names': ['CN:hidden.prod.test']}


def test_the_scheduler_reports_a_conflict_as_a_failure(app, lax, groups, key, monkeypatch):  # noqa: F811
    from services import auto_renewal_service as module
    ca_id, _pid, write = lax
    write({'approval_group_id': groups[0], 'operations': json.dumps(['renewal'])},
          {'approval_group_id': groups[1], 'operations': json.dumps(['renewal'])})
    failures = []
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        row = Certificate(refid=str(uuid.uuid4()), descr='x', caref=refid, crt=_stored(_cert(key, _directory('bob.sandbox.test', 'db.prod.test'))),
                          subject='CN=db.prod.test', serial_number='77')
        db.session.add(row)
        db.session.commit()
        service = module.AutoRenewalService
        config = {**service.get_renewal_config(), 'enabled': True}
        monkeypatch.setattr(service, 'get_renewal_config', staticmethod(lambda: config))
        monkeypatch.setattr(service, 'get_certificates_for_renewal', staticmethod(lambda: [row]))
        monkeypatch.setattr(module, 'check_renewable', lambda *a, **k: None)
        monkeypatch.setattr(service, '_log_failure', staticmethod(lambda *a: failures.append(a)))
        monkeypatch.setattr(service, 'send_summary_notification', staticmethod(lambda *a, **k: None), raising=False)
        stats = service.run_auto_renewal()
    assert stats['failed'] == 1 and stats['renewed'] == 0
    assert len(failures) == 1 and 'different policies' in failures[0][2]


# --- the protocols

REASON = 'The names of this request need approvals that cannot be combined'


@pytest.fixture
def torn(monkeypatch):
    policies = [CertificatePolicy(name='secret one'), CertificatePolicy(name='secret two')]

    def refuse(*_a, **_k):
        raise NamesApprovalConflict(policies)
    monkeypatch.setattr(PolicyEvaluationService, 'governing_policy', refuse)


def _logged(caplog):
    lines = [r for r in caplog.records if r.name == 'services.protocol_approval']
    return [(r.levelno, bool(r.exc_info)) for r in lines]


from tests.test_est_rfc7030 import _basic_auth, _make_csr, _post_csr, _set_config, est_config  # noqa: E402,F401
from tests.test_protocol_approval_acme import _held, _read as _order_of, acme_ca  # noqa: E402,F401
from tests.test_protocol_approval_scep import scep_ca  # noqa: E402,F401
from tests.test_protocol_approval_wstep import _fault, _issue_rst, wstep_config  # noqa: E402,F401


def test_est_refuses_it_for_good(app, client, est_config, torn, caplog):  # noqa: F811
    with app.app_context():
        _set_config('est_enabled', 'true')
    csr, _ = _make_csr(common_name='torn.test')
    with caplog.at_level(logging.WARNING):
        r = _post_csr(client, 'simpleenroll', csr, headers=_basic_auth())
    assert (r.status_code, r.data.decode()) == (403, REASON)
    assert _logged(caplog) == [(logging.WARNING, False)]


def test_acme_refuses_the_order_for_good(app, client, acme_ca, torn, caplog):  # noqa: F811
    with caplog.at_level(logging.WARNING):
        account, order_id, r = _held(app, client, acme_ca)
    problem = {'type': 'urn:ietf:params:acme:error:unauthorized', 'detail': REASON}
    assert r.status_code == 403 and {k: r.get_json()[k] for k in problem} == problem
    order = _order_of(client, account, order_id).get_json()
    assert order['status'] == 'invalid' and {k: order['error'][k] for k in problem} == problem
    assert _logged(caplog) == [(logging.WARNING, False)]


def test_scep_refuses_it_for_good(app, scep_ca, torn, caplog, monkeypatch):  # noqa: F811
    from services.scep.scep_service import SCEPService
    from tests.test_protocol_approval_scep import FAILURE, _client_identity, _enroll
    told = []
    real = SCEPService._create_error_response
    monkeypatch.setattr(SCEPService, '_create_error_response',
                        lambda self, info, text, **k: told.append((info, text)) or real(self, info, text, **k))
    with caplog.at_level(logging.WARNING):
        assert _enroll(app, scep_ca, _client_identity('scep torn')) == FAILURE
    assert told == [(SCEPService.FAIL_BAD_REQUEST, REASON)]
    assert _logged(caplog) == [(logging.WARNING, False)]


def test_wstep_refuses_it_for_good(client, wstep_config, torn, caplog):  # noqa: F811
    csr, _ = _make_csr(common_name='torn.test')
    with caplog.at_level(logging.WARNING):
        r = _issue_rst(client, csr)
    assert r.status_code == 400 and REASON in r.data.decode()
    assert _logged(caplog) == [(logging.WARNING, False)]

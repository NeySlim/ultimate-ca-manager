"""What an approver reads of a request is written by UCM from what will be issued: every name, CN and SAN of any
type, and those that brought the policy; nothing else of the requester's body, requests already waiting included."""
import base64
import json
from ipaddress import ip_address
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_names
from tests.approval_names_support import (
    PROD, approve, certificate_row, csr_of, held, policies_of, queued, subject, summary_of, tag, uploaded)
from tests.test_approval_fail_closed import _operator_client
from utils.upn_san import build_upn_other_name

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
KEY = ec.generate_private_key(ec.SECP256R1())
FORGED = {
    'names': ['CN:harmless.example'], 'trigger_names': ['CN:harmless.example'], 'trigger': 'auto',
    'requested_by': 'harmless', 'serial_number': 'harmless', 'reason': 'harmless', 'csr_id': 1, 'certificate_id': 1,
    'target_ca_id': 1, 'extra_san': {'san_dns': ['harmless.example']}, 'invalidity_at': '2020-01-01T00:00:00Z'}
SANS = {'san_dns': ['db.prod.test', 'www.sandbox.test'], 'san_ip': ['192.0.2.7'], 'san_email': ['ops@example.test'],
        'san_uri': ['https://example.test/a:b'], 'san_upn': ['bob@corp.test']}
SAN_ENTRIES = ['DNS:db.prod.test', 'DNS:www.sandbox.test', 'IP:192.0.2.7', 'Email:ops@example.test',
               'URI:https://example.test/a:b', 'UPN:bob@corp.test']
GENERAL_NAMES = [x509.DNSName('db.prod.test'), x509.DNSName('www.sandbox.test'), x509.IPAddress(ip_address('192.0.2.7')),
                 x509.RFC822Name('ops@example.test'), x509.UniformResourceIdentifier('https://example.test/a:b'),
                 build_upn_other_name('bob@corp.test')]


@pytest.fixture
def scene(app, create_ca):
    """``(CA id, policy id)``: a policy over ``*.prod.test`` requires one approval."""
    ca_id = create_ca(cn=f'Shown CA {tag()}')['id']
    with policies_of(app, ca_id, (PROD, 1, None)) as (pid,):
        yield ca_id, pid


@pytest.fixture
def operator(app, create_user):
    return _operator_client(app, create_user)


def _issued(app, body):
    with app.app_context():
        return set(approval_names.stored_names(db.session.get(Certificate, body['certificate']['id']).crt))


def test_the_form_s_request_shows_what_will_be_issued_whatever_the_body_claims(app, scene, operator, auth_client, monkeypatch):
    from services import policy_notifications
    ca_id, pid = scene
    said = []
    monkeypatch.setattr(policy_notifications, '_dispatch', lambda _p, _k, _r, details: said.append(details))
    with app.app_context():
        db.session.get(CertificatePolicy, pid).notify_on_violation = True
        db.session.commit()
    approval_id = queued(operator.post('/api/v2/certificates', json={
        **FORGED, **SANS, 'cn': 'bob.sandbox.test', 'ca_id': ca_id, 'email': 'bob@example.test'}))
    read = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']
    summary = read['request_summary']
    assert summary['names'] == ['CN:bob.sandbox.test', *SAN_ENTRIES, 'DNS:bob.sandbox.test', 'Email:bob@example.test']
    assert summary['trigger_names'] == ['DNS:db.prod.test'] and summary['unreadable'] is False
    assert 'harmless' not in json.dumps(read)
    for field in ('trigger', 'serial_number', 'reason', 'csr_id', 'certificate_id', 'target_ca_id', 'invalidity_at'):
        assert summary[field] is None, field
    assert summary['extra_san'] == []
    # The e-mail and the default comment: the name, the one that brought the policy, how many more
    assert read['requester_comment'] == 'Certificate request: bob.sandbox.test, db.prod.test +6'
    assert [(d['subject'], d['requester'], d['reasons']) for d in said] == [
        ('bob.sandbox.test, db.prod.test +6', read['requester_username'], [read['requester_comment']])]
    with app.app_context():
        stored = db.session.get(ApprovalRequest, approval_id).request_data
        assert set(json.loads(stored)) <= {*approval_names.CERTIFICATE_FIELDS, 'trigger_names', 'issued_terms'} and 'harmless' not in stored


@pytest.mark.parametrize('cert_type', ['server', 'client', 'combined', 'email'])
def test_the_names_shown_by_the_form_are_those_issued(app, scene, operator, auth_client, cert_type):
    approval_id = queued(operator.post('/api/v2/certificates', json={
        **SANS, 'cn': 'bob.prod.test', 'ca_id': scene[0], 'email': 'bob@example.test', 'cert_type': cert_type}))
    names = summary_of(auth_client, approval_id)['names']
    assert _issued(app, approve(auth_client, approval_id)) == set(names)


@pytest.mark.parametrize('body', [dict(san_dns='a.test,db.prod.test'), dict(san_dns=['a.test', 'db.prod.test ']),
                                  dict(san='a.test,DNS:db.prod.test'), dict(san=['db.prod.test']),
                                  dict(cn='db.prod.test', san_dns=None), dict(cn='db.prod.test', san_dns=' ,')])
def test_however_the_names_are_sent_they_are_judged_shown_and_issued(app, scene, operator, auth_client, body):
    approval_id = queued(operator.post('/api/v2/certificates', json={'cn': 'a.test', 'ca_id': scene[0], **body}))
    summary = summary_of(auth_client, approval_id)
    assert 'DNS:db.prod.test' in summary['trigger_names']
    assert _issued(app, approve(auth_client, approval_id)) == set(summary['names'])


def _dns_refused(app):
    """A template that allows addresses only: the DNS name a CN implies is not issued."""
    with app.app_context():
        row = CertificateTemplate(name=f'shown-{tag()}', template_type='custom', key_type='EC-P256', validity_days=30,
                                  digest='sha256', is_active=True, enforce_san_types=True,
                                  extensions_template=json.dumps({'san_types': ['ip', 'email']}))
        db.session.add(row)
        db.session.commit()
        return row.id


CSRS = {
    'cn': (subject('db.prod.test'), (), {}),
    'two cns': (subject('db.prod.test', 'bob.sandbox.test'), (), {}),
    'every san': (subject('db.prod.test'), GENERAL_NAMES, {}),
    'no subject': (subject(), [x509.DNSName('db.prod.test')], {}),
    'address of the subject': (subject('db.prod.test', EMAIL_ADDRESS='a@prod.test'), [x509.DNSName('www.prod.test')], {}),
    'names added': (subject('Bob'), (), {'san_dns': ['db.prod.test'], 'san_ip': ['192.0.2.8']}),
    'client': (subject('db.prod.test'), (), {'cert_type': 'client'}),
    'person': (subject('db.prod.test'), (), {'cert_type': 'email', 'san_email': ['a@prod.test']}),
    'template': (subject('db.prod.test'), (), {'template': True}),
}


@pytest.mark.parametrize('name, sans, body', CSRS.values(), ids=CSRS)
def test_the_names_shown_of_a_csr_are_those_issued(app, scene, operator, auth_client, name, sans, body):
    body = dict(body)
    if body.pop('template', False):
        body['template_id'] = _dns_refused(app)
    csr_id = uploaded(auth_client, csr_of(KEY, name, sans))
    approval_id = queued(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': scene[0], 'validity_days': 30, **body}))
    summary = summary_of(auth_client, approval_id)
    assert summary['trigger_names'], summary
    assert _issued(app, approve(auth_client, approval_id)) == set(summary['names'])


@pytest.mark.parametrize('operation', ['renew', 'revoke'])
def test_a_renewal_and_a_revocation_show_the_names_of_the_certificate(app, scene, operator, auth_client, operation):
    r = auth_client.post('/api/v2/certificates', json={**SANS, 'cn': 'bob.sandbox.test', 'ca_id': scene[0]})
    cert_id = r.get_json()['data']['id']
    approval_id = queued(operator.post(f'/api/v2/certificates/{cert_id}/{operation}', json={'reason': 'superseded'}))
    summary = summary_of(auth_client, approval_id)
    assert set(summary['names']) == {'CN:bob.sandbox.test', *SAN_ENTRIES, 'DNS:bob.sandbox.test'}
    assert summary['trigger_names'] == ['DNS:db.prod.test'] and summary['certificate_id'] == cert_id


@pytest.mark.parametrize('operation', ['revocation', 'renewal'])
def test_a_pair_shows_the_names_of_both(app, scene, operation):
    from services.approval_gate import queue_renewal, queue_revocation
    ca_id, pid = scene
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        rows = [certificate_row(KEY, subject(cn), ca_refid=refid) for cn in ('free.test', 'db.prod.test')]
        db.session.add_all(rows)
        db.session.commit()
        user = SimpleNamespace(id=None, role='operator')
        if operation == 'revocation':
            queue_revocation(user, rows[0], reason='superseded', partner=rows[1])
        else:
            queue_renewal(user, rows[0], partner=rows[1])
        summary = ApprovalRequest.query.filter_by(policy_id=pid).one().to_dict()['request_summary']
    assert summary['names'] == ['CN:free.test', 'CN:db.prod.test'] and summary['trigger_names'] == ['CN:db.prod.test']


# --- requests already waiting

def _waiting(app, scene, request_type='certificate', raw=None, **data):
    ca_id, pid = scene
    with app.app_context():
        row = ApprovalRequest(request_type=request_type, policy_id=pid, status='pending', required_approvals=1,
                              requester_id=None, requester_comment='x',
                              request_data=raw if raw is not None else json.dumps({'ca_id': ca_id, **data}))
        db.session.add(row)
        db.session.commit()
        return row.id


def test_a_request_already_waiting_loses_its_claims_and_can_still_be_approved(app, scene, auth_client):
    approval_id = _waiting(app, scene, **FORGED, cn='bob.sandbox.test', san_dns=['db.prod.test'], san_ip=None, organization=None,
                           cert_type='server', validity_days=30)
    read = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']
    assert read['request_summary']['names'] == ['CN:bob.sandbox.test', 'DNS:db.prod.test', 'DNS:bob.sandbox.test']
    assert 'harmless' not in json.dumps(read) and read['requester_username'] is None
    body = approve(auth_client, approval_id)
    assert _issued(app, body) == set(read['request_summary']['names']) and 'harmless' not in json.dumps(body)


def test_a_template_id_kept_as_a_text_binds_the_limits_at_the_approval(app, scene, auth_client):
    with app.app_context():
        row = CertificateTemplate(name=f'shown-{tag()}', template_type='custom', key_type='EC-P256', validity_days=30,
                                  digest='sha256', is_active=True, extensions_template='{}')
        db.session.add(row)
        db.session.commit()
        template_id = row.id
    with policies_of(app, scene[0], (None, 1, None), template_id=template_id, requires_approval=False,
                     rules=json.dumps({'allowed_key_types': ['RSA-4096']})):
        approval_id = _waiting(app, scene, cn='db.prod.test', template_id=str(template_id), validity_days=30)
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
        assert r['certificate_issued'] is False and 'RSA-4096' in r['issue_error'], r


def test_requests_waiting_without_their_names_read_them_from_what_they_act_on(app, scene, auth_client):
    name = subject('bob.sandbox.test', 'db.prod.test')
    both = ['CN:bob.sandbox.test', 'CN:db.prod.test']
    csr_id = uploaded(auth_client, csr_of(KEY, name))
    with app.app_context():
        row = certificate_row(KEY, name)
        db.session.add(row)
        db.session.commit()
        cert_id = row.id
        for request_type, data, names in (
                ('csr', {'csr_id': csr_id, 'extra_san': {'san_dns': ['more.test']}}, [*both, 'DNS:more.test']),
                ('renewal', {'certificate_id': cert_id}, both), ('revocation', {'certificate_id': cert_id}, both),
                ('revocation', {'certificate_id': 0, 'cn': 'gone'}, ['CN:gone']),
                ('ca_revocation', {'cn': 'x', 'target_ca_id': scene[0]}, [f'CN:{db.session.get(CA, scene[0]).common_name}'])):
            assert approval_names.of_request(request_type, data)[0] == names, request_type
    approval_id = _waiting(app, scene, 'csr', csr_id=csr_id, cn='bob.sandbox.test', validity_days=30)
    assert summary_of(auth_client, approval_id)['names'] == both
    approve(auth_client, approval_id)


@pytest.mark.parametrize('waiting', [dict(raw='{'), dict(raw='[]'), dict(request_type='csr', cn='a.test')])
def test_what_cannot_be_read_is_told_so_and_never_approved(app, scene, auth_client, waiting):
    waiting = dict(waiting)
    if 'cn' in waiting:  # a stored request that does not parse is not taken for one of a single name
        waiting['csr_id'] = uploaded(auth_client, csr_of(KEY, subject('a.test')))
        with app.app_context():
            db.session.get(Certificate, waiting['csr_id']).csr = base64.b64encode(b'not a request').decode()
            db.session.commit()
    approval_id = _waiting(app, scene, **waiting)
    summary = summary_of(auth_client, approval_id)
    assert summary['unreadable'] is True and summary['names'] == (['CN:a.test'] if 'cn' in waiting else [])
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={})
    assert r.status_code == 409 and 'cannot be read' in r.get_json()['message'], r.data
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        assert row.status == 'pending' and row.get_approvals() == []
    assert auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'no'}).status_code == 200


# --- what is stored, and what is shown of it

@pytest.mark.parametrize('body', [
    {'cn': {'a': 1}}, {'cn': ['a.prod.test']}, {'organization': ['x']}, {'email': {'a': 1}}, {'cert_type': {'a': 1}},
    {'template_id': {'a': 1}}, {'key_type': ['RSA']}, {'curve': 3}, {'san_dns': {'a': 1}}, {'san_dns': [{'a': 1}]}, {'san_uri': [7]}])
def test_the_form_refuses_a_value_that_is_not_of_its_type(app, scene, operator, body):
    r = operator.post('/api/v2/certificates', json={'cn': 'bob.prod.test', 'ca_id': scene[0], **body})
    assert r.status_code == 400, r.data
    assert held(app, [scene[1]]) == [0]


@pytest.mark.parametrize('hidden', ['\u202e', '\u3164', '\u200b', '\n'])
def test_no_name_shown_hides_a_character(app, hidden):
    row = ApprovalRequest(request_type='certificate', request_data=json.dumps({'cn': f'a{hidden}b', 'san_dns': [f'c{hidden}']}))
    with app.app_context():
        summary = row.to_dict()['request_summary']
    assert summary['cn'] == 'a\ufffdb' and summary['names'] == ['CN:a\ufffdb', 'DNS:c\ufffd']


@pytest.mark.parametrize('names, covered, text', [
    (['CN:a.test'], [], 'a.test'), (['CN:a.test', 'DNS:A.test'], ['DNS:A.test'], 'a.test'),
    (['CN:a.test', 'DNS:b.test'], [], 'a.test +1'), (['CN:a.test', 'DNS:b.test'], ['DNS:b.test'], 'a.test, b.test'),
    (['CN:a.test', *(f'DNS:n{i}.test' for i in range(1000))], ['DNS:n700.test'], 'a.test, n700.test +999')])
def test_the_e_mail_always_names_what_brought_the_policy(names, covered, text):
    assert approval_names.label('a.test', names, covered) == text

"""The terms an approver reads are those issued: a template changed since is told, a vote given on other terms
no longer counts, a decided request keeps the terms of its decision; protocols and renewals included."""
import json
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID as E

from models import CA, Certificate, CertificateTemplate, db
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_terms
from tests.protocol_approval_support import approval_policy, requests_of
from tests.test_approval_on_sign_and_renew import _cert_row, _policy
from tests.test_approval_terms import (  # noqa: F401
    CA_ASKED, _approved, _certificate, _csr_pem, _held, _read, _signed, _template, _templates_removed,
    assert_all_told, held_ca, operator)
from tests.test_est_rfc7030 import _basic_auth, _make_csr, _multipart_parts, _post_csr, _set_config, est_config  # noqa: F401
from tests.test_protocol_approval_acme import _ACCOUNTS, acme_ca  # noqa: F401
from tests.test_protocol_approval_acme import _held as _order_held
from tests.test_protocol_approval_scep import scep_ca  # noqa: F401
from tests.test_protocol_approval_scep import _enroll as _scep_enroll
from tests.test_restore_held_database import busy_app  # noqa: F401
from tests.test_scep_rfc8894_operations import _client_identity
from tests.test_wstep_issue import wstep_config  # noqa: F401
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
CHANGED = 'urn:ucm:problem:approval-terms-changed'


def _give(app, template_id, *ekus, **over):
    with app.app_context():
        row = db.session.get(CertificateTemplate, template_id)
        if ekus:
            row.extensions_template = json.dumps({'key_usage': ['digitalSignature'], 'extended_key_usage': list(ekus)})
        for field, value in over.items():
            setattr(row, field, value)
        db.session.commit()


def _form(operator, ca, template_id, **body):
    return _held(operator.post('/api/v2/certificates', json={
        'cn': 'changes.terms.test', 'ca_id': ca['id'], 'template_id': template_id, **body}))


def _approve(client, approval_id, **body):
    return client.post(f'/api/v2/approvals/{approval_id}/approve', json=body)


def _names(summary):
    return [e['name'] for e in summary['terms']['extended_key_usage']]


@pytest.fixture
def second_approver(app, create_user):
    user = create_user(role='admin')
    client = app.test_client()
    assert client.post('/api/v2/auth/login', json={
        'username': user['username'], 'password': 'TestPass123!'}).status_code == 200
    return client


def test_a_template_changed_since_is_told_and_approved_only_once_read(app, auth_client, operator, held_ca):
    template_id = _template(app, extensions_template=json.dumps({'extended_key_usage': ['serverAuth']}))
    approval_id = _form(operator, held_ca, template_id)
    before = _read(auth_client, approval_id)['request_summary']
    assert before['terms_changed'] == [] and _names(before) == ['serverAuth']

    _give(app, template_id, 'serverAuth', 'OCSPSigning')
    for body in ({}, {'terms_digest': before['terms']['digest']}):
        r = _approve(auth_client, approval_id, **body)
        assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
        assert r.get_json()['details']['changes'] == ['extended_key_usage', 'ocsp_nocheck']
    now = _read(auth_client, approval_id)
    assert now['status'] == 'pending' and now['approvals'] == []
    summary = now['request_summary']
    assert summary['terms_changed'] == ['extended_key_usage', 'ocsp_nocheck']
    assert _names(summary) == ['serverAuth', 'OCSPSigning'] and summary['terms']['ocsp_nocheck'] is True
    certificate = _certificate(app, _approved(auth_client, approval_id, terms_digest=summary['terms']['digest']))
    assert_all_told(app, held_ca, certificate, summary)

    # Decided: the terms and the name of the template of that day, whatever it becomes
    _give(app, template_id, 'clientAuth', name=f'renamed-{template_id}')
    decided = _read(auth_client, approval_id)['request_summary']
    assert _names(decided) == ['serverAuth', 'OCSPSigning'] and decided['template_name'] == summary['template_name']
    listed = auth_client.get('/api/v2/approvals?status=all').get_json()['data']
    row = next(r for r in listed if r['id'] == approval_id)['request_summary']
    assert _names(row) == ['serverAuth', 'OCSPSigning'] and row['template_name'] == summary['template_name']


def test_a_rejected_request_keeps_the_terms_refused(app, auth_client, operator, held_ca):
    template_id = _template(app)
    approval_id = _form(operator, held_ca, template_id)
    _give(app, template_id, 'serverAuth')
    assert auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'not this'}).status_code == 200
    _give(app, template_id, 'clientAuth')
    assert _names(_read(auth_client, approval_id)['request_summary']) == ['serverAuth']


def test_a_vote_on_other_terms_no_longer_counts(app, auth_client, second_approver, operator, held_ca):
    with app.app_context():
        CertificatePolicy.query.filter_by(ca_id=held_ca['id']).update({'min_approvers': 2})
        db.session.commit()
    template_id = _template(app)
    approval_id = _form(operator, held_ca, template_id)
    r = _approve(auth_client, approval_id)
    assert r.status_code == 200 and r.get_json()['data']['status'] == 'pending', r.data
    assert _approve(auth_client, approval_id).status_code == 409
    assert _read(auth_client, approval_id)['decision_rights']['approve'] == 'already_voted'

    _give(app, template_id, 'serverAuth', 'OCSPSigning')
    now = _read(second_approver, approval_id)['request_summary']['terms']['digest']
    r = _approve(second_approver, approval_id, terms_digest=now)
    data = r.get_json()['data']
    assert r.status_code == 200 and data['status'] == 'pending' and data['certificate_id'] is None, data
    assert [bool(v.get('outdated')) for v in data['approvals']] == [True, False]
    # The first approver reads the new terms, and votes again
    assert _read(auth_client, approval_id)['decision_rights']['approve'] is None
    _approved(auth_client, approval_id, terms_digest=now)


def test_a_change_between_the_reading_and_the_signature_signs_nothing(app, auth_client, operator, held_ca, monkeypatch):
    template_id = _template(app)
    approval_id = _form(operator, held_ca, template_id)
    from api.v2 import policies
    issue = policies._issue_approved_certificate

    def changed_meanwhile(approval):
        from utils.signature_watch import rehearsing
        if not rehearsing():
            row = db.session.get(CertificateTemplate, template_id)
            row.extensions_template = json.dumps({'extended_key_usage': ['OCSPSigning']})
        return issue(approval)
    monkeypatch.setattr(policies, '_issue_approved_certificate', changed_meanwhile)
    r = _approve(auth_client, approval_id)
    assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
    monkeypatch.undo()
    now = _read(auth_client, approval_id)
    assert now['status'] == 'pending' and now['approvals'] == [] and now['certificate_id'] is None
    with app.app_context():
        assert Certificate.query.filter_by(template_id=template_id).count() == 0


def test_terms_that_could_not_be_told_are_not_signed(app, auth_client, operator, held_ca, monkeypatch):
    approval_id = _form(operator, held_ca, _template(app))
    monkeypatch.setattr(approval_terms, 'rehearse', lambda _a: approval_terms.Outcome(error='The directory does not answer'))
    r = _approve(auth_client, approval_id)
    assert r.status_code == 409 and 'The directory does not answer' in r.get_json()['message'], r.data
    monkeypatch.undo()
    _approved(auth_client, approval_id)


def test_reading_a_request_writes_nothing_and_signs_nothing(app, auth_client, operator, held_ca):
    from models.generated_key import GeneratedKeyRecord
    approval_id = _form(operator, held_ca, _template(app))
    with app.app_context():
        before = [m.query.count() for m in (Certificate, GeneratedKeyRecord, CA)]
        stored = db.session.get(ApprovalRequest, approval_id).request_data
    for _ in range(2):
        assert _read(auth_client, approval_id)['request_summary']['terms']
    with app.app_context():
        assert [m.query.count() for m in (Certificate, GeneratedKeyRecord, CA)] == before
        assert db.session.get(ApprovalRequest, approval_id).request_data == stored


def test_an_issuance_that_writes_before_it_signs_leaves_nothing_when_read(app, auth_client, operator, held_ca, monkeypatch):
    from api.v2 import policies
    approval_id = _form(operator, held_ca, _template(app))

    def written_first(approval):
        approval.requester_comment = 'written'
        db.session.commit()
    monkeypatch.setattr(policies, '_issue_approved_certificate', written_first)
    assert _read(auth_client, approval_id)['request_summary']['terms_error'] is None
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).requester_comment != 'written'


def test_a_template_that_does_not_read_says_why_and_the_request_waits(app, auth_client, operator, held_ca):
    template_id = _template(app)
    approval_id = _form(operator, held_ca, template_id)
    _give(app, template_id, custom_extensions=json.dumps([{'oid': 'x'}]))
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['terms'] is None and 'holds invalid custom extensions' in summary['terms_error']
    r = _approve(auth_client, approval_id)
    assert r.status_code == 200 and 'invalid custom extensions' in r.get_json()['data']['issue_error']
    assert r.get_json()['data']['status'] == 'pending'
    _give(app, template_id, custom_extensions=None)
    summary = _read(auth_client, approval_id)['request_summary']
    _approved(auth_client, approval_id, terms_digest=summary['terms']['digest'])


def _as_before(app, approval_id, **over):
    """The stored request as 3.13 left it."""
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        data = json.loads(row.request_data)
        data.pop(approval_terms.STORED)
        row.request_data = json.dumps({**data, **over})
        db.session.commit()


def test_a_request_held_before_is_told_and_still_approved(app, auth_client, second_approver, operator, held_ca):
    with app.app_context():
        CertificatePolicy.query.filter_by(ca_id=held_ca['id']).update({'min_approvers': 2})
        db.session.commit()
    approval_id = _form(operator, held_ca, _template(app))
    _as_before(app, approval_id)
    with app.app_context():  # a vote of 3.13 says nothing of the terms: it stands
        row = db.session.get(ApprovalRequest, approval_id)
        row.approvals = json.dumps([{'user_id': 99999, 'username': 'before', 'action': 'approve', 'comment': None,
                                     'timestamp': '2026-12-01T00:00:00Z'}])
        db.session.commit()
    listed = auth_client.get('/api/v2/approvals').get_json()['data']
    assert next(r for r in listed if r['id'] == approval_id)['request_summary']['terms'] is None
    assert 'timeStamping' in _names(_read(auth_client, approval_id)['request_summary'])
    _approved(second_approver, approval_id)


@pytest.mark.parametrize('days', [float('nan'), float('inf')])
def test_a_duration_that_is_no_number_leaves_the_list_readable(app, auth_client, operator, held_ca, days):
    approval_id = _form(operator, held_ca, _template(app))
    _as_before(app, approval_id, validity_days=days)
    for url in ('/api/v2/approvals', f'/api/v2/approvals/{approval_id}'):
        text = auth_client.get(url).get_data(as_text=True)
        assert 'NaN' not in text and 'Infinity' not in text
    assert _read(auth_client, approval_id)['request_summary']['validity_days'] is None


def test_a_hundred_requests_are_listed_in_a_few_queries(app, auth_client, operator, held_ca):
    from sqlalchemy import event
    first = _form(operator, held_ca, _template(app))

    def queries():
        seen = []

        def count(*args):
            seen.append(args[2])
        with app.app_context():
            engine = db.engine
        event.listen(engine, 'before_cursor_execute', count)
        try:
            assert auth_client.get('/api/v2/approvals').status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', count)
        return len(seen)
    alone = queries()
    ids = [_template(app) for _ in range(10)]
    with app.app_context():
        row = db.session.get(ApprovalRequest, first)
        policies = [CertificatePolicy(name=f'list-{t}', policy_type='issuance', ca_id=held_ca['id'], is_active=False)
                    for t in ids]
        db.session.add_all(policies)
        db.session.flush()
        for n in range(100):
            data = json.loads(row.request_data)
            data['template_id'] = ids[n % 10]
            db.session.add(ApprovalRequest(
                request_type='certificate', ca_id=row.ca_id, policy_id=policies[n % 10].id, requester_id=row.requester_id,
                request_data=json.dumps(data), created_at=row.created_at, expires_at=row.expires_at))
        db.session.commit()
    assert queries() <= alone + 3


def test_a_ca_is_told_with_its_limits(app, auth_client, operator, held_ca):
    approval_id = _signed(operator, held_ca, _csr_pem('Sub CA', *CA_ASKED), cert_type='intermediate_ca')
    terms = _read(auth_client, approval_id)['request_summary']['terms']
    assert terms['kind'] == 'ca' and terms['path_length'] == 1
    # Asked for with nonRepudiation: not the usage of a CA
    assert terms['key_usage_as_usual'] is False and 'nonRepudiation' in terms['key_usage']
    assert terms['name_constraints'] == {'permitted': ['DNS:corp.test'], 'excluded': []}
    assert terms['crl_distribution_points'] == ['http://their.test/x.crl']
    assert terms['policies'][0]['cps'] == ['https://their.test/cps']
    # What its line does not say whole is shown by its value too
    assert '2.5.29.32' in [e['oid'] for e in terms['extensions']]
    plain = _signed(operator, held_ca, _csr_pem('Plain CA'), cert_type='intermediate_ca')
    terms = _read(auth_client, plain)['request_summary']['terms']
    assert terms['kind'] == 'ca' and terms['path_length'] == 0 and terms['extensions'] == []
    assert terms['key_usage_as_usual'] is True


def test_the_requests_closed_together_show_what_was_issued(app, auth_client, create_user, operator, held_ca):
    from tests.test_approval_on_sign_and_renew import _operator
    from tests.test_approval_terms import _uploaded
    csr_id = _uploaded(operator, _csr_pem('twice.terms.test'))
    other = _operator(app, create_user)
    server = _held(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': held_ca['id'], 'validity_days': 30}))
    ca = _held(other.post(f'/api/v2/csrs/{csr_id}/sign', json={
        'ca_id': held_ca['id'], 'validity_days': 30, 'cert_type': 'intermediate_ca'}))
    _approved(auth_client, ca)
    closed = _read(auth_client, server)
    assert closed['status'] == 'approved' and closed['request_summary']['terms']['kind'] == 'ca'


# --- notifications

@pytest.mark.parametrize('kind, said', [
    ('intermediate_ca', ['Issues an intermediate CA certificate', 'Sensitive usages: OCSPSigning']),
    ('server', ['Sensitive usages: codeSigning, OCSPSigning'])])
def test_the_message_to_the_approvers_warns(app, operator, held_ca, monkeypatch, kind, said):
    from services import policy_notifications
    sent = []
    monkeypatch.setattr(policy_notifications, '_dispatch', lambda policy_id, k, _r, details: sent.append(
        (details, policy_notifications._render(db.session.get(CertificatePolicy, policy_id), k, details)[1])))
    with app.app_context():
        CertificatePolicy.query.filter_by(ca_id=held_ca['id']).update({'notify_on_violation': True})
        db.session.commit()
    asked = CA_ASKED if kind == 'intermediate_ca' else [
        (x509.ExtendedKeyUsage([E.SERVER_AUTH, E.CODE_SIGNING, E.OCSP_SIGNING]), False)]
    _signed(operator, held_ca, _csr_pem('warn.terms.test', *asked), cert_type=kind)
    (details, body), = sent
    assert details['warnings'] == said and all(text in body for text in said)
    _signed(operator, held_ca, _csr_pem('plain.terms.test'))
    assert sent[1][0]['warnings'] == [] and 'Attention' not in sent[1][1]


# --- renewals

def test_a_renewal_says_that_it_changes_nothing_or_what(app, auth_client, operator, create_ca):
    ca = create_ca(cn='Terms renewal CA')
    cert_id = _cert_row(app, ca['id'], 'renewal.terms.test')
    with approval_policy(app, ca['id'], 'terms-renewal', ['renewal']):
        approval_id = _held(operator.post(f'/api/v2/certificates/{cert_id}/renew', json={}))
        summary = _read(auth_client, approval_id)['request_summary']
        assert summary['terms_error'] is None and summary['terms']['renewal_changes'] == []
        template_id = _template(app)
        with app.app_context():
            db.session.get(Certificate, cert_id).template_id = template_id
            db.session.commit()
        now = _read(auth_client, approval_id)['request_summary']
        assert now['terms']['renewal_changes'] == ['extensions'] and now['terms_changed'] == ['extensions']
        assert _approve(auth_client, approval_id).status_code == 409
        issued = _approved(auth_client, approval_id, terms_digest=now['terms']['digest'])
        assert '1.3.6.1.4.1.99999.8' in {
            e.oid.dotted_string for e in _certificate(app, issued).extensions}


# --- protocols: the terms before the decision, against the certificate it gives

def _decide(app, auth_client, ca, pid, request_type):
    (approval_id, _s, data, _c), = requests_of(app, pid, request_type)
    assert data[approval_terms.STORED]['digest']  # read when the request was made
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['terms_error'] is None and summary['terms_changed'] == [], summary
    issued = _approved(auth_client, approval_id, terms_digest=summary['terms']['digest'])
    certificate = _certificate(app, issued)
    assert_all_told(app, ca, certificate, summary)
    assert sorted(summary['terms']['names']) == sorted(summary['names'])
    return certificate, summary


def test_an_est_request_and_its_renewal_are_told(app, client, auth_client, est_config):
    with app.app_context():
        _set_config('est_enabled', 'true')
    with approval_policy(app, est_config['id'], 'terms-est') as pid:
        csr, key = _make_csr(common_name='est.terms.test', san_names=['est.terms.test'])
        assert _post_csr(client, 'simpleenroll', csr, headers=_basic_auth()).status_code == 202
        leaf, _ = _decide(app, auth_client, est_config, pid, 'est_enroll')
    renewal = x509.CertificateSigningRequestBuilder().subject_name(leaf.subject).sign(key, hashes.SHA256())
    with approval_policy(app, est_config['id'], 'terms-est-renewal') as pid:
        assert _post_csr(client, 'simplereenroll', renewal, client_cert_pem=leaf.public_bytes(
            serialization.Encoding.PEM).decode()).status_code == 202
        _decide(app, auth_client, est_config, pid, 'est_enroll')


def test_a_server_key_generation_gives_what_was_approved_or_nothing(app, client, auth_client, est_config):
    with app.app_context():
        _set_config('est_enabled', 'true')
    for changed in (False, True):
        with approval_policy(app, est_config['id'], f'terms-keygen-{changed}') as pid:
            csr, _ = _make_csr(common_name=f'keygen-{changed}.terms.test'.lower())
            assert _post_csr(client, 'serverkeygen', csr, headers=_basic_auth()).status_code == 202
            (approval_id, *_), = requests_of(app, pid, 'est_enroll')
            terms = _read(auth_client, approval_id)['request_summary']['terms']
            assert terms['kind'] == 'leaf' and terms['key_type']
            assert _approve(auth_client, approval_id).get_json()['data']['deferred'] is True
            if changed:
                with app.app_context():
                    policy = db.session.get(CertificatePolicy, pid)
                    policy.set_rules({'max_validity_days': 7})
                    db.session.commit()
            response = _post_csr(client, 'serverkeygen', csr, headers=_basic_auth())
            if changed:
                assert response.status_code == 403, response.data
                assert requests_of(app, pid, 'est_enroll')[0][1] == 'rejected'
            else:
                assert response.status_code == 200 and len(_multipart_parts(response)) == 2


def test_a_scep_request_is_told(app, auth_client, scep_ca):
    with approval_policy(app, scep_ca, 'terms-scep') as pid:
        assert _scep_enroll(app, scep_ca, _client_identity('scep terms')) == '3'
        _decide(app, auth_client, {'id': scep_ca}, pid, 'scep_request')


@pytest.mark.parametrize('dated', [False, True])
def test_an_acme_order_is_told_its_end_date_too(app, client, auth_client, acme_ca, dated):
    from models.acme_models import AcmeOrder
    from utils.datetime_utils import utc_now
    with approval_policy(app, acme_ca[0], f'terms-acme-{dated}') as pid:
        _account, order_id, r = _order_held(app, client, acme_ca)
        assert r.get_json()['status'] == 'processing'
        if dated:
            with app.app_context():
                AcmeOrder.query.filter_by(order_id=order_id).update(
                    {'not_after': (utc_now() + timedelta(days=20)).replace(microsecond=0)})
                db.session.commit()
            (approval_id, *_), = requests_of(app, pid, 'acme_order')
            first = _read(auth_client, approval_id)['request_summary']
            assert first['terms']['fixed_end'] is True and first['terms_changed'] == ['validity']
            issued = _approved(auth_client, approval_id, terms_digest=first['terms']['digest'])
            assert _certificate(app, issued).not_valid_after_utc.isoformat()[:19] == first['terms']['not_after'][:19]
        else:
            _decide(app, auth_client, {'id': acme_ca[0]}, pid, 'acme_order')


def test_a_windows_request_is_told(app, client, auth_client, wstep_config):
    from tests.test_protocol_approval_wstep import _issue_rst
    with approval_policy(app, wstep_config['id'], 'terms-wstep') as pid:
        csr, _ = _make_csr(common_name='wstep.terms.test')
        assert _issue_rst(client, csr).status_code == 200
        _decide(app, auth_client, wstep_config, pid, 'wstep_request')


def test_the_scep_queue_refuses_a_request_whose_terms_changed(app, auth_client, scep_ca):
    from tests.test_protocol_approval_scep import _scep_row
    with approval_policy(app, scep_ca, 'terms-scep-queue') as pid:
        assert _scep_enroll(app, scep_ca, _client_identity('scep queue terms')) == '3'
        with app.app_context():
            policy = db.session.get(CertificatePolicy, pid)
            policy.set_rules({'max_validity_days': 7})
            db.session.commit()
        r = auth_client.post(f'/api/v2/scep/{_scep_row(app, scep_ca)[0]}/approve', json={})
        assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data


# --- a database held by another writer

@pytest.mark.parametrize('decision', ['approve', 'reject'])
def test_a_decision_that_meets_another_writer_is_to_be_tried_again(busy_app, monkeypatch, decision):  # noqa: F811
    from tests.test_restore_held_database import _admin_user, _client, writing
    from utils import sqlite_wait
    app, path = busy_app
    monkeypatch.setattr(sqlite_wait, 'WEB_LOCK_WAIT_SECONDS', 0.3)
    admin = _client(app, _admin_user(app)['username'])
    requester = _client(app, _admin_user(app)['username'])
    ca = requester.post('/api/v2/cas', json={'type': 'root', 'commonName': 'Held approvals Root', 'keyAlgo': 'RSA',
                                             'keySize': 2048, 'validityYears': 5}).get_json()['data']
    _policy(app, ca['id'], 'held-approvals')
    csr_id = requester.post('/api/v2/csrs/upload', json={
        'name': 'held', 'pem': _csr_pem('held.terms.test')}).get_json()['data']['id']
    with app.app_context():
        policy = CertificatePolicy.query.filter_by(ca_id=ca['id']).first()
        row = ApprovalRequest(request_type='csr', policy_id=policy.id, ca_id=ca['id'], status='pending', request_data=json.dumps(
            {'csr_id': csr_id, 'ca_id': ca['id'], 'cert_type': 'server_cert', 'validity_days': 30, 'cn': 'held.terms.test'}))
        db.session.add(row)
        db.session.commit()
        approval_id = row.id
    url = f'/api/v2/approvals/{approval_id}/{decision}'
    with writing(path):
        refused = admin.post(url, json={'comment': 'not now'})
    assert refused.status_code == 503 and refused.headers['Retry-After'], refused.data
    assert _read(admin, approval_id)['status'] == 'pending'
    assert admin.post(url, json={'comment': 'now'}).status_code == 200

"""The terms an approver reads are those issued: a template changed since is told, a vote given on other terms
no longer counts, a decided request keeps the terms of its decision; protocols and renewals included."""
import base64
import json
import time
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID as E

from api.v2 import policies
from models import CA, Certificate, CertificateTemplate, User, db
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_terms
from tests.ca_scope_b2_support import MARK, scoped  # noqa: F401
from tests.protocol_approval_support import approval_policy, requests_of
from tests.test_approval_on_sign_and_renew import _cert_row, _policy
from tests.test_approval_terms import (  # noqa: F401
    CA_ASKED, _approved, _certificate, _csr_pem, _held, _read, _signed, _template, _templates_removed,
    _uploaded, assert_all_told, held_ca, operator)
from tests.test_est_rfc7030 import _basic_auth, _make_csr, _multipart_parts, _post_csr, _set_config, est_config  # noqa: F401
from tests.test_protocol_approval_acme import _ACCOUNTS, acme_ca  # noqa: F401
from tests.test_protocol_approval_acme import _held as _order_held
from tests.test_protocol_approval_scep import scep_ca  # noqa: F401
from tests.test_protocol_approval_scep import _enroll as _scep_enroll
from tests.test_restore_held_database import busy_app  # noqa: F401
from tests.test_scep_rfc8894_operations import _client_identity
from tests.test_windows_profile_routing import world  # noqa: F401
from tests.test_wstep_issue import wstep_config  # noqa: F401
from tests.test_wstep_kerberos_no_template import realm_a  # noqa: F401
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401
from utils import signature_watch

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


def test_a_rejected_request_keeps_its_terms_and_rehearses_nothing(app, auth_client, operator, held_ca, monkeypatch):
    template_id = _template(app)
    _give(app, template_id, 'serverAuth')
    approval_id = _form(operator, held_ca, template_id)
    monkeypatch.setattr(approval_terms, 'rehearse', lambda _a: pytest.fail('rehearsed'))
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
        admin = User.query.filter_by(username='admin').one()
        row.approvals = json.dumps([{'user_id': admin.id, 'username': 'admin', 'action': 'approve', 'comment': None,
                                     'timestamp': '2026-12-01T00:00:00Z'}])
        db.session.commit()
    listed = auth_client.get('/api/v2/approvals').get_json()['data']
    assert next(r for r in listed if r['id'] == approval_id)['request_summary']['terms'] is None
    assert 'timeStamping' in _names(_read(auth_client, approval_id)['request_summary'])
    r = _approve(second_approver, approval_id, terms_digest='')  # a page that could not read them
    assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
    _approved(second_approver, approval_id)


def test_a_request_held_by_2_254_is_told_and_its_approval_given_again(app, auth_client, second_approver, operator, held_ca):
    """Its terms have fewer fields and another digest: nothing is told changed, the approval is given again."""
    with app.app_context():
        CertificatePolicy.query.filter_by(ca_id=held_ca['id']).update({'min_approvers': 2})
        db.session.commit()
    approval_id = _form(operator, held_ca, _template(app))
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        data = json.loads(row.request_data)
        for field in ('fixed_start', 'fixed_end', 'not_before', 'no_expiry'):
            data[approval_terms.STORED].pop(field)
        data[approval_terms.STORED]['digest'] = 'of-2.254'
        row.request_data = json.dumps(data)
        row.approvals = json.dumps([{'user_id': 99999, 'username': 'before', 'action': 'approve', 'comment': None,
                                     'timestamp': '2026-12-01T00:00:00Z', 'terms': 'of-2.254'}])
        db.session.commit()
    read = _read(auth_client, approval_id)
    assert read['request_summary']['terms_changed'] == [] and read['approvals'][0]['outdated'] is True
    digest = read['request_summary']['terms']['digest']
    assert _approve(auth_client, approval_id, terms_digest=digest).get_json()['data']['status'] == 'pending'
    _approved(second_approver, approval_id, terms_digest=digest)


def test_a_long_extension_that_differs_at_its_end_is_told(app, auth_client, operator, held_ca):
    def ending(last):
        content = b'A' * 700 + last
        return json.dumps([{'oid': '1.3.6.1.4.1.99999.8', 'critical': False,
                            'value': (b'\x0c\x82' + len(content).to_bytes(2, 'big') + content).hex()}])
    template_id = _template(app, custom_extensions=ending(b'1'))
    approval_id = _form(operator, held_ca, template_id)
    before = _read(auth_client, approval_id)['request_summary']['terms']
    _give(app, template_id, custom_extensions=ending(b'2'))
    after = _read(auth_client, approval_id)['request_summary']['terms']
    # As a renewal is compared with its original, by the values shown
    assert approval_terms.changes(before, {**after, 'validity_seconds': after['validity_seconds'] + 5}, slack=60) == ['extensions']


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


# --- what else the digest covers, and how a refusal is told

def _refused(client, approval_id, *fields):
    r = _approve(client, approval_id)
    assert r.status_code == 409 and r.get_json()['details']['changes'] == list(fields), r.data


def test_another_key_in_the_csr_is_told(app, auth_client, operator, held_ca):
    approval_id = _signed(operator, held_ca, _csr_pem('key.terms.test'))
    with app.app_context():
        csr_id = json.loads(db.session.get(ApprovalRequest, approval_id).request_data)['csr_id']
        db.session.get(Certificate, csr_id).csr = base64.b64encode(
            _csr_pem('key.terms.test').encode()).decode()
        db.session.commit()
    assert _read(auth_client, approval_id)['request_summary']['terms_changed'] == ['public_key']
    _refused(auth_client, approval_id, 'public_key')


def test_another_signature_algorithm_is_told(app, auth_client, operator, held_ca):
    template_id = _template(app)
    approval_id = _form(operator, held_ca, template_id)
    assert _read(auth_client, approval_id)['request_summary']['terms']['signature_algorithm'] == 'sha256_rsa'
    _give(app, template_id, digest='sha384')
    _refused(auth_client, approval_id, 'signature_algorithm')


def test_a_ca_replaced_by_another_name_is_told_as_the_issuer(app, auth_client, operator, held_ca, create_ca):
    approval_id = _form(operator, held_ca, _template(app))
    other = create_ca(cn='Replaced terms CA')
    with app.app_context():
        row, by = db.session.get(CA, held_ca['id']), db.session.get(CA, other['id'])
        row.crt, row.prv = by.crt, by.prv
        db.session.commit()
    assert 'issuer' in _read(auth_client, approval_id)['request_summary']['terms_changed']
    assert 'extensions' not in _read(auth_client, approval_id)['request_summary']['terms_changed']


def test_a_refusal_at_the_signature_is_audited_and_says_what_differs(app, auth_client, operator, held_ca, monkeypatch, caplog):
    from models import AuditLog
    from utils.signature_watch import rehearsing
    approval_id = _form(operator, held_ca, _template(app))
    issue = policies._issue_approved_certificate

    def changed_meanwhile(approval):
        if not rehearsing():
            db.session.get(CertificateTemplate, json.loads(approval.request_data)['template_id']).extensions_template = \
                json.dumps({'key_usage': ['digitalSignature', 'nonRepudiation'], 'extended_key_usage': ['OCSPSigning']})
        return issue(approval)
    monkeypatch.setattr(policies, '_issue_approved_certificate', changed_meanwhile)
    with caplog.at_level('WARNING', logger='api.v2.policies'):
        r = _approve(auth_client, approval_id)
    assert r.status_code == 409 and 'extended_key_usage' in r.get_json()['details']['changes'], r.data
    assert any(f'#{approval_id}' in m and 'extended_key_usage' in m for m in caplog.messages)
    with app.app_context():
        entry = AuditLog.query.filter_by(action='approval_issue_failed', resource_id=str(approval_id)).order_by(
            AuditLog.id.desc()).first()
        assert entry.success is False and 'extended_key_usage' in entry.details


# --- extensions only a CA certificate takes from its CSR

def test_the_ct_and_related_extensions_of_a_ca_request_are_told(app, auth_client, operator, held_ca):
    related = b'\x30\x24' + b'\x04\x22' + bytes(range(34))
    asked = [(x509.UnrecognizedExtension(x509.ObjectIdentifier(oid), value), False) for oid, value in (
        ('1.3.6.1.4.1.11129.2.4.2', b'\x04\x02\x00\x00'), ('1.3.6.1.5.5.7.1.36', related))]
    approval_id = _signed(operator, held_ca, _csr_pem('Sub CA', *asked, (x509.PrecertPoison(), False)),
                          cert_type='intermediate_ca')
    told = {e['oid']: e['value'] for e in _read(auth_client, approval_id)['request_summary']['terms']['extensions']}
    assert told['1.3.6.1.4.1.11129.2.4.2'] == '04020000' and '1.3.6.1.4.1.11129.2.4.3' in told
    assert told['1.3.6.1.5.5.7.1.36'] == related.hex()


def test_any_usage_and_the_request_agent_are_named_and_sensitive(app, auth_client, operator, held_ca):
    approval_id = _signed(operator, held_ca, _csr_pem('agent.terms.test', (x509.ExtendedKeyUsage(
        [x509.ObjectIdentifier(o) for o in ('2.5.29.37.0', '1.3.6.1.4.1.311.20.2.1')]), False)))
    terms = _read(auth_client, approval_id)['request_summary']['terms']
    assert {'anyExtendedKeyUsage', 'msCertificateRequestAgent'} <= {
        e['name'] for e in terms['extended_key_usage'] if e['sensitive']}
    assert 'anyExtendedKeyUsage' in approval_terms.warnings_of(terms)[0]


# --- what cannot be read

@pytest.mark.parametrize('damage, said', [
    (dict(prv='bm90IGEga2V5'), 'The signing key of the CA cannot be loaded. Check the server logs.'),
    (dict(offline=True, offline_reason='vault 7'), 'The CA is offline: bring it back online first')])
def test_a_reading_that_fails_says_why_in_its_own_words(app, auth_client, operator, held_ca, damage, said):
    ids = _form(operator, held_ca, _template(app)), _signed(operator, held_ca, _csr_pem('broken.terms.test'))
    with app.app_context():
        for field, value in damage.items():
            setattr(db.session.get(CA, held_ca['id']), field, value)
        db.session.commit()
    for approval_id in ids:
        assert _read(auth_client, approval_id)['request_summary']['terms_error'] == said
        r = _approve(auth_client, approval_id).get_json()['data']
        assert r['certificate_issued'] is False and 'deserialize' not in r['issue_error'], r


def test_an_unexpected_failure_of_a_reading_claims_no_attempt(app, auth_client, operator, held_ca, monkeypatch):
    approval_id = _form(operator, held_ca, _template(app))

    def broken(_approval):
        raise KeyError('secret')
    monkeypatch.setattr(policies, '_issue_approved_certificate', broken)
    error = _read(auth_client, approval_id)['request_summary']['terms_error']
    assert error == 'Unexpected error. Check the server logs.'


def test_a_reading_waits_for_no_other_transaction(app, auth_client, operator, create_ca):
    ca = create_ca(cn='Terms lock CA')
    cert_id = _cert_row(app, ca['id'], 'lock.terms.test')
    with approval_policy(app, ca['id'], 'terms-lock', ['renewal']):
        approval_id = _held(operator.post(f'/api/v2/certificates/{cert_id}/renew', json={}))
        with app.app_context():
            if db.engine.dialect.name != 'postgresql':
                pytest.skip('PostgreSQL: rows locked one by one')
            engine = db.engine
        with engine.connect() as other:
            other.execute(db.text('SELECT id FROM certificates WHERE id = :i FOR UPDATE'), {'i': cert_id})
            started = time.monotonic()
            assert _read(auth_client, approval_id)['request_summary']['terms']
            assert time.monotonic() - started < 2.5
            other.rollback()


def test_the_list_reads_no_certificate_of_a_request_decided_before(app, auth_client, operator, held_ca):
    from sqlalchemy import event
    approval_id = _form(operator, held_ca, _template(app))
    _approved(auth_client, approval_id)
    _as_before(app, approval_id)
    seen = []
    with app.app_context():
        engine = db.engine

    def note(*args):
        values = args[3].values() if isinstance(args[3], dict) else args[3]
        seen.append(('FROM certificates' in args[2], [str(v) for v in values]))
    event.listen(engine, 'before_cursor_execute', note)
    try:
        listed = auth_client.get('/api/v2/approvals?status=all').get_json()['data']
    finally:
        event.remove(engine, 'before_cursor_execute', note)
    row = next(r for r in listed if r['id'] == approval_id)
    assert row['request_summary']['terms'] is None and row['certificate_id']
    # Of this request: one another file left may name its CSR by its row
    assert not any(certificates and str(row['certificate_id']) in values for certificates, values in seen)
    assert _read(auth_client, approval_id)['request_summary']['terms']['kind'] == 'leaf'


# --- what each protocol asks for

def test_an_order_with_a_start_date_is_told_it(app, client, auth_client, acme_ca):
    from models.acme_models import AcmeOrder
    from utils.datetime_utils import utc_now
    start = (utc_now() + timedelta(days=3)).replace(microsecond=0)
    with approval_policy(app, acme_ca[0], 'terms-acme-start') as pid:
        _account, order_id, _r = _order_held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')
        plain = _read(auth_client, approval_id)['request_summary']['terms']
        assert plain['fixed_start'] is False

        def starting(at):
            with app.app_context():
                AcmeOrder.query.filter_by(order_id=order_id).update({'not_before': at})
                db.session.commit()
            return _read(auth_client, approval_id)['request_summary']
        first = starting(start)
        assert first['terms']['fixed_start'] is True and first['terms_changed'] == ['not_before']
        # Counted from that start, nothing of it is backdating
        assert first['terms']['validity_seconds'] == plain['validity_seconds']
        later = starting(start + timedelta(hours=1))
        assert later['terms']['digest'] != first['terms']['digest']
        r = _approve(auth_client, approval_id, terms_digest=first['terms']['digest'])
        assert r.status_code == 409, r.data
        issued = _certificate(app, _approved(auth_client, approval_id, terms_digest=later['terms']['digest']))
        assert issued.not_valid_before_utc.isoformat()[:19] == later['terms']['not_before'][:19]


@pytest.mark.parametrize('seconds', [3600, 90061, 86400 * 2 + 1])
def test_a_duration_in_seconds_is_told_and_issued_to_the_second(app, auth_client, operator, held_ca, seconds):
    csr_id = _uploaded(operator, _csr_pem('seconds.terms.test'))
    approval_id = _held(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': held_ca['id'], 'validity_seconds': seconds}))
    terms = _read(auth_client, approval_id)['request_summary']['terms']
    assert terms['validity_seconds'] == seconds
    certificate = _certificate(app, _approved(auth_client, approval_id, terms_digest=terms['digest']))
    assert (certificate.not_valid_after_utc - certificate.not_valid_before_utc).total_seconds() == seconds + 900


@pytest.mark.parametrize('span', [timedelta(days=30), timedelta(days=20, seconds=61), timedelta(days=30, seconds=897)])
def test_a_certificate_without_backdating_is_renewed_the_same(app, auth_client, operator, create_ca, span):
    """An ACME certificate with a start date, one of an earlier release: its renewal lasts as long."""
    ca = create_ca(cn='Terms span CA')
    cert_id = _cert_row(app, ca['id'], 'span.terms.test')
    with app.app_context():
        from services.hsm.ca_key_loader import get_ca_signing_key
        from utils.datetime_utils import utc_now
        issuer, row = db.session.get(CA, ca['id']), db.session.get(Certificate, cert_id)
        old = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        now = utc_now().replace(microsecond=0)
        builder = x509.CertificateBuilder(extensions=list(old.extensions)).subject_name(old.subject).issuer_name(
            old.issuer).public_key(old.public_key()).serial_number(old.serial_number)
        cert = builder.not_valid_before(now).not_valid_after(now + span).sign(get_ca_signing_key(issuer), hashes.SHA256())
        row.crt = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        db.session.commit()
    with approval_policy(app, ca['id'], 'terms-span', ['renewal']):
        approval_id = _held(operator.post(f'/api/v2/certificates/{cert_id}/renew', json={}))
        assert _read(auth_client, approval_id)['request_summary']['terms']['renewal_changes'] == []


def test_a_server_key_generation_that_cannot_be_told_is_not_approved(app, client, auth_client, est_config, monkeypatch):
    with app.app_context():
        _set_config('est_enabled', 'true')
    with approval_policy(app, est_config['id'], 'terms-keygen-untold') as pid:
        csr, _ = _make_csr(common_name='keygen-untold.terms.test')
        assert _post_csr(client, 'serverkeygen', csr, headers=_basic_auth()).status_code == 202
        (approval_id, *_), = requests_of(app, pid, 'est_enroll')
        monkeypatch.setattr(approval_terms, 'rehearse', lambda _a: approval_terms.Outcome(error='no reading'))
        r = _approve(auth_client, approval_id)
        assert r.status_code == 409 and 'no reading' in r.get_json()['message'], r.data
        assert requests_of(app, pid, 'est_enroll')[0][1] == 'pending'


def test_the_second_member_that_cannot_be_told_is_not_quoted_to_who_may_not_read_it(app, monkeypatch):
    with app.app_context():
        row = ApprovalRequest(request_type='renewal', status='pending', request_data=json.dumps({'cn': 'a.test'}))
        outcome = approval_terms.Outcome(error='CA "Hidden CA" is offline', of_related=True)
        assert row.to_dict(outcome, related=True)['request_summary']['terms_error'] == 'CA "Hidden CA" is offline'
        told = row.to_dict(outcome)['request_summary']['terms_error']
    assert told == 'The second certificate of the pair cannot be issued'


def test_the_error_of_the_second_member_is_marked(app, auth_client, operator, create_ca, monkeypatch):
    from services.cert import renewal
    ca = create_ca(cn='Terms second CA')
    cert_id = _cert_row(app, ca['id'], 'second.terms.test')
    members = renewal.rehearsed_members

    def second_refused(cert, **options):
        def refused():
            raise renewal.RenewalError('CA is offline; restore it before renewing', 400)
        first, = members(cert, **options)
        return [first, (first[0], first[1], refused)]
    with approval_policy(app, ca['id'], 'terms-second', ['renewal']):
        approval_id = _held(operator.post(f'/api/v2/certificates/{cert_id}/renew', json={}))
        monkeypatch.setattr(renewal, 'rehearsed_members', second_refused)
        with app.app_context():
            outcome = approval_terms.rehearse(db.session.get(ApprovalRequest, approval_id))
        assert outcome.of_related is True and outcome.error


@pytest.fixture
def pair_of_two_cas(app, scoped, operator):  # noqa: F811
    """The renewal of the certificate of CA1, held: the one of CA2 goes with it."""
    def write(**second):
        with app.app_context():
            one, two = db.session.get(Certificate, scoped.cert1), db.session.get(Certificate, scoped.cert2)
            one.related_certificate_id, two.related_certificate_id = (two.id, one.id) if second.pop('linked') else (None, None)
            kept = two.crt
            for field, value in second.items():
                setattr(two, field, value)
            db.session.commit()
            return kept
    crt = write(linked=True)
    with approval_policy(app, scoped.ca1, 'terms-two-cas', ['renewal']):
        yield lambda: _held(operator.post(f'/api/v2/certificates/{scoped.cert1}/renew', json={}))
    write(linked=False, crt=crt)


@pytest.mark.parametrize('when', ['at the reading', 'since the reading', 'at the commit', 'subject taken', 'unreadable'])
@pytest.mark.parametrize('hidden_first', [False, True])
def test_approving_never_quotes_the_second_member_to_who_may_not_read_it(
        app, auth_client, scoped, pair_of_two_cas, monkeypatch, when, hidden_first):  # noqa: F811
    from services.ca.ca_signing import IssuerWithdrawn
    from services.cert import related_pair, renewal
    refusal = f'{MARK} refuses'
    if hidden_first:
        monkeypatch.setattr(related_pair, 'anchor_first', lambda one, two: sorted((one, two), key=lambda c: c.id != scoped.cert2))
    approval_id = pair_of_two_cas()

    def refuse(name, error, of):
        real = getattr(renewal, name)

        def called(*args, **kwargs):
            if of(args[0]) and (when == 'at the reading' or not signature_watch.rehearsing()):
                raise error(refusal)
            return real(*args, **kwargs)
        monkeypatch.setattr(renewal, name, called)
    if when == 'unreadable':
        with app.app_context():
            db.session.get(Certificate, scoped.cert2).crt = base64.b64encode(b'no certificate').decode()
            db.session.commit()
        refusal = 'cannot be read'
    elif when == 'at the commit':
        refuse('next_ca_serial', IssuerWithdrawn, lambda ca: ca.id == scoped.ca2)
    elif when == 'subject taken':
        real_taken = renewal._refuse_taken

        def taken(ca, *args, locked=True, **kwargs):
            if ca.id == scoped.ca2 and locked:
                raise renewal.RenewalError(refusal, 409)
            return real_taken(ca, *args, locked=locked, **kwargs)
        monkeypatch.setattr(renewal, '_refuse_taken', taken)
    else:
        refuse('_signing_ca', renewal.RenewalError, lambda cert: cert.id == scoped.cert2)
    limited = scoped.client(scoped=('read:approvals', 'write:approvals', 'read:certificates'))
    assert refusal not in limited.get(f'/api/v2/approvals/{approval_id}').get_data(as_text=True)
    told = limited.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_data(as_text=True)
    assert refusal not in told and 'The second certificate of the pair cannot be issued' in told, told
    assert refusal in _approve(auth_client, approval_id).get_data(as_text=True)
    assert _read(auth_client, approval_id)['status'] == 'pending'


def test_a_pair_made_after_the_request_is_as_hidden(app, auth_client, scoped, pair_of_two_cas):  # noqa: F811
    """A request that kept no names of a second certificate: its CA is read where it stands."""
    approval_id = pair_of_two_cas()
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        row.request_data = json.dumps({k: v for k, v in json.loads(row.request_data).items() if not k.startswith('related_')})
        db.session.commit()
    limited = scoped.client(scoped=('read:approvals', 'write:approvals', 'read:certificates'))
    url = f'/api/v2/approvals/{approval_id}'
    assert MARK not in limited.get(url).get_data(as_text=True)
    assert MARK in auth_client.get(url).get_data(as_text=True)
    with app.app_context():  # decided, its terms kept
        row = db.session.get(ApprovalRequest, approval_id)
        approval_terms.keep(row, approval_terms.rehearse(row).terms)
        db.session.commit()
    assert MARK not in limited.get('/api/v2/approvals').get_data(as_text=True)


def test_a_pair_changed_since_the_request_is_told_to_who_reads_both(app, auth_client, operator, scoped, create_ca, create_cert):  # noqa: F811
    """Asked with a certificate of CA3, which the approver reads; the pair then holds one of CA2, which it does not."""
    third = create_ca(cn='Terms third CA')['id']
    partner = create_cert(cn='third.terms.test', ca_id=third)['id']

    def pair_with(other):
        with app.app_context():
            for row in Certificate.query.filter(Certificate.id.in_([partner, scoped.cert2])):
                row.related_certificate_id = scoped.cert1 if row.id == other else None
            db.session.get(Certificate, scoped.cert1).related_certificate_id = other
            db.session.commit()
    role = scoped.world.role(scoped=['read:approvals', 'write:approvals', 'read:certificates'], ca_ids=[scoped.ca1, third])
    limited, _ = scoped.world.login(scoped.world.user(custom_role=role))
    pair_with(partner)
    try:
        with approval_policy(app, scoped.ca1, 'terms-third', ['renewal']):
            approval_id = _held(operator.post(f'/api/v2/certificates/{scoped.cert1}/renew', json={}))
            url = f'/api/v2/approvals/{approval_id}'
            assert 'third.terms.test' in str(limited.get(url).get_json()['data']['request_summary']['terms']['related'])
            pair_with(scoped.cert2)
            assert MARK in auth_client.get(url).get_data(as_text=True)
            assert MARK not in limited.get(url).get_data(as_text=True)
            with app.app_context():  # decided: its kept terms name the CA2 certificate, whatever the pair becomes
                row = db.session.get(ApprovalRequest, approval_id)
                approval_terms.keep(row, approval_terms.rehearse(row).terms)
                row.status = 'approved'
                db.session.commit()
            pair_with(partner)
            for path in (url, '/api/v2/approvals?status=all'):
                assert MARK in auth_client.get(path).get_data(as_text=True)
                assert MARK not in limited.get(path).get_data(as_text=True)
    finally:
        pair_with(None)


# --- the directory

def test_the_directory_is_asked_once_a_reading_and_not_by_the_list_nor_a_rejection(
        app, client, auth_client, world, realm_a):  # noqa: F811
    from tests.test_wstep_kerberos_no_template import MACHINE, _csr as machine_csr, _post
    with approval_policy(app, world['cas']['A']['id'], 'terms-directory') as pid:
        assert b'Pending' in _post(client, world, MACHINE, machine_csr(template_oid=realm_a['machine'])).data
        assert world['asked'] and len(world['asked']) == len(set(world['asked'])), world['asked']
        (approval_id, _s, data, _c), = requests_of(app, pid, 'wstep_request')
        assert data[approval_terms.STORED]['digest']
        world['asked'].clear()
        auth_client.get('/api/v2/approvals')
        assert world['asked'] == []
        assert _read(auth_client, approval_id)['request_summary']['terms']
        assert world['asked'] and len(world['asked']) == len(set(world['asked']))
        world['asked'].clear()
        assert auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'not this'}).status_code == 200
        assert world['asked'] == []


# --- the CA/Browser Forum mode

def test_what_the_forum_mode_refuses_is_told_before_the_decision(app, auth_client, operator, create_ca, monkeypatch):
    """Its checks run on what would be signed, but for the CAA records, which the issuance looks up."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from models.generated_key import remember_generated_key
    from tests import test_cabf_mode as mode
    import services.acme.caa_identities as identities
    import utils.caa_checker as caa
    import utils.protocol_url as protocol_url
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: mode.BASE_URL)
    monkeypatch.setattr(identities, 'configured_caa_identities', lambda: ['ucm.example.com'])
    looked = []
    monkeypatch.setattr(caa, 'check_caa', lambda name, *a, **k: looked.append(name) or (True, ''))
    ca = mode._issuing_ca(app, auth_client, create_ca)
    _policy(app, ca['id'], 'terms-forum')
    try:
        fine, generated = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        with app.app_context():
            remember_generated_key(generated.public_key())
            db.session.commit()
        ids = [_held(operator.post(f"/api/v2/csrs/{mode._csr_row(app, key, ['www.example.com'])}/sign",
                                   json={'ca_id': ca['id'], 'validity_days': 30})) for key in (fine, generated)]
        told, refused = (_read(auth_client, i)['request_summary'] for i in ids)
        assert told['terms'] and told['terms_error'] is None and looked == []
        assert refused['terms'] is None and 'cabf' not in refused['terms_error'].lower()
        assert 'CA/Browser Forum' in refused['terms_error'] and '6.1.1.3' in refused['terms_error']
        _approved(auth_client, ids[0], terms_digest=told['terms']['digest'])
        assert 'www.example.com' in looked
    finally:
        with app.app_context():
            ids = [p.id for p in CertificatePolicy.query.filter_by(ca_id=ca['id'])]
            ApprovalRequest.query.filter(ApprovalRequest.policy_id.in_(ids)).delete()
            CertificatePolicy.query.filter(CertificatePolicy.id.in_(ids)).delete()
            db.session.commit()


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


def test_reading_an_acme_request_while_another_writes_is_to_be_tried_again(app, client, auth_client, acme_ca, monkeypatch):
    import sqlite3
    from sqlalchemy.exc import OperationalError
    from services.cert_service import CertificateService
    with approval_policy(app, acme_ca[0], 'terms-acme-busy') as pid:
        _order_held(app, client, acme_ca)
        (approval_id, *_), = requests_of(app, pid, 'acme_order')

        def locked(**_kwargs):
            raise OperationalError('INSERT', {}, sqlite3.OperationalError('database is locked'))
        monkeypatch.setattr(CertificateService, 'sign_csr', locked)
        r = auth_client.get(f'/api/v2/approvals/{approval_id}')
        assert r.status_code == 503 and r.headers['Retry-After'], r.data

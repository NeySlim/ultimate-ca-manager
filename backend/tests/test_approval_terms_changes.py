"""The terms an approver reads are those issued: a template changed since is told, a vote given on other terms
no longer counts, a decided request keeps the terms of its decision; renewals included."""
import base64
import contextlib
import json
import sqlite3
import time

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID as E

from api.v2 import policies
from models import CA, Certificate, User, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_terms
from tests.approval_names_support import policies_of
from tests.test_approval_on_sign_and_renew import _cert_row
from tests.test_approval_terms import (  # noqa: F401
    CA_ASKED, _approved, _certificate, _csr_pem, _held, _read, _signed, _template, _templates_removed,
    assert_all_told, held_ca, operator)
from tests.test_one_decision_per_request import _two_connections
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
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

    _give(app, template_id, 'serverAuth', 'OCSPSigning')
    now = _read(second_approver, approval_id)['request_summary']['terms']['digest']
    r = _approve(second_approver, approval_id, terms_digest=now)
    data = r.get_json()['data']
    assert r.status_code == 200 and data['status'] == 'pending' and data['certificate_id'] is None, data
    assert [bool(v.get('outdated')) for v in data['approvals']] == [True, False]
    # The first approver reads the new terms, and votes again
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
    approval_id = _form(operator, held_ca, _template(app))
    with app.app_context():
        before = [m.query.count() for m in (Certificate, CA)]
        stored = db.session.get(ApprovalRequest, approval_id).request_data
    for _ in range(2):
        assert _read(auth_client, approval_id)['request_summary']['terms']
    with app.app_context():
        assert [m.query.count() for m in (Certificate, CA)] == before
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
    """The stored request as 2.254.10 left it."""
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
    with app.app_context():  # a vote of 2.254.10 says nothing of the terms: it stands
        row = db.session.get(ApprovalRequest, approval_id)
        admin = User.query.filter_by(username='admin').one()
        row.approvals = json.dumps([{'user_id': admin.id, 'username': 'admin', 'action': 'approve', 'comment': None,
                                     'timestamp': utc_now().isoformat()}])
        db.session.commit()
    listed = auth_client.get('/api/v2/approvals').get_json()['data']
    assert next(r for r in listed if r['id'] == approval_id)['request_summary']['terms'] is None
    assert 'timeStamping' in _names(_read(auth_client, approval_id)['request_summary'])
    r = _approve(second_approver, approval_id, terms_digest='')  # a page that could not read them
    assert r.status_code == 409 and r.get_json()['type'] == CHANGED, r.data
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
                request_type='certificate', policy_id=policies[n % 10].id, requester_id=row.requester_id,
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
    with policies_of(app, ca['id'], (None, 1, None), operations=('renewal',)):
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
    assert approval_terms.changes(before, {**after, 'validity_seconds': after['validity_seconds'] + 5}, slack=60) == ['extensions']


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
    with policies_of(app, ca['id'], (None, 1, None), operations=('renewal',)):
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
        seen.append(args[2])
    event.listen(engine, 'before_cursor_execute', note)
    try:
        listed = auth_client.get('/api/v2/approvals?status=all').get_json()['data']
    finally:
        event.remove(engine, 'before_cursor_execute', note)
    assert next(r for r in listed if r['id'] == approval_id)['request_summary']['terms'] is None
    assert not any('FROM certificates' in q for q in seen)
    assert _read(auth_client, approval_id)['request_summary']['terms']['kind'] == 'leaf'


# --- a database held by another writer

@pytest.mark.parametrize('decision', ['approve', 'reject'])
def test_a_decision_that_meets_another_writer_is_to_be_tried_again(app, auth_client, operator, held_ca, tmp_path, decision):
    with app.app_context():
        if db.engine.dialect.name != 'sqlite':
            pytest.skip('SQLite: the database file locked by another writer')
    approval_id = _signed(operator, held_ca, _csr_pem('held.terms.test'))
    url, path = f'/api/v2/approvals/{approval_id}/{decision}', str(tmp_path / 'busy.db')
    with _two_connections(app, path, timeout=0.3):
        with contextlib.closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            refused = auth_client.post(url, json={'comment': 'not now'})
            writer.execute('ROLLBACK')
        assert refused.status_code == 503 and refused.headers['Retry-After'], refused.data
        assert refused.get_json()['type'] == 'urn:ucm:problem:database-busy'
        assert _read(auth_client, approval_id)['status'] == 'pending'
        assert auth_client.post(url, json={'comment': 'now'}).status_code == 200

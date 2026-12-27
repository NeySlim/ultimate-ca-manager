"""What an approver reads beside the names (template, key, subject, extensions, duration) is what the approval issues,
computed by the rules of the issuance: never the text of the requester, for the requests already waiting too."""
import base64
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from models import AuthCertificate, Certificate, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from services.policy_service import key_label_for_public_key
from tests.approval_names_support import (
    PROD, approve, csr_of, held, policies_of, queued, subject, summary_of, tag, uploaded)
from tests.test_approval_fail_closed import _operator_client

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
KEY = ec.generate_private_key(ec.SECP256R1())
OWN, OF_TEMPLATE = '1.3.6.1.4.1.55555.1', '1.3.6.1.4.1.55555.2'
EXTENSION = {'oid': OWN, 'critical': True, 'value': '0500'}
STAPLE = x509.TLSFeature([x509.TLSFeatureType.status_request])


@pytest.fixture
def scene(app, create_ca):
    ca_id = create_ca(cn=f'Terms CA {tag()}')['id']
    with policies_of(app, ca_id, (None, 1, None)) as (pid,):
        yield ca_id, pid


@pytest.fixture
def operator(app, create_user):
    return _operator_client(app, create_user)


@pytest.fixture
def template(app):
    with app.app_context():
        row = CertificateTemplate(
            name=f'terms-{tag()}', template_type='custom', key_type='EC-P384', validity_days=45, digest='sha256',
            is_active=True, extensions_template='{}',
            custom_extensions=json.dumps([{'oid': OF_TEMPLATE, 'critical': False, 'value': '0101ff'}]))
        db.session.add(row)
        db.session.commit()
        return row.id, row.name


def _issued(app, body):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, body['certificate']['id']).crt))


def _of(cert):
    """The terms of a certificate, as the summary writes them."""
    oid = x509.NameOID
    extensions = {e.oid.dotted_string: e for e in cert.extensions}
    staple = extensions.get(STAPLE.oid.dotted_string)
    return {
        'key_type': key_label_for_public_key(cert.public_key()),
        'organization': [a.value for a in cert.subject.get_attributes_for_oid(oid.ORGANIZATION_NAME)],
        'organizational_unit': [a.value for a in cert.subject.get_attributes_for_oid(oid.ORGANIZATIONAL_UNIT_NAME)],
        'subject_attributes': {a.value for a in cert.subject if a.oid not in (
            oid.COMMON_NAME, oid.ORGANIZATION_NAME, oid.ORGANIZATIONAL_UNIT_NAME)},
        'custom_extensions': {(o, e.critical, e.value.value.hex()) for o, e in extensions.items() if o.startswith('1.3.6.1.4.1.55555')},
        'ocsp_must_staple': staple is not None and x509.TLSFeatureType.status_request in staple.value,
        # The start of a certificate is set a few minutes back
        'validity_days': (cert.not_valid_after_utc - cert.not_valid_before_utc).days,
    }


def _told(summary):
    return {**{k: summary[k] for k in ('key_type', 'organization', 'organizational_unit', 'ocsp_must_staple', 'validity_days')},
            'subject_attributes': {v.partition('=')[2] for v in summary['subject_attributes']},
            'custom_extensions': {(e['oid'], e['critical'], e['value']) for e in summary['custom_extensions']}}


ALL = dict(organization='Example', organizational_unit='Ops', country='fr', state='Paris', locality='Paris',
           email='ops@example.test')


@pytest.mark.parametrize('body', [
    {}, {**ALL, 'custom_extensions': [EXTENSION], 'ocsp_must_staple': True, 'validity_days': 30},
    {'key_type': 'EC', 'key_size': '256'}, {'key_type': 'rsa', 'key_size': 3072}, {'keyType': 'EC', 'curve': 'P-521'},
    {'ocsp_must_staple': 'no'},     # any value that is not empty is granted, so it is told
    {'template': True}, {'template': True, 'custom_extensions': [EXTENSION], 'validity_days': '20'}])
def test_the_terms_of_the_form_are_those_issued(app, scene, operator, auth_client, template, body):
    body = dict(body)
    named = body.pop('template', False)
    if named:
        body['template_id'] = str(template[0])
    approval_id = queued(operator.post('/api/v2/certificates', json={'cn': 'a.test', 'ca_id': scene[0], **body}))
    summary = summary_of(auth_client, approval_id)
    assert (summary['template_id'], summary['template_name']) == (template if named else (None, None))
    assert _of(_issued(app, approve(auth_client, approval_id))) == _told(summary)


def test_a_waiting_request_takes_the_key_and_the_duration_of_its_template(app, scene, auth_client, template):
    approval_id = _waiting(app, scene, cn='a.test', template_id=str(template[0]))
    summary = summary_of(auth_client, approval_id)
    assert (summary['key_type'], summary['validity_days']) == ('EC-P384', 45)
    assert _of(_issued(app, approve(auth_client, approval_id))) == _told(summary)


@pytest.mark.parametrize('named', [False, True])
def test_the_terms_of_a_csr_are_those_issued(app, scene, operator, auth_client, template, named):
    name = subject('a.test', ORGANIZATION_NAME='Example', ORGANIZATIONAL_UNIT_NAME='Ops', COUNTRY_NAME='FR',
                   SERIAL_NUMBER='X-12', EMAIL_ADDRESS='ops@example.test')
    csr = (x509.CertificateSigningRequestBuilder().subject_name(name).add_extension(STAPLE, critical=False)
           .sign(KEY, hashes.SHA256()))
    csr_id = uploaded(auth_client, csr)
    body = {'ca_id': scene[0], 'validity_days': 30, 'custom_extensions': [EXTENSION]}
    approval_id = queued(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={
        **body, **({'template_id': template[0]} if named else {})}))
    summary = summary_of(auth_client, approval_id)
    assert summary['template_name'] == (template[1] if named else None)
    assert summary['key_type'] == 'EC-P256' and summary['ocsp_must_staple'] is True and 'C=FR' in summary['subject_attributes']
    assert len(summary['custom_extensions']) == 1 + named
    assert _of(_issued(app, approve(auth_client, approval_id))) == _told(summary)


def test_the_unknown_extensions_of_a_ca_request_are_told(app, scene, auth_client):
    """A request signed as a CA gives its own extensions to the certificate, unlike any other."""
    unknown = x509.UnrecognizedExtension(x509.ObjectIdentifier(OF_TEMPLATE), b'\x05\x00')
    csr_id = uploaded(auth_client, x509.CertificateSigningRequestBuilder().subject_name(subject('Sub CA'))
                      .add_extension(unknown, critical=False).sign(KEY, hashes.SHA256()))
    for cert_type, told in (('intermediate_ca', [{'oid': OF_TEMPLATE, 'critical': False, 'value': '0500'}]), ('server_cert', [])):
        approval_id = _waiting(app, scene, 'csr', csr_id=csr_id, cn='Sub CA', cert_type=cert_type)
        assert summary_of(auth_client, approval_id)['custom_extensions'] == told


def test_the_other_requests_say_nothing_of_it(app, scene, auth_client):
    summary = summary_of(auth_client, _waiting(app, scene, 'renewal', certificate_id=0, cn='gone', organization='x',
                                               key_type='x', template_id=1, ocsp_must_staple=True))
    assert summary['organization'] == summary['custom_extensions'] == summary['subject_attributes'] == []
    assert summary['key_type'] is summary['template_id'] is None and summary['ocsp_must_staple'] is False


# --- the short name

@pytest.mark.parametrize('body, label', [
    (dict(cn='web.test'), 'web.test'), (dict(cn='web.test', san_dns=['web.test', 'db.test']), 'web.test +1')])
def test_a_request_is_named_by_its_distinct_names(scene, operator, auth_client, body, label):
    approval_id = queued(operator.post('/api/v2/certificates', json={'ca_id': scene[0], **body}))
    assert summary_of(auth_client, approval_id)['label'] == label


def test_a_request_without_a_cn_is_named_too(scene, operator, auth_client):
    csr_id = uploaded(auth_client, csr_of(KEY, subject(), [x509.DNSName('only.test')]))
    approval_id = queued(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': scene[0]}))
    assert summary_of(auth_client, approval_id)['label'] == 'only.test'


# --- the duration

@pytest.mark.parametrize('days', [-5, 0, '0', 3651, True, 1.5, 'x'])
def test_a_duration_that_is_none_is_refused_before_it_waits(app, scene, operator, days):
    r = operator.post('/api/v2/certificates', json={'cn': 'a.test', 'ca_id': scene[0], 'validity_days': days})
    assert r.status_code == 400 and 'validity_days' in r.get_json()['message'], r.data
    assert held(app, [scene[1]]) == [0]


def _waiting(app, scene, request_type='certificate', **data):
    with app.app_context():
        row = ApprovalRequest(request_type=request_type, policy_id=scene[1], status='pending', required_approvals=1,
                              requester_id=None, requester_comment='x', request_data=json.dumps({'ca_id': scene[0], **data}))
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.mark.parametrize('days, told', [(-5, 365), (0, 365), (None, 365), (30, 30)])
def test_a_request_already_waiting_shows_the_duration_issued(app, create_ca, scene, auth_client, days, told):
    approval_id = _waiting(app, scene, cn='a.test', validity_days=days)
    assert summary_of(auth_client, approval_id)['validity_days'] == told
    assert _of(_issued(app, approve(auth_client, approval_id)))['validity_days'] == told


def test_a_waiting_request_longer_than_its_ca_says_why_it_cannot_be_approved(app, scene, auth_client):
    approval_id = _waiting(app, scene, cn='a.test', validity_days=99999)
    summary = summary_of(auth_client, approval_id)
    assert (summary['validity_days'], summary['terms']) == (99999, None) and summary['terms_error']
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
    assert r['certificate_issued'] is False and r['issue_error'] == summary['terms_error'], r


def test_the_duration_told_is_capped_by_every_policy_in_scope(app, scene, operator, auth_client):
    with policies_of(app, scene[0], (PROD, 1, None), requires_approval=False, rules=json.dumps(
            {'san_restrictions': {'dns_pattern': PROD}, 'max_validity_days': 7})):
        approval_id = queued(operator.post('/api/v2/certificates', json={
            'cn': 'a.test', 'san_dns': ['db.prod.test'], 'ca_id': scene[0], 'validity_days': 300}))
        assert summary_of(auth_client, approval_id)['validity_days'] == 7
        assert _of(_issued(app, approve(auth_client, approval_id)))['validity_days'] == 7


@pytest.mark.parametrize('cns', [['b.sandbox.test', 'db.prod.test'], ['db.prod.test', 'b.sandbox.test']])
def test_the_limits_of_every_cn_bind_a_csr_before_it_waits(app, scene, operator, auth_client, cns):
    csr_id = uploaded(auth_client, csr_of(KEY, subject(*cns)))

    def sign():
        return operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': scene[0], 'validity_days': 300})
    rules = {'san_restrictions': {'dns_pattern': PROD}}
    with policies_of(app, scene[0], (PROD, 1, None), requires_approval=False,
                     rules=json.dumps({**rules, 'allowed_key_types': ['RSA-4096']})):
        r = sign()
        assert r.status_code == 400 and 'RSA-4096' in r.get_json()['message'], r.data
        assert held(app, [scene[1]]) == [0]
    with policies_of(app, scene[0], (PROD, 1, None), requires_approval=False,
                     rules=json.dumps({**rules, 'max_validity_days': 7})):
        assert summary_of(auth_client, queued(sign()))['validity_days'] == 7


def test_a_waiting_csr_shows_the_duration_every_policy_leaves_it(app, scene, auth_client):
    """Capped for its first CN only by an earlier version, or before the policy was tightened."""
    csr_id = uploaded(auth_client, csr_of(KEY, subject('b.sandbox.test', 'db.prod.test')))
    approval_id = _waiting(app, scene, 'csr', csr_id=csr_id, cn='b.sandbox.test', validity_days=300)
    with policies_of(app, scene[0], (PROD, 1, None), requires_approval=False, rules=json.dumps(
            {'san_restrictions': {'dns_pattern': PROD}, 'max_validity_days': 7})):
        assert summary_of(auth_client, approval_id)['validity_days'] == 7
        assert _of(_issued(app, approve(auth_client, approval_id)))['validity_days'] == 7


# --- requests stored by an earlier version

@pytest.mark.parametrize('template_id', ['', 0, None])
def test_a_request_waiting_without_a_template_can_be_approved(app, scene, auth_client, template_id):
    approve(auth_client, _waiting(app, scene, cn='a.test', template_id=template_id, validity_days=30))
    csr_id = uploaded(auth_client, csr_of(KEY, subject('b.test')))
    approve(auth_client, _waiting(app, scene, 'csr', csr_id=csr_id, cn='b.test', template_id=template_id, validity_days=30))


def test_a_csr_waiting_with_a_template_that_is_none_is_refused_and_says_what_to_do(app, scene, auth_client):
    csr_id = uploaded(auth_client, csr_of(KEY, subject('b.test')))
    approval_id = _waiting(app, scene, 'csr', csr_id=csr_id, cn='b.test', template_id='abc', validity_days=30)
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
    assert r['certificate_issued'] is False and 'have it made again' in r['issue_error'], r
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'pending'


def test_the_refusal_of_a_waiting_request_never_names_the_requester_it_claims(app, scene, auth_client, monkeypatch):
    from services import policy_notifications
    said = []
    monkeypatch.setattr(policy_notifications, '_dispatch', lambda _p, kind, _r, details: said.append((kind, details)))
    with app.app_context():
        policy = db.session.get(CertificatePolicy, scene[1])
        policy.notify_on_violation = True
        policy.rules = json.dumps({'allowed_key_types': ['EC-P384']})
        db.session.commit()
    approval_id = _waiting(app, scene, cn='a.test', requested_by='harmless', key_type='rsa', validity_days=30)
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
    assert r['certificate_issued'] is False and 'EC-P384' in r['issue_error'], r
    assert [kind for kind, _ in said] == [policy_notifications.VIOLATION]
    assert 'harmless' not in json.dumps(said)


# --- the certificates of a sign-in

@pytest.fixture
def capped_mtls(app, create_ca):
    ca_id = create_ca(cn=f'Terms mTLS {tag()}')['id']
    with policies_of(app, ca_id, ('mtls.test', 1, None), requires_approval=False,
                     rules=json.dumps({'san_restrictions': {'dns_pattern': 'mtls.test'}, 'max_validity_days': 7})):
        yield ca_id


def _days(app, serial):
    with app.app_context():
        row = AuthCertificate.query.filter_by(cert_serial=serial).one()
        days = (row.valid_until - row.valid_from).days
        db.session.delete(row)
        db.session.commit()
        return days


def test_the_limits_bind_the_mtls_certificate_made_for_a_user(app, auth_client, create_user, capped_mtls):
    user = create_user(username=f'terms{tag()}')
    r = auth_client.post(f"/api/v2/users/{user['id']}/mtls/certificates", json={
        'mode': 'generate', 'ca_id': capped_mtls, 'name': 'laptop.mtls.test', 'validity_days': 300})
    assert r.status_code == 201, r.data
    body = r.get_json()
    cert = x509.load_pem_x509_certificate(body['data']['certificate'].encode())
    assert cert.subject.rfc4514_string() == 'CN=laptop.mtls.test'
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days == 7
    assert 'instead of the 300 requested' in ' '.join(body['meta']['notices'])
    assert _days(app, body['data']['cert_serial']) == 7


def test_a_name_too_long_for_a_common_name_is_refused(auth_client, create_user, capped_mtls):
    user = create_user(username=f'terms{tag()}')
    r = auth_client.post(f"/api/v2/users/{user['id']}/mtls/certificates", json={
        'mode': 'generate', 'ca_id': capped_mtls, 'name': 'a' * 61 + '.mtls.test', 'validity_days': 30})
    assert r.status_code == 400 and '64' in r.get_json()['message'], r.data


def test_the_limits_bind_the_mtls_certificate_of_the_account(app, auth_client, create_ca):
    ca_id = create_ca(cn=f'Terms mTLS {tag()}')['id']
    with policies_of(app, ca_id, (None, 1, None), requires_approval=False, rules=json.dumps({'max_validity_days': 7})):
        r = auth_client.post('/api/v2/mtls/certificates', json={'ca_id': ca_id, 'name': 'terms', 'validity_days': 300})
        assert r.status_code == 201, r.data
        body = r.get_json()
    assert 'instead of the 300 requested' in ' '.join(body['meta']['notices'])
    assert _days(app, body['data']['serial']) == 7

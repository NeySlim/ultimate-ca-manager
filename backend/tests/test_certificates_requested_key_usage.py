"""POST /api/v2/certificates takes a requested ``key_usage`` (#474).

The requested bits win over the template's and the certificate type's, are then
fitted to the generated key like any other KeyUsage (#327), and a value that
differs from the template's is recorded as a divergence (#258). keyCertSign and
cRLSign are CA bits an end-entity certificate cannot carry (RFC 5280 §4.2.1.3,
§4.2.1.9): refused, as is any name RFC 5280 does not define.
"""
import base64
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtensionOID

from models import Certificate, db
from models.policy import ApprovalRequest, CertificatePolicy
from services.policy_service import PolicyEvaluationService
from tests.conftest import get_json
from tests.fixtures.templates import templates_created_here_removed

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows', 'drop_new_users')

_BITS = ('digital_signature', 'content_commitment', 'key_encipherment', 'data_encipherment',
         'key_agreement', 'key_cert_sign', 'crl_sign')


@pytest.fixture(autouse=True, scope='module')
def _templates_stay_in_this_module(app):
    with templates_created_here_removed(app):
        yield


def _post(client, payload):
    return client.post('/api/v2/certificates', data=json.dumps(payload), content_type='application/json')


def _issued(app, cert_id):
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt), default_backend())
        return cert, row.template_overrides_list


def _ku(cert):
    usage = cert.extensions.get_extension_for_oid(ExtensionOID.KEY_USAGE).value
    bits = {b for b in _BITS if getattr(usage, b)}
    if usage.key_agreement:
        bits |= {b for b in ('encipher_only', 'decipher_only') if getattr(usage, b)}
    return bits


def _template(client, name, key_usage, key_type='RSA-2048'):
    r = client.post('/api/v2/templates', data=json.dumps({
        'name': name, 'template_type': 'custom', 'key_type': key_type, 'validity_days': 90,
        'digest': 'sha256', 'extensions_template': {'key_usage': key_usage, 'extended_key_usage': ['serverAuth']},
    }), content_type='application/json')
    assert r.status_code in (200, 201), r.data
    body = get_json(r)
    return body.get('data', body)['id']


class TestRequestedKeyUsage:
    def test_requested_bits_replace_the_type_profile(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 profile CA')
        r = _post(auth_client, {'cn': 'ku-sig.test', 'ca_id': ca['id'], 'validity_days': 30, 'cert_type': 'server',
                                'key_type': 'rsa', 'key_size': 2048, 'key_usage': ['digitalSignature']})
        assert r.status_code == 201, r.data
        cert, _ = _issued(app, get_json(r)['data']['id'])
        # The server profile alone would add keyEncipherment
        assert _ku(cert) == {'digital_signature'}

    def test_non_repudiation_and_content_commitment_are_one_bit(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 nr CA')
        for name in ('nonRepudiation', 'contentCommitment'):
            r = _post(auth_client, {'cn': f'ku-{name.lower()}.test', 'ca_id': ca['id'], 'validity_days': 30,
                                    'key_type': 'rsa', 'key_size': 2048, 'key_usage': ['digitalSignature', name]})
            assert r.status_code == 201, r.data
            cert, _ = _issued(app, get_json(r)['data']['id'])
            assert _ku(cert) == {'digital_signature', 'content_commitment'}

    def test_key_agreement_with_encipher_only_dropped_on_rsa(self, app, auth_client, create_ca):
        # RFC 3279 §2.3.1: an RSA end-entity key carries no keyAgreement
        ca = create_ca(cn='KU474 ka CA')
        r = _post(auth_client, {'cn': 'ku-ka.test', 'ca_id': ca['id'], 'validity_days': 30, 'key_type': 'rsa',
                                'key_size': 2048, 'key_usage': ['keyAgreement', 'encipherOnly']})
        assert r.status_code == 201, r.data
        body = get_json(r)
        cert, _ = _issued(app, body['data']['id'])
        assert _ku(cert) == {'digital_signature'}
        notes = (body.get('meta') or {}).get('notices', [])
        assert any(n.startswith('keyAgreement, encipherOnly removed') and 'digitalSignature is set' in n
                   for n in notes), notes

    def test_rsa_template_with_key_agreement_gives_a_notice(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 ka tpl CA')
        tpl = _template(auth_client, f'ku474ka-{uuid.uuid4().hex[:6]}', ['digitalSignature', 'keyAgreement'])
        r = _post(auth_client, {'cn': 'ku-katpl.test', 'ca_id': ca['id'], 'validity_days': 30,
                                'template_id': tpl, 'key_type': 'rsa', 'key_size': 2048})
        assert r.status_code == 201, r.data
        body = get_json(r)
        cert, _ = _issued(app, body['data']['id'])
        assert _ku(cert) == {'digital_signature'}
        assert any(n.startswith('keyAgreement removed') for n in (body.get('meta') or {}).get('notices', [])), body

    @pytest.mark.parametrize('usage', [['keyCertSign'], ['digitalSignature', 'cRLSign'], ['KEYCERTSIGN']])
    def test_ca_bits_are_refused(self, auth_client, create_ca, usage):
        ca = create_ca(cn='KU474 ca bits CA')
        r = _post(auth_client, {'cn': 'ku-ca.test', 'ca_id': ca['id'], 'key_usage': usage})
        assert r.status_code == 400, r.data
        assert 'end-entity' in get_json(r)['message']

    @pytest.mark.parametrize('usage', [['signEverything'], 'digitalSignature', [1], [None],
                                       ['encipherOnly'], ['digitalSignature', 'decipherOnly']])
    def test_unknown_or_malformed_values_are_refused(self, auth_client, create_ca, usage):
        ca = create_ca(cn='KU474 bad CA')
        r = _post(auth_client, {'cn': 'ku-bad.test', 'ca_id': ca['id'], 'key_usage': usage})
        assert r.status_code == 400, r.data
        assert 'key_usage' in get_json(r)['message']

    def test_refused_before_any_approval_is_queued(self, app, operator_policy, create_ca):
        client, pid, domain = operator_policy
        ca = create_ca(cn='KU474 refused approval CA')
        r = _post(client, {'cn': f'a.{domain}', 'ca_id': ca['id'], 'san_dns': [f'a.{domain}'],
                           'key_usage': ['keyCertSign']})
        assert r.status_code == 400, r.data
        with app.app_context():
            assert ApprovalRequest.query.filter_by(policy_id=pid).count() == 0

    def test_fitted_to_an_ec_key_with_a_notice(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 ec CA')
        r = _post(auth_client, {'cn': 'ku-ec.test', 'ca_id': ca['id'], 'validity_days': 30, 'key_type': 'ecdsa',
                                'key_size': 256, 'key_usage': ['digitalSignature', 'keyEncipherment']})
        assert r.status_code == 201, r.data
        body = get_json(r)
        cert, _ = _issued(app, body['data']['id'])
        assert isinstance(cert.public_key(), ec.EllipticCurvePublicKey)
        assert _ku(cert) == {'digital_signature'}
        assert any('keyEncipherment' in n for n in (body.get('meta') or {}).get('notices', [])), body.get('meta')

    def test_empty_list_keeps_the_previous_behaviour(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 empty CA')
        r = _post(auth_client, {'cn': 'ku-empty.test', 'ca_id': ca['id'], 'validity_days': 30, 'cert_type': 'server',
                                'key_type': 'rsa', 'key_size': 2048, 'key_usage': []})
        assert r.status_code == 201, r.data
        cert, _ = _issued(app, get_json(r)['data']['id'])
        assert _ku(cert) == {'digital_signature', 'key_encipherment'}


class TestOverTemplate:
    def test_request_wins_and_the_divergence_is_recorded(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 tpl CA')
        tpl = _template(auth_client, f'ku474-{uuid.uuid4().hex[:6]}', ['digitalSignature', 'keyEncipherment'])
        r = _post(auth_client, {'cn': 'ku-tpl.test', 'ca_id': ca['id'], 'template_id': tpl, 'validity_days': 90,
                                'key_usage': ['digitalSignature', 'nonRepudiation']})
        assert r.status_code == 201, r.data
        cert, overrides = _issued(app, get_json(r)['data']['id'])
        assert isinstance(cert.public_key(), rsa.RSAPublicKey)
        assert _ku(cert) == {'digital_signature', 'content_commitment'}
        assert overrides == ['key_usage']

    def test_same_bits_as_the_template_are_no_divergence(self, app, auth_client, create_ca):
        ca = create_ca(cn='KU474 tpl same CA')
        tpl = _template(auth_client, f'ku474-{uuid.uuid4().hex[:6]}', ['digitalSignature', 'keyEncipherment'])
        r = _post(auth_client, {'cn': 'ku-same.test', 'ca_id': ca['id'], 'template_id': tpl, 'validity_days': 90,
                                'key_usage': ['keyEncipherment', 'digitalSignature']})
        assert r.status_code == 201, r.data
        cert, overrides = _issued(app, get_json(r)['data']['id'])
        assert _ku(cert) == {'digital_signature', 'key_encipherment'}
        assert overrides == []

    def test_bits_the_key_drops_anyway_are_no_divergence(self, app, auth_client, create_ca):
        # Template [DS, KE] on an EC key grants DS alone, as does a request for DS
        ca = create_ca(cn='KU474 tpl ec CA')
        tpl = _template(auth_client, f'ku474ec-{uuid.uuid4().hex[:6]}', ['digitalSignature', 'keyEncipherment'],
                        key_type='EC-P256')
        r = _post(auth_client, {'cn': 'ku-ecsame.test', 'ca_id': ca['id'], 'template_id': tpl, 'validity_days': 90,
                                'key_type': 'ecdsa', 'key_size': 256, 'key_usage': ['digitalSignature']})
        assert r.status_code == 201, r.data
        cert, overrides = _issued(app, get_json(r)['data']['id'])
        assert isinstance(cert.public_key(), ec.EllipticCurvePublicKey)
        assert _ku(cert) == {'digital_signature'}
        assert overrides == []


@pytest.fixture
def operator_policy(app, create_user):
    """An approval policy on a name of its own, and an operator client it applies to."""
    from tests.test_approval_fail_closed import _operator_client
    domain = f'{uuid.uuid4().hex[:10]}.ku474.test'
    with app.app_context():
        row = CertificatePolicy(name=f'ku474-{domain}', policy_type='issuance', ca_id=None,
                                requires_approval=True, min_approvers=1, is_active=True, priority=100)
        row.set_rules({'san_restrictions': {'dns_pattern': f'*.{domain}'}})
        db.session.add(row)
        db.session.commit()
        pid = row.id
    yield _operator_client(app, create_user), pid, domain
    with app.app_context():
        for approval in ApprovalRequest.query.filter_by(policy_id=pid).all():
            db.session.delete(approval)
        db.session.delete(db.session.get(CertificatePolicy, pid))
        db.session.commit()


def test_an_approved_request_keeps_its_key_usage(app, auth_client, create_ca, operator_policy):
    _, pid, domain = operator_policy
    ca = create_ca(cn='KU474 approval CA')
    with app.app_context():
        approval = PolicyEvaluationService.create_approval_request(
            policy=db.session.get(CertificatePolicy, pid), requester_id=None, request_type='certificate',
            request_data={'ca_id': ca['id'], 'cn': f'b.{domain}', 'san_dns': [f'b.{domain}'], 'validity_days': 30,
                          'cert_type': 'server', 'key_type': 'rsa', 'key_size': 2048,
                          'key_usage': ['digitalSignature', 'dataEncipherment']})
        approval_id = approval.id
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', data='{}', content_type='application/json')
    assert r.status_code == 200, r.data
    with app.app_context():
        row = Certificate.query.filter(Certificate.subject.like(f'%b.{domain}%')).one()
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt), default_backend())
    assert _ku(cert) == {'digital_signature', 'data_encipherment'}


def _queue(app, pid, ca_id, cn, key_usage):
    with app.app_context():
        approval = PolicyEvaluationService.create_approval_request(
            policy=db.session.get(CertificatePolicy, pid), requester_id=None, request_type='certificate',
            request_data={'ca_id': ca_id, 'cn': cn, 'san_dns': [cn], 'validity_days': 30,
                          'cert_type': 'server', 'key_type': 'rsa', 'key_size': 2048, 'key_usage': key_usage})
        return approval.id


def test_the_approver_sees_the_requested_key_usage(app, auth_client, create_ca, operator_policy):
    _, pid, domain = operator_policy
    ca = create_ca(cn='KU474 summary CA')
    approval_id = _queue(app, pid, ca['id'], f's.{domain}', ['digitalSignature', 'nonRepudiation'])
    summary = get_json(auth_client.get(f'/api/v2/approvals/{approval_id}'))['data']['request_summary']
    assert summary['key_usage'] == ['digitalSignature', 'nonRepudiation']
    bare = _queue(app, pid, ca['id'], f't.{domain}', None)
    assert get_json(auth_client.get(f'/api/v2/approvals/{bare}'))['data']['request_summary']['key_usage'] == []


@pytest.mark.parametrize('stored', [['keyCertSign'], 'digitalSignature', ['signEverything']])
def test_a_stored_key_usage_never_validated_closes_the_request(app, auth_client, create_ca, operator_policy, stored):
    # A request queued before key_usage was checked: refused with the reason, never a 500
    _, pid, domain = operator_policy
    ca = create_ca(cn='KU474 stale CA')
    cn = f'z{uuid.uuid4().hex[:6]}.{domain}'
    approval_id = _queue(app, pid, ca['id'], cn, stored)
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', data='{}', content_type='application/json')
    assert r.status_code == 200, r.data
    data = get_json(r)['data']
    assert data['request_closed'] is True and data['certificate_issued'] is False
    assert 'key_usage' in data['issue_error'], data['issue_error']
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'rejected'
        assert Certificate.query.filter(Certificate.subject.like(f'%{cn}%')).count() == 0


def test_the_vote_that_completes_the_approvals_closes_a_stale_request(app, auth_client, create_ca, create_user,
                                                                       operator_policy):
    # Two approvers required: the first vote leaves the request pending, the second closes it
    _, pid, domain = operator_policy
    with app.app_context():
        db.session.get(CertificatePolicy, pid).min_approvers = 2
        db.session.commit()
    ca = create_ca(cn='KU474 two votes CA')
    cn = f'w{uuid.uuid4().hex[:6]}.{domain}'
    approval_id = _queue(app, pid, ca['id'], cn, ['keyCertSign'])
    second = app.test_client()
    admin = create_user(role='admin')
    assert second.post('/api/v2/auth/login', data=json.dumps(
        {'username': admin['username'], 'password': 'TestPass123!'}), content_type='application/json').status_code == 200
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', data='{}', content_type='application/json')
    assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
    r = second.post(f'/api/v2/approvals/{approval_id}/approve', data='{}', content_type='application/json')
    assert r.status_code == 200, r.data
    data = get_json(r)['data']
    assert data['request_closed'] is True and data['certificate_issued'] is False
    assert 'key_usage' in data['issue_error'], data['issue_error']
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'rejected'
        assert Certificate.query.filter(Certificate.subject.like(f'%{cn}%')).count() == 0

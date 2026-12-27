"""Every name of a request is judged apart, wildcards and every CN included, and the strictest approval governs. A new
request whose approvals do not combine is refused; a revocation, and a renewal without a new name, never are."""
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from services.approval_gate import NamesApprovalConflict
from services.policy_service import PolicyEvaluationService
from tests.approval_names_support import (
    BOTH, PROD, SANDBOX, certificate_row, csr_of, held, policies_of, queued, subject, tag, uploaded)
from tests.test_approval_fail_closed import _operator_client

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
PROBLEM = 'urn:ucm:problem:names-need-separate-approvals'
KEY = ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def ca_id(create_ca):
    return create_ca(cn=f'Names CA {tag()}')['id']


@pytest.fixture
def operator(app, create_user):
    return _operator_client(app, create_user)


@pytest.fixture
def policies(app):
    import contextlib
    with contextlib.ExitStack() as stack:
        yield lambda ca, *wanted, **kwargs: stack.enter_context(policies_of(app, ca, *wanted, **kwargs))


def _asks(app, ca, **names):
    with app.app_context():
        found = PolicyEvaluationService.check_approval_required(ca, **names)
        return found and found.id


def _ask(client, ca, **body):
    return client.post('/api/v2/certificates', json={'ca_id': ca, 'validity_days': 30, **body})


# --- the policy that governs

@pytest.mark.parametrize('cn, sans', [(BOTH[0], BOTH), (BOTH[1], BOTH[:1]), ('Payroll server', BOTH)])
def test_a_laxer_name_never_takes_the_place_of_the_stricter_approval(app, operator, ca_id, policies, cn, sans):
    ids = policies(ca_id, (SANDBOX, 1, None), (PROD, 2, None))
    approval_id = queued(_ask(operator, ca_id, cn=cn, san_dns=sans))
    assert held(app, ids) == [0, 1]
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).required_approvals == 2


@pytest.mark.parametrize('bulk', [False, True])
@pytest.mark.parametrize('cns', [BOTH, BOTH[::-1]])
def test_every_cn_of_a_csr_is_judged(app, operator, auth_client, ca_id, policies, cns, bulk):
    ids = policies(ca_id, (PROD, 1, None))
    csr_id = uploaded(auth_client, csr_of(KEY, subject(*cns)))
    if bulk:
        r = operator.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': ca_id})
        assert [p['id'] for p in r.get_json()['data'].get('pending_approval', [])] == [csr_id], r.data
    else:
        queued(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id}))
    assert held(app, ids) == [1]


def test_a_wildcard_is_held_by_the_policy_of_a_name_it_covers(app, operator, ca_id, policies):
    ids = policies(ca_id, ('db.prod.test', 1, None))
    queued(_ask(operator, ca_id, cn='*.prod.test', san_dns=['*.prod.test']))
    assert held(app, ids) == [1]
    assert _ask(operator, ca_id, cn='*.test.example', san_dns=['*.test.example']).status_code == 201


def _governing(*wanted, names):
    made = [CertificatePolicy(name=str(i), min_approvers=votes, approval_group_id=group, rules=json.dumps(
        {'san_restrictions': {'dns_pattern': pattern}} if pattern else {})) for i, (pattern, votes, group) in enumerate(wanted)]
    try:
        return made.index(PolicyEvaluationService.governing_policy(made, names[0], names[1:]))
    except NamesApprovalConflict:
        return 'refused'


@pytest.mark.parametrize('wanted, governs', [
    ([(PROD, 1, 1), (None, 1, 2)], 'refused'),       # two groups, a general policy like any other
    ([(PROD, 1, 1), (None, 3, None)], 'refused'),    # neither covers the other
    ([(PROD, 1, None), (None, 2, None)], 1),         # the general one asks for more
    ([(PROD, 1, None), (None, 1, 2)], 1),
    ([(PROD, 2, 1), (None, 1, None)], 0),
    ([(PROD, 1, 1), (SANDBOX, 2, 1), (None, 1, 2)], 1),
    ([(PROD, 1, 1), (SANDBOX, 1, 2), (None, 1, 1)], 'refused'),
    ([(PROD, 1, 1), (SANDBOX, 1, 2)], 'refused'),
    ([(None, 1, 2), (PROD, 5, 1)], 0)])              # first by priority, a general policy judges every name
def test_the_policy_that_governs_names_of_several(app, wanted, governs):
    with app.app_context():
        assert _governing(*wanted, names=['Payroll server', 'db.prod.test', 'bob.sandbox.test']) == governs


# --- a new request that cannot be combined

TORN = ((SANDBOX, 1, 0), (PROD, 2, 1))


@pytest.mark.parametrize('general', [False, True])
def test_a_new_request_is_refused_with_its_names_to_separate(app, operator, ca_id, policies, general):
    ids = policies(ca_id, TORN[0], (None, 1, 1) if general else TORN[1])
    r = _ask(operator, ca_id, cn=BOTH[0], san_dns=BOTH)
    body = r.get_json()
    assert r.status_code == 409 and body['type'] == PROBLEM, r.data
    assert [g['names'] for g in body['details']['groups']] == [[BOTH[0]], [BOTH[1]]]
    assert 'request a separate certificate' in body['message'] and 'the pattern example.com covers both' in body['message']
    assert held(app, ids) == [0, 0]
    for name in BOTH:
        queued(_ask(operator, ca_id, cn=name))
    assert held(app, ids) == [1, 1]


def test_a_csr_signed_alone_or_in_bulk_is_refused_the_same_way(app, operator, auth_client, ca_id, policies):
    ids = policies(ca_id, *TORN)
    csr_id = uploaded(auth_client, csr_of(KEY, subject(*BOTH)))
    alone = operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id})
    assert alone.status_code == 409 and alone.get_json()['type'] == PROBLEM, alone.data
    failed = operator.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': ca_id}).get_json()['data']['failed']
    assert [f['error'] for f in failed] == [alone.get_json()['message']]
    assert held(app, ids) == [0, 0]


# --- the names that are not DNS

@pytest.mark.parametrize('cn', ['Payroll server', 'Example, Inc.', 'Société Générale', 'bob@prod.test'])
def test_a_cn_in_free_text_never_refuses_a_dns_name(app, ca_id, policies, cn):
    ids = policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    assert _asks(app, ca_id, cn=cn, san_list=['x.sandbox.test']) == ids[0]
    assert _asks(app, ca_id, cn=cn, san_list=[]) == ids[1]


@pytest.mark.parametrize('cn', ['WIN11', 'alice', 'intranet', '*'])
def test_a_cn_of_one_label_beside_a_dns_name_never_refuses(app, ca_id, policies, cn):
    ids = policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    assert _asks(app, ca_id, cn=cn, san_list=['x.sandbox.test']) == ids[0]
    assert _asks(app, ca_id, cn=cn, san_list=[]) == ids[1]


@pytest.mark.parametrize('cn', ['secret.corp.test', 'SECRET.Corp.Test.', '*.corp.test', 'bücher.corp.test',
                                'secret。corp。test', 'secret\u200b.corp.test', 'my_host.corp.test', 'db_1.prod.test'])
def test_a_cn_that_may_name_a_host_is_judged_however_it_is_written(app, ca_id, policies, cn):
    policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    with pytest.raises(NamesApprovalConflict):
        _asks(app, ca_id, cn=cn, san_list=['x.sandbox.test'])


@pytest.mark.parametrize('body', [dict(san_upn=['administrator@corp.test']), dict(san_ip=['192.0.2.1']),
                                  dict(email='bob@corp.test')])
def test_a_name_that_is_not_dns_asks_for_more_and_never_refuses(app, operator, ca_id, policies, body):
    ids = policies(ca_id, (PROD, 1, None), (None, 2, None))
    queued(_ask(operator, ca_id, cn='x.prod.test', **body))
    assert held(app, ids) == [0, 1]
    ids = policies(ca_id, (PROD, 1, 0), (None, 2, 1), priority=0)
    with app.app_context():
        db.session.get(CertificatePolicy, ids[1]).priority = 1
        db.session.commit()
    queued(_ask(operator, ca_id, cn='x.prod.test', **body))
    assert held(app, ids) == [1, 0]


# --- a renewal without a new name

def _issued(auth_client, ca):
    r = _ask(auth_client, ca, cn=BOTH[0], san_dns=BOTH)
    assert r.status_code == 201, r.data
    return r.get_json()['data']['id']


@pytest.mark.parametrize('bulk', [False, True])
def test_a_renewal_waits_under_the_policy_of_the_most_votes(app, operator, auth_client, ca_id, policies, bulk):
    cert_id = _issued(auth_client, ca_id)
    ids = policies(ca_id, *TORN)
    if bulk:
        body = operator.post('/api/v2/certificates/bulk/renew', json={'ids': [cert_id]}).get_json()['data']
        assert not body['failed'] and len(body['pending_approval']) == 1, body
    else:
        queued(operator.post(f'/api/v2/certificates/{cert_id}/renew', json={}))
    assert held(app, ids) == [0, 1]


def test_the_scheduler_queues_it_there_too(app, auth_client, ca_id, policies, monkeypatch):
    from services.auto_renewal_service import AutoRenewalService as service
    cert_id = _issued(auth_client, ca_id)
    ids = policies(ca_id, *TORN, operations=('renewal',))
    with app.app_context():
        config = {**service.get_renewal_config(), 'enabled': True}
        monkeypatch.setattr(service, 'get_renewal_config', staticmethod(lambda: config))
        monkeypatch.setattr(service, 'waiting_certificates', staticmethod(lambda _config: {}))
        monkeypatch.setattr(service, 'get_certificates_for_renewal',
                            staticmethod(lambda: [db.session.get(Certificate, cert_id)]))
        stats = service.run_auto_renewal()
        assert stats['failed'] == stats['renewed'] == 0 and stats['queued'] == 1, stats
    assert held(app, ids) == [0, 1]


# --- a revocation is never refused

@pytest.mark.parametrize('bulk', [False, True])
def test_a_revocation_is_queued_under_the_most_demanding(app, operator, auth_client, ca_id, policies, bulk):
    cert_id = _issued(auth_client, ca_id)
    ids = policies(ca_id, *TORN)
    if bulk:
        body = operator.post('/api/v2/certificates/bulk/revoke', json={'ids': [cert_id], 'reason': 'superseded'}).get_json()['data']
        assert not body['failed'] and len(body['pending_approval']) == 1, body
    else:
        queued(operator.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'superseded'}))
    assert held(app, ids) == [0, 1]


@pytest.mark.parametrize('kind', ['ca', 'cross'])
def test_the_revocation_of_a_ca_or_of_its_cross_certificate_too(app, ca_id, policies, kind):
    from types import SimpleNamespace
    from services.approval_gate import queue_ca_revocation, queue_cross_revocation
    ids = policies(ca_id, *TORN)
    with app.app_context():
        parent = db.session.get(CA, ca_id)
        named = SimpleNamespace(id=10 ** 6, crt=None, subject=subject(*BOTH).rfc4514_string(), common_name=BOTH[0],
                                serial_number='7')
        user = SimpleNamespace(id=None, role='operator')
        if kind == 'ca':
            policy, approval = queue_ca_revocation(user, named, parent, reason='superseded')
        else:
            row = SimpleNamespace(id=1, serial_number='7', ca=named)
            policy, approval = queue_cross_revocation(user, row, parent, reason='superseded')
        assert policy.id == ids[1]
        stored = json.loads(approval.request_data)
    assert set(stored['names']) == {f'CN:{n}' for n in BOTH} and stored['trigger_names'] == ['CN:db.prod.test']


def test_a_certificate_that_does_not_read_is_still_queued_and_never_revoked_at_once(app, operator, ca_id, policies):
    ids = policies(ca_id, (SANDBOX, 1, None), (PROD, 2, None))
    with app.app_context():
        row = certificate_row(KEY, subject('x.other.test'), ca_refid=db.session.get(CA, ca_id).refid)
        row.crt = 'bm90IGEgY2VydGlmaWNhdGU='
        db.session.add(row)
        db.session.commit()
        cert_id = row.id
    queued(operator.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'keyCompromise'}))
    assert held(app, ids) == [0, 1]


# --- the limits, on every path

@pytest.mark.parametrize('cns', [BOTH, BOTH[::-1]])
def test_the_limits_of_every_cn_bind_what_a_protocol_signs(app, ca_id, policies, cns):
    from services.ca_service import CAService
    from services.policy_service import PolicyViolation
    ids = policies(ca_id, (PROD, 1, None), requires_approval=False)
    with app.app_context():
        row = db.session.get(CertificatePolicy, ids[0])
        row.rules = json.dumps({**row.get_rules(), 'allowed_key_types': ['RSA-4096']})
        db.session.commit()
        with pytest.raises(PolicyViolation, match='RSA-4096'):
            CAService.sign_csr_from_crypto(ca=db.session.get(CA, ca_id), csr=csr_of(KEY, subject(*cns)), validity_days=30)


@pytest.mark.parametrize('cns', [BOTH, BOTH[::-1]])
def test_the_limits_of_every_cn_bind_scep_and_a_renewal(app, ca_id, policies, cns):
    from services.scep.scep_service import SCEPService
    from services.cert.renewal import RenewalError, _apply_policies
    from services.hsm.ca_key_loader import get_ca_signing_key
    ids = policies(ca_id, (PROD, 1, None))
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        found, _dns = SCEPService(ca.refid)._policies_for(csr_of(KEY, subject(*cns)))
        assert ids[0] in [p.id for p in found]
        row = db.session.get(CertificatePolicy, ids[0])
        row.rules = json.dumps({**row.get_rules(), 'allowed_key_types': ['RSA-4096']})
        db.session.commit()
        cert = certificate_row(KEY, subject(*cns))
        import base64
        with pytest.raises(RenewalError, match='RSA-4096'):
            _apply_policies(cert, ca, get_ca_signing_key(ca), x509.load_pem_x509_certificate(base64.b64decode(cert.crt)), 30)


@pytest.fixture
def p384_only(app, ca_id, policies):
    """The names under prod.test are certified for EC-P384 keys only, seven days at most."""
    policies(ca_id, (PROD, 1, None), requires_approval=False, rules=json.dumps({
        'san_restrictions': {'dns_pattern': PROD}, 'allowed_key_types': ['EC-P384'], 'max_validity_days': 7}))


@pytest.mark.parametrize('cns', [BOTH, BOTH[::-1]])
def test_the_limits_of_every_cn_bind_a_csr_an_administrator_signs(app, auth_client, ca_id, p384_only, cns):
    def sign(key):
        csr_id = uploaded(auth_client, csr_of(key, subject(*cns)))
        return csr_id, auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'validity_days': 30})
    assert sign(KEY)[1].status_code in (400, 403, 422)
    csr_id, r = sign(ec.generate_private_key(ec.SECP384R1()))
    assert r.status_code == 200, r.data
    with app.app_context():
        row = db.session.get(Certificate, csr_id)
        assert (row.valid_to - row.valid_from).days in (6, 7)


@pytest.mark.parametrize('cns', [BOTH, BOTH[::-1]])
def test_the_limits_of_every_cn_choose_the_key_est_generates(app, client, ca_id, p384_only, cns):
    import base64
    from cryptography.hazmat.primitives import serialization
    from models import SystemConfig
    from utils.datetime_utils import utc_now
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        settings = dict(est_enabled='true', est_ca_refid=refid, est_username='names', est_password='names-password',
                        est_validity_days='5')
        kept = {r.key: r.value for r in SystemConfig.query.filter(SystemConfig.key.in_(settings))}

        def write(values):
            SystemConfig.query.filter(SystemConfig.key.in_(settings)).delete(synchronize_session=False)
            db.session.add_all([SystemConfig(key=k, value=v) for k, v in values.items()])
            db.session.commit()
        write(settings)
    try:
        r = client.post('/.well-known/est/serverkeygen', content_type='application/pkcs10', data=base64.b64encode(
            csr_of(KEY, subject(*cns)).public_bytes(serialization.Encoding.DER)),
            headers={'Authorization': 'Basic ' + base64.b64encode(b'names:names-password').decode()})
        assert r.status_code == 200, r.data
    finally:
        with app.app_context():
            write(kept)
    with app.app_context():
        row = Certificate.query.filter(Certificate.caref == refid, Certificate.created_at <= utc_now()).order_by(
            Certificate.id.desc()).first()
        assert x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_key().curve.name == 'secp384r1'


@pytest.mark.parametrize('cns', [BOTH, BOTH[::-1]])
def test_the_limits_of_every_cn_bind_a_cross_certificate_and_an_ocsp_responder(app, ca_id, p384_only, cns):
    import base64
    from cryptography.hazmat.primitives import hashes, serialization
    from services.ca.cross_signing import cross_sign
    from services.ocsp_responder_renewal import _renew_responder_cert
    from services.policy_service import PolicyViolation
    from utils.datetime_utils import utc_now
    from utils.key_codec import store_pem_bytes
    from datetime import timedelta
    import uuid
    name = subject(*cns)
    root = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(KEY.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(utc_now() - timedelta(days=1))
            .not_valid_after(utc_now() + timedelta(days=300))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(KEY.public_key()), critical=False)
            .sign(KEY, hashes.SHA256()))
    with app.app_context():
        issuer = db.session.get(CA, ca_id)
        other = CA(refid=str(uuid.uuid4()), descr='names', subject=name.rfc4514_string(), issuer=name.rfc4514_string(),
                   crt=base64.b64encode(root.public_bytes(serialization.Encoding.PEM)).decode(),
                   valid_from=root.not_valid_before_utc.replace(tzinfo=None),
                   valid_to=root.not_valid_after_utc.replace(tzinfo=None))
        db.session.add(other)
        db.session.commit()
        with pytest.raises(Exception, match='EC-P384'):
            cross_sign(issuer, other, validity_days=5)
        db.session.rollback()
        responder = certificate_row(KEY, name, ca_refid=issuer.refid, subject_cn=cns[0], prv=store_pem_bytes(
            KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())))
        with pytest.raises(PolicyViolation, match='EC-P384'):
            _renew_responder_cert(issuer, responder)
        db.session.rollback()


# --- the scope of a policy is found by value

@pytest.fixture
def template(app):
    with app.app_context():
        row = CertificateTemplate(name=f'names-{tag()}', template_type='custom', key_type='EC-P256', validity_days=30,
                                  digest='sha256', is_active=True, extensions_template='{}')
        db.session.add(row)
        db.session.commit()
        template_id = row.id
    yield template_id
    with app.app_context():
        db.session.rollback()
        Certificate.query.filter_by(template_id=template_id).update({'template_id': None})
        CertificatePolicy.query.filter_by(template_id=template_id).update({'template_id': None})
        CertificateTemplate.query.filter_by(id=template_id).delete()
        db.session.commit()


def _route(route, client, admin, ca, template_id, cn='scope.test'):
    if route == 'form':
        return _ask(client, ca, cn=cn, template_id=template_id)
    csr_id = uploaded(admin, csr_of(KEY, subject(cn)))
    if route == 'sign':
        return client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca, 'template_id': template_id, 'validity_days': 30})
    return client.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': ca, 'template_id': template_id})


@pytest.mark.parametrize('route', ['form', 'sign', 'bulk'])
@pytest.mark.parametrize('written', [int, str, '0{}'.format])
def test_a_template_scopes_the_request_however_its_id_is_written(app, operator, auth_client, ca_id, policies, template, route, written):
    ids = policies(ca_id, (None, 1, None), template_id=template)
    r = _route(route, operator, auth_client, str(ca_id), written(template))
    assert r.status_code == 200, r.data
    assert held(app, ids) == [1]
    with app.app_context():
        data = json.loads(ApprovalRequest.query.filter_by(policy_id=ids[0]).one().request_data)
    assert data['template_id'] == template and data['ca_id'] == ca_id


@pytest.mark.parametrize('written', [int, str])
def test_the_limits_of_a_template_bind_an_administrator_who_writes_its_id_as_a_text(app, auth_client, ca_id, policies, template, written):
    from datetime import datetime
    policies(ca_id, (None, 1, None), template_id=template, requires_approval=False, rules=json.dumps({'max_validity_days': 7}))
    data = _ask(auth_client, ca_id, cn='limits.test', template_id=written(template)).get_json()['data']
    start, end = (datetime.fromisoformat(data[f].replace('Z', '+00:00')) for f in ('valid_from', 'valid_to'))
    assert (end - start).days in (6, 7)


@pytest.mark.parametrize('route', ['form', 'sign', 'bulk'])
@pytest.mark.parametrize('template_id', ['1' * 30, 2 ** 31, '999999', 'x', '-1'])
def test_a_template_that_names_nothing_is_refused(operator, auth_client, ca_id, route, template_id):
    r = _route(route, operator, auth_client, ca_id, template_id)
    assert r.status_code == 400 and r.get_json()['message'] == 'Template not found', r.data


@pytest.mark.parametrize('bad', ['x', '1.0', True, 1.5])
def test_an_id_that_is_none_never_narrows_the_scope(app, ca_id, bad):
    with app.app_context(), pytest.raises(ValueError):
        PolicyEvaluationService.applicable_policies(ca_id, bad, 'scope.test', [])


@pytest.mark.parametrize('field', ['ca_id', 'template_id'])
def test_a_policy_is_scoped_to_what_exists(auth_client, app, ca_id, policies, template, field):
    ids = policies(ca_id, (None, 1, None))
    good = {'ca_id': ca_id, 'template_id': template}[field]
    for bad in ('x', '1' * 30, 999999):
        assert auth_client.put(f'/api/v2/policies/{ids[0]}', json={field: bad}).status_code == 400
        assert auth_client.post('/api/v2/policies', json={'name': f'scope-{tag()}', field: bad}).status_code == 400
    for same in (str(good), good, None):
        r = auth_client.put(f'/api/v2/policies/{ids[0]}', json={field: same})
        assert r.get_json()['data'][field] == (good if same else None), r.data

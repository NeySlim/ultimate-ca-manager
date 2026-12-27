"""The template and the CA of a request scope its policies whatever their JSON type, and what an approver
cannot read is never approved."""
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from services.policy_service import PolicyEvaluationService
from tests.protocol_approval_support import approval_policy, requests_of
from tests.test_approval_names import operator  # noqa: F401
from tests.test_certificate_one_name import _pem, _tag

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
TOO_LONG = '1' * 30


@pytest.fixture
def scene(app, create_ca):
    """A CA, a template, and a policy scoped to both that requires approval and allows EC keys alone."""
    ca_id = create_ca(cn=f'Scope ids CA {_tag()}')['id']
    with app.app_context():
        template = CertificateTemplate(name=f'scope-ids-{_tag()}', template_type='web_server', key_type='EC-P256',
                                       validity_days=30, digest='sha256', is_active=True, extensions_template='{}')
        db.session.add(template)
        db.session.commit()
        template_id = template.id
    with approval_policy(app, ca_id, f'scope-ids-{_tag()}') as pid:
        with app.app_context():
            db.session.get(CertificatePolicy, pid).template_id = template_id
            db.session.commit()
        yield ca_id, template_id, pid
    with app.app_context():
        db.session.delete(db.session.get(CertificateTemplate, template_id))
        db.session.commit()


def _csr_id(client, cn='scope.test', key=None):
    csr = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])).sign(key or ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    return client.post('/api/v2/csrs/upload', json={'pem': _pem(csr), 'name': _tag()}).get_json()['data']['id']


def _ask(route, client, admin, ca_id, template_id):
    if route == 'form':
        return client.post('/api/v2/certificates', json={'cn': 'scope.test', 'ca_id': ca_id, 'template_id': template_id})
    csr_id = _csr_id(admin)
    if route == 'sign':
        return client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'template_id': template_id})
    return client.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': ca_id, 'template_id': template_id})


@pytest.mark.parametrize('route', ['form', 'sign', 'bulk'])
@pytest.mark.parametrize('spelling', [int, str, '0{}'.format, ' {} '.format])
def test_a_template_scopes_the_request_however_its_id_is_written(app, scene, operator, auth_client, route, spelling):  # noqa: F811
    ca_id, template_id, pid = scene
    r = _ask(route, operator, auth_client, str(ca_id), spelling(template_id))
    if r.status_code == 400:
        assert 'template' in r.get_json()['message'].lower()
        return
    (_id, _status, data, _cert), = requests_of(app, pid)
    assert data['template_id'] == template_id and data['ca_id'] == ca_id


def test_a_template_id_written_as_a_text_is_accepted(app, scene, operator):  # noqa: F811
    ca_id, template_id, pid = scene
    assert _ask('form', operator, None, str(ca_id), str(template_id)).status_code == 200
    assert len(requests_of(app, pid)) == 1


@pytest.mark.parametrize('ids', [(int, int), (str, int), (int, str), (str, str)])
def test_the_scope_ignores_the_type_of_an_id(app, scene, ids):
    ca_id, template_id, pid = scene
    with app.app_context():
        found = PolicyEvaluationService.applicable_policies(ids[0](ca_id), ids[1](template_id), 'scope.test', [])
        assert pid in [p.id for p in found]
        held = PolicyEvaluationService.check_approval_required((ids[0](ca_id),), ids[1](template_id), 'scope.test', [])
        assert held.id == pid


@pytest.mark.parametrize('bad', ['x', '1.0', True, 1.5])
def test_an_id_that_is_none_never_narrows_the_scope(app, scene, bad):
    with app.app_context(), pytest.raises(ValueError):
        PolicyEvaluationService.applicable_policies(scene[0], bad, 'scope.test', [])


def test_the_limits_of_a_template_policy_bind_an_administrator_who_writes_its_id_as_a_text(app, scene, auth_client):
    ca_id, template_id, pid = scene
    with app.app_context():
        db.session.get(CertificatePolicy, pid).rules = json.dumps({'allowed_key_types': ['RSA-4096']})
        db.session.commit()
    for route in ('form', 'sign'):
        r = _ask(route, auth_client, auth_client, ca_id, str(template_id))
        assert r.status_code == 400 and 'RSA-4096' in r.get_json()['message'], r.data


@pytest.mark.parametrize('route', ['form', 'sign', 'bulk', 'preview'])
@pytest.mark.parametrize('template_id', [TOO_LONG, int(TOO_LONG), 2 ** 31, '999999', 'x', '-1', '１', '1.0'])
def test_a_template_that_does_not_exist_is_refused(app, scene, operator, auth_client, route, template_id):  # noqa: F811
    ca_id = scene[0]
    if route == 'preview':
        csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(
            ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
        r = auth_client.post('/api/v2/csrs/preview-sans', json={'pem': _pem(csr), 'template_id': template_id})
    else:
        r = _ask(route, operator, auth_client, ca_id, template_id)
    assert r.status_code == 400 and r.get_json()['message'] == 'Template not found', r.data
    with app.app_context():
        assert not [a for a in ApprovalRequest.query.filter_by(status='pending') if a.ca_id == ca_id]


@pytest.mark.parametrize('route', ['form', 'sign'])
def test_a_ca_id_no_column_holds_is_not_found(operator, auth_client, route):  # noqa: F811
    assert _ask(route, operator, auth_client, TOO_LONG, None).status_code in (403, 404)


def test_a_stored_request_whose_ca_id_no_column_holds_names_none(app):
    from services.approval_gate import stored_ca
    with app.app_context():
        assert stored_ca({'ca_id': TOO_LONG}) is None and stored_ca({'ca_id': int(TOO_LONG)}) is None


# --- what an approver reads

def _stored(app, pid, ca_id, request_type='csr', **data):
    with app.app_context():
        row = ApprovalRequest(request_type=request_type, policy_id=pid, ca_id=ca_id, status='pending', required_approvals=1,
                              request_data=data.pop('raw', None) or json.dumps({'ca_id': ca_id, **data}),
                              requester_comment='harmless')
        db.session.add(row)
        db.session.commit()
        return row.id


def _read(client, approval_id):
    return client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']


def test_a_template_id_no_column_holds_hides_nothing(app, scene, auth_client):
    ca_id, _template_id, pid = scene
    approval_id = _stored(app, pid, ca_id, cn='a.test', names=['CN:a.test', 'DNS:db.prod.test'], template_id=TOO_LONG)
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['names'] == ['CN:a.test', 'DNS:db.prod.test'] and summary['template_name'] is None
    assert summary['unreadable'] is False


@pytest.mark.parametrize('data', [
    dict(cn='a.test', names=['CN:a.test', 'DNS:db.prod.test'], extra_ekus=['x']),
    dict(request_type='certificate', cn='a.test', san_dns=['a.test', 'db.prod.test'])])
def test_a_request_whose_summary_fails_shows_its_names_and_is_never_approved(app, scene, auth_client, monkeypatch, data):
    from models import policy as module
    ca_id, _template_id, pid = scene
    csr_id = _csr_id(auth_client, 'a.test')
    approval_id = _stored(app, pid, ca_id, csr_id=csr_id, **data)

    def broken(_value):
        raise RuntimeError('unreadable')
    monkeypatch.setattr(module, '_extensions', broken)
    for shown in (_read(auth_client, approval_id),
                  next(r for r in auth_client.get('/api/v2/approvals').get_json()['data'] if r['id'] == approval_id)):
        summary = shown['request_summary']
        assert set(summary['names']) == {'CN:a.test', 'DNS:db.prod.test'} | (
            {'DNS:a.test'} if data.get('request_type') else set())
        assert summary['label'] == 'a.test +1' and summary['unreadable'] is True
        assert shown['decision_rights'] == {'approve': 'unreadable', 'reject': None}
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
    assert r.status_code == 409 and 'cannot be read' in r.get_json()['message'], r.data
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        assert row.status == 'pending' and row.get_approvals() == []
        assert db.session.get(Certificate, csr_id).crt is None
    assert auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'no'}).status_code == 200


@pytest.mark.parametrize('raw', ['{', '[]', '"x"'])
def test_a_request_that_does_not_parse_is_listed_and_never_approved(app, scene, auth_client, raw):
    ca_id, _template_id, pid = scene
    approval_id = _stored(app, pid, ca_id, raw=raw)
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['unreadable'] is True and summary['names'] == [] and summary['label'] is None
    assert auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).status_code == 409


def test_names_of_an_older_request_that_do_not_read_are_told(app, scene, auth_client):
    """Held before 3.13, without its names: a CSR that does not parse is not taken for one of a single name."""
    ca_id, _template_id, pid = scene
    approval_id = _stored(app, pid, ca_id, request_type='est_enroll', cn='a.test', csr='not a CSR')
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['unreadable'] is True and summary['names'] == ['CN:a.test'] and summary['label'] == 'a.test'


# --- the second certificate of a pair

def test_the_ca_of_a_second_certificate_is_found_by_its_reference(app, create_ca, scene):
    """An id given again after a restore or a deletion names another CA."""
    from services.approval_gate import _pair_names
    from types import SimpleNamespace
    ca_id, _template_id, pid = scene
    other = create_ca(cn=f'Scope ids other {_tag()}')['id']
    with app.app_context():
        refs = {i: db.session.get(CA, i).refid for i in (ca_id, other)}
        named = _pair_names(SimpleNamespace(crt=None, caref=refs[ca_id]), SimpleNamespace(crt=None, caref=refs[other]))
        assert named['related_ca_refid'] == refs[other]

        def related(**data):
            return ApprovalRequest(request_data=json.dumps({'related_names': ['CN:b.test'], **data})).related_names()[0]
        assert related(related_ca_id=ca_id, related_ca_refid=refs[other]) == other
        assert related(related_ca_id=ca_id, related_ca_refid='gone') is None
        assert related(related_ca_id=ca_id) == ca_id  # queued before it was recorded


# --- the SCEP queue

def test_the_scep_queue_reads_the_approvals_of_its_page_alone(app, scene, monkeypatch):
    from models import SCEPRequest
    from services import protocol_approval
    from services.scep import approval as module
    ca_id, _template_id, pid = scene
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        rows = [SCEPRequest(transaction_id=f'page-{_tag()}', ca_refid=refid, csr='', status='pending') for _ in range(4)]
        db.session.add_all(rows)
        db.session.commit()
        for row in rows:
            _stored(app, pid, ca_id, request_type='scep_request', scep_request_id=row.id, names=['CN:a.test'],
                    protocol_ref=protocol_approval.make_ref('scep', row.transaction_id, refid))
        read = []
        real = protocol_approval.request_data
        monkeypatch.setattr(protocol_approval, 'request_data', lambda a: read.append(a.id) or real(a))
        held = module.holding_approvals(rows[:2])
        assert set(held) == {rows[0].id, rows[1].id} and len(set(read)) == 2
        assert module.holding_approvals([]) == {}


# --- a pattern outside ASCII

@pytest.mark.parametrize('pattern, stored', [('*.münchen.test', '*.xn--mnchen-3ya.test'), ('MÜNCHEN.test', 'xn--mnchen-3ya.test'),
                                             ('.bücher.test', '.xn--bcher-kva.test'), ('*.prod.test', '*.prod.test'),
                                             ('*.', '*.')])
def test_a_pattern_is_kept_in_its_a_label_form(app, auth_client, pattern, stored):
    body = {'name': f'idn-{_tag()}', 'rules': {'san_restrictions': {'dns_pattern': pattern}}}
    r = auth_client.post('/api/v2/policies', json=body)
    pid = r.get_json()['data']['id']
    assert r.get_json()['data']['rules']['san_restrictions']['dns_pattern'] == stored
    r = auth_client.put(f'/api/v2/policies/{pid}', json={'rules': {'san_restrictions': {'dns_pattern': pattern}}})
    assert r.get_json()['data']['rules']['san_restrictions']['dns_pattern'] == stored
    auth_client.delete(f'/api/v2/policies/{pid}')


def test_a_pattern_that_is_no_domain_name_is_refused(auth_client):
    r = auth_client.post('/api/v2/policies', json={
        'name': f'idn-{_tag()}', 'rules': {'san_restrictions': {'dns_pattern': '*.mün☃chen\u0301\u200d.test'}}})
    assert r.status_code == 400 and 'dns_pattern' in r.get_json()['message'], r.data


@pytest.mark.parametrize('pattern', ['*.münchen.test', '*.xn--mnchen-3ya.test'])
@pytest.mark.parametrize('name', ['db.münchen.test', 'db.xn--mnchen-3ya.test', 'DB.MÜNCHEN.test.'])
def test_a_pattern_covers_a_name_in_either_form(pattern, name):
    """The stored form too: a pattern saved before 3.13 keeps its accents."""
    assert PolicyEvaluationService._dns_pattern_covers(pattern, name)
    assert not PolicyEvaluationService._dns_pattern_covers(pattern, 'db.munchen.test')


# --- the scope of a policy

@pytest.mark.parametrize('field', ['ca_id', 'template_id'])
def test_the_scope_of_a_policy_names_what_exists(app, scene, auth_client, field):
    ca_id, template_id, pid = scene
    good = {'ca_id': ca_id, 'template_id': template_id}[field]
    for bad in ('x', TOO_LONG, 999999, True, []):
        r = auth_client.put(f'/api/v2/policies/{pid}', json={field: bad})
        assert r.status_code == 400 and r.get_json()['details']['field'] == field, r.data
        assert auth_client.post('/api/v2/policies', json={'name': f'scope-{_tag()}', field: bad}).status_code == 400
    for same in (good, str(good), None):
        assert auth_client.put(f'/api/v2/policies/{pid}', json={field: same}).get_json()['data'][field] == (good if same else None)

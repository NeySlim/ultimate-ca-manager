"""Names under approvals that cannot be combined: a new request is refused, whatever policies cover them; a
name that is not DNS can only ask for more; a renewal that obtains no new name is never refused."""
import contextlib
import json
import types

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from models import CA, Certificate, Group, db
from models.acme_models import AcmeLocalDomain
from models.policy import CertificatePolicy
from services.approval_gate import NamesApprovalConflict
from services.approval_names import form_names, stored_names
from services.policy_service import PolicyEvaluationService
from tests.protocol_approval_support import approval_policy, approve, requests_of
from tests.test_approval_names import _directory, operator  # noqa: F401
from tests.test_certificate_one_name import _tag, groups  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
NAMES_CONFLICT_PROBLEM = 'urn:ucm:problem:names-need-separate-approvals'
SANDBOX, PROD = '*.sandbox.test', '*.prod.test'
BOTH = ['bob.sandbox.test', 'db.prod.test']


@contextlib.contextmanager
def names_policies(app, ca_id, *wanted, operations=('issuance', 'renewal')):
    """Approval policies by priority, each ``(pattern, votes, group)``, *group*: an id, True for a group of its own,
    None; yields their ids."""
    with contextlib.ExitStack() as stack:
        ids = [stack.enter_context(approval_policy(app, ca_id, f'conflict-{n}-{_tag()}', operations=list(operations)))
               for n in range(len(wanted))]
        with app.app_context():
            for priority, (pid, (pattern, votes, group)) in enumerate(zip(ids, wanted), 1):
                if group is True:
                    own = Group(name=f'conflict-{_tag()}')
                    db.session.add(own)
                    db.session.flush()
                    group = own.id
                row = db.session.get(CertificatePolicy, pid)
                row.priority, row.min_approvers, row.approval_group_id = priority, votes, group
                row.rules = json.dumps({'san_restrictions': {'dns_pattern': pattern}} if pattern else {})
            db.session.commit()
        yield ids


@pytest.fixture
def policies(app, groups):  # noqa: F811
    """``make(ca_id, *(pattern, votes, group index or None))``: the ids of these ``names_policies``."""
    with contextlib.ExitStack() as stack:
        yield lambda ca_id, *wanted, **kwargs: stack.enter_context(names_policies(app, ca_id, *(
            (pattern, votes, None if group is None else groups[group]) for pattern, votes, group in wanted), **kwargs))


def _held(app, ids):
    """How many requests wait under each policy."""
    return [len(requests_of(app, pid)) for pid in ids]


# --- a new request

@pytest.mark.parametrize('names', [('secret.corp.test', ['x.sandbox.test']), ('x.sandbox.test', ['secret.corp.test']),
                                   ('Payroll server', ['secret.corp.test', 'x.sandbox.test'])])
@pytest.mark.parametrize('security, sandbox', [((None, 2, 0), (SANDBOX, 1, 1)), ((None, 1, 0), (SANDBOX, 3, 1)),
                                               ((None, 3, None), (SANDBOX, 1, 1))])
def test_a_name_of_a_lax_pattern_never_takes_the_place_of_the_general_approval(app, create_ca, operator, policies,  # noqa: F811
                                                                              names, security, sandbox):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, sandbox, security)
    r = operator.post('/api/v2/certificates', json={'cn': names[0], 'san_dns': names[1], 'ca_id': ca_id})
    body = r.get_json()
    assert r.status_code == 409 and body['type'] == NAMES_CONFLICT_PROBLEM, r.data
    assert 'request a separate certificate' in body['message']
    assert [g['names'] for g in body['details']['groups']] == [['x.sandbox.test'], ['secret.corp.test']]
    assert 'or widen a pattern' in body['message'] and 'the pattern example.com covers both' in body['message']
    assert _held(app, ids) == [0, 0]


def test_a_csr_signed_alone_or_in_bulk_is_told_both_ways_out(app, create_ca, operator, auth_client, policies):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    csr = _request(KEY, 'x.sandbox.test', ['secret.corp.test']).public_bytes(serialization.Encoding.PEM).decode()
    csr_id = auth_client.post('/api/v2/csrs/upload', json={'pem': csr, 'name': _tag()}).get_json()['data']['id']
    alone = operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id})
    assert alone.status_code == 409 and alone.get_json()['type'] == NAMES_CONFLICT_PROBLEM
    bulk = operator.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': ca_id}).get_json()['data']['failed']
    assert [f['error'] for f in bulk] == [alone.get_json()['message']] and 'request a separate' in bulk[0]['error']


def test_the_strict_pattern_and_the_general_policy_do_not_combine_either(app, create_ca, operator, policies):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, (PROD, 3, 0), (None, 1, 1))
    ask = lambda **body: operator.post('/api/v2/certificates', json={'ca_id': ca_id, **body})  # noqa: E731
    assert ask(cn='db.prod.test', san_dns=['www.other.test']).status_code == 409
    assert ask(cn='db.prod.test').status_code == ask(cn='www.other.test').status_code == 200
    assert _held(app, ids) == [1, 1]


def test_the_refusal_names_a_few_names_of_each_policy():
    text = NamesApprovalConflict([types.SimpleNamespace(name='one'), types.SimpleNamespace(name='two')],
                                 [[f'a{i}.test' for i in range(5)], ['b\u202e.test']])
    assert '"one": a0.test, a1.test, a2.test (+2); "two": b\ufffd.test' in str(text)
    assert text.for_client('Refused') == 'Refused; request separate certificates for: a0.test, a1.test, a2.test (+2) | b\ufffd.test'


# --- a CN in free text

@pytest.mark.parametrize('cn', ['Payroll server', 'Example, Inc.', 'Société Générale', 'bob@prod.test', 'Domain Admin'])
def test_a_cn_in_free_text_never_refuses_a_dns_name(app, create_ca, policies, cn):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    with app.app_context():
        check = PolicyEvaluationService.check_approval_required
        assert check(ca_id, cn=cn, san_list=['x.sandbox.test']).id == ids[0]
        assert check(ca_id, cn=cn, san_list=[]).id == ids[1]
        assert check(ca_id, cn=[cn, 'secret.corp.test'], san_list=[]).id == ids[1]


@pytest.mark.parametrize('cn', [
    'secret.corp.test', 'secret.corp.test.', ' secret.corp.test ', 'SECRET.Corp.Test', '*.corp.test', 's*.corp.test',
    'xn--bcher-kva.corp.test', 'bücher.corp.test', 'secret。corp。test', 'ｓｅｃｒｅｔ.corp.test', 'secret\u200b.corp.test',
    'secret.corp.test\u3164', 'my_host.corp.test', 'db_1.prod.test', 'münchen.prod.test', 'd*.prod.test', 'secret.corp.999'])
def test_a_cn_that_may_name_a_host_is_judged_however_it_is_written(app, create_ca, policies, cn):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    with app.app_context(), pytest.raises(NamesApprovalConflict):
        PolicyEvaluationService.check_approval_required(ca_id, cn=cn, san_list=['x.sandbox.test'])


ONE_LABEL = ['WIN11', '1f0c7e9a-52d4-4a4e-9d0f-6d1c0f0a9b11', 'alice', 'intranet', 'intranet.', '*']


@pytest.mark.parametrize('cn', ONE_LABEL)
def test_a_cn_of_one_label_beside_a_dns_name_only_asks_for_more(app, create_ca, policies, cn):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    assert _asks(app, ca_id, cn=cn, san_list=['x.sandbox.test']) == ids[0]
    assert _asks(app, ca_id, cn=cn, san_list=[]) == ids[1]  # alone, it is the name of the host
    with pytest.raises(NamesApprovalConflict):
        _asks(app, ca_id, cn=cn, san_list=['x.sandbox.test', 'www.other.test'])
    with pytest.raises(NamesApprovalConflict):  # no DNS alternative name: judged as one
        _asks(app, ca_id, cn=[cn, 'x.sandbox.test'], san_list=[])
    with app.app_context():
        db.session.get(CertificatePolicy, ids[1]).approval_group_id = None
        db.session.get(CertificatePolicy, ids[0]).approval_group_id = None
        db.session.get(CertificatePolicy, ids[1]).min_approvers = 2
        db.session.commit()
    assert _asks(app, ca_id, cn=cn, san_list=['x.sandbox.test']) == ids[1]


def test_a_cn_of_one_label_a_pattern_covers_is_judged(app, create_ca, policies):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    policies(ca_id, (SANDBOX, 1, 0), ('intranet', 1, 1))
    with pytest.raises(NamesApprovalConflict):
        _asks(app, ca_id, cn='intranet', san_list=['x.sandbox.test'])


@pytest.mark.parametrize('cert_type', ['server', 'client', 'email', 'combined'])
@pytest.mark.parametrize('cn', ONE_LABEL[:4])
def test_the_issuance_never_copies_it_to_a_dns_name_beside_another(cert_type, cn):
    from services.trust_store.csr_operations_mixin import certificate_names
    from utils.san_parse import auto_san_buckets_from_cn
    assert auto_san_buckets_from_cn(cn, cert_type)['san_dns'] == []
    for kind in ('server_cert', 'device_cert', 'client_cert', 'email_cert', 'code_signing'):
        _subject, sans, *_ = certificate_names(_request(KEY, cn, ['x.sandbox.test']), kind)
        assert [n.value for n in sans if isinstance(n, x509.DNSName)] == ['x.sandbox.test']


def test_the_one_label_name_of_a_server_is_judged_shown_and_issued(app, create_ca, operator, auth_client, policies):  # noqa: F811
    """Without a SAN the CN gives the certificate its DNS name: a policy on that name holds the request, its
    approver reads it, the certificate carries it."""
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    pid, = policies(ca_id, ('nas', 1, None))
    r = operator.post('/api/v2/certificates', json={'cn': 'nas', 'ca_id': ca_id, 'cert_type': 'server'})
    assert r.status_code == 200 and _held(app, [pid]) == [1], r.data
    held, _, data, _ = requests_of(app, pid)[0]
    with app.app_context():
        assert form_names(data) == ['CN:nas', 'DNS:nas']
    approve(auth_client, held)
    with app.app_context():
        issued = db.session.get(Certificate, requests_of(app, pid)[0][3])
        assert json.loads(issued.san_dns) == ['nas'] and 'DNS:nas' in stored_names(issued.crt)


@pytest.mark.parametrize('path', ['form', 'csr', 'est', 'scep', 'wstep'])
def test_a_machine_named_by_one_label_is_queued(app, create_ca, operator, auth_client, policies, path):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, (SANDBOX, 1, 0), (None, 1, 1))
    csr = _request(_key(), 'WIN11', ['win11.sandbox.test'])
    if path == 'form':
        r = operator.post('/api/v2/certificates', json={'cn': 'WIN11', 'san_dns': ['win11.sandbox.test'], 'ca_id': ca_id})
        assert r.status_code == 200, r.data
    elif path == 'csr':
        pem = csr.public_bytes(serialization.Encoding.PEM).decode()
        csr_id = auth_client.post('/api/v2/csrs/upload', json={'pem': pem, 'name': _tag()}).get_json()['data']['id']
        r = operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id})
        assert r.status_code == 200, r.data
    else:
        with app.test_request_context():
            _gate(path, db.session.get(CA, ca_id), csr, None)
    assert _held(app, ids) == [1, 0]
    data = requests_of(app, ids[0])[0][2]
    assert 'CN:WIN11' in data.get('names', ['CN:WIN11']) and data['trigger_names'] == ['DNS:win11.sandbox.test']


def test_a_cn_a_pattern_covers_is_judged_whatever_its_shape(app, create_ca, policies):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    policies(ca_id, (SANDBOX, 1, 0), (PROD, 1, 1))
    with app.app_context(), pytest.raises(NamesApprovalConflict):
        PolicyEvaluationService.check_approval_required(ca_id, cn='Backend / db.prod.test', san_list=['x.sandbox.test'])


@pytest.mark.parametrize('cn', ['db.prod.test\u200b', ' db.prod.test', 'db。prod。test', 'ｄｂ.prod.test', 'DB.Prod.Test..'])
def test_a_pattern_covers_a_host_name_however_it_is_written(cn):
    assert PolicyEvaluationService._dns_pattern_covers(PROD, cn)


def test_whatever_the_issuance_copies_to_a_dns_name_is_judged():
    from utils.request_names import cn_implied_names, cn_may_be_host
    from utils.san_parse import auto_san_buckets_from_cn
    words = ['a.b', 'a.1', 'A', 'a b', 'a.b.', ' a.b ', '*.a.b', 'xn--zz.b', 'x_y.b', 'é.b', 'a@b.c', '192.0.2.1', 'a,b.c', 'a.b\n']
    for cn in words:
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
        copied = [n for n in cn_implied_names(subject, 'server_cert') if isinstance(n, x509.DNSName)]
        if copied or auto_san_buckets_from_cn(cn, 'server')['san_dns']:
            assert cn_may_be_host(cn), cn


# --- the names no pattern can cover

def _asks(app, ca_id, **names):
    with app.app_context():
        found = PolicyEvaluationService.check_approval_required(ca_id, **names)
        return found and found.id


FREE = {'upn': dict(cn='x.prod.test', san_list=['x.prod.test'], others=['UPN:administrator@corp.test']),
        'cn': dict(cn='Domain Admin', san_list=['x.prod.test']),
        'ip': dict(cn='x.prod.test', san_list=[], others=['IP:192.0.2.1'])}


@pytest.mark.parametrize('names', FREE.values(), ids=FREE)
@pytest.mark.parametrize('pattern, general, governs', [
    ((PROD, 1, None), (None, 2, None), 1), ((PROD, 1, None), (None, 2, 0), 1), ((PROD, 1, 0), (None, 2, 0), 1),
    ((PROD, 2, 0), (None, 1, None), 0), ((PROD, 1, 0), (None, 2, 1), 0), ((PROD, 1, 0), (None, 3, None), 0)])
def test_a_name_that_is_not_dns_asks_for_more_and_never_refuses(app, create_ca, policies, names, pattern, general, governs):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, pattern, general)
    assert _asks(app, ca_id, **names) == ids[governs]
    assert _asks(app, ca_id, cn='x.prod.test', san_list=['x.prod.test']) == ids[0]


def test_a_general_approval_that_covers_two_others_carries_both(app, create_ca, policies):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, (SANDBOX, 2, None), (PROD, 1, 0), (None, 2, 0))
    assert _asks(app, ca_id, cn='Payroll server', san_list=BOTH) == ids[2]
    with pytest.raises(NamesApprovalConflict):
        _asks(app, ca_id, cn=BOTH[0], san_list=BOTH)


@pytest.mark.parametrize('body', [dict(cn='x.prod.test', san_upn=['administrator@corp.test']),
                                  dict(cn='x.prod.test', san_ip=['192.0.2.1']),
                                  dict(cn='Domain Admin', san_dns=['x.prod.test'], cert_type='client'),
                                  dict(cn='x.prod.test', email='bob@corp.test')])
@pytest.mark.parametrize('route', ['form', 'csr'])  # the signature of a CSR adds no UPN
def test_the_routes_count_the_names_that_are_not_dns(app, create_ca, operator, auth_client, policies, route, body):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    ids = policies(ca_id, (PROD, 1, None), (None, 2, None))
    if route == 'form' or 'san_upn' in body:
        r = operator.post('/api/v2/certificates', json={'ca_id': ca_id, **body})
    else:
        attributes = [x509.NameAttribute(NameOID.COMMON_NAME, body['cn'])]
        if 'email' in body:
            attributes.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, body['email']))
        csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name(attributes)).sign(_key(), hashes.SHA256())
        r = auth_client.post('/api/v2/csrs/upload', json={'pem': csr.public_bytes(serialization.Encoding.PEM).decode(), 'name': _tag()})
        added = {k: v for k, v in body.items() if k.startswith('san_')}
        r = operator.post(f"/api/v2/csrs/{r.get_json()['data']['id']}/sign",
                          json={'ca_id': ca_id, 'cert_type': body.get('cert_type', 'server'), **added})
    assert r.status_code == 200, r.data
    assert _held(app, ids) == [0, 1]


@pytest.mark.parametrize('operation', ['renew', 'revoke'])
def test_a_renewal_and_a_revocation_count_them_too(app, create_ca, operator, auth_client, policies, operation):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    cert_id = auth_client.post('/api/v2/certificates', json={
        'cn': 'x.prod.test', 'san_ip': ['192.0.2.1'], 'ca_id': ca_id}).get_json()['data']['id']
    ids = policies(ca_id, (PROD, 1, None), (None, 2, None), operations=('renewal', 'revocation'))
    r = operator.post(f'/api/v2/certificates/{cert_id}/{operation}', json={'reason': 'superseded'})
    assert r.status_code == 200, r.data
    assert _held(app, ids) == [0, 1]


# --- a renewal

def _names_of(cert):
    try:
        return set(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName))
    except x509.ExtensionNotFound:
        return set()


def _issued(app, ca_id, key, cn='renewed', dns=BOTH, **kwargs):
    from services.ca_service import CAService
    with app.app_context():
        csr = x509.CertificateSigningRequestBuilder().subject_name(_directory(cn)).sign(key, hashes.SHA256())
        pem, _serial = CAService.sign_csr_from_crypto(
            ca=db.session.get(CA, ca_id), csr=csr, validity_days=30, override_san=[x509.DNSName(n) for n in dns], **kwargs)
    return x509.load_pem_x509_certificate(pem.encode())


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _request(key, cn='renewed', dns=()):
    builder = x509.CertificateSigningRequestBuilder().subject_name(_directory(cn))
    if dns:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in dns]), critical=False)
    return builder.sign(key, hashes.SHA256())


KEY = _key()
TORN = ((SANDBOX, 1, 0), (PROD, 2, 1))


@pytest.mark.parametrize('how', ['manual', 'bulk'])
def test_a_renewal_by_an_operator_waits_under_the_policy_of_the_most_votes(app, create_ca, operator, auth_client, policies, how):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    r = auth_client.post('/api/v2/certificates', json={'cn': 'renewed', 'san_dns': BOTH, 'ca_id': ca_id})
    cert_id = r.get_json()['data']['id']
    ids = policies(ca_id, *TORN)
    if how == 'manual':
        r = operator.post(f'/api/v2/certificates/{cert_id}/renew', json={})
        assert r.status_code == 200, r.data
    else:
        body = operator.post('/api/v2/certificates/bulk/renew', json={'ids': [cert_id]}).get_json()['data']
        assert not body['failed'] and len(body['pending_approval']) == 1, body
    assert _held(app, ids) == [0, 1]


def test_the_scheduler_queues_it_there_too(app, create_ca, auth_client, policies, monkeypatch):
    from services.auto_renewal_service import AutoRenewalService as service
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    cert_id = auth_client.post('/api/v2/certificates', json={'cn': 'renewed', 'san_dns': BOTH, 'ca_id': ca_id}).get_json()['data']['id']
    ids = policies(ca_id, *TORN, operations=('renewal',))
    with app.app_context():
        config = {**service.get_renewal_config(), 'enabled': True}
        monkeypatch.setattr(service, 'get_renewal_config', staticmethod(lambda: config))
        monkeypatch.setattr(service, 'get_certificates_for_renewal', staticmethod(lambda: [db.session.get(Certificate, cert_id)]))
        stats = service.run_auto_renewal()
        assert stats['failed'] == stats['renewed'] == 0, stats
    assert _held(app, ids) == [0, 1]


@pytest.mark.parametrize('dns', [(), BOTH[::-1], [*BOTH, 'new.prod.test']], ids=['kept', 'asked-again', 'one-more'])
def test_an_est_renewal(app, client, policies, est_config, dns):  # noqa: F811
    with app.app_context():
        _set_config('est_enabled', 'true')
        ca_id = CA.query.filter_by(refid=est_config['refid']).one().id
    old = _issued(app, ca_id, _key(), source='est')
    ids = policies(ca_id, *TORN)
    r = _post_csr(client, 'simplereenroll', _request(_key(), dns=dns),
                  client_cert_pem=old.public_bytes(serialization.Encoding.PEM).decode())
    if 'new.prod.test' in dns:  # refused before the policies: an EST renewal takes no new name at all
        assert r.status_code == 403 and _held(app, ids) == [0, 0]
    else:
        assert r.status_code == 202 and _held(app, ids) == [0, 1], r.data


@pytest.mark.parametrize('extra', [[], ['new.prod.test']], ids=['same', 'one-more'])
def test_a_wstep_renewal_by_certificate(app, client, policies, wstep_config, extra):  # noqa: F811
    from tests.test_protocol_approval_wstep import _pending
    from tests.test_wstep_renew_tls import _cmc_renewal, _post, _rst
    key = _key()
    old = _issued(app, wstep_config['id'], key, source='wstep')
    ids = policies(wstep_config['id'], *TORN)
    r = _post(client, _rst(_cmc_renewal(_request(_key(), dns=[*BOTH, *extra] if extra else ()), [(key, old)])), tls_cert=old)
    if extra:  # refused before the policies: a WSTEP renewal takes no new name at all
        assert r.status_code == 400 and _held(app, ids) == [0, 0]
    else:
        assert _pending(r) and _held(app, ids) == [0, 1]


@pytest.mark.parametrize('protocol', ['est', 'scep', 'wstep'])
@pytest.mark.parametrize('names, held', [(BOTH, True), (['DB.prod.test', BOTH[0]], True), ([*BOTH, 'new.prod.test'], False)],
                         ids=['same', 'case', 'one-more'])
def test_the_gate_of_each_protocol_takes_the_verified_certificate(app, create_ca, policies, protocol, names, held):
    """The certificate comes from the caller that verified it; without one, the names are those of a new request."""
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    old, csr = _issued(app, ca_id, _key()), _request(_key(), dns=names)
    ids = policies(ca_id, *TORN)
    with app.test_request_context():
        ca = db.session.get(CA, ca_id)
        for renewed in (None, old):
            _gate(protocol, ca, csr, renewed)
            assert _held(app, ids) == [0, int(held and renewed is not None)]


def _gate(protocol, ca, csr, renewed):
    if protocol == 'est':
        from api.est_protocol import _approval_gate
        from services.est_presented import NotCarried
        with contextlib.suppress(NotCarried):  # refused before the policies
            return _approval_gate(ca, csr, 'reenroll', _tag(), renewal_of=renewed)
        return None
    if protocol == 'scep':
        from services.scep.scep_service import SCEPService
        request = types.SimpleNamespace(id=None, transaction_id=_tag(), client_ip=None)
        return SCEPService(ca_refid=ca.refid)._approval_gate(request, csr, True, renewed)
    from services.protocol_approval import ApprovalsNotCombined
    from services.wstep.approval import make_gate
    with contextlib.suppress(ApprovalsNotCombined):  # a Kerberos renewal
        return make_gate(ca, operation='issue', profile=None, identity='user:one')(
            csr=csr, template=None, subject=csr.subject, san=None, renewed=renewed)


def test_a_scep_renewal_over_the_wire(app, scep_ca, policies):  # noqa: F811
    from services.scep.scep_service import SCEPService
    from tests.test_scep_renewal_challenge import _message
    from tests.test_scep_rfc8894_operations import _load_ca_material
    key = _key()
    old = _issued(app, scep_ca, key, source='scep')
    ids = policies(scep_ca, *TORN)
    with app.app_context():
        _ca, ca_cert, _ = _load_ca_material(scep_ca)
        for dns, held in (([*BOTH, 'new.prod.test'], [0, 0]), (BOTH, [0, 1])):
            message = _message(ca_cert, old, key, 17, _request(_key(), dns=dns))
            SCEPService(_ca.refid, challenge_password='', auto_approve=False).process_pkcs_req(message, '127.0.0.1')
            assert _held(app, ids) == held


SEPARATELY = 'request separate certificates for: bob.sandbox.test | db.prod.test'


def test_a_new_est_or_wstep_request_reads_its_names_apart(app, client, policies, est_config, wstep_config):  # noqa: F811
    from tests.test_est_rfc7030 import _basic_auth
    from tests.test_protocol_approval_wstep import _issue_rst
    with app.app_context():
        _set_config('est_enabled', 'true')
        est_id = CA.query.filter_by(refid=est_config['refid']).one().id
    ids = [*policies(est_id, *TORN), *policies(wstep_config['id'], *TORN)]
    csr = _request(KEY, dns=BOTH)
    r = _post_csr(client, 'simpleenroll', csr, headers=_basic_auth())
    assert r.status_code == 403 and r.data.decode().endswith(SEPARATELY) and 'conflict-' not in r.data.decode()
    r = _issue_rst(client, csr)
    assert r.status_code == 400 and SEPARATELY in r.data.decode() and 'conflict-' not in r.data.decode()
    assert _held(app, ids) == [0] * 4


def test_a_new_scep_request_reads_its_names_apart_and_is_closed(app, scep_ca, policies, monkeypatch):  # noqa: F811
    from models import SCEPRequest
    from services.scep.scep_service import SCEPService
    from tests.test_scep_renewal_challenge import _message
    from tests.test_scep_rfc8894_operations import _client_identity, _load_ca_material
    ids, told, notified = policies(scep_ca, *TORN), [], []
    real = SCEPService._create_error_response
    monkeypatch.setattr(SCEPService, '_create_error_response',
                        lambda self, info, text, **k: told.append((info, text)) or real(self, info, text, **k))
    monkeypatch.setattr(SCEPService, '_notify_intune_failure', lambda self, _txn, _csr, text: notified.append(text))
    with app.app_context():
        ca, ca_cert, _ = _load_ca_material(scep_ca)
        signer, _key_ = _client_identity('renewed', key=KEY)
        SCEPService(ca.refid, challenge_password='', auto_approve=False).process_pkcs_req(
            _message(ca_cert, signer, KEY, 19, _request(KEY, dns=BOTH)), '127.0.0.1')
        (info, text), = told
        assert info == SCEPService.FAIL_BAD_REQUEST and text.endswith(SEPARATELY) and 'conflict-' not in text
        assert notified == [text]
        assert SCEPRequest.query.filter_by(ca_refid=ca.refid, status='pending').count() == 0
    assert _held(app, ids) == [0, 0]


@pytest.mark.parametrize('case, held', [
    ('newest', True), ('replaces', True), ('one-more', False), ('one-more-replaces', False), ('first', False),
    ('other-account', False), ('other-account-replaces', False), ('revoked', False), ('expired', False), ('other-ca', False)])
def test_an_acme_renewal(app, request, client, acme_ca, policies, create_ca, case, held):  # noqa: F811
    """A renewal is what the server finds: a certificate of this account, this CA, still valid."""
    from tests.test_acme_ari import _certid_for
    from tests.test_protocol_approval_acme_renewal import DAY, age, finalize, new_account, order_status, ready, request_of
    ca_id, account = acme_ca[0], new_account(app)
    other = create_ca(cn=f'Conflict CA {_tag()}')['refid'] if case == 'other-ca' else None
    with app.app_context():
        db.session.add_all(AcmeLocalDomain(domain=d, issuing_ca_id=ca_id) for d in ('sandbox.test', 'prod.test'))
        db.session.commit()
    request.addfinalizer(lambda: _forget_domains(app))
    names = list(BOTH)
    if case != 'first':
        status, prior = order_status(client, account, names, app)
        assert status == 'valid'
    columns = {}
    with app.app_context():
        if case != 'first':
            row = _order(prior).certificate
            if 'replaces' in case:
                columns['replaces'] = _certid_for(row)
            if case == 'revoked':
                row.revoked = True
            if case == 'other-ca':
                row.caref = other
            db.session.commit()
    if case == 'expired':
        age(app, prior, elapsed=100 * DAY)
    ids = policies(ca_id, *TORN)
    asked = [*names, 'new.prod.test'] if 'one-more' in case else names
    asking = new_account(app) if 'other-account' in case else account
    order_id = ready(app, asking, asked, **columns)
    r = finalize(client, asking, order_id, request_of(asked))
    if held:
        assert r.status_code == 200 and r.get_json()['status'] == 'processing', r.data
    else:
        assert r.status_code == 403 and 'request separate certificates for: bob.sandbox.test | db.prod.test' in r.get_json()['detail']
    assert _held(app, ids) == [0, int(held)]


def _forget_domains(app):
    with app.app_context():
        AcmeLocalDomain.query.filter(AcmeLocalDomain.domain.in_(['sandbox.test', 'prod.test'])).delete()
        db.session.commit()


def _order(order_id):
    from models.acme_models import AcmeOrder
    return AcmeOrder.query.filter_by(order_id=order_id).one()


@pytest.mark.parametrize('asked, held', [
    ({}, True), ({'dns': ['A.test', 'b.test']}, True), ({'dns': ['a.test']}, True), ({'dns': ['c.w.test']}, False),
    ({'cn': 'other'}, False), ({'cn': 'a.test'}, False), ({'ip': '192.0.2.2'}, False), ({'mail': 'b@a.test'}, False),
    ({'uri': 'urn:other'}, False), ({'upn': 'b@a.test'}, False), ({'org': 'Other'}, False), ({'unit': 'Other'}, False),
    ({'org': None}, True), ({'cn': 'ren\u200bewed'}, False)])
def test_every_name_of_any_type_must_be_there_already(asked, held):
    import ipaddress
    from services.approval_names import names_of, no_new_name, sans_of
    from utils.upn_san import build_upn_other_name

    def request(cn='renewed', dns=('a.test', 'b.test', '*.w.test'), ip='192.0.2.1', mail='a@a.test', uri='urn:a',
                upn='a@a.test', org='Example', unit='IT'):
        subject = [x509.NameAttribute(NameOID.COMMON_NAME, cn), x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, unit)]
        if org:
            subject.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
        sans = [*map(x509.DNSName, dns), x509.IPAddress(ipaddress.ip_address(ip)), x509.RFC822Name(mail),
                x509.UniformResourceIdentifier(uri), build_upn_other_name(upn)]
        return x509.CertificateSigningRequestBuilder().subject_name(x509.Name(subject)).add_extension(
            x509.SubjectAlternativeName(sans), critical=False).sign(KEY, hashes.SHA256())
    new = request(**asked)
    assert no_new_name(names_of(new.subject, sans_of(new)), new.subject, request()) is held


O, OU, L, UID, DC = (NameOID.ORGANIZATION_NAME, NameOID.ORGANIZATIONAL_UNIT_NAME, NameOID.LOCALITY_NAME, NameOID.USER_ID,
                     NameOID.DOMAIN_COMPONENT)
HELD = ((NameOID.COMMON_NAME, 'a.test'), (O, 'Example'), (OU, 'IT'), (OU, 'Web'), (L, 'Paris'), (UID, 'u1'), (DC, 'corp'),
        (NameOID.TITLE, 'Engineer'), (NameOID.SERIAL_NUMBER, '42'), (NameOID.COUNTRY_NAME, 'FR'))


@pytest.mark.parametrize('asked, held', [
    (HELD, True), (HELD[::-1], True), (HELD[:3], True), ((*HELD, (OU, 'IT')), True),
    *(((*HELD[:1], (oid, 'other')), False) for oid in (O, OU, L, UID, DC, NameOID.TITLE, NameOID.SERIAL_NUMBER, NameOID.GIVEN_NAME)),
    ((*HELD[:1], (NameOID.COUNTRY_NAME, 'BE')), False), ((*HELD[:1], (O, 'IT')), False), ((*HELD[:1], (O, 'Example\u200b')), False)])
def test_the_whole_subject_must_be_there_already(asked, held):
    from cryptography.x509.name import _ASN1Type
    from services.approval_names import names_of, no_new_name

    def subject(attributes, **kwargs):
        return x509.Name([x509.NameAttribute(oid, value, **kwargs) for oid, value in attributes])
    certificate = x509.CertificateSigningRequestBuilder().subject_name(subject(HELD)).sign(KEY, hashes.SHA256())
    new = subject(asked)
    assert no_new_name(names_of(new), new, certificate) is held
    if asked is HELD:  # another string type is the same value (RFC 5280 §7.1)
        new = subject(HELD[1:3], _type=_ASN1Type.BMPString)
        assert no_new_name(names_of(subject(HELD)), new, certificate)


def test_a_cn_and_an_address_are_compared_as_names():
    """A CN that is a DNS name in another case, an address moved from the SAN to the subject: nothing new."""
    from services.approval_names import names_of, no_new_name
    san = [x509.DNSName('a.test'), x509.RFC822Name('ops@a.test')]
    certificate = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'a.test')])
                                                                       ).add_extension(x509.SubjectAlternativeName(san), critical=False).sign(KEY, hashes.SHA256())
    for cn, address, held in (('A.test', 'ops@a.test', True), ('A.test', 'other@a.test', False), ('b.test', 'ops@a.test', False),
                              ('A.test', 'Administrator', False)):  # off the mailbox syntax: an attribute, not a name
        new = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn), x509.NameAttribute(NameOID.EMAIL_ADDRESS, address)])
        assert no_new_name(names_of(new, san[:1]), new, certificate) is held


def test_a_renewal_that_changes_its_subject_is_a_new_request(app, create_ca, policies):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    old = _issued(app, ca_id, _key())
    ids = policies(ca_id, *TORN)
    for extra, held in (((NameOID.TITLE, 'Administrator'),), 0), ((), 1):
        name = x509.Name([*_directory('renewed'), *(x509.NameAttribute(*a) for a in extra)])
        csr = x509.CertificateSigningRequestBuilder().subject_name(name).add_extension(
            x509.SubjectAlternativeName([x509.DNSName(n) for n in BOTH]), critical=False).sign(_key(), hashes.SHA256())
        with app.test_request_context():
            _gate('scep', db.session.get(CA, ca_id), csr, old)
        assert _held(app, ids) == [0, held]


@pytest.mark.parametrize('state', ['revoked', 'archived', 'expired', 'other-ca'])
def test_a_certificate_that_is_no_longer_valid_renews_nothing(app, create_ca, policies, state):
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    old, csr = _issued(app, ca_id, KEY), _request(KEY, dns=BOTH)
    asked = create_ca(cn=f'Conflict CA {_tag()}')['id'] if state == 'other-ca' else ca_id
    ids = policies(asked, *TORN)
    with app.test_request_context():
        row = Certificate.query.filter_by(serial_number=str(old.serial_number)).one()
        if state == 'expired':
            row.valid_to = old.not_valid_before_utc.replace(tzinfo=None)
        elif state != 'other-ca':
            setattr(row, state, True)
        db.session.commit()
        _gate('est', db.session.get(CA, asked), csr, old)
    assert _held(app, ids) == [0, 0]


def test_the_limits_of_every_policy_still_add_up_on_a_renewal(app, create_ca, auth_client, operator, policies):  # noqa: F811
    ca_id = create_ca(cn=f'Conflict CA {_tag()}')['id']
    cert_id = auth_client.post('/api/v2/certificates', json={'cn': 'renewed', 'san_dns': BOTH, 'ca_id': ca_id}).get_json()['data']['id']
    ids = policies(ca_id, (SANDBOX, 1, 0), (PROD, 1, 1))
    with app.app_context():
        strict = db.session.get(CertificatePolicy, ids[1])
        strict.rules = json.dumps({**strict.get_rules(), 'allowed_key_types': ['EC-P256']})
        db.session.commit()
    r = operator.post(f'/api/v2/certificates/{cert_id}/renew', json={})
    approved = None
    if r.status_code == 200:
        approval_id = r.get_json()['data']['approval_id']
        approved = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'}).get_json()
    assert 'EC-P256' in json.dumps(approved or r.get_json())


from tests.test_est_rfc7030 import _post_csr, _set_config, est_config  # noqa: E402,F401
from tests.test_protocol_approval_acme import acme_ca  # noqa: E402,F401
from tests.test_protocol_approval_scep import scep_ca  # noqa: E402,F401
from tests.test_protocol_approval_wstep import wstep_config  # noqa: E402,F401

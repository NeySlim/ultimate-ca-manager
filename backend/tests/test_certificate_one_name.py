"""A certificate whose subject holds several CNs (`DC=example, CN=Users, CN=Alice`) bears one name,
the most specific one, on every row, list and message; the policies judge it by all of them, and its approvers read them all."""
import base64
import datetime
import inspect
import json
import types
import uuid

import pytest
from flask import g
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.policy import CertificatePolicy
from tests.protocol_approval_support import approval_policy

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(scope='module')
def key():
    return ec.generate_private_key(ec.SECP256R1())


def _tag():
    return uuid.uuid4().hex[:8]


def _directory(leaf, first='Users'):
    return x509.Name([x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'example'),
                      x509.NameAttribute(NameOID.COMMON_NAME, first),
                      x509.NameAttribute(NameOID.COMMON_NAME, leaf)])


def _cert(key, subject):
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject)
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'Outside CA {_tag()}')]))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
            .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256()))


def _csr(key, subject):
    return x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())


def _pem(obj):
    return obj.public_bytes(serialization.Encoding.PEM).decode()


def _stored(obj):
    return base64.b64encode(obj.public_bytes(serialization.Encoding.PEM)).decode()


# --- the rows

def test_a_certificate_written_over_another_of_its_names_takes_the_most_specific(key):
    """A restored archive, or a path that recorded another CN of the same subject."""
    row = Certificate(subject_cn='Users', crt=_stored(_cert(key, _directory('Alice'))))
    assert row.subject_cn == 'Alice'


def test_a_name_that_is_no_cn_of_the_certificate_stays(key):
    row = Certificate(subject_cn='A description', crt=_stored(_cert(key, _directory('Alice'))))
    assert row.subject_cn == 'A description'


def test_the_plain_import(app, key):
    from services.cert_service import CertificateService
    tag = _tag()
    with app.app_context():
        row = CertificateService.import_certificate(
            descr=f'import-{tag}', cert_pem=_pem(_cert(key, _directory(f'Alice {tag}'))), username='admin')
        assert row.subject_cn == row.common_name == f'Alice {tag}'


@pytest.mark.parametrize('from_request', [False, True])
def test_a_certificate_of_a_microsoft_ca(app, key, from_request):
    from api.v2.msca import _import_signed_cert
    tag = _tag()
    with app.test_request_context():
        row = None
        if from_request:
            row = Certificate(refid=str(uuid.uuid4()), descr='', csr=_stored(_csr(key, _directory(f'Alice {tag}'))))
            db.session.add(row)
            db.session.commit()
        _import_signed_cert(row, _pem(_cert(key, _directory(f'Alice {tag}'))),
                            types.SimpleNamespace(name=f'msca-{tag}', id=0), 'User', 0, announce=False)
        got = Certificate.query.filter_by(imported_from=f'msca:msca-{tag}').one()
        assert got.subject_cn == got.common_name == f'Alice {tag}'
        assert got.descr == f'MSCA: Alice {tag} (User)'


def test_a_renewal_of_the_acme_client(key):
    from services.acme.client_certificates import write_renewed
    from utils.datetime_utils import utc_now
    row = Certificate(refid='one-name', descr='kept', subject_cn='Users')
    write_renewed(row, _pem(_cert(key, _directory('Alice'))), None, utc_now())
    assert row.subject_cn == 'Alice'


def test_the_acme_server_names_the_row_and_its_description(app, create_ca, key):
    from services.acme import AcmeService
    tag = _tag()
    ca = create_ca(cn=f'One name ACME CA {tag}')
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'{n}-{tag}.example.test') for n in ('a', 'b')])
    order = types.SimpleNamespace(order_id=f'one-name-{tag}', profile=None, account_id='one-name',
                                  device_identifier=None)
    with app.app_context():
        ok, cert_id, err = AcmeService(base_url='http://localhost')._sign_certificate_with_ca(
            order, _pem(_csr(key, subject)), db.session.get(CA, ca['id']).refid)
        assert ok, err
        row = db.session.get(Certificate, cert_id)
        assert row.subject_cn == row.common_name == row.descr == f'b-{tag}.example.test'


def test_a_request_submitted_again(app, auth_client, create_ca, key):
    tag = _tag()
    csr = _csr(key, _directory(f'Alice {tag}'))
    ca_id = create_ca(cn=f'One name resubmit CA {tag}')['id']
    r = auth_client.post('/api/v2/csrs/upload', json={'pem': _pem(csr), 'name': f'again-{tag}'})
    csr_id = r.get_json()['data']['id']
    r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'cert_type': 'client'})
    assert r.status_code == 200, r.data
    r = auth_client.post(f'/api/v2/csrs/{csr_id}/resubmit')
    assert r.status_code in (200, 201), r.data
    with app.app_context():
        again = Certificate.query.filter(Certificate.descr == f'again-{tag}', Certificate.crt.is_(None)).one()
        assert again.subject_cn == again.common_name == f'Alice {tag}'


def test_a_certificate_the_acme_proxy_relays(app, key, monkeypatch):
    from models import AcmeClientOrder
    from tests.test_acme_import_events import UPSTREAM, _make_service, _proxy_download, ensure_acme_account
    tag = _tag()
    url = f'{UPSTREAM}/cert/{tag}'
    with app.app_context():
        ensure_acme_account(None)
        order = AcmeClientOrder(domains=json.dumps(['relayed.test']), status='valid', is_proxy_order=True,
                                upstream_order_url=f'{url}/order', certificate_url=url)
        db.session.add(order)
        db.session.commit()
        _proxy_download(app, monkeypatch, _make_service(app), url, _pem(_cert(key, _directory(f'Alice {tag}'))))
        try:
            row = db.session.get(Certificate, order.certificate_id)
            assert row.descr == row.subject_cn == f'Alice {tag}'
        finally:
            db.session.delete(order)
            db.session.commit()


# --- the names shown

def test_the_key_matcher(auth_client, key):
    r = auth_client.post('/api/v2/tools/match-keys', json={
        'certificate': _pem(_cert(key, _directory('Alice'))), 'csr': _pem(_csr(key, _directory('Alice')))})
    assert [item['cn'] for item in r.get_json()['data']['items']] == ['Alice', 'Alice']


def test_the_https_certificate(auth_client, monkeypatch, tmp_path, key):
    cert = (x509.CertificateBuilder().subject_name(_directory('Console')).issuer_name(_directory('Issuer'))
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(datetime.datetime(2026, 1, 1)).not_valid_after(datetime.datetime(2036, 1, 1))
            .sign(key, hashes.SHA256()))
    path = tmp_path / 'https.pem'
    path.write_text(_pem(cert))
    monkeypatch.setenv('HTTPS_CERT_PATH', str(path))
    data = auth_client.get('/api/v2/system/https/cert-info').get_json()['data']
    assert (data['common_name'], data['issuer']) == ('Console', 'Issuer')


def test_the_cas_of_a_pkcs12(key):
    from api.v2.certificates.export import _named_cas
    assert _named_cas([_cert(key, _directory('Issuing CA', 'PKI'))])[0].friendly_name == b'Issuing CA'


def test_the_certificate_a_client_presents(key):
    from services.certificate_parser import CertificateParser
    assert CertificateParser.extract_certificate_info(_cert(key, _directory('Alice')))['common_name'] == 'Alice'


@pytest.mark.parametrize('covered', ['leaf', 'first'])
def test_a_key_generated_over_est_follows_the_policies_of_every_cn(app, client, create_ca, key, covered):
    """The key is generated in a type the policy of any CN allows; the audit names the certificate."""
    from models import AuditLog
    from models.system_config import SystemConfig
    from tests.test_est_serverkeygen_cms import EST_PASSWORD, EST_USER, _basic_auth, _post_csr
    tag = _tag()
    ca = create_ca(cn=f'One name EST CA {tag}')
    refid = ca['refid']
    leaf, first = (f'{tag}.prod.test', 'Users') if covered == 'leaf' else (f'Alice {tag}', f'{tag}.prod.test')
    wanted = {'est_enabled': 'true', 'est_ca_refid': refid, 'est_username': EST_USER, 'est_password': EST_PASSWORD}
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in wanted}

    def write(values):
        with app.app_context():
            for k, v in values.items():
                SystemConfig.query.filter_by(key=k).delete()
                if v is not None:
                    db.session.add(SystemConfig(key=k, value=v))
            db.session.commit()
    write(wanted)
    with app.app_context():
        policy = _policy(ca['id'], f'one-name-{tag}', '*.prod.test', requires_approval=False, rules=json.dumps(
            {'san_restrictions': {'dns_pattern': '*.prod.test'}, 'allowed_key_types': ['EC-P384']}))
        db.session.add(policy)
        db.session.commit()
        policy_id = policy.id
    try:
        r = _post_csr(client, 'serverkeygen', _csr(key, _directory(leaf, first)), headers=_basic_auth())
        assert r.status_code == 200, r.data
        with app.app_context():
            assert AuditLog.query.filter_by(action='est_serverkeygen_request', resource_name=leaf).count() == 1
    finally:
        with app.app_context():
            db.session.delete(db.session.get(CertificatePolicy, policy_id))
            db.session.commit()
        write(before)


@pytest.mark.parametrize('path', ['scep', 'renewal', 'signing', 'csr'])
def test_the_notice_of_a_refused_rule(app, create_ca, key, monkeypatch, path):
    """The policy covers another CN, its message names the certificate."""
    from services import policy_notifications
    said = []
    monkeypatch.setattr(policy_notifications, 'violation', lambda _p, _r, context=None: said.append(context['subject']))
    tag = _tag()
    subject = _directory('Alice', 'users.first.test')
    ca_id = create_ca(cn=f'One name notice CA {tag}')['id']
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        policy = CertificatePolicy(name=f'one-name-notice-{tag}', policy_type='issuance', ca_id=ca.id, is_active=True,
                                   requires_approval=False, priority=1, notify_on_violation=True,
                                   operations=json.dumps(['issuance', 'renewal']),
                                   rules=json.dumps({'san_restrictions': {'dns_pattern': '*.first.test'},
                                                     'allowed_key_types': ['RSA-4096']}))
        db.session.add(policy)
        db.session.commit()
        try:
            if path == 'scep':
                from services.scep.scep_service import SCEPService
                assert SCEPService(ca_refid=ca.refid)._policy_signing_hash(_csr(key, subject))[1]
            else:
                from utils.key_codec import load_pem_bytes
                ca_key = serialization.load_pem_private_key(load_pem_bytes(ca.prv, context='test'), None)
                if path == 'renewal':
                    from services.cert.renewal import RenewalError, _apply_policies
                    with pytest.raises(RenewalError):
                        _apply_policies(Certificate(descr='x'), ca, ca_key, _cert(key, subject), 86400)
                elif path == 'csr':
                    from api.v2.csrs import _policy_rule_refusal
                    assert _policy_rule_refusal(ca, Certificate(csr=_stored(_csr(key, subject))), None, 86400)[0]
                else:
                    from services.ca_service import CAService
                    from services.policy_service import PolicyViolation
                    # A SAN of its own: the CN is not added to it, and brings the policy by itself
                    csr = (x509.CertificateSigningRequestBuilder().subject_name(subject)
                           .add_extension(x509.SubjectAlternativeName([x509.DNSName('alice.other.test')]), critical=False)
                           .sign(key, hashes.SHA256()))
                    with pytest.raises(PolicyViolation):
                        CAService.sign_csr_from_crypto(ca=ca, csr=csr, validity_days=5, source='est',
                                                       cert_type='client_cert')
        finally:
            db.session.rollback()
            db.session.delete(policy)
            db.session.commit()
    assert said and set(said) == {'Alice'}


# --- the decisions

def _policy(ca_id, name, pattern, **columns):
    return CertificatePolicy(**{**dict(name=name, policy_type='issuance', ca_id=ca_id, is_active=True,
                                       requires_approval=True, min_approvers=1, priority=1, notify_on_violation=False,
                                       operations=json.dumps(['issuance', 'renewal', 'revocation']),
                                       rules=json.dumps({'san_restrictions': {'dns_pattern': pattern}})), **columns})


@pytest.fixture
def scoped_ca(app, create_ca):
    """A CA whose approval policy covers the names of `*.prod.test`."""
    tag = _tag()
    ca = create_ca(cn=f'One name policy CA {tag}')
    with approval_policy(app, ca['id'], f'one-name-{tag}', operations=['issuance', 'renewal', 'revocation']) as pid:
        with app.app_context():
            db.session.get(CertificatePolicy, pid).rules = json.dumps({'san_restrictions': {'dns_pattern': '*.prod.test'}})
            db.session.commit()
        yield ca['id'], pid


# The covered CN first (3.12 held it, naming another) or last (3.12 let it through)
ORDERS = [('bob.sandbox.test', 'db.prod.test'), ('db.prod.test', 'bob.sandbox.test')]


def _asked(protocol, app, ca, csr, subject):
    if protocol == 'wstep':
        from services.wstep.approval import make_gate
        return make_gate(ca, operation='issue', profile=None, identity='user:one')(
            csr=csr, template=None, subject=subject, san=None)
    if protocol == 'est':
        from api.est_protocol import _approval_gate
        return _approval_gate(ca, csr, 'enroll', 'basic:one')[0]
    if protocol == 'scep':
        from services.scep.scep_service import SCEPService
        request = types.SimpleNamespace(id=None, transaction_id=_tag(), client_ip=None)
        return SCEPService(ca_refid=ca.refid)._approval_gate(request, csr, False)[0]
    from models.acme_models import AcmeAccount, AcmeOrder
    from services.acme import AcmeService
    account = AcmeAccount(jwk='{}', jwk_thumbprint=uuid.uuid4().hex, status='valid')
    db.session.add(account)
    db.session.flush()
    order = AcmeOrder(account_id=account.account_id, status='processing', identifiers='[]')
    db.session.add(order)
    db.session.commit()
    return AcmeService(base_url='http://localhost')._approval_gate(order, csr, _pem(csr), ca.refid)[0]


def _read(app, pid):
    """What the approvers of *pid* read of its requests: name, all of them, comment."""
    from models.policy import ApprovalRequest
    with app.app_context():
        rows = ApprovalRequest.query.filter_by(policy_id=pid).order_by(ApprovalRequest.id).all()
        for row in rows:
            assert row.naming()['request_summary']['label'] == row.to_dict()['request_summary']['label']
            assert row.to_dict()['request_summary']['trigger_names'][0] == 'CN:db.prod.test'
        # A CN that is a host name is also a DNS name of what is signed
        return [(row.to_dict()['request_summary']['cn'],
                 [n for n in row.to_dict()['request_summary']['names'] if n.startswith('CN:')],
                 row.requester_comment) for row in rows]


@pytest.mark.parametrize('leaf, first', ORDERS)
@pytest.mark.parametrize('protocol', ['wstep', 'est', 'scep', 'acme'])
def test_a_protocol_request_is_judged_and_shown_by_every_cn(app, scoped_ca, key, protocol, leaf, first):
    ca_id, pid = scoped_ca
    subject = _directory(leaf, first)
    with app.test_request_context():
        assert _asked(protocol, app, db.session.get(CA, ca_id), _csr(key, subject), subject) is not None
    (cn, names, comment), = _read(app, pid)
    assert (cn, names) == (leaf, [f'CN:{leaf}', f'CN:{first}'])
    assert comment.endswith(f'{leaf}, {first}' if first == 'db.prod.test' else f'{leaf} +1')


@pytest.mark.parametrize('leaf, first', ORDERS)
def test_an_operator_s_request_is_judged_and_shown_by_every_cn(app, scoped_ca, key, leaf, first, monkeypatch):
    from api.v2.csrs import _approval_for_csr
    from services import policy_notifications
    from services.approval_gate import queue_ca_revocation, queue_renewal, queue_revocation
    ca_id, pid = scoped_ca
    subject = _directory(leaf, first)
    said = []
    monkeypatch.setattr(policy_notifications, '_dispatch', lambda _p, _k, _r, details: said.append(details['subject']))
    with app.app_context():
        db.session.get(CertificatePolicy, pid).notify_on_violation = True
        ca = db.session.get(CA, ca_id)
        cert = _cert(key, subject)
        row = Certificate(refid=str(uuid.uuid4()), descr='one name', caref=ca.refid, crt=_stored(cert),
                          csr=_stored(_csr(key, subject)), subject=subject.rfc4514_string(), serial_number=str(cert.serial_number))
        sub = CA(refid=str(uuid.uuid4()), descr='one name', caref=ca.refid, crt=_stored(cert), subject=row.subject)
        db.session.add_all([row, sub])
        db.session.commit()
        user = types.SimpleNamespace(id=None, username='one')
        assert queue_renewal(user, row, validity_days=30)[1] is not None
        assert queue_revocation(user, row, reason='superseded')[1] is not None
        assert _approval_for_csr(user, ca, row, {}, 86400, 'client_cert', [])[1] is not None
        assert queue_ca_revocation(user, sub, ca, reason='superseded')[1] is not None
    read = _read(app, pid)
    assert [r[:2] for r in read] == [(leaf, [f'CN:{leaf}', f'CN:{first}'])] * 4
    assert all((f'{leaf}, {first}' if first == 'db.prod.test' else f'{leaf} +1') in text for text in [r[2] for r in read] + said) and len(said) == 4


def test_a_request_with_one_cn_lists_no_other(app, scoped_ca, key):
    from api.v2.csrs import _approval_for_csr
    ca_id, pid = scoped_ca
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'db.prod.test')])
    with app.app_context():
        assert _approval_for_csr(types.SimpleNamespace(id=None, username='one'), db.session.get(CA, ca_id),
                                 Certificate(csr=_stored(_csr(key, name))), {}, 86400, 'client_cert', [])[1]
    assert _read(app, pid) == [('db.prod.test', ['CN:db.prod.test'], 'Certificate request: db.prod.test')]


@pytest.fixture
def lax(app, scoped_ca):
    """A second approval policy, first by priority, over `*.sandbox.test`; returns a setter of both."""
    ca_id, pid = scoped_ca
    with app.app_context():
        policy = _policy(ca_id, f'one-name-lax-{_tag()}', '*.sandbox.test', priority=0)
        db.session.add(policy)
        db.session.commit()
        lax_id = policy.id

    def write(strict, other):
        with app.app_context():
            for policy_id, columns in ((pid, strict), (lax_id, other)):
                for k, v in columns.items():
                    setattr(db.session.get(CertificatePolicy, policy_id), k, v)
            db.session.commit()
    yield ca_id, pid, write
    with app.app_context():
        from models.policy import ApprovalRequest
        ApprovalRequest.query.filter_by(policy_id=lax_id).delete()
        db.session.delete(db.session.get(CertificatePolicy, lax_id))
        db.session.commit()


@pytest.fixture
def groups(app):
    from models import Group
    with app.app_context():
        rows = [Group(name=f'one-name-{n}-{_tag()}') for n in (1, 2)]
        db.session.add_all(rows)
        db.session.commit()
        ids = [g.id for g in rows]
    yield ids
    with app.app_context():
        CertificatePolicy.query.filter(CertificatePolicy.approval_group_id.in_(ids)).update(
            {CertificatePolicy.approval_group_id: None}, synchronize_session=False)
        Group.query.filter(Group.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


@pytest.mark.parametrize('leaf, first', ORDERS)
@pytest.mark.parametrize('stricter', ['votes', 'group'])
def test_a_second_cn_never_chooses_a_laxer_approval(app, lax, groups, key, stricter, leaf, first):
    """Each CN has its policy, the first by priority; the one asking for more governs the request."""
    ca_id, pid, write = lax
    write({'min_approvers': 2} if stricter == 'votes' else {'approval_group_id': groups[0]}, {})
    subject = _directory(leaf, first)
    with app.test_request_context():
        approval = _asked('est', app, db.session.get(CA, ca_id), _csr(key, subject), subject)
        assert approval.status_code == 202
    assert len(_read(app, pid)) == 1


def test_an_exemption_that_applies_to_none_leaves_the_stricter_approval(app, lax, key):
    from services.protocol_approval import gate_protocol_issuance
    ca_id, pid, write = lax
    write({'min_approvers': 2}, {})
    with app.app_context():
        held = gate_protocol_issuance('acme', ca=db.session.get(CA, ca_id), cn=list(ORDERS[0]), csr_pem=_pem(_csr(key, _directory(*ORDERS[0]))),
                                      identity='account one', protocol_ref=_tag(), still_holding=lambda policies: policies)
        assert held.policy_id == pid


@pytest.mark.parametrize('leaf, first', ORDERS)
def test_cns_under_policies_neither_of_which_covers_the_other_are_refused(app, lax, groups, key, leaf, first):
    """Two groups: one request cannot carry both decisions, as for a related pair."""
    from api.v2.csrs import _approval_for_csr
    from services.approval_gate import PairApprovalConflict, revocation_policy_for
    from services.policy_service import PolicyEvaluationService
    from services.protocol_approval import ApprovalGateUnavailable, gate_protocol_issuance
    ca_id, pid, write = lax
    write({'approval_group_id': groups[0], 'min_approvers': 2}, {'approval_group_id': groups[1], 'min_approvers': 3})
    csr = _csr(key, _directory(leaf, first))
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        user = types.SimpleNamespace(id=None, username='one', role='operator')
        with pytest.raises(PairApprovalConflict):
            _approval_for_csr(user, ca, Certificate(csr=_stored(csr)), {}, 86400, 'client_cert', [])
        with pytest.raises(ApprovalGateUnavailable):
            gate_protocol_issuance('est', ca=ca, cn=[leaf, first], csr_pem=_pem(csr), identity='basic:one', protocol_ref=_tag())
        # An exempted policy takes no part: the one that remains governs
        held = gate_protocol_issuance('est', ca=ca, cn=[leaf, first], csr_pem=_pem(csr), identity='basic:one',
                                      protocol_ref=_tag(), still_holding=lambda ps: [p for p in ps if p.id == pid])
        assert held.policy_id == pid
        assert gate_protocol_issuance('est', ca=ca, cn=[leaf, first], csr_pem=_pem(csr), identity='basic:one',
                                      protocol_ref=_tag(), still_holding=lambda ps: []) is None
        # Who cannot queue a request is still told that one is needed
        row = Certificate(caref=ca.refid, crt=_stored(_cert(key, _directory(leaf, first))))
        assert revocation_policy_for(row) is not None
        assert PolicyEvaluationService.check_approval_required(ca_id, cn=leaf) is not None


def test_the_routes_say_so(app, lax, groups, key, auth_client, create_user, create_ca):
    from tests.conftest import get_json
    ca_id, _pid, write = lax
    write({'approval_group_id': groups[0]}, {'approval_group_id': groups[1]})
    r = auth_client.post('/api/v2/csrs/upload', json={'pem': _pem(_csr(key, _directory(*ORDERS[0]))), 'name': _tag()})
    csr_id = get_json(r)['data']['id']
    operator = app.test_client()
    name = f'one-{_tag()}'
    create_user(username=name, password='Operator-Pass-123!', role='operator')
    assert operator.post('/api/v2/auth/login', json={'username': name, 'password': 'Operator-Pass-123!'}).status_code == 200
    r = operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'cert_type': 'client'})
    assert r.status_code == 409 and 'different policies' in get_json(r)['message'], r.data
    r = operator.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': ca_id})
    assert 'different policies' in json.dumps(get_json(r)), r.data
    sub_id = create_ca(cn=f'One name sub {_tag()}', type='intermediate', parentCAId=ca_id)['id']
    with app.app_context():
        db.session.get(CA, sub_id).subject = _directory(*ORDERS[0]).rfc4514_string()
        db.session.commit()
    r = operator.post(f'/api/v2/cas/{sub_id}/revoke', json={'reason': 'superseded'})
    assert r.status_code == 409 and 'different policies' in get_json(r)['message'], r.data


@pytest.mark.parametrize('leaf, first', ORDERS)
def test_the_renewal_of_an_ocsp_responder_is_judged_by_every_cn(app, create_ca, key, leaf, first):
    from services.ocsp_responder_renewal import _renew_responder_cert
    from services.policy_service import PolicyViolation
    from utils.key_codec import store_pem_bytes
    tag = _tag()
    subject = _directory(leaf, first)
    with app.app_context():
        ca = db.session.get(CA, create_ca(cn=f'One name OCSP CA {tag}')['id'])
        policy = CertificatePolicy(name=f'one-name-ocsp-{tag}', policy_type='issuance', ca_id=ca.id, is_active=True,
                                   requires_approval=False, priority=1, notify_on_violation=False,
                                   rules=json.dumps({'san_restrictions': {'dns_pattern': '*.prod.test'},
                                                     'allowed_key_types': ['RSA-4096']}))
        row = Certificate(refid=str(uuid.uuid4()), descr='responder', caref=ca.refid,
                          crt=_stored(_cert(key, subject)), subject=subject.rfc4514_string(),
                          valid_from=datetime.datetime(2026, 1, 1), valid_to=datetime.datetime(2026, 4, 1),
                          prv=store_pem_bytes(key.private_bytes(
                              serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())))
        db.session.add_all([policy, row])
        db.session.commit()
        assert row.subject_cn == leaf
        try:
            with pytest.raises(PolicyViolation):
                _renew_responder_cert(ca, row)
        finally:
            db.session.rollback()
            db.session.delete(policy)
            db.session.commit()


def _ca_certificate(key, subject):
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=900))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))


@pytest.mark.parametrize('leaf, first', ORDERS)
@pytest.mark.parametrize('path', ['cross', 'reissue'])
def test_the_certificate_of_a_ca_is_judged_by_every_cn(app, create_ca, path, leaf, first):
    """A cross-signature under the policies of its issuer, a root's reissue under those of every CA."""
    from cryptography.hazmat.primitives.asymmetric import rsa
    from services.ca.cross_signing import cross_sign
    from services.ca.serial_reissue import _signing_hash
    issuer_id = create_ca(cn=f'One name issuer {_tag()}')['id']
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = _ca_certificate(key, _directory(leaf, first))
    with app.app_context():
        policy = _policy(issuer_id if path == 'cross' else None, f'one-name-{_tag()}', '*.prod.test',
                         requires_approval=False,
                         rules=json.dumps({'san_restrictions': {'dns_pattern': '*.prod.test'}, 'allowed_key_types': ['RSA-4096']}))
        subject = CA(refid=str(uuid.uuid4()), descr='one name', crt=_stored(cert), subject=cert.subject.rfc4514_string(),
                     serial_number=str(cert.serial_number))
        db.session.add_all([policy, subject])
        db.session.commit()
        try:
            with pytest.raises(Exception, match='RSA-2048'):
                if path == 'cross':
                    cross_sign(db.session.get(CA, issuer_id), subject)
                else:
                    _signing_hash(subject, cert, key)
        finally:
            db.session.rollback()
            db.session.delete(policy)
            db.session.delete(subject)
            db.session.commit()


@pytest.mark.parametrize('path', ['ca-reason', 'cross', 'cross-reason'])
def test_a_conflict_on_a_ca_or_its_cross_certificate_is_told(app, create_ca, monkeypatch, path):
    from api.v2.cas import cross_certificates, crud
    from services import approval_gate
    from services.ca import cross_certs

    def conflict(*_a, **_k):
        raise approval_gate.NamesApprovalConflict([CertificatePolicy(name='one'), CertificatePolicy(name='two')])
    ca_id = create_ca(cn=f'One name told {_tag()}')['id']
    row = types.SimpleNamespace(id=1, revoked=False)
    monkeypatch.setattr(approval_gate, 'queue_ca_revocation', conflict)
    monkeypatch.setattr(approval_gate, 'queue_cross_revocation', conflict)
    monkeypatch.setattr(crud.CAService, 'revocation_reason_record', lambda *_a: (None, None))
    monkeypatch.setattr(cross_certs, 'reason_record', lambda *_a: (None, None))
    monkeypatch.setattr(cross_certs, 'issuer_of', lambda _r: db.session.get(CA, ca_id))
    monkeypatch.setattr(cross_certs, 'published_record', lambda *_a: None)
    monkeypatch.setattr(cross_certificates, '_ca_and_row',
                        lambda *_a: (db.session.get(CA, ca_id), row, None))
    with app.test_request_context(json={'reason': 'superseded'}):
        g.current_user = types.SimpleNamespace(id=None, username='one', role='operator')
        if path == 'ca-reason':
            answer = crud._give_revocation_reason(db.session.get(CA, ca_id), 'superseded', {})
        elif path == 'cross-reason':
            answer = cross_certificates._give_reason(None, row, 'superseded', {})
        else:
            answer = inspect.unwrap(cross_certificates.revoke_cross_certificate)(ca_id, 1)
        response = app.make_response(answer)
        assert response.status_code == 409 and '"one", "two"' in response.get_json()['message']

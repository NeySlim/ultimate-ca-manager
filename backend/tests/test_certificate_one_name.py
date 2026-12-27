"""A certificate whose subject holds several CNs (`DC=example, CN=Users, CN=Alice`) bears one name,
the most specific one, on every row, list and message; the policies keep judging it by its first CN."""
import base64
import datetime
import json
import types
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.policy import CertificatePolicy
from tests.protocol_approval_support import approval_policy, requests_of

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


def test_the_audit_of_an_est_key_generation(app, client, create_ca, key, monkeypatch):
    from models import AuditLog
    from models.system_config import SystemConfig
    from tests.test_est_serverkeygen_cms import EST_PASSWORD, EST_USER, _basic_auth, _post_csr
    tag = _tag()
    refid = create_ca(cn=f'One name EST CA {tag}')['refid']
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
    try:
        r = _post_csr(client, 'serverkeygen', _csr(key, _directory(f'Alice {tag}')), headers=_basic_auth())
        assert r.status_code == 200, r.data
        with app.app_context():
            assert AuditLog.query.filter_by(action='est_serverkeygen_request', resource_name=f'Alice {tag}').count() == 1
    finally:
        write(before)


@pytest.mark.parametrize('path', ['scep', 'renewal', 'signing'])
def test_the_notice_of_a_refused_rule(app, create_ca, key, monkeypatch, path):
    """The policy covers the first CN, its message names the certificate."""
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
                else:
                    from services.ca_service import CAService
                    from services.policy_service import PolicyViolation
                    with pytest.raises(PolicyViolation):
                        CAService.sign_csr_from_crypto(ca=ca, csr=_csr(key, subject), validity_days=5, source='est',
                                                       cert_type='client_cert')
        finally:
            db.session.rollback()
            db.session.delete(policy)
            db.session.commit()
    assert said and set(said) == {'Alice'}


# --- the decisions

@pytest.fixture
def scoped_ca(app, create_ca):
    """A CA whose approval policy covers the names of `*.first.test`, the first CN of the requests."""
    tag = _tag()
    ca = create_ca(cn=f'One name policy CA {tag}')
    with approval_policy(app, ca['id'], f'one-name-{tag}', operations=['issuance', 'renewal', 'revocation']) as pid:
        with app.app_context():
            db.session.get(CertificatePolicy, pid).rules = json.dumps({'san_restrictions': {'dns_pattern': '*.first.test'}})
            db.session.commit()
        yield ca['id'], pid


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


@pytest.mark.parametrize('protocol', ['wstep', 'est', 'scep', 'acme'])
def test_a_protocol_request_is_judged_by_its_first_cn_and_shown_by_its_name(app, scoped_ca, key, protocol):
    ca_id, pid = scoped_ca
    subject = _directory('Alice', 'users.first.test')
    with app.test_request_context():
        assert _asked(protocol, app, db.session.get(CA, ca_id), _csr(key, subject), subject) is not None
    (_id, _status, data, _cert_id), = requests_of(app, pid)
    assert data['cn'] == 'Alice'


def test_an_operator_s_request_is_judged_by_its_first_cn_and_shown_by_its_name(app, scoped_ca, key):
    from api.v2.csrs import _approval_for_csr
    from services.approval_gate import queue_renewal, queue_revocation
    ca_id, pid = scoped_ca
    subject = _directory('Alice', 'users.first.test')
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        cert = _cert(key, subject)
        row = Certificate(refid=str(uuid.uuid4()), descr='one name', caref=ca.refid, crt=_stored(cert),
                          csr=_stored(_csr(key, subject)), subject=subject.rfc4514_string(), serial_number=str(cert.serial_number))
        db.session.add(row)
        db.session.commit()
        user = types.SimpleNamespace(id=None, username='one')
        assert queue_renewal(user, row, validity_days=30)[1] is not None
        assert queue_revocation(user, row, reason='superseded')[1] is not None
        assert _approval_for_csr(user, ca, row, {}, 86400, 'client_cert', [])[1] is not None
    assert [data['cn'] for _id, _status, data, _c in requests_of(app, pid)] == ['Alice'] * 3


def test_the_renewal_of_an_ocsp_responder_stays_under_the_policy_of_its_first_cn(app, create_ca, key):
    """subject_cn moved to the last CN: the policies that covered the responder still do."""
    from services.ocsp_responder_renewal import _renew_responder_cert
    from services.policy_service import PolicyViolation
    from utils.key_codec import store_pem_bytes
    tag = _tag()
    subject = _directory('Responder', 'ocsp.first.test')
    with app.app_context():
        ca = db.session.get(CA, create_ca(cn=f'One name OCSP CA {tag}')['id'])
        policy = CertificatePolicy(name=f'one-name-ocsp-{tag}', policy_type='issuance', ca_id=ca.id, is_active=True,
                                   requires_approval=False, priority=1, notify_on_violation=False,
                                   rules=json.dumps({'san_restrictions': {'dns_pattern': '*.first.test'},
                                                     'allowed_key_types': ['RSA-4096']}))
        row = Certificate(refid=str(uuid.uuid4()), descr='responder', caref=ca.refid,
                          crt=_stored(_cert(key, subject)), subject=subject.rfc4514_string(),
                          valid_from=datetime.datetime(2026, 1, 1), valid_to=datetime.datetime(2026, 4, 1),
                          prv=store_pem_bytes(key.private_bytes(
                              serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())))
        db.session.add_all([policy, row])
        db.session.commit()
        assert row.subject_cn == 'Responder'
        try:
            with pytest.raises(PolicyViolation):
                _renew_responder_cert(ca, row)
        finally:
            db.session.rollback()
            db.session.delete(policy)
            db.session.commit()

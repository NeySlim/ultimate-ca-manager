"""POST /csrs/preview-sans tells the Sign CSR review the names the certificate will carry: the
signature's own rule (CSR names, subject emailAddress, names the CN implies, names added, the
template's SAN types), compared here with the certificate the same request is signed into.
Runs on SQLite and, through scripts/ci/pg-app-tests.txt, on PostgreSQL."""
import base64
import ipaddress
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from tests.api_contract import assert_contract
from utils.cert_extensions import san_texts

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CSRS = '/api/v2/csrs'
PREVIEW = f'{CSRS}/preview-sans'


def _pem(attrs, sans=None):
    key = ec.generate_private_key(ec.SECP256R1())
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(oid, value) for oid, value in attrs]))
    if sans is not None:
        builder = builder.add_extension(x509.SubjectAlternativeName(sans), critical=False)
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


def _preview(client, pem, **body):
    return client.post(PREVIEW, json={'pem': pem, **body})


def _signed_names(app, auth_client, ca_id, pem, **body):
    """The SAN entries of the certificate (or CA certificate) the request is signed into."""
    r = auth_client.post(f'{CSRS}/upload', json={'pem': pem})
    assert r.status_code in (200, 201), r.get_json()
    csr_id = r.get_json()['data']['id']
    r = auth_client.post(f'{CSRS}/{csr_id}/sign', json={'ca_id': ca_id, 'validity_days': 30, **body})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        if body.get('cert_type') == 'intermediate_ca':
            crt = db.session.get(CA, r.get_json()['data']['id']).crt
        else:
            crt = db.session.get(Certificate, csr_id).crt
    cert = x509.load_pem_x509_certificate(base64.b64decode(crt))
    try:
        return san_texts(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    except x509.ExtensionNotFound:
        return []


CN, EMAIL = NameOID.COMMON_NAME, NameOID.EMAIL_ADDRESS
CASES = {
    'a server CN alone gives its DNS name': (
        [(CN, 'www.preview.example')], None, {'cert_type': 'server'},
        ['DNS:www.preview.example']),
    'an S/MIME CN alone gives only the subject emailAddress': (
        [(CN, 'jane.doe'), (EMAIL, 'jane@preview.example')], None, {'cert_type': 'email'},
        ['Email:jane@preview.example']),
    'a client CN that is an address gives that address': (
        [(CN, 'user@preview.example')], None, {'cert_type': 'client'},
        ['Email:user@preview.example']),
    'the subject emailAddress joins the CSR names': (
        [(CN, 'mail.preview.example'), (EMAIL, 'ops@preview.example')],
        [x509.DNSName('mail.preview.example')], {'cert_type': 'combined'},
        ['DNS:mail.preview.example', 'Email:ops@preview.example']),
    'an added IP the CSR holds under another writing lands once': (
        [(CN, 'v6.preview.example')],
        [x509.IPAddress(ipaddress.ip_address('2001:db8::1')), x509.DNSName('v6.preview.example')],
        {'cert_type': 'server', 'san_ip': ['2001:DB8:0::1'], 'san_dns': ['other.preview.example']},
        ['IP:2001:db8::1', 'DNS:v6.preview.example', 'DNS:other.preview.example']),
    'an intermediate CA gets no name from its CN': (
        [(CN, 'sub.preview.example')], None, {'cert_type': 'intermediate_ca'}, []),
}


@pytest.mark.parametrize('case', list(CASES))
def test_the_preview_is_what_the_signed_certificate_carries(app, auth_client, create_ca, case):
    attrs, sans, body, expected = CASES[case]
    ca = create_ca(cn=f'Preview CA {uuid.uuid4().hex[:6]}')
    pem = _pem(attrs, sans)
    r = _preview(auth_client, pem, ca_id=ca['id'], **body)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['data']['sans'] == expected
    assert _signed_names(app, auth_client, ca['id'], pem, **body) == expected


def test_the_template_s_san_types_drop_the_names_the_cn_implies(app, auth_client, create_ca):
    """A template allowing DNS names only keeps no address the CN implies, as the signature does."""
    from models.certificate_template import CertificateTemplate
    with app.app_context():
        template = CertificateTemplate(name=f'Preview DNS only {uuid.uuid4().hex[:6]}', template_type='server_cert',
                                       enforce_san_types=True,
                                       extensions_template=json.dumps({'san_types': ['dns']}))
        db.session.add(template)
        db.session.commit()
        template_id = template.id
    try:
        ca = create_ca(cn='Preview template CA')
        pem = _pem([(CN, 'person@preview.example')])
        body = {'cert_type': 'client', 'template_id': template_id}
        r = _preview(auth_client, pem, ca_id=ca['id'], **body)
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['data']['sans'] == []
        assert _signed_names(app, auth_client, ca['id'], pem, **body) == []
    finally:
        with app.app_context():
            Certificate.query.filter_by(template_id=template_id).update({'template_id': None})
            db.session.delete(db.session.get(CertificateTemplate, template_id))
            db.session.commit()


def test_the_preview_refuses_what_the_signature_refuses(auth_client):
    pem = _pem([(CN, 'bad_name.preview.example')], [x509.DNSName('bad_name.preview.example')])
    r = _preview(auth_client, pem)
    assert r.status_code == 400
    assert 'Invalid DNS name' in r.get_json()['message']
    r = _preview(auth_client, _pem([(CN, 'Sub')]), cert_type='intermediate_ca', san_dns=['x.preview.example'])
    assert r.status_code == 400
    assert _preview(auth_client, 'not a CSR').status_code == 400


def test_the_preview_writes_nothing(app, auth_client):
    with app.app_context():
        before = Certificate.query.count()
    assert _preview(auth_client, _pem([(CN, 'nothing.preview.example')])).status_code == 200
    with app.app_context():
        assert Certificate.query.count() == before


def test_a_reader_may_not_preview(viewer_client):
    assert _preview(viewer_client, _pem([(CN, 'reader.preview.example')])).status_code == 403


def test_an_intermediate_preview_needs_write_cas_as_its_signature(app, auth_client, create_user):
    from models import User
    from models.rbac import CustomRole
    username = f'preview_{uuid.uuid4().hex[:6]}'
    create_user(username=username, role='viewer')
    r = auth_client.post('/api/v2/rbac/roles', content_type='application/json', data=json.dumps(
        {'name': username, 'permissions': ['read:csrs', 'write:csrs', 'write:certificates']}))
    assert r.status_code == 200, r.data
    role_id = r.get_json()['data']['id']
    try:
        with app.app_context():
            user_id = User.query.filter_by(username=username).first().id
        r = auth_client.put(f'/api/v2/users/{user_id}', data=json.dumps({'custom_role_id': role_id}),
                            content_type='application/json')
        assert r.status_code == 200, r.data
        client = app.test_client()
        r = client.post('/api/v2/auth/login', content_type='application/json',
                        data=json.dumps({'username': username, 'password': 'TestPass123!'}))
        assert r.status_code == 200, r.data
        pem = _pem([(CN, 'role.preview.example')])
        assert _preview(client, pem, cert_type='server').status_code == 200
        r = _preview(client, pem, cert_type='intermediate_ca')
        assert r.status_code == 403
        assert 'write:cas' in r.get_json()['message']
    finally:
        with app.app_context():
            User.query.filter_by(username=username).update({'custom_role_id': None}, synchronize_session=False)
            CustomRole.query.filter_by(id=role_id).delete(synchronize_session=False)
            db.session.commit()


def test_the_mocks_answer_of_preview_sans_is_the_servers(auth_client):
    pem = _pem([(CN, 'contract.preview.example'), (EMAIL, 'ops@preview.example')])
    r = _preview(auth_client, pem, cert_type='server', san_ip=['192.0.2.10'])
    assert r.status_code == 200, r.get_json()
    data = r.get_json()['data']
    assert data['sans'] == ['DNS:contract.preview.example', 'Email:ops@preview.example', 'IP:192.0.2.10']
    assert_contract('csrs_preview_sans', data)


def test_a_pem_past_the_upload_s_bound_is_refused_before_it_is_parsed(auth_client):
    r = _preview(auth_client, '-----BEGIN CERTIFICATE REQUEST-----\n' + 'A' * 70000 + '\n-----END CERTIFICATE REQUEST-----\n')
    assert r.status_code == 413

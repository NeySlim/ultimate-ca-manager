"""An approver reads every extension of what will be issued, from the issuance itself: a request is described
before its decision, and the certificate it then gives holds nothing that was not told."""
import base64
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID as E, ExtensionOID, NameOID

from models import CA, Certificate, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_terms
from tests.fixtures.templates import templates_created_here_removed
from tests.approval_names_support import tag as _tag
from tests.test_approval_on_sign_and_renew import _operator, _policy

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

UTF8 = '0c0461626364'
CUSTOM = {'oid': '1.3.6.1.4.1.99999.7', 'critical': False, 'value': UTF8}
TEMPLATE_EXT = {'oid': '1.3.6.1.4.1.99999.8', 'critical': False, 'value': '0c0474706c21'}
UNKNOWN = x509.UnrecognizedExtension(x509.ObjectIdentifier('1.3.6.1.4.1.99999.9'), bytes.fromhex(UTF8))
KU = x509.KeyUsage(True, True, False, False, False, False, False, False, False)


@pytest.fixture(autouse=True, scope='module')
def _templates_removed(app):
    with templates_created_here_removed(app):
        yield


@pytest.fixture
def operator(app, create_user):
    return _operator(app, create_user)


@pytest.fixture
def held_ca(app, create_ca):
    """A CA whose issuances wait for one approval, with every pointer of its own published."""
    ca = create_ca(cn=f'Terms {_tag()} CA')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = row.ocsp_enabled = row.aia_ca_issuers_enabled = row.cps_enabled = True
        row.cdp_url, row.ocsp_url = 'http://pki.test/{ca_refid}.crl', 'http://pki.test/ocsp'
        row.aia_ca_issuers_url, row.cps_uri = 'http://pki.test/{ca_refid}.cer', 'https://pki.test/cps'
        db.session.commit()
    _policy(app, ca['id'], f'terms-{_tag()}')
    yield ca
    with app.app_context():
        db.session.rollback()
        ids = [p.id for p in CertificatePolicy.query.filter_by(ca_id=ca['id'])]
        ApprovalRequest.query.filter(ApprovalRequest.policy_id.in_(ids)).delete()
        CertificatePolicy.query.filter(CertificatePolicy.id.in_(ids)).delete()
        db.session.commit()


def _template(app, **over):
    with app.app_context():
        row = CertificateTemplate(**{
            'name': f'terms-{_tag()}', 'template_type': 'custom', 'key_type': 'EC-P256', 'validity_days': 30,
            'digest': 'sha256', 'custom_extensions': json.dumps([TEMPLATE_EXT]), 'extensions_template': json.dumps({
                'key_usage': ['digitalSignature', 'nonRepudiation'],
                'extended_key_usage': ['clientAuth', 'codeSigning', 'timeStamping'],
                'certificate_policies': ['1.3.6.1.4.1.99999.1.1'],
                'qc_statements': {'compliance': True}}), **over})
        db.session.add(row)
        db.session.commit()
        return row.id


def _csr_pem(cn, *extensions):
    builder = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, 'FR'), x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
    for value, critical in extensions:
        builder = builder.add_extension(value, critical)
    return builder.sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256()).public_bytes(
        serialization.Encoding.PEM).decode()


def _uploaded(client, pem):
    r = client.post('/api/v2/csrs/upload', json={'name': f'terms-{_tag()}', 'pem': pem})
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']['id']


def _held(r):
    assert r.status_code == 200, r.data
    return r.get_json()['data']['approval_id']


def _signed(client, ca, pem, **body):
    return _held(client.post(f'/api/v2/csrs/{_uploaded(client, pem)}/sign', json={
        'ca_id': ca['id'], 'validity_days': 30, **body}))


def _read(client, approval_id):
    r = client.get(f'/api/v2/approvals/{approval_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _approved(client, approval_id, **body):
    r = client.post(f'/api/v2/approvals/{approval_id}/approve', json=body)
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data.get('certificate_issued') is True, data
    return data['certificate']


def _certificate(app, issued):
    with app.app_context():
        row = db.session.get(CA, issued['ca_id']) if issued.get('ca_id') else db.session.get(Certificate, issued['id'])
        return x509.load_pem_x509_certificate(base64.b64decode(row.crt))


def assert_all_told(app, ca, certificate, summary):
    """Written apart from the service: an extension of *certificate* this knows nothing of must be told raw."""
    terms = summary['terms']
    raw = {e['oid']: e for e in terms['extensions']}
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        own = {str(url).replace('{ca_refid}', row.url_ref) for urls in (
            row.get_cdp_urls(), row.get_ocsp_urls(), row.get_aia_urls(), [row.cps_uri]) for url in urls or ()}
    for ext in certificate.extensions:
        value, oid = ext.value, ext.oid
        told = False
        if oid in (ExtensionOID.SUBJECT_KEY_IDENTIFIER, ExtensionOID.AUTHORITY_KEY_IDENTIFIER):
            told = True
        elif oid == ExtensionOID.BASIC_CONSTRAINTS:
            told = terms['kind'] == ('ca' if value.ca else 'leaf') and terms['path_length'] == value.path_length
        elif oid == ExtensionOID.EXTENDED_KEY_USAGE:
            told = {e['oid'] for e in terms['extended_key_usage']} == {o.dotted_string for o in value}
        elif oid == ExtensionOID.KEY_USAGE:
            bits = {'digitalSignature': value.digital_signature, 'nonRepudiation': value.content_commitment,
                    'keyEncipherment': value.key_encipherment, 'dataEncipherment': value.data_encipherment,
                    'keyAgreement': value.key_agreement, 'keyCertSign': value.key_cert_sign, 'cRLSign': value.crl_sign}
            told = {n for n, on in bits.items() if on} == set(terms['key_usage'])
        elif oid == ExtensionOID.OCSP_NO_CHECK:
            told = terms['ocsp_nocheck'] is True
        elif oid == ExtensionOID.TLS_FEATURE:
            told = terms['tls_features'] == [f.name for f in value]
        elif oid == ExtensionOID.SUBJECT_ALTERNATIVE_NAME:
            told = {f'DNS:{n}' for n in value.get_values_for_type(x509.DNSName)} <= set(summary['names'])
        elif oid == ExtensionOID.NAME_CONSTRAINTS:
            told = terms['name_constraints']['permitted'] == [f'DNS:{n.value}' for n in value.permitted_subtrees]
        elif oid == ExtensionOID.CRL_DISTRIBUTION_POINTS:
            urls = [n.value for p in value for n in p.full_name]
            told = set(urls) <= own or terms['crl_distribution_points'] == urls
        elif oid == ExtensionOID.AUTHORITY_INFORMATION_ACCESS:
            urls = [d.access_location.value for d in value]
            told = set(urls) <= own or {u.split(':', 1)[1] for u in terms['authority_info_access']} == set(urls)
        elif oid == ExtensionOID.CERTIFICATE_POLICIES:
            oids = [p.policy_identifier.dotted_string for p in value]
            told = oids == ['2.5.29.32.0'] or [p['oid'] for p in terms['policies']] == oids
        told = told or ext.oid.dotted_string in raw
        assert told, (ext, terms)
        if ext.critical and oid not in (ExtensionOID.BASIC_CONSTRAINTS, ExtensionOID.KEY_USAGE,
                                        ExtensionOID.NAME_CONSTRAINTS):
            assert ext.oid._name in terms['critical'] or raw.get(ext.oid.dotted_string, {}).get('critical'), ext
    assert terms['subject'] == certificate.subject.rfc4514_string()
    lasting = (certificate.not_valid_after_utc - certificate.not_valid_before_utc).total_seconds() - 900
    assert terms['ends_with_ca'] or terms['validity_seconds'] == lasting


LEAF_ASKED = [
    (x509.ExtendedKeyUsage([E.SERVER_AUTH, E.OCSP_SIGNING, E.CODE_SIGNING, E.EMAIL_PROTECTION, E.CLIENT_AUTH]), True),
    (x509.OCSPNoCheck(), False), (KU, True), (x509.TLSFeature([x509.TLSFeatureType.status_request]), False),
    (x509.SubjectAlternativeName([x509.DNSName('a.terms.test'), x509.DNSName('b.terms.test')]), False),
    (UNKNOWN, False), (x509.BasicConstraints(True, 3), True)]
CA_ASKED = [
    (x509.BasicConstraints(True, 1), True),
    (x509.KeyUsage(True, True, False, False, False, True, True, False, False), True),
    (x509.ExtendedKeyUsage([E.OCSP_SIGNING, E.CLIENT_AUTH]), False),
    (x509.NameConstraints([x509.DNSName('corp.test')], None), True),
    (x509.CertificatePolicies([x509.PolicyInformation(x509.ObjectIdentifier('1.3.6.1.4.1.99999.2'), [
        'https://their.test/cps', x509.UserNotice(None, 'read me')])]), False),
    (x509.CRLDistributionPoints([x509.DistributionPoint(
        [x509.UniformResourceIdentifier('http://their.test/x.crl')], None, None, None)]), False),
    (x509.AuthorityInformationAccess([x509.AccessDescription(
        x509.AuthorityInformationAccessOID.OCSP, x509.UniformResourceIdentifier('http://their.test/ocsp'))]), False),
    (x509.PolicyConstraints(0, None), True), (x509.InhibitAnyPolicy(0), True), (x509.OCSPNoCheck(), False),
    (UNKNOWN, False)]


@pytest.mark.parametrize('templated', [False, True])
@pytest.mark.parametrize('cert_type', ['server', 'client', 'combined', 'code_signing', 'email', 'intermediate_ca'])
@pytest.mark.parametrize('asked', ['nothing', 'everything'])
def test_every_extension_of_a_signed_request_was_told(app, auth_client, operator, held_ca, cert_type, templated, asked):
    is_ca = cert_type == 'intermediate_ca'
    extensions = [] if asked == 'nothing' else CA_ASKED if is_ca else LEAF_ASKED
    body = {'custom_extensions': [CUSTOM], 'extra_ekus': ['1.3.6.1.4.1.311.20.2.2']} if asked == 'everything' else {}
    if templated:
        body['template_id'] = _template(app)
    approval_id = _signed(operator, held_ca, _csr_pem('www.terms.test', *extensions), cert_type=cert_type, **body)
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['terms_error'] is None and summary['terms_changed'] == []
    certificate = _certificate(app, _approved(auth_client, approval_id, terms_digest=summary['terms']['digest']))
    assert_all_told(app, held_ca, certificate, summary)
    if asked == 'everything' and not is_ca:
        assert E.OCSP_SIGNING in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        assert 'OCSPSigning' in approval_terms.sensitive_usages(summary['terms'])
        assert summary['terms']['ocsp_nocheck'] is True


@pytest.mark.parametrize('templated', [False, True])
@pytest.mark.parametrize('cert_type', ['server', 'client', 'combined', 'code_signing', 'email'])
@pytest.mark.parametrize('asked', ['nothing', 'everything'])
def test_every_extension_of_the_issue_form_was_told(app, auth_client, operator, held_ca, cert_type, templated, asked):
    body = {'cn': 'form.terms.test', 'ca_id': held_ca['id'], 'cert_type': cert_type, 'key_type': 'EC', 'key_size': '256'}
    if asked == 'everything':
        body.update(custom_extensions=[CUSTOM], extra_ekus=['OCSPSigning', 'timeStamping'], ocsp_must_staple=True,
                    key_usage=['digitalSignature', 'keyAgreement'], san_dns=['a.terms.test'], country='FR',
                    organization='Example')
    if templated:
        body['template_id'] = _template(app)
    approval_id = _held(operator.post('/api/v2/certificates', json=body))
    summary = _read(auth_client, approval_id)['request_summary']
    certificate = _certificate(app, _approved(auth_client, approval_id))
    assert_all_told(app, held_ca, certificate, summary)
    assert sorted(summary['names']) == sorted(summary['terms']['names'])


def test_an_extension_the_issuance_starts_to_add_is_told_without_a_line_here(app, auth_client, operator, held_ca,
                                                                            monkeypatch):
    from services.trust_store import csr_operations_mixin as trunk
    added = x509.UnrecognizedExtension(x509.ObjectIdentifier('1.3.6.1.4.1.99999.77'), bytes.fromhex(UTF8))
    plain = trunk.add_custom_extensions
    monkeypatch.setattr(trunk, 'add_custom_extensions',
                        lambda builder, entries: plain(builder, entries).add_extension(added, critical=True))
    approval_id = _signed(operator, held_ca, _csr_pem('new.terms.test'))
    summary = _read(auth_client, approval_id)['request_summary']
    assert summary['terms']['extensions'] == [
        {'oid': '1.3.6.1.4.1.99999.77', 'name': None, 'critical': True, 'value': UTF8}]
    assert_all_told(app, held_ca, _certificate(app, _approved(auth_client, approval_id)), summary)

"""CA/Browser Forum mode of a CA (#483): its key is gated on every path, its activation is checked.

The issuance paths load the key through ``get_ca_signing_key``; a CA in the mode gets a gated
key there, so a refused certificate is never signed and never stored. A certificate the mode
lets through passes pkilint's serverauth profile without ERROR.
"""
import base64
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.cluster import ClusterNode
from services.cabf import PROBLEM_TYPE, is_gated, lint
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

JSON = 'application/json'
DV = '2.23.140.1.2.1'
# WARNINGs a certificate of these paths may carry: CN in DV when asked (BR 7.1.4.2). Any other fails (ETUDE 5.1).
ALLOWED_WARNINGS = {
    'cabf.serverauth.dv.common_name_attribute_present',
}


@pytest.fixture(autouse=True)
def no_caa(monkeypatch):
    """No CAA record anywhere, the CA named: the gate checks CAA on every TLS certificate (BR 4.2.2.1)."""
    import dns.resolver

    import services.acme.caa_identities as identities

    def resolve(name, rdtype):
        raise dns.resolver.NXDOMAIN()
    monkeypatch.setattr(dns.resolver, 'resolve', resolve)
    # The CA's own CAA name: the mode never takes the request's Host for it (BR 4.2.2.1)
    monkeypatch.setattr(identities, 'configured_caa_identities', lambda: ['ucm.example.com'])


BASE_URL = 'http://pki.example.com'


@pytest.fixture(autouse=True)
def protocol_base_url(monkeypatch):
    """The base URL a CA created in the mode builds its CRL distribution point on (BR 4.9.7)."""
    import utils.protocol_url as protocol_url
    monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: BASE_URL)


class _SpyKey:
    def __init__(self, key, calls):
        self._key, self._calls = key, calls

    def sign(self, data, *args):
        self._calls.append(data)
        return self._key.sign(data, *args)

    def public_key(self):
        return self._key.public_key()

    def __getattr__(self, name):
        return getattr(self._key, name)


class _SpyRSA(_SpyKey):
    pass


class _SpyEC(_SpyKey):
    pass


rsa.RSAPrivateKey.register(_SpyRSA)
ec.EllipticCurvePrivateKey.register(_SpyEC)


@pytest.fixture
def signatures(monkeypatch):
    """What the CAs' real keys signed: a spy under the gate, where get_ca_signing_key binds the scheme."""
    import services.hsm.ca_key_loader as loader
    real, calls = loader.bind_signature_scheme, []

    def spied(key, scheme):
        bound = real(key, scheme)
        return (_SpyRSA if isinstance(bound, rsa.RSAPrivateKey) else _SpyEC)(bound, calls)
    monkeypatch.setattr(loader, 'bind_signature_scheme', spied)
    return calls


def _mode_ca(app, create_ca, **kwargs):
    """A root in the mode, publishing CDP and caIssuers in http."""
    ca = create_ca(cn=f'CABF Root {uuid.uuid4().hex[:6]}', cabfMode=True, **kwargs)
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = True
        row.set_cdp_urls(['http://pki.example.com/{ca_refid}.crl'])
        row.aia_ca_issuers_enabled = True
        row.set_aia_urls(['http://pki.example.com/{ca_refid}.crt'])
        db.session.commit()
    return ca


def _issuing_ca(app, auth_client, create_ca, key_algo='EC-P256'):
    """A TLS subordinate in the mode under a root in it: a root signs no subscriber certificate (BR 6.1.7)."""
    root = _mode_ca(app, create_ca)
    with app.app_context():
        row = db.session.get(CA, root['id'])
        row.cps_enabled, row.cps_uri = True, 'http://pki.example.com/cps'
        db.session.commit()
    r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'intermediate', 'parentCAId': root['id'], 'commonName': f'CABF Issuing {uuid.uuid4().hex[:6]}',
        'organization': 'Test Org', 'country': 'US', 'keyAlgo': key_algo, 'validityYears': 5,
        'extendedKeyUsage': ['serverAuth']}))
    assert r.status_code == 201, r.get_json()
    sub = r.get_json()['data']
    with app.app_context():
        row = db.session.get(CA, sub['id'])
        row.cdp_enabled = True
        row.set_cdp_urls(['http://pki.example.com/{ca_refid}.crl'])
        row.aia_ca_issuers_enabled = True
        row.set_aia_urls(['http://pki.example.com/{ca_refid}.crt'])
        db.session.commit()
        assert row.cabf_mode
    return sub


@pytest.fixture
def dv_template(app):
    """A TLS server template carrying the DV reserved policy (BR 7.1.2.7.9)."""
    from models import CertificateTemplate
    from tests.test_acme_profile_template import _drop_template
    with app.app_context():
        tpl = CertificateTemplate(
            name=f'cabf-dv-{uuid.uuid4().hex[:8]}', template_type='custom', key_type='EC-P256',
            validity_days=90, digest='sha256',
            extensions_template=json.dumps({'key_usage': ['digitalSignature'],
                                            'extended_key_usage': ['serverAuth'],
                                            'certificate_policies': [DV]}))
        db.session.add(tpl)
        db.session.commit()
        tpl_id = tpl.id
    yield tpl_id
    _drop_template(app, tpl_id)


def _csr_row(app, key, names, cn=None):
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)] if cn else []))
    builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
    csr = builder.sign(key, hashes.SHA256())
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr=names[0], source='manual',
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode())
        db.session.add(row)
        db.session.commit()
        return row.id


def _issued(app, cert_id):
    with app.app_context():
        crt = db.session.get(Certificate, cert_id).crt
    return x509.load_pem_x509_certificate(base64.b64decode(crt)) if crt else None


def _assert_conform(certificate):
    errors, notices = lint.lint(certificate.public_bytes(serialization.Encoding.DER))
    assert errors == [], errors
    assert {n.code for n in notices} <= ALLOWED_WARNINGS, notices


def _problem(response):
    body = response.get_json()
    assert response.status_code == 400 and body['type'] == PROBLEM_TYPE, body
    return {v['code'] for v in body['details']['violations']}


# ---- the key ------------------------------------------------------------------------------

def test_a_ca_out_of_the_mode_signs_with_its_own_key(app, create_ca):
    from services.hsm.ca_key_loader import get_ca_signing_key
    ca = create_ca(cn=f'Plain {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        assert row.cabf_mode is False and not is_gated(get_ca_signing_key(row))


def test_a_root_created_in_the_mode_is_in_it_with_the_dv_default(app, create_ca):
    from services.hsm.ca_key_loader import get_ca_signing_key
    ca = create_ca(cn=f'CABF Root {uuid.uuid4().hex[:6]}', cabfMode=True)
    assert ca['cabf_mode'] is True and ca['cabf_validation_type'] == 'dv' and ca['cabf_enabled_at']
    with app.app_context():
        assert is_gated(get_ca_signing_key(db.session.get(CA, ca['id'])))


def test_a_root_its_profile_refuses_is_not_created(app, auth_client):
    """BR 7.1.2.1.1: a root lasts 2922 days at least; its self-signature is checked as a leaf's is."""
    with app.app_context():
        before = CA.query.count()
    r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'root', 'commonName': 'CABF short root', 'organization': 'Test Org', 'country': 'US',
        'keyAlgo': 'EC-P256', 'validityYears': 5, 'cabfMode': True}))
    assert 'cabf.serverauth.root_validity_period_too_short' in _problem(r)
    with app.app_context():
        assert CA.query.count() == before


# ---- 5.1: what the mode signs passes the linter -------------------------------------------

@pytest.mark.parametrize('make', [lambda: ec.generate_private_key(ec.SECP256R1()),
                                  lambda: rsa.generate_private_key(65537, 2048)], ids=['p256', 'rsa2048'])
def test_a_csr_signed_in_the_mode_passes_the_linter(app, auth_client, create_ca, make, signatures, dv_template):
    from services.cert_service import CertificateService
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    cert_id = _csr_row(app, make(), ['www.example.com'], cn='www.example.com')
    with app.app_context():
        notices = []
        CertificateService.sign_csr(cert_id=cert_id, caref=db.session.get(CA, ca['id']).refid,
                                    validity_days=90, notices=notices, template_id=dv_template)
    _assert_conform(_issued(app, cert_id))
    assert len(signatures) == 1
    assert any('7.1.4.3' in n for n in notices), notices  # the CN notice of DV reaches the caller


def test_the_sign_csr_route_answers_a_refusal_with_its_requirements(app, auth_client, create_ca, signatures,
                                                                    dv_template):
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['printer.local'])
    r = auth_client.post(f'/api/v2/csrs/{cert_id}/sign', content_type=JSON, data=json.dumps(
        {'ca_id': ca['id'], 'validity_days': 90, 'template_id': dv_template}))
    assert 'cabf.internal_domain_name' in _problem(r)
    assert signatures == [] and _issued(app, cert_id) is None


def test_an_rsa_pss_key_is_refused_as_the_csr_encodes_it(app, auth_client, create_ca, signatures, dv_template):
    """BR 7.1.3.1.1: the certificate would re-encode the key as rsaEncryption, so the CSR is read."""
    from asn1crypto import csr as asn1_csr, keys
    from services.cabf import CabfRefused
    from services.cert_service import CertificateService
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    key = rsa.generate_private_key(65537, 2048)
    csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).add_extension(
        x509.SubjectAlternativeName([x509.DNSName('pss.example.com')]), critical=False).sign(key, hashes.SHA256())
    raw = asn1_csr.CertificationRequest.load(csr.public_bytes(serialization.Encoding.DER))
    numbers = key.public_key().public_numbers()
    info = raw['certification_request_info']
    info['subject_pk_info'] = keys.PublicKeyInfo({
        'algorithm': {'algorithm': 'rsassa_pss'},
        'public_key': keys.RSAPublicKey({'modulus': numbers.n, 'public_exponent': numbers.e})})
    # Signed again over the new info: the proof of possession holds, only the key's encoding changed
    signed = asn1_csr.CertificationRequest({
        'certification_request_info': info, 'signature_algorithm': {'algorithm': 'sha256_rsa'},
        'signature': key.sign(info.dump(force=True), padding.PKCS1v15(), hashes.SHA256())})
    pem = x509.load_der_x509_csr(signed.dump(force=True)).public_bytes(serialization.Encoding.PEM)
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='pss', source='manual', csr=base64.b64encode(pem).decode())
        db.session.add(row)
        db.session.commit()
        with pytest.raises(CabfRefused) as caught:
            CertificateService.sign_csr(cert_id=row.id, caref=db.session.get(CA, ca['id']).refid,
                                        validity_days=90, template_id=dv_template)
        db.session.rollback()
    assert 'cabf.key_algorithm' in {v.code for v in caught.value.violations} and signatures == []


def test_the_sign_csr_route_issues_a_conform_certificate(app, auth_client, create_ca, dv_template):
    ca = _issuing_ca(app, auth_client, create_ca)
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP384R1()), ['api.example.com'])
    r = auth_client.post(f'/api/v2/csrs/{cert_id}/sign', content_type=JSON, data=json.dumps(
        {'ca_id': ca['id'], 'validity_days': 90, 'template_id': dv_template}))
    assert r.status_code in (200, 201), r.get_json()
    _assert_conform(_issued(app, cert_id))
    # No subscriber SKI (BR 7.1.2.7.6 NOT RECOMMENDED), so no notice for it
    assert not any('7.1.2.11.4' in n for n in r.get_json()['meta'].get('notices') or ())


def test_a_creation_with_a_key_ucm_generates_is_refused_for_that_alone(app, auth_client, create_ca, signatures,
                                                                       dv_template):
    """BR 6.1.1.3: the creation form's certificate is otherwise conform, so the generated key is all it breaks."""
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    with app.app_context():
        before = Certificate.query.count()
    r = auth_client.post('/api/v2/certificates', content_type=JSON, data=json.dumps({
        'cn': 'www.example.com', 'ca_id': ca['id'], 'validity_days': 90, 'key_type': 'EC',
        'curve': 'P-256', 'san_dns': ['www.example.com'], 'template_id': dv_template}))
    assert _problem(r) == {'cabf.ca_generated_key'}
    assert signatures == []
    with app.app_context():
        assert Certificate.query.count() == before


def test_a_client_certificate_is_refused_under_the_mode(app, auth_client, create_ca, signatures):
    ca = _issuing_ca(app, auth_client, create_ca)
    signatures.clear()
    r = auth_client.post('/api/v2/certificates', content_type=JSON, data=json.dumps({
        'cn': 'www.example.com', 'ca_id': ca['id'], 'validity_days': 90, 'cert_type': 'client',
        'key_type': 'EC', 'curve': 'P-256', 'san_dns': ['www.example.com']}))
    assert 'cabf.not_tls_server_certificate' in _problem(r)
    assert signatures == []


def test_scep_loads_its_key_as_every_path_does(app, create_ca):
    """Gated in the mode, refused for a revoked CA, as get_ca_signing_key does for every other path."""
    from services.scep.scep_service import SCEPService
    ca = _mode_ca(app, create_ca)
    with app.app_context():
        assert is_gated(SCEPService(ca_refid=db.session.get(CA, ca['id']).refid).ca_key)
    plain = create_ca(cn=f'SCEP revoked {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, plain['id'])
        row.revoked = True
        db.session.commit()
        with pytest.raises(ValueError, match='revoked'):
            SCEPService(ca_refid=row.refid).ca_key
        row.revoked = False
        db.session.commit()


def test_scep_serves_getcacaps_and_getcacert_without_reading_the_key(app, create_ca):
    """Neither GetCACaps nor GetCACert needs the CA key: one that cannot be read leaves them served."""
    from services.scep.scep_service import SCEPService
    ca = create_ca(cn=f'SCEP unreadable key {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        saved = row.prv
        row.prv = 'ENC:not-a-key'
        db.session.commit()
        try:
            service = SCEPService(ca_refid=row.refid)
            assert service.get_ca_caps() and service.get_ca_cert()
        finally:
            row.prv = saved
            db.session.commit()


# ---- activation ---------------------------------------------------------------------------

def _patch(auth_client, ca_id, **body):
    return auth_client.patch(f'/api/v2/cas/{ca_id}', content_type=JSON, data=json.dumps(body))


@pytest.fixture
def older_node(app):
    with app.app_context():
        now = utc_now()
        db.session.add(ClusterNode(node_id=f'old-{uuid.uuid4().hex[:6]}', started_at=now, heartbeat_at=now,
                                   is_leader=False, version='3.6', instance_token='t' * 32))
        db.session.commit()
        node_id = ClusterNode.query.filter(ClusterNode.node_id.like('old-%')).first().node_id
    yield node_id
    with app.app_context():
        ClusterNode.query.filter_by(node_id=node_id).delete()
        db.session.commit()


def test_turning_the_mode_on_records_it(app, auth_client, create_ca):
    from models import AuditLog
    ca = create_ca(cn=f'CABF on {uuid.uuid4().hex[:6]}')
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()['data']
    assert data['cabf_mode'] is True and data['cabf_validation_type'] == 'dv' and data['cabf_enabled_at']
    with app.app_context():
        entry = AuditLog.query.filter_by(action='ca_updated', resource_name=ca['descr']).order_by(
            AuditLog.id.desc()).first()
        assert 'cabf_mode off -> on' in entry.details
    r = _patch(auth_client, ca['id'], cabfMode=False)
    assert r.status_code == 200 and r.get_json()['data']['cabf_enabled_at'] is None


def test_turning_the_mode_on_publishes_a_crl_and_drops_the_ocsp_cache(app, auth_client, create_ca):
    """What was published before the mode is not served on: a new CRL, no cached OCSP answer (BR 4.9.9, 7.2)."""
    from models.crl import CRLMetadata
    from models.ocsp import OCSPResponse
    from services.crl_service import CRLService
    ca = create_ca(cn=f'CABF fresh {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = True
        row.set_cdp_urls(['http://pki.example.com/{ca_refid}.crl'])
        db.session.commit()
        before = CRLService.generate_crl(ca['id']).crl_number
        db.session.add(OCSPResponse(ca_id=ca['id'], cert_serial='0a:sha256', response_der=b'cached',
                                    status='good', this_update=utc_now(), next_update=utc_now()))
        db.session.commit()
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        assert OCSPResponse.query.filter_by(ca_id=ca['id']).count() == 0
        latest = CRLMetadata.query.filter_by(ca_id=ca['id']).order_by(CRLMetadata.crl_number.desc()).first()
        assert latest.crl_number > before


def test_crl_regeneration_switched_off_during_the_activation_is_seen(app, auth_client, create_ca, monkeypatch):
    """The activation judges the row as a concurrent switch-off left it, not as it read it (BR 4.9.7)."""
    from services.cabf import preflight
    from tests.test_cabf_crl_ocsp import _commit_elsewhere
    ca = create_ca(cn=f'CABF race {uuid.uuid4().hex[:6]}')
    real, calls = preflight._weak_key_lists_finding, []

    def concurrent_switch_off():
        if not calls:
            _commit_elsewhere(app, 'UPDATE certificate_authorities SET cdp_enabled = false WHERE id = :id', ca['id'])
        calls.append(1)
        return real()
    monkeypatch.setattr(preflight, '_weak_key_lists_finding', concurrent_switch_off)
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 409, r.get_json()
    assert 'cabf.crl_not_published' in {f['code'] for f in r.get_json()['details']['findings']}
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        assert (row.cabf_mode, row.cdp_enabled) == (False, False)


def test_clearing_the_validation_type_in_the_mode_audits_what_is_stored(app, auth_client, create_ca):
    """In the mode the type falls back to dv: the audit line says dv, as the answer and the row do."""
    from models import AuditLog
    ca = create_ca(cn=f'CABF type {uuid.uuid4().hex[:6]}')
    assert _patch(auth_client, ca['id'], cabfMode=True, cabfValidationType='ev').status_code == 200
    r = _patch(auth_client, ca['id'], cabfValidationType=None)
    assert r.status_code == 200 and r.get_json()['data']['cabf_validation_type'] == 'dv', r.get_json()
    with app.app_context():
        entry = AuditLog.query.filter_by(action='ca_updated', resource_name=ca['descr']).order_by(
            AuditLog.id.desc()).first()
        assert 'cabf_validation_type ev -> dv' in entry.details, entry.details
    r = _patch(auth_client, ca['id'], cabfValidationType='dv')
    with app.app_context():
        entry = AuditLog.query.filter_by(action='ca_updated', resource_name=ca['descr']).order_by(
            AuditLog.id.desc()).first()
        assert 'cabf_validation_type' not in entry.details, entry.details


def test_a_ca_created_in_the_mode_refused_by_its_preflight_carries_the_params(app, auth_client):
    """The refusal of a creation names its values (params), for the interface to word it in its language."""
    from models import SystemConfig
    with app.app_context():
        row = SystemConfig.query.filter_by(key='ocsp_response_validity_hours').first()
        before = row.value if row else None
        if row is None:
            db.session.add(SystemConfig(key='ocsp_response_validity_hours', value='4'))
        else:
            row.value = '4'
        db.session.commit()
    try:
        r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
            'type': 'root', 'commonName': f'CABF params {uuid.uuid4().hex[:6]}', 'organization': 'Test Org',
            'country': 'US', 'keyAlgo': 'EC-P256', 'validityYears': 10, 'cabfMode': True}))
        assert 'cabf.ocsp_validity' in _problem(r)
        [violation] = [v for v in r.get_json()['details']['violations'] if v['code'] == 'cabf.ocsp_validity']
        assert violation.get('params', {}).get('hours') == 4, violation
    finally:
        with app.app_context():
            row = SystemConfig.query.filter_by(key='ocsp_response_validity_hours').first()
            if before is None:
                db.session.delete(row)
            else:
                row.value = before
            db.session.commit()


def test_the_mode_is_refused_while_an_older_node_runs(app, auth_client, create_ca, older_node):
    """HA: a 3.6 node shares the database and would sign without the check."""
    ca = create_ca(cn=f'CABF HA {uuid.uuid4().hex[:6]}')
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 409, r.get_json()
    assert 'cabf.cluster_node_version' in {f['code'] for f in r.get_json()['details']['findings']}
    with app.app_context():
        assert db.session.get(CA, ca['id']).cabf_mode is False
    r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'root', 'commonName': 'CABF HA root', 'organization': 'Test Org', 'country': 'US',
        'keyAlgo': 'EC-P256', 'validityYears': 10, 'cabfMode': True}))
    assert 'cabf.cluster_node_version' in _problem(r)


@pytest.mark.parametrize('kwargs,code', [
    ({'keyAlgo': 'Ed25519', 'keySize': None}, 'cabf.ca_key_algorithm'),
    ({'keyAlgo': 'EC-BP256', 'keySize': None}, 'cabf.ca_key_curve'),
], ids=['ed25519', 'brainpool'])
def test_a_ca_key_outside_the_mode_blocks_it(app, auth_client, create_ca, kwargs, code):
    try:
        ca = create_ca(cn=f'CABF key {uuid.uuid4().hex[:6]}', **kwargs)
    except AssertionError as exc:
        pytest.skip(f'this build cannot create the CA: {exc}')
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 409 and code in {f['code'] for f in r.get_json()['details']['findings']}


def test_a_crl_distribution_point_in_https_blocks_the_mode(app, auth_client, create_ca):
    ca = create_ca(cn=f'CABF cdp {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = True
        row.set_cdp_urls(['https://pki.example.com/ca.crl'])
        db.session.commit()
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 409
    assert 'cabf.cdp_not_http' in {f['code'] for f in r.get_json()['details']['findings']}


def test_a_tls_subordinate_of_a_ca_in_the_mode_keeps_it(app, auth_client, create_ca):
    root = create_ca(cn=f'CABF parent {uuid.uuid4().hex[:6]}')
    sub = create_ca(cn=f'CABF child {uuid.uuid4().hex[:6]}', type='intermediate', parentCAId=root['id'])
    with app.app_context():
        for ca_id in (root['id'], sub['id']):
            db.session.get(CA, ca_id).cabf_mode = True
        db.session.commit()
    r = _patch(auth_client, sub['id'], cabfMode=False)
    assert r.status_code == 409 and 'BR 1.1' in r.get_json()['message']
    assert _patch(auth_client, root['id'], cabfMode=False).status_code == 200


def _sub(auth_client, parent_id, **extra):
    return auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'intermediate', 'parentCAId': parent_id, 'commonName': f'CABF sub {uuid.uuid4().hex[:6]}',
        'organization': 'Test Org', 'country': 'US', 'keyAlgo': 'EC-P256', 'validityYears': 5, **extra}))


def test_a_subordinate_the_parent_profile_refuses_is_not_created(app, auth_client, create_ca, signatures):
    """BR 7.1.2.6 (A1): a TLS subordinate carries an EKU; one asked without is refused."""
    root = _mode_ca(app, create_ca)
    signatures.clear()
    with app.app_context():
        before = CA.query.count()
    r = _sub(auth_client, root['id'], extendedKeyUsage=[])
    assert 'cabf.serverauth.ca.extended_key_usage_extension_absent' in _problem(r)
    assert signatures == []
    with app.app_context():
        assert CA.query.count() == before


def test_a_subordinate_gets_the_tls_profile_by_default(app, auth_client, create_ca):
    """BR 7.1.2.6, 7.1.2.10.5: serverAuth, anyPolicy without a CPS URI, the parent's CRL pointer."""
    root = _mode_ca(app, create_ca)
    r = _sub(auth_client, root['id'])
    assert r.status_code == 201, r.get_json()
    with app.app_context():
        crt = db.session.get(CA, r.get_json()['data']['id']).crt
    cert = x509.load_pem_x509_certificate(base64.b64decode(crt))
    errors, _notices = lint.lint(cert.public_bytes(serialization.Encoding.DER))
    assert errors == []
    assert list(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) == [
        x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]
    assert [p.policy_identifier.dotted_string for p in
            cert.extensions.get_extension_for_class(x509.CertificatePolicies).value] == ['2.5.29.32.0']
    assert r.get_json()['data']['cabf_mode'] is True


def test_a_tls_subordinate_of_a_ca_in_the_mode_is_created_in_it(app, auth_client, create_ca, signatures):
    """BR 1.1: the requirements flow down to a subordinate that can issue TLS certificates."""
    root = _mode_ca(app, create_ca)
    with app.app_context():
        row = db.session.get(CA, root['id'])
        row.cps_enabled, row.cps_uri = True, 'http://pki.example.com/cps'
        db.session.commit()
    r = _sub(auth_client, root['id'], extendedKeyUsage=['serverAuth', 'clientAuth'])
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['data']['cabf_mode'] is True
    signatures.clear()
    refused = _sub(auth_client, root['id'], extendedKeyUsage=['serverAuth'], cabfMode=False)
    assert refused.status_code == 400 and 'BR 1.1' in refused.get_json()['message']
    assert signatures == []  # refused before the parent signs


def test_a_subordinate_asks_the_mode_from_a_parent_in_it_only(app, auth_client, create_ca):
    root = create_ca(cn=f'CABF plain parent {uuid.uuid4().hex[:6]}')
    r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'intermediate', 'parentCAId': root['id'], 'commonName': 'CABF sub', 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'EC-P256', 'validityYears': 5, 'cabfMode': True}))
    assert r.status_code == 400 and 'preflight' in r.get_json()['message']


def _new_root(auth_client, **extra):
    return auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'root', 'commonName': f'CABF new root {uuid.uuid4().hex[:6]}', 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'EC-P256', 'validityYears': 10, 'cabfMode': True, **extra}))


def _created_in_mode(app, auth_client, create_ca, kind):
    return _new_root(auth_client) if kind == 'root' else _sub(auth_client, _mode_ca(app, create_ca)['id'])


@pytest.mark.parametrize('kind', ['root', 'subordinate'])
def test_a_ca_created_in_the_mode_publishes_its_crl(app, auth_client, create_ca, kind):
    r = _created_in_mode(app, auth_client, create_ca, kind)
    assert r.status_code == 201, r.get_json()
    assert r.get_json()['data']['cabf_mode'] is True
    with app.app_context():
        row = db.session.get(CA, r.get_json()['data']['id'])
        assert row.cdp_enabled and row.get_cdp_urls() == [f'{BASE_URL}/cdp/{row.url_ref}.crl']


@pytest.mark.parametrize('kind', ['root', 'subordinate'])
@pytest.mark.parametrize('missing,code,section', [
    ('base_url', 'cabf.protocol_base_url_missing', 'BR 4.9.7'),
    ('https_base_url', 'cabf.cdp_not_http', 'BR 7.1.2.11.2'),
    ('caa_identity', 'cabf.caa_identity_missing', 'BR 4.2.2.1'),
])
def test_a_ca_is_not_created_in_the_mode_unpublished(app, auth_client, create_ca, signatures, monkeypatch,
                                                      kind, missing, code, section):
    """Refused before any key or signature: no CRL to publish, one not in http, or no CAA name of its own."""
    import services.acme.caa_identities as identities
    import utils.protocol_url as protocol_url
    parent = _mode_ca(app, create_ca) if kind == 'subordinate' else None
    if missing == 'base_url':
        monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: None)
    elif missing == 'https_base_url':
        monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com')
    else:
        monkeypatch.setattr(identities, 'configured_caa_identities', lambda: [])
    with app.app_context():
        before = CA.query.count()
    signatures.clear()
    r = _new_root(auth_client) if parent is None else _sub(auth_client, parent['id'])
    assert code in _problem(r)
    assert section in r.get_json()['message']
    if missing == 'https_base_url':  # the form of the preflight's finding
        import re
        (said,) = [v['message'] for v in r.get_json()['details']['violations'] if v['code'] == code]
        assert re.fullmatch(r'CRL distribution point https://pki\.example\.com/cdp/\S+\.crl is not http', said), said
    assert signatures == []
    with app.app_context():
        assert CA.query.count() == before


@pytest.mark.parametrize('kind', ['root', 'subordinate'])
@pytest.mark.parametrize('blocker', ['cabf.cdp_not_http', 'cabf.ocsp_validity'])
def test_a_ca_is_created_in_the_mode_past_the_preflight_only(app, auth_client, create_ca, monkeypatch, kind,
                                                              blocker):
    """The blockers of turning the mode on refuse a CA created in it, and nothing is stored."""
    import utils.protocol_url as protocol_url
    from services.ocsp_service import OCSPService
    parent = _mode_ca(app, create_ca) if kind == 'subordinate' else None
    if blocker == 'cabf.cdp_not_http':
        monkeypatch.setattr(protocol_url, 'get_protocol_base_url', lambda: 'https://pki.example.com')
    else:
        monkeypatch.setattr(OCSPService, '_configured_validity_hours', staticmethod(lambda: 4))
    with app.app_context():
        before = CA.query.count()
    r = _new_root(auth_client) if parent is None else _sub(auth_client, parent['id'])
    assert blocker in _problem(r)
    with app.app_context():
        assert CA.query.count() == before


def test_the_preflight_lists_without_changing(app, auth_client, create_ca):
    ca = create_ca(cn=f'CABF preflight {uuid.uuid4().hex[:6]}')
    r = auth_client.get(f'/api/v2/cas/{ca["id"]}/cabf-preflight')
    assert r.status_code == 200, r.get_json()
    data = r.get_json()['data']
    assert data['can_enable'] is True and data['cabf_mode'] is False
    assert 'cabf.operator_duties' in {f['code'] for f in data['findings']}
    with app.app_context():
        assert db.session.get(CA, ca['id']).cabf_mode is False


def test_a_validation_type_outside_the_four_is_refused(app, auth_client, create_ca):
    ca = create_ca(cn=f'CABF type {uuid.uuid4().hex[:6]}')
    assert _patch(auth_client, ca['id'], cabfValidationType='qv').status_code == 400
    r = _patch(auth_client, ca['id'], cabfValidationType='OV')
    assert r.status_code == 200 and r.get_json()['data']['cabf_validation_type'] == 'ov'


# ---- nodes --------------------------------------------------------------------------------

def test_cluster_nodes_below_counts_the_running_older_nodes(app):
    from datetime import timedelta
    from services.scheduler_leader import cluster_nodes_below
    tag = uuid.uuid4().hex[:6]
    now = utc_now()
    rows = {f'{tag}-old': ('3.6', now, 't'), f'{tag}-dev': ('3.7-dev', now, 't'), f'{tag}-new': ('3.8', now, 't'),
            f'{tag}-mute': (None, now, 't'), f'{tag}-stale': ('3.6', now - timedelta(hours=1), 't'),
            f'{tag}-stopped': ('3.6', now, None)}
    with app.app_context():
        for node_id, (version, beat, token) in rows.items():
            db.session.add(ClusterNode(node_id=node_id, started_at=beat, heartbeat_at=beat, is_leader=False,
                                       version=version, instance_token=token))
        db.session.commit()
        try:
            mine = [n for n in cluster_nodes_below('3.7') if n.startswith(tag)]
            assert mine == sorted([f'{tag}-mute', f'{tag}-old'])
        finally:
            ClusterNode.query.filter(ClusterNode.node_id.like(f'{tag}-%')).delete(synchronize_session=False)
            db.session.commit()


def test_a_finding_carries_the_values_its_message_names(app, auth_client, create_ca):
    """The interface words a code in its own language from these values, the URL here."""
    ca = create_ca(cn=f'CABF params {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = True
        row.set_cdp_urls(['https://pki.example.com/params.crl'])
        db.session.commit()
    r = auth_client.get(f'/api/v2/cas/{ca["id"]}/cabf-preflight')
    assert r.status_code == 200, r.get_json()
    findings = {f['code']: f for f in r.get_json()['data']['findings']}
    assert findings['cabf.cdp_not_http']['params'] == {'url': 'https://pki.example.com/params.crl'}
    assert 'params' not in findings['cabf.operator_duties']


def test_a_refusal_carries_the_values_of_each_violation():
    from services.cabf.names import dns_name_violations
    from services.cabf.errors import CabfRefused
    details = CabfRefused(dns_name_violations('printer')).as_details()
    internal = next(v for v in details['violations'] if v['code'] == 'cabf.internal_domain_name')
    assert internal['params'] == {'name': 'printer'}


def test_a_capped_duration_is_a_variant_of_its_code():
    from services.cabf.bindings import _duration
    capped = _duration(398 * 86400, 200, 'EST', 'cabf.bound_est_validity')
    assert capped['params'] == {'days': '398', 'variant': 'capped', 'capped': 199, 'limit': 200}
    assert _duration(90 * 86400, 200, 'EST', 'cabf.bound_est_validity')['params'] == {'days': '90'}

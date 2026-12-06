"""qcStatements and policy OIDs of a template reach every issuance path that
reads template extensions, survive renewal, and show up decoded."""
import base64
import json
import itertools

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, Certificate, CertificateTemplate, db
from tests.test_csr_sign_extra_names import _csr, _upload
from tests.test_acme_profile_template import _drop_template
from utils.qc_statements import QC_STATEMENTS_OID, decode_qc_statements

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

_SEQ = itertools.count(1)
QC = {
    'compliance': True, 'type': 'esign', 'sscd': True,
    'pds': [{'url': 'https://pki.example.test/pds_en.pdf', 'language': 'en'}],
    'retention_period': 10,
    'limit_value': {'currency': 'EUR', 'amount': 1000, 'exponent': 0},
    'semantics': 'eidas-natural',
}
POLICIES = ['0.4.0.194112.1.2']
CPS_URI = 'https://ca.example.test/cps'
CPS_OID = '1.3.6.1.4.1.99999.1'


def _tpl_ext(**extra):
    ext = {'key_usage': ['digitalSignature', 'contentCommitment'],
           'extended_key_usage': ['clientAuth'],
           'qc_statements': QC, 'certificate_policies': POLICIES}
    ext.update(extra)
    return ext


@pytest.fixture
def make_template(app):
    made = []

    def make(ext=None):
        with app.app_context():
            tpl = CertificateTemplate(
                name=f'qc-tpl-{next(_SEQ)}', template_type='custom', key_type='RSA-2048',
                validity_days=30, digest='sha256', dn_template=json.dumps({'CN': '{cn}'}),
                extensions_template=json.dumps(_tpl_ext() if ext is None else ext))
            db.session.add(tpl)
            db.session.commit()
            made.append(tpl.id)
            return tpl.id
    yield make
    for tpl_id in made:
        _drop_template(app, tpl_id)


@pytest.fixture
def cps_ca(app, create_ca):
    ca = create_ca(cn=f'QC CPS CA {next(_SEQ)}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cps_enabled, row.cps_uri, row.cps_oid = True, CPS_URI, CPS_OID
        db.session.commit()
    return ca


def _cert(app, cert_id):
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        return x509.load_pem_x509_certificate(base64.b64decode(row.crt))


def _qc(cert):
    try:
        ext = cert.extensions.get_extension_for_oid(QC_STATEMENTS_OID)
    except x509.ExtensionNotFound:
        return None
    assert ext.critical is False
    return decode_qc_statements(ext.value.value)


def _policy_oids(cert):
    try:
        pol = cert.extensions.get_extension_for_class(x509.CertificatePolicies).value
    except x509.ExtensionNotFound:
        return None
    return [p.policy_identifier.dotted_string for p in pol]


def _assert_qualified(cert, with_cps=True):
    assert _qc(cert) == QC
    expected = ([CPS_OID] if with_cps else []) + POLICIES
    assert _policy_oids(cert) == expected


class TestIssueForm:
    def test_template_qualifies_the_certificate(self, app, auth_client, cps_ca, make_template):
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-form.example.test', 'ca_id': cps_ca['id'], 'template_id': make_template()})
        assert r.status_code in (200, 201), r.get_json()
        cert = _cert(app, r.get_json()['data']['id'])
        _assert_qualified(cert)
        pol = cert.extensions.get_extension_for_class(x509.CertificatePolicies).value
        assert pol[0].policy_qualifiers == [CPS_URI]

    def test_no_cps_still_gets_template_policies(self, app, auth_client, create_ca, make_template):
        ca = create_ca(cn='QC no CPS CA')
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-nocps.example.test', 'ca_id': ca['id'], 'template_id': make_template()})
        assert r.status_code in (200, 201), r.get_json()
        _assert_qualified(_cert(app, r.get_json()['data']['id']), with_cps=False)

    def test_template_without_qc_is_unchanged(self, app, auth_client, cps_ca, make_template):
        tpl = make_template({'extended_key_usage': ['clientAuth']})
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-none.example.test', 'ca_id': cps_ca['id'], 'template_id': tpl})
        assert r.status_code in (200, 201), r.get_json()
        cert = _cert(app, r.get_json()['data']['id'])
        assert _qc(cert) is None
        assert _policy_oids(cert) == [CPS_OID]


class TestSignCsr:
    def test_sign_csr_form(self, app, auth_client, cps_ca, make_template):
        csr_id = _upload(auth_client, _csr('qc-sign.example.test'))
        r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={
            'ca_id': cps_ca['id'], 'validity_days': 30, 'template_id': make_template()})
        assert r.status_code in (200, 201), r.get_json()
        _assert_qualified(_cert(app, csr_id))

    def test_bulk_sign(self, app, auth_client, cps_ca, make_template):
        csr_id = _upload(auth_client, _csr('qc-bulk.example.test'))
        r = auth_client.post('/api/v2/csrs/bulk/sign', json={
            'ids': [csr_id], 'ca_id': cps_ca['id'], 'validity_days': 30,
            'template_id': make_template()})
        assert r.status_code == 200, r.get_json()
        _assert_qualified(_cert(app, csr_id))

    def test_bound_template_acme_style(self, app, auth_client, cps_ca, make_template):
        from services.cert.service import CertificateService
        csr_id = _upload(auth_client, _csr('qc-acme.example.test'))
        with app.app_context():
            ca_refid = db.session.get(CA, cps_ca['id']).refid
            CertificateService.sign_csr(cert_id=csr_id, caref=ca_refid, validity_days=30,
                                        template_id=make_template())
        _assert_qualified(_cert(app, csr_id))

    def test_csr_cannot_bring_its_own_qc_statements(self, app, auth_client, cps_ca):
        csr = _csr('qc-csr.example.test')
        key = ec.generate_private_key(ec.SECP256R1())
        evil = (x509.CertificateSigningRequestBuilder()
                .subject_name(csr.subject)
                .add_extension(x509.UnrecognizedExtension(
                    QC_STATEMENTS_OID, bytes.fromhex('3008300606042b06010505')), critical=False)
                .sign(key, hashes.SHA256()))
        csr_id = _upload(auth_client, evil)
        r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={
            'ca_id': cps_ca['id'], 'validity_days': 30})
        assert r.status_code in (200, 201), r.get_json()
        assert _qc(_cert(app, csr_id)) is None

    def test_wstep_bridge_carries_the_matched_template(self, app, cps_ca, make_template):
        """WSTEP signs through the bridge with the template it matched: its policy
        OIDs and qcStatements land on the certificate."""
        from services.ca.ca_service import CAService
        csr = _csr('qc-bridge.example.test')
        with app.app_context():
            ca = db.session.get(CA, cps_ca['id'])
            pem, *_ = CAService.sign_csr_from_crypto(
                ca, csr, validity_days=30, source='wstep', policy_template_id=make_template())
        _assert_qualified(x509.load_pem_x509_certificate(pem if isinstance(pem, bytes) else pem.encode()))

    def test_est_adds_nothing(self, app, cps_ca, make_template):
        """EST has no template: only the CA's own policy."""
        from api.est_protocol import sign_est_csr
        make_template()
        with app.app_context():
            pem, *_ = sign_est_csr(db.session.get(CA, cps_ca['id']), _csr('qc-est.example.test'))
        cert = x509.load_pem_x509_certificate(pem if isinstance(pem, bytes) else pem.encode())
        assert _qc(cert) is None
        assert _policy_oids(cert) == [CPS_OID]


class TestApproval:
    def test_approved_issuance_carries_the_template(self, app, cps_ca, make_template):
        from tests.test_approval_template_issuance import _issue_from_request
        cert, _ = _issue_from_request(app, None, {
            'cn': 'qc-approval.example.test', 'ca_id': cps_ca['id'], 'cert_type': 'server',
            'template_id': make_template()})
        _assert_qualified(cert)


class TestScep:
    def test_profile_template(self, app, cps_ca, make_template):
        from tests.test_scep_defaults_and_template_ekus import _csr as scep_csr, _issue
        with app.app_context():
            tpl = db.session.get(CertificateTemplate, make_template())
            cert = _issue(app, cps_ca['id'], scep_csr('qc-scep.example.test'), template=tpl,
                          txn='scep-qc')
        _assert_qualified(cert)

    def test_no_template_no_qc(self, app, cps_ca):
        from tests.test_scep_defaults_and_template_ekus import _csr as scep_csr, _issue
        cert = _issue(app, cps_ca['id'], scep_csr('qc-scep-none.example.test'), txn='scep-qc-none')
        assert _qc(cert) is None
        assert _policy_oids(cert) == [CPS_OID]


class TestRenewal:
    def test_renewal_keeps_qc_and_template_policies(self, app, auth_client, cps_ca, make_template):
        from services.cert.renewal import renew_certificate_in_place
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-renew.example.test', 'ca_id': cps_ca['id'], 'template_id': make_template()})
        assert r.status_code in (200, 201), r.get_json()
        cert_id = r.get_json()['data']['id']
        with app.app_context():
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        _assert_qualified(_cert(app, cert_id))

    def test_renewal_follows_the_ca_cps_change(self, app, auth_client, cps_ca, make_template):
        from services.cert.renewal import renew_certificate_in_place
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-renew2.example.test', 'ca_id': cps_ca['id'], 'template_id': make_template()})
        cert_id = r.get_json()['data']['id']
        with app.app_context():
            ca = db.session.get(CA, cps_ca['id'])
            ca.cps_oid = '1.3.6.1.4.1.99999.2'
            db.session.commit()
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _policy_oids(_cert(app, cert_id)) == ['1.3.6.1.4.1.99999.2'] + POLICIES

    def test_renewal_drops_a_policy_the_template_no_longer_lists(self, app, auth_client, cps_ca,
                                                                 make_template):
        from services.cert.renewal import renew_certificate_in_place
        tpl_id = make_template()
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-renew4.example.test', 'ca_id': cps_ca['id'], 'template_id': tpl_id})
        cert_id = r.get_json()['data']['id']
        with app.app_context():
            tpl = db.session.get(CertificateTemplate, tpl_id)
            ext = json.loads(tpl.extensions_template)
            ext['certificate_policies'] = []
            tpl.extensions_template = json.dumps(ext)
            db.session.commit()
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _policy_oids(_cert(app, cert_id)) == [CPS_OID]

    def test_plain_certificate_renews_without_extras(self, app, auth_client, cps_ca):
        from services.cert.renewal import renew_certificate_in_place
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-renew3.example.test', 'ca_id': cps_ca['id']})
        cert_id = r.get_json()['data']['id']
        with app.app_context():
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        cert = _cert(app, cert_id)
        assert _qc(cert) is None
        assert _policy_oids(cert) == [CPS_OID]


class TestDisplay:
    def _issued(self, app, auth_client, cps_ca, make_template):
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'qc-display.example.test', 'ca_id': cps_ca['id'], 'template_id': make_template()})
        return r.get_json()['data']['id']

    def test_parse_certificate_extensions(self, app, auth_client, cps_ca, make_template):
        from utils.cert_extensions import parse_certificate_extensions
        cert_id = self._issued(app, auth_client, cps_ca, make_template)
        with app.app_context():
            pem = base64.b64decode(db.session.get(Certificate, cert_id).crt).decode()
        ext = parse_certificate_extensions(pem)['qc_statements']
        assert ext['critical'] is False
        assert {k: ext[k] for k in QC} == QC

    def test_parsing_mixin_names_it_instead_of_unknown_oid(self, app, auth_client, cps_ca,
                                                           make_template):
        from services.trust_store.parsing_mixin import ParsingMixin
        cert_id = self._issued(app, auth_client, cps_ca, make_template)
        with app.app_context():
            pem = base64.b64decode(db.session.get(Certificate, cert_id).crt).decode()
        details = ParsingMixin.parse_certificate_details(pem.encode())
        assert 'qcStatements' in details['extensions']
        assert details['extensions']['qcStatements']['compliance'] is True
        assert not any(k.startswith('Unknown OID (1.3.6.1.5.5.7.1.3)') for k in details['extensions'])

    def test_a_certificate_issued_elsewhere_is_decoded_too(self):
        from tests.test_qc_statements_module import FULL, _cert as foreign_cert
        from utils import qc_statements
        from utils.cert_extensions import parse_certificate_extensions
        pem = foreign_cert(qc_statements.qc_statements_extension({'qc_statements': FULL})) \
            .public_bytes(serialization.Encoding.PEM).decode()
        assert {k: parse_certificate_extensions(pem)['qc_statements'][k] for k in FULL} == FULL


DV, OV = '2.23.140.1.2.1', '2.23.140.1.2.2'
QCP_W = '0.4.0.194112.1.4'
ANY = '2.5.29.32.0'


@pytest.fixture
def any_policy_ca(app, create_ca):
    """A CA publishing its CPS under anyPolicy, the default OID."""
    ca = create_ca(cn=f'VT anyPolicy CA {next(_SEQ)}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cps_enabled, row.cps_uri, row.cps_oid = True, CPS_URI, '2.5.29.32.0'
        db.session.commit()
    return ca


@pytest.fixture
def dv_ca(app, create_ca):
    """A CA publishing its CPS under the DV reserved OID (documented in UPGRADE)."""
    ca = create_ca(cn=f'VT DV CA {next(_SEQ)}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cps_enabled, row.cps_uri, row.cps_oid = True, CPS_URI, DV
        db.session.commit()
    return ca


def _infos(cert):
    pol = cert.extensions.get_extension_for_class(x509.CertificatePolicies).value
    return [(p.policy_identifier.dotted_string, p.policy_qualifiers) for p in pol]


def _issue(auth_client, ca, tpl_id, cn):
    r = auth_client.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca['id'], 'template_id': tpl_id})
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()['data']['id']


class TestValidationType:
    """#477: the template's CA/B Forum reserved OID comes first, never beside anyPolicy."""

    def test_any_policy_ca_puts_its_cps_on_the_reserved_oid(self, app, auth_client, any_policy_ca,
                                                            make_template):
        tpl = make_template({'certificate_policies': [QCP_W, OV]})
        cert = _cert(app, _issue(auth_client, any_policy_ca, tpl, 'vt-any.example.test'))
        assert _infos(cert) == [(OV, [CPS_URI]), (QCP_W, None)]

    def test_own_ca_policy_follows_the_reserved_oid(self, app, auth_client, cps_ca, make_template):
        tpl = make_template({'certificate_policies': [OV]})
        cert = _cert(app, _issue(auth_client, cps_ca, tpl, 'vt-own.example.test'))
        assert _infos(cert) == [(OV, None), (CPS_OID, [CPS_URI])]

    def test_a_template_stored_with_two_types_loses_neither(self, app, auth_client, any_policy_ca,
                                                            make_template):
        tpl = make_template({'certificate_policies': [DV, OV]})
        cert = _cert(app, _issue(auth_client, any_policy_ca, tpl, 'vt-two.example.test'))
        assert _infos(cert) == [(DV, [CPS_URI]), (OV, None)]

    def test_renewal_keeps_the_type(self, app, auth_client, any_policy_ca, make_template):
        from services.cert.renewal import renew_certificate_in_place
        cert_id = _issue(auth_client, any_policy_ca, make_template({'certificate_policies': [OV]}),
                         'vt-renew.example.test')
        with app.app_context():
            result = renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _infos(_cert(app, cert_id)) == [(OV, [CPS_URI])]
        assert result['notices'] == []

    def test_any_policy_of_a_stored_template_is_not_issued_beside_the_type(
            self, app, auth_client, cps_ca, make_template):
        tpl = make_template({'certificate_policies': [ANY, OV]})
        cert = _cert(app, _issue(auth_client, cps_ca, tpl, 'vt-anytpl.example.test'))
        assert _infos(cert) == [(OV, None), (CPS_OID, [CPS_URI])]

    def test_renewal_drops_an_any_policy_the_original_carried_beside_the_type(
            self, app, auth_client, cps_ca, make_template, monkeypatch):
        from services.cert.renewal import renew_certificate_in_place
        from utils import qc_statements
        P = lambda o, q=None: x509.PolicyInformation(x509.ObjectIdentifier(o), q)
        monkeypatch.setattr(qc_statements, 'build_certificate_policies', lambda *a, **k: (
            x509.CertificatePolicies([P(OV), P(CPS_OID, [CPS_URI]), P(ANY)])))
        cert_id = _issue(auth_client, cps_ca, make_template({'certificate_policies': [OV, ANY]}),
                         'vt-anyrenew.example.test')
        assert _infos(_cert(app, cert_id))[-1] == (ANY, None)
        monkeypatch.undo()
        with app.app_context():
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _infos(_cert(app, cert_id)) == [(OV, None), (CPS_OID, [CPS_URI])]

    def test_a_type_from_the_ca_drops_the_template_any_policy(self, app, auth_client, dv_ca,
                                                              make_template):
        tpl = make_template({'certificate_policies': [ANY]})
        cert = _cert(app, _issue(auth_client, dv_ca, tpl, 'vt-cadv.example.test'))
        assert _infos(cert) == [(DV, [CPS_URI])]

    def test_renewal_under_a_ca_type_drops_a_carried_any_policy(self, app, auth_client, dv_ca,
                                                                make_template, monkeypatch):
        from services.cert.renewal import renew_certificate_in_place
        from utils import qc_statements
        P = lambda o, q=None: x509.PolicyInformation(x509.ObjectIdentifier(o), q)
        monkeypatch.setattr(qc_statements, 'build_certificate_policies', lambda *a, **k: (
            x509.CertificatePolicies([P(DV, [CPS_URI]), P(ANY)])))
        cert_id = _issue(auth_client, dv_ca, make_template({'certificate_policies': [ANY]}),
                         'vt-cadvrenew.example.test')
        assert _infos(_cert(app, cert_id))[-1] == (ANY, None)
        monkeypatch.undo()
        with app.app_context():
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _infos(_cert(app, cert_id)) == [(DV, [CPS_URI])]

    def test_a_type_the_ca_no_longer_publishes_is_reported_without_blaming_the_template(
            self, app, auth_client, dv_ca, make_template):
        from services.cert.renewal import renew_certificate_in_place
        cert_id = _issue(auth_client, dv_ca, make_template({'certificate_policies': []}),
                         'vt-cachange.example.test')
        with app.app_context():
            db.session.get(CA, dv_ca['id']).cps_oid = CPS_OID
            db.session.commit()
            result = renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _infos(_cert(app, cert_id)) == [(CPS_OID, [CPS_URI])]
        assert len(result['notices']) == 1
        assert DV in result['notices'][0] and 'its template or its CA' in result['notices'][0]

    @pytest.mark.parametrize('now_listed', [[DV], []])
    def test_renewal_after_the_template_changed_type_carries_none(self, app, auth_client,
                                                                  any_policy_ca, make_template,
                                                                  now_listed):
        """A renewal keeps the original's names: it never adds a type it did not carry,
        and says which type it left out."""
        from services.cert.renewal import renew_certificate_in_place
        tpl_id = make_template({'certificate_policies': [OV]})
        cert_id = _issue(auth_client, any_policy_ca, tpl_id, f'vt-renew2-{len(now_listed)}.example.test')
        with app.app_context():
            tpl = db.session.get(CertificateTemplate, tpl_id)
            tpl.extensions_template = json.dumps({'certificate_policies': now_listed})
            db.session.commit()
            result = renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _infos(_cert(app, cert_id)) == [('2.5.29.32.0', [CPS_URI])]
        assert len(result['notices']) == 1 and OV in result['notices'][0]

    def test_wstep_bridge_orders_the_reserved_oid_first(self, app, any_policy_ca, make_template):
        from services.ca.ca_service import CAService
        tpl = make_template({'certificate_policies': [QCP_W, DV]})
        with app.app_context():
            pem, *_ = CAService.sign_csr_from_crypto(
                db.session.get(CA, any_policy_ca['id']), _csr('vt-wstep.example.test'),
                validity_days=30, source='wstep', policy_template_id=tpl)
        cert = x509.load_pem_x509_certificate(pem if isinstance(pem, bytes) else pem.encode())
        assert _infos(cert) == [(DV, [CPS_URI]), (QCP_W, None)]


class TestValidationTypeInTheDetail:
    def test_certificate_detail_reads_it_from_the_certificate(self, app, auth_client, any_policy_ca,
                                                              make_template):
        cert_id = _issue(auth_client, any_policy_ca, make_template({'certificate_policies': [OV]}),
                         'vt-detail.example.test')
        r = auth_client.get(f'/api/v2/certificates/{cert_id}')
        assert r.status_code == 200
        assert r.get_json()['data']['validation_type'] == 'ov'
        assert r.get_json()['data']['extensions']['certificate_policies']['policies'][0]['oid'] == OV

    def test_null_without_a_type_and_absent_from_a_ca(self, app, auth_client, any_policy_ca):
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'vt-none.example.test', 'ca_id': any_policy_ca['id']})
        detail = auth_client.get(f"/api/v2/certificates/{r.get_json()['data']['id']}").get_json()['data']
        assert 'validation_type' in detail and detail['validation_type'] is None
        ca = auth_client.get(f"/api/v2/cas/{any_policy_ca['id']}").get_json()['data']
        assert 'validation_type' not in ca

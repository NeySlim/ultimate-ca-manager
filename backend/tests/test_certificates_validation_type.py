"""certificates.validation_type (#477): the CA/Browser Forum type a certificate's own policy OID
names, stored with crt on every issuance and import path, listed and filtered by the API."""
import base64
import datetime
import itertools
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, CertificateTemplate, db
from tests.test_acme_profile_template import _drop_template
from tests.test_csr_sign_extra_names import _csr, _upload

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

DV, OV, IV, EV = '2.23.140.1.2.1', '2.23.140.1.2.2', '2.23.140.1.2.3', '2.23.140.1.1'
OIDS = {'dv': DV, 'ov': OV, 'iv': IV, 'ev': EV}
_SEQ = itertools.count(1)


def _pem(cn, oids=(), ca=False):
    """A self-signed PEM, base64 as the crt column holds it, carrying *oids* as policies."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30))
               .add_extension(x509.BasicConstraints(ca, None), critical=True))
    if oids:
        builder = builder.add_extension(x509.CertificatePolicies(
            [x509.PolicyInformation(x509.ObjectIdentifier(o), None) for o in oids]), critical=False)
    return base64.b64encode(builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)).decode()


def _stored(app, cert_id):
    with app.app_context():
        return db.session.get(Certificate, cert_id).validation_type


@pytest.fixture
def ov_template(app):
    made = []
    with app.app_context():
        tpl = CertificateTemplate(
            name=f'vt-tpl-{next(_SEQ)}-{uuid.uuid4().hex[:6]}', template_type='custom', key_type='RSA-2048',
            validity_days=30, digest='sha256', dn_template=json.dumps({'CN': '{cn}'}),
            extensions_template=json.dumps({'key_usage': ['digitalSignature'],
                                            'extended_key_usage': ['serverAuth'],
                                            'certificate_policies': [OV]}))
        db.session.add(tpl)
        db.session.commit()
        made.append(tpl.id)
    yield made[0]
    _drop_template(app, made[0])


@pytest.fixture
def dv_ca(app, create_ca):
    """A CA whose own policy is the DV OID: the paths without a template carry it too."""
    ca = create_ca(cn=f'VT DV CA {next(_SEQ)}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cps_enabled, row.cps_uri, row.cps_oid = True, 'https://ca.example.test/cps', DV
        db.session.commit()
    return ca


class TestTheColumnFollowsCrt:
    @pytest.mark.parametrize('kind', sorted(OIDS))
    def test_each_type(self, kind):
        assert Certificate(refid='x', descr='x', crt=_pem('vt.test', [OIDS[kind]])).validation_type == kind

    @pytest.mark.parametrize('oids,ca', [((), False), ((DV, OV), False), ((OV,), True), (('1.2.3.4',), False)],
                             ids=['no-policy', 'two-types', 'ca', 'other-policy'])
    def test_none(self, oids, ca):
        assert Certificate(refid='x', descr='x', crt=_pem('vt.test', oids, ca)).validation_type is None

    def test_a_new_crt_replaces_the_type(self):
        row = Certificate(refid='x', descr='x', crt=_pem('vt.test', [EV]))
        assert row.validation_type == 'ev'
        row.crt = _pem('vt.test')
        assert row.validation_type is None

    @pytest.mark.parametrize('crt', [None, '', 'bm90IGEgY2VydGlmaWNhdGU='], ids=['none', 'empty', 'unreadable'])
    def test_a_crt_cleared_or_unreadable_clears_what_followed_it(self, crt):
        row = Certificate(refid='x', descr='x', crt=_pem('vt.test', [EV]))
        assert (row.validation_type, row.key_bits, row.sig_hash) == ('ev', 256, 'sha256')
        row.crt = crt
        assert (row.validation_type, row.key_bits, row.sig_hash) == (None, None, None)


class TestIssuancePaths:
    def test_issue_form(self, app, auth_client, create_ca, ov_template):
        ca = create_ca(cn=f'VT form CA {next(_SEQ)}')
        r = auth_client.post('/api/v2/certificates', json={
            'cn': 'vt-form.example.test', 'ca_id': ca['id'], 'template_id': ov_template})
        assert r.status_code in (200, 201), r.get_json()
        assert _stored(app, r.get_json()['data']['id']) == 'ov'

    def test_sign_csr(self, app, auth_client, create_ca, ov_template):
        ca = create_ca(cn=f'VT csr CA {next(_SEQ)}')
        csr_id = _upload(auth_client, _csr('vt-csr.example.test'))
        r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={
            'ca_id': ca['id'], 'validity_days': 30, 'template_id': ov_template})
        assert r.status_code in (200, 201), r.get_json()
        assert _stored(app, csr_id) == 'ov'

    def test_service_sign_csr_as_acme_does(self, app, auth_client, create_ca, ov_template):
        from services.cert.service import CertificateService
        ca = create_ca(cn=f'VT acme CA {next(_SEQ)}')
        csr_id = _upload(auth_client, _csr('vt-acme.example.test'))
        with app.app_context():
            CertificateService.sign_csr(cert_id=csr_id, caref=db.session.get(CA, ca['id']).refid,
                                        validity_days=30, template_id=ov_template, source='acme')
        assert _stored(app, csr_id) == 'ov'

    def test_renewal_follows_the_new_certificate(self, app, auth_client, dv_ca):
        from services.cert.renewal import renew_certificate_in_place
        r = auth_client.post('/api/v2/certificates', json={'cn': 'vt-renew.example.test', 'ca_id': dv_ca['id']})
        cert_id = r.get_json()['data']['id']
        assert _stored(app, cert_id) == 'dv'
        with app.app_context():
            # Cleared behind the listener's back: only the renewal's new crt can set it again
            Certificate.query.filter_by(id=cert_id).update({'validation_type': None})
            db.session.commit()
            renew_certificate_in_place(db.session.get(Certificate, cert_id), username='test')
        assert _stored(app, cert_id) == 'dv'

    def test_scep(self, app, dv_ca):
        from models.scep import SCEPRequest
        from services.scep.scep_service import SCEPService
        csr = _csr('vt-scep.example.test')
        with app.app_context():
            ca = db.session.get(CA, dv_ca['id'])
            req = SCEPRequest(transaction_id=f'vt-scep-{uuid.uuid4().hex[:8]}', ca_refid=ca.refid,
                              csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                              status='pending', subject=csr.subject.rfc4514_string())
            db.session.add(req)
            db.session.flush()
            refid = SCEPService(ca_refid=ca.refid, auto_approve=True)._auto_approve_request(req, csr)
            db.session.commit()
            assert Certificate.query.filter_by(refid=refid).one().validation_type == 'dv'

    def test_approval(self, app, dv_ca):
        from tests.test_approval_template_issuance import _issue_from_request
        _cert, (row_id, *_rest) = _issue_from_request(app, None, {
            'cn': 'vt-approval.example.test', 'ca_id': dv_ca['id'], 'cert_type': 'server'})
        assert _stored(app, row_id) == 'dv'

    def test_mtls(self, app, auth_client, dv_ca):
        from models.auth_certificate import AuthCertificate
        r = auth_client.post('/api/v2/mtls/certificates', data=json.dumps(
            {'password': 'changeme123', 'ca_id': dv_ca['id'], 'name': 'vt-mtls'}), content_type='application/json')
        assert r.status_code == 201, r.get_json()
        data = r.get_json()['data']
        try:
            assert _stored(app, data['certificate_id']) == 'dv'
        finally:
            with app.app_context():
                AuthCertificate.query.filter_by(id=data['id']).delete()
                db.session.commit()


class TestImportPaths:
    def test_import_api(self, app, auth_client):
        cn = f'vt-import-{uuid.uuid4().hex[:6]}.example.test'
        pem = base64.b64decode(_pem(cn, [IV])).decode()
        r = auth_client.post('/api/v2/certificates/import', data={'pem_content': pem},
                             content_type='multipart/form-data')
        assert r.status_code in (200, 201), r.get_json()
        assert _stored(app, r.get_json()['data']['id']) == 'iv'

    def test_import_service(self, app):
        from services.cert_service import CertificateService
        cn = f'vt-import-svc-{uuid.uuid4().hex[:6]}.example.test'
        with app.app_context():
            row = CertificateService.import_certificate(descr=cn, cert_pem=base64.b64decode(_pem(cn, [EV])).decode())
            assert row.validation_type == 'ev'


@pytest.fixture
def listed(app):
    """One certificate of each type and one without, under a search prefix of their own."""
    prefix = f'vtlist-{uuid.uuid4().hex[:6]}'
    ids = {}
    with app.app_context():
        for kind in (*sorted(OIDS), None):
            cn = f'{prefix}-{kind or "none"}.example.test'
            row = Certificate(refid=str(uuid.uuid4()), descr=cn, subject=f'CN={cn}', subject_cn=cn,
                              crt=_pem(cn, [OIDS[kind]] if kind else ()), source='manual')
            db.session.add(row)
            db.session.flush()
            ids[kind] = row.id
        db.session.commit()
    yield prefix, ids
    with app.app_context():
        for row_id in ids.values():
            row = db.session.get(Certificate, row_id)
            if row is not None:
                db.session.delete(row)
        db.session.commit()


def _list(auth_client, prefix, query=''):
    r = auth_client.get(f'/api/v2/certificates?search={prefix}&per_page=100{query}')
    return r.status_code, r.get_json()


class TestListFilter:
    def test_every_item_names_its_type(self, auth_client, listed):
        prefix, ids = listed
        status, body = _list(auth_client, prefix)
        assert status == 200
        assert {c['id']: c['validation_type'] for c in body['data']} == {v: k for k, v in ids.items()}

    @pytest.mark.parametrize('kind', sorted(OIDS))
    def test_each_value(self, auth_client, listed, kind):
        prefix, ids = listed
        status, body = _list(auth_client, prefix, f'&validation_type={kind}')
        assert status == 200
        assert [c['id'] for c in body['data']] == [ids[kind]]
        assert body['meta']['total'] == 1

    def test_none_lists_the_certificates_without_a_type(self, auth_client, listed):
        prefix, ids = listed
        status, body = _list(auth_client, prefix, '&validation_type=none')
        assert status == 200
        assert [c['id'] for c in body['data']] == [ids[None]]

    def test_upper_case_is_read_as_lower_case(self, auth_client, listed):
        prefix, ids = listed
        status, body = _list(auth_client, prefix, '&validation_type=EV')
        assert status == 200 and [c['id'] for c in body['data']] == [ids['ev']]

    @pytest.mark.parametrize('value', ['qv', '', 'dv,ov', '2.23.140.1.2.1'])
    def test_another_value_is_a_400(self, auth_client, listed, value):
        prefix, _ids = listed
        status, body = _list(auth_client, prefix, f'&validation_type={value}')
        assert status == 400, body
        assert 'validation_type' in json.dumps(body)


def test_a_restore_derives_the_type_from_the_restored_certificate(app, tmp_path):
    """Left out of the archive (derived), set again by the listener when the restore writes crt."""
    from tests.test_backup_cross_installation import PASSWORD, Keys, _installation, _only, _service
    from tests.test_restore_replace_dependents import _authority_row, _certificate_row
    include = _only('certificate_authorities', 'certificates')
    refid = f'vt-restore-{uuid.uuid4().hex[:6]}'
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), \
            app.app_context():
        leaf = _certificate_row(refid, _authority_row(f'vt-restore-ca-{uuid.uuid4().hex[:6]}'))
        leaf.crt = _pem(f'{refid}.example.test', [OV])
        db.session.commit()
        svc = _service()
        blob = svc.create_backup(PASSWORD, include=include)
        _key, archived = svc._decrypt_framed(blob, PASSWORD)
    assert 'validation_type' not in archived['certificates'][0]
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), \
            app.app_context():
        _service().restore_backup(blob, PASSWORD, mode='merge')
        assert Certificate.query.filter_by(refid=refid).one().validation_type == 'ov'

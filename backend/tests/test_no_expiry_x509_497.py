"""X.509 certificates without expiry (#497): notAfter 99991231235959Z (RFC 5280 §4.1.2.5), asked for
with ``no_expiry: true`` or by a template, refused under an issuing CA that ends (never clamped),
in CA/Browser Forum mode, beyond a policy cap, and as the template of a protocol profile."""
import base64
import uuid
from datetime import datetime, timezone

import pytest
from cryptography import x509

from models import CA, Certificate, db

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

NO_EXPIRY = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
GENERALIZED = b'\x18\x0f99991231235959Z'
REFUSED = 'a certificate without expiry needs an issuing CA without expiry'


def _ca(auth_client, cn=None, **body):
    data = {'type': 'root', 'commonName': cn or f'NE {uuid.uuid4().hex[:8]}', 'keyAlgo': 'EC', 'keySize': 256,
            **body}
    return auth_client.post('/api/v2/cas', json=data)


def _ca_cert(app, ca_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))


def _leaf(app, cert_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert_id).crt))


@pytest.fixture
def forever_root(auth_client):
    r = _ca(auth_client, no_expiry=True)
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']


@pytest.fixture
def templates(auth_client):
    made = []

    def make(**body):
        r = auth_client.post('/api/v2/templates', json={
            'name': f'ne-{uuid.uuid4().hex[:8]}', 'template_type': 'web_server', **body})
        assert r.status_code == 201, r.get_json()
        made.append(r.get_json()['data']['id'])
        return r.get_json()['data']
    yield make
    for template_id in made:
        auth_client.delete(f'/api/v2/templates/{template_id}')


def _issue(auth_client, ca, **body):
    cn = f'ne-{uuid.uuid4().hex[:8]}.example.test'
    return auth_client.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn], **body})


def _csr_id(auth_client):
    r = auth_client.post('/api/v2/csrs', json={'cn': f'nec-{uuid.uuid4().hex[:8]}.example.test'})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['id']


class TestAuthorities:
    def test_a_root_without_expiry_is_generalized_time_9999(self, app, forever_root):
        cert = _ca_cert(app, forever_root['id'])
        assert cert.not_valid_after_utc == NO_EXPIRY
        assert GENERALIZED in cert.tbs_certificate_bytes

    def test_an_intermediate_needs_a_parent_without_expiry(self, app, auth_client, forever_root, create_ca):
        ok = _ca(auth_client, type='intermediate', parentCAId=forever_root['id'], no_expiry=True)
        assert ok.status_code == 201, ok.get_json()
        assert _ca_cert(app, ok.get_json()['data']['id']).not_valid_after_utc == NO_EXPIRY
        finite = create_ca(cn=f'NE finite {uuid.uuid4().hex[:6]}')
        refused = _ca(auth_client, type='intermediate', parentCAId=finite['id'], no_expiry=True)
        assert refused.status_code == 400
        assert 'a CA without expiry needs a parent CA without expiry' in refused.get_json()['message']

    def test_refused_in_cabf_mode_and_with_a_duration(self, auth_client):
        r = _ca(auth_client, no_expiry=True, cabfMode=True, keyAlgo='EC-P256')
        assert r.status_code == 400 and 'cannot be without expiry' in r.get_json()['message'], r.get_json()
        assert _ca(auth_client, no_expiry=True, validityYears=10).status_code == 400
        assert _ca(auth_client, no_expiry='yes').status_code == 400

    def test_the_mode_is_not_turned_on_for_a_ca_without_expiry(self, app, auth_client, forever_root):
        # At activation as at creation: a blocker of its own, the CA left out of the mode
        r = auth_client.patch(f"/api/v2/cas/{forever_root['id']}", json={'cabf_mode': True})
        assert r.status_code == 409, r.get_json()
        sections = {f['code']: f['section'] for f in r.get_json()['details']['findings']
                    if f['severity'] == 'blocker'}
        # A root lasts at most 9132 days (BR 7.1.2.1.1); 6.3.2 is the subscriber's
        assert sections['cabf.ca_without_expiry'] == '7.1.2.1.1'
        with app.app_context():
            assert db.session.get(CA, forever_root['id']).cabf_mode is False

    def test_the_refusal_cites_the_root_validity_section(self, auth_client, forever_root):
        root = _ca(auth_client, no_expiry=True, cabfMode=True, keyAlgo='EC-P256').get_json()['message']
        assert 'BR 7.1.2.1.1' in root and '6.3.2' not in root, root
        # BR 7.1.2.10.1 leaves the notAfter of a subordinate CA unspecified: no section to cite
        sub = _ca(auth_client, type='intermediate', parentCAId=forever_root['id'], no_expiry=True,
                  cabfMode=True, keyAlgo='EC-P256').get_json()['message']
        assert 'cannot be without expiry' in sub and 'BR ' not in sub, sub

    def test_a_subordinate_finding_cites_no_section(self, app, auth_client, forever_root):
        sub = _ca(auth_client, type='intermediate', parentCAId=forever_root['id'], no_expiry=True)
        assert sub.status_code == 201, sub.get_json()
        with app.app_context():
            from services.cabf.preflight import activation_findings
            found = activation_findings(db.session.get(CA, sub.get_json()['data']['id']))
        assert [f['section'] for f in found if f['code'] == 'cabf.ca_without_expiry'] == ['-']


class TestLeaves:
    def test_issued_under_a_ca_without_expiry(self, app, auth_client, forever_root):
        r = _issue(auth_client, forever_root, no_expiry=True)
        assert r.status_code == 201, r.get_json()
        cert = _leaf(app, r.get_json()['data']['id'])
        assert cert.not_valid_after_utc == NO_EXPIRY and GENERALIZED in cert.tbs_certificate_bytes

    @pytest.mark.parametrize('door', ['issue', 'csr_sign', 'csr_bulk_sign'])
    def test_refused_under_a_ca_that_ends(self, auth_client, create_ca, door):
        ca = create_ca(cn=f'NE ends {uuid.uuid4().hex[:6]}')
        if door == 'issue':
            r = _issue(auth_client, ca, no_expiry=True)
        elif door == 'csr_sign':
            r = auth_client.post(f'/api/v2/csrs/{_csr_id(auth_client)}/sign', json={'ca_id': ca['id'],
                                                                                  'no_expiry': True})
        else:
            r = auth_client.post('/api/v2/csrs/bulk/sign', json={'ids': [_csr_id(auth_client)], 'ca_id': ca['id'],
                                                                 'no_expiry': True})
        assert r.status_code == 400, r.get_json()
        assert REFUSED in r.get_json()['message']

    @pytest.mark.parametrize('bulk', [False, True])
    def test_a_csr_signed_without_expiry(self, app, auth_client, forever_root, bulk):
        csr_id = _csr_id(auth_client)
        if bulk:
            r = auth_client.post('/api/v2/csrs/bulk/sign', json={'ids': [csr_id], 'ca_id': forever_root['id'],
                                                                 'no_expiry': True})
            assert r.status_code == 200 and r.get_json()['data']['success'] == [csr_id], r.get_json()
        else:
            r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': forever_root['id'], 'no_expiry': True})
            assert r.status_code == 200, r.get_json()
        assert _leaf(app, csr_id).not_valid_after_utc == NO_EXPIRY

    def test_not_with_a_duration(self, auth_client, forever_root):
        r = _issue(auth_client, forever_root, no_expiry=True, validity_days=30)
        assert r.status_code == 400 and 'no_expiry' in r.get_json()['message']

    def test_a_policy_cap_refuses_it(self, app, auth_client, forever_root):
        from models.policy import CertificatePolicy
        with app.app_context():
            pol = CertificatePolicy(name=f'ne-cap-{uuid.uuid4().hex[:6]}', policy_type='issuance',
                                    ca_id=forever_root['id'], requires_approval=False, is_active=True, priority=1)
            pol.set_rules({'max_validity_days': 365})
            db.session.add(pol)
            db.session.commit()
            pid = pol.id
        try:
            r = _issue(auth_client, forever_root, no_expiry=True)
            assert r.status_code == 400 and 'without expiry' in r.get_json()['message'], r.get_json()
        finally:
            with app.app_context():
                db.session.delete(db.session.get(CertificatePolicy, pid))
                db.session.commit()

    def test_renewed_without_expiry(self, app, auth_client, forever_root):
        cert_id = _issue(auth_client, forever_root, no_expiry=True).get_json()['data']['id']
        r = auth_client.post(f'/api/v2/certificates/{cert_id}/renew', json={})
        assert r.status_code == 200, r.get_json()
        assert _leaf(app, cert_id).not_valid_after_utc == NO_EXPIRY


class TestTemplates:
    def test_a_template_without_expiry_issues_without_expiry(self, app, auth_client, forever_root, templates):
        tpl = templates(no_expiry=True)
        assert tpl['no_expiry'] is True
        r = _issue(auth_client, forever_root, template_id=tpl['id'])
        assert r.status_code == 201, r.get_json()
        assert _leaf(app, r.get_json()['data']['id']).not_valid_after_utc == NO_EXPIRY
        # A duration named by the request wins over the template's
        r = _issue(auth_client, forever_root, template_id=tpl['id'], validity_days=30)
        assert r.status_code == 201, r.get_json()

    def test_under_a_ca_that_ends_it_is_refused(self, auth_client, create_ca, templates):
        tpl = templates(no_expiry=True)
        r = _issue(auth_client, create_ca(cn=f'NE tpl {uuid.uuid4().hex[:6]}'), template_id=tpl['id'])
        assert r.status_code == 400 and REFUSED in r.get_json()['message']

    @pytest.mark.usefixtures('no_profiles_key')
    def test_never_bound_to_a_protocol_profile(self, app, auth_client, templates):
        forever, finite = templates(no_expiry=True), templates()
        r = auth_client.patch('/api/v2/acme/settings', json={'profiles': {'ne': {'template_id': forever['id']}}})
        assert r.status_code == 400 and 'without expiry' in r.get_json()['message']
        with app.app_context():
            from api.v2.scep import _validate_profile_payload
            ok, err = _validate_profile_payload({'name': 'ne', 'template_id': forever['id']}, partial=True)
            assert not ok and 'without expiry' in err
            from api.v2.windows_profiles import _template_id_list
            ids, err = _template_id_list([forever['id']])
            assert ids is None and 'without expiry' in err
        # A template bound to a profile cannot become one without expiry
        assert auth_client.patch('/api/v2/acme/settings', json={
            'profiles': {'ne': {'template_id': finite['id']}}}).status_code == 200
        try:
            r = auth_client.put(f'/api/v2/templates/{finite["id"]}', json={'no_expiry': True})
            assert r.status_code == 400 and 'ACME profile ne' in r.get_json()['message']
        finally:
            auth_client.patch('/api/v2/acme/settings', json={'profiles': {}})

    def test_a_binding_made_before_refuses_issuance(self, app, templates):
        tpl = templates()
        from models.certificate_template import CertificateTemplate
        from utils.no_expiry import NoExpiryTemplate
        from services.wstep.wstep_service import _template_seconds
        with app.app_context():
            row = db.session.get(CertificateTemplate, tpl['id'])
            row.no_expiry = True
            db.session.commit()
            with pytest.raises(NoExpiryTemplate):
                _template_seconds(row, 30)
            from services.xcep.policy_builder import announced_templates
            assert list(announced_templates(None, [row], log=False)) == []


class TestApprovalSummary:
    """The approver reads that the request is without expiry, never a duration (#497)."""

    @pytest.mark.parametrize('door', ['issue', 'csr'])
    def test_the_summary_says_without_expiry(self, app, auth_client, forever_root, create_user, door):
        from tests.test_approval_on_sign_and_renew import _csr_row, _drop_policy, _operator, _policy
        pid = _policy(app, forever_root['id'], f'ne-approval-{door}')
        operator = _operator(app, create_user)
        try:
            if door == 'issue':
                r = _issue(operator, forever_root, no_expiry=True)
            else:
                csr_id = _csr_row(app, f'ne-approval-{uuid.uuid4().hex[:6]}.example.test')
                r = operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': forever_root['id'],
                                                                        'no_expiry': True})
            assert r.status_code in (200, 201) and r.get_json()['data'].get('approval_required'), r.get_json()
            approval_id = r.get_json()['data']['approval_id']
            summary = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']['request_summary']
            assert summary['no_expiry'] is True
            assert summary['validity_days'] is None and summary['validity_seconds'] is None
        finally:
            _drop_policy(app, pid)


class TestApprovedRenewal:
    def test_the_renewal_summary_says_without_expiry(self, app, auth_client, forever_root, create_user):
        from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
        cert_id = _issue(auth_client, forever_root, no_expiry=True).get_json()['data']['id']
        pid = _policy(app, forever_root['id'], 'ne-approval-renew')
        operator = _operator(app, create_user)
        try:
            r = operator.post(f'/api/v2/certificates/{cert_id}/renew', json={})
            assert r.status_code in (200, 202) and r.get_json()['data'].get('approval_required'), r.get_json()
            approval_id = r.get_json()['data']['approval_id']
            summary = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']['request_summary']
            assert summary['no_expiry'] is True and summary['validity_days'] is None
            r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
            assert r.status_code == 200 and r.get_json()['data'].get('certificate_issued'), r.get_json()
            assert _leaf(app, cert_id).not_valid_after_utc == NO_EXPIRY
        finally:
            _drop_policy(app, pid)


class TestOlderProtocolBinding:
    """A protocol binding made before the template went without expiry: a clear refusal to the
    client within the protocol, the template named in the log, never a generic server error."""

    def _template(self, app):
        from tests.test_policy_algorithms_397_paths import _template
        from models.certificate_template import CertificateTemplate
        with app.app_context():
            tid = _template()
            row = db.session.get(CertificateTemplate, tid)
            row.no_expiry = True
            db.session.commit()
            return tid, row.name

    def test_scep_names_the_cause(self, app, create_ca, caplog):
        from tests.test_policy_algorithms_397_paths import CHALLENGE, _cleanup, _rsa, _scep_request
        from tests.test_scep_rfc8894_operations import FAIL_INFO_OID, PKI_STATUS_OID, _load_ca_material, \
            _response_attributes
        from models.certificate_template import CertificateTemplate
        from services.scep.scep_service import SCEPService
        ca_data = create_ca(cn=f'NE scep {uuid.uuid4().hex[:6]}')
        tid, name = self._template(app)
        try:
            with app.app_context():
                ca, ca_cert, _ = _load_ca_material(ca_data['id'])
                svc = SCEPService(ca.refid, challenge_password=CHALLENGE, auto_approve=True,
                                  template=db.session.get(CertificateTemplate, tid))
                response, _ = svc.process_pkcs_req(
                    _scep_request(ca_cert, _rsa(2048), 'ne-scep.example.test'), '127.0.0.1')
                attrs = _response_attributes(response)
                assert attrs[PKI_STATUS_OID] == '2' and attrs[FAIL_INFO_OID] == '2'
                assert 'without expiry' in attrs['1.3.6.1.5.5.7.24.1']
                assert name not in attrs['1.3.6.1.5.5.7.24.1']
            assert any(name in r.getMessage() and 'without expiry' in r.getMessage() for r in caplog.records)
        finally:
            _cleanup(app, ca_data['id'], template_ids=[tid])

    def test_wstep_names_the_cause(self, app, create_ca, caplog):
        from cryptography.hazmat.primitives import serialization
        from tests.test_policy_algorithms_397_paths import _cleanup, _rsa, _wstep_csr
        from models.ca_template_pin import CATemplatePin
        from services.wstep import wstep_service
        ca_data = create_ca(cn=f'NE wstep {uuid.uuid4().hex[:6]}')
        tid, name = self._template(app)
        try:
            with app.app_context():
                db.session.add(CATemplatePin(ca_id=ca_data['id'], template_id=tid))
                db.session.commit()
                cert_pem, err = wstep_service.issue(
                    db.session.get(CA, ca_data['id']), _wstep_csr(_rsa(2048), 'ne-wstep.example.test')
                    .public_bytes(serialization.Encoding.DER), validity_days=30, profile=None)
                assert cert_pem is None
                assert isinstance(err, str) and 'without expiry' in err and name not in err, err
            assert any(name in r.getMessage() and 'without expiry' in r.getMessage() for r in caplog.records)
        finally:
            _cleanup(app, ca_data['id'], template_ids=[tid])


class TestTemplateImport:
    @pytest.mark.parametrize('value', ['false', 'true', 1, 0])
    def test_no_expiry_is_a_json_boolean(self, app, auth_client, value):
        import json
        from models.certificate_template import CertificateTemplate
        name = f'ne-import-{uuid.uuid4().hex[:8]}'
        r = auth_client.post('/api/v2/templates/import', data={
            'json_content': json.dumps({'name': name, 'template_type': 'custom', 'no_expiry': value})})
        # A batch import skips an invalid entry with its reason, as for any other field
        assert r.status_code == 200 and r.get_json()['data']['imported'] == 0, r.get_json()
        assert f'{name} (no_expiry must be true or false)' in r.get_json()['data']['skipped_items']
        with app.app_context():
            assert CertificateTemplate.query.filter_by(name=name).first() is None

    @pytest.mark.usefixtures('no_profiles_key')
    def test_an_import_does_not_turn_a_bound_template_without_expiry(self, app, auth_client, templates):
        import json
        from models.certificate_template import CertificateTemplate
        finite = templates()
        assert auth_client.patch('/api/v2/acme/settings', json={
            'profiles': {'ne': {'template_id': finite['id']}}}).status_code == 200
        try:
            r = auth_client.post('/api/v2/templates/import', data={
                'update_existing': 'true',
                'json_content': json.dumps({'name': finite['name'], 'no_expiry': True})})
            assert r.status_code == 200 and r.get_json()['data']['updated'] == 0, r.get_json()
            skipped = ' '.join(r.get_json()['data']['skipped_items'])
            assert finite['name'] in skipped and 'ACME profile ne' in skipped, skipped
            with app.app_context():
                assert db.session.get(CertificateTemplate, finite['id']).no_expiry is False
        finally:
            auth_client.patch('/api/v2/acme/settings', json={'profiles': {}})


def test_a_sub_ca_csr_under_a_cabf_ca_is_refused_without_the_subscriber_section(app, auth_client):
    """BR 6.3.2 covers subscriber certificates: signing a sub-CA CSR without expiry under a
    CA in CA/Browser Forum mode is refused without citing it; a leaf still cites it."""
    from api.v2.csrs import _no_expiry_refusal
    r = _ca(auth_client)
    assert r.status_code == 201, r.get_json()
    with app.app_context():
        row = db.session.get(CA, r.get_json()['data']['id'])
        row.cabf_mode = True
        sub = _no_expiry_refusal(row, 1, 1, signs_ca=True)
        leaf = _no_expiry_refusal(row, 1, 1)
        db.session.rollback()
    assert sub == 'A CA without expiry cannot be issued under a CA in CA/Browser Forum mode'
    assert 'BR 6.3.2' in leaf

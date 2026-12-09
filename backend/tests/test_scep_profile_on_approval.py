"""A SCEP request remembers the profile it came through, so that approving
it by hand issues with that profile's template (validity, key usages), as
auto-approval does, instead of the CA defaults."""
import base64
import datetime
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID, NameOID

from models import CA, Certificate, SCEPRequest, db
from models.certificate_template import CertificateTemplate
from models.scep import ScepProfile
from models.system_config import SystemConfig

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _csr(cn):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])).sign(key, hashes.SHA256())


def _template(app, name, validity_days=30, ekus=('clientAuth',)):
    with app.app_context():
        tpl = CertificateTemplate(
            name=name, template_type='usr_cert', key_type='RSA-2048', validity_days=validity_days,
            digest='sha256', dn_template=json.dumps({'CN': '{cn}'}),
            extensions_template=json.dumps({'extended_key_usage': list(ekus)}), is_active=True)
        db.session.add(tpl)
        db.session.commit()
        return tpl.id


def _profile(app, ca_id, name, template_id=None):
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        profile = ScepProfile(name=name, url_slug=name.lower(), ca_refid=ca.refid,
                              template_id=template_id, enabled=True, auto_approve=False)
        db.session.add(profile)
        db.session.commit()
        return profile.id


def _request(app, ca_id, cn, profile_id=None):
    csr = _csr(cn)
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        req = SCEPRequest(transaction_id=f'txn-{cn}', ca_refid=ca.refid,
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject=f'CN={cn}', profile_id=profile_id)
        db.session.add(req)
        db.session.commit()
        return req.id


def _cleanup(app, req_id, profile_id=None, template_id=None):
    with app.app_context():
        req = db.session.get(SCEPRequest, req_id)
        if req is not None:
            if req.cert_refid:
                row = Certificate.query.filter_by(refid=req.cert_refid).first()
                if row:
                    db.session.delete(row)
            db.session.delete(req)
        if profile_id:
            p = db.session.get(ScepProfile, profile_id)
            if p:
                db.session.delete(p)
        if template_id:
            t = db.session.get(CertificateTemplate, template_id)
            if t:
                db.session.delete(t)
        db.session.commit()


def _issued(app, req_id):
    with app.app_context():
        req = db.session.get(SCEPRequest, req_id)
        row = Certificate.query.filter_by(refid=req.cert_refid).first()
        return x509.load_pem_x509_certificate(base64.b64decode(row.crt), default_backend())


def _ekus(cert):
    return set(cert.extensions.get_extension_for_oid(ExtensionOID.EXTENDED_KEY_USAGE).value)


def test_the_profile_service_carries_the_profile(app, create_ca):
    from api.scep_protocol import get_scep_service
    ca = create_ca(cn='SCEP profile carry CA')
    template_id = _template(app, 'scep-carry-tpl')
    profile_id = _profile(app, ca['id'], 'scep-carry', template_id)
    try:
        with app.app_context():
            previous = SystemConfig.query.filter_by(key='scep_enabled').first()
            previous_value = previous.value if previous else None
            if previous is None:
                db.session.add(SystemConfig(key='scep_enabled', value='true'))
            else:
                previous.value = 'true'
            db.session.commit()
            try:
                service, error = get_scep_service('scep-carry')
                assert error is None, error
                assert service.profile_id == profile_id and service.template.id == template_id
            finally:
                row = SystemConfig.query.filter_by(key='scep_enabled').first()
                if previous_value is None:
                    db.session.delete(row)
                else:
                    row.value = previous_value
                db.session.commit()
    finally:
        _cleanup(app, -1, profile_id, template_id)


def test_manual_approval_applies_the_profile_template(app, auth_client, create_ca):
    ca = create_ca(cn='SCEP profile approve CA')
    template_id = _template(app, 'scep-approve-tpl', validity_days=30, ekus=('clientAuth',))
    profile_id = _profile(app, ca['id'], 'scep-approve', template_id)
    req_id = _request(app, ca['id'], 'approve.example.test', profile_id)
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 200, r.get_json()
        assert r.get_json()['data']['profile_id'] == profile_id
        cert = _issued(app, req_id)
        lifetime = cert.not_valid_after_utc - cert.not_valid_before_utc
        assert datetime.timedelta(days=29) < lifetime <= datetime.timedelta(days=31)
        assert _ekus(cert) == {ExtendedKeyUsageOID.CLIENT_AUTH}
    finally:
        _cleanup(app, req_id, profile_id, template_id)


def test_manual_approval_without_a_profile_keeps_the_defaults(app, auth_client, create_ca):
    ca = create_ca(cn='SCEP default approve CA')
    req_id = _request(app, ca['id'], 'default.example.test')
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 200, r.get_json()
        cert = _issued(app, req_id)
        lifetime = cert.not_valid_after_utc - cert.not_valid_before_utc
        assert lifetime > datetime.timedelta(days=300)
        assert ExtendedKeyUsageOID.SERVER_AUTH in _ekus(cert)
    finally:
        _cleanup(app, req_id)


def test_manual_approval_refuses_when_the_profile_is_gone(app, auth_client, create_ca):
    ca = create_ca(cn='SCEP gone profile CA')
    req_id = _request(app, ca['id'], 'gone.example.test', profile_id=999999)
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 409, r.get_json()
        with app.app_context():
            assert db.session.get(SCEPRequest, req_id).status == 'pending'
    finally:
        _cleanup(app, req_id)


def test_manual_approval_reports_a_refusing_ca_as_a_conflict(app, auth_client, create_ca):
    ca = create_ca(cn='SCEP offline approve CA')
    req_id = _request(app, ca['id'], 'offline.example.test')
    try:
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            row.offline = True
            row.offline_reason = 'maintenance'
            db.session.commit()
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 409, r.get_json()
        assert 'offline' in (r.get_json().get('detail') or r.get_json().get('message') or '').lower()
        with app.app_context():
            assert db.session.get(SCEPRequest, req_id).status == 'pending'
    finally:
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            row.offline = False
            db.session.commit()
        _cleanup(app, req_id)


def test_a_profile_with_pending_requests_cannot_be_deleted(app, auth_client, create_ca):
    ca = create_ca(cn='SCEP delete profile CA')
    profile_id = _profile(app, ca['id'], 'scep-delete')
    req_id = _request(app, ca['id'], 'delete.example.test', profile_id)
    try:
        r = auth_client.delete(f'/api/v2/scep/profiles/{profile_id}')
        assert r.status_code == 409, r.get_json()
        r = auth_client.post(f'/api/v2/scep/{req_id}/reject', data=json.dumps({'reason': 'no'}),
                             content_type='application/json')
        assert r.status_code == 200, r.get_json()
        r = auth_client.delete(f'/api/v2/scep/profiles/{profile_id}')
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert db.session.get(ScepProfile, profile_id) is None
    finally:
        _cleanup(app, req_id, profile_id)


def test_a_template_bound_to_a_scep_profile_cannot_be_deleted(app, auth_client, create_ca):
    ca = create_ca(cn='SCEP delete template CA')
    template_id = _template(app, 'scep-bound-tpl')
    profile_id = _profile(app, ca['id'], 'scep-bound', template_id)
    try:
        r = auth_client.delete(f'/api/v2/templates/{template_id}')
        assert r.status_code == 409, r.get_json()
        with app.app_context():
            assert db.session.get(CertificateTemplate, template_id) is not None
    finally:
        _cleanup(app, -1, profile_id, template_id)


def test_manual_approval_of_a_renewal_archives_the_renewed_certificate(app, auth_client, create_ca):
    from services.cert_service import CertificateService
    ca = create_ca(cn='SCEP renewal approve CA')
    with app.app_context():
        ca_row = db.session.get(CA, ca['id'])
        old = CertificateService.create_certificate(
            descr='renew.example.test', caref=ca_row.refid, dn={'CN': 'renew.example.test'},
            cert_type='server_cert', key_type='2048', validity_days=30, username='admin')
        db.session.commit()
        old_id, old_crt = old.id, old.crt
    csr = _csr('renew.example.test')
    with app.app_context():
        ca_row = db.session.get(CA, ca['id'])
        req = SCEPRequest(transaction_id='txn-renewal', ca_refid=ca_row.refid,
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject='CN=renew.example.test', renewal_of=old_crt)
        db.session.add(req)
        db.session.commit()
        req_id = req.id
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert db.session.get(Certificate, old_id).archived is True
    finally:
        _cleanup(app, req_id)
        with app.app_context():
            row = db.session.get(Certificate, old_id)
            if row:
                db.session.delete(row)
            db.session.commit()


@pytest.mark.parametrize('twin', ['hex_serial', 'crlf_pem'])
def test_approving_a_renewal_archives_a_twin_row_too(app, auth_client, create_ca, twin, no_serial_index):
    """A certificate stored twice is replaced once, however the twin stores its serial or PEM."""
    from services.cert_service import CertificateService
    ca = create_ca(cn=f'SCEP renewal twin {twin} CA')
    cn = f'twin-{twin.replace("_", "-")}.example.test'
    with app.app_context():
        ca_row = db.session.get(CA, ca['id'])
        old = CertificateService.create_certificate(
            descr=cn, caref=ca_row.refid, dn={'CN': cn},
            cert_type='server_cert', key_type='2048', validity_days=30, username='admin')
        db.session.commit()
        held = x509.load_pem_x509_certificate(base64.b64decode(old.crt))
        columns = {c.name: getattr(old, c.name) for c in Certificate.__table__.columns
                   if c.name not in ('id', 'refid')}
        if twin == 'hex_serial':
            columns['serial_number'] = format(held.serial_number, 'X')
        else:
            pem = held.public_bytes(serialization.Encoding.PEM).replace(b'\n', b'\r\n')
            columns['crt'] = base64.b64encode(pem).decode()
        twin_row = Certificate(refid=str(uuid.uuid4()), **columns)
        db.session.add(twin_row)
        db.session.commit()
        ids, old_crt = (old.id, twin_row.id), old.crt
        req = SCEPRequest(transaction_id=f'txn-{cn}', ca_refid=ca_row.refid,
                          csr=base64.b64encode(_csr(cn).public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject=f'CN={cn}', renewal_of=old_crt)
        db.session.add(req)
        db.session.commit()
        req_id = req.id
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert [db.session.get(Certificate, i).archived for i in ids] == [True, True]
    finally:
        _cleanup(app, req_id)
        with app.app_context():
            for row_id in ids:
                row = db.session.get(Certificate, row_id)
                if row:
                    db.session.delete(row)
            db.session.commit()


def test_a_second_renewal_of_the_same_certificate_is_refused(app, auth_client, create_ca):
    """Two pending RenewalReqs of one certificate: the first approval claims it, the second is refused."""
    from services.cert_service import CertificateService
    ca = create_ca(cn='SCEP double renewal CA')
    with app.app_context():
        ca_row = db.session.get(CA, ca['id'])
        old = CertificateService.create_certificate(
            descr='twice.example.test', caref=ca_row.refid, dn={'CN': 'twice.example.test'},
            cert_type='server_cert', key_type='2048', validity_days=30, username='admin')
        db.session.commit()
        old_id, old_crt, caref = old.id, old.crt, ca_row.refid
        req_ids = []
        for n in (1, 2):
            req = SCEPRequest(transaction_id=f'txn-renewal-twice-{n}', ca_refid=caref,
                              csr=base64.b64encode(_csr('twice.example.test').public_bytes(
                                  serialization.Encoding.DER)).decode(),
                              status='pending', subject='CN=twice.example.test', renewal_of=old_crt)
            db.session.add(req)
            db.session.commit()
            req_ids.append(req.id)
    try:
        r = auth_client.post(f'/api/v2/scep/{req_ids[0]}/approve', data='{}', content_type='application/json')
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            issued = Certificate.query.filter_by(caref=caref).count()
        r = auth_client.post(f'/api/v2/scep/{req_ids[1]}/approve', data='{}', content_type='application/json')
        assert r.status_code == 409, r.get_json()
        assert 'superseded' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert Certificate.query.filter_by(caref=caref).count() == issued
            assert db.session.get(SCEPRequest, req_ids[1]).status == 'pending'
    finally:
        for req_id in req_ids:
            _cleanup(app, req_id)


def test_a_renewal_of_a_since_revoked_certificate_is_not_approved(app, auth_client, create_ca):
    from services.cert_service import CertificateService
    ca = create_ca(cn='SCEP revoked renewal CA')
    with app.app_context():
        ca_row = db.session.get(CA, ca['id'])
        old = CertificateService.create_certificate(
            descr='revoked.example.test', caref=ca_row.refid, dn={'CN': 'revoked.example.test'},
            cert_type='server_cert', key_type='2048', validity_days=30, username='admin')
        db.session.commit()
        old_id, old_crt, caref = old.id, old.crt, ca_row.refid
        req = SCEPRequest(transaction_id='txn-renewal-revoked', ca_refid=caref,
                          csr=base64.b64encode(_csr('revoked.example.test').public_bytes(
                              serialization.Encoding.DER)).decode(),
                          status='pending', subject='CN=revoked.example.test', renewal_of=old_crt)
        db.session.add(req)
        db.session.commit()
        req_id = req.id
        CertificateService.revoke_certificate(old_id, reason='keyCompromise', username='admin')
        issued = Certificate.query.filter_by(caref=caref).count()
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 409, r.get_json()
        assert 'revoked' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert Certificate.query.filter_by(caref=caref).count() == issued
            assert db.session.get(Certificate, old_id).archived is not True
    finally:
        _cleanup(app, req_id)


def test_scep_history_export_carries_the_profile(app, create_ca):
    from services.backup.export_extended import ExportExtendedMixin
    ca = create_ca(cn='SCEP export CA')
    profile_id = _profile(app, ca['id'], 'scep-export')
    req_id = _request(app, ca['id'], 'export.example.test', profile_id)
    try:
        with app.app_context():
            from services.backup.export_generic import IdentityIndex, export_section
            items = export_section('scep_requests', IdentityIndex())
            mine = [i for i in items if i['transaction_id'] == 'txn-export.example.test']
            # The manifest exports the column itself (renewal_of), not the
            # derived boolean the hand-written exporter used to compute.
            assert mine and mine[0]['profile_id'] == profile_id
            assert mine[0]['renewal_of'] is None
    finally:
        _cleanup(app, req_id, profile_id)


def test_an_issuing_ca_deleted_meanwhile_is_a_conflict_that_names_no_refid(app, auth_client, create_ca, monkeypatch):
    from sqlalchemy import delete
    from services.scep.scep_service import SCEPService
    from utils.ca_serial_counter import next_ca_serial
    ca = create_ca(cn='SCEP vanishing approve CA')
    req_id = _request(app, ca['id'], 'vanishing.example.test')
    with app.app_context():
        refid = db.session.get(CA, ca['id']).refid

    def approve(self, transaction_id, username):
        # The CA's row goes between the request's read and the issuance's count
        row = db.session.get(CA, ca['id'])
        db.session.execute(delete(CA.__table__).where(CA.__table__.c.id == ca['id']))
        next_ca_serial(row)
    monkeypatch.setattr(SCEPService, 'approve_request', approve)
    try:
        r = auth_client.post(f'/api/v2/scep/{req_id}/approve', data='{}', content_type='application/json')
        assert r.status_code == 409, r.get_json()
        assert r.get_json()['message'] == 'The issuing CA was deleted meanwhile'
        assert refid not in r.get_data(as_text=True)
        with app.app_context():
            assert db.session.get(CA, ca['id']) is not None
    finally:
        _cleanup(app, req_id)

"""An external CRL uploaded for an issuer reaches the cross-certificates and the replaced certificates it
issued: marked revoked, no longer served, answered and listed as such (RFC 5280 §5.1.2.6)."""
import io
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from models import CA, RevokedSerial, db
from models.audit_log import AuditLog
from models.ca_cross_certificate import CACrossCertificate
from models.ca_previous_certificate import CAPreviousCertificate
from services.ca import cross_certs
from tests.fixtures.ca_key_world import build_key_world, fingerprint, store_ca
from tests.fixtures.cross_pki import make_cert, new_key, pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def world(app, auth_client):
    w = build_key_world(app, served=True)
    r = auth_client.post(f'/api/v2/cas/{w.ca}/certificate', json={'pem_content': pem(w.renewed)})
    assert r.status_code == 200, r.data
    with app.app_context():
        for root in (w.r1, w.r2):  # their keys are elsewhere: their CRL comes signed
            db.session.get(CA, root).prv = None
        db.session.commit()
    return w


def _crl(world, root, certs, reason=x509.ReasonFlags.key_compromise, number=1000):
    name, key = world.roots[root]
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateRevocationListBuilder()
               .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
               .last_update(now - timedelta(minutes=1)).next_update(now + timedelta(days=7))
               .add_extension(x509.CRLNumber(number), critical=False))
    for cert in certs:
        builder = builder.add_revoked_certificate(
            x509.RevokedCertificateBuilder().serial_number(cert.serial_number)
            .revocation_date(now - timedelta(days=2)).add_extension(x509.CRLReason(reason), critical=False).build())
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def _upload(client, ca_id, crl):
    r = client.post(f'/api/v2/cas/{ca_id}/crl', data={'file': (io.BytesIO(crl), 'x.crl')},
                    content_type='multipart/form-data')
    assert r.status_code in (200, 201), r.data


def test_a_listed_cross_certificate_is_revoked_and_no_longer_served(app, auth_client, world):
    _upload(auth_client, world.r2, _crl(world, 'r2', [world.by_r2]))
    with app.app_context():
        row = db.session.get(CACrossCertificate, world.ids['r2'])
        assert (row.revoked, row.served, row.revoke_reason) == (True, False, 'keyCompromise')
        record = RevokedSerial.query.filter_by(caref=db.session.get(CA, world.r2).refid,
                                               serial_number=str(world.by_r2.serial_number)).one()
        assert record.published is True and record.revoked_at == row.revoked_at
        assert db.session.get(CA, world.ca).revoked is not True
        assert AuditLog.query.filter_by(action='ca_cross_certificate_revoked', resource_id=str(world.ca)).count() == 1


def test_a_listed_replaced_certificate_is_revoked(app, auth_client, world):
    _upload(auth_client, world.r1, _crl(world, 'r1', [world.current]))
    with app.app_context():
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        assert (row.revoked, row.revoke_reason) == (True, 'keyCompromise')
        assert db.session.get(CA, world.ca).is_revoked is False
        assert AuditLog.query.filter_by(action='ca_previous_certificate_revoked',
                                        resource_id=str(world.ca)).count() == 1


@pytest.mark.parametrize('case', ['another issuer', 'on hold', 'not listed'])
def test_nothing_else_is_marked(app, auth_client, world, case):
    """A number is an issuer's own; a hold may be lifted."""
    crl = {'another issuer': lambda: ('r1', [world.by_r2]), 'not listed': lambda: ('r2', [world.leaf]),
           'on hold': lambda: ('r2', [world.by_r2])}[case]()
    reason = x509.ReasonFlags.certificate_hold if case == 'on hold' else x509.ReasonFlags.superseded
    _upload(auth_client, getattr(world, crl[0]), _crl(world, *crl, reason=reason))
    with app.app_context():
        assert db.session.get(CACrossCertificate, world.ids['r2']).revoked is False
        assert CAPreviousCertificate.query.filter_by(ca_id=world.ca).one().revoked is False


def test_an_issuer_of_the_same_name_and_another_key_revokes_nothing_of_it(app, auth_client, world):
    name, key = world.roots['r2'][0], new_key()
    with app.app_context():
        namesake = store_ca(make_cert(name, key)).id
    world.roots['namesake'] = (name, key)
    _upload(auth_client, namesake, _crl(world, 'namesake', [world.by_r2]))
    with app.app_context():
        assert db.session.get(CACrossCertificate, world.ids['r2']).revoked is False


def test_one_attached_after_the_crl_arrives_revoked(app, auth_client, world):
    later = world.sign('r2', days=250)
    _upload(auth_client, world.r2, _crl(world, 'r2', [later]))
    with app.app_context():
        row = cross_certs.attach_certificate(db.session.get(CA, world.ca), later, 'test')[0]
        assert row.fingerprint_sha256 == fingerprint(later)
        assert (row.revoked, row.revoke_reason, row.servable) == (True, 'keyCompromise', False)


def test_one_attached_after_the_crl_gives_its_end_to_the_record(app, auth_client, world):
    later = world.sign('r2', days=250)
    _upload(auth_client, world.r2, _crl(world, 'r2', [later]))
    with app.app_context():
        row = cross_certs.attach_certificate(db.session.get(CA, world.ca), later, 'test')[0]
        db.session.commit()
        record = RevokedSerial.query.filter_by(serial_number=str(later.serial_number)).one()
        assert record.valid_to == row.valid_to


def test_a_crl_uploaded_before_the_upgrade_marks_them_at_the_next_pass(app, auth_client, world):
    """The register reads it again: a cross-certificate and a replaced certificate follow it alike."""
    from models.crl import CRLMetadata
    from services.crl.register import record_pending_crls
    _upload(auth_client, world.r1, _crl(world, 'r1', [world.current]))
    with app.app_context():
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        row.revoked, row.revoked_at, row.revoke_reason = False, None, None
        RevokedSerial.query.filter_by(serial_number=str(world.current.serial_number)).delete()
        CRLMetadata.query.filter_by(ca_id=world.r1, is_external=True).update({'entries_recorded': None})
        db.session.commit()
        record_pending_crls(db.session.get(CA, world.r1))
        db.session.expire_all()
        assert CAPreviousCertificate.query.filter_by(ca_id=world.ca).one().revoke_reason == 'keyCompromise'


def test_a_compromise_makes_final_the_hold_a_crl_put_on_a_cross_certificate(app, auth_client, world):
    """One record by serial: the hold the uploaded CRL recorded becomes the final revocation, and no
    client learning it yet is said."""
    _upload(auth_client, world.r2, _crl(world, 'r2', [world.by_r2], reason=x509.ReasonFlags.certificate_hold))
    r = auth_client.post(f'/api/v2/cas/{world.ca}/key-certificates/revoke',
                         json={'reason': 'keyCompromise', 'certificates': [fingerprint(world.by_r2)]})
    assert r.status_code == 200, r.data
    with app.app_context():
        record = RevokedSerial.query.filter_by(serial_number=str(world.by_r2.serial_number)).one()
        assert record.revoke_reason == 'keyCompromise'
        assert db.session.get(CACrossCertificate, world.ids['r2']).revoked is True
        assert AuditLog.query.filter_by(action='revocation_not_published', resource_type='ca', resource_id=str(world.ca)).count() == 1

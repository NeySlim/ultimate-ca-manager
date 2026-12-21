"""Renewal of a stored certificate strict readers refuse: an empty subjectAltName
is dropped (it names nothing), a non-ASCII IA5 value in the SAN or the subject is
refused with its reason, for the routes as for the scheduler, which notifies it."""
import base64

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtensionOID, NameOID

from models import CA, Certificate, db
from tests.test_approval_on_sign_and_renew import _cert_row, _drop_rows, _json
from utils.strict_readers import certificate_defects

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _raw_san(tag, text):
    value = text.encode()
    return x509.UnrecognizedExtension(
        ExtensionOID.SUBJECT_ALTERNATIVE_NAME, bytes([0x30, len(value) + 2, tag, len(value)]) + value)


def _respoil(app, cert_id, *, san=None, subject=None):
    """Re-sign the stored certificate with the CA key, its SAN or subject replaced."""
    from services.hsm.ca_key_loader import get_ca_signing_key
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        ca = CA.query.filter_by(refid=row.caref).one()
        old = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        builder = (x509.CertificateBuilder().subject_name(subject if subject is not None else old.subject)
                   .issuer_name(old.issuer).public_key(old.public_key())
                   .serial_number(old.serial_number)
                   .not_valid_before(old.not_valid_before_utc).not_valid_after(old.not_valid_after_utc))
        for ext in old.extensions:
            if san is not None and ext.oid == ExtensionOID.SUBJECT_ALTERNATIVE_NAME:
                continue
            builder = builder.add_extension(ext.value, ext.critical)
        if san is not None:
            builder = builder.add_extension(san, False)
        cert = builder.sign(get_ca_signing_key(ca), hashes.SHA256())
        row.crt = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        db.session.commit()
        return cert


def _stored(app, cert_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert_id).crt))


def _renew(auth_client, cert_id):
    return _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {})


class TestDefects:
    def test_each_defect_is_read_on_the_der(self, app, create_ca):
        ca = create_ca(cn='Strict defects CA')
        cid = _cert_row(app, ca['id'], 'defects.strict.test')
        try:
            cert = _respoil(app, cid, san=_raw_san(0x81, 'rené@example.com'), subject=x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, 'defects.strict.test'),
                x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'exämple')]))
            found = certificate_defects(cert.public_bytes(serialization.Encoding.DER))
            assert found.subject == [('domainComponent', 'IA5String')] and found.issuer == []
            assert found.san == [('e-mail address', 'rené@example.com')] and not found.empty_san
        finally:
            _drop_rows(app, cid)


class TestManualRenewal:
    def test_an_empty_san_is_dropped(self, app, auth_client, create_ca):
        ca = create_ca(cn='Strict renew empty SAN CA')
        cid = _cert_row(app, ca['id'], 'empty-san.strict.test')
        try:
            _respoil(app, cid, san=x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x00'))
            r = _renew(auth_client, cid)
            assert r.status_code == 200, r.get_json()
            renewed = _stored(app, cid)
            with pytest.raises(x509.ExtensionNotFound):
                renewed.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            assert not certificate_defects(renewed.public_bytes(serialization.Encoding.DER))
        finally:
            _drop_rows(app, cid)

    def test_an_empty_san_with_an_empty_subject_is_refused(self, app, auth_client, create_ca):
        ca = create_ca(cn='Strict renew empty both CA')
        cid = _cert_row(app, ca['id'], 'empty-both.strict.test')
        try:
            _respoil(app, cid, subject=x509.Name([]),
                     san=x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x00'))
            r = _renew(auth_client, cid)
            assert r.status_code == 400, r.get_json()
            assert 'empty' in r.get_json()['message']
        finally:
            _drop_rows(app, cid)

    @pytest.mark.parametrize('spoil,needle', [
        ({'san': _raw_san(0x81, 'rené@example.com')}, "subjectAltName e-mail address 'rené@example.com'"),
        ({'san': _raw_san(0x86, 'https://bücher.example/é')}, 'subjectAltName URI'),
        ({'subject': x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'mail.strict.test'),
                                x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'rené@example.com')])},
         'subject emailAddress'),
        ({'subject': x509.Name([x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'exämple'),
                                x509.NameAttribute(NameOID.COMMON_NAME, 'dc.strict.test')])},
         'subject domainComponent'),
    ])
    def test_a_non_ascii_value_is_refused_with_its_reason(self, app, auth_client, create_ca, spoil, needle):
        ca = create_ca(cn=f'Strict renew refused CA {len(needle)}')
        cid = _cert_row(app, ca['id'], 'refused.strict.test')
        try:
            before = _respoil(app, cid, **spoil)
            r = _renew(auth_client, cid)
            assert r.status_code == 400, r.get_json()
            message = r.get_json()['message']
            assert needle in message and 'IA5String' in message, message
            assert 'RFC 9763' not in message
            assert _stored(app, cid).serial_number == before.serial_number
        finally:
            _drop_rows(app, cid)

    def test_an_unreadable_member_names_the_defect_not_the_link(self, app, create_ca, monkeypatch):
        """A pair member a stricter library cannot load is refused for what it carries."""
        from services.cert import related_pair, renewal
        ca = create_ca(cn='Strict renew pair CA')
        cid = _cert_row(app, ca['id'], 'pair.strict.test')
        try:
            _respoil(app, cid, san=_raw_san(0x81, 'rené@example.com'))

            def unreadable(row):
                raise ValueError('error parsing asn1 value')
            monkeypatch.setattr(related_pair, 'row_certificate', unreadable)
            monkeypatch.setattr(renewal.x509, 'load_pem_x509_certificate', unreadable)
            with app.app_context():
                with pytest.raises(renewal.RenewalError) as exc:
                    renewal._refuse_unreadable(db.session.get(Certificate, cid), related=True)
            assert exc.value.status == 400
            assert 'IA5String' in exc.value.message and 'RFC 9763' not in exc.value.message
        finally:
            _drop_rows(app, cid)


def test_the_scheduler_notifies_the_refusal(app, create_ca, monkeypatch):
    from services.auto_renewal_service import AutoRenewalService as svc
    ca = create_ca(cn='Strict auto renew CA')
    cid = _cert_row(app, ca['id'], 'auto.strict.test')
    notified = []
    monkeypatch.setattr(svc, '_send_failure_notification', staticmethod(notified.append))
    monkeypatch.setattr(svc, '_publish_crls', staticmethod(lambda carefs: None))
    try:
        _respoil(app, cid, san=_raw_san(0x81, 'rené@example.com'))
        with app.app_context():
            previous = dict(svc.get_renewal_config())
            monkeypatch.setattr(svc, 'get_certificates_for_renewal', staticmethod(
                lambda: [db.session.get(Certificate, cid)]))
            svc.set_renewal_config({**previous, 'enabled': True, 'notify_on_failure': True})
            try:
                stats = svc.run_auto_renewal()
            finally:
                svc.set_renewal_config(previous)
        assert stats['failed'] == 1, stats
        [error] = stats['errors']
        assert 'IA5String' in error['error'] and error['cert_id'] == cid
        assert notified and notified[0]['errors'] == stats['errors']
    finally:
        _drop_rows(app, cid)

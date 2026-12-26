"""A new certificate goes by its common name from its issuance, not after the hourly repair task."""
import base64
import uuid

from cryptography import x509

from models import Certificate, db


def _names(auth_client, cert_id):
    row = db.session.get(Certificate, cert_id)
    listed = auth_client.get(f'/api/v2/certificates?search={row.serial_number}').get_json()['data']
    return row.subject_cn, [c.get('cn') or c.get('common_name') or c.get('subject_cn') for c in listed if c['id'] == cert_id]


def test_an_issued_certificate_holds_its_common_name(app, auth_client, create_ca, create_cert):
    ca = create_ca(cn='Named at once CA')
    cn = f'named-{uuid.uuid4().hex[:8]}.example.com'
    cert = create_cert(cn=cn, ca_id=ca['id'], description='The payroll front end')
    with app.app_context():
        name, listed = _names(auth_client, cert['id'])
        assert name == cn
        assert listed == [cn]


def test_a_name_given_is_kept_and_a_certificate_without_one_gets_none(app, create_ca, create_cert):
    ca = create_ca(cn='Named at once CA 2')
    cert = create_cert(cn='kept.example.com', ca_id=ca['id'])
    with app.app_context():
        crt = db.session.get(Certificate, cert['id']).crt
        assert x509.load_pem_x509_certificate(base64.b64decode(crt)).subject.rfc4514_string().find('kept.example.com') >= 0
        assert Certificate(refid='a', descr='d', subject_cn='given', crt=crt).subject_cn == 'given'
        assert Certificate(refid='b', descr='d', crt=crt).subject_cn == 'kept.example.com'
        assert Certificate(refid='c', descr='d', crt=None).subject_cn is None

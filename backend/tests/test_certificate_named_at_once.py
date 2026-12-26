"""A new certificate goes by its common name from its issuance, not after the hourly repair task."""
import base64
import uuid

import pytest
from cryptography import x509

from models import Certificate, db

# The CAs create_ca makes, and any row a test leaves, are deleted after the module
pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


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


def _pem(subject, garble=None):
    """A self-signed certificate of *subject*, *garble* bytes of its DER replaced in place, base64 as `crt` holds it."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding
    from utils.datetime_utils import utc_now
    from datetime import timedelta
    key, now = ec.generate_private_key(ec.SECP256R1()), utc_now()
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    der = cert.public_bytes(Encoding.DER)
    if garble:
        der = der.replace(*garble)
    pem = '-----BEGIN CERTIFICATE-----\n' + base64.encodebytes(der).decode() + '-----END CERTIFICATE-----\n'
    return base64.b64encode(pem.encode()).decode()


def _path(*cns):
    from cryptography.x509.oid import NameOID
    return x509.Name([x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'example')]
                     + [x509.NameAttribute(NameOID.COMMON_NAME, cn) for cn in cns])


def test_a_directory_subject_goes_by_its_leaf_as_the_lists_name_it(app):
    with app.app_context():
        row = Certificate(refid='e', descr='d', crt=_pem(_path('Users', 'Alice')), subject=_path('Users', 'Alice').rfc4514_string())
        assert row.subject_cn == row.common_name == 'Alice'


def test_an_unreadable_subject_does_not_stop_the_certificate(app):
    crt = _pem(_path('Alice'), garble=(b'Alice', b'\xff\xfe\xff\xfe\xff'))
    with pytest.raises(ValueError):  # the premise
        x509.load_pem_x509_certificate(base64.b64decode(crt)).subject.rfc4514_string()
    with app.app_context():
        row = Certificate(refid='f', descr='d', crt=crt)
        assert row.subject_cn is None and row.crt == crt
        # What is read after the name still is
        assert row.key_algo


def _imported(app, auth_client, monkeypatch, create_ca, create_user, route, name):
    """The row *route* makes of a directory certificate of CN=Users, CN=*name*."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from datetime import timedelta
    from models import CA
    from utils.datetime_utils import utc_now
    from utils.key_codec import load_pem_bytes
    ca_id = create_ca(cn=f'Directory CA {name}')['id']
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        issuer = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        ca_key = serialization.load_pem_private_key(load_pem_bytes(ca.prv), None)
    now = utc_now()
    pem = (x509.CertificateBuilder().subject_name(_path('Users', name)).issuer_name(issuer.subject)
           .public_key(ec.generate_private_key(ec.SECP256R1()).public_key()).serial_number(x509.random_serial_number())
           .not_valid_before(now).not_valid_after(now + timedelta(days=1)).sign(ca_key, hashes.SHA256())
           ).public_bytes(serialization.Encoding.PEM).decode()
    if route == 'OPNsense':
        from tests.test_opnsense_import import _import_rows
        _import_rows(auth_client, monkeypatch, [], [{'uuid': name, 'refid': name, 'descr': 'Row', 'crt_payload': pem}])
    else:
        body = {'password': 'changeme123', 'pem': pem, 'mode': 'import'}
        url = '/api/v2/mtls/enroll-import'
        if route == 'for a user':
            url = f"/api/v2/users/{create_user(username=name.lower())['id']}/mtls/certificates"
        r = auth_client.post(url, json=body)
        assert r.status_code == 201, r.data
    serial = str(x509.load_pem_x509_certificate(pem.encode()).serial_number)
    return Certificate.query.filter(Certificate.serial_number == serial)


@pytest.mark.parametrize('route', ['OPNsense', 'own account', 'for a user'])
def test_an_imported_directory_certificate_goes_by_its_leaf(app, auth_client, monkeypatch, create_ca, create_user, route):
    name = f'Alice{uuid.uuid4().hex[:6]}'
    with app.app_context():
        assert _imported(app, auth_client, monkeypatch, create_ca, create_user, route, name).one().subject_cn == name


def test_the_repair_task_names_a_row_by_its_leaf_escapes_honoured(app):
    from services.ski_aki_backfill import backfill_ski_aki
    with app.app_context():
        crt = _pem(_path('Users', 'Doe, Alice'))
        rows = [Certificate(refid=f'fix-{uuid.uuid4().hex[:8]}', descr='d', crt=crt, subject=subject)
                for subject in (_path('Users', 'Doe, Alice').rfc4514_string(), None)]
        db.session.add_all(rows)
        db.session.flush()
        ids = [r.id for r in rows]
        Certificate.query.filter(Certificate.id.in_(ids)).update({'subject_cn': None}, synchronize_session=False)
        db.session.commit()
        try:
            backfill_ski_aki()
            db.session.expire_all()
            assert [db.session.get(Certificate, i).subject_cn for i in ids] == ['Doe, Alice'] * 2
        finally:
            Certificate.query.filter(Certificate.id.in_(ids)).delete(synchronize_session=False)
            db.session.commit()


def test_an_import_is_described_by_its_leaf(app, auth_client):
    import io
    pem = base64.b64decode(_pem(_path('Users', 'Bob Leaf')))
    r = auth_client.post('/api/v2/certificates/import', data={'file': (io.BytesIO(pem), 'bob.pem')}, content_type='multipart/form-data')
    assert r.status_code == 201, r.data
    body = r.get_json()
    assert 'Bob Leaf' in body['message']
    with app.app_context():
        row = db.session.get(Certificate, body['data']['id'])
        assert row.descr == row.subject_cn == 'Bob Leaf'

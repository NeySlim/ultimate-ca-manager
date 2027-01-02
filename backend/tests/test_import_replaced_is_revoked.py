"""A previous version announced revoked with the certificate that replaced it by import is in the CRL of its
CA and answers "revoked" over OCSP; one no CA of UCM vouches for is not announced so."""
import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, CRLMetadata, db
from services.cert import versions
from utils.datetime_utils import utc_now


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


class _Outside:
    """A CA UCM does not hold yet, and the certificates it signs for one name."""

    def __init__(self, name=None):
        self.now = utc_now().replace(microsecond=0)  # one clock: two certificates may end at the same second
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.name = name or x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'Outside {uuid.uuid4().hex[:8]}')])
        self.leaf = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'{uuid.uuid4().hex[:8]}.example.test')])
        self.cert = self._sign(self.name, self.key, 0, 3650, ca=True)

    def _sign(self, subject, key, start, days, ca=False):
        begin = self.now - timedelta(days=30) + timedelta(days=start)
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(self.name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(begin)
                .not_valid_after(begin + timedelta(days=days))
                .add_extension(x509.BasicConstraints(ca, None), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()), critical=False)
                .sign(self.key, hashes.SHA256()))

    def issue(self, start=0, days=365):
        return self._sign(self.leaf, ec.generate_private_key(ec.SECP256R1()), start, days)


@pytest.fixture
def outside(app):
    made = [_Outside()]
    yield made
    with app.app_context():
        for ca in made:
            issuer = ca.name.rfc4514_string()
            for row in Certificate.query.filter_by(issuer=issuer).order_by(Certificate.version_of_id.is_(None)):
                db.session.delete(row)
            db.session.commit()
            from services.ca.ca_crud import CAcrudMixin
            for row in CA.query.filter_by(subject=issuer).all():
                CAcrudMixin.delete_ca(row.id, username='test')
            db.session.commit()


def _import(client, pem, path='/api/v2/certificates/import', **fields):
    r = client.post(path, content_type='multipart/form-data', data={'pem_content': pem, **fields})
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']


def _hold(app, client, ca, key=True):
    """The CA enters UCM, its CRL and its OCSP responder on."""
    made = _import(client, _pem(ca.cert) + (_key_pem(ca.key) if key else ''), '/api/v2/cas/import')
    _publishing(app, ca)
    return made['id']


def _publishing(app, ca):
    with app.app_context():
        row = CA.query.filter_by(subject=ca.name.rfc4514_string()).order_by(CA.id.desc()).first()
        row.cdp_enabled = row.ocsp_enabled = True
        db.session.commit()
        return row.id


def _revoke(client, cid):
    r = client.post(f'/api/v2/certificates/{cid}/revoke', json={'reason': 'superseded'})
    assert r.status_code == 200, r.data
    body = r.get_json()
    return body['data'], body['message']


def _told(app, ca_id, cert):
    """(in the CRL served, what OCSP answers) for *cert*."""
    from services.ocsp_service import OCSPService
    with app.app_context():
        crl = CRLMetadata.query.filter_by(ca_id=ca_id, is_delta=False).order_by(CRLMetadata.crl_number.desc()).first()
        listed = crl is not None and x509.load_der_x509_crl(
            crl.crl_der).get_revoked_certificate_by_serial_number(cert.serial_number) is not None
        return listed, OCSPService().generate_response(db.session.get(CA, ca_id), cert.serial_number)[1]


def _named(data, field):
    return [row['serial_number'] for row in data[field]]


def test_a_certificate_imported_before_its_ca_falls_with_its_replacement(app, auth_client, outside):
    ca = outside[0]
    a, b = ca.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(a))['id']
    ca_id = _hold(app, auth_client, ca)
    assert _import(auth_client, _pem(b))['id'] == cid
    data, _message = _revoke(auth_client, cid)
    assert _named(data, 'previous_revoked') == [str(a.serial_number)]
    assert _told(app, ca_id, a) == _told(app, ca_id, b) == (True, 'revoked')


def test_and_when_the_ca_comes_with_the_replacement(app, auth_client, outside):
    ca = outside[0]
    a, b = ca.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(a))['id']
    _import(auth_client, _pem(b) + _pem(ca.cert), import_chain='true')
    ca_id = _publishing(app, ca)
    with app.app_context():
        assert versions.versions_of(cid)[0].caref == db.session.get(CA, ca_id).refid
    data, message = _revoke(auth_client, cid)
    # UCM holds no key of that CA: nothing says either is revoked
    assert _told(app, ca_id, a) == _told(app, ca_id, b) and _told(app, ca_id, a)[0] is False
    assert _named(data, 'previous_revoked') == []
    assert _named(data, 'previous_unpublished') == [str(a.serial_number)] and str(a.serial_number) in message


def test_a_homonym_of_its_ca_vouches_for_nothing(app, auth_client, outside):
    """Same name, another key: the earlier certificate is of a CA UCM does not hold."""
    ca = outside[0]
    other = _Outside(ca.name)
    other.leaf = ca.leaf
    a, b = other.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(a))['id']
    ca_id = _hold(app, auth_client, ca)
    _import(auth_client, _pem(b))
    data, _message = _revoke(auth_client, cid)
    assert _named(data, 'previous_revoked') == [] and _named(data, 'previous_unpublished') == [str(a.serial_number)]
    assert _told(app, ca_id, a)[0] is False and _told(app, ca_id, b) == (True, 'revoked')


def test_a_certificate_its_ca_had_revoked_is_so_among_the_previous_ones(app, auth_client, outside):
    from models import RevokedSerial
    ca = outside[0]
    a, b = ca.issue(), ca.issue(start=1)
    cid = _import(auth_client, _pem(a))['id']
    ca_id = _hold(app, auth_client, ca)
    with app.app_context():
        db.session.add(RevokedSerial(caref=db.session.get(CA, ca_id).refid, serial_number=str(a.serial_number),
                                     revoked_at=utc_now(), revoke_reason='keyCompromise',
                                     valid_to=utc_now() + timedelta(days=300)))
        db.session.commit()
    _import(auth_client, _pem(b))
    with app.app_context():
        [version] = versions.versions_of(cid)
        assert (version.revoked, version.revoke_reason) == (True, 'keyCompromise')

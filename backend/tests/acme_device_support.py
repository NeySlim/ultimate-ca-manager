"""An Apple attestation authority of the tests, and an ACME client that enrolls a device with it.

The chain has the shape Apple documents: root, intermediate, then a leaf holding raw octets under
Apple's OIDs, with neither SAN nor EKU. Its root is injected by monkeypatch, never by a setting."""
import base64
import contextlib
import datetime
import hashlib
import json
import uuid

import cbor2
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.acme_device import AcmeDevice
from models.acme_models import AcmeAccount, AcmeOrder
from tests.test_acme_security_paths import _build_jws, _gen_key_and_jwk, _nonce, _post_jws

BASE = 'http://localhost'
SERIAL, UDID, SEPOS, FRESHNESS = (x509.ObjectIdentifier(f'1.2.840.113635.100.8.{arc}')
                                  for arc in ('9.1', '9.2', '10.2', '11.1'))
ERROR = 'urn:ietf:params:acme:error:'
DAY = datetime.timedelta(days=1)


def b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def certificate(subject, key, issuer, issuer_key, *, ca=None, path_length=None, extensions=(), start=-DAY, end=DAY,
                key_cert_sign=None):
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(_name(subject)).issuer_name(_name(issuer))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now + start).not_valid_after(now + end))
    if ca is not None:
        builder = builder.add_extension(x509.BasicConstraints(ca=ca, path_length=path_length), critical=True)
    if key_cert_sign is not None:
        builder = builder.add_extension(x509.KeyUsage(
            digital_signature=True, key_cert_sign=key_cert_sign, crl_sign=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False, encipher_only=False,
            decipher_only=False), critical=True)
    for extension, critical in extensions:
        builder = builder.add_extension(extension, critical=critical)
    return builder.sign(issuer_key, hashes.SHA384())


class Authority:
    """Root and intermediate; ``leaf`` attests a key, ``statement`` is what a device sends."""

    def __init__(self, **intermediate):
        self.root_key, self.sub_key = ec.generate_private_key(ec.SECP384R1()), ec.generate_private_key(ec.SECP384R1())
        self.root = certificate('Test Attestation Root', self.root_key, 'Test Attestation Root', self.root_key,
                                ca=True, key_cert_sign=True)
        self.sub = certificate('Test Attestation Sub CA', self.sub_key, 'Test Attestation Root', self.root_key,
                               **{'ca': True, 'path_length': 0, 'key_cert_sign': True, **intermediate})

    def leaf(self, key, token, *, serial='C02DEVICE01', udid='00008110-000A1B2C3D4E801E', freshness=None,
             extra=(), **fields):
        values = [(SERIAL, serial), (UDID, udid), (SEPOS, '18.2')]
        extensions = [(x509.UnrecognizedExtension(oid, v if isinstance(v, bytes) else v.encode()), False)
                      for oid, v in values if v is not None]
        if freshness is None:
            freshness = hashlib.sha256(token.encode()).digest()
        if freshness is not False:
            extensions.append((x509.UnrecognizedExtension(FRESHNESS, freshness), False))
        return certificate('attested key', key, 'Test Attestation Sub CA', self.sub_key,
                           extensions=[*extensions, *extra], **fields)

    def x5c(self, leaf):
        return [c.public_bytes(serialization.Encoding.DER) for c in (leaf, self.sub)]

    def statement(self, key, token, **fields):
        return att_obj(self.x5c(self.leaf(key, token, **fields)))


def att_obj(x5c, fmt='apple', **more):
    return b64u(cbor2.dumps({'fmt': fmt, 'attStmt': {'x5c': x5c}, **more}))


@contextlib.contextmanager
def trusted(authority):
    """The product trusts *authority* instead of Apple's root."""
    import pytest
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr('services.acme.devices.attestation.trust_anchor', lambda: authority.root)
        yield authority


def device_csr(key, *, subject=None, sans=(), extensions=()):
    builder = x509.CertificateSigningRequestBuilder().subject_name(subject or x509.Name([]))
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName(list(sans)), critical=False)
    for extension in extensions:
        builder = builder.add_extension(extension, critical=False)
    return builder.sign(key, hashes.SHA256())


class Client:
    """The ACME client of a device: an account on the device directory, then orders."""

    def __init__(self, http, path='/acme/device/new-account'):
        self.http, (self.key, self.jwk) = http, _gen_key_and_jwk()
        self.registration = self.register(path)
        self.kid = self.registration.headers.get('Location')

    def register(self, path, payload=None):
        return _post_jws(self.http, path, _build_jws(f'{BASE}{path}', payload or {'termsOfServiceAgreed': True},
                                                     self.key, jwk=self.jwk, nonce=_nonce(self.http)))

    @property
    def account_id(self):
        return self.kid.rsplit('/', 1)[-1]

    def post(self, url, payload):
        path = url[len(BASE):] if url.startswith(BASE) else url
        return _post_jws(self.http, path, _build_jws(f'{BASE}{path}', payload, self.key, kid=self.kid,
                                                     nonce=_nonce(self.http)))

    def order(self, value='C02DEVICE01', **more):
        return self.post('/acme/new-order',
                         {'identifiers': [{'type': 'permanent-identifier', 'value': value}], **more})

    def challenge(self, order):
        """The one challenge of a created order's one authorization."""
        authz = self.post(order.get_json()['authorizations'][0], None).get_json()
        challenge, = authz['challenges']
        return challenge

    def finalize(self, order, csr):
        return self.post(order.get_json()['finalize'], {'csr': b64u(csr.public_bytes(serialization.Encoding.DER))})

    def attested_order(self, authority, key, value='C02DEVICE01', **fields):
        """An order whose device is attested with *key*: it is ready when that is accepted."""
        order = self.order(value)
        assert order.status_code == 201, order.get_json()
        challenge = self.challenge(order)
        answer = self.post(challenge['url'], {'attObj': authority.statement(key, challenge['token'], **fields)})
        return order, answer


def issued(app, order_response):
    """The certificate an order's finalize made, and its row's facts."""
    order_id = order_response.headers['Location'].rsplit('/', 1)[-1]
    with app.app_context():
        order = AcmeOrder.query.filter_by(order_id=order_id).one()
        row = db.session.get(Certificate, order.certificate_id)
        assert row is not None, (order.status, order.error)
        return x509.load_pem_x509_certificate(base64.b64decode(row.crt)), {
            'id': row.id, 'holder': row.subject_holder, 'caref': row.caref, 'source': row.source,
            'type': row.cert_type, 'cn': row.subject_cn, 'profile': order.profile}


def add_device(app, identifier=None, name='alice iphone', **fields):
    identifier = identifier or f'C02{uuid.uuid4().hex[:9].upper()}'
    with app.app_context():
        for column in ('san_dns', 'san_email'):
            if column in fields:
                fields[column] = json.dumps(fields[column])
        device = AcmeDevice(identifier=identifier, name=name, **{'enabled': True, **fields})
        db.session.add(device)
        db.session.commit()
        return identifier, device.id


def configure(app, ca_id, **fields):
    """Store the device settings, on unless told otherwise."""
    from services.acme.devices import config
    with app.app_context():
        ca = db.session.get(CA, ca_id) if ca_id else None
        config.store(config.DeviceConfig(**{'enabled': True, 'ca_refid': ca.refid if ca else None, **fields}))
        db.session.commit()


@contextlib.contextmanager
def running_node(app, version):
    """Another node of the cluster, beating on *version*."""
    from models import ClusterNode
    from utils.datetime_utils import utc_now
    node_id = f'device-{uuid.uuid4().hex[:8]}'
    with app.app_context():
        db.session.add(ClusterNode(node_id=node_id, started_at=utc_now(), heartbeat_at=utc_now(), is_leader=False,
                                   version=version, instance_token='t'))
        db.session.commit()
    try:
        yield node_id
    finally:
        with app.app_context():
            ClusterNode.query.filter_by(node_id=node_id).delete()
            db.session.commit()


def clear(app):
    """Remove the devices, the settings and the device accounts a test made."""
    from models import SystemConfig
    with app.app_context():
        db.session.rollback()
        AcmeDevice.query.delete()
        SystemConfig.query.filter(SystemConfig.key.like('acme.device.%')).delete(synchronize_session=False)
        for account in AcmeAccount.query.filter_by(device_attestation=True):
            db.session.delete(account)
        db.session.commit()

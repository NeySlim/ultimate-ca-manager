"""EST over a client certificate gives no new name and no new usage (RFC 7030 §3.7 leaves the policy to the server).

The setting ``est_certificate_names`` is ``own`` unless an administrator chose ``any``.
"""
import base64
import ipaddress
import json
from datetime import timedelta

import pytest
from asn1crypto.core import UTF8String
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, Certificate, User, db
from models.audit_log import AuditLog
from models.auth_certificate import AuthCertificate
from models.system_config import SystemConfig
from tests.protocol_approval_support import approval_policy, approve, requests_of
from tests.test_est_rfc7030 import _basic_auth, _multipart_parts, _post_csr, _set_config, est_config  # noqa: F401
from utils.datetime_utils import utc_now
from utils.upn_san import build_upn_other_name

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')

SETTING = 'est_certificate_names'
CN = 'router-51.device.test'
SERVER, CLIENT = ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH
MAIL, CODE = ExtendedKeyUsageOID.EMAIL_PROTECTION, ExtendedKeyUsageOID.CODE_SIGNING
CUSTOM = x509.ObjectIdentifier('1.3.6.1.4.1.99999.7')
DIRECTORY = x509.DirectoryName(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Unit 7')]))


@pytest.fixture(autouse=True)
def clean(app, est_config):  # noqa: F811
    """The default setting before each test, no enrolment left after it."""
    with app.app_context():
        SystemConfig.query.filter_by(key=SETTING).delete()
        db.session.commit()
        last = db.session.query(db.func.max(AuthCertificate.id)).scalar() or 0
    yield
    with app.app_context():
        db.session.rollback()
        AuthCertificate.query.filter(AuthCertificate.id > last).delete()
        SystemConfig.query.filter_by(key=SETTING).delete()
        db.session.commit()


def _name(cn, *more):
    cns = [cn] if isinstance(cn, str) else cn
    return x509.Name([*(x509.NameAttribute(oid, v) for oid, v in more),
                      *(x509.NameAttribute(NameOID.COMMON_NAME, v) for v in cns)])


def _csr(cn=CN, sans=(), ekus=None, more=(), extensions=()):
    builder = x509.CertificateSigningRequestBuilder().subject_name(_name(cn, *more))
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName(list(sans)), critical=False)
    if ekus is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage(ekus), critical=False)
    for value, critical in extensions:
        builder = builder.add_extension(value, critical)
    return builder.sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())


def _device(app, ca_id, cn=CN, sans=(x509.DNSName(CN),), ekus=(CLIENT,), more=()):
    """A certificate of the CA as another protocol issued it, with exactly these names and usages."""
    from services.ca_service import CAService
    with app.app_context():
        pem, _ = CAService.sign_csr_from_crypto(
            ca=db.session.get(CA, ca_id), csr=_csr(cn, more=more), validity_days=30, source='scep',
            cert_type='custom', override_san=list(sans), template_ekus=[e.dotted_string for e in ekus])
    return x509.load_pem_x509_certificate(pem.encode())


def _bare(app, ca_id, cn, ekus=None, sans=(), ca_key=None):
    """A certificate signed with the key of the CA outside UCM, stored as a row."""
    from utils.key_codec import load_pem_bytes
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        issuer = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        key = serialization.load_pem_private_key(load_pem_bytes(ca.prv, context='t'), password=None)
        now = utc_now()
        builder = (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(issuer.subject)
                   .public_key(ec.generate_private_key(ec.SECP256R1()).public_key())
                   .serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30)))
        if sans:
            builder = builder.add_extension(x509.SubjectAlternativeName(list(sans)), critical=False)
        if ekus:
            builder = builder.add_extension(x509.ExtendedKeyUsage(ekus), critical=False)
        leaf = builder.sign(key, hashes.SHA256())
        db.session.add(Certificate(
            refid=f'bare-{leaf.serial_number % 10**8}', descr=str(cn), caref=ca.refid, cert_type='custom', source='import',
            crt=base64.b64encode(leaf.public_bytes(serialization.Encoding.PEM)).decode(),
            subject=leaf.subject.rfc4514_string(), issuer=leaf.issuer.rfc4514_string(),
            serial_number=str(leaf.serial_number), valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=30)))
        db.session.commit()
    return leaf


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _ask(client, operation, csr, cert=None, password=False):
    return _post_csr(client, operation, csr, headers=_basic_auth() if password else None,
                     client_cert_pem=_pem(cert) if cert is not None else None)


def _issued(response, operation='simpleenroll'):
    assert response.status_code == 200, response.data
    body = response.data
    if operation == 'serverkeygen':
        body = _multipart_parts(response)[0].get_payload()
    return pkcs7.load_der_pkcs7_certificates(base64.b64decode(body))[0]


def _ekus(cert):
    try:
        return set(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        return None


def _sans(cert):
    try:
        return list(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    except x509.ExtensionNotFound:
        return []


def _setting(app, value):
    with app.app_context():
        _set_config(SETTING, value)


def _est_rows(app):
    with app.app_context():
        return Certificate.query.filter_by(source='est').count()


def _last_denied(app):
    with app.app_context():
        row = AuditLog.query.filter(AuditLog.action.like('est%denied')).order_by(AuditLog.id.desc()).first()
        return row and (row.action, row.username, row.details, row.success)


ENROL = ['simpleenroll', 'serverkeygen']


# --- names -------------------------------------------------------------------------------------

@pytest.mark.parametrize('operation', ENROL)
def test_a_device_certificate_does_not_get_the_name_of_a_server(app, client, est_config, operation):  # noqa: F811
    device = _device(app, est_config['id'])
    before = _est_rows(app)
    r = _ask(client, operation, _csr('radius.corp.test'), device)
    assert r.status_code == 403, r.data
    assert r.mimetype == 'text/plain'
    assert b'radius.corp.test' in r.data
    assert _est_rows(app) == before


HELD = [x509.DNSName(CN), x509.DNSName('*.wild.test'), x509.IPAddress(ipaddress.ip_address('192.0.2.7')),
        x509.IPAddress(ipaddress.ip_address('2001:db8::7')), x509.RFC822Name('Ops@Corp.test'),
        x509.UniformResourceIdentifier('urn:device:51'), build_upn_other_name('ops@corp.test'),
        x509.RegisteredID(x509.ObjectIdentifier('1.3.6.1.4.1.99999.1')), DIRECTORY,
        x509.OtherName(CUSTOM, UTF8String('seven').dump())]


@pytest.mark.parametrize('name', HELD, ids=lambda n: f'{type(n).__name__}-{n.value!s:.20}')
def test_a_name_of_any_type_the_certificate_holds_is_issued(app, client, est_config, name):  # noqa: F811
    device = _device(app, est_config['id'], sans=HELD)
    cert = _issued(_ask(client, 'simpleenroll', _csr(sans=[name]), device))
    assert _sans(cert) == [name]


@pytest.mark.parametrize('operation', ENROL)
@pytest.mark.parametrize('name', [
    x509.DNSName('radius.corp.test'), x509.DNSName('sub.wild.test'), x509.DNSName('*.device.test'),
    x509.IPAddress(ipaddress.ip_address('192.0.2.8')), x509.RFC822Name('ceo@corp.test'),
    x509.RFC822Name('ops@corp.test'),  # the local part keeps its case (RFC 5280 §7.5)
    x509.UniformResourceIdentifier('urn:device:52'), build_upn_other_name('administrator@corp.test'),
    x509.RegisteredID(x509.ObjectIdentifier('1.3.6.1.4.1.99999.2')),
    x509.DirectoryName(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Unit 8')])),
    x509.OtherName(CUSTOM, UTF8String('eight').dump()),
    x509.OtherName(x509.ObjectIdentifier('1.3.6.1.4.1.311.20.2.3'), UTF8String('seven').dump()),
], ids=lambda n: f'{type(n).__name__}-{n.value!s:.24}' if isinstance(n, x509.GeneralName) else n)
def test_a_name_of_any_type_the_certificate_lacks_is_refused(app, client, est_config, name, operation):  # noqa: F811
    device = _device(app, est_config['id'], sans=HELD)
    r = _ask(client, operation, _csr(sans=[x509.DNSName(CN), name]), device)
    assert r.status_code == 403, r.data
    assert b'does not carry' in r.data


def test_names_compare_as_the_rfc_says(app, client, est_config):  # noqa: F811
    device = _device(app, est_config['id'], sans=HELD)
    asked = [x509.DNSName('ROUTER-51.Device.TEST'), x509.RFC822Name('Ops@CORP.TEST')]
    assert _sans(_issued(_ask(client, 'simpleenroll', _csr('Router-51.DEVICE.test', sans=asked), device))) == asked


def test_a_uri_compares_its_scheme_and_host_without_case_only(app, client, est_config):  # noqa: F811
    """RFC 5280 §7.4: scheme and host without case, the rest as it is."""
    uri = x509.UniformResourceIdentifier
    device = _device(app, est_config['id'], sans=[uri('https://plant.test/Unit/51')])
    asked = [uri('HTTPS://Plant.TEST/Unit/51')]
    assert _sans(_issued(_ask(client, 'simpleenroll', _csr(sans=asked), device))) == asked
    r = _ask(client, 'simpleenroll', _csr(sans=[uri('https://plant.test/unit/51')]), device)
    assert r.status_code == 403, r.data


def test_the_common_name_may_be_a_name_of_the_san(app, client, est_config):  # noqa: F811
    device = _device(app, est_config['id'], cn='Unit 51', sans=[x509.DNSName('alias.device.test')])
    cert = _issued(_ask(client, 'simpleenroll', _csr('alias.device.test'), device))
    assert _sans(cert) == [x509.DNSName('alias.device.test')]


def test_a_common_name_beside_dns_names_is_no_dns_name(app, client, est_config):  # noqa: F811
    """A client reads the CN as a host only when the certificate has no dNSName (RFC 2818 §3.1)."""
    device = _device(app, est_config['id'], cn='radius.corp.test', sans=[x509.DNSName(CN)])
    r = _ask(client, 'simpleenroll', _csr('radius.corp.test', sans=[x509.DNSName('radius.corp.test')]), device)
    assert r.status_code == 403, r.data
    # The CN alone is carried; it is not turned into a DNS name
    assert _sans(_issued(_ask(client, 'simpleenroll', _csr('radius.corp.test'), device))) == []


def test_a_host_common_name_without_san_stands_for_its_dns_name(app, client, est_config):  # noqa: F811
    device = _device(app, est_config['id'], sans=[])
    assert _sans(_issued(_ask(client, 'simpleenroll', _csr(sans=[x509.DNSName(CN)]), device))) == [x509.DNSName(CN)]


def test_a_person_common_name_becomes_no_host_name(app, client, est_config):  # noqa: F811
    person = _device(app, est_config['id'], cn='radius', sans=[])
    assert _sans(_issued(_ask(client, 'simpleenroll', _csr('radius'), person))) == []


def test_a_container_of_the_subject_is_not_its_holder(app, client, est_config):  # noqa: F811
    device = _device(app, est_config['id'], cn=['Administrators', 'router'], sans=[])
    assert _ask(client, 'simpleenroll', _csr('Administrators'), device).status_code == 403
    assert _ask(client, 'simpleenroll', _csr(['router', 'Administrators']), device).status_code == 403
    assert _ask(client, 'simpleenroll', _csr('router'), device).status_code == 200


@pytest.mark.parametrize('attribute', [(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Domain Admins'),
                                       (NameOID.EMAIL_ADDRESS, 'ceo@corp.test')])
def test_a_subject_attribute_the_certificate_lacks_is_refused(app, client, est_config, attribute):  # noqa: F811
    device = _device(app, est_config['id'], more=[(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Routers')])
    r = _ask(client, 'simpleenroll', _csr(more=[attribute]), device)
    assert r.status_code == 403 and attribute[1].encode() in r.data, r.data
    kept = _issued(_ask(client, 'simpleenroll', _csr(more=[(NameOID.ORGANIZATIONAL_UNIT_NAME, 'routers')]), device))
    assert kept.subject.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)[0].value == 'routers'


def test_reenrolment_tells_other_names_of_the_same_value_apart(app, client, est_config):  # noqa: F811
    value = UTF8String('administrator@corp.test').dump()
    device = _device(app, est_config['id'], sans=[x509.OtherName(CUSTOM, value)])
    upn = x509.OtherName(x509.ObjectIdentifier('1.3.6.1.4.1.311.20.2.3'), value)
    for policy in ('own', 'any'):
        _setting(app, policy)
        assert _ask(client, 'simplereenroll', _csr(sans=[upn]), device).status_code == 403


def test_a_refused_name_cannot_break_the_lines_of_the_answer(app, client, est_config):  # noqa: F811
    r = _ask(client, 'simpleenroll', _csr('evil\r\nINFO: issued'), _device(app, est_config['id']))
    assert r.status_code == 403 and b'\n' not in r.data and b'\r' not in r.data
    assert '\n' not in _last_denied(app)[2]


# --- usages ------------------------------------------------------------------------------------

@pytest.mark.parametrize('operation', [*ENROL, 'simplereenroll'])
@pytest.mark.parametrize('asked', [None, [CLIENT], [CLIENT, SERVER], [CLIENT, CODE]])
def test_a_client_certificate_gets_a_client_certificate(app, client, est_config, operation, asked):  # noqa: F811
    device = _device(app, est_config['id'])
    cert = _issued(_ask(client, operation, _csr(sans=[x509.DNSName(CN)], ekus=asked), device), operation)
    assert _ekus(cert) == {CLIENT}


@pytest.mark.parametrize('operation', [*ENROL, 'simplereenroll'])
def test_only_usages_the_certificate_lacks_are_refused(app, client, est_config, operation):  # noqa: F811
    r = _ask(client, operation, _csr(sans=[x509.DNSName(CN)], ekus=[SERVER]), _device(app, est_config['id']))
    assert r.status_code == 403 and b'serverAuth' in r.data, r.data


def test_the_usages_held_are_kept(app, client, est_config):  # noqa: F811
    both = _device(app, est_config['id'], ekus=(SERVER, CLIENT))
    assert _ekus(_issued(_ask(client, 'simpleenroll', _csr(), both))) == {SERVER, CLIENT}
    mail = _device(app, est_config['id'], cn='mail.device.test', sans=[], ekus=(MAIL,))
    assert _ekus(_issued(_ask(client, 'simpleenroll', _csr('mail.device.test'), mail))) == {MAIL}
    # Renewed at par, a usage off the device profile included
    custom = _device(app, est_config['id'], cn='ike.device.test', sans=[], ekus=(CLIENT, CUSTOM))
    assert _ekus(_issued(_ask(client, 'simplereenroll', _csr('ike.device.test'), custom))) == {CLIENT, CUSTOM}


def test_a_certificate_without_usages_is_unrestricted(app, client, est_config):  # noqa: F811
    """RFC 5280 §4.2.1.12: no extended key usage restricts nothing."""
    bare = _bare(app, est_config['id'], CN)
    assert _ekus(_issued(_ask(client, 'simpleenroll', _csr(), bare))) == {SERVER, CLIENT}


def test_a_certificate_with_any_usage_is_unrestricted(app, client, est_config):  # noqa: F811
    held = _bare(app, est_config['id'], CN, ekus=[ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE])
    assert _ekus(_issued(_ask(client, 'simpleenroll', _csr(ekus=[SERVER]), held))) == {SERVER}


def test_a_certificate_with_nothing_but_reserved_usages_gets_nothing(app, client, est_config):  # noqa: F811
    responder = _bare(app, est_config['id'], CN, ekus=[ExtendedKeyUsageOID.OCSP_SIGNING])
    assert _ask(client, 'simpleenroll', _csr(), responder).status_code == 403


def test_a_request_for_a_ca_gives_a_leaf(app, client, est_config):  # noqa: F811
    usage = x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                          key_encipherment=False, data_encipherment=False, key_agreement=False,
                          encipher_only=False, decipher_only=False)
    csr = _csr(extensions=[(x509.BasicConstraints(ca=True, path_length=None), True), (usage, True)])
    for operation in ENROL:
        cert = _issued(_ask(client, operation, csr, _device(app, est_config['id'])), operation)
        assert cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
        issued = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        assert not issued.key_cert_sign and not issued.crl_sign


# --- the setting, the password -----------------------------------------------------------------

@pytest.mark.parametrize('operation', ENROL)
def test_any_names_when_the_setting_says_so(app, client, est_config, operation):  # noqa: F811
    _setting(app, 'any')
    cert = _issued(_ask(client, operation, _csr('radius.corp.test'), _device(app, est_config['id'])), operation)
    assert _ekus(cert) == {SERVER, CLIENT} and _sans(cert) == [x509.DNSName('radius.corp.test')]


def test_an_unknown_value_of_the_setting_is_the_strict_one(app, client, est_config):  # noqa: F811
    _setting(app, 'ANY names')
    assert _ask(client, 'simpleenroll', _csr('radius.corp.test'), _device(app, est_config['id'])).status_code == 403


@pytest.mark.parametrize('operation', ENROL)
@pytest.mark.parametrize('with_certificate', [False, True])
def test_a_password_enrols_as_before(app, client, est_config, operation, with_certificate):  # noqa: F811
    device = _device(app, est_config['id']) if with_certificate else None
    cert = _issued(_ask(client, operation, _csr('first.device.test'), device, password=True), operation)
    assert _ekus(cert) == {SERVER, CLIENT} and _sans(cert) == [x509.DNSName('first.device.test')]


def test_a_wrong_password_beside_a_certificate_opens_nothing(app, client, est_config):  # noqa: F811
    headers = {'Authorization': 'Basic ' + base64.b64encode(b'est-test:wrong').decode()}
    r = _post_csr(client, 'simpleenroll', _csr('radius.corp.test'), headers=headers,
                  client_cert_pem=_pem(_device(app, est_config['id'])))
    assert r.status_code == 403


def test_the_setting_in_the_api(app, auth_client):
    def read():
        return auth_client.get('/api/v2/est/config').get_json()['data']['certificate_names']
    assert read() == 'own'
    for value in ('any', 'own'):
        r = auth_client.patch('/api/v2/est/config', json={'certificate_names': value})
        assert r.status_code == 200 and read() == value
    for value in ('all', None, True, ['any'], ''):
        r = auth_client.patch('/api/v2/est/config', json={'certificate_names': value})
        assert r.status_code == 400 and 'certificate_names' in r.get_json()['message'], value
    assert read() == 'own'
    with app.app_context():
        entry = AuditLog.query.filter_by(action='est_config_update').order_by(AuditLog.id.desc()).first()
        assert 'any' in entry.details and 'own' in entry.details


# --- who presents the certificate --------------------------------------------------------------

def _enrolled(app, create_user, cert, name, stored=True):
    user = create_user(username=name)
    with app.app_context():
        db.session.add(AuthCertificate(
            user_id=user['id'], cert_serial=str(cert.serial_number), cert_subject=cert.subject.rfc4514_string(),
            cert_issuer=cert.issuer.rfc4514_string(), cert_pem=_pem(cert).encode() if stored else None,
            cert_fingerprint=cert.fingerprint(hashes.SHA256()).hex().upper() if stored else None, enabled=True))
        db.session.commit()
    return user['id']


@pytest.mark.parametrize('policy', ['own', 'any'])
@pytest.mark.parametrize('operation', [*ENROL, 'simplereenroll'])
@pytest.mark.parametrize('state', ['account', 'enrolment'])
def test_a_disabled_account_enrols_nothing(app, client, est_config, create_user, operation, state, policy):  # noqa: F811
    _setting(app, policy)
    cert = _device(app, est_config['id'])
    uid = _enrolled(app, create_user, cert, f'est-off-{operation}-{state}-{policy}'[:40])
    with app.app_context():
        if state == 'account':
            db.session.get(User, uid).active = False
        else:
            AuthCertificate.query.filter_by(user_id=uid).one().enabled = False
        db.session.commit()
    r = _ask(client, operation, _csr(sans=[x509.DNSName(CN)]), cert)
    assert r.status_code == 403 and b'disabled' in r.data, r.data
    assert f'{cert.serial_number:X}' in _last_denied(app)[2]
    with app.app_context():
        db.session.get(User, uid).active = True
        AuthCertificate.query.filter_by(user_id=uid).one().enabled = True
        db.session.commit()
    assert _ask(client, operation, _csr(sans=[x509.DNSName(CN)]), cert).status_code == 200


def test_an_enrolment_known_by_its_serial_and_issuer_counts(app, client, est_config, create_user):  # noqa: F811
    cert = _device(app, est_config['id'])
    uid = _enrolled(app, create_user, cert, 'est-off-serial', stored=False)
    with app.app_context():
        db.session.get(User, uid).active = False
        db.session.commit()
    assert _ask(client, 'simpleenroll', _csr(), cert).status_code == 403


@pytest.mark.parametrize('state', ['revoked', 'held', 'expired', 'archived'])
@pytest.mark.parametrize('operation', ENROL)
def test_a_certificate_no_longer_valid_of_another_ca_enrols_nothing(
        app, client, create_ca, est_config, state, operation):  # noqa: F811
    other = create_ca(cn=f'EST other {state} {operation} CA')
    cert = _device(app, other['id'])
    assert _ask(client, operation, _csr(), cert).status_code == 200
    with app.app_context():
        row = Certificate.query.filter_by(serial_number=str(cert.serial_number)).one()
        if state in ('revoked', 'held'):
            row.revoked, row.revoke_reason = True, 'certificateHold' if state == 'held' else 'keyCompromise'
        elif state == 'expired':
            row.valid_to = utc_now() - timedelta(minutes=1)
        else:
            row.archived = True
        db.session.commit()
    assert _ask(client, operation, _csr(), cert).status_code == 403


# --- the journal -------------------------------------------------------------------------------

def _entry(app, action):
    with app.app_context():
        row = AuditLog.query.filter_by(action=action).order_by(AuditLog.id.desc()).first()
        return row.username, row.details


@pytest.mark.parametrize('operation, action', [
    ('simpleenroll', 'certificate.issued'), ('simplereenroll', 'certificate_renewed'),
    ('serverkeygen', 'est_serverkeygen_request')])
def test_the_journal_names_the_certificate_that_asked(app, client, est_config, operation, action):  # noqa: F811
    device = _device(app, est_config['id'])
    _issued(_ask(client, operation, _csr(sans=[x509.DNSName(CN)]), device), operation)
    username, details = _entry(app, action)
    assert CN in username
    for said in (f'CN={CN}', f'{device.serial_number:X}', 'EST RFC 7030 CA'):
        assert said in details, details


@pytest.mark.parametrize('operation', ENROL)
def test_a_refusal_is_in_the_journal_with_its_name_and_cause(app, client, auth_client, est_config, operation):  # noqa: F811
    device = _device(app, est_config['id'])
    failed = auth_client.get('/api/v2/est/stats').get_json()['data']['failed']
    _ask(client, operation, _csr('radius.corp.test'), device)
    action, username, details, success = _last_denied(app)
    assert action == ('est_serverkeygen_denied' if operation == 'serverkeygen' else 'est_enroll_denied')
    assert success is False and CN in username
    for said in ('radius.corp.test', 'does not carry', f'{device.serial_number:X}', 'EST RFC 7030 CA'):
        assert said in details, details
    stats = auth_client.get('/api/v2/est/stats').get_json()['data']
    assert stats['failed'] == failed + 1 and stats['last_failure_at']


def test_a_password_enrolment_still_names_its_user(app, client, est_config):  # noqa: F811
    _issued(_ask(client, 'simpleenroll', _csr('plain.device.test'), password=True))
    assert _entry(app, 'certificate.issued')[0] == 'est-test'


# --- requests held for approval ----------------------------------------------------------------

def test_an_approved_request_gets_what_the_certificate_allows(app, client, auth_client, est_config):  # noqa: F811
    device = _device(app, est_config['id'], cn='Unit 51', sans=[x509.DNSName(CN)])
    with approval_policy(app, est_config['id'], 'est-names-held') as pid:
        refused = _ask(client, 'simpleenroll', _csr('radius.corp.test'), device)
        assert refused.status_code == 403 and requests_of(app, pid) == []
        csr = _csr('Unit 51')
        assert _ask(client, 'simpleenroll', csr, device).status_code == 202
        [(rid, _status, data, _)] = requests_of(app, pid)
        assert f'{device.serial_number:X}' in data['client_certificate']
        approve(auth_client, rid)
        cert = _issued(_ask(client, 'simpleenroll', csr, device))
        assert _ekus(cert) == {CLIENT} and _sans(cert) == []


def test_an_approved_key_generation_gets_what_the_certificate_allows(app, client, auth_client, est_config):  # noqa: F811
    device = _device(app, est_config['id'])
    csr = _csr()
    with approval_policy(app, est_config['id'], 'est-names-keygen') as pid:
        assert _ask(client, 'serverkeygen', csr, device).status_code == 202
        [(rid, *_)] = requests_of(app, pid)
        r = auth_client.post(f'/api/v2/approvals/{rid}/approve', json={'comment': 'ok'})
        assert r.status_code == 200, r.get_json()
        assert _ekus(_issued(_ask(client, 'serverkeygen', csr, device), 'serverkeygen')) == {CLIENT}


def test_a_request_held_before_the_rule_is_closed_not_issued(app, client, auth_client, est_config):  # noqa: F811
    """A request of a certificate queued by an earlier release holds no trace of its names."""
    from models.policy import ApprovalRequest
    device = _device(app, est_config['id'])
    with approval_policy(app, est_config['id'], 'est-names-legacy') as pid:
        _setting(app, 'any')
        assert _ask(client, 'simpleenroll', _csr('radius.corp.test'), device).status_code == 202
        [(rid, _status, data, _)] = requests_of(app, pid)
        with app.app_context():
            data.pop('presented')
            db.session.get(ApprovalRequest, rid).request_data = json.dumps(data)
            db.session.commit()
        _setting(app, 'own')
        before = _est_rows(app)
        auth_client.post(f'/api/v2/approvals/{rid}/approve', json={'comment': 'ok'})
        assert _est_rows(app) == before
        assert requests_of(app, pid)[0][1] == 'rejected'


@pytest.mark.parametrize('operation', ['simpleenroll', 'simplereenroll'])
@pytest.mark.parametrize('state', ['disabled', 'revoked'])
def test_nothing_is_issued_for_a_certificate_that_may_no_longer_ask(
        app, client, auth_client, est_config, create_user, operation, state):  # noqa: F811
    device = _device(app, est_config['id'])
    uid = _enrolled(app, create_user, device, f'est-late-{operation}-{state}')
    with approval_policy(app, est_config['id'], f'est-late-{operation}-{state}') as pid:
        assert _ask(client, operation, _csr(sans=[x509.DNSName(CN)]), device).status_code == 202
        [(rid, *_)] = requests_of(app, pid)
        with app.app_context():
            if state == 'disabled':
                db.session.get(User, uid).active = False
            else:
                Certificate.query.filter_by(serial_number=str(device.serial_number)).one().revoked = True
            db.session.commit()
        before = _est_rows(app)
        auth_client.post(f'/api/v2/approvals/{rid}/approve', json={'comment': 'ok'})
        assert _est_rows(app) == before
        assert requests_of(app, pid)[0][1] == 'rejected'


def test_the_password_beside_the_certificate_is_in_the_journal(app, client, est_config):  # noqa: F811
    _issued(_ask(client, 'simpleenroll', _csr('noted.device.test'), _device(app, est_config['id']), password=True))
    assert 'with the EST password' in _entry(app, 'certificate.issued')[1]

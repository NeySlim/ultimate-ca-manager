"""ACME device attestation end to end: account, order, challenge, finalize, certificate; and each
control that keeps a certificate from anything but a listed device holding the attested key."""
import base64
import json
import logging
import os

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, AuditLog, Certificate, SystemConfig, db
from models.acme_device import AcmeDevice
from models.acme_models import AcmeAccount, AcmeAuthorization, AcmeClientOrder, AcmeOrder
from services.acme.devices.identifier import permanent_identifier_name
from tests.acme_device_support import (
    BASE, ERROR, Authority, Client, add_device, clear, configure, device_csr, issued, running_node, trusted,
)
from tests.test_acme_security_paths import _gen_key_and_jwk
from tests.protocol_approval_support import approval_policy, approve, requests_of
from utils.spki_digest import public_key_sha256


@pytest.fixture(scope='module')
def authority():
    with trusted(Authority()) as made:
        yield made


@pytest.fixture(scope='module')
def ca(app, auth_client, drop_new_cas_and_certificates):
    from tests.conftest import ca_factory
    return ca_factory(auth_client)(cn='Device Attestation Issuer')


@pytest.fixture(autouse=True)
def service(app, ca):
    configure(app, ca['id'])
    yield
    clear(app)


@pytest.fixture(scope='module')
def key():
    return ec.generate_private_key(ec.SECP384R1())


@pytest.fixture
def client(app):
    return Client(app.test_client())


@pytest.fixture
def device(app):
    """``(identifier, id)`` of a listed device with one name of each type."""
    return add_device(app, san_dns=['alice.example.test'], san_email=['alice@example.test'])


def _problem(answer, status, kind):
    body = answer.get_json()
    assert (answer.status_code, body.get('type')) == (status, ERROR + kind), body
    return body['detail']


def _refused_challenge(answer, kind):
    """The challenge object of a refused attestation (RFC 8555 §7.5.1: 200, status invalid)."""
    body = answer.get_json()
    assert (answer.status_code, body.get('status')) == (200, 'invalid'), body
    assert body['error']['type'] == ERROR + kind, body
    return body['error']['detail']


def _invalid_order(client, order, kind):
    body = client.post(order.headers['Location'], None).get_json()
    assert body['status'] == 'invalid', body
    if kind:
        assert body['error']['type'] == ERROR + kind, body


def _certificates(app):
    with app.app_context():
        return Certificate.query.count()


def _order_row(order):
    return AcmeOrder.query.filter_by(order_id=order.headers['Location'].rsplit('/', 1)[-1]).one()


# --- the whole flow --------------------------------------------------------------------------

def test_a_listed_device_obtains_its_certificate(app, ca, client, authority, key, device):
    order, answer = client.attested_order(authority, key, device[0], serial=device[0])
    assert answer.get_json()['status'] == 'valid', answer.get_json()
    assert client.post(order.headers['Location'], None).get_json()['status'] == 'ready'

    done = client.finalize(order, device_csr(key))
    assert (done.status_code, done.get_json()['status']) == (200, 'valid'), done.get_json()
    cert, row = issued(app, order)
    assert cert.subject.rfc4514_string() == 'CN=alice iphone'
    assert public_key_sha256(cert.public_key()) == public_key_sha256(key.public_key())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert list(san) == [x509.DNSName('alice.example.test'), x509.RFC822Name('alice@example.test')]
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [ExtendedKeyUsageOID.CLIENT_AUTH]
    assert not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days == 90
    assert (row['caref'], row['source'], row['type']) == (ca['refid'], 'acme', 'client_cert')
    assert row['holder'] == AcmeDevice.holder_of(device[0]) and device[0] not in row['holder']
    pem = client.post(done.get_json()['certificate'], None)
    assert pem.status_code == 200 and x509.load_pem_x509_certificate(pem.data) == cert
    with app.app_context():
        assert db.session.get(AcmeDevice, device[1]).last_issued_at is not None


def test_only_the_key_and_the_format_of_an_attestation_are_kept(app, client, authority, key, device, caplog):
    caplog.set_level(logging.DEBUG)
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0], udid='UDID-NOT-KEPT-1')
    client.finalize(order, device_csr(key))
    with app.app_context():
        authorization, = _order_row(order).authorizations
        assert authorization.attested_key_sha256 == public_key_sha256(key.public_key())
        assert authorization.attestation_format == 'apple'
        stored = json.dumps([str(getattr(r, c.name)) for r in (authorization, *authorization.challenges)
                             for c in r.__table__.columns])
        audited = ' '.join(row.details or '' for row in AuditLog.query.order_by(AuditLog.id.desc()).limit(20))
    for text in (stored, audited, caplog.text):
        assert 'UDID-NOT-KEPT-1' not in text


def test_the_identifier_enters_the_san_only_when_asked(app, ca, client, authority, key, device):
    configure(app, ca['id'], identifier_in_san=True)
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
    cert, _row = issued(app, order)
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert permanent_identifier_name(device[0]) in list(san)


def test_an_entry_without_san_has_none(app, client, authority, key):
    identifier, _id = add_device(app)
    order, _answer = client.attested_order(authority, key, identifier, serial=identifier)
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
    cert, _row = issued(app, order)
    with pytest.raises(x509.ExtensionNotFound):
        cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)


@pytest.mark.parametrize('name', ['é' * 32, '東京' * 10 + 'abcd', '\U0001f4f1' * 16, 'n' * 64])
def test_the_longest_name_the_list_takes_reaches_the_certificate(app, auth_client, client, authority, key, name):
    made = auth_client.post('/api/v2/acme/devices', json={'identifier': 'C02LONGNAME', 'name': name})
    assert made.status_code == 201 and len(name.encode()) == 64
    order, _answer = client.attested_order(authority, key, 'C02LONGNAME', serial='C02LONGNAME')
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
    cert, _row = issued(app, order)
    assert cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == name


def test_an_entry_no_certificate_can_carry_is_audited(app, client, authority, key, device):
    """A name written past the API: the failure is the server's, and the audit says so."""
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with app.app_context():
        db.session.get(AcmeDevice, device[1]).name = 'é' * 40
        db.session.commit()
        last = db.session.query(db.func.max(AuditLog.id)).scalar()
    _problem(client.finalize(order, device_csr(key)), 500, 'serverInternal')
    with app.app_context():
        entry, = AuditLog.query.filter(AuditLog.id > last, AuditLog.action == 'acme.order.finalize').all()
        assert entry.resource_id == _order_row(order).order_id and not entry.success


# --- directory and accounts ------------------------------------------------------------------

def test_the_device_directory(app, client):
    answer = app.test_client().get('/acme/device/directory')
    body = answer.get_json()
    assert answer.status_code == 200
    assert body['newAccount'] == f'{BASE}/acme/device/new-account'
    assert body['newOrder'] == f'{BASE}/acme/new-order'
    assert 'newAuthz' not in body and body['meta']['externalAccountRequired'] is False
    index = f'<{BASE}/acme/device/directory>;rel="index"'
    assert index in client.registration.headers.getlist('Link')
    assert index in client.order('X').headers.getlist('Link')
    ordinary = app.test_client().get('/acme/directory').get_json()
    assert ordinary['newAccount'] == f'{BASE}/acme/new-account' and 'device' not in json.dumps(ordinary)


def test_nothing_is_served_while_the_service_is_off(app, ca, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    waiting = client.order(device[0])
    challenge = client.challenge(waiting)
    configure(app, ca['id'], enabled=False)
    assert app.test_client().get('/acme/device/directory').status_code == 503
    _problem(client.register('/acme/device/new-account'), 503, 'serverInternal')
    _problem(client.order(device[0]), 503, 'serverInternal')
    refused = client.post(challenge['url'], {'attObj': authority.statement(key, challenge['token'], serial=device[0])})
    _problem(refused, 503, 'serverInternal')
    before = _certificates(app)
    assert client.finalize(order, device_csr(key)).status_code >= 400
    assert _certificates(app) == before
    # The challenge was not spent: it succeeds once the service is back
    configure(app, ca['id'])
    again = client.post(challenge['url'], {'attObj': authority.statement(key, challenge['token'], serial=device[0])})
    assert again.get_json()['status'] == 'valid'


def test_nothing_is_created_while_an_older_node_runs(app, client, authority, key, device):
    """The service is on, by a restore or before the node came back: that node does not know the mark."""
    waiting = client.order(device[0])
    challenge = client.challenge(waiting)
    answer = {'attObj': authority.statement(key, challenge['token'], serial=device[0])}

    def rows():
        with app.app_context():
            return AcmeAccount.query.count(), AcmeOrder.query.count()
    before = rows()
    with running_node(app, '3.11'):
        assert app.test_client().get('/acme/device/directory').status_code == 503
        _problem(Client(app.test_client()).registration, 503, 'serverInternal')
        _problem(client.order(device[0]), 503, 'serverInternal')
        _problem(client.post(challenge['url'], answer), 503, 'serverInternal')
        assert rows() == before
    assert client.post(challenge['url'], answer).get_json()['status'] == 'valid'


def test_it_is_off_until_someone_turns_it_on(app):
    clear(app)
    assert app.test_client().get('/acme/device/directory').status_code == 503


@pytest.fixture
def eab_required(app):
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme_eab_required').first()
        before = row.value if row else None
        if row is None:
            row = SystemConfig(key='acme_eab_required')
            db.session.add(row)
        row.value = 'true'
        db.session.commit()
    yield
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme_eab_required').one()
        if before is None:
            db.session.delete(row)
        else:
            row.value = before
        db.session.commit()


def test_the_binding_required_of_ordinary_accounts_is_not_lifted(app, eab_required):
    http = app.test_client()
    assert Client(http).registration.status_code == 201
    _problem(Client(http, '/acme/new-account').registration, 400, 'externalAccountRequired')


def test_the_device_directory_takes_no_external_account_binding(app, eab_required):
    newcomer = Client(app.test_client())
    newcomer.key, newcomer.jwk = _gen_key_and_jwk()
    with app.app_context():
        before = AcmeAccount.query.count()
    answer = newcomer.register('/acme/device/new-account', {
        'termsOfServiceAgreed': True,
        'externalAccountBinding': {'protected': 'e30', 'payload': 'e30', 'signature': 'AA'}})
    assert 'no external account binding' in _problem(answer, 400, 'malformed')
    with app.app_context():
        assert AcmeAccount.query.count() == before


def test_an_account_keeps_its_mark_whichever_directory_it_comes_back_by(app, client):
    assert client.registration.status_code == 201
    again = client.register('/acme/new-account')
    assert (again.status_code, again.headers['Location']) == (200, client.kid)
    ordinary = Client(app.test_client(), '/acme/new-account')
    again = ordinary.register('/acme/device/new-account')
    assert (again.status_code, again.headers['Location']) == (200, ordinary.kid)
    with app.app_context():
        marks = {a.account_id: a.device_attestation for a in AcmeAccount.query}
    assert marks[client.account_id] is True and marks[ordinary.account_id] is False


# --- orders ----------------------------------------------------------------------------------

@pytest.mark.parametrize('identifiers', [
    [{'type': 'dns', 'value': 'www.example.test'}], [{'type': 'ip', 'value': '192.0.2.7'}],
    [{'type': 'permanent-identifier', 'value': 'A'}, {'type': 'dns', 'value': 'www.example.test'}],
])
def test_a_device_account_orders_no_name(client, identifiers):
    answer = client.post('/acme/new-order', {'identifiers': identifiers})
    assert answer.status_code == 400
    assert answer.get_json()['type'] in (ERROR + 'unsupportedIdentifier', ERROR + 'malformed')


def test_a_device_account_has_no_pre_authorization(app, client):
    answer = client.post('/acme/new-authz', {'identifier': {'type': 'dns', 'value': 'www.example.test'}})
    _problem(answer, 403, 'unauthorized')
    with app.app_context():
        assert AcmeAuthorization.query.filter_by(account_id=client.account_id).count() == 0


def test_a_device_account_orders_nothing_from_the_proxy(app, client):
    with app.app_context():
        before = AcmeClientOrder.query.count()
    answer = client.post('/acme/proxy/new-order', {'identifiers': [{'type': 'dns', 'value': 'www.example.test'}]})
    _problem(answer, 403, 'unauthorized')
    with app.app_context():
        assert AcmeClientOrder.query.count() == before


def test_an_ordinary_account_orders_no_device_certificate(app, device):
    ordinary = Client(app.test_client(), '/acme/new-account')
    _problem(ordinary.order(device[0]), 400, 'unsupportedIdentifier')


def test_an_unlisted_device_learns_it_only_once_attested(app, client, authority, key):
    """newOrder answers alike for any serial number, so an anonymous client cannot probe the list."""
    order, answer = client.attested_order(authority, key, 'C02STRANGER', serial='C02STRANGER')
    assert 'not on the list' in _refused_challenge(answer, 'rejectedIdentifier')
    _invalid_order(client, order, None)
    with app.app_context():
        row = AuditLog.query.filter(AuditLog.action.like('acme.challenge%')).order_by(AuditLog.id.desc()).first()
        assert 'C02STRANGER' in row.details and 'not on the list' in row.details


def test_a_disabled_device_is_refused_once_attested(app, client, authority, key):
    identifier, _id = add_device(app, enabled=False)
    _order, answer = client.attested_order(authority, key, identifier, serial=identifier)
    _refused_challenge(answer, 'rejectedIdentifier')


def test_an_unproven_device_is_not_told_whether_it_is_listed(client, authority, key, device):
    details = set()
    for identifier in (device[0], 'C02STRANGER'):
        _order, answer = client.attested_order(authority, key, identifier, serial='C02ANOTHER1')
        details.add(_refused_challenge(answer, 'badAttestationStatement').replace(identifier, ''))
    assert len(details) == 1


def test_the_only_challenge_is_device_attest_01(client, device):
    order = client.order(device[0])
    assert client.challenge(order)['type'] == 'device-attest-01'
    assert order.get_json()['identifiers'] == [{'type': 'permanent-identifier', 'value': device[0]}]


def test_each_order_attests_its_own_key(client, authority, key, device):
    client.attested_order(authority, key, device[0], serial=device[0])
    second = client.order(device[0])
    assert second.get_json()['status'] == 'pending'
    assert client.challenge(second)['status'] == 'pending'


def test_an_account_holds_a_bounded_number_of_open_orders(app, client, device):
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    for _ in range(10):
        assert client.order(device[0]).status_code == 201
    refused = client.order(device[0])
    _problem(refused, 429, 'rateLimited')
    assert 0 < int(refused.headers['Retry-After']) <= 7 * 86400
    assert Client(app.test_client()).order(device[0]).status_code == 201
    with app.app_context():  # neither a finished order nor an expired one is open
        first, second = AcmeOrder.query.filter_by(account_id=client.account_id).limit(2)
        first.status, second.expires = 'valid', utc_now() - timedelta(minutes=1)
        db.session.commit()
    assert [client.order(device[0]).status_code for _ in range(3)] == [201, 201, 429]


def test_the_rate_limit_covers_the_registration_of_device_accounts(app):
    """Per address, in the bucket of the ACME server."""
    import random
    from security.rate_limiter import RateLimitConfig
    before = RateLimitConfig._custom_limits.get('/acme/')
    was = RateLimitConfig.is_enabled()
    http, addr = app.test_client(), f'8.9.{random.randint(1, 254)}.{random.randint(1, 254)}'
    RateLimitConfig.set_enabled(True)
    RateLimitConfig.set_custom_limit('/acme/', 1, 2)
    try:
        codes = [http.post('/acme/device/new-account', data='{}', content_type='application/jose+json',
                           environ_base={'REMOTE_ADDR': addr}).status_code
                 for _ in range(4)]
    finally:
        RateLimitConfig.set_enabled(was)
        if before is None:
            RateLimitConfig.remove_custom_limit('/acme/')
        else:
            RateLimitConfig._custom_limits['/acme/'] = before
    assert codes[0] == 400 and codes[-1] == 429


def test_an_order_names_no_profile(client, device):
    _problem(client.order(device[0], profile='default'), 400, 'invalidProfile')


@pytest.mark.parametrize('ca_id, cabf', [(None, False), ('ca', True)])
def test_without_a_usable_ca_no_order_is_taken(app, ca, client, device, ca_id, cabf):
    configure(app, ca['id'] if ca_id else None)
    with app.app_context():
        db.session.get(CA, ca['id']).cabf_mode = cabf
        db.session.commit()
    try:
        _problem(client.order(device[0]), 500, 'serverInternal')
    finally:
        with app.app_context():
            db.session.get(CA, ca['id']).cabf_mode = False
            db.session.commit()


# --- the challenge ---------------------------------------------------------------------------

@pytest.mark.parametrize('payload', [
    {}, {'attObj': None}, {'attObj': 5}, {'attObj': '%%%'}, {'attObj': 'gYGBgYE'}, {'attObj': ['x']},
    {'attObj': 'A' * 70000},
])
def test_a_hostile_statement_is_refused(client, device, payload):
    order = client.order(device[0])
    answer = client.post(client.challenge(order)['url'], payload)
    _refused_challenge(answer, 'badAttestationStatement')
    _invalid_order(client, order, None)


def test_a_statement_made_for_another_order_is_refused(client, authority, key, device):
    first, second = client.order(device[0]), client.order(device[0])
    statement = authority.statement(key, client.challenge(first)['token'], serial=device[0])
    answer = client.post(client.challenge(second)['url'], {'attObj': statement})
    assert 'not the one of this challenge' in _refused_challenge(answer, 'badAttestationStatement')


def test_a_foreign_chain_is_refused(client, authority, key, device):
    order = client.order(device[0])
    challenge = client.challenge(order)
    answer = client.post(challenge['url'],
                         {'attObj': Authority().statement(key, challenge['token'], serial=device[0])})
    _refused_challenge(answer, 'badAttestationStatement')


def test_a_second_response_does_not_replace_the_attested_key(app, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    other = ec.generate_private_key(ec.SECP384R1())
    challenge = client.challenge(order)
    client.post(challenge['url'], {'attObj': authority.statement(other, challenge['token'], serial=device[0])})
    with app.app_context():
        authorization, = _order_row(order).authorizations
        assert authorization.attested_key_sha256 == public_key_sha256(key.public_key())


def test_a_response_beaten_by_another_changes_nothing(app, client, authority, key, device):
    """Two responses read the challenge pending: the one that commits second is refused."""
    from models.acme_models import AcmeChallenge
    from services.acme import AcmeService
    order = client.order(device[0])
    token = client.challenge(order)['token']
    other = ec.generate_private_key(ec.SECP384R1())
    with app.app_context():
        challenge = AcmeChallenge.query.filter_by(token=token).one()
        account = AcmeAccount.query.filter_by(account_id=client.account_id).one()
        assert challenge.status == 'pending'
        # The winner, through SQL alone: the session still reads the challenge pending
        db.session.execute(db.text("UPDATE acme_challenges SET status = 'valid' WHERE id = :id"),
                           {'id': challenge.id})
        AcmeService(base_url=BASE).validate_device_attest01_challenge(
            challenge, account, authority.statement(other, token, serial=device[0]))
        db.session.expire_all()
        assert _order_row(order).authorizations[0].attested_key_sha256 is None


# --- finalize --------------------------------------------------------------------------------

def test_a_csr_with_another_key_is_refused(app, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    before = _certificates(app)
    detail = _problem(client.finalize(order, device_csr(ec.generate_private_key(ec.SECP384R1()))), 400, 'badCSR')
    assert 'not the key the device attested' in detail and _certificates(app) == before
    # RFC 8555 §7.4: the order stays ready, the right key still obtains it
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'


def test_nothing_of_the_csr_but_its_key_reaches_the_certificate(app, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    private = x509.ObjectIdentifier('1.3.6.1.4.1.99999.7')
    csr = device_csr(
        key,
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'ceo.example.test'),
                           x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'ceo@example.test'),
                           x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Else'),
                           x509.NameAttribute(private, 'marker')]),
        sans=[x509.DNSName('alice.example.test')],
        extensions=[x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                    x509.BasicConstraints(ca=True, path_length=None),
                    x509.UnrecognizedExtension(private, b'\x04\x01x'),
                    x509.TLSFeature([x509.TLSFeatureType.status_request])])
    done = client.finalize(order, csr)
    assert done.get_json()['status'] == 'valid', done.get_json()
    cert, row = issued(app, order)
    assert cert.subject.rfc4514_string() == 'CN=alice iphone' and row['cn'] == 'alice iphone'
    assert not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert list(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value) == [
        ExtendedKeyUsageOID.CLIENT_AUTH]
    oids = {e.oid for e in cert.extensions}
    assert private not in oids and x509.TLSFeature.oid not in oids
    # The whole SAN is the entry's, not the subset the CSR asked for
    assert len(list(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)) == 2


@pytest.mark.parametrize('sans', [
    lambda i: [x509.DNSName('alice.example.test')], lambda i: [x509.DNSName('ALICE.example.test')],
    lambda i: [x509.RFC822Name('alice@example.test')], lambda i: [permanent_identifier_name(i)],
])
def test_a_san_the_certificate_may_carry_is_accepted(client, authority, key, device, sans):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    done = client.finalize(order, device_csr(key, sans=sans(device[0])))
    assert done.get_json()['status'] == 'valid', done.get_json()


@pytest.mark.parametrize('sans, kind', [
    ([x509.DNSName('ceo.example.test')], 'DNSName'),
    ([x509.RFC822Name('ceo@example.test')], 'RFC822Name'),
    ([x509.UniformResourceIdentifier('https://ceo.example.test')], 'UniformResourceIdentifier'),
    ([permanent_identifier_name('C02SOMEONE')], 'otherName (1.3.6.1.5.5.7.8.3)'),
    ([x509.OtherName(x509.ObjectIdentifier('1.3.6.1.4.1.311.20.2.3'), b'\x0c\x03ceo')],
     'otherName (1.3.6.1.4.1.311.20.2.3)'),
    ([x509.DNSName('alice.example.test'), x509.DNSName('ceo.example.test')], 'DNSName'),
])
def test_a_foreign_san_is_refused_by_type_not_by_value(client, authority, key, device, sans, kind):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    detail = _problem(client.finalize(order, device_csr(key, sans=sans)), 400, 'badCSR')
    assert kind in detail and 'ceo' not in detail.lower() and 'SOMEONE' not in detail


@pytest.mark.parametrize('withdraw', ['delete', 'disable'])
def test_a_device_withdrawn_after_its_challenge_obtains_nothing(app, client, authority, key, device, withdraw):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    before = _certificates(app)
    with app.app_context():
        row = db.session.get(AcmeDevice, device[1])
        if withdraw == 'delete':
            db.session.delete(row)
        else:
            row.enabled = False
        db.session.commit()
    assert client.finalize(order, device_csr(key)).status_code >= 400
    _invalid_order(client, order, 'rejectedIdentifier')
    assert _certificates(app) == before


def test_a_withdrawn_device_raises_no_approval_request(app, ca, client, authority, key, device):
    """Refused before the approval gate: no approver is asked for a device that left the list."""
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with approval_policy(app, ca['id'], 'devices need approval') as policy_id:
        with app.app_context():
            db.session.get(AcmeDevice, device[1]).enabled = False
            db.session.commit()
        assert client.finalize(order, device_csr(key)).status_code >= 400
        assert requests_of(app, policy_id) == []
    _invalid_order(client, order, 'rejectedIdentifier')


def test_a_device_withdrawn_while_it_is_signed_obtains_nothing(app, client, authority, key, device, monkeypatch):
    """The entry leaves the list after the last check of finalize, before the signature."""
    from services.acme.mixins.issuance import IssuanceMixin
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    before, sign = _certificates(app), IssuanceMixin._sign_certificate_with_ca

    def withdrawn_first(self, **kwargs):
        db.session.execute(db.text('DELETE FROM acme_devices WHERE id = :id'), {'id': device[1]})
        db.session.commit()
        return sign(self, **kwargs)
    monkeypatch.setattr(IssuanceMixin, '_sign_certificate_with_ca', withdrawn_first)
    assert client.finalize(order, device_csr(key)).status_code >= 400
    _invalid_order(client, order, 'rejectedIdentifier')
    assert _certificates(app) == before


def test_a_disabled_entry_is_not_taken_for_a_signature(app, client, authority, key, device):
    from services.acme.devices.issuance import DeviceWithdrawn, claim_for_issuance
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with app.app_context():
        db.session.get(AcmeDevice, device[1]).enabled = False
        db.session.commit()
        with pytest.raises(DeviceWithdrawn):
            claim_for_issuance(_order_row(order))
        # Nothing was written, so nothing is held against the administrator
        assert db.session.execute(db.text('SELECT last_issued_at FROM acme_devices WHERE id = :id'),
                                  {'id': device[1]}).scalar() is None
        db.session.rollback()


@pytest.mark.skipif(not os.getenv('UCM_TEST_APP_PG_URL'), reason='row locks need UCM_TEST_APP_PG_URL')
def test_a_removal_waits_for_the_signature_under_way(app, client, authority, key, device):
    from sqlalchemy.exc import OperationalError
    from services.acme.devices.issuance import claim_for_issuance
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with app.app_context():
        claim_for_issuance(_order_row(order))
        with db.engine.connect() as other:
            other.execute(db.text("SET lock_timeout = '300ms'"))
            with pytest.raises(OperationalError, match='lock timeout'):
                other.execute(db.text('DELETE FROM acme_devices WHERE id = :id'), {'id': device[1]})
            other.rollback()
        db.session.rollback()


def test_an_unusable_ca_never_hands_over_to_another(app, ca, create_ca, client, authority, key, device):
    """The chosen CA goes offline after the order: refused, though other CAs could sign."""
    create_ca(cn='Another Able Issuer')
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    before = _certificates(app)
    with app.app_context():
        db.session.get(CA, ca['id']).offline = True
        db.session.commit()
    try:
        assert client.finalize(order, device_csr(key)).status_code >= 400
        assert _certificates(app) == before
    finally:
        with app.app_context():
            db.session.get(CA, ca['id']).offline = False
            db.session.commit()


def test_a_ca_turned_to_cabf_mode_issues_no_device_certificate(app, ca, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    before = _certificates(app)
    with app.app_context():
        db.session.get(CA, ca['id']).cabf_mode = True
        db.session.commit()
    try:
        assert client.finalize(order, device_csr(key)).status_code >= 400
        assert _certificates(app) == before
    finally:
        with app.app_context():
            db.session.get(CA, ca['id']).cabf_mode = False
            db.session.commit()


def test_an_approval_judges_the_ca_of_its_request_again(app, ca, auth_client, client, authority, key, device):
    """The request names its CA, so nothing resolves it again: finalize itself refuses it."""
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with approval_policy(app, ca['id'], 'devices need approval') as policy_id:
        assert client.finalize(order, device_csr(key)).get_json()['status'] == 'processing'
        (approval_id, *_rest), = requests_of(app, policy_id)
        before = _certificates(app)
        with app.app_context():
            db.session.get(CA, ca['id']).cabf_mode = True
            db.session.commit()
        try:
            answer = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        finally:
            with app.app_context():
                db.session.get(CA, ca['id']).cabf_mode = False
                db.session.commit()
        assert 'issues TLS server certificates only: choose another CA' in json.dumps(answer.get_json())
        assert _certificates(app) == before
    _invalid_order(client, order, 'serverInternal')


@pytest.fixture
def phones(app, ca):
    """An ACME profile of the devices on a template of its own; the template's id."""
    from models.certificate_template import CertificateTemplate
    with app.app_context():
        SystemConfig.query.filter_by(key='acme_profiles').delete()
        template = CertificateTemplate(name='device phones', template_type='custom', extensions_template=json.dumps(
            {'key_usage': ['digitalSignature'], 'extended_key_usage': ['clientAuth']}))
        db.session.add(template)
        db.session.flush()
        template_id = template.id
        db.session.add(SystemConfig(key='acme_profiles', value=json.dumps(
            {'phones': {'validity_days': 30, 'template_id': template_id}})))
        db.session.commit()
    configure(app, ca['id'], profile='phones')
    yield template_id
    with app.app_context():
        SystemConfig.query.filter_by(key='acme_profiles').delete()
        Certificate.query.filter_by(template_id=template_id).update({'template_id': None})
        CertificateTemplate.query.filter_by(id=template_id).delete()
        db.session.commit()


def test_a_profile_that_lost_client_authentication_issues_nothing(app, client, authority, key, device, phones):
    """Judged at finalize for the profile of the order, whatever the settings say since."""
    from models.certificate_template import CertificateTemplate
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    late, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
    before = _certificates(app)
    with app.app_context():
        db.session.get(CertificateTemplate, phones).extensions_template = json.dumps(
            {'key_usage': ['digitalSignature'], 'extended_key_usage': ['serverAuth']})
        SystemConfig.query.filter_by(key='acme.device.profile').one().value = ''
        db.session.commit()
    _problem(client.finalize(late, device_csr(key)), 500, 'serverInternal')
    _invalid_order(client, late, 'serverInternal')
    assert _certificates(app) == before


# --- one subject, supersession, revocation, approval -----------------------------------------

def test_the_same_device_renews_from_another_account_with_another_key(app, ca, authority):
    """enforce_unique_subject: the holder is the device, not the ACME account of the day."""
    device = add_device(app, name='only one iphone')
    with app.app_context():
        db.session.get(CA, ca['id']).enforce_unique_subject = True
        db.session.commit()
    try:
        for _ in range(2):
            fresh = ec.generate_private_key(ec.SECP384R1())
            newcomer = Client(app.test_client())
            order, _answer = newcomer.attested_order(authority, fresh, device[0], serial=device[0])
            assert newcomer.finalize(order, device_csr(fresh)).get_json()['status'] == 'valid'
        # Another device entered under the same names is another holder
        other, _id = add_device(app, name='only one iphone')
        fresh = ec.generate_private_key(ec.SECP384R1())
        order, _answer = newcomer.attested_order(authority, fresh, other, serial=other)
        assert newcomer.finalize(order, device_csr(fresh)).status_code >= 400
        _invalid_order(newcomer, order, 'rejectedIdentifier')
    finally:
        with app.app_context():
            db.session.get(CA, ca['id']).enforce_unique_subject = False
            db.session.commit()


def test_a_second_certificate_does_not_revoke_the_first(app, auth_client, client, authority, key, device):
    """Two ACME payloads on one device: revoke_on_renewal concerns servers."""
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme.revoke_on_renewal').first()
        before = row.value if row else None
        if row is None:
            row = SystemConfig(key='acme.revoke_on_renewal')
            db.session.add(row)
        row.value = 'true'
        db.session.commit()
    try:
        from api.v2.acme.settings import _count_superseded_certificates
        with app.app_context():
            superseded = _count_superseded_certificates()
        ids = []
        for _ in range(2):
            order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
            assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
            ids.append(issued(app, order)[1]['id'])
        with app.app_context():
            assert [bool(db.session.get(Certificate, i).revoked) for i in ids] == [False, False]
            assert _count_superseded_certificates() == superseded
        shown = auth_client.get(f'/api/v2/acme/devices/{device[1]}').get_json()['data']['valid_certificates']
        assert [c['id'] for c in shown] == ids[::-1]
    finally:
        with app.app_context():
            row = SystemConfig.query.filter_by(key='acme.revoke_on_renewal').one()
            if before is None:
                db.session.delete(row)
            else:
                row.value = before
            db.session.commit()


def _revoke(client, cert):
    from cryptography.hazmat.primitives.serialization import Encoding
    der = base64.urlsafe_b64encode(cert.public_bytes(Encoding.DER)).rstrip(b'=').decode()
    return client.post('/acme/revoke-cert', {'certificate': der})


def test_the_account_revokes_its_device_certificate(app, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    client.finalize(order, device_csr(key))
    cert, row = issued(app, order)
    assert _revoke(client, cert).status_code == 200
    with app.app_context():
        assert db.session.get(Certificate, row['id']).revoked


def test_names_ucm_set_give_nobody_else_the_right_to_revoke(app, client, authority, key, device):
    """An ordinary account authorized for the DNS name of the entry holds no authorization for the device."""
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    client.finalize(order, device_csr(key))
    cert, row = issued(app, order)
    stranger = Client(app.test_client(), '/acme/new-account')
    with app.app_context():
        for name in ('alice.example.test', 'alice iphone'):
            db.session.add(AcmeAuthorization(
                account_id=stranger.account_id, status='valid', expires=utc_now() + timedelta(days=1),
                identifier=json.dumps({'type': 'dns', 'value': name})))
        db.session.commit()
    _problem(_revoke(stranger, cert), 403, 'unauthorized')
    with app.app_context():
        assert not db.session.get(Certificate, row['id']).revoked


def test_an_approver_reads_the_names_ucm_sets(app, ca, auth_client, client, authority, key, device):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with approval_policy(app, ca['id'], 'devices need approval') as policy_id:
        held = client.finalize(order, device_csr(key, subject=x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, 'ceo.example.test')])))
        assert held.get_json()['status'] == 'processing', held.get_json()
        (approval_id, status, data, _cert), = requests_of(app, policy_id)
        assert status == 'pending' and data['cn'] == 'alice iphone'
        assert data['posed_names'] == ['CN=alice iphone', 'DNS:alice.example.test', 'email:alice@example.test']
        assert 'ceo' not in json.dumps({k: v for k, v in data.items() if k != 'csr'})
        shown = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']['request_summary']
        assert shown['posed_names'] == data['posed_names'] and shown['cn'] == 'alice iphone'
        approve(auth_client, approval_id)
    cert, _row = issued(app, order)
    assert cert.subject.rfc4514_string() == 'CN=alice iphone'
    assert public_key_sha256(cert.public_key()) == public_key_sha256(key.public_key())


@pytest.mark.parametrize('identifier_in_san', [False, True])
def test_a_device_renewed_under_the_same_names_is_not_refused_for_them(app, ca, client, authority, key, identifier_in_san):
    """Its entry's names fall under two approval groups: refused once, held when it renews."""
    from tests.test_policy_conflicts import names_policies
    configure(app, ca['id'], identifier_in_san=identifier_in_san)
    two = add_device(app, san_dns=['bob.sandbox.test', 'db.prod.test'])[0]
    order, _answer = client.attested_order(authority, key, two, serial=two)
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
    new = add_device(app, san_dns=['bob.sandbox.test', 'db.prod.test'])[0]
    with names_policies(app, ca['id'], ('*.sandbox.test', 1, True), ('*.prod.test', 2, True)) as ids:
        first, _answer = client.attested_order(authority, key, new, serial=new)
        assert client.finalize(first, device_csr(key)).status_code == 403
        again, _answer = client.attested_order(authority, key, two, serial=two)
        assert client.finalize(again, device_csr(key)).get_json()['status'] == 'processing'
        assert [len(requests_of(app, pid)) for pid in ids] == [0, 1]


def test_the_option_for_acme_renewals_lets_no_device_order_through(app, ca, client, authority, key, device):
    """The same device, account and key again, its certificate near its end: still held."""
    from models.policy import CertificatePolicy
    from tests.test_protocol_approval_acme_renewal import age
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    assert client.finalize(order, device_csr(key)).get_json()['status'] == 'valid'
    age(app, order.headers['Location'].rsplit('/', 1)[-1])
    with approval_policy(app, ca['id'], 'devices need approval') as policy_id:
        with app.app_context():
            db.session.get(CertificatePolicy, policy_id).acme_renewal_without_approval = True
            db.session.commit()
        again, _answer = client.attested_order(authority, key, device[0], serial=device[0])
        assert client.finalize(again, device_csr(key)).get_json()['status'] == 'processing'


@pytest.mark.parametrize('change, kind', [('key', 'badCSR'), ('name', 'unauthorized'), ('disable', 'rejectedIdentifier')])
def test_an_approval_judges_the_order_again(app, ca, auth_client, client, authority, key, device, change, kind):
    order, _answer = client.attested_order(authority, key, device[0], serial=device[0])
    with approval_policy(app, ca['id'], 'devices need approval') as policy_id:
        assert client.finalize(order, device_csr(key)).get_json()['status'] == 'processing'
        (approval_id, _status, _data, _cert), = requests_of(app, policy_id)
        before = _certificates(app)
        with app.app_context():
            if change == 'key':
                _order_row(order).authorizations[0].attested_key_sha256 = '0' * 64
            elif change == 'name':
                db.session.get(AcmeDevice, device[1]).name = 'mallory iphone'
            else:
                db.session.get(AcmeDevice, device[1]).enabled = False
            db.session.commit()
        answer = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert not ((answer.get_json().get('data') or {}).get('certificate_issued')), answer.get_json()
        assert _certificates(app) == before
    _invalid_order(client, order, kind)

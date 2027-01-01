"""What anyone may send without signing in costs a bounded time, and the answer says why it is refused."""
import base64
import hashlib
import io
import secrets
from datetime import timedelta

import pytest
from asn1crypto import ocsp as asn1_ocsp
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509 import ocsp

import api.ocsp_routes as ocsp_routes
from api.acme.routing_problems import MAX_BODY_BYTES
from models import CA, User, db
from security import password_policy
from security.password_policy import MAX_PASSWORD_CHARS, PasswordPolicy, validate_password
from services.acme.account_requests import MAX_CONTACT_CHARS, MAX_CONTACTS
from tests.test_acme_account_requests import _SLUG, _key, _post, _type, slug_endpoint  # noqa: F401
from tests.test_ocsp_service import _build_asn1_request
from utils.datetime_utils import utc_now

CHUNKED = {'environ_overrides': {'wsgi.input_terminated': True}}


# ---- OCSP ---------------------------------------------------------------------------------

@pytest.fixture(scope='module')
def issuers(app, create_ca, drop_new_cas_and_certificates):
    """The certificates of two CAs of this server that answer over OCSP."""
    ids = [create_ca(cn=f'OCSP bounds {secrets.token_hex(4)}')['id'] for _ in range(2)]
    with app.app_context():
        CA.query.filter(CA.id.in_(ids)).update({'ocsp_enabled': True})
        db.session.commit()
        return [x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, i).crt)) for i in ids]


def _cert_id(issuer, serial, algorithm=None):
    one = ocsp.OCSPRequestBuilder().add_certificate_by_hash(
        *_hashes(issuer, algorithm or hashes.SHA1()), serial, algorithm or hashes.SHA1()).build()
    return asn1_ocsp.OCSPRequest.load(one.public_bytes(serialization.Encoding.DER))[
        'tbs_request']['request_list'][0]['req_cert']


def _hashes(issuer, algorithm):
    found = []
    for content in (issuer.subject.public_bytes(serialization.Encoding.DER),
                    ocsp_routes._subject_public_key_bits(issuer)):
        digest = hashes.Hash(algorithm)
        digest.update(content)
        found.append(digest.finalize())
    return found


def _ask(client, cert_ids):
    r = client.post('/ocsp', data=_build_asn1_request(cert_ids), content_type='application/ocsp-request')
    return ocsp.load_der_ocsp_response(r.data)


@pytest.fixture
def searches(monkeypatch):
    seen, real = [], ocsp_routes._find_ca_by_issuer_hash
    monkeypatch.setattr(ocsp_routes, '_find_ca_by_issuer_hash', lambda *a: seen.append(a) or real(*a))
    return seen


def test_an_ocsp_request_takes_a_bounded_number_of_certificates(client, issuers, searches):
    answer = _ask(client, [_cert_id(issuers[0], n + 1) for n in range(ocsp_routes.MAX_CERT_IDS)])
    assert answer.response_status == ocsp.OCSPResponseStatus.SUCCESSFUL
    assert [single.serial_number for single in answer.responses] == list(range(1, ocsp_routes.MAX_CERT_IDS + 1))
    assert len(searches) == 1
    searches.clear()
    refused = _ask(client, [_cert_id(issuers[0], n + 1) for n in range(ocsp_routes.MAX_CERT_IDS + 1)])
    assert refused.response_status == ocsp.OCSPResponseStatus.MALFORMED_REQUEST and not searches


def test_each_issuer_of_an_ocsp_request_is_searched_once(client, issuers, searches):
    mixed = [_cert_id(issuers[0], n + 1, (hashes.SHA1(), hashes.SHA256())[n % 2]) for n in range(6)]
    assert _ask(client, mixed).response_status == ocsp.OCSPResponseStatus.SUCCESSFUL
    assert len(searches) == 2


def test_an_ocsp_request_for_two_cas_stops_at_the_second(client, issuers, searches):
    ids = [_cert_id(issuers[0], 1), _cert_id(issuers[1], 1), _cert_id(issuers[0], 1, hashes.SHA256())]
    assert _ask(client, ids).response_status == ocsp.OCSPResponseStatus.UNAUTHORIZED
    assert len(searches) == 2


# ---- Passwords ----------------------------------------------------------------------------

def test_the_strength_of_a_password_too_long_is_not_computed(client, monkeypatch):
    def send(password):
        return client.post('/api/v2/users/password-strength', json={'password': password})
    assert send('Ab1!' * (MAX_PASSWORD_CHARS // 4)).status_code == 200
    assert send(None).get_json()['data']['score'] == 0
    for refused in ('a' * (MAX_PASSWORD_CHARS + 1), ['a'] * 9):
        r = send(refused)
        assert r.status_code == 400 and str(MAX_PASSWORD_CHARS) in r.get_json()['message']


def test_a_password_over_the_limit_of_the_policy_is_read_no_further(monkeypatch):
    read = []
    monkeypatch.setattr(password_policy, '_has_repeated_chars', lambda *a: read.append(a) or False)
    policy = PasswordPolicy(max_length=20)
    valid, errors = validate_password('aaaa' * 6, policy)
    assert not valid and [e['key'] for e in errors] == ['password_policy.maxLength'] and not read
    assert validate_password('Xk9!' * 5, policy) == (True, []) and read


@pytest.fixture
def reset_token(app):
    token, name = secrets.token_hex(16), f'reset-{secrets.token_hex(4)}'
    with app.app_context():
        user = User(username=name, email=f'{name}@example.test', role='viewer', active=True,
                    password_reset_token=hashlib.sha256(token.encode()).hexdigest(),
                    password_reset_expires=utc_now() + timedelta(hours=1))
        user.set_password('Unused-Passw0rd!')
        db.session.add(user)
        db.session.commit()
    yield token
    with app.app_context():
        User.query.filter_by(username=name).delete()
        db.session.commit()


def test_the_new_password_is_read_only_for_a_valid_reset_token(client, reset_token, monkeypatch):
    from api.v2 import auth
    read, real = [], auth.validate_password
    monkeypatch.setattr(auth, 'validate_password', lambda p: read.append(p) or real(p))

    def send(token, password):
        return client.post('/api/v2/auth/reset-password', json={'token': token, 'password': password})
    r = send('unknown', 'short')
    assert r.status_code == 400 and 'token' in r.get_json()['message'] and not read
    assert send(reset_token, 'short').status_code == 400 and read == ['short']
    assert send(reset_token, 'Kept-Passw0rd!7').status_code == 200  # the refusal left the token valid


# ---- ACME ---------------------------------------------------------------------------------

PROXY = f'/acme/proxy/{_SLUG}/new-account'


def _too_large(r):
    assert r.status_code == 413 and r.mimetype == 'application/problem+json', r.data[:200]
    assert _type(r) == 'malformed' and r.headers['Replay-Nonce'] and 'rel="index"' in r.headers['Link']


@pytest.mark.parametrize('announced', [True, False], ids=['Content-Length', 'chunks'])
@pytest.mark.parametrize('path', ['/acme/new-account', PROXY])
def test_the_body_of_an_acme_request_is_bounded(client, slug_endpoint, path, announced):  # noqa: F811
    def send(size):
        body = b'{"payload": "' + b'a' * (size - 15) + b'"}'
        given = {'data': body} if announced else {'input_stream': io.BytesIO(body), **CHUNKED}
        return client.post(path, content_type='application/jose+json', **given)
    _too_large(send(MAX_BODY_BYTES + 1))
    assert send(MAX_BODY_BYTES).status_code == 400  # read, and not a JWS


@pytest.mark.parametrize('path', ['/acme/new-account', PROXY])
def test_an_acme_body_over_the_limit_of_the_server_is_a_problem_document(
        app, client, slug_endpoint, monkeypatch, path):  # noqa: F811
    monkeypatch.setitem(app.config, 'MAX_CONTENT_LENGTH', 1000)
    _too_large(client.post(path, data=b'a' * 1001, content_type='application/jose+json'))


def test_a_413_raised_outside_the_acme_hook_is_a_problem_document(app, client, monkeypatch):
    """Whatever reads the body first, the answer under /acme/ has one shape."""
    from werkzeug.exceptions import RequestEntityTooLarge

    from api.acme import acme_api

    def read_too_much():
        raise RequestEntityTooLarge()
    hooks = app.before_request_funcs[acme_api.acme_bp.name]
    monkeypatch.setitem(app.before_request_funcs, acme_api.acme_bp.name, [read_too_much, *hooks])
    _too_large(client.post('/acme/new-account', data=b'{}', content_type='application/jose+json'))


@pytest.mark.parametrize('contact,kind', [
    ([f'mailto:a{n}@example.test' for n in range(MAX_CONTACTS + 1)], 'malformed'),
    (['mailto:' + 'a' * MAX_CONTACT_CHARS + '@example.test'], 'invalidContact')], ids=['many', 'long'])
@pytest.mark.parametrize('path', ['/acme/new-account', PROXY])
def test_the_contacts_of_an_acme_account_are_bounded(client, slug_endpoint, path, contact, kind):  # noqa: F811
    key, jwk = _key()
    refused = _post(client, path, {'termsOfServiceAgreed': True, 'contact': contact}, key, jwk=jwk)
    assert refused.status_code == 400 and _type(refused) == kind, refused.data
    fits = [f'mailto:a{n}@example.test' for n in range(MAX_CONTACTS - 1)]
    fits.append('mailto:' + 'a' * (MAX_CONTACT_CHARS - 20) + '@example.test')
    assert len(fits) == MAX_CONTACTS and len(fits[-1]) == MAX_CONTACT_CHARS
    created = _post(client, path, {'termsOfServiceAgreed': True, 'contact': fits}, key, jwk=jwk)
    assert created.status_code == 201 and created.get_json()['contact'] == fits, created.data


# ---- SSH host agent -----------------------------------------------------------------------

@pytest.mark.parametrize('path', ['/ssh/enroll/none', '/ssh/renew/none'])
def test_the_body_of_an_ssh_host_is_bounded_without_its_length(client, path):
    from api.ssh_host_agent import MAX_BODY

    def send(size):
        body = b'{"token": "' + b'a' * (size - 13) + b'"}'
        return client.post(path, input_stream=io.BytesIO(body), content_type='application/json', **CHUNKED)
    refused = send(MAX_BODY + 1)
    assert refused.status_code == 413 and refused.get_json()['error'] == 'request too large'
    assert send(MAX_BODY).status_code not in (413, 500)

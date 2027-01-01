"""ACME accounts with an ML-DSA key (RFC 9964) on UCM's server, through its routes: the whole
life of an account and of its certificate, key changes, and everything that must be refused."""
import base64
import hashlib
import hmac
import json
import uuid
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from api.acme.routing_problems import MAX_BODY_BYTES
from models import CA, Certificate, db
from models.acme_models import AcmeAccount, AcmeEabCredential, AcmeOrder
from services.acme.acme_service import AcmeService
from tests.acme_jose_support import ERROR, MLDSA, AccountKey, AcmeCaller, b64json, b64u
from tests.leak_marks import with_fixtures
from utils import key_algorithms

pytestmark = with_fixtures(pytest.mark.skipif(not key_algorithms.mldsa_supported(),
                                              reason='this build has no ML-DSA'),
                           'drop_new_cas_and_certificates')


@pytest.fixture(scope='module')
def issuing_ca(create_ca):
    return create_ca(cn='ACME ML-DSA accounts')


@pytest.fixture
def issues(app, monkeypatch, issuing_ca):
    """Finalize signs with the module's CA, and CAA allows it."""
    from utils import caa_checker
    with app.app_context():
        refid = db.session.get(CA, issuing_ca['id']).refid
    monkeypatch.setattr(caa_checker, 'check_caa_for_domains', lambda *a, **k: (True, 'allowed'))
    monkeypatch.setattr(AcmeService, '_resolve_ca_for_domains', lambda self, _domains: refid)


@pytest.fixture
def web(monkeypatch):
    """The web server of the ACME client: {token: body}, and the URLs it was asked."""
    from services.acme.mixins import challenge as checks
    from utils import ssrf_protection
    served = SimpleNamespace(files={}, asked=[])

    def fetch(url, *_a, **_k):
        served.asked.append(url)
        return SimpleNamespace(text=served.files[url.rsplit('/', 1)[1]], raise_for_status=lambda: None)
    monkeypatch.setattr(ssrf_protection, 'validate_url_not_cloud_metadata', lambda *a, **k: None)
    monkeypatch.setattr(ssrf_protection, 'validated_addresses', lambda *a, **k: ('h', ['192.0.2.1']))
    monkeypatch.setattr(checks, 'fetch_following_redirects', fetch)
    return served


@pytest.fixture
def caller(client):
    def make(alg, register=True):
        who = AcmeCaller(client, AccountKey(alg))
        if register:
            assert who.register().status_code == 201
        return who
    return make


def _csr(domain, key=None):
    key = key or ec.generate_private_key(ec.SECP256R1())
    digest = hashes.SHA256() if isinstance(key, ec.EllipticCurvePrivateKey) else None
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, domain)]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain)]), critical=False)
           .sign(key, digest))
    return b64u(csr.public_bytes(serialization.Encoding.DER))


def _prove_by_http01(who, web, authz_url):
    authz = who.post(authz_url, None).get_json()
    challenge = next(c for c in authz['challenges'] if c['type'] == 'http-01')
    web.files[challenge['token']] = f"{challenge['token']}.{who.key.thumbprint}"
    r = who.post(challenge['url'], {})
    assert r.status_code == 200 and r.get_json()['status'] == 'valid', r.get_json()


def _issue(who, web, domain, key=None):
    """(leaf certificate, order JSON) obtained from newOrder to download."""
    r = who.post('/acme/new-order', {'identifiers': [{'type': 'dns', 'value': domain}]})
    assert r.status_code == 201, r.get_json()
    order, order_url = r.get_json(), r.headers['Location']
    _prove_by_http01(who, web, order['authorizations'][0])
    assert who.post(order_url, None).get_json()['status'] == 'ready'
    r = who.post(order['finalize'], {'csr': _csr(domain, key)})
    assert r.status_code == 200 and r.get_json()['status'] == 'valid', r.get_json()
    r = who.post(r.get_json()['certificate'], None)
    assert r.status_code == 200, r.get_json()
    return x509.load_pem_x509_certificates(r.data)[0], r


def _problem(response, kind, status=400):
    body = response.get_json()
    assert (response.status_code, body['type']) == (status, ERROR + kind), body
    return body


# -- the life of an account ------------------------------------------------------

@pytest.mark.parametrize('alg', MLDSA)
def test_account_order_challenge_certificate_update_deactivation(app, caller, issues, web, auth_client, alg):
    who = caller(alg)
    domain = f'{alg.lower()}.accounts.example.com'
    leaf, _ = _issue(who, web, domain)
    assert leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
        x509.DNSName) == [domain]
    assert len(web.asked) == 1 and web.asked[0].startswith(f'http://{domain}/')

    account_id = who.kid.rsplit('/', 1)[1]
    shown = auth_client.get(f'/api/v2/acme/accounts/{account_id}').get_json()['data']
    assert (shown['key_type'], shown['jwk_thumbprint']) == (alg, who.key.thumbprint)

    found = who.post('/acme/new-account', {'onlyReturnExisting': True}, jwk=who.key.jwk)
    assert found.status_code == 200 and found.headers['Location'] == who.kid
    r = who.post(who.kid, {'contact': ['mailto:pq@example.com']})
    assert r.status_code == 200 and r.get_json()['contact'] == ['mailto:pq@example.com']

    assert who.post(who.kid, {'status': 'deactivated'}).get_json()['status'] == 'deactivated'
    _problem(who.post('/acme/new-order', {'identifiers': [{'type': 'dns', 'value': domain}]}), 'unauthorized', 401)


def test_only_return_existing_finds_no_other_key(caller):
    who = caller('ML-DSA-44', register=False)
    _problem(who.post('/acme/new-account', {'onlyReturnExisting': True}), 'accountDoesNotExist')


def test_the_members_a_client_adds_do_not_make_another_account(caller):
    who = caller('ML-DSA-44')
    again = who.post('/acme/new-account', {}, jwk={**who.key.jwk, 'kid': 'mine', 'use': 'sig'})
    assert again.status_code == 200 and again.headers['Location'] == who.kid


# -- external account binding ------------------------------------------------------

@pytest.fixture
def eab_credential(app):
    kid = f'eab-{uuid.uuid4().hex[:10]}'
    with app.app_context():
        db.session.add(AcmeEabCredential(kid=kid, hmac_key_b64=b64u(b'eab-secret-of-32-bytes-for-tests'),
                                         status='active'))
        db.session.commit()
    yield kid
    with app.app_context():
        AcmeEabCredential.query.filter_by(kid=kid).delete()
        db.session.commit()


def _binding(kid, jwk):
    protected, payload = b64json({'alg': 'HS256', 'kid': kid,
                                  'url': 'http://localhost/acme/new-account'}), b64json(jwk)
    mac = hmac.digest(b'eab-secret-of-32-bytes-for-tests', f'{protected}.{payload}'.encode(), hashlib.sha256)
    return {'protected': protected, 'payload': payload, 'signature': b64u(mac)}


@pytest.mark.parametrize('alg', MLDSA)
def test_eab_binds_an_mldsa_key_and_no_other(app, caller, eab_credential, alg):
    who = caller(alg, register=False)
    other = AccountKey(alg)
    body = _problem(who.register(externalAccountBinding=_binding(eab_credential, other.jwk)), 'malformed')
    assert 'does not match account key' in body['detail']
    assert who.register(externalAccountBinding=_binding(eab_credential, who.key.jwk)).status_code == 201
    with app.app_context():
        used = AcmeEabCredential.query.filter_by(kid=eab_credential).one()
        assert used.used_by_account_id == who.kid.rsplit('/', 1)[1]


# -- key change --------------------------------------------------------------------

def _change_key(who, new, *, inner_sign=None, **inner_header):
    inner = new.jws({'account': who.kid, 'oldKey': who.key.jwk}, sign=inner_sign,
                    **{'jwk': new.jwk, 'url': 'http://localhost/acme/key-change', **inner_header})
    return who.post('/acme/key-change', inner)


def test_key_change_to_mldsa_between_sizes_and_back(app, caller):
    who = caller('ES256')
    for alg in ('ML-DSA-44', 'ML-DSA-87', 'ES256'):
        old, new = who.key, AccountKey(alg)
        r = _change_key(who, new)
        assert r.status_code == 200, (alg, r.get_json())
        assert who.post(who.kid, None, key=old).status_code == 400
        who.key = new
        assert who.post(who.kid, None).status_code == 200
        with app.app_context():
            row = AcmeAccount.query.filter_by(account_id=who.kid.rsplit('/', 1)[1]).one()
            assert (json.loads(row.jwk), row.jwk_thumbprint) == (new.jwk, new.thumbprint)


def test_key_change_to_the_key_of_another_account_is_a_conflict(caller):
    who, other = caller('ML-DSA-44'), caller('ML-DSA-44')
    r = _change_key(who, other.key)
    assert r.status_code == 409 and r.headers['Location'] == other.kid
    assert who.post(who.kid, None).status_code == 200


def test_key_change_not_signed_by_the_new_key_is_refused(caller):
    who, new = caller('ES256'), AccountKey('ML-DSA-44')
    _problem(_change_key(who, new, inner_sign=AccountKey('ML-DSA-44').sign), 'malformed')
    assert who.post(who.kid, None).status_code == 200


# -- revocation by the key of the certificate -------------------------------------------

@pytest.mark.parametrize('alg', MLDSA)
def test_the_certificate_key_revokes_it_and_another_does_not(app, caller, issues, web, alg):
    who, leaf_key = caller('ES256'), AccountKey(alg)
    leaf, _ = _issue(who, web, f'revoke-{alg.lower()}.accounts.example.com', leaf_key.key)
    payload = {'certificate': b64u(leaf.public_bytes(serialization.Encoding.DER))}

    def revoked():
        with app.app_context():
            order = AcmeOrder.query.filter_by(account_id=who.kid.rsplit('/', 1)[1]).one()
            return bool(db.session.get(Certificate, order.certificate_id).revoked)
    stranger = AccountKey(alg)
    body = _problem(who.post('/acme/revoke-cert', payload, key=stranger, jwk=stranger.jwk), 'unauthorized', 403)
    # This key could have signed the request: nothing sends its holder to the ordering account
    assert body['detail'] == 'Not authorized to revoke this certificate'
    assert not revoked()
    assert who.post('/acme/revoke-cert', payload, key=leaf_key, jwk=leaf_key.jwk).status_code == 200
    assert revoked()


# -- what is refused ---------------------------------------------------------------------

def _without(jwk, member):
    return {k: v for k, v in jwk.items() if k != member}


BAD_JWKS = {
    'alg missing': lambda k: _without(k.jwk, 'alg'),
    'alg unknown': lambda k: {**k.jwk, 'alg': 'ML-DSA-99'},
    'alg of an EC key': lambda k: {**k.jwk, 'alg': 'ES256'},
    'alg a list': lambda k: {**k.jwk, 'alg': ['ML-DSA-44']},
    'pub missing': lambda k: _without(k.jwk, 'pub'),
    'pub a number': lambda k: {**k.jwk, 'pub': 5},
    'pub not base64url': lambda k: {**k.jwk, 'pub': '+/' + k.jwk['pub'][2:]},
    'pub padded': lambda k: {**k.jwk, 'pub': k.jwk['pub'] + '=='},
    'pub with stray bits': lambda k: {**k.jwk, 'pub': k.jwk['pub'][:-1] + chr(ord(k.jwk['pub'][-1]) + 1)},
    'pub too short': lambda k: {**k.jwk, 'pub': b64u(k.key.public_key().public_bytes_raw()[:-1])},
    'pub too long': lambda k: {**k.jwk, 'pub': b64u(k.key.public_key().public_bytes_raw() + b'\0')},
    'pub empty': lambda k: {**k.jwk, 'pub': ''},
    'priv present': lambda k: {**k.jwk, 'priv': b64u(k.key.private_bytes_raw())},
}


@pytest.mark.parametrize('case', BAD_JWKS)
def test_a_bad_akp_key_is_a_bad_public_key(app, caller, caplog, case):
    """Refused as an account and as a new key; neither kept, logged nor sent back."""
    who = caller('ML-DSA-44', register=False)
    jwk = BAD_JWKS[case](who.key)
    with app.app_context():
        before = AcmeAccount.query.count()
    answers = [who.post('/acme/new-account', {'termsOfServiceAgreed': True}, jwk=jwk)]
    holder = caller('ES256')
    with caplog.at_level('DEBUG'):
        answers.append(_change_key(holder, who.key, jwk=jwk))
    for r in answers:
        text = r.get_data(as_text=True)
        _problem(r, 'badPublicKey')
        for member in ('pub', 'priv'):
            value = jwk.get(member)
            if isinstance(value, str) and value:
                assert value[:30] not in text and value[:30] not in caplog.text
    with app.app_context():
        assert AcmeAccount.query.count() == before + 1  # the holder's own
    assert holder.post(holder.kid, None).status_code == 200


def test_stray_bits_case_really_decodes_to_the_same_key(caller):
    """The case above is the one a lenient decoder takes: two thumbprints for one key."""
    key = AccountKey('ML-DSA-44')
    altered = BAD_JWKS['pub with stray bits'](key)['pub']
    pad = '=' * (-len(altered) % 4)
    assert altered != key.jwk['pub']
    assert base64.urlsafe_b64decode(altered + pad) == key.key.public_key().public_bytes_raw()


@pytest.mark.parametrize('key_alg, header_alg', [
    ('ML-DSA-44', 'ML-DSA-65'), ('ML-DSA-87', 'ML-DSA-44'), ('ML-DSA-44', 'ES256'), ('ML-DSA-44', 'RS256'),
    ('ES256', 'ML-DSA-44'), ('RS256', 'ML-DSA-44'), ('ES256', 'RS256'), ('RS256', 'ES256')])
def test_the_header_names_the_algorithm_of_the_key(caller, key_alg, header_alg):
    """With the key in the request, then with the account's own key."""
    who = caller(key_alg, register=False)
    refusals = [who.post('/acme/new-account', {}, alg=header_alg, jwk=who.key.jwk)]
    who.register()
    refusals.append(who.post(who.kid, None, alg=header_alg))
    for r in refusals:
        assert f"does not match algorithm '{header_alg}'" in _problem(r, 'malformed')['detail']
    assert who.post(who.kid, None).status_code == 200



@pytest.mark.parametrize('alg', MLDSA)
@pytest.mark.parametrize('case', ['truncated', 'modified', 'empty', 'another context', 'another key'])
def test_a_wrong_signature_is_refused(caller, alg, case):
    who = caller(alg)
    sign = {'truncated': lambda data: who.key.sign(data)[:-1],
            'modified': lambda data: (lambda s: bytes([s[0] ^ 1]) + s[1:])(who.key.sign(data)),
            'empty': lambda data: b'',
            'another context': lambda data: who.key.sign(data, b'acme'),
            'another key': AccountKey(alg).sign}[case]
    path = who.kid.removeprefix('http://localhost')
    jws = who.key.jws(None, sign=sign, kid=who.kid, nonce=who.nonce(), url=who.kid)
    assert 'Signature verification failed' in _problem(who.send(path, jws), 'malformed')['detail']


REFUSED_ALGS = ['HS256', 'none', 'PS256', 'ML-DSA-99', '', 5, None, ['ES256'], {'a': 1}, 'x' * 5000]
ALL = ['RS256', 'RS384', 'RS512', 'ES256', 'ES384', 'ES512', *MLDSA]


@pytest.mark.parametrize('alg', REFUSED_ALGS, ids=lambda a: str(a)[:12])
@pytest.mark.parametrize('where', ['server', 'proxy', 'key-change'])
def test_an_algorithm_ucm_does_not_take_is_told_with_those_it_takes(client, caller, where, alg):
    """RFC 8555 §6.2, for the request and for the inner JWS of a key change."""
    if where == 'key-change':
        r = _change_key(caller('ES256'), AccountKey('ES256'), alg=alg)
    else:
        root = '/acme' if where == 'server' else '/acme/proxy'
        who = AcmeCaller(client, AccountKey('ES256'), root)
        r = who.post(f'{root}/new-account', {}, alg=alg, jwk=who.key.jwk)
    body = _problem(r, 'badSignatureAlgorithm')
    assert body['algorithms'] == ALL
    assert len(body['detail']) < 200


def test_an_inner_header_that_is_no_object_is_malformed(caller):
    who = caller('ES256')
    inner = {**AccountKey('ES256').jws({}), 'protected': b64json(['ES256'])}
    _problem(who.post('/acme/key-change', inner), 'malformed')


def test_an_eab_algorithm_stays_malformed(caller, eab_credential):
    who = caller('ML-DSA-44', register=False)
    binding = _binding(eab_credential, who.key.jwk)
    binding['protected'] = b64json({'alg': 'ES256', 'kid': eab_credential,
                                    'url': 'http://localhost/acme/new-account'})
    assert 'algorithms' not in _problem(who.register(externalAccountBinding=binding), 'malformed')


# -- builds and modules without ML-DSA ------------------------------------------------------

@pytest.fixture
def no_mldsa_build(monkeypatch):
    monkeypatch.setattr(key_algorithms, 'mldsa_supported', lambda: False)
    key_algorithms._load()
    yield
    monkeypatch.undo()
    key_algorithms._load()


@pytest.fixture
def fips(monkeypatch):
    import fips_mode

    def mode(*approved):
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
        monkeypatch.setattr(fips_mode, 'module_approves', lambda alg: alg in approved)
    return mode


def _refuses_mldsa(who, listed):
    body = _problem(who.post('/acme/new-account', {}, jwk=who.key.jwk), 'badSignatureAlgorithm')
    assert body['algorithms'] == listed


def test_a_build_without_mldsa_does_not_offer_it(caller, no_mldsa_build):
    _refuses_mldsa(caller('ML-DSA-44', register=False), ALL[:6])


def test_fips_takes_only_what_the_module_approves(caller, fips, auth_client):
    held, fresh = caller('ML-DSA-44'), caller('ML-DSA-65', register=False)
    fips('ML-DSA-65')
    # Refused for a new account and for one registered before the mode, alike
    _refuses_mldsa(caller('ML-DSA-44', register=False), [*ALL[:6], 'ML-DSA-65'])
    _problem(held.post(held.kid, None), 'badSignatureAlgorithm')
    _problem(_change_key(caller('ES256'), AccountKey('ML-DSA-44')), 'badSignatureAlgorithm')
    assert fresh.register().status_code == 201
    shown = auth_client.get(f"/api/v2/acme/accounts/{held.kid.rsplit('/', 1)[1]}").get_json()['data']
    assert shown['key_type'] == 'ML-DSA-44'


def test_fips_without_mldsa_still_serves_ec(caller, fips):
    fips()
    _refuses_mldsa(caller('ML-DSA-87', register=False), ALL[:6])
    assert caller('ES256').kid


# -- accounts the administrator creates ---------------------------------------------------------

@pytest.mark.parametrize('alg', MLDSA)
def test_an_administrator_creates_an_mldsa_account(app, client, auth_client, alg):
    from models import SystemConfig
    from security.encryption import decrypt_text
    r = auth_client.post('/api/v2/acme/accounts', json={
        'email': f'{uuid.uuid4().hex[:8]}@example.test', 'key_type': alg, 'agree_tos': True})
    assert r.status_code == 200, r.get_json()
    account_id = r.get_json()['data']['account_id']
    with app.app_context():
        pem = SystemConfig.query.filter_by(key=f'acme.account.{account_id}.private_key').one().value
        key = serialization.load_pem_private_key(decrypt_text(pem).encode(), None)
    who = AcmeCaller(client, AccountKey(alg, key))
    who.kid = f'http://localhost/acme/acct/{account_id}'
    assert who.post(who.kid, None).status_code == 200
    listed = auth_client.get('/api/v2/acme/accounts').get_json()['data']
    assert next(a['key_type'] for a in listed if a['account_id'] == account_id) == alg


@pytest.mark.parametrize('change', [{'x': 'AKP', 'alg': ['a']}, {'alg': {'kty': 'AKP'}}, {'crv': ['P-256']}])
def test_a_strange_member_never_breaks_the_list_of_accounts(client, auth_client, change):
    key = AccountKey('RS256')
    r = AcmeCaller(client, key).post('/acme/new-account', {'termsOfServiceAgreed': True}, jwk={**key.jwk, **change})
    assert r.status_code == 201, r.get_json()
    account_id = r.headers['Location'].rsplit('/', 1)[1]
    r = auth_client.get('/api/v2/acme/accounts?per_page=100')
    assert r.status_code == 200
    assert {a['account_id']: a['key_type'] for a in r.get_json()['data']}[account_id] == 'RSA-2048'


@pytest.mark.parametrize('text', ['{"kty": "AKP"', '["AKP"]', '"AKP"', 'null', '{"kty": "AKP"}',
                                  '{"kty": "AKP", "alg": ["ML-DSA-44"]}', '{"kty": "AKP", "alg": {}}',
                                  '{"kty": ["RSA"]}', '{"kty": "RSA", "n": 5}', '{"kty": "EC", "crv": ["P-256"]}'])
def test_an_unreadable_stored_key_has_no_name(text):
    from api.v2.acme.accounts import _jwk_key_label
    assert _jwk_key_label(text) is None


def _offered(auth_client):
    return auth_client.get('/api/v2/acme/settings').get_json()['data']['account_key_types']


def _makes(auth_client, key_type):
    r = auth_client.post('/api/v2/acme/accounts', json={
        'email': f'{uuid.uuid4().hex[:8]}@example.test', 'key_type': key_type, 'agree_tos': True})
    assert r.status_code in (200, 400), r.get_json()
    return r.status_code == 200, r.get_json().get('message')


CLASSICAL = ['RSA-2048', 'RSA-4096', 'EC-P256', 'EC-P384']


@pytest.mark.parametrize('approved, offered', [
    (None, [*CLASSICAL, *MLDSA]), (('ML-DSA-65',), [*CLASSICAL, 'ML-DSA-65']), ((), CLASSICAL)],
    ids=['no FIPS mode', 'a module that approves one', 'a module that approves none'])
def test_the_settings_offer_exactly_what_the_route_makes(auth_client, fips, approved, offered):
    if approved is not None:
        fips(*approved)
    assert _offered(auth_client) == offered
    made = [k for k in [*CLASSICAL, *MLDSA, 'EC-BP256', 'EC-P521'] if _makes(auth_client, k)[0]]
    assert made == offered
    # The refusal of an unknown type names the same ones
    assert _makes(auth_client, 'nope')[1] == f"Key type must be one of: {', '.join(offered)}"


def test_a_build_without_mldsa_offers_and_makes_none(auth_client, no_mldsa_build):
    assert _offered(auth_client) == CLASSICAL
    assert not _makes(auth_client, 'ML-DSA-44')[0]


def test_the_list_is_shown_and_never_saved(auth_client):
    r = auth_client.patch('/api/v2/acme/settings', json={'account_key_types': ['EC-P256']})
    assert r.status_code == 200, r.get_json()
    assert _offered(auth_client) == [*CLASSICAL, *MLDSA]


def test_fips_refuses_to_create_one_the_module_does_not_approve(auth_client, fips):
    fips()
    r = auth_client.post('/api/v2/acme/accounts', json={
        'email': f'{uuid.uuid4().hex[:8]}@example.test', 'key_type': 'ML-DSA-44', 'agree_tos': True})
    assert r.status_code == 400 and 'not available in FIPS mode' in r.get_json()['message']


# -- request sizes ---------------------------------------------------------------------------------

def test_the_largest_mldsa_87_requests_fit(caller, issues, web, record_property):
    """key-change from 87 to 87 carries two keys and two signatures; finalize an ML-DSA-87 CSR."""
    who, new = caller('ML-DSA-87'), AccountKey('ML-DSA-87')
    inner = new.jws({'account': who.kid, 'oldKey': who.key.jwk}, jwk=new.jwk,
                    url='http://localhost/acme/key-change')
    change = who.signed('/acme/key-change', inner)
    assert who.send('/acme/key-change', change).status_code == 200
    who.key = new
    domain = 'largest.accounts.example.com'
    r = who.post('/acme/new-order', {'identifiers': [{'type': 'dns', 'value': domain}]})
    order = r.get_json()
    _prove_by_http01(who, web, order['authorizations'][0])
    path = order['finalize'].removeprefix('http://localhost')
    finalize = who.signed(path, {'csr': _csr(domain, AccountKey('ML-DSA-87').key)})
    assert who.send(path, finalize).get_json()['status'] == 'valid'
    sizes = {'key-change': len(json.dumps(change)), 'finalize': len(json.dumps(finalize))}
    print('ML-DSA-87 request sizes:', sizes)
    assert max(sizes.values()) < MAX_BODY_BYTES / 4, sizes

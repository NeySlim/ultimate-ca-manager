"""A key presented with any private member is badPublicKey wherever a JWS is read (RFC 8555 §6.2 and
§7.6, RFC 7518 §6.2.2 and §6.3.2), and nothing of it is kept; an account stored with one before that
rule still works. A key change whose inner payload is
not what RFC 8555 §7.3.5 asks is malformed."""
import hashlib
import hmac
import json
import uuid

import pytest

from models import db
from models.acme_models import AcmeAccount, AcmeEabCredential
from tests.acme_jose_support import ERROR, AccountKey, AcmeCaller, b64json, b64u
from utils import key_algorithms

needs_mldsa = pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')

KEY_CHANGE = '/acme/key-change'
PATHS = ['/acme/new-account', '/acme/revoke-cert', KEY_CHANGE, '/acme/proxy/new-account', '/acme/proxy/revoke-cert']
# What a key may carry of its private part without 'd', and a value no other part of a request holds
SECRET = b64u(b'a private member, not to be seen')
WITHOUT_D = {**{name: SECRET for name in ('p', 'q', 'dp', 'dq', 'qi')}, 'oth': [{'r': SECRET, 'd': SECRET, 't': SECRET}]}
URL = f'http://localhost{KEY_CHANGE}'


def _uint(value):
    return b64u(value.to_bytes((value.bit_length() + 7) // 8, 'big'))


def _private_members(key):
    numbers = key.key.private_numbers()
    if key.alg == 'RS256':
        return {name: _uint(getattr(numbers, field)) for name, field in (
            ('d', 'd'), ('p', 'p'), ('q', 'q'), ('dp', 'dmp1'), ('dq', 'dmq1'), ('qi', 'iqmp'))}
    return {'d': b64u(numbers.private_value.to_bytes(32, 'big'))}


@pytest.fixture
def account(client):
    who = AcmeCaller(client, AccountKey('ES256'))
    assert who.register().status_code == 201
    return who


def _inner(who, key, payload=None, **header):
    payload = {'account': who.kid, 'oldKey': who.key.jwk} if payload is None else payload
    return key.jws(payload, **{'jwk': key.jwk, 'url': URL, **header})


def _sent(who, path, key, jwk):
    if path == KEY_CHANGE:
        return who.post(path, _inner(who, key, jwk=jwk))
    return who.post(path, {'termsOfServiceAgreed': True, 'certificate': 'AA'}, key=key, jwk=jwk)


@pytest.mark.parametrize('path', PATHS)
@pytest.mark.parametrize('alg', ['RS256', 'ES256'])
def test_a_private_key_is_no_account_key(app, account, caplog, path, alg):
    key = AccountKey(alg)
    private = _private_members(key)
    with app.app_context():
        before = [(a.account_id, a.jwk) for a in AcmeAccount.query.order_by(AcmeAccount.id)]
    caplog.clear()
    for members in (private, {'d': private['d']}, {**private, 'oth': []}, {'d': None}):
        r = _sent(account, path, key, {**key.jwk, **members})
        assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}badPublicKey'), r.get_json()
        assert "must not carry 'd'" in r.get_json()['detail']
        assert not any(value in r.get_data(as_text=True) for value in private.values())
    assert not any(value in caplog.text for value in private.values())
    with app.app_context():
        assert [(a.account_id, a.jwk) for a in AcmeAccount.query.order_by(AcmeAccount.id)] == before


def _rows(app):
    with app.app_context():
        return [(a.account_id, a.jwk) for a in AcmeAccount.query.order_by(AcmeAccount.id)]


@pytest.mark.parametrize('path', PATHS)
@pytest.mark.parametrize('alg', ['RS256', 'ES256'])
@pytest.mark.parametrize('name', WITHOUT_D)
def test_nor_is_a_key_with_another_private_member(app, account, caplog, path, alg, name):
    key, before = AccountKey(alg), _rows(app)
    caplog.clear()
    for value in (WITHOUT_D[name], None):
        r = _sent(account, path, key, {**key.jwk, name: value})
        assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}badPublicKey'), r.get_json()
        assert r.get_json()['detail'].endswith(f"must not carry '{name}'")
        assert SECRET not in r.get_data(as_text=True)
    assert SECRET not in caplog.text
    assert _rows(app) == before


@pytest.fixture
def eab_kid(app):
    kid = f'eab-{uuid.uuid4().hex[:10]}'
    with app.app_context():
        db.session.add(AcmeEabCredential(kid=kid, hmac_key_b64=b64u(b'eab-secret-of-32-bytes-for-tests'),
                                         status='active'))
        db.session.commit()
    yield kid
    with app.app_context():
        AcmeEabCredential.query.filter_by(kid=kid).delete()
        db.session.commit()


@pytest.mark.parametrize('root', ['/acme', '/acme/proxy'])
@pytest.mark.parametrize('alg, name', [*((a, n) for a in ('RS256', 'ES256') for n in ('d', *WITHOUT_D)),
                                       pytest.param('ML-DSA-44', 'priv', marks=needs_mldsa)])
def test_nor_is_the_key_of_an_external_account_binding(app, client, caplog, eab_kid, root, alg, name):
    who, before = AcmeCaller(client, AccountKey(alg), root), _rows(app)

    def binding(jwk):
        protected = b64json({'alg': 'HS256', 'kid': eab_kid, 'url': f'http://localhost{root}/new-account'})
        payload = b64json(jwk)
        mac = hmac.digest(b'eab-secret-of-32-bytes-for-tests', f'{protected}.{payload}'.encode(), hashlib.sha256)
        return {'protected': protected, 'payload': payload, 'signature': b64u(mac)}
    caplog.clear()
    r = who.register(externalAccountBinding=binding({**who.key.jwk, name: WITHOUT_D.get(name, SECRET)}))
    assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}badPublicKey'), r.get_json()
    assert SECRET not in r.get_data(as_text=True) and SECRET not in caplog.text
    assert _rows(app) == before
    with app.app_context():
        assert AcmeEabCredential.query.filter_by(kid=eab_kid).one().status == 'active'
    assert who.register(externalAccountBinding=binding(who.key.jwk)).status_code == 201


@pytest.mark.parametrize('alg', ['RS256', 'ES256'])
@pytest.mark.parametrize('name', WITHOUT_D)
def test_an_account_stored_with_one_signs_and_changes_its_key(app, client, alg, name):
    who = AcmeCaller(client, AccountKey(alg))
    assert who.register().status_code == 201
    account_id, stored = who.kid.rsplit('/', 1)[1], {**who.key.jwk, name: WITHOUT_D[name]}
    with app.app_context():
        AcmeAccount.query.filter_by(account_id=account_id).one().jwk = json.dumps(stored)
        db.session.commit()
    for path in (f'/acme/acct/{account_id}', f'/acme/proxy/acct/{account_id}'):
        r = who.post(path, None, kid=f'http://localhost{path}')
        assert r.status_code == 200, r.get_json()
        assert SECRET not in r.get_data(as_text=True)
    new = AccountKey('ES256')
    change = {'account': who.kid, 'oldKey': stored}
    # The new key follows the rule of every new key
    r = who.post(KEY_CHANGE, _inner(who, new, change, jwk={**new.jwk, name: WITHOUT_D[name]}))
    assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}badPublicKey'), r.get_json()
    r = who.post(KEY_CHANGE, _inner(who, new, change))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        assert json.loads(AcmeAccount.query.filter_by(account_id=account_id).one().jwk) == new.jwk


@pytest.mark.parametrize('payload', ['é', '\ud800', 5, None, ['AA']])
def test_an_inner_payload_outside_base64url_is_malformed(account, payload):
    r = account.post(KEY_CHANGE, {**_inner(account, AccountKey('ES256')), 'payload': payload})
    assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}malformed'), r.get_json()
    assert r.get_json()['detail'] == 'Inner JWS payload is not base64url-encoded'


@pytest.mark.parametrize('payload', [[], [1], 'x', 5, {'account': 5}, {'account': ['x']}, {}])
def test_an_inner_payload_that_is_no_key_change_is_malformed(account, payload):
    r = account.post(KEY_CHANGE, _inner(account, AccountKey('ES256'), payload))
    assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}malformed'), r.get_json()


@pytest.mark.parametrize('alg', ['RS256', 'ES256'])
def test_a_public_key_still_replaces_the_old_one(app, account, alg):
    new = AccountKey(alg)
    assert account.post(KEY_CHANGE, _inner(account, new)).status_code == 200
    with app.app_context():
        row = AcmeAccount.query.filter_by(account_id=account.kid.rsplit('/', 1)[1]).one()
        assert json.loads(row.jwk) == new.jwk

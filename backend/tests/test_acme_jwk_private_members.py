"""An account key that carries its private part is badPublicKey wherever a JWS is read (RFC 8555 §6.2
and §7.6, RFC 7518 §6.2.2 and §6.3.2), and nothing of it is kept; a key change whose inner payload is
not what RFC 8555 §7.3.5 asks is malformed."""
import json

import pytest

from models.acme_models import AcmeAccount
from tests.acme_jose_support import ERROR, AccountKey, AcmeCaller, b64u

KEY_CHANGE = '/acme/key-change'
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


@pytest.mark.parametrize('path', [
    '/acme/new-account', '/acme/revoke-cert', KEY_CHANGE, '/acme/proxy/new-account', '/acme/proxy/revoke-cert'])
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

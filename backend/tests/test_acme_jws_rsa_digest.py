"""RS256, RS384 and RS512 each sign with the digest they name (RFC 7518 section 3.3), and no other."""
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from tests.acme_jose_support import ERROR, AccountKey, AcmeCaller

DIGESTS = {'RS256': hashes.SHA256, 'RS384': hashes.SHA384, 'RS512': hashes.SHA512}


def _new_account(client, alg, digest):
    key, path = AccountKey('RS256'), '/acme/new-account'
    who = AcmeCaller(client, key)
    return who.send(path, who.signed(path, {'termsOfServiceAgreed': True}, alg=alg,
                                     sign=lambda data: key.key.sign(data, padding.PKCS1v15(), digest())))


@pytest.mark.parametrize('alg', DIGESTS)
def test_the_digest_of_the_alg_is_accepted(client, alg):
    r = _new_account(client, alg, DIGESTS[alg])
    assert r.status_code == 201, r.get_json()


@pytest.mark.parametrize('alg, other', [(a, b) for a in DIGESTS for b in DIGESTS if a != b])
def test_another_digest_is_refused(client, alg, other):
    r = _new_account(client, alg, DIGESTS[other])
    assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}malformed'), r.get_json()
    assert 'Signature verification failed' in r.get_json()['detail']

"""ML-DSA account keys against the published vectors of RFC 9964, appendix A.1."""
import base64
import json
from pathlib import Path

import pytest

from services.acme.jwk_thumbprint import jwk_thumbprint
from utils import key_algorithms

pytestmark = pytest.mark.skipif(not key_algorithms.mldsa_supported(),
                                reason='this build has no ML-DSA')

VECTORS = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'pqc'
                      / 'rfc9964-a1-jose.json').read_text())
LABELS = ('ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87')


def _public(label):
    return {m: v for m, v in VECTORS[label]['jwk'].items() if m != 'priv'}


def _seed_key(label):
    """The private key of the vectors: a seed of 32 zero bytes (RFC 9964 §4)."""
    return key_algorithms.get(label).private_class.from_seed_bytes(bytes(32))


def _verify(label, jws, jwk=None):
    from api.acme.acme_api import _decode_jws_protected, _verify_jws_signature
    protected, payload, signature = jws.split('.')
    header = _decode_jws_protected(protected)
    return _verify_jws_signature(header, f'{protected}.{payload}'.encode(), signature,
                                 jwk or _public(label), [header.get('url')])


@pytest.mark.parametrize('label', LABELS)
def test_thumbprint(label):
    # §6: alg, kty and pub take part; the vector's kid is its own thumbprint
    assert jwk_thumbprint(_public(label)) == VECTORS[label]['jwk']['kid']


def test_thumbprint_printed_in_the_rfc():
    assert jwk_thumbprint(_public('ML-DSA-44')) == 'T4xl70S7MT6Zeq6r9V9fPJGVn76wfnXJ21-gyo0Gu6o'


@pytest.mark.parametrize('label', LABELS)
def test_public_jwk_of_the_seed(label):
    from services.acme.acme_client_service import AcmeClientService
    jwk = AcmeClientService._build_jwk(None, _seed_key(label))
    assert jwk == {m: VECTORS[label]['jwk'][m] for m in ('kty', 'alg', 'pub')}


@pytest.mark.parametrize('label', LABELS)
def test_published_signature_is_accepted(label):
    assert _verify(label, VECTORS[label]['jws']) is None


@pytest.mark.parametrize('label', LABELS)
def test_published_signature_over_another_payload_is_refused(label):
    protected, _payload, signature = VECTORS[label]['jws'].split('.')
    other = base64.urlsafe_b64encode(b'{}').rstrip(b'=').decode()
    assert _verify(label, f'{protected}.{other}.{signature}') == 'Signature verification failed'


@pytest.mark.parametrize('label', LABELS)
def test_client_signature_has_an_empty_context(label):
    """§5: pure ML-DSA, empty context; the verifier is the library, not UCM."""
    from services.acme.acme_client_service import AcmeClientService
    key = _seed_key(label)
    signature = AcmeClientService._sign_data(None, key, b'signing input')
    key.public_key().verify(signature, b'signing input')
    assert len(signature) == {'ML-DSA-44': 2420, 'ML-DSA-65': 3309, 'ML-DSA-87': 4627}[label]

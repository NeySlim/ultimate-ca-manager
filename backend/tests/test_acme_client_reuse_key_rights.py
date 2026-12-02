"""The ACME client reuses a stored key only for who may read it (#464).

``key_source=reuse`` with ``source_certificate_id`` puts that certificate's private key into a
new certificate. write:acme alone used to be enough for any certificate; now the caller must read
the certificate and its key (read:certificates and read:private_keys on its CA), and a
certificate outside its scope reads as one without a stored key.
"""
import pytest

from services.acme.acme_client_service import AcmeClientService
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')

PAST_THE_KEY = 'order stub reached'
NO_KEY = 'source_certificate_id must reference a certificate with a stored private key'


@pytest.fixture(autouse=True)
def no_acme_server(monkeypatch):
    """The order is never placed: a request that passed the key check stops at the stub."""
    class Stub:
        def create_order(self, **_kw):
            return False, PAST_THE_KEY, None
    monkeypatch.setattr(AcmeClientService, 'for_issuance', classmethod(lambda cls, **_kw: Stub()))


def _reuse(client, cert_id):
    return client.post('/api/v2/acme/client/request', json={
        'domains': ['reuse.example.com'], 'email': 'ops@example.test', 'challenge_type': 'http-01',
        'environment': 'staging', 'key_source': 'reuse', 'source_certificate_id': cert_id})


def test_write_acme_alone_reuses_no_key(scoped):  # noqa: F811
    client = scoped.client(permissions=('write:acme', 'read:certificates'), scoped=())
    r = _reuse(client, scoped.cert1)
    assert r.status_code == 403, r.data


def test_a_limited_holder_reuses_the_keys_of_its_cas_only(scoped):  # noqa: F811
    client = scoped.client(permissions=('write:acme',), scoped=('read:certificates', 'read:private_keys'))
    outside = _reuse(client, scoped.cert2)
    assert outside.status_code == 400 and NO_KEY in outside.get_json()['message'], outside.data
    inside = _reuse(client, scoped.cert1)
    assert inside.status_code == 400 and PAST_THE_KEY in inside.get_json()['message'], inside.data


def test_a_holder_of_both_rights_on_every_ca_reuses_any_key(scoped):  # noqa: F811
    client = scoped.client(permissions=('write:acme', 'read:certificates', 'read:private_keys'), scoped=())
    r = _reuse(client, scoped.cert2)
    assert r.status_code == 400 and PAST_THE_KEY in r.get_json()['message'], r.data

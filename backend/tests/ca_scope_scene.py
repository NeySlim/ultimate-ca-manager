"""Two real CAs, what each holds, and accounts limited to the first (#464, lots B1 and B2).

AC2's rows carry a marker (`hors-portee-<random>`) in their names and comments, so a response can
be searched for any byte of them. Built once per module through the API, removed after it.
"""
import uuid
from dataclasses import dataclass, field

import pytest

from auth.permissions import CA_SCOPABLE_PERMISSIONS
from auth.unified import AuthManager
from tests.ca_scope_support import World
from tests.conftest import ca_factory

SCOPABLE = sorted(CA_SCOPABLE_PERMISSIONS)


@dataclass
class Scene:
    marker: str
    ca1: int
    ca2: int
    cert1: int
    cert2: int
    signed1: int
    signed2: int
    pending_other: int
    pending_own: int
    user: int
    key: str
    world: World
    extra: dict = field(default_factory=dict)

    def ids(self, side):
        """The objects of AC1 (``'in'``) or AC2 (``'out'``), by placeholder name."""
        if side == 'in':
            return {'ca': self.ca1, 'cert': self.cert1, 'signed': self.signed1, 'pending': self.pending_own}
        return {'ca': self.ca2, 'cert': self.cert2, 'signed': self.signed2, 'pending': self.pending_other}


class KeyClient:
    """A test client that authenticates every request with an API key."""

    def __init__(self, app, key):
        self._client = app.test_client()
        self._key = key

    def open(self, *args, **kwargs):
        kwargs['headers'] = {**(kwargs.get('headers') or {}), 'X-API-Key': self._key}
        return self._client.open(*args, **kwargs)

    def get(self, *a, **k): return self.open(*a, method='GET', **k)  # noqa: E704
    def post(self, *a, **k): return self.open(*a, method='POST', **k)  # noqa: E704
    def put(self, *a, **k): return self.open(*a, method='PUT', **k)  # noqa: E704
    def patch(self, *a, **k): return self.open(*a, method='PATCH', **k)  # noqa: E704
    def delete(self, *a, **k): return self.open(*a, method='DELETE', **k)  # noqa: E704


def _ok(r, status=(200, 201)):
    assert r.status_code in status, (r.status_code, r.data[:400])
    return r.get_json()['data']


def issue(client, ca_id, cn, **extra):
    return _ok(client.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca_id, 'validity_days': 90,
                                                         **extra}))['id']


def new_csr(client, cn):
    return _ok(client.post('/api/v2/csrs', json={'cn': cn}))['id']


def signed_csr(client, ca_id, cn):
    csr_id = new_csr(client, cn)
    _ok(client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'validity_days': 90}))
    return csr_id


def build(app, auth_client):
    """The scene: AC1 and AC2, in each a certificate (key stored) and a signed request; a request
    pending for the administrator (marked) and one of the limited account; the limited account
    (role `none`, a custom role holding every limitable permission on AC1) and its API key."""
    marker = f'hors-portee-{uuid.uuid4().hex[:10]}'
    tag = uuid.uuid4().hex[:8]
    make_ca = ca_factory(auth_client)
    ca1 = make_ca(cn=f'scope-in-{tag}')['id']
    ca2 = make_ca(cn=f'{marker} CA')['id']
    cert1 = issue(auth_client, ca1, f'scope-in-{tag}.example.test')
    cert2 = issue(auth_client, ca2, f'{marker}.example.test')
    signed1 = signed_csr(auth_client, ca1, f'scope-in-signed-{tag}.example.test')
    signed2 = signed_csr(auth_client, ca2, f'{marker}-signed.example.test')
    pending_other = new_csr(auth_client, f'{marker}-pending.example.test')
    for row in (cert2, signed2):
        _ok(auth_client.patch(f'/api/v2/certificates/{row}', json={'comment': marker}))
    world = World(app)
    role = world.role(scoped=SCOPABLE, ca_ids=[ca1])
    user = world.user(custom_role=role)
    client, _ = world.login(user)
    pending_own = new_csr(client, f'scope-own-pending-{tag}.example.test')
    with app.app_context():
        key = AuthManager().create_api_key(user, 'scope-grid', SCOPABLE)['key']
    return Scene(marker=marker, ca1=ca1, ca2=ca2, cert1=cert1, cert2=cert2, signed1=signed1,
                 signed2=signed2, pending_other=pending_other, pending_own=pending_own,
                 user=user, key=key, world=world, extra={'client': client, 'keyed': KeyClient(app, key)})


@pytest.fixture(scope='module')
def scene(app, auth_client, drop_new_cas_and_certificates):
    made = build(app, auth_client)
    yield made
    made.world.clean()
    drop_new_cas_and_certificates()

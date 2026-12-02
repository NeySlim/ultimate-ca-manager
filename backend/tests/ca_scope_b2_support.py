"""Two CAs of UCM, a certificate with its key in each, and accounts limited to the first (#464).

Everything of CA2 carries ``MARK`` in its name, so a response that leaks it is found by
searching its bytes. Roles, groups and accounts go with the module; the CAs and certificates
with ``drop_new_cas_and_certificates``.
"""
import json
import uuid

import pytest

from auth.permissions import ROLE_SCOPABLE_PERMISSIONS
from models import CA, Certificate, db
from tests.ca_scope_support import PASSWORD, World

MARK = f'hors-portee-{uuid.uuid4().hex[:8]}'


class Scoped:
    """CA1 and CA2 with one certificate each, and accounts made on demand."""

    def __init__(self, app, world, ca1, ca2, cert1, cert2):
        self.app, self.world = app, world
        self.ca1, self.ca2, self.cert1, self.cert2 = ca1, ca2, cert1, cert2
        with app.app_context():
            self.ref1 = db.session.get(CA, ca1).refid
            self.ref2 = db.session.get(CA, ca2).refid
        self._clients = {}

    def account(self, permissions=(), scoped=ROLE_SCOPABLE_PERMISSIONS, ca_ids=None):
        """A `none` account whose custom role gives ``permissions`` everywhere and ``scoped``
        on ``ca_ids`` (CA1 by default): ``(user id, role id)``."""
        role = self.world.role(permissions=permissions, scoped=scoped,
                               ca_ids=[self.ca1] if ca_ids is None else ca_ids)
        return self.world.user(custom_role=role), role

    def client(self, permissions=(), scoped=ROLE_SCOPABLE_PERMISSIONS, ca_ids=None):
        """A signed-in test client for ``account(...)``, made once per argument set."""
        key = (tuple(permissions), tuple(scoped), tuple(ca_ids or ()))
        if key not in self._clients:
            user, _role = self.account(permissions, scoped, ca_ids)
            self._clients[key] = self.world.login(user)[0]
        return self._clients[key]

    def api_key(self, client, permissions):
        """Headers of an API key the signed-in ``client`` mints for itself."""
        r = client.post('/api/v2/account/apikeys', data=json.dumps(
            {'password': PASSWORD, 'name': f'scope-b2-{uuid.uuid4().hex[:6]}', 'permissions': permissions}),
            content_type='application/json')
        assert r.status_code == 201, r.data
        return {'X-API-Key': r.get_json()['data']['key']}


@pytest.fixture(scope='module')
def scoped(app, create_ca, create_cert, drop_new_cas_and_certificates):
    """CA1 and CA2 (CA2 and its certificate named after MARK), each certificate with its key."""
    ca1 = create_ca(cn=f'scope-b2-in-{uuid.uuid4().hex[:6]}')['id']
    ca2 = create_ca(cn=f'{MARK} CA')['id']
    cert1 = create_cert(cn=f'in-{uuid.uuid4().hex[:6]}.example.com', ca_id=ca1, validity_days=30)['id']
    cert2 = create_cert(cn=f'{MARK}.example.com', ca_id=ca2, validity_days=30)['id']
    with app.app_context():
        assert db.session.get(Certificate, cert1).prv and db.session.get(Certificate, cert2).prv
    world = World(app)
    yield Scoped(app, world, ca1, ca2, cert1, cert2)
    with app.app_context():
        from models.ca_scope import CustomRoleCAScope, GroupCAScope
        CustomRoleCAScope.query.filter(CustomRoleCAScope.ca_id.in_([ca1, ca2])).delete(synchronize_session=False)
        GroupCAScope.query.filter(GroupCAScope.ca_id.in_([ca1, ca2])).delete(synchronize_session=False)
        db.session.commit()
    world.clean()

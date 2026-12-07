"""A CA whose certificate cannot be decoded is left out of the served-path walk (logged), never a
400 for the whole dashboard; the other CAs are still judged (#479)."""
import uuid

import pytest

from models import CA, db
from tests.conftest import get_json
from tests.fixtures.cross_world import build_world
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def world(app, auth_client):
    """A served cross world with Root A revoked, beside a revoked CA and a sound one, both unreadable."""
    w = build_world(app, auth_client, served=True)
    with app.app_context():
        for revoked in (True, False):
            db.session.add(CA(refid=str(uuid.uuid4()), descr=f'unreadable-{revoked}', crt='placeholder',
                              revoked=revoked, revoked_at=utc_now() if revoked else None))
        row = db.session.get(CA, w.a_id)
        row.revoked, row.revoked_at, row.revoke_reason = True, utc_now(), 'keyCompromise'
        db.session.commit()
    return w


@pytest.mark.parametrize('url', ['/api/v2/dashboard/expirations?days=30', '/api/v2/dashboard/stats',
                                 '/api/v2/certificates/stats', '/api/v2/certificates?chain_revoked=true'])
def test_an_unreadable_ca_does_not_fail_the_answer(auth_client, world, url):
    r = auth_client.get(url)
    assert r.status_code == 200, r.data


def test_the_readable_cas_are_still_judged(app, auth_client, world):
    from services.cert.chain_revocation import revoked_chain_refids
    with app.test_request_context():
        assert world.int_refid in revoked_chain_refids()
    rows = get_json(auth_client.get('/api/v2/certificates?per_page=500&chain_revoked=true'))['data']
    assert world.leaf_id in [row['id'] for row in rows]

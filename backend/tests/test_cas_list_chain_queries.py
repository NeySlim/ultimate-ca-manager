"""GET /api/v2/cas walks the chains of real intermediates (issuer by signature, the parent's
revocation record) without one query per CA, and answers as the per-CA walk did."""
import base64

import pytest
from cryptography import x509
from sqlalchemy import event

from models import CA, db
from models.revoked_serial import RevokedSerial
from services.ca import list_prefetch
from tests.conftest import get_json
from tests.fresh_app import fresh_app_fixtures
from utils.datetime_utils import utc_now

# A database of its own: the statement counts are compared between two listings
app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()


def _listing(app, client):
    seen = []
    with app.app_context():
        client.get('/api/v2/cas')
        hook = lambda conn, cursor, statement, *rest: seen.append(statement)  # noqa: E731
        event.listen(db.engine, 'before_cursor_execute', hook)
        try:
            r = client.get('/api/v2/cas')
        finally:
            event.remove(db.engine, 'before_cursor_execute', hook)
    assert r.status_code == 200, r.data
    return seen, get_json(r)['data']


@pytest.fixture(scope='module')
def chains(app, create_ca):
    """Two roots, two intermediates, a sub-intermediate; the second intermediate's row lost its
    revoked flag while its parent still holds the record, so it reads as revoked."""
    r1 = create_ca(cn='Chain Root 1')
    create_ca(cn='Chain Root 2')
    i1 = create_ca(cn='Chain Inter 1', type='intermediate', parentCAId=r1['id'])
    i2 = create_ca(cn='Chain Inter 2', type='intermediate', parentCAId=r1['id'])
    create_ca(cn='Chain Sub', type='intermediate', parentCAId=i1['id'])
    with app.app_context():
        root, inter = db.session.get(CA, r1['id']), db.session.get(CA, i2['id'])
        serial = x509.load_pem_x509_certificate(base64.b64decode(inter.crt)).serial_number
        db.session.add(RevokedSerial(caref=root.refid, serial_number=format(serial, 'x'), revoked_at=utc_now(),
                                     revoke_reason='keyCompromise', valid_to=inter.valid_to))
        db.session.commit()
    return create_ca, r1, i1


def test_the_listing_answers_as_the_per_ca_walk(app, auth_client, chains, monkeypatch):
    _, primed = _listing(app, auth_client)
    monkeypatch.setattr(list_prefetch, 'prime_chains', lambda page, every: None)
    _, walked = _listing(app, auth_client)
    assert primed == walked
    by_name = {d['descr']: d for d in primed}
    assert by_name['Chain Inter 2']['revoked'] is True
    assert by_name['Chain Sub']['revoked_in_chain'] is False


def test_chain_walks_add_no_statement_per_ca(app, auth_client, chains):
    create_ca, r1, i1 = chains
    small, _ = _listing(app, auth_client)
    for n in range(3):
        create_ca(cn=f'Chain More {n}', type='intermediate', parentCAId=(r1 if n % 2 else i1)['id'])
    big, data = _listing(app, auth_client)
    assert len(data) == 8
    assert len(big) == len(small), (len(small), len(big))
    assert sum('revoked_serials' in s for s in big) == 1

"""GET /api/v2/cas walks the chains of real intermediates (issuer by signature, the parent's
revocation record) without one query per CA, and answers as the per-CA walk did."""
import base64
import itertools
import types

import pytest
from cryptography import x509
from sqlalchemy import event

from models import CA, db
from models.revoked_serial import RevokedSerial
from services.ca import list_prefetch
from tests.conftest import get_json
from tests.fresh_app import fresh_app_fixtures
from utils.datetime_utils import utc_now
from tests.own_thread import on_this_thread

# A database of its own: the statement counts are compared between two listings
app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()


def _listing(app, client):
    from utils.admin_allowlist import invalidate_cache
    seen = []
    with app.app_context():
        client.get('/api/v2/cas')
        # The allowlist cache expires after seconds: read on every counted request, never on one of two
        invalidate_cache()
        hook = on_this_thread(lambda conn, cursor, statement, *rest: seen.append(statement))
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
    small, before = _listing(app, auth_client)
    for n in range(3):
        create_ca(cn=f'Chain More {n}', type='intermediate', parentCAId=(r1 if n % 2 else i1)['id'])
    big, data = _listing(app, auth_client)
    assert len(data) == len(before) + 3
    assert len(big) == len(small), (len(small), len(big))
    assert sum('revoked_serials' in s for s in big) == 1


def test_the_count_does_not_follow_the_allowlist_cache_clock(app, auth_client, chains, monkeypatch):
    """The allowlist cache expiring between the warm-up and the counted request, or not, gives
    the same count: the counted request always reads the allowlist."""
    from utils import admin_allowlist
    ticks = itertools.count(10 ** 12, 3600)
    monkeypatch.setattr(admin_allowlist, 'time', types.SimpleNamespace(monotonic=lambda: next(ticks)))
    expired, _ = _listing(app, auth_client)
    monkeypatch.setattr(admin_allowlist, 'time', types.SimpleNamespace(monotonic=lambda: 10.0 ** 13))
    kept, _ = _listing(app, auth_client)
    assert len(expired) == len(kept), (expired, kept)


@pytest.fixture(scope='module')
def unlinked(app, create_ca):
    """An intermediate and its sub-intermediate without caref: the intermediate's parent is
    found by its AKI only (no issuer DN), the sub's by its issuer DN only (its parent has no
    SKI). The root holds the intermediate's revocation record."""
    root = create_ca(cn='Unlinked Root')
    inter = create_ca(cn='Unlinked Inter', type='intermediate', parentCAId=root['id'])
    sub = create_ca(cn='Unlinked Sub', type='intermediate', parentCAId=inter['id'])
    with app.app_context():
        r, i, s = (db.session.get(CA, x['id']) for x in (root, inter, sub))
        i.caref, i.issuer, i.ski, s.caref = None, None, None, None
        serial = x509.load_pem_x509_certificate(base64.b64decode(i.crt)).serial_number
        db.session.add(RevokedSerial(caref=r.refid, serial_number=format(serial, 'x'), revoked_at=utc_now(),
                                     revoke_reason='keyCompromise', valid_to=i.valid_to))
        db.session.commit()


def test_parents_found_by_aki_and_subject_answer_as_the_walk(app, auth_client, unlinked, monkeypatch):
    _, primed = _listing(app, auth_client)
    monkeypatch.setattr(list_prefetch, 'prime_chains', lambda page, every: None)
    _, walked = _listing(app, auth_client)
    assert primed == walked
    by_name = {d['descr']: d for d in primed}
    assert by_name['Unlinked Inter']['revoked'] is True
    assert by_name['Unlinked Sub']['revoked_in_chain'] is True


def test_two_records_read_as_the_smallest_id_in_the_list_and_the_detail(app, auth_client, create_ca):
    """The listing keeps the first record by id; the detail of the CA reads the same one."""
    from sqlalchemy import text
    root = create_ca(cn='Twice Root')
    inter = create_ca(cn='Twice Inter', type='intermediate', parentCAId=root['id'])
    with app.app_context():
        r, i = db.session.get(CA, root['id']), db.session.get(CA, inter['id'])
        serial = format(x509.load_pem_x509_certificate(base64.b64decode(i.crt)).serial_number, 'x')
        first, second = (RevokedSerial(caref=r.refid, serial_number=serial, revoked_at=utc_now(),
                                       revoke_reason=reason, valid_to=i.valid_to)
                         for reason in ('keyCompromise', 'superseded'))
        db.session.add(first)
        db.session.flush()
        db.session.add(second)
        db.session.commit()
        # Rewritten: a scan without ORDER BY may now meet it after the other one
        db.session.execute(text('UPDATE revoked_serials SET revoke_reason = revoke_reason WHERE id = :id'),
                           {'id': first.id})
        db.session.commit()
    _, listed = _listing(app, auth_client)
    detail = get_json(auth_client.get(f"/api/v2/cas/{inter['id']}"))['data']
    by_name = {d['descr']: d for d in listed}
    assert by_name['Twice Inter']['revoke_reason'] == 'keyCompromise'
    assert detail['revoke_reason'] == 'keyCompromise'

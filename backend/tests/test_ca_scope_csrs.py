"""Signing requests within a CA scope (#464, lot B1).

A pending request has no CA yet: a holder limited to some CAs sees the pending requests it
created, not another account's. A signed request belongs to its signing CA: the history keeps
those of the holder's CAs. The helpers of utils/cert_status take the scope as a required argument.
"""
import pytest

from auth.ca_scope import ALL
from models import Certificate
from tests.ca_scope_scene import scene  # noqa: F401 (fixture)
from utils.cert_status import issued_certificates, pending_requests, signed_requests


def _listed(client, url):
    r = client.get(url + ('&' if '?' in url else '?') + 'per_page=100')
    assert r.status_code == 200, r.data
    body = r.get_json()
    return {row['id'] for row in body['data']}, body['meta']['total'], r.data


def test_pending_requests_of_another_account_are_invisible(scene):  # noqa: F811
    for client in (scene.extra['client'], scene.extra['keyed']):
        ids, total, raw = _listed(client, '/api/v2/csrs')
        assert scene.pending_own in ids
        assert scene.pending_other not in ids
        assert scene.marker.encode() not in raw
        assert total == len(ids)


def test_the_history_keeps_requests_signed_by_the_holders_cas(scene):  # noqa: F811
    ids, total, raw = _listed(scene.extra['client'], '/api/v2/csrs/history')
    assert scene.signed1 in ids and scene.signed2 not in ids
    assert scene.marker.encode() not in raw
    assert total == len(ids)
    # A search on AC2's name finds nothing of it
    ids, total, _raw = _listed(scene.extra['client'], f'/api/v2/csrs/history?search={scene.marker}')
    assert ids == set() and total == 0


def test_a_request_is_read_by_who_may_read_it(scene, auth_client):  # noqa: F811
    client = scene.extra['client']
    for csr_id in (scene.pending_own, scene.signed1):
        assert client.get(f'/api/v2/csrs/{csr_id}').status_code == 200
        assert client.get(f'/api/v2/csrs/{csr_id}/export').status_code == 200
    for csr_id in (scene.pending_other, scene.signed2):
        for url in (f'/api/v2/csrs/{csr_id}', f'/api/v2/csrs/{csr_id}/export'):
            r = client.get(url)
            assert r.status_code == 404 and scene.marker.encode() not in r.data, url
        assert auth_client.get(f'/api/v2/csrs/{csr_id}').status_code == 200


def test_the_key_of_an_own_pending_request_is_exported(scene):  # noqa: F811
    client = scene.extra['client']
    r = client.post(f'/api/v2/csrs/{scene.pending_own}/export', json={'format': 'key', 'password': 'Export-Pass-123!'})
    assert r.status_code == 200 and b'PRIVATE KEY' in r.data
    r = client.post(f'/api/v2/csrs/{scene.pending_other}/export', json={'format': 'key', 'password': 'Export-Pass-123!'})
    assert r.status_code == 404


def test_writing_a_request_of_another_account_is_not_found(app, scene):  # noqa: F811
    client = scene.extra['client']
    with app.app_context():
        from models import db
        before = db.session.get(Certificate, scene.pending_other).prv
    assert client.post(f'/api/v2/csrs/{scene.pending_other}/key', json={'key': 'x'}).status_code == 404
    assert client.delete(f'/api/v2/csrs/{scene.pending_other}').status_code == 404
    assert client.post(f'/api/v2/csrs/{scene.signed2}/resubmit').status_code == 404
    with app.app_context():
        from models import db
        assert db.session.get(Certificate, scene.pending_other).prv == before


def test_a_request_signed_by_ac1_is_resubmitted(scene):  # noqa: F811
    r = scene.extra['client'].post(f'/api/v2/csrs/{scene.signed1}/resubmit')
    assert r.status_code in (200, 201), r.data


def test_the_helpers_require_a_scope(app, scene):  # noqa: F811
    with app.app_context():
        for helper in (issued_certificates, pending_requests, signed_requests):
            with pytest.raises(TypeError):
                helper()
            with pytest.raises(TypeError):
                helper(scope={'read:certificates': {scene.ca1}})  # g.ca_scope itself is not a scope
        everything = {c.id for c in signed_requests(scope=ALL)}
        assert {scene.signed1, scene.signed2} <= everything
        assert {c.id for c in signed_requests(scope=frozenset({scene.ca1}))} & {scene.signed1, scene.signed2} == {
            scene.signed1}
        assert not issued_certificates(scope=frozenset()).count()
        pending = {c.id for c in pending_requests(scope=frozenset({scene.ca1}), owner='admin')}
        assert scene.pending_other in pending and scene.pending_own not in pending
        assert not pending_requests(scope=frozenset({scene.ca1})).count()


def test_the_signing_ca_is_named_only_to_who_may_read_it(scene):  # noqa: F811
    """Requests signed by AC2 readable, AC2 itself not: the row shows its own issuer, not the CA record."""
    world = scene.world
    user = world.user(custom_role=world.role(scoped=['read:csrs'], ca_ids=[scene.ca1, scene.ca2]))
    world.group(scoped=['read:cas'], ca_ids=[scene.ca1], members=[user])
    client, _ = world.login(user)
    rows = {row['id']: row for row in client.get('/api/v2/csrs/history?per_page=100').get_json()['data']}
    assert rows[scene.signed1].get('signed_by_id') == scene.ca1
    assert 'signed_by_id' not in rows[scene.signed2]


@pytest.fixture(scope='module')
def wide_reader(scene):  # noqa: F811
    """Reads and writes requests of both CAs, holds certificates and private keys on AC1 only."""
    world = scene.world
    # read:private_keys is for custom roles only, groups cannot give it
    user = world.user(custom_role=world.role(scoped=['read:certificates', 'read:private_keys'], ca_ids=[scene.ca1]))
    world.group(scoped=['read:csrs', 'write:csrs'], ca_ids=[scene.ca1, scene.ca2], members=[user])
    client, _ = world.login(user)
    return client


def test_the_key_of_a_signed_request_goes_with_read_private_keys_on_its_ca(scene, wide_reader):  # noqa: F811
    body = {'format': 'key', 'password': 'Export-Pass-123!'}
    assert wide_reader.post(f'/api/v2/csrs/{scene.signed1}/export', json=body).status_code == 200
    r = wide_reader.post(f'/api/v2/csrs/{scene.signed2}/export', json=body)
    assert r.status_code == 403 and b'PRIVATE KEY' not in r.data
    assert wide_reader.get(f'/api/v2/csrs/{scene.signed2}/export').status_code == 200


def test_resubmitting_asks_to_read_the_certificate_too(scene, wide_reader):  # noqa: F811
    r = wide_reader.post(f'/api/v2/csrs/{scene.signed2}/resubmit')
    assert r.status_code == 404
    assert (r.get_json() or {}).get('message', (r.get_json() or {}).get('detail')) == 'Signed request not found'


def test_bulk_signing_answers_alike_for_an_absent_ca_and_one_out_of_scope(scene):  # noqa: F811
    """No oracle on CA numbers: CA2 and a number no CA holds give the same 404."""
    client = scene.extra['client']
    body = {'ids': [scene.pending_own], 'validity_days': 30}
    absent = client.post('/api/v2/csrs/bulk/sign', json={**body, 'ca_id': 987654})
    outside = client.post('/api/v2/csrs/bulk/sign', json={**body, 'ca_id': scene.ca2})
    assert absent.status_code == outside.status_code == 404
    assert absent.get_json() == outside.get_json()


@pytest.fixture
def signed1_paired_to_cert2(app, scene):  # noqa: F811
    """The request signed on AC1 names AC2's certificate as its related one."""
    from models import db
    with app.app_context():
        db.session.get(Certificate, scene.signed1).related_certificate_id = scene.cert2
        db.session.commit()
    yield
    with app.app_context():
        db.session.get(Certificate, scene.signed1).related_certificate_id = None
        db.session.commit()


def _history_related(client, csr_id):
    rows = {row['id']: row for row in client.get('/api/v2/csrs/history?per_page=100').get_json()['data']}
    return rows[csr_id]['related_certificate_id']


def test_a_request_names_its_related_certificate_only_to_who_may_read_it(scene, auth_client,  # noqa: F811
                                                                         signed1_paired_to_cert2):
    client = scene.extra['client']
    assert _history_related(client, scene.signed1) is None
    assert client.get(f'/api/v2/csrs/{scene.signed1}').get_json()['data']['related_certificate_id'] is None
    assert _history_related(auth_client, scene.signed1) == scene.cert2
    assert auth_client.get(f'/api/v2/csrs/{scene.signed1}').get_json()['data']['related_certificate_id'] \
        == scene.cert2


def test_a_partner_readable_on_ac1_stays_named(app, scene):  # noqa: F811
    client = scene.extra['client']
    with app.app_context():
        from models import db
        db.session.get(Certificate, scene.signed1).related_certificate_id = scene.cert1
        db.session.commit()
    try:
        assert _history_related(client, scene.signed1) == scene.cert1
        assert client.get(f'/api/v2/csrs/{scene.signed1}').get_json()['data']['related_certificate_id'] \
            == scene.cert1
    finally:
        with app.app_context():
            from models import db
            db.session.get(Certificate, scene.signed1).related_certificate_id = None
            db.session.commit()

def test_resubmitting_never_moves_a_key_out_of_the_read_private_keys_scope(app, scene):  # noqa: F811
    """Keys readable on AC2 only, requests of AC1 writable: AC1's key never lands in an own pending row."""
    world = scene.world
    user = world.user(custom_role=world.role(scoped=['read:private_keys'], ca_ids=[scene.ca2]))
    world.group(scoped=['read:certificates', 'read:csrs', 'write:csrs'], ca_ids=[scene.ca1], members=[user])
    client, _ = world.login(user)
    body = {'format': 'key', 'password': 'Export-Pass-123!'}
    assert client.post(f'/api/v2/csrs/{scene.signed1}/export', json=body).status_code == 403
    with app.app_context():
        before = Certificate.query.filter(Certificate.crt.is_(None)).count()
    r = client.post(f'/api/v2/csrs/{scene.signed1}/resubmit')
    assert r.status_code == 403, r.data
    with app.app_context():
        assert Certificate.query.filter(Certificate.crt.is_(None)).count() == before
    own = {row['id'] for row in client.get('/api/v2/csrs?per_page=100').get_json()['data']}
    for csr_id in own:
        r = client.post(f'/api/v2/csrs/{csr_id}/export', json=body)
        assert b'PRIVATE KEY' not in r.data



def test_a_limited_writer_without_read_on_keys_moves_no_key(app, scene):  # noqa: F811
    """Requests of AC1 writable, no read:private_keys anywhere: the copy would carry AC1's key to another CA."""
    world = scene.world
    user = world.user(custom_role=world.role(scoped=['read:certificates', 'read:csrs', 'write:csrs'], ca_ids=[scene.ca1]))
    client, _ = world.login(user)
    with app.app_context():
        before = Certificate.query.filter(Certificate.crt.is_(None)).count()
    r = client.post(f'/api/v2/csrs/{scene.signed1}/resubmit')
    assert r.status_code == 403, r.data
    with app.app_context():
        assert Certificate.query.filter(Certificate.crt.is_(None)).count() == before


@pytest.mark.parametrize('holder', ['operator', 'global custom role'])
def test_a_global_writer_without_read_on_keys_resubmits_with_the_key(app, auth_client, scene, holder):  # noqa: F811
    """#389: write:csrs on every CA without read:private_keys still re-signs a request whose key is stored."""
    from tests.ca_scope_scene import signed_csr
    world = scene.world
    if holder == 'operator':
        user = world.user(role='operator')
    else:
        user = world.user(custom_role=world.role(permissions=['read:certificates', 'read:csrs', 'write:csrs']))
    client, _ = world.login(user)
    signed = signed_csr(auth_client, scene.ca1, f'scope-resubmit-{holder[:8]}.example.test')
    r = client.post(f'/api/v2/csrs/{signed}/resubmit')
    assert r.status_code == 201, r.data
    with app.app_context():
        from models import db
        key = db.session.get(Certificate, signed).prv
        copy = db.session.get(Certificate, r.get_json()['data']['id'])
        assert key and copy.prv == key and copy.crt is None


def test_a_related_certificate_outside_read_certificates_is_not_found(scene):  # noqa: F811
    """read:private_keys on every CA, certificates of AC1 only: AC2's certificate is as absent."""
    world = scene.world
    user = world.user(custom_role=world.role(permissions=['read:private_keys'],
                                             scoped=['read:certificates', 'read:csrs', 'write:csrs'],
                                             ca_ids=[scene.ca1]))
    client, _ = world.login(user)
    outside = client.post('/api/v2/csrs', json={'cn': 'scope-related-out.example.test', 'related_to': scene.cert2})
    absent = client.post('/api/v2/csrs', json={'cn': 'scope-related-out.example.test', 'related_to': 987654})
    assert outside.status_code == 404, outside.data
    assert outside.get_json() == absent.get_json()
    assert scene.marker.encode() not in outside.data

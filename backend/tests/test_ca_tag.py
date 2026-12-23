"""Issue #499: the free tag of a CA. It sorts CAs and certificates in lists, is inherited from the
nearest tagged ancestor, and grants or removes nothing."""
import threading
import uuid

import pytest
from sqlalchemy import event

from models import CA, AuditLog, Certificate, db
from tests.ca_scope_b2_support import MARK, scoped  # noqa: F401 (fixture)
from tests.fixtures.cross_pki import key_pem, make_cert, new_key, pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')
CAS = '/api/v2/cas'
CERTS = '/api/v2/certificates'


@pytest.fixture
def rows(app):
    """CA and certificate rows laid out by hand; gone after the test."""
    cas, certs = [], []
    run = uuid.uuid4().hex[:6]

    def add_ca(name, tag=None, parent=None):
        with app.app_context():
            ca = CA(refid=uuid.uuid4().hex, descr=f'{name}-{run}', crt='', prv=None, tag=tag,
                    caref=db.session.get(CA, parent).refid if parent else None)
            db.session.add(ca)
            db.session.commit()
            cas.append(ca.id)
            return ca.id

    def add_cert(ca_id, caref=None):
        with app.app_context():
            cert = Certificate(refid=uuid.uuid4().hex, descr=f'cert-{run}', crt='AAAA', subject=f'CN={run}',
                               caref=caref or (db.session.get(CA, ca_id).refid if ca_id else None))
            db.session.add(cert)
            db.session.commit()
            certs.append(cert.id)
            return cert.id

    add_ca.cert, add_ca.run = add_cert, run
    yield add_ca
    with app.app_context():
        Certificate.query.filter(Certificate.id.in_(certs)).delete(synchronize_session=False)
        CA.query.filter(CA.id.in_(cas)).delete(synchronize_session=False)
        db.session.commit()


def _listed(client, query=''):
    r = client.get(CAS + query)
    assert r.status_code == 200, r.data
    return {row['id']: row for row in r.get_json()['data']}


def _tags(row):
    return row['tag'], row['effective_tag'], row['tag_inherited']


def _certs(client, run, *tags, **extra):
    r = client.get(CERTS, query_string=[('search', run), ('per_page', 100), *(('ca_tag', t) for t in tags),
                                        *extra.items()])
    assert r.status_code == 200, r.data
    body = r.get_json()
    ids = {row['id'] for row in body['data']}
    assert body['meta']['total'] == len(ids)
    return ids


# ---- inheritance ------------------------------------------------------------------------------

def test_a_ca_without_a_tag_takes_the_one_of_its_nearest_tagged_ancestor(auth_client, rows):
    root = rows('root', 'Client A')
    mid = rows('mid', 'Production', root)
    leaf = rows('leaf', None, mid)
    bare = rows('bare', None, root)
    alone = rows('alone')
    listed = _listed(auth_client)
    for read in (listed.__getitem__, lambda i: auth_client.get(f'{CAS}/{i}').get_json()['data']):
        assert _tags(read(root)) == ('Client A', 'Client A', False)
        assert _tags(read(mid)) == ('Production', 'Production', False)
        assert _tags(read(leaf)) == (None, 'Production', True)
        assert _tags(read(bare)) == (None, 'Client A', True)
        assert _tags(read(alone)) == (None, None, False)


def test_a_new_tag_on_the_root_reaches_its_untagged_descendants_at_once(auth_client, rows):
    root = rows('root', 'Old')
    leaf = rows('leaf', None, rows('mid', None, root))
    assert auth_client.patch(f'{CAS}/{root}', json={'tag': 'New'}).status_code == 200
    assert _listed(auth_client)[leaf]['effective_tag'] == 'New'
    assert auth_client.patch(f'{CAS}/{root}', json={'tag': None}).status_code == 200
    assert _tags(_listed(auth_client)[leaf]) == (None, None, False)


@pytest.mark.parametrize('tag', [None, 'Looped'])
def test_a_loop_of_parents_ends(app, auth_client, rows, tag):
    first = rows('first')
    second = rows('second', tag, first)
    own = rows('own')
    with app.app_context():
        db.session.get(CA, first).caref = db.session.get(CA, second).refid
        db.session.get(CA, own).caref = db.session.get(CA, own).refid
        db.session.commit()
    listed = _listed(auth_client)
    detail = auth_client.get(f'{CAS}/{first}').get_json()['data']
    assert _tags(listed[first]) == _tags(detail) == (None, tag, tag is not None)
    assert _tags(listed[own]) == (None, None, False)


def test_a_parent_absent_from_ucm_gives_no_tag(app, auth_client, rows):
    ca = rows('orphan')
    with app.app_context():
        db.session.get(CA, ca).caref = 'gone'
        db.session.commit()
    assert _tags(_listed(auth_client)[ca]) == (None, None, False)


def test_the_list_reads_the_tags_without_a_query_per_ca(app, auth_client, rows):
    def cost():
        seen, mine = [], threading.get_ident()

        def hook(conn, cursor, statement, *rest):
            if threading.get_ident() == mine:
                seen.append(statement)
        from utils.admin_allowlist import invalidate_cache
        with app.app_context():
            invalidate_cache()
            event.listen(db.engine, 'before_cursor_execute', hook)
            try:
                _listed(auth_client, '?ca_tag=Deep')
            finally:
                event.remove(db.engine, 'before_cursor_execute', hook)
        return len(seen)
    parent = rows('root', 'Deep')
    parent = rows('a', None, parent)
    few = cost()
    for name in 'bcdefgh':
        parent = rows(name, None, parent)
    assert cost() == few


# ---- writing ----------------------------------------------------------------------------------

@pytest.mark.parametrize('given, stored', [('  Client \u00a0 A  ', 'Client A'), ('', None), ('   ', None), (None, None),
                                           ('x' * 64, 'x' * 64), (' ' + 'x' * 64 + ' ', 'x' * 64)])
def test_the_value_is_trimmed_and_a_blank_one_removes_it(auth_client, rows, given, stored):
    ca = rows('ca', 'Before')
    r = auth_client.patch(f'{CAS}/{ca}', json={'tag': given})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['tag'] == stored


@pytest.mark.parametrize('bad', [7, True, ['Prod'], {'a': 1}, 'x' * 65, 'a\nb', 'a\tb', 'bell\x07', 'lone \ud800'],
                         ids=repr)
def test_an_unusable_value_is_refused_and_changes_nothing(auth_client, rows, bad):
    ca = rows('ca', 'Before')
    r = auth_client.patch(f'{CAS}/{ca}', json={'tag': bad, 'description': 'never'})
    assert r.status_code == 400 and 'tag' in r.get_json()['message'], r.data
    row = auth_client.get(f'{CAS}/{ca}').get_json()['data']
    assert row['tag'] == 'Before' and row['description'] == ''


def test_a_tag_that_exists_keeps_its_spelling(auth_client, rows):
    rows('first', 'Équipe Prod')
    ca, other = rows('ca'), rows('other', 'lone')
    r = auth_client.patch(f'{CAS}/{ca}', json={'tag': 'éQUIPE prod'})
    assert r.get_json()['data']['tag'] == 'Équipe Prod'
    # The only CA that carries a tag may respell it
    assert auth_client.patch(f'{CAS}/{other}', json={'tag': 'Lone'}).get_json()['data']['tag'] == 'Lone'


def test_a_change_is_audited_with_both_values_and_the_same_value_is_not(app, auth_client, rows):
    ca = rows('ca', 'Before')
    for tag in ('After', 'After', None):
        assert auth_client.patch(f'{CAS}/{ca}', json={'tag': tag}).status_code == 200
    with app.app_context():
        details = [a.details for a in AuditLog.query.filter_by(action='ca_updated', resource_id=str(ca))
                   .order_by(AuditLog.id)]
    assert 'tag "Before" -> "After"' in details[0]
    assert not any('tag' in d for d in details[1:-1])
    assert 'tag "After" -> ""' in details[-1]


def test_the_webhook_announces_the_tag_as_stored(auth_client, rows, monkeypatch):
    sent = []
    monkeypatch.setattr('services.webhook_service.emit_ca_updated', lambda ca, **kw: sent.append((ca, kw['changes'])))
    rows('first', 'Équipe Prod')
    ca = rows('ca')
    for body in ({'tag': '  éQUIPE  prod '}, {'tag': ' '}, {'description': 'x'}):
        assert auth_client.patch(f'{CAS}/{ca}', json=body).status_code == 200
    assert [changes for _ca, changes in sent] == [{'tag': 'Équipe Prod'}, {'tag': None}, {'description': 'x'}]
    assert [row['tag'] for row, _changes in sent] == ['Équipe Prod', None, None]


@pytest.mark.parametrize('kind', ['root', 'external'])
def test_a_ca_is_created_with_its_tag(auth_client, rows, kind):
    body = {'commonName': f'Tagged {uuid.uuid4().hex[:6]}', 'type': kind, 'keyAlgo': 'ECDSA', 'keySize': 'P-256'}
    r = auth_client.post(CAS, json={**body, 'tag': '  Site  Paris '})
    assert r.status_code == 201, r.data
    assert _tags(r.get_json()['data']) == ('Site Paris', 'Site Paris', False)
    assert auth_client.post(CAS, json={**body, 'tag': 'a\x07'}).status_code == 400


def test_writing_a_tag_needs_write_cas(scoped, rows):  # noqa: F811
    client = scoped.client(scoped=('read:cas',), permissions=('write:certificates', 'read:certificates'))
    assert client.patch(f'{CAS}/{scoped.ca1}', json={'tag': 'Mine'}).status_code == 403
    assert client.post(CAS, json={'commonName': 'x', 'tag': 'Mine'}).status_code == 403


# ---- import -----------------------------------------------------------------------------------

@pytest.mark.parametrize('route', [f'{CAS}/import', f'{CERTS}/import'])
def test_an_import_takes_a_tag_and_a_reimport_keeps_it(app, auth_client, route):
    cn = f'Tagged import {uuid.uuid4().hex[:6]}'
    form = {'pem_content': pem(make_cert(cn, new_key()))}

    def send(**extra):
        return auth_client.post(route, data={**form, **extra}, content_type='multipart/form-data')
    assert send(tag='x' * 65).status_code == 400
    r = send(tag=f' Import  {cn} ')
    assert r.status_code == 201, r.data
    ca_id = r.get_json()['data']['id']
    assert r.get_json()['data']['tag'] == f'Import {cn}'
    assert send().get_json()['data']['tag'] == f'Import {cn}'
    assert send(tag='Moved').get_json()['data']['tag'] == 'Moved'
    with app.app_context():
        details = [a.details for a in AuditLog.query.filter_by(action='ca_updated', resource_id=str(ca_id))]
    assert any(f'tag "Import {cn}" -> "Moved"' in d for d in details)


@pytest.mark.parametrize('route', [f'{CAS}/import', f'{CERTS}/import'])
def test_the_key_joining_a_ca_may_bring_a_tag(auth_client, route):
    cn, key = f'Key later {uuid.uuid4().hex[:6]}', new_key()
    cert, private = pem(make_cert(cn, key)), key_pem(key)

    def send(**form):
        return auth_client.post(route, data=form, content_type='multipart/form-data')
    assert send(pem_content=cert, tag='First').status_code == 201
    row = send(pem_content=cert + (private if isinstance(private, str) else private.decode()), tag='Second').get_json()
    assert row['data']['has_private_key'] and row['data']['tag'] == 'Second', row


@pytest.mark.parametrize('route', [f'{CAS}/import', f'{CERTS}/import'])
def test_the_certificate_of_a_waiting_ca_may_bring_a_tag(auth_client, route):
    from cryptography import x509
    cn = f'Waiting {uuid.uuid4().hex[:6]}'
    waiting = auth_client.post(CAS, json={'commonName': cn, 'type': 'external', 'keyAlgo': 'ECDSA', 'keySize': 'P-256',
                                          'tag': 'Before'}).get_json()['data']
    public = x509.load_pem_x509_csr(waiting['csr_pem'].encode())
    cert = pem(make_cert(cn, public, 'Outside Root', new_key()))
    r = auth_client.post(route, data={'pem_content': cert, 'tag': 'After'}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    row = r.get_json()['data']
    assert row['id'] == waiting['id'] and not row['pending'] and row['tag'] == 'After'


def test_smart_import_tags_the_cas_it_creates_and_no_other(app, auth_client, rows):
    rows('spelling', 'Partner')
    held, fresh, left = [pem(make_cert(f'Bundle {n} {uuid.uuid4().hex[:6]}', new_key())) for n in 'abc']
    r = auth_client.post(f'{CAS}/import', data={'pem_content': held, 'tag': 'Kept'}, content_type='multipart/form-data')
    held_id = r.get_json()['data']['id']

    def send(tag, picked):
        return auth_client.post('/api/v2/import/execute', json={
            'content': '\n'.join((held, fresh, left)), 'options': {'ca_tag': tag, 'selected_indices': picked}})
    refused = send(7, [0, 1]).get_json()['data']
    assert refused['success'] is False and 'tag' in refused['errors'][0] and refused['cas_imported'] == 0
    data = send(' partner ', [0, 1]).get_json()['data']
    assert data['cas_imported'] == 1, data
    with app.app_context():
        assert db.session.get(CA, held_id).tag == 'Kept'
        assert db.session.get(CA, data['imported_ids']['cas'][0]).tag == 'Partner'


# ---- filters ----------------------------------------------------------------------------------

def test_the_lists_filter_by_effective_tag(app, auth_client, rows):
    root = rows('root', 'Prod')
    leaf = rows('leaf', None, root)
    test = rows('test', 'Test, bench', root)
    bare = rows('bare')
    mine = {root, leaf, test, bare}
    cert = {ca: rows.cert(ca) for ca in mine}
    loose = {rows.cert(None)}
    with app.app_context():
        if db.engine.dialect.name == 'sqlite':  # a certificate whose CA is gone: PostgreSQL refuses the row
            loose.add(rows.cert(None, caref='gone'))

    def cas(query):
        return set(_listed(auth_client, query)) & mine
    assert cas('?ca_tag=prod') == {root, leaf}
    assert cas('?ca_tag=Prod&ca_tag=test,%20BENCH') == {root, leaf, test}
    assert cas('?ca_tag=') == {bare}
    assert cas('?ca_tag=&ca_tag=Prod') == {root, leaf, bare}
    assert _listed(auth_client, '?ca_tag=nobody') == {}

    run = rows.run
    assert _certs(auth_client, run) == {*cert.values(), *loose}
    assert _certs(auth_client, run, 'PROD') == {cert[root], cert[leaf]}
    assert _certs(auth_client, run, 'Prod', 'Test, bench') == {cert[root], cert[leaf], cert[test]}
    # Without a tag: under an untagged CA, or under no CA known here
    assert _certs(auth_client, run, '') == {cert[bare], *loose}
    assert _certs(auth_client, run, 'nobody') == set()
    # ANDed with the other filters
    assert _certs(auth_client, run, 'Prod', ca_id=leaf) == {cert[leaf]}
    assert _certs(auth_client, run, 'Prod', ca_id=bare) == set()
    assert _certs(auth_client, 'nothing-' + run, 'Prod') == set()


def test_two_spellings_by_case_folding_are_one_tag(auth_client, rows):
    """Unicode case folding: "ß" and "SS" are one, which lower case alone does not say."""
    street, other = rows('street', 'Hauptstraße'), rows('other')
    assert set(_listed(auth_client, '?ca_tag=HAUPTSTRASSE')) == {street}
    cert = rows.cert(street)
    assert _certs(auth_client, rows.run, 'hauptstrasse') == {cert}
    r = auth_client.patch(f'{CAS}/{other}', json={'tag': 'HAUPTSTRASSE'})
    assert r.get_json()['data']['tag'] == 'Hauptstraße'


def test_a_page_of_filtered_cas_counts_the_filtered_ones(auth_client, rows):
    tag = f'Paged {rows.run}'
    for i in range(3):
        rows(f'ca{i}', tag)
    r = auth_client.get(f'{CAS}?ca_tag={tag}&page=2&per_page=2').get_json()
    assert r['meta']['total'] == 3 and len(r['data']) == 1


def test_the_filter_never_widens_the_scope(app, auth_client, scoped):  # noqa: F811
    tag = f'Shared {uuid.uuid4().hex[:6]}'
    for ca in (scoped.ca1, scoped.ca2):
        assert auth_client.patch(f'{CAS}/{ca}', json={'tag': tag}).status_code == 200
    try:
        client = scoped.client(scoped=('read:certificates', 'read:cas'))

        def seen(query):
            r = client.get(CERTS + query)
            assert r.status_code == 200 and MARK.encode() not in r.data
            return {row['id'] for row in r.get_json()['data']}
        assert set(_listed(client, f'?ca_tag={tag}')) == {scoped.ca1}
        assert seen(f'?ca_tag={tag}') == {scoped.cert1}
        assert seen(f'?ca_tag={tag}&ca_id={scoped.ca2}') == set()
        assert seen('?ca_tag=') == set()
        assert _listed(client, '?ca_tag=') == {}
        assert {scoped.cert1, scoped.cert2} <= {
            row['id'] for row in auth_client.get(f'{CERTS}?ca_tag={tag}').get_json()['data']}
    finally:
        for ca in (scoped.ca1, scoped.ca2):
            auth_client.patch(f'{CAS}/{ca}', json={'tag': None})


def test_a_ca_the_caller_does_not_read_answers_no_tag_filter(app, auth_client, scoped):  # noqa: F811
    """Whether its certificates come back would tell a guessed tag, or that it has none."""
    tag = f'Guess {uuid.uuid4().hex[:6]}'
    with app.app_context():
        db.session.get(CA, scoped.ca1).tag = tag
        db.session.commit()
    reader = scoped.client(scoped=(), permissions=('read:certificates',))
    # Reads the certificates of every CA, and through read:cas the first CA only
    partial = scoped.client(scoped=('read:cas',), permissions=('read:certificates',))

    def certs(client, query=''):
        r = client.get(f'{CERTS}?per_page=100{query}')
        assert r.status_code == 200, r.data
        return {row['id'] for row in r.get_json()['data']} & {scoped.cert1, scoped.cert2}

    def picker(client, query=''):
        r = client.get(f'{CAS}?for=read:certificates{query}')
        assert r.status_code == 200, r.data
        return {row['id'] for row in r.get_json()['data']} & {scoped.ca1, scoped.ca2}
    try:
        for client in (reader, partial, auth_client):
            assert certs(client) == {scoped.cert1, scoped.cert2} and picker(client) == {scoped.ca1, scoped.ca2}
        for query in (f'&ca_tag={tag}', '&ca_tag=', f'&ca_tag=&ca_tag={tag}'):
            assert certs(reader, query) == set() and picker(reader, query) == set()
        assert certs(partial, f'&ca_tag={tag}') == {scoped.cert1} and picker(partial, f'&ca_tag={tag}') == {scoped.ca1}
        assert certs(partial, '&ca_tag=') == set() and picker(partial, '&ca_tag=') == set()
        assert certs(auth_client, '&ca_tag=') == {scoped.cert2} and picker(auth_client, '&ca_tag=') == {scoped.ca2}
    finally:
        with app.app_context():
            db.session.get(CA, scoped.ca1).tag = None
            db.session.commit()


def test_a_tag_is_listed_only_from_the_cas_the_caller_reads(app, auth_client, scoped):  # noqa: F811
    hidden, seen = f'{MARK} tag', f'Seen {uuid.uuid4().hex[:6]}'
    with app.app_context():
        db.session.get(CA, scoped.ca1).tag, db.session.get(CA, scoped.ca2).tag = seen, hidden
        db.session.commit()
    try:
        r = scoped.client(scoped=('read:certificates', 'read:cas')).get(CAS)
        assert {row['effective_tag'] for row in r.get_json()['data']} == {seen}
        assert MARK.encode() not in r.data
        # A picker's row, for a caller without read:cas, carries no tag
        picker = scoped.client(scoped=('read:certificates',)).get(f'{CAS}?for=read:certificates').get_json()['data']
        assert picker and not any('tag' in key for row in picker for key in row)
    finally:
        with app.app_context():
            db.session.get(CA, scoped.ca1).tag = db.session.get(CA, scoped.ca2).tag = None
            db.session.commit()

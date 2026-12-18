"""The parent proposed to a CA whose signature cannot be checked here is named only within the
caller's read:cas scope (#504): completion warnings, import notices and ``parent_candidate``.
write:cas holds read:cas on every CA, so a writer is told every name whatever its read:cas limit;
a reader limited without write:cas is not. Runs on PostgreSQL too through UCM_TEST_APP_PG_URL."""
import base64
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from tests.ca_scope_support import World
from tests.conftest import get_json
from tests.test_ca_parent_confirmation import ROUTE, _gost_pem, _import, _rsa_pem, _serial
from tests.test_smart_import_pending_ca import _pending

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

UNNAMED = 'Issuing CA is not linked, signature not verifiable here'


@pytest.fixture
def world(app):
    made = World(app)
    yield made
    made.clean()


@pytest.fixture
def setting(app, auth_client):
    """A GOST root stored under a name its CN does not carry, a CA waiting for a certificate it signed."""
    tag, ski = uuid.uuid4().hex[:8], uuid.uuid4().bytes
    root_cn, hidden = f'Gost Scope CN {tag}', f'Hidden Root {tag}'
    root = _import(auth_client, _gost_pem(root_cn, serial=_serial(), ski=ski), name=hidden)
    key = rsa.generate_private_key(65537, 2048)
    sub_cn = f'Gost Scope Sub {tag}'
    pending_id = _pending(app, sub_cn, key)

    def signed(cn=sub_cn, signer_key=key):
        return _gost_pem(cn, root_cn, serial=_serial(), aki=ski, key=signer_key)
    return {'root': root, 'hidden': hidden, 'pending_id': pending_id, 'signed': signed, 'ski': ski,
            'root_cn': root_cn, 'tag': tag}


def _client(world, read_ids, writer=True):
    """write:certificates on every CA, read:cas on *read_ids* only; write:cas on every CA when *writer*."""
    role = world.role(permissions=['write:certificates', 'read:certificates'] + (['write:cas'] if writer else []),
                      scoped=['read:cas'], ca_ids=read_ids)
    client, _ = world.login(world.user(custom_role=role))
    return client


def _install(client, ca_id, pem):
    r = client.post(f'/api/v2/cas/{ca_id}/certificate', data={'pem_content': pem},
                    content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    return r


@pytest.fixture
def announced(monkeypatch):
    """The CA dicts given to the ca.updated webhook."""
    from services import webhook_service
    seen = []
    real = webhook_service.emit_ca_updated
    monkeypatch.setattr(webhook_service, 'emit_ca_updated',
                        lambda ca, *a, **kw: (seen.append(dict(ca)), real(ca, *a, **kw)))
    return seen


class TestInstallRoute:
    def test_a_writer_is_told_the_parent_a_limited_reader_is_not(self, world, setting, announced):
        r = _install(_client(world, [setting['pending_id']]), setting['pending_id'], setting['signed']())

        data = get_json(r)['data']
        assert [w for w in data['warnings'] if f'"{setting["hidden"]}" is not linked' in w], data['warnings']
        assert data['parent_candidate']['name'] == setting['hidden']
        [ca] = announced
        assert ca['parent_candidate']['name'] == setting['hidden']

        r = _client(world, [setting['pending_id']], writer=False).get(f"/api/v2/cas/{setting['pending_id']}")
        assert r.status_code == 200, r.data
        assert get_json(r)['data']['parent_candidate'] is None
        assert setting['hidden'].encode() not in r.data

    def test_the_ca_import_names_the_parent_to_a_writer(self, world, setting):
        client = _client(world, [setting['pending_id']])
        r = client.post('/api/v2/cas/import', data={'pem_content': setting['signed']()},
                        content_type='multipart/form-data')
        assert r.status_code == 200, r.data
        data = get_json(r)['data']
        assert data['id'] == setting['pending_id'], data
        candidate = data['parent_candidate']
        assert (candidate['id'], candidate['name']) == (setting['root']['id'], setting['hidden']), data

    def test_a_parent_within_the_read_scope_is_named(self, world, setting, announced):
        client = _client(world, [setting['pending_id'], setting['root']['id']])

        data = get_json(_install(client, setting['pending_id'], setting['signed']()))['data']

        assert [w for w in data['warnings'] if f'"{setting["hidden"]}" is not linked' in w], data['warnings']
        assert data['parent_candidate']['id'] == setting['root']['id']
        assert data['parent_candidate']['name'] == setting['hidden']
        r = client.get(f"/api/v2/cas/{setting['pending_id']}")
        assert get_json(r)['data']['parent_candidate']['name'] == setting['hidden']


def _opnsense(client, monkeypatch, rows):
    from api.v2 import import_opnsense
    from tests.test_opnsense_import import _Session
    monkeypatch.setattr(import_opnsense, 'create_session', lambda verify_ssl=True: _Session(rows, []))
    r = client.post('/api/v2/import/opnsense/import', json={
        'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'verify_ssl': False, 'items': []})
    assert r.status_code == 200, r.data
    return r


def _row(pem, descr):
    return {'uuid': str(uuid.uuid4()), 'refid': uuid.uuid4().hex[:13], 'descr': descr,
            'crt': base64.b64encode(pem.encode()).decode(), 'serial': '1'}


class TestImports:
    @pytest.mark.parametrize('reads_root', [False, True])
    def test_opnsense_names_the_parent_to_a_writer(self, app, world, setting, monkeypatch, reads_root):
        client = _client(world, [setting['pending_id']] + ([setting['root']['id']] if reads_root else []))
        new_cn = f"Gost Scope New {setting['tag']}"
        rows = [_row(setting['signed'](), f"completed {setting['tag']}"),
                _row(setting['signed'](new_cn, rsa.generate_private_key(65537, 2048)), f"created {setting['tag']}")]

        data = get_json(_opnsense(client, monkeypatch, rows))['data']

        assert [e for e in data['errors'] if f'"{setting["hidden"]}" is not linked' in e], data['errors']
        assert len(data['unverifiable_parents']) == 1, data
        [notice] = data['unverifiable_parents']
        assert notice['candidate'] == {'id': setting['root']['id'], 'name': setting['hidden']}

    def test_smart_import_names_the_parent_to_a_writer(self, app, world, setting):
        client = _client(world, [setting['pending_id']])
        new_cn = f"Gost Scope New {setting['tag']}"
        content = setting['signed']() + setting['signed'](new_cn, rsa.generate_private_key(65537, 2048))

        r = client.post('/api/v2/import/execute', json={'content': content, 'options': {'import_cas': True}})

        assert r.status_code == 200, r.data
        data = get_json(r)['data']
        assert data['cas_completed'] == 1 and data['cas_imported'] == 1, data
        assert not [w for w in data['warnings'] if UNNAMED in w], data['warnings']
        [notice] = data['unverifiable_parents']
        assert notice['candidate'] == {'id': setting['root']['id'], 'name': setting['hidden']}
        assert notice['ca_name'] == new_cn

    def test_outside_a_request_the_parent_is_named(self, app, setting):
        from models import CA, db
        from services.ca import parent_confirmation
        with app.app_context():
            ca = db.session.get(CA, setting['root']['id'])
            child = CA(refid=str(uuid.uuid4()), descr='detached', serial=0,
                       crt=base64.b64encode(setting['signed']().encode()).decode())
            # Not stored: notices reads the certificate only
            child.id = -1
            [notice] = parent_confirmation.notices([child])
            assert notice['candidate'] == {'id': ca.id, 'name': setting['hidden']}
            db.session.rollback()


def test_the_reader_helper_leaves_a_dict_without_candidate_alone(app):
    from services.ca import parent_confirmation
    with app.test_request_context('/'):
        data = {'id': 1, 'parent_candidate': None}
        assert parent_confirmation.for_reader(data) is data


@pytest.fixture
def confirmable(app, auth_client):
    """A GOST root and a CA it proposes as parent to, another GOST root, and RSA roots whose key
    refuses or verifies a CA left unlinked; every parent stored under a name its CN does not carry."""
    tag = uuid.uuid4().hex[:8]
    names = {k: f'Hidden {k} {tag}' for k in ('root', 'other', 'bad', 'good')}
    ski = uuid.uuid4().bytes
    root = _import(auth_client, _gost_pem(f'Conf Root {tag}', serial=_serial(), ski=ski), name=names['root'])
    child = _import(auth_client, _gost_pem(f'Conf Child {tag}', f'Conf Root {tag}', serial=_serial(), aki=ski))
    other = _import(auth_client, _gost_pem(f'Conf Other {tag}', serial=_serial()), name=names['other'])
    key, wrong = rsa.generate_private_key(65537, 2048), rsa.generate_private_key(65537, 2048)
    bad = _import(auth_client, _rsa_pem(f'Conf Bad {tag}', key, serial=_serial()), name=names['bad'])
    bad_child = _import(auth_client, _rsa_pem(f'Conf Bad Child {tag}', wrong, f'Conf Bad {tag}', wrong,
                                              serial=_serial()))
    good = _import(auth_client, _rsa_pem(f'Conf Good {tag}', wrong, serial=_serial()), name=names['good'])
    good_child = _import(auth_client, _rsa_pem(f'Conf Good Child {tag}', key, f'Conf Good {tag}', wrong,
                                               serial=_serial()))
    from models import CA, db
    with app.app_context():
        # Left unlinked, as a CA imported before its parent and never repaired is
        db.session.get(CA, good_child['id']).caref = None
        db.session.commit()
    ids = {'root': root['id'], 'child': child['id'], 'other': other['id'], 'bad': bad['id'],
           'bad_child': bad_child['id'], 'good': good['id'], 'good_child': good_child['id']}
    return ids, names


def _post_confirm(client, child_id, parent_id):
    return client.post(ROUTE.format(child_id), json={'parent_id': parent_id, 'confirm': True})


def _last_details(app, action, ca_id):
    from models.audit_log import AuditLog
    with app.app_context():
        row = (AuditLog.query.filter_by(action=action, resource_type='ca', resource_id=str(ca_id))
               .order_by(AuditLog.id.desc()).first())
        return row.details if row else None


class TestConfirmationRoute:
    """write:cas holds read:cas on every CA: a read:cas limited to the child has no effect (#504)."""

    def test_a_writer_confirms_a_parent_outside_its_read_limit(self, app, world, confirmable):
        ids, names = confirmable
        client = _client(world, [ids['child']])
        absent = _post_confirm(client, ids['child'], 10 ** 9)
        assert absent.status_code == 404 and get_json(absent)['message'] == 'Parent CA not found', absent.data

        r = _post_confirm(client, ids['child'], ids['root'])
        assert r.status_code == 200 and f'linked under "{names["root"]}"' in get_json(r)['message'], r.data
        from models import CA, db
        with app.app_context():
            assert db.session.get(CA, ids['child']).caref == db.session.get(CA, ids['root']).refid

        r = client.delete(ROUTE.format(ids['child']), json={'confirm': True})
        assert r.status_code == 200 and f'no longer linked under "{names["root"]}"' in get_json(r)['message'], r.data
        assert names['root'] in _last_details(app, 'ca_parent_unconfirmed', ids['child'])

    def test_the_refusals_name_the_parents_to_a_writer(self, world, confirmable):
        ids, names = confirmable
        for child, parent in [('bad_child', 'bad'), ('good_child', 'good')]:
            r = _post_confirm(_client(world, [ids[child]]), ids[child], ids[parent])
            assert r.status_code == 409 and f'"{names[parent]}"' in get_json(r)['message'], r.data
        r = _post_confirm(_client(world, [ids['child']]), ids['child'], ids['other'])
        message = get_json(r)['message']
        assert r.status_code == 409 and f'"{names["other"]}" is not the proposed parent' in message, message
        assert f'the proposed parent is "{names["root"]}"' in message, message

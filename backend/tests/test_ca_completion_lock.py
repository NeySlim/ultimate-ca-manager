"""Every decision of a CA certificate installation is read again under the CA row lock (#504).

The races are simulated deterministically: lock_ca_row is replaced by a version that first writes,
in raw SQL, what a concurrent request committed meanwhile, then takes the real lock. A second set
of tests proves the lock itself blocks another connection, without relying on timing.
"""
import base64
import threading
from contextlib import nullcontext

import pytest
from sqlalchemy import text, update
from sqlalchemy.exc import OperationalError

from tests.conftest import get_json
from tests.test_ca_import_later_certificate import _ca, _code, _post, _signed, _state, _upload
from tests.test_smart_import_pending_ca import _enc, _gen, _pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

ROUTES = ['upload', '/api/v2/cas/import', '/api/v2/certificates/import', 'smart']
OFFLINE_PWD = 'OfflineP@ss2026!'


def _tag(route):
    return route.replace('/api/v2/', '').replace('/', ' ')


def _b64(cert):
    return base64.b64encode(_pem(cert).encode()).decode()


def _race(monkeypatch, ca_id, commit=True, **values):
    """lock_ca_row that first commits, for another request, *values* on the CA row *ca_id*. Without
    *commit* the write is not flushed with ours: what this request left pending is written over it
    at the lock, as a real concurrent commit would be, but our rollback undoes it."""
    import services.import_service as import_service
    real, raced = import_service.lock_ca_row, []

    def lock(row_id):
        from models import db, CA
        if row_id == ca_id and not raced:
            raced.append(row_id)
            statement = update(CA.__table__).where(CA.__table__.c.id == ca_id).values(**values)
            if commit:
                db.session.execute(statement)
                db.session.commit()  # the other request's commit: our rollback does not undo it
            else:
                db.session.connection().execute(statement)
        return real(row_id)
    monkeypatch.setattr(import_service, 'lock_ca_row', lock)
    return raced


def _send(auth_client, route, ca_id, cert, **form):
    if route == 'upload':
        return _upload(auth_client, ca_id, cert)
    if route == 'smart':
        return auth_client.post('/api/v2/import/execute', json={'content': _pem(cert), 'options': {'import_cas': True}})
    if form:
        return auth_client.post(route, data={'pem_content': _pem(cert), **form}, content_type='multipart/form-data')
    return _post(auth_client, route, cert)


def _assert_refused(response, route, code, words):
    if route == 'smart':
        assert response.status_code == 200, response.data
        result = get_json(response)['data']
        assert result['success'] is False and result['cas_completed'] == 0, result
        assert any(words in e for e in result['errors']), result
        return
    assert response.status_code == 409, response.data
    assert _code(response) == code, response.data
    assert words in get_json(response)['message'], response.data


def _audits(app, ca_id):
    with app.app_context():
        from models import AuditLog
        return sorted(a.action for a in AuditLog.query.filter_by(resource_id=str(ca_id)).all())


@pytest.fixture
def announced(monkeypatch):
    from services import webhook_service
    sent = []
    monkeypatch.setattr(webhook_service, 'emit_ca_updated', lambda ca_dict, **kw: sent.append(ca_dict['id']))
    return sent


# --- A: the key changed between the key check and the lock ---------------------------------------

@pytest.mark.parametrize('route', ROUTES)
def test_a_key_replaced_before_the_lock_refuses_and_keeps_the_new_pair(app, auth_client, monkeypatch, route):
    """C3 and its new key K' installed meanwhile: C2 of the old key K is refused, (C3, K') stays."""
    cn = f'Lock Key {_tag(route)} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, held_days=200)
    other = _gen()
    c3, other_prv = _signed(cn, other, root, root_key, 5), _enc(other)
    raced = _race(monkeypatch, ca_id, crt=_b64(c3), serial_number=str(c3.serial_number), prv=other_prv)
    r = _send(auth_client, route, ca_id, _signed(cn, key, root, root_key, 10))
    assert raced, 'the CA row was never locked'
    _assert_refused(r, route, 'ca_key_changed', 'The key of this CA changed during the import')
    after = _state(app, ca_id)
    assert (after['crt'], after['prv']) == (_b64(c3), other_prv)


@pytest.mark.parametrize('route', ['/api/v2/cas/import', '/api/v2/certificates/import', 'smart'])
def test_a_key_given_meanwhile_to_a_keyless_ca_is_not_overwritten(app, auth_client, monkeypatch, route):
    """The key arriving with the certificate is written under the lock only: never flushed over a key
    the CA took meanwhile, so the change is seen and refused."""
    from tests.test_ca_import_later_certificate import _key_pem
    cn = f'Lock Keyless {_tag(route)} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, keyless=True, held_days=200)
    raced = _race(monkeypatch, ca_id, commit=False, prv=_enc(_gen()))
    content = _pem(_signed(cn, key, root, root_key, 10)) + _key_pem(key)
    if route == 'smart':
        r = auth_client.post('/api/v2/import/execute', json={'content': content, 'options': {'import_cas': True}})
    else:
        r = auth_client.post(route, data={'pem_content': content}, content_type='multipart/form-data')
    assert raced, 'the CA row was never locked'
    _assert_refused(r, route, 'ca_key_changed', 'The key of this CA changed during the import')
    assert _state(app, ca_id)['prv'] is None  # the simulated write is rolled back with ours


# --- B: the very certificate was installed by another request ------------------------------------

@pytest.mark.parametrize('route, csr', [('upload', True), ('/api/v2/cas/import', True),
                                        ('/api/v2/certificates/import', True), ('/api/v2/cas/import', False),
                                        ('/api/v2/certificates/import', False), ('smart', True)])
def test_the_same_certificate_installed_meanwhile_is_already_installed(app, auth_client, monkeypatch, announced,
                                                                        route, csr):
    """Two deposits of C2: the second answers as the sequential case does, with no audit or webhook."""
    cn = f'Lock Same {_tag(route)} {csr} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=csr, held_days=200)
    c2 = _signed(cn, key, root, root_key, 10)
    raced = _race(monkeypatch, ca_id, crt=_b64(c2), serial_number=str(c2.serial_number), csr=None)
    audits, prv = _audits(app, ca_id), _state(app, ca_id)['prv']
    r = _send(auth_client, route, ca_id, c2)
    assert raced, 'the CA row was never locked'
    assert r.status_code == 200, r.data
    if route == 'smart':
        result = get_json(r)['data']
        assert result['success'] is True and result['cas_completed'] == 0 and result['cas_imported'] == 0, result
    else:
        assert get_json(r)['message'] == 'CA certificate already installed', r.data
    after = _state(app, ca_id)
    assert after['crt'] == _b64(c2) and after['csr'] is None and after['prv'] == prv
    assert _audits(app, ca_id) == audits
    assert announced == []


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_the_same_certificate_installed_meanwhile_keeps_the_labels_given(app, auth_client, monkeypatch, announced,
                                                                         path):
    cn = f'Lock Labels {_tag(path)} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, held_days=200)
    c2 = _signed(cn, key, root, root_key, 10)
    _race(monkeypatch, ca_id, crt=_b64(c2), serial_number=str(c2.serial_number), csr=None)
    audits = _audits(app, ca_id)
    r = _send(auth_client, path, ca_id, c2, name='Lock Renamed 504', description='Lock described')
    assert r.status_code == 200, r.data
    assert get_json(r)['message'] == 'CA certificate already installed', r.data
    after = _state(app, ca_id)
    assert (after['descr'], after['description']) == ('Lock Renamed 504', 'Lock described')
    assert _audits(app, ca_id) == sorted(audits + ['ca_updated'])
    assert announced == [ca_id]


# --- C: the CA was taken offline meanwhile, or is offline ----------------------------------------

@pytest.mark.parametrize('route', ROUTES)
def test_a_ca_taken_offline_before_the_lock_is_refused(app, auth_client, monkeypatch, route):
    cn = f'Lock Offline {_tag(route)} 504'
    ca_id, held, key, root, root_key = _ca(app, cn, held_days=200)
    raced = _race(monkeypatch, ca_id, offline=True, offline_mode='password_protected')
    r = _send(auth_client, route, ca_id, _signed(cn, key, root, root_key, 10))
    assert raced, 'the CA row was never locked'
    _assert_refused(r, route, 'ca_offline', 'CA is offline')
    assert _state(app, ca_id)['crt'] == _b64(held)


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_an_offline_ca_without_its_key_does_not_take_the_key_given_with_its_certificate(app, auth_client, path):
    """An offline CA whose key was exported to a file stays keyless: the import is a 409."""
    from tests.test_ca_import_later_certificate import _key_pem
    cn = f'Lock Exported {_tag(path)} 504'
    ca_id, held, key, root, root_key = _ca(app, cn, held_days=200)
    with app.app_context():
        from models import db, CA
        row = db.session.get(CA, ca_id)
        row.prv, row.offline, row.offline_mode = None, True, 'file_exported'
        db.session.commit()
    c2 = _signed(cn, key, root, root_key, 10)
    r = auth_client.post(path, data={'pem_content': _pem(c2) + _key_pem(key)}, content_type='multipart/form-data')
    assert r.status_code == 409, r.data
    assert _code(r) == 'ca_offline', r.data
    after = _state(app, ca_id)
    assert after['prv'] is None and after['crt'] == _b64(held)


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_an_offline_ca_with_no_renewal_request_does_not_take_a_certificate_and_its_key(app, auth_client, path):
    """The update path (no CSR) refuses an offline CA too: no certificate, no key written."""
    from tests.test_ca_import_later_certificate import _key_pem
    cn = f'Lock Exported NoCsr {_tag(path)} 504'
    ca_id, held, key, root, root_key = _ca(app, cn, csr=False, held_days=200)
    with app.app_context():
        from models import db, CA
        row = db.session.get(CA, ca_id)
        row.prv, row.offline, row.offline_mode = None, True, 'file_exported'
        db.session.commit()
    c2 = _signed(cn, key, root, root_key, 10)
    r = auth_client.post(path, data={'pem_content': _pem(c2) + _key_pem(key)}, content_type='multipart/form-data')
    assert r.status_code == 409, r.data
    assert _code(r) == 'ca_offline', r.data
    after = _state(app, ca_id)
    assert after['prv'] is None and after['crt'] == _b64(held)


@pytest.mark.parametrize('with_key', [True, False])
@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_a_ca_with_no_renewal_request_taken_offline_before_the_lock_is_refused(app, auth_client, monkeypatch, path,
                                                                               with_key):
    from tests.test_ca_import_later_certificate import _key_pem
    cn = f'Lock Offline NoCsr {_tag(path)} {with_key} 504'
    ca_id, held, key, root, root_key = _ca(app, cn, csr=False, held_days=200)
    raced = _race(monkeypatch, ca_id, offline=True, offline_mode='file_exported', prv=None)
    content = _pem(_signed(cn, key, root, root_key, 10)) + (_key_pem(key) if with_key else '')
    r = auth_client.post(path, data={'pem_content': content}, content_type='multipart/form-data')
    assert raced, 'the CA row was never locked'
    _assert_refused(r, path, 'ca_offline', 'CA is offline')
    after = _state(app, ca_id)
    assert after['prv'] is None and after['crt'] == _b64(held)


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_a_renewal_request_made_before_the_lock_is_not_kept_by_the_update(app, auth_client, monkeypatch, path):
    """The update path was chosen with no request: one stored meanwhile is a 409, never left outstanding."""
    from tests.test_smart_import_pending_ca import _csr_b64
    cn = f'Lock Csr Meanwhile {_tag(path)} 504'
    ca_id, held, key, root, root_key = _ca(app, cn, csr=False, held_days=200)
    csr = _csr_b64(cn, key)
    raced = _race(monkeypatch, ca_id, csr=csr)
    r = _send(auth_client, path, ca_id, _signed(cn, key, root, root_key, 10))
    assert raced, 'the CA row was never locked'
    _assert_refused(r, path, 'ca_changed', 'changed meanwhile')
    after = _state(app, ca_id)
    assert (after['crt'], after['csr']) == (_b64(held), csr)


def _assert_already_installed(response, route):
    assert response.status_code == 200, response.data
    if route == 'smart':
        result = get_json(response)['data']
        assert result['success'] is True and result['cas_completed'] == 0 and result['cas_imported'] == 0, result
    else:
        assert get_json(response)['message'] == 'CA certificate already installed', response.data


def _offline_holding(app, ca_id, cert):
    with app.app_context():
        from models import db, CA
        row = db.session.get(CA, ca_id)
        row.crt, row.serial_number, row.csr = _b64(cert), str(cert.serial_number), None
        row.offline, row.offline_mode = True, 'password_protected'
        db.session.commit()


@pytest.mark.parametrize('raced', [False, True])
@pytest.mark.parametrize('route', ROUTES)
def test_the_certificate_an_offline_ca_holds_is_already_installed_with_or_without_a_race(
        app, auth_client, monkeypatch, announced, route, raced):
    """Held before offline, under the lock as in the routes: the same 200, nothing written."""
    cn = f'Lock Offline Held {_tag(route)} {raced} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, held_days=200)
    c2 = _signed(cn, key, root, root_key, 10)
    if raced:
        hit = _race(monkeypatch, ca_id, crt=_b64(c2), serial_number=str(c2.serial_number), csr=None,
                    offline=True, offline_mode='password_protected')
    else:
        _offline_holding(app, ca_id, c2)
    before, audits = _state(app, ca_id), _audits(app, ca_id)
    r = _send(auth_client, route, ca_id, c2)
    assert not raced or hit, 'the CA row was never locked'
    _assert_already_installed(r, route)
    expected = {**before, 'crt': _b64(c2), 'serial_number': str(c2.serial_number), 'csr': None}
    assert _state(app, ca_id) == expected
    assert _audits(app, ca_id) == audits and announced == []


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_the_certificate_installed_meanwhile_on_a_ca_taken_offline_is_already_installed_on_the_update(
        app, auth_client, monkeypatch, announced, path):
    """No renewal request: the update path reads the held certificate before offline too."""
    cn = f'Lock Offline Held NoCsr {_tag(path)} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False, held_days=200)
    c2 = _signed(cn, key, root, root_key, 10)
    hit = _race(monkeypatch, ca_id, crt=_b64(c2), serial_number=str(c2.serial_number),
                offline=True, offline_mode='password_protected')
    before, audits = _state(app, ca_id), _audits(app, ca_id)
    r = _send(auth_client, path, ca_id, c2)
    assert hit, 'the CA row was never locked'
    _assert_already_installed(r, path)
    assert _state(app, ca_id) == {**before, 'crt': _b64(c2), 'serial_number': str(c2.serial_number)}
    assert _audits(app, ca_id) == audits and announced == []


@pytest.mark.parametrize('raced', [False, True])
@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_the_labels_given_with_the_certificate_an_offline_ca_holds_are_not_applied(
        app, auth_client, monkeypatch, announced, path, raced):
    cn = f'Lock Offline Labels {_tag(path)} {raced} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, held_days=200)
    c2 = _signed(cn, key, root, root_key, 10)
    if raced:
        _race(monkeypatch, ca_id, crt=_b64(c2), serial_number=str(c2.serial_number), csr=None,
              offline=True, offline_mode='password_protected')
    else:
        _offline_holding(app, ca_id, c2)
    before, audits = _state(app, ca_id), _audits(app, ca_id)
    r = _send(auth_client, path, ca_id, c2, name='Lock Offline Renamed 504', description='Lock offline described')
    _assert_already_installed(r, path)
    expected = {**before, 'crt': _b64(c2), 'serial_number': str(c2.serial_number), 'csr': None}
    assert _state(app, ca_id) == expected
    assert _audits(app, ca_id) == audits and announced == []


# --- Offline and restore decide on the locked row ------------------------------------------------

def test_taking_offline_a_ca_taken_offline_meanwhile_is_refused(app, auth_client, monkeypatch):
    ca_id, *_ = _ca(app, 'Lock Take Offline 504', csr=False)
    marker = _enc(_gen())
    raced = _race(monkeypatch, ca_id, offline=True, offline_mode='password_protected', prv=marker)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/offline', json={'password': OFFLINE_PWD, 'mode': 'file_exported'})
    assert raced, 'the CA row was never locked'
    assert r.status_code == 409, r.data
    after = _state(app, ca_id)
    assert after['prv'] == marker


def test_restoring_a_ca_restored_meanwhile_is_refused(app, auth_client, monkeypatch):
    ca_id, *_ = _ca(app, 'Lock Restore 504', csr=False)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/offline', json={'password': OFFLINE_PWD})
    assert r.status_code == 200, r.data
    marker = _enc(_gen())
    raced = _race(monkeypatch, ca_id, offline=False, offline_mode=None, prv=marker)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/restore', json={'password': OFFLINE_PWD})
    assert raced, 'the CA row was never locked'
    assert r.status_code == 409, r.data
    assert _state(app, ca_id)['prv'] == marker


@pytest.mark.parametrize('changed', ['prv', 'offline_mode', 'crt'])
def test_restoring_a_ca_changed_meanwhile_but_still_offline_is_refused(app, auth_client, monkeypatch, changed):
    """The CA stays offline: only the key, the mode or the certificate the restore decided on changed."""
    cn = f'Lock Restore Changed {changed} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/offline', json={'password': OFFLINE_PWD})
    assert r.status_code == 200, r.data
    newer = _signed(cn, key, root, root_key, 1)
    value = {'prv': _enc(_gen()), 'offline_mode': 'file_exported', 'crt': _b64(newer)}[changed]
    raced = _race(monkeypatch, ca_id, **{changed: value})
    r = auth_client.post(f'/api/v2/cas/{ca_id}/restore', json={'password': OFFLINE_PWD})
    assert raced, 'the CA row was never locked'
    assert r.status_code == 409, r.data
    assert _code(r) == 'ca_changed', r.data
    with app.app_context():
        from models import db, CA
        db.session.expire_all()
        row = db.session.get(CA, ca_id)
        assert row.offline and getattr(row, changed) == value


# --- The renewal request is stored only on the state it was signed from --------------------------

def test_a_renewal_request_signed_before_a_certificate_change_is_refused(app, auth_client, monkeypatch):
    cn = 'Lock Renew Csr 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False)
    newer = _signed(cn, key, root, root_key, 1)
    raced = _race(monkeypatch, ca_id, crt=_b64(newer), serial_number=str(newer.serial_number))
    r = auth_client.post(f'/api/v2/cas/{ca_id}/renew-csr', json={})
    assert raced, 'the CA row was never locked'
    assert r.status_code == 409, r.data
    assert _code(r) == 'ca_changed', r.data
    after = _state(app, ca_id)
    assert after['csr'] is None and after['crt'] == _b64(newer)


# --- D: convert-to-cross reads the record and its root under their locks -------------------------

def test_convert_to_cross_keeps_a_certificate_installed_meanwhile(app, auth_client, monkeypatch):
    from models import CA, db
    from models.ca_cross_certificate import CACrossCertificate
    from tests.fixtures.cross_pki import make_cert
    from tests.test_cross_repair import _world
    pki, ids = _world(app)
    meanwhile = make_cert(pki.name_b, pki.key_b, pki.name_a, pki.key_a, days=500)
    raced = _race(monkeypatch, ids['x'], crt=_b64(meanwhile), serial_number=str(meanwhile.serial_number))
    r = auth_client.post(f"/api/v2/cas/{ids['x']}/convert-to-cross", json={})
    assert raced, 'the record was never locked'
    assert r.status_code in (200, 409), r.data
    with app.app_context():
        held = {row.serial_number for row in CACrossCertificate.query.filter_by(ca_id=ids['b']).all()}
        record = db.session.get(CA, ids['x'])
        kept = held | ({record.serial_number} if record is not None else set())
    assert str(meanwhile.serial_number) in kept, (r.data, kept)


def test_convert_to_cross_decides_the_root_key_on_the_locked_root(app, auth_client, monkeypatch):
    """A key given to the root meanwhile is the root's: the duplicate's key does not overwrite it."""
    from models import CA, db
    from tests.test_cross_repair import _world
    pki, ids = _world(app)
    marker = _enc(_gen())
    raced = _race(monkeypatch, ids['b'], prv=marker)
    r = auth_client.post(f"/api/v2/cas/{ids['x']}/convert-to-cross", json={})
    assert raced, 'the root was never locked'
    assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(CA, ids['b']).prv == marker


# --- A deadlock is a 409 to retry, never a 500 -------------------------------------------------

def _deadlock(monkeypatch):
    import services.import_service as import_service

    class Deadlock(Exception):
        sqlstate = '40P01'

    def lock(row_id):
        raise OperationalError('SELECT ... FOR UPDATE', {}, Deadlock())
    monkeypatch.setattr(import_service, 'lock_ca_row', lock)


@pytest.mark.parametrize('route', ['upload', '/api/v2/cas/import', '/api/v2/certificates/import', 'convert',
                                   'offline', 'renew'])
def test_a_deadlock_under_the_ca_lock_answers_409_try_again(app, auth_client, monkeypatch, route):
    cn = f'Lock Deadlock {_tag(route)} 504'
    ca_id, held, key, root, root_key = _ca(app, cn, held_days=200, csr=route != 'offline')
    before = _state(app, ca_id)
    _deadlock(monkeypatch)
    if route == 'convert':
        from tests.test_cross_repair import _world
        _, ids = _world(app)
        r = auth_client.post(f"/api/v2/cas/{ids['x']}/convert-to-cross", json={})
    elif route == 'offline':
        r = auth_client.post(f'/api/v2/cas/{ca_id}/offline', json={'password': OFFLINE_PWD})
    elif route == 'renew':
        r = auth_client.post(f'/api/v2/cas/{ca_id}/renew-csr', json={})
    else:
        r = _send(auth_client, route, ca_id, _signed(cn, key, root, root_key, 10))
    assert r.status_code == 409, r.data
    assert 'Try again' in get_json(r)['message'], r.data
    assert _state(app, ca_id) == before


@pytest.mark.parametrize('module, path', [('api.v2.cas.import_', '/api/v2/cas/import'),
                                          ('api.v2.certificates.cert_import', '/api/v2/certificates/import')])
def test_a_deadlock_at_the_commit_of_the_update_answers_409_try_again(app, auth_client, monkeypatch, module, path):
    """The parent's lock is taken at the flush (models/ca_parent_lock.py): its deadlock surfaces at the commit."""
    import importlib
    from models import db
    route = importlib.import_module(module)
    real_update, real_commit, armed = route.update_ca_from_import, db.session.commit, []

    class Deadlock(Exception):
        sqlstate = '40P01'

    def update(*args, **kwargs):
        armed.append(True)
        return real_update(*args, **kwargs)

    def commit():
        if armed:
            armed.clear()
            raise OperationalError('COMMIT', {}, Deadlock())
        return real_commit()
    monkeypatch.setattr(route, 'update_ca_from_import', update)
    monkeypatch.setattr(db.session, 'commit', commit)
    cn = f'Lock Deadlock Commit {_tag(path)} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False, held_days=200)
    before = _state(app, ca_id)
    r = _send(auth_client, path, ca_id, _signed(cn, key, root, root_key, 10))
    assert r.status_code == 409, r.data
    assert 'Try again' in get_json(r)['message'], r.data
    monkeypatch.undo()
    assert _state(app, ca_id) == before


def test_a_deadlock_in_the_smart_import_cancels_it_with_try_again(app, auth_client, monkeypatch):
    cn = 'Lock Deadlock smart 504'
    ca_id, _, key, root, root_key = _ca(app, cn, held_days=200)
    before = _state(app, ca_id)
    _deadlock(monkeypatch)
    r = _send(auth_client, 'smart', ca_id, _signed(cn, key, root, root_key, 10))
    assert r.status_code == 200, r.data
    result = get_json(r)['data']
    assert result['success'] is False and any('Try again' in e for e in result['errors']), result
    assert _state(app, ca_id) == before


# --- The lock blocks another connection until the commit ------------------------------------------

def _own_database(app, tmp_path):
    """SQLite: a database file of its own, so that another connection is another connection."""
    from models import db
    with app.app_context():
        if db.engine.dialect.name != 'sqlite':
            return nullcontext()
    from tests.test_backup_cross_installation import _bound_to
    return _bound_to(app, f"sqlite:///{tmp_path / 'lock.db'}")


def _lock_refused_elsewhere(ca_id):
    """Whether another connection is refused the CA row at once (no wait)."""
    from models import db
    with db.engine.connect() as other:
        try:
            if other.dialect.name == 'sqlite':
                other.exec_driver_sql('PRAGMA busy_timeout = 0')
                other.execute(text('UPDATE certificate_authorities SET id = id WHERE id = :i'), {'i': ca_id})
            else:
                other.execute(text('SELECT id FROM certificate_authorities WHERE id = :i FOR UPDATE NOWAIT'),
                              {'i': ca_id})
            return False
        except OperationalError as e:
            assert ('database is locked' in str(e)) or ('could not obtain lock' in str(e)), e
            return True
        finally:
            other.rollback()


def _pending_ca_row(cn, key):
    import uuid
    from models import CA, db
    from tests.test_smart_import_pending_ca import _csr_b64, _name
    row = CA(refid=str(uuid.uuid4()), descr=cn, crt='', serial=0, csr=_csr_b64(cn, key), prv=_enc(key),
             subject=_name(cn).rfc4514_string(), imported_from='external_csr')
    db.session.add(row)
    db.session.commit()
    return row.id


def _install(ca_id, cert):
    from models import CA, db
    from services.ca_service import CAService
    CAService.complete_external_ca(db.session.get(CA, ca_id), _pem(cert).encode())


def _renew(ca_id, cert):
    from models import CA, db
    from services.ca_service import CAService
    CAService.regenerate_ca_csr(db.session.get(CA, ca_id))


@pytest.mark.parametrize('operation', ['install', 'renew'])
def test_the_ca_row_stays_locked_until_the_commit(app, tmp_path, monkeypatch, operation):
    import services.import_service as import_service
    from models import CA, db
    from tests.test_smart_import_pending_ca import _external_root
    cn = f'Lock Held {operation} 504'
    key = _gen()
    root, root_key = _external_root(cn)
    cert = _signed(cn, key, root, root_key, 1)
    real = import_service.lock_ca_row
    paused, release, outcome = threading.Event(), threading.Event(), {}

    def lock_then_pause(row_id):
        row = real(row_id)
        paused.set()
        release.wait(30)
        return row
    with _own_database(app, tmp_path):
        with app.app_context():
            ca_id = _pending_ca_row(cn, key)
            if operation == 'renew':
                _install(ca_id, cert)
        monkeypatch.setattr(import_service, 'lock_ca_row', lock_then_pause)

        def work():
            try:
                with app.app_context():
                    (_install if operation == 'install' else _renew)(ca_id, cert)
                    outcome['done'] = True
            except Exception as e:  # noqa: BLE001
                outcome['error'] = repr(e)
            finally:
                paused.set()
        worker = threading.Thread(target=work)
        worker.start()
        try:
            assert paused.wait(30)
            with app.app_context():
                assert _lock_refused_elsewhere(ca_id), 'the CA row was not locked'
        finally:
            release.set()
            worker.join(60)
        assert outcome.get('done'), outcome
        with app.app_context():
            assert not _lock_refused_elsewhere(ca_id)
            db.session.remove()
            row = db.session.get(CA, ca_id)
            assert row.crt == _b64(cert)
            assert (row.csr is None) == (operation == 'install')
            db.session.remove()


@pytest.mark.parametrize('raced', [False, True])
@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_an_offline_ca_holding_a_later_certificate_answers_offline_with_or_without_a_race(
        app, auth_client, monkeypatch, path, raced):
    """Held, then offline, then the date rule: the route and the lock refuse in the same order."""
    cn = f'Lock Offline Later {_tag(path)} {raced} 504'
    if raced:
        ca_id, _, key, root, root_key = _ca(app, cn, csr=False, held_days=200)
        later = _signed(cn, key, root, root_key, 10)
        seen = _race(monkeypatch, ca_id, crt=_b64(later), serial_number=str(later.serial_number),
                     offline=True, offline_mode='password_protected')
        sent = _signed(cn, key, root, root_key, 100)
    else:
        ca_id, _, key, root, root_key = _ca(app, cn, csr=False, held_days=10)
        with app.app_context():
            from models import db, CA
            row = db.session.get(CA, ca_id)
            row.offline, row.offline_mode = True, 'password_protected'
            db.session.commit()
        seen, sent = [True], _signed(cn, key, root, root_key, 200)
    kept = _b64(later) if raced else _state(app, ca_id)['crt']
    r = _send(auth_client, path, ca_id, sent)
    assert seen, 'the CA row was never locked'
    _assert_refused(r, path, 'ca_offline', 'CA is offline')
    assert _state(app, ca_id)['crt'] == kept


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_a_deadlock_at_the_commit_of_a_new_ca_answers_409_try_again(app, auth_client, monkeypatch, path):
    """A new CA's parent lock is taken at the flush too: a deadlock at its commit is a 409, nothing created."""
    from models import db
    from tests.test_smart_import_pending_ca import _external_root
    real_commit, fired = db.session.commit, []

    class Deadlock(Exception):
        sqlstate = '40P01'

    def commit():
        if not fired:
            fired.append(True)
            raise OperationalError('COMMIT', {}, Deadlock())
        return real_commit()
    root, _ = _external_root(f'Lock Deadlock New {_tag(path)} 504')
    monkeypatch.setattr(db.session, 'commit', commit)
    r = _send(auth_client, path, None, root)
    monkeypatch.undo()
    assert fired, 'nothing was committed'
    assert r.status_code == 409 and 'Try again' in get_json(r)['message'], r.data
    with app.app_context():
        from models import CA
        assert CA.query.filter_by(serial_number=str(root.serial_number)).count() == 0

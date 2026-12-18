"""A keyless copy of a pending CA's certificate, as a 3.9 smart import left it (#504).

Completing the CA in waiting, by any of the three paths, lands on that CA
(never on the copy) and names the copy so the operator can delete it.
"""
import base64
import uuid

import pytest

from tests.test_smart_import_pending_ca import (
    _cert, _csr_b64, _enc, _external_root, _gen, _name, _pem, _renewing, _row)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _pending_with_copy(app, cn):
    """A CA waiting with its key, and a keyless CA already holding its signed certificate."""
    root, root_key = _external_root(cn)
    key = _gen()
    signed = _cert(cn, key, issuer_cert=root, signer=root_key)
    with app.app_context():
        from models import db, CA
        from services.import_service import extract_cert_info
        info = extract_cert_info(signed)
        pending = CA(refid=str(uuid.uuid4()), descr=cn, crt='', serial=0, csr=_csr_b64(cn, key),
                     prv=_enc(key), subject=_name(cn).rfc4514_string(), imported_from='external_csr')
        copy = CA(refid=uuid.uuid4().hex[:16], descr=f'{cn} copy', serial=0,
                  crt=base64.b64encode(_pem(signed).encode()).decode(), prv=None,
                  subject=info['subject'], issuer=info['issuer'], ski=info['ski'],
                  serial_number=str(signed.serial_number), imported_from='smart_import')
        db.session.add_all([pending, copy])
        db.session.commit()
        return pending.id, copy.id, signed


def _assert_completed_and_named(app, data, pending_id, copy_id, cn):
    assert data['id'] == pending_id, data
    assert _row(app, pending_id)['crt'] and _row(app, pending_id)['csr'] is None
    details = [d for d in data['warning_details'] if d['code'] == 'keyless_duplicate_ca']
    assert [(d['duplicate_id'], d['duplicate_name']) for d in details] == [(copy_id, f'{cn} copy')]
    assert details[0]['message'] in data['warnings']
    assert _row(app, copy_id) is not None, 'the copy is left for the operator to delete'


def test_dedicated_upload(app, auth_client):
    pending_id, copy_id, signed = _pending_with_copy(app, 'Copy Upload 504')
    r = auth_client.post(f'/api/v2/cas/{pending_id}/certificate', json={'pem_content': _pem(signed)})
    assert r.status_code == 200, r.data
    _assert_completed_and_named(app, r.get_json()['data'], pending_id, copy_id, 'Copy Upload 504')


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_manual_import_completes_the_pending_ca_not_the_copy(app, auth_client, path):
    pending_id, copy_id, signed = _pending_with_copy(app, 'Copy Manual 504')
    r = auth_client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    _assert_completed_and_named(app, r.get_json()['data'], pending_id, copy_id, 'Copy Manual 504')


def test_smart_import(app, auth_client):
    pending_id, copy_id, signed = _pending_with_copy(app, 'Copy Smart 504')
    r = auth_client.post('/api/v2/import/execute', json={'content': _pem(signed), 'options': {'import_cas': True}})
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data['imported_ids']['completed_cas'] == [pending_id] and data['cas_imported'] == 0
    _assert_completed_and_named(app, {**data, 'id': pending_id}, pending_id, copy_id, 'Copy Smart 504')


def test_copy_outside_the_read_scope_is_not_named(app, auth_client):
    pending_id, copy_id, signed = _pending_with_copy(app, 'Copy Hidden 504')
    r = auth_client.post(f'/api/v2/cas/{pending_id}/certificate', json={'pem_content': _pem(signed)})
    assert r.status_code == 200, r.data
    with app.app_context():
        from models import db, CA
        from services.import_service import keyless_duplicate_warnings
        ca = db.session.get(CA, pending_id)
        assert keyless_duplicate_warnings(ca, frozenset({pending_id})) == ([], [])
        assert keyless_duplicate_warnings(ca, frozenset({copy_id}))[1][0]['duplicate_id'] == copy_id



@pytest.mark.parametrize('path', ['upload', '/api/v2/cas/import', '/api/v2/certificates/import', 'smart'])
def test_a_ca_writer_sees_the_copy_named_whatever_its_read_limit(app, path):
    """write:cas on every CA holds read:cas on every CA: a stored read:cas limit to the CA in waiting
    still names the copy beside it (the narrowing itself: test_copy_outside_the_read_scope_is_not_named)."""
    from tests.ca_scope_support import World
    world = World(app)
    try:
        cn = f'Copy Scoped {path[-6:]} 504'
        pending_id, copy_id, signed = _pending_with_copy(app, cn)
        role = world.role(permissions=['write:cas', 'read:certificates', 'write:certificates'],
                          scoped=['read:cas'], ca_ids=[pending_id])
        client, _ = world.login(world.user(custom_role=role))
        if path == 'upload':
            r = client.post(f'/api/v2/cas/{pending_id}/certificate', json={'pem_content': _pem(signed)})
        elif path == 'smart':
            r = client.post('/api/v2/import/execute', json={'content': _pem(signed), 'options': {'import_cas': True}})
        else:
            r = client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
        assert r.status_code == 200, r.data
        data = r.get_json()['data']
        assert _row(app, pending_id)['csr'] is None and _row(app, copy_id) is not None
        assert [d['duplicate_id'] for d in data['warning_details']
                if d['code'] == 'keyless_duplicate_ca'] == [copy_id], data
    finally:
        world.clean()


def _waiting(app, cn, key):
    with app.app_context():
        from models import db, CA
        row = CA(refid=str(uuid.uuid4()), descr=cn, crt='', serial=0, csr=_csr_b64(cn, key),
                 prv=_enc(key), subject=_name(cn).rfc4514_string(), imported_from='external_csr')
        db.session.add(row)
        db.session.commit()
        return row.id


def _held(app, cert, key, descr):
    """An active CA holding *cert* and its *key*."""
    with app.app_context():
        from models import db, CA
        from services.import_service import extract_cert_info
        info = extract_cert_info(cert)
        row = CA(refid=uuid.uuid4().hex[:16], descr=descr, serial=0,
                 crt=base64.b64encode(_pem(cert).encode()).decode(), prv=_enc(key),
                 subject=info['subject'], issuer=info['issuer'], ski=info['ski'],
                 serial_number=str(cert.serial_number), imported_from='import')
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_subject_changed_by_the_signer_completes_the_pending_ca_not_the_copy(app, auth_client, path):
    """The copy holds the signer's subject, the CA in waiting its own: found by the key all the same."""
    cn = f'Renamed {path[8:11]} 504'
    root, root_key = _external_root(cn)
    key = _gen()
    pending_id = _waiting(app, cn, key)
    signed = _cert(f'{cn} Signed', key, issuer_cert=root, signer=root_key)
    with app.app_context():
        from models import db, CA
        from services.import_service import extract_cert_info
        info = extract_cert_info(signed)
        copy = CA(refid=uuid.uuid4().hex[:16], descr=f'{cn} copy', serial=0,
                  crt=base64.b64encode(_pem(signed).encode()).decode(), prv=None,
                  subject=info['subject'], issuer=info['issuer'], ski=info['ski'],
                  serial_number=str(signed.serial_number), imported_from='smart_import')
        db.session.add(copy)
        db.session.commit()
        copy_id = copy.id
    r = auth_client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    _assert_completed_and_named(app, r.get_json()['data'], pending_id, copy_id, cn)


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_homonym_holding_another_key_is_not_rekeyed(app, auth_client, path):
    """The signer named the CA in waiting after an active CA of another key: the CA in waiting is completed."""
    cn = f'Homonym {path[8:11]} 504'
    root, root_key = _external_root(cn)
    other_key = _gen()
    held_cert = _cert(f'{cn} Taken', other_key, issuer_cert=root, signer=root_key)
    held_id = _held(app, held_cert, other_key, f'{cn} held')
    before = _row(app, held_id)
    key = _gen()
    pending_id = _waiting(app, cn, key)
    signed = _cert(f'{cn} Taken', key, issuer_cert=root, signer=root_key)
    r = auth_client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['id'] == pending_id, r.data
    assert _row(app, pending_id)['csr'] is None and _row(app, pending_id)['crt']
    assert _row(app, held_id) == before


@pytest.mark.parametrize('path', ['upload', '/api/v2/cas/import', '/api/v2/certificates/import', 'smart'])
def test_copy_named_within_the_callers_read_scope(app, path):
    """read:cas limited to the CA in waiting and its copy: the copy is named, on a route not declared ca_scoped too."""
    from tests.ca_scope_support import World
    world = World(app)
    try:
        cn = f'Copy Seen {path[-6:]} 504'
        pending_id, copy_id, signed = _pending_with_copy(app, cn)
        role = world.role(permissions=['write:cas', 'read:certificates', 'write:certificates'],
                          scoped=['read:cas'], ca_ids=[pending_id, copy_id])
        client, _ = world.login(world.user(custom_role=role))
        if path == 'upload':
            r = client.post(f'/api/v2/cas/{pending_id}/certificate', json={'pem_content': _pem(signed)})
        elif path == 'smart':
            r = client.post('/api/v2/import/execute', json={'content': _pem(signed), 'options': {'import_cas': True}})
        else:
            r = client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
        assert r.status_code == 200, r.data
        data = r.get_json()['data']
        assert [d['duplicate_id'] for d in data['warning_details']
                if d['code'] == 'keyless_duplicate_ca'] == [copy_id], data
    finally:
        world.clean()


def _set_csr(app, ca_id, cn, key):
    with app.app_context():
        from models import db, CA
        db.session.get(CA, ca_id).csr = _csr_b64(cn, key)
        db.session.commit()


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_renewing_homonym_of_another_key_does_not_hide_the_ca_in_waiting(app, auth_client, path):
    """The subject match holds a renewal request of ANOTHER key: the CA waiting for this key is completed."""
    cn = f'RenewHom {path[8:11]} 504'
    root, root_key = _external_root(cn)
    other_key = _gen()
    held_id = _held(app, _cert(f'{cn} Taken', other_key, issuer_cert=root, signer=root_key), other_key, f'{cn} held')
    _set_csr(app, held_id, f'{cn} Taken', other_key)
    before = _row(app, held_id)
    key = _gen()
    pending_id = _waiting(app, cn, key)
    signed = _cert(f'{cn} Taken', key, issuer_cert=root, signer=root_key)
    r = auth_client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['id'] == pending_id, r.data
    assert _row(app, pending_id)['csr'] is None and _row(app, pending_id)['crt']
    assert _row(app, held_id) == before


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_ambiguous_homonyms_do_not_hide_the_ca_in_waiting(app, auth_client, path):
    """Two active homonyms of other keys make the subject search ambiguous; the key still finds the CA in waiting."""
    cn = f'AmbHom {path[8:11]} 504'
    root, root_key = _external_root(cn)
    held = []
    for i in (1, 2):
        k = _gen()
        held.append(_held(app, _cert(f'{cn} Taken', k, issuer_cert=root, signer=root_key), k, f'{cn} held {i}'))
    before = [_row(app, h) for h in held]
    key = _gen()
    pending_id = _waiting(app, cn, key)
    signed = _cert(f'{cn} Taken', key, issuer_cert=root, signer=root_key)
    r = auth_client.post(path, data={'pem_content': _pem(signed)}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['id'] == pending_id, r.data
    assert [_row(app, h) for h in held] == before


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_no_update_names_the_ca_in_waiting(app, auth_client, path):
    """update_existing=false: the 409 names the CA in waiting, not a subject no stored CA has."""
    cn = f'NoUpd {path[8:11]} 504'
    root, root_key = _external_root(cn)
    key = _gen()
    pending_id = _waiting(app, cn, key)
    signed = _cert(f'{cn} Signed', key, issuer_cert=root, signer=root_key)
    r = auth_client.post(path, data={'pem_content': _pem(signed), 'update_existing': 'false'},
                         content_type='multipart/form-data')
    assert r.status_code == 409, r.data

    assert f'"{cn}" (ID: {pending_id}) is waiting for this certificate' in str(r.get_json()), r.data
    assert _row(app, pending_id)['crt'] in ('', None)


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_older_certificate_renamed_by_the_signer_is_a_new_ca(app, auth_client, path):
    """An earlier certificate of a renewing CA's key, under another subject, is not its renewal: a new CA, as in 3.9."""
    cn = f'OldRen {path[8:11]} 504'
    root, root_key = _external_root(cn)
    key = _gen()
    ca_id = _renewing(app, cn, _cert(cn, key, issuer_cert=root, signer=root_key, start=1), key)
    before = _row(app, ca_id)
    older = _cert(f'{cn} Earlier', key, issuer_cert=root, signer=root_key, start=200)
    r = auth_client.post(path, data={'pem_content': _pem(older)}, content_type='multipart/form-data')
    assert r.status_code == 201, r.data
    assert r.get_json()['data']['id'] != ca_id
    assert _row(app, ca_id) == before


def test_older_certificate_of_a_renewing_ca_resolves_to_its_subject_match(app):
    """Same subject: the manual imports find the CA by its subject, as find_existing_ca_for_import does."""
    cn = 'OldSame 504'
    root, root_key = _external_root(cn)
    key = _gen()
    ca_id = _renewing(app, cn, _cert(cn, key, issuer_cert=root, signer=root_key, start=1), key)
    older = _cert(cn, key, issuer_cert=root, signer=root_key, start=200)
    with app.app_context():
        from services.import_service import extract_cert_info, find_pending_ca_for_certificate, resolve_ca_import_target
        info = extract_cert_info(older)
        assert find_pending_ca_for_certificate(older) is None
        target, attached = resolve_ca_import_target(info, older)
        assert target.id == ca_id and attached is None


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_no_update_on_a_ca_waiting_for_another_key_says_it_exists(app, auth_client, path):
    """update_existing=false: a subject match waiting for ANOTHER key is not said to wait for this certificate."""
    cn = f'NoUpdOther {path[8:11]} 504'
    root, root_key = _external_root(cn)
    held_key = _gen()
    held_id = _held(app, _cert(cn, held_key, issuer_cert=root, signer=root_key), held_key, f'{cn} held')
    _set_csr(app, held_id, cn, _gen())
    signed = _cert(cn, _gen(), issuer_cert=root, signer=root_key)
    r = auth_client.post(path, data={'pem_content': _pem(signed), 'update_existing': 'false'},
                         content_type='multipart/form-data')
    assert r.status_code == 409, r.data
    body = str(r.get_json())
    assert f'already exists (ID: {held_id})' in body and 'is waiting for this certificate' not in body, body


def _keyless_copy(app, cert, descr):
    with app.app_context():
        from models import db, CA
        from services.import_service import extract_cert_info
        info = extract_cert_info(cert)
        row = CA(refid=uuid.uuid4().hex[:16], descr=descr, serial=0,
                 crt=base64.b64encode(_pem(cert).encode()).decode(), prv=None,
                 subject=info['subject'], issuer=info['issuer'], ski=info['ski'],
                 serial_number=str(cert.serial_number), imported_from='smart_import')
        db.session.add(row)
        db.session.commit()
        return row.id


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_older_certificate_held_by_a_copy_does_not_roll_back_a_renewing_ca(app, auth_client, path):
    """A renewing CA holds C2 and its request; a keyless copy holds the earlier C1: C1 lands on the copy."""
    cn = f'OldCopy {path[8:11]} 504'
    root, root_key = _external_root(cn)
    key = _gen()
    ca_id = _renewing(app, cn, _cert(cn, key, issuer_cert=root, signer=root_key, start=1), key)
    older = _cert(cn, key, issuer_cert=root, signer=root_key, start=200)
    copy_id = _keyless_copy(app, older, f'{cn} copy')
    before = _row(app, ca_id)
    r = auth_client.post(path, data={'pem_content': _pem(older)}, content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['id'] == copy_id, r.data
    assert _row(app, ca_id) == before


@pytest.mark.parametrize('path', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_no_update_with_an_older_certificate_says_it_exists(app, auth_client, path):
    """update_existing=false, an earlier certificate of a renewing CA's key: it already exists, nothing waits for it."""
    cn = f'NoUpdOld {path[8:11]} 504'
    root, root_key = _external_root(cn)
    key = _gen()
    ca_id = _renewing(app, cn, _cert(cn, key, issuer_cert=root, signer=root_key, start=1), key)
    older = _cert(cn, key, issuer_cert=root, signer=root_key, start=200)
    r = auth_client.post(path, data={'pem_content': _pem(older), 'update_existing': 'false'},
                         content_type='multipart/form-data')
    assert r.status_code == 409, r.data
    body = str(r.get_json())
    assert f'already exists (ID: {ca_id})' in body and 'is waiting for this certificate' not in body, body

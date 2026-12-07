"""Issuing, signing, renewing and importing within a CA scope (#464, lot B1).

A holder limited to AC1 issues, signs, renews and imports there. Toward AC2 the answer is 404
when it cannot read AC2 (as if AC2 did not exist) and 403 when it can read it but not write
there. An issuer UCM does not hold is refused to it: the row would be one it could not see.
An operation on a related pair that spans the two CAs is refused (403) and does nothing.
"""
import base64
import threading

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import event

from models import Certificate, db
from tests.ca_scope_scene import SCOPABLE, issue, new_csr, scene  # noqa: F401 (fixture)
from tests.dashboard_pem import self_signed

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(scope='module')
def limited(scene):  # noqa: F811
    return scene.extra['client']


@pytest.fixture(scope='module')
def reader(scene):  # noqa: F811
    """Every limitable permission on AC1, and reading AC2 (CA and certificates) without writing."""
    world = scene.world
    role = world.role(scoped=SCOPABLE, ca_ids=[scene.ca1])
    user = world.user(custom_role=role)
    world.group(scoped=['read:cas', 'read:certificates', 'read:csrs'], ca_ids=[scene.ca2], members=[user])
    client, _ = world.login(user)
    return client


def _pem(auth_client, cert_id):
    r = auth_client.get(f'/api/v2/certificates/{cert_id}/export?format=pem')
    assert r.status_code == 200, r.data
    return r.data.decode()


def _import(client, pem, **form):
    return client.post('/api/v2/certificates/import', data={'pem_content': pem, **form},
                       content_type='multipart/form-data')


def _message(r):
    body = r.get_json() or {}
    return body.get('message') or body.get('detail') or body.get('error')


def test_issuance_goes_to_ac1_only(scene, limited, reader):  # noqa: F811
    r = limited.post('/api/v2/certificates', json={'cn': 'issue-in.example.test', 'ca_id': scene.ca1,
                                                   'validity_days': 30})
    assert r.status_code == 201, r.data
    r = limited.post('/api/v2/certificates', json={'cn': 'issue-out.example.test', 'ca_id': scene.ca2,
                                                   'validity_days': 30})
    assert (r.status_code, _message(r)) == (404, 'CA not found')
    r = reader.post('/api/v2/certificates', json={'cn': 'issue-out.example.test', 'ca_id': scene.ca2,
                                                  'validity_days': 30})
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')


def test_a_refused_issuance_by_refid_says_no_more(app, scene, limited):  # noqa: F811
    with app.app_context():
        from models import CA
        refid = db.session.get(CA, scene.ca2).refid
    r = limited.post('/api/v2/certificates', json={'cn': 'by-refid.example.test', 'ca_id': refid,
                                                   'validity_days': 30})
    assert (r.status_code, _message(r)) == (404, 'CA not found')


def test_signing_a_request_goes_to_ac1_only(scene, limited, reader):  # noqa: F811
    own = new_csr(limited, 'sign-scope.example.test')
    r = limited.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': scene.ca2, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (404, 'CA not found')
    other = new_csr(reader, 'sign-scope-reader.example.test')
    r = reader.post(f'/api/v2/csrs/{other}/sign', json={'ca_id': scene.ca2, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')
    r = limited.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': scene.ca1, 'validity_days': 30})
    assert r.status_code == 200, r.data


def test_signing_a_request_of_another_account_is_not_found(scene, limited):  # noqa: F811
    r = limited.post(f'/api/v2/csrs/{scene.pending_other}/sign', json={'ca_id': scene.ca1, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (404, 'CSR not found')


def test_bulk_signing_toward_ac2_is_refused_whole(scene, limited, reader):  # noqa: F811
    own = new_csr(limited, 'bulk-sign-scope.example.test')
    r = limited.post('/api/v2/csrs/bulk/sign', json={'ids': [own], 'ca_id': scene.ca2})
    assert (r.status_code, _message(r)) == (404, 'CA not found')
    r = reader.post('/api/v2/csrs/bulk/sign', json={'ids': [own], 'ca_id': scene.ca2})
    assert r.status_code == 403
    r = limited.post('/api/v2/csrs/bulk/sign', json={'ids': [own, scene.pending_other], 'ca_id': scene.ca1})
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data['success'] == [own]
    assert data['failed'] == [{'id': scene.pending_other, 'error': 'Not found'}]


def test_renewal_within_ac1_only(scene, limited, reader):  # noqa: F811
    assert limited.post(f'/api/v2/certificates/{scene.cert1}/renew', json={}).status_code == 200
    r = limited.post(f'/api/v2/certificates/{scene.cert2}/renew', json={})
    assert (r.status_code, _message(r)) == (404, 'Certificate not found')
    r = reader.post(f'/api/v2/certificates/{scene.cert2}/renew', json={})
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')


def test_import_of_a_certificate_of_ac1_is_accepted(scene, auth_client, limited):  # noqa: F811
    r = _import(limited, _pem(auth_client, scene.cert1))
    assert r.status_code in (200, 201), r.data


def test_import_of_a_certificate_of_ac2_is_refused_without_naming_it(scene, auth_client, limited):  # noqa: F811
    pem = _pem(auth_client, scene.cert2)
    r = _import(limited, pem)
    assert (r.status_code, _message(r)) == (400, 'The certificate was not issued by a CA in your scope')
    assert scene.marker.encode() not in r.data
    r = _import(limited, pem, ca_id=str(scene.ca2))
    assert (r.status_code, _message(r)) == (404, 'CA not found')


def test_import_naming_ac2_readable_is_forbidden(scene, auth_client, reader):  # noqa: F811
    r = _import(reader, _pem(auth_client, scene.cert2), ca_id=str(scene.ca2))
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')


def test_import_of_an_unknown_issuer_is_refused_to_a_limited_holder(app, scene, limited):  # noqa: F811
    pem = base64.b64decode(self_signed(ec.generate_private_key(ec.SECP256R1()), cn='unknown-issuer.example.test'))
    with app.app_context():
        before = Certificate.query.count()
    r = _import(limited, pem.decode())
    assert (r.status_code, _message(r)) == (400, 'The certificate was not issued by a CA in your scope')
    with app.app_context():
        assert Certificate.query.count() == before


@pytest.fixture
def cross_pair(app, scene, auth_client):  # noqa: F811
    """A related pair whose members are in AC1 and AC2, each naming the other."""
    a = issue(auth_client, scene.ca1, 'pair-in.example.test')
    b = issue(auth_client, scene.ca2, 'pair-out.example.test')
    with app.app_context():
        db.session.get(Certificate, a).related_certificate_id = b
        db.session.get(Certificate, b).related_certificate_id = a
        db.session.commit()
    return a, b


def _revoked(app, *ids):
    with app.app_context():
        return [bool(db.session.get(Certificate, i).revoked) for i in ids]


def test_revoking_a_pair_across_two_cas_is_refused_and_does_nothing(app, scene, limited, cross_pair):  # noqa: F811
    a, b = cross_pair
    r = limited.post(f'/api/v2/certificates/{a}/revoke', json={'reason': 'keyCompromise'})
    assert (r.status_code, _message(r)) == (403, 'The related certificate is outside your scope')
    assert _revoked(app, a, b) == [False, False]
    r = limited.post('/api/v2/certificates/bulk/revoke', json={'ids': [a], 'reason': 'keyCompromise'})
    assert r.get_json()['data']['failed'] == [{'id': a, 'error': 'The related certificate is outside your scope'}]
    assert _revoked(app, a, b) == [False, False]


def test_lifting_a_hold_across_two_cas_is_refused(app, scene, auth_client, limited, cross_pair):  # noqa: F811
    a, b = cross_pair
    r = auth_client.post(f'/api/v2/certificates/{a}/revoke', json={'reason': 'certificateHold'})
    assert r.status_code == 200, r.data
    assert _revoked(app, a, b) == [True, True]
    r = limited.post(f'/api/v2/certificates/{a}/unhold', json={})
    assert (r.status_code, _message(r)) == (403, 'The related certificate is outside your scope')
    assert _revoked(app, a, b) == [True, True]
    # The detail names the partner on hold only to who may read it
    assert limited.get(f'/api/v2/certificates/{a}').get_json()['data']['related_on_hold_id'] is None
    assert auth_client.get(f'/api/v2/certificates/{a}').get_json()['data']['related_on_hold_id'] == b


def test_the_detail_names_the_related_certificate_only_to_who_may_read_it(auth_client, limited, cross_pair):  # noqa: F811
    a, b = cross_pair
    assert limited.get(f'/api/v2/certificates/{a}').get_json()['data']['related_certificate_id'] is None
    assert auth_client.get(f'/api/v2/certificates/{a}').get_json()['data']['related_certificate_id'] == b


def test_a_hybrid_bundle_across_two_cas_is_refused(scene, limited, cross_pair):  # noqa: F811
    a, _b = cross_pair
    r = limited.post(f'/api/v2/certificates/{a}/export', json={'format': 'hybrid-bundle'})
    assert (r.status_code, _message(r)) == (403, 'The related certificate is outside your scope')


def test_a_hybrid_bundle_with_keys_needs_read_private_keys_on_both_cas(scene, reader, cross_pair):  # noqa: F811
    """Both members read, keys held on AC1 only: the bundle goes without keys, never with them."""
    a, _b = cross_pair
    r = reader.post(f'/api/v2/certificates/{a}/export',
                    json={'format': 'hybrid-bundle', 'include_key': True, 'password': 'Export-Pass-123!'})
    assert (r.status_code, _message(r)) == (403, 'The related certificate is outside your scope')
    r = reader.post(f'/api/v2/certificates/{a}/export', json={'format': 'hybrid-bundle'})
    assert _message(r) != 'The related certificate is outside your scope'


def test_the_key_of_a_certificate_goes_with_read_private_keys_on_its_ca(scene, limited, reader):  # noqa: F811
    body = {'format': 'pem', 'include_key': True, 'password': 'Export-Pass-123!'}
    r = limited.post(f'/api/v2/certificates/{scene.cert1}/export', json=body)
    assert r.status_code == 200 and b'PRIVATE KEY' in r.data
    r = limited.post(f'/api/v2/certificates/{scene.cert2}/export', json=body)
    assert (r.status_code, _message(r)) == (404, 'Certificate not found')
    # Reads AC2's certificate, holds read:private_keys on AC1 only
    r = reader.post(f'/api/v2/certificates/{scene.cert2}/export', json=body)
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')
    assert reader.get(f'/api/v2/certificates/{scene.cert2}/export?format=pem').status_code == 200


def test_a_global_holder_is_unchanged(scene, auth_client):  # noqa: F811
    for cert in (scene.cert1, scene.cert2):
        assert auth_client.get(f'/api/v2/certificates/{cert}').status_code == 200
    r = auth_client.post('/api/v2/certificates', json={'cn': 'global.example.test', 'ca_id': scene.ca2,
                                                       'validity_days': 30})
    assert r.status_code == 201, r.data


def test_renewing_a_pair_across_two_cas_is_refused(app, scene, limited, monkeypatch):  # noqa: F811
    """A renewal takes the pair with it: a partner outside the caller's CAs refuses it."""
    def partner_in_ac2(_cert):
        return db.session.get(Certificate, scene.cert2)
    monkeypatch.setattr('services.cert.renewal.renewal_partner', partner_in_ac2)
    monkeypatch.setattr('api.v2.certificates.bulk.renewal_partner', partner_in_ac2)
    with app.app_context():
        before = db.session.get(Certificate, scene.cert1).serial_number
    r = limited.post(f'/api/v2/certificates/{scene.cert1}/renew', json={})
    assert (r.status_code, _message(r)) == (403, 'The related certificate is outside your scope')
    r = limited.post('/api/v2/certificates/bulk/renew', json={'ids': [scene.cert1]})
    assert r.get_json()['data']['failed'] == [
        {'id': scene.cert1, 'error': 'The related certificate is outside your scope'}]
    with app.app_context():
        assert db.session.get(Certificate, scene.cert1).serial_number == before


def test_an_import_completes_only_a_pending_request_the_caller_may_read(app, scene, auth_client, limited,
                                                                        monkeypatch):  # noqa: F811
    with app.app_context():
        other = db.session.get(Certificate, scene.pending_other)
        before = (other.crt, other.caref, other.descr)
    monkeypatch.setattr('api.v2.certificates.cert_import.find_pending_csr_for_certificate',
                        lambda _cert: db.session.get(Certificate, scene.pending_other))
    r = _import(limited, _pem(auth_client, scene.cert1))
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['id'] == scene.cert1
    with app.app_context():
        other = db.session.get(Certificate, scene.pending_other)
        assert (other.crt, other.caref, other.descr) == before


def test_an_import_updates_only_a_stored_certificate_of_the_callers_cas(app, scene, auth_client, limited,
                                                                        monkeypatch):  # noqa: F811
    with app.app_context():
        before = db.session.get(Certificate, scene.cert2).crt
    monkeypatch.setattr('api.v2.certificates.cert_import.find_existing_certificate',
                        lambda _info, _cert: db.session.get(Certificate, scene.cert2))
    r = _import(limited, _pem(auth_client, scene.cert1))
    assert (r.status_code, _message(r)) == (400, 'The certificate was not issued by a CA in your scope')
    with app.app_context():
        assert db.session.get(Certificate, scene.cert2).crt == before


@pytest.fixture(scope='module')
def writer_blind(scene):  # noqa: F811
    """Certificates and requests on AC1 without read:cas: ?for= lists AC1, so it must issue there."""
    world = scene.world
    role = world.role(scoped=['read:certificates', 'write:certificates', 'read:csrs', 'write:csrs'],
                      ca_ids=[scene.ca1])
    client, _ = world.login(world.user(custom_role=role))
    return client


def test_the_ca_listed_for_issuing_is_usable_without_read_cas(scene, auth_client, writer_blind):  # noqa: F811
    r = writer_blind.get('/api/v2/cas?for=write:certificates')
    assert [ca['id'] for ca in r.get_json()['data']] == [scene.ca1]
    r = writer_blind.post('/api/v2/certificates', json={'cn': 'blind-issue.example.test', 'ca_id': scene.ca1,
                                                        'validity_days': 30})
    assert r.status_code == 201, r.data
    own = new_csr(writer_blind, 'blind-sign.example.test')
    r = writer_blind.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': scene.ca1, 'validity_days': 30})
    assert r.status_code == 200, r.data
    bulk = new_csr(writer_blind, 'blind-bulk.example.test')
    r = writer_blind.post('/api/v2/csrs/bulk/sign', json={'ids': [bulk], 'ca_id': scene.ca1})
    assert r.status_code == 200 and r.get_json()['data']['success'] == [bulk], r.data
    r = _import(writer_blind, _pem(auth_client, scene.cert1), ca_id=str(scene.ca1))
    assert r.status_code in (200, 201), r.data


def test_a_ca_outside_both_scopes_answers_as_an_absent_one(scene, writer_blind):  # noqa: F811
    absent = 2 ** 31 - 7
    for ca_id in (scene.ca2, absent):
        r = writer_blind.post('/api/v2/certificates', json={'cn': 'blind-out.example.test', 'ca_id': ca_id,
                                                            'validity_days': 30})
        assert (r.status_code, _message(r)) == (404, 'CA not found')
        own = new_csr(writer_blind, 'blind-out-sign.example.test')
        r = writer_blind.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': ca_id, 'validity_days': 30})
        assert (r.status_code, _message(r)) == (404, 'CA not found')


def test_signing_on_a_ca_known_through_write_certificates_alone_is_forbidden(scene):  # noqa: F811
    world = scene.world
    issuer = world.role(scoped=['read:csrs', 'write:certificates'], ca_ids=[scene.ca1])
    user = world.user(custom_role=issuer)
    world.group(scoped=['read:csrs', 'write:csrs'], ca_ids=[scene.ca2], members=[user])
    client, _ = world.login(user)
    own = new_csr(client, 'known-ca-sign.example.test')
    r = client.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': scene.ca1, 'validity_days': 30})
    assert (r.status_code, _message(r)) == (403, 'Insufficient permissions for this CA')


def test_bulk_signing_on_a_keyless_ca_says_it_cannot_sign(scene, auth_client):  # noqa: F811
    keyless = scene.world.ca()
    own = new_csr(auth_client, 'keyless-sign.example.test')
    single = auth_client.post(f'/api/v2/csrs/{own}/sign', json={'ca_id': keyless, 'validity_days': 30})
    bulk = auth_client.post('/api/v2/csrs/bulk/sign', json={'ids': [own], 'ca_id': keyless})
    assert (bulk.status_code, _message(bulk)) == (single.status_code, _message(single)) \
        == (400, 'CA is not valid for signing')


def _pair(app, a, b):
    with app.app_context():
        db.session.get(Certificate, a).related_certificate_id = b
        db.session.get(Certificate, b).related_certificate_id = a
        db.session.commit()


def _related_in_lists(client, ca_id, ids):
    out = []
    for url in ('/api/v2/certificates?per_page=200', f'/api/v2/cas/{ca_id}/certificates?per_page=200'):
        r = client.get(url)
        assert r.status_code == 200, r.data
        out.append({row['id']: row['related_certificate_id'] for row in r.get_json()['data'] if row['id'] in ids})
    return out


def test_lists_name_the_related_certificate_only_to_who_may_read_it(app, scene, auth_client, limited,  # noqa: F811
                                                                     cross_pair):
    a, b = cross_pair
    c = issue(auth_client, scene.ca1, 'pair-in-c.example.test')
    d = issue(auth_client, scene.ca1, 'pair-in-d.example.test')
    _pair(app, c, d)
    expected = {a: None, c: d, d: c}
    assert _related_in_lists(limited, scene.ca1, {a, c, d}) == [expected, expected]
    expected = {a: b, c: d, d: c}
    assert _related_in_lists(auth_client, scene.ca1, {a, c, d}) == [expected, expected]


def _statements(app, client, url):
    seen, mine = [], threading.get_ident()

    def hook(conn, cursor, statement, *rest):
        if threading.get_ident() == mine:
            seen.append(statement)

    from utils.admin_allowlist import invalidate_cache
    with app.app_context():
        invalidate_cache()  # the allowlist's 5 s cache would add a read to one measure only
        event.listen(db.engine, 'before_cursor_execute', hook)
        try:
            assert client.get(url).status_code == 200
        finally:
            event.remove(db.engine, 'before_cursor_execute', hook)
    return len(seen)


def test_the_related_certificates_of_a_list_are_read_at_once(app, scene, auth_client, limited, cross_pair):  # noqa: F811
    urls = ('/api/v2/certificates?per_page=200', f'/api/v2/cas/{scene.ca1}/certificates?per_page=200')
    before = [_statements(app, limited, url) for url in urls]
    for i in range(3):
        _pair(app, issue(auth_client, scene.ca1, f'qc-in-{i}.example.test'),
              issue(auth_client, scene.ca2, f'qc-out-{i}.example.test'))
    assert [_statements(app, limited, url) for url in urls] == before

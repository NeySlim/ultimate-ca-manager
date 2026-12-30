"""The key of a CA in the module serves that CA alone, whichever row of hsm_keys names it: it is signed with,
taken and erased through no other row. On SQLite and on PostgreSQL."""
import contextvars
import threading
import uuid

import pytest
from cryptography.hazmat.primitives import serialization

from models import CA, AuditLog, HsmKey, db
from models.ssh import SSHCertificateAuthority
from services.hsm import HsmService, key_binding, provider_guard
from services.hsm.base_provider import HsmConnectionError, HsmCredentialsRefused, HsmError, HsmKeyDisabled, HsmOperationError
from services.hsm.key_binding import HsmKeyBound
from tests.test_last_admin_concurrency import bound  # noqa: F401 - fixture
from tests.hsm_shared_token import (  # noqa: F401 - fixture
    Token, attached, pem_of, pending, root, rows, sign_body, ssh, subordinate)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

MAKERS = {'root': root, 'pending': pending, 'subordinate': subordinate, 'ssh': ssh, 'attached': attached}


def _made(app, make, key_id):
    """(model, id, name) of the authority *make* puts on the key."""
    with app.app_context():
        ca = make(key_id)
        return type(ca), ca.id, ca.descr


def _sign(client, key_id):
    return client.post(f'/api/v2/hsm/keys/{key_id}/sign', json=sign_body())


def _last_audit(app, action, key_id):
    with app.app_context():
        entry = AuditLog.query.filter_by(action=action, resource_type='hsm_key', resource_id=str(key_id)).order_by(
            AuditLog.id.desc()).first()
        return entry and (entry.success, entry.details)


def _still_signs(app, key_id):
    """The authority of *key_id* signs with its own key."""
    from services.hsm.hsm_private_key import load_hsm_private_key
    from services.hsm.hsm_service import authority_signing
    with app.app_context(), authority_signing():
        load_hsm_private_key(key_id)
        return bool(HsmService.sign(key_id, b'issued'))


@pytest.fixture
def held(app, rows):  # noqa: F811
    """A key an authority holds; ``held(make, **row)`` -> (its row, its identifier, the authority's name)."""
    def make_one(make=root, algorithm='EC-P256', without_public_key=False):
        key_id, identifier = rows.row(rows.key(algorithm))
        _model, _id, name = _made(app, make, key_id)
        if without_public_key:
            rows.set(key_id, public_key_pem=None)
        Token.calls.clear()
        return key_id, identifier, name
    return make_one


# ---------------------------------------------------------------- signing

@pytest.mark.parametrize('without_public_key', [False, True], ids=['read', 'unread'])
@pytest.mark.parametrize('make', ['root', 'pending', 'ssh'])
@pytest.mark.parametrize('stored', ['missing', 'garbage', 'pkcs1', 'its own'])
def test_a_second_row_never_signs(app, auth_client, rows, held, make, stored, without_public_key):  # noqa: F811
    first, identifier, name = held(MAKERS[make], 'RSA-2048', without_public_key)
    pem = {'missing': None, 'garbage': 'not a key', 'its own': True,
           'pkcs1': pem_of(Token.keys[identifier], serialization.PublicFormat.PKCS1)}[stored]
    second, _ = rows.row(identifier, pem=pem)
    r = _sign(auth_client, second)
    assert r.status_code == 409 and name in r.get_json()['message'], r.data
    assert Token.asked('sign') == []
    success, details = _last_audit(app, 'hsm_key_used_sign', second)
    assert success is False and name in details
    if stored in ('missing', 'garbage'):
        assert rows.get(second, 'public_key_pem') == pem_of(Token.keys[identifier]), 'read once and kept'
    with app.app_context(), pytest.raises(HsmKeyBound):
        HsmService.sign(second, b'x')
    assert Token.asked('sign') == [] and len(Token.asked('public')) == (stored in ('missing', 'garbage'))


def test_a_public_key_the_module_does_not_give_is_no_proof(app, auth_client, rows, held):  # noqa: F811
    held()
    second, identifier = rows.row(pem=None)
    Token.hidden.add(identifier)
    r = _sign(auth_client, second)
    said = r.get_json()['message']
    assert r.status_code == 409 and 'cannot tell' in said and 'sync the keys' in said, r.data
    assert _last_audit(app, 'hsm_key_used_sign', second)[0] is False
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    assert r.status_code == 409 and 'cannot tell' in r.get_json()['message'], r.data
    assert Token.asked('sign') == Token.asked('delete') == [] and rows.get(second, 'id')
    # What it says to do works
    Token.hidden.clear()
    assert auth_client.post(f"/api/v2/hsm/providers/{rows.get(second, 'provider_id')}/sync").status_code == 200
    assert _sign(auth_client, second).status_code == 200


@pytest.mark.parametrize('down, cause', [(HsmConnectionError('gone'), 'unreachable'),
                                         (HsmCredentialsRefused('dead'), 'credentials_refused')])
def test_a_module_that_does_not_answer_is_the_usual_error(app, auth_client, rows, held, down, cause):  # noqa: F811
    held()
    second, _ = rows.row(pem=None)
    Token.down = down
    for ask in (lambda: _sign(auth_client, second), lambda: auth_client.delete(f'/api/v2/hsm/keys/{second}')):
        r = ask()
        assert r.status_code == 503 and r.get_json()['details']['cause'] in (cause, 'suspended'), r.data
    assert Token.calls == [] and rows.get(second, 'id')


@pytest.mark.parametrize('state', ['revoked', 'expired', 'offline'])
def test_an_authority_that_issues_no_more_keeps_its_key(app, auth_client, rows, held, state):  # noqa: F811
    first, identifier, name = held(without_public_key=True)
    with app.app_context():
        ca = CA.query.filter_by(hsm_key_id=first).one()
        for field, value in {'revoked': {'revoked': True, 'revoked_at': utc_now()}, 'offline': {'offline': True},
                             'expired': {'valid_to': utc_now().replace(year=2001)}}[state].items():
            setattr(ca, field, value)
        db.session.commit()
    second, _ = rows.row(identifier)
    assert _sign(auth_client, second).status_code == 409
    assert auth_client.delete(f'/api/v2/hsm/keys/{second}').status_code == 409
    assert Token.asked('sign') == Token.asked('delete') == []


def test_the_certificate_tells_when_the_row_of_the_ca_holds_another_key(app, auth_client, rows, held):  # noqa: F811
    first, identifier, name = held()
    rows.set(first, public_key_pem=pem_of(Token.keys[rows.key()]))
    second, _ = rows.row(identifier)
    assert name in _sign(auth_client, second).get_json()['message']
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    assert r.status_code == 409 and Token.asked('delete') == []


def test_a_ca_nothing_names_the_key_of_stops_what_it_could_lose(app, auth_client, rows, held):  # noqa: F811
    first, _identifier, name = held(without_public_key=True)
    with app.app_context():
        CA.query.filter_by(hsm_key_id=first).one().crt = 'bm90IGEgY2VydGlmaWNhdGU='
        db.session.commit()
    free, _ = rows.row()
    r = _sign(auth_client, free)
    assert r.status_code == 409 and name in r.get_json()['message'] and Token.asked('sign') == []
    with app.app_context(), pytest.raises(HsmKeyBound, match=name):
        root(free)
    provider_id = rows.get(first, 'provider_id')
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/sync').status_code == 200
    assert _sign(auth_client, free).status_code == 200


# ---------------------------------------------------------------- a key of no authority

def test_a_free_key_signs_and_is_erased(app, auth_client, rows, held):  # noqa: F811
    held()
    for pem in (True, None):
        free, identifier = rows.row(pem=pem)
        assert _sign(auth_client, free).status_code == 200
        assert auth_client.delete(f'/api/v2/hsm/keys/{free}').status_code == 204
        assert identifier not in Token.keys and rows.get(free, 'id') is None
        assert _last_audit(app, 'hsm_key_deleted', free)[0] is True


@pytest.mark.parametrize('stored', ['missing', 'pkcs1', 'its own'])
def test_a_key_that_never_signed_is_erased_with_nothing_held(app, auth_client, rows, held, stored):  # noqa: F811
    """What the module says of it on the way is not written while the module deletes (see ``rows``)."""
    held()
    identifier = rows.key('RSA-2048')
    free, _ = rows.row(identifier, pem={
        'missing': None, 'its own': True, 'pkcs1': pem_of(Token.keys[identifier], serialization.PublicFormat.PKCS1)}[stored])
    assert auth_client.delete(f'/api/v2/hsm/keys/{free}').status_code == 204
    assert Token.held == [None] and identifier not in Token.keys


def test_without_an_authority_on_an_hsm_the_module_is_asked_nothing_more(app, auth_client, rows):  # noqa: F811
    with app.app_context():
        assert not key_binding.bound_key_ids(), 'left by another test'
    free, identifier = rows.row(pem=None)
    assert _sign(auth_client, free).status_code == 200
    assert auth_client.delete(f'/api/v2/hsm/keys/{free}').status_code == 204
    assert Token.calls == [('sign', identifier), ('delete', identifier)]


def test_no_write_waits_for_the_module(app, bound, rows, held):  # noqa: F811
    """The public key read on the way is not written before the module has answered for good."""
    held()
    free, identifier = rows.row(pem=None)
    other = rows.provider()
    written = []

    def write_elsewhere(what, _identifier):
        with app.app_context():
            from models import HsmProvider
            db.session.get(HsmProvider, other).certification = f'{what} {len(written)}'
            db.session.commit()
        written.append(what)
    Token.before = write_elsewhere
    with app.app_context():
        assert HsmService.sign(free, b'x')
        db.session.rollback()  # the public key read for it is not kept
        assert HsmService.delete_key(free)
    assert written == ['public', 'sign', 'public', 'delete']


# ---------------------------------------------------------------- symmetric keys

def test_a_symmetric_key_is_nobodys(app, auth_client, rows, held):  # noqa: F811
    held()
    Token.symmetric.add('aes')
    secret, _ = rows.row('aes', pem=None, key_type='symmetric', purpose='encryption')
    assert auth_client.delete(f'/api/v2/hsm/keys/{secret}').status_code == 204
    assert Token.calls == [('delete', 'aes')]


def test_a_symmetric_row_under_the_identifier_of_a_ca_key_is_asked_about(app, auth_client, rows, held):  # noqa: F811
    """A module erases and signs by identifier: what the row says the key is protects nothing."""
    _first, identifier, name = held()
    secret, _ = rows.row(identifier, pem=None, key_type='symmetric', purpose='all', algorithm='AES-256')
    assert name in _sign(auth_client, secret).get_json()['message']
    r = auth_client.delete(f'/api/v2/hsm/keys/{secret}')
    assert r.status_code == 409 and Token.asked('delete') == Token.asked('sign') == [] and identifier in Token.keys


def test_a_secret_row_the_module_says_is_the_key_of_a_ca(app, auth_client, rows, held, monkeypatch):  # noqa: F811
    """Whatever the configurations say of the place: the module is asked, and has the last word."""
    _first, identifier, name = held()
    secret, _ = rows.row(identifier, pem=None, key_type='symmetric', purpose='all', algorithm='AES-256')
    monkeypatch.setattr(Token, 'erases_too', classmethod(lambda *a: False))
    r = auth_client.delete(f'/api/v2/hsm/keys/{secret}')
    assert r.status_code == 409 and name in r.get_json()['message'], r.data
    assert Token.asked('delete') == [] and identifier in Token.keys


@pytest.mark.parametrize('synced', [True, False])
def test_a_secret_key_an_earlier_version_took_for_a_pair(app, auth_client, rows, held, synced):  # noqa: F811
    """Its row is corrected in place by a sync; and it can be deleted, before or after one."""
    held()
    Token.symmetric.add('aes')
    row, _ = rows.row('aes', pem=None, algorithm='oct-HSM', purpose='encryption')
    if synced:
        with app.app_context():
            report = HsmService.sync_keys(db.session.get(HsmKey, row).provider_id)
        assert (report['removed'], report['missing_kept'], report['unchanged']) == (0, 0, 1)
        assert rows.get(row, 'key_type') == 'symmetric' and rows.get(row, 'algorithm') == 'AES-256'
    r = auth_client.delete(f'/api/v2/hsm/keys/{row}')
    assert r.status_code == 204, r.data
    assert Token.asked('delete') == ['aes'] and rows.get(row, 'id') is None


@pytest.mark.parametrize('algorithm', ['EC-P256', 'AES-256'])
def test_a_pair_of_no_ca_gone_beside_a_secret_key_becomes_it(app, rows, algorithm):  # noqa: F811
    row, identifier = rows.row(algorithm=algorithm)
    Token.keys.pop(identifier)
    Token.symmetric.add(identifier)
    with app.app_context():
        HsmService.sync_keys(db.session.get(HsmKey, row).provider_id)
    assert (rows.get(row, 'key_type'), rows.get(row, 'public_key_pem')) == ('symmetric', None)


def test_a_sync_corrects_the_kind_of_a_key(app, rows):  # noqa: F811
    identifier = rows.key()
    row, _ = rows.row(identifier, pem=None, key_type='symmetric', purpose='all', algorithm='AES-256')
    with app.app_context():
        HsmService.sync_keys(db.session.get(HsmKey, row).provider_id)
    assert [rows.get(row, f) for f in ('key_type', 'algorithm', 'purpose')] == ['asymmetric', 'EC-P256', 'signing']


def test_so_does_an_attachment(app, rows):  # noqa: F811
    row, _ = rows.row(rows.key(), pem=None, key_type='symmetric', purpose='all', algorithm='AES-256')
    with app.app_context():
        attached(row)
    assert (rows.get(row, 'key_type'), rows.get(row, 'purpose')) == ('asymmetric', 'signing')
    assert _still_signs(app, row)


@pytest.mark.parametrize('secrets_first', [False, True])
@pytest.mark.parametrize('make', ['root', 'ssh'])
def test_a_secret_key_beside_the_pair_of_a_ca_changes_nothing(app, auth_client, rows, held, make, secrets_first):  # noqa: F811
    """PKCS#11 lists a pair and a secret key of one CKA_ID as two keys of one identifier."""
    first, identifier, name = held(MAKERS[make])
    second, _ = rows.row(identifier)
    Token.symmetric.add(identifier)
    Token.secrets_first = secrets_first
    for row in (first, second):
        r = auth_client.post(f"/api/v2/hsm/providers/{rows.get(row, 'provider_id')}/sync")
        assert r.status_code == 200, r.data
        assert [rows.get(row, f) for f in ('key_type', 'algorithm', 'purpose', 'public_key_pem')] == [
            'asymmetric', 'EC-P256', 'signing', pem_of(Token.keys[identifier])]
    assert _still_signs(app, first)
    assert name in _sign(auth_client, second).get_json()['message']
    assert name in auth_client.delete(f'/api/v2/hsm/keys/{second}').get_json()['message']
    assert Token.asked('delete') == [] and identifier in Token.keys


@pytest.mark.parametrize('secrets_first', [False, True])
def test_and_makes_one_row_with_it(app, rows, secrets_first):  # noqa: F811
    identifier, provider_id = rows.key(), rows.provider()
    Token.symmetric.add(identifier)
    Token.secrets_first = secrets_first
    with app.app_context():
        HsmService.sync_keys(provider_id)
        assert [k.key_type for k in HsmKey.query.filter_by(provider_id=provider_id, key_identifier=identifier)] == [
            'asymmetric']


def test_the_secret_key_alone_does_not_replace_the_pair_of_a_ca(app, rows, held):  # noqa: F811
    first, identifier, _name = held()
    pair = Token.keys.pop(identifier)
    Token.symmetric.add(identifier)
    with app.app_context():
        report = HsmService.sync_keys(db.session.get(HsmKey, first).provider_id)
    assert report['missing_kept'] == 1 and rows.get(first, 'key_type') == 'asymmetric'
    Token.keys[identifier] = pair
    assert _still_signs(app, first)


@pytest.mark.parametrize('armor', ['PUBLIC KEY', 'RSA PUBLIC KEY'])
def test_a_stale_pkcs1_public_key_is_checked_like_any_other(app, auth_client, rows, held, armor):  # noqa: F811
    """The row holds the key that was there before, in the form an earlier version stored."""
    first, identifier, _name = held(algorithm='RSA-2048')
    former = pem_of(Token.keys[rows.key('RSA-2048')], serialization.PublicFormat.PKCS1).replace('PUBLIC KEY', armor)
    second, _ = rows.row(identifier, pem=former)
    r = _sign(auth_client, second)
    assert r.status_code == 409 and r.get_json()['details']['cause'] == 'wrong_key', r.data
    assert _still_signs(app, first)


def test_an_intermediate_proves_its_key_as_it_will_sign(app, rows):  # noqa: F811
    """The module lets the key sign RSA-PSS alone, as its owner allowed it to."""
    from services.ca_service import CAService
    key_id, _ = rows.row(rows.key('RSA-2048'))
    Token.pss_only = True
    with app.app_context():
        parent = CAService.create_internal_ca(descr='pss parent', dn={'CN': 'pss parent'}, key_type='prime256v1')
        made = CAService.create_internal_ca(descr='pss sub', dn={'CN': 'pss sub'}, hsm_key_id=key_id,
                                            caref=parent.refid, signature_scheme='pss')
        assert made.hsm_key_id == key_id


# ---------------------------------------------------------------- erasing

@pytest.mark.parametrize('without_public_key', [False, True], ids=['read', 'unread'])
@pytest.mark.parametrize('stored', [True, None], ids=['its own', 'missing'])
@pytest.mark.parametrize('make', ['root', 'pending', 'ssh'])
def test_a_second_row_never_erases(app, auth_client, rows, held, make, stored, without_public_key):  # noqa: F811
    first, identifier, name = held(MAKERS[make], without_public_key=without_public_key)
    second, _ = rows.row(identifier, pem=stored)
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    assert r.status_code == 409 and name in r.get_json()['message'], r.data
    success, details = _last_audit(app, 'hsm_key_deleted', second)
    assert success is False and name in details
    with app.app_context(), pytest.raises(HsmKeyBound):
        HsmService.delete_key(second)
    assert Token.asked('delete') == [] and identifier in Token.keys and rows.get(second, 'id')
    assert _still_signs(app, first)


def test_the_service_erases_no_key_of_a_ca_by_its_own_row(app, rows, held):  # noqa: F811
    first, identifier, _name = held()
    with app.app_context(), pytest.raises(HsmKeyBound):
        HsmService.delete_key(first)
    assert Token.calls == [] and rows.get(first, 'id')


def test_the_way_out_it_names_leaves_the_module_alone(app, auth_client, rows, held):  # noqa: F811
    first, identifier, _name = held()
    second, _ = rows.row(identifier)
    provider_id = rows.get(second, 'provider_id')
    with app.app_context():
        provider_name = db.session.get(HsmKey, second).provider.name
    said = auth_client.delete(f'/api/v2/hsm/keys/{second}').get_json()['message']
    assert f"delete HSM provider '{provider_name}'" in said
    assert auth_client.delete(f'/api/v2/hsm/providers/{provider_id}').status_code == 204
    assert rows.get(second, 'id') is None and Token.asked('delete') == [] and _still_signs(app, first)


def test_and_is_not_named_where_that_provider_cannot_go(app, auth_client, rows, held):  # noqa: F811
    first, _identifier, _name = held()
    _other, identifier, _ = held()
    second, _ = rows.row(identifier, provider_id=rows.get(first, 'provider_id'))
    said = auth_client.delete(f'/api/v2/hsm/keys/{second}').get_json()['message']
    assert 'delete HSM provider' not in said
    assert auth_client.delete(f"/api/v2/hsm/providers/{rows.get(first, 'provider_id')}").status_code == 409


def test_the_module_has_the_last_word_before_a_key_is_erased(app, auth_client, rows, held):  # noqa: F811
    """The row still holds the public key of what the module had there before."""
    first, identifier, name = held()
    second, _ = rows.row(identifier, pem=pem_of(Token.keys[rows.key()]))
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    assert r.status_code == 409 and name in r.get_json()['message'] and identifier in Token.keys


def test_a_known_key_gone_from_the_module_leaves_its_row(app, auth_client, rows, held):  # noqa: F811
    held()
    free, identifier = rows.row()
    del Token.keys[identifier]
    assert auth_client.delete(f'/api/v2/hsm/keys/{free}').status_code == 204
    assert rows.get(free, 'id') is None and Token.asked('delete') == [], 'nothing left to delete'


def test_what_was_read_before_does_not_erase(app, auth_client, rows, held):  # noqa: F811
    """The module holds the key and gives no public half: the one UCM read once may be another key's by now."""
    held()
    free, identifier = rows.row()
    Token.hidden.add(identifier)
    r = auth_client.delete(f'/api/v2/hsm/keys/{free}')
    assert r.status_code == 409 and 'cannot tell' in r.get_json()['message'], r.data
    assert Token.asked('delete') == [] and identifier in Token.keys and rows.get(free, 'id')
    Token.hidden.clear()
    assert auth_client.delete(f'/api/v2/hsm/keys/{free}').status_code == 204


@pytest.mark.parametrize('pem', [True, None], ids=['read', 'unread'])
def test_a_missing_right_is_not_the_answer_that_there_is_no_public_key(app, auth_client, rows, held, pem):  # noqa: F811
    held()
    second, identifier = rows.row(pem=pem)
    Token.unreadable = HsmOperationError('403 permission denied')
    r = auth_client.delete(f'/api/v2/hsm/keys/{second}')
    assert r.status_code == 500 and 'deletion error' in r.get_json()['message'], r.data
    if pem is None:
        r = _sign(auth_client, second)
        assert r.status_code == 500 and 'cannot tell' not in r.get_json()['message'], r.data
    assert Token.asked('delete') == Token.asked('sign') == [] and rows.get(second, 'id')


def test_a_disabled_key_says_what_to_do(app, auth_client, rows, held):  # noqa: F811
    held()
    free, _ = rows.row()
    Token.unreadable = HsmKeyDisabled('403 KeyDisabled')
    r = auth_client.delete(f'/api/v2/hsm/keys/{free}')
    said = r.get_json()
    assert r.status_code == 409 and said['details']['cause'] == 'key_disabled', r.data
    assert 'enable it' in said['message'] and "service's own tools" in said['message']
    assert Token.asked('delete') == [] and rows.get(free, 'id')


@pytest.mark.parametrize('path, body', [
    ('/api/v2/cas', {'type': 'root', 'commonName': 'no public half', 'validityYears': 1}),
    ('/api/v2/ssh/cas', {'descr': 'no public half', 'ca_type': 'user'})], ids=['x509', 'ssh'])
def test_an_authority_on_a_key_without_a_public_half(app, auth_client, rows, path, body):  # noqa: F811
    key_id, identifier = rows.row(pem=None)
    for refusal, cause, said_to_do in ((None, 'public_key_missing', 'restore it in the module'),
                                       (HsmKeyDisabled('403'), 'key_disabled', 'enable it')):
        Token.hidden.add(identifier)
        Token.unreadable = refusal
        r = auth_client.post(path, json={**body, 'hsm_key_id': key_id})
        said = r.get_json()
        assert r.status_code == 409 and said['details']['cause'] == cause, r.data
        assert said_to_do in said['message']


# ---------------------------------------------------------------- keys to choose from

@pytest.mark.parametrize('make', ['root', 'pending', 'ssh'])
def test_a_second_row_is_not_offered(app, auth_client, rows, held, make):  # noqa: F811
    _first, identifier, _name = held(MAKERS[make], without_public_key=True)
    second, _ = rows.row(identifier)
    free = [rows.row()[0], rows.row(pem=None)[0]]
    offered = {k['id'] for k in auth_client.get('/api/v2/hsm/keys?unused=true').get_json()['data']}
    assert second not in offered and offered.issuperset(free)
    assert Token.calls == [], 'no module is read for a list'


@pytest.mark.parametrize('second', sorted(MAKERS))
@pytest.mark.parametrize('first', ['root', 'pending', 'ssh'])
def test_a_second_row_takes_no_other_authority(app, rows, held, first, second):  # noqa: F811
    _key, identifier, name = held(MAKERS[first], without_public_key=True)
    row, _ = rows.row(identifier, pem=None if second != 'attached' else True)
    with app.app_context():
        with pytest.raises(HsmKeyBound, match=name):
            MAKERS[second](row)
        db.session.rollback()
        assert row not in key_binding.bound_key_ids()


def test_the_attachment_list_names_who_holds_the_key(app, auth_client, rows, held):  # noqa: F811
    from tests.test_ca_hsm_key_attach import _keyless_ca
    _first, identifier, name = held(without_public_key=True)
    second, _ = rows.row(identifier)
    ca_id, _cert = _keyless_ca(app, Token.keys[identifier], f'Keyless {uuid.uuid4().hex[:6]}')
    from services.hsm.ca_key_attach import compatible_keys
    with app.app_context():
        (key,) = compatible_keys(db.session.get(CA, ca_id), db.session.get(HsmKey, second).provider_id)
    assert name in key['held_by']


# ---------------------------------------------------------------- a key generated for nothing

def test_the_key_of_a_failed_ca_goes_and_no_other(app, auth_client, rows, held, monkeypatch):  # noqa: F811
    held()
    provider_id, label = rows.provider(), f'new-{uuid.uuid4().hex[:6]}'
    from services.trust_store import TrustStoreService

    def fails(*args, **kwargs):
        raise RuntimeError('no certificate')
    monkeypatch.setattr(TrustStoreService, 'create_ca_certificate', fails)
    body = {'type': 'root', 'commonName': label, 'validityYears': 1, 'hsm_provider_id': provider_id,
            'hsm_key_label': label, 'hsm_key_algorithm': 'EC-P256'}
    assert auth_client.post('/api/v2/cas', json=body).status_code == 500
    assert Token.asked('delete') == [label] and label not in Token.keys


@pytest.mark.parametrize('recorded', [True, False])
def test_unless_another_authority_took_it_meanwhile(app, rows, held, recorded):  # noqa: F811
    """A second provider synchronized the new key, and an authority is on it."""
    from services.ca.ca_creation import _discarding_new_hsm_key
    from types import SimpleNamespace
    first, identifier, _name = held()
    provider_id = rows.provider()
    if recorded:
        key_id, _ = rows.row(identifier, provider_id=provider_id)
    else:
        key_id = 10 ** 8
    with app.app_context(), pytest.raises(RuntimeError):
        with _discarding_new_hsm_key(provider_id, SimpleNamespace(id=key_id, key_identifier=identifier, label='new',
                                                                          public_key_pem=None)):
            raise RuntimeError('failed')
    assert identifier in Token.keys and _still_signs(app, first)


# ---------------------------------------------------------------- side by side

_CALLER = contextvars.ContextVar('caller', default=None)  # the module is called on another thread


class _Meeting:
    """One caller stopped inside the module until the other has had its time."""

    def __init__(self, app, where):
        self.app, self.where = app, where
        self.inside, self.go_on, self.outcome = threading.Event(), threading.Event(), {}

    def stop(self, what, _identifier):
        if (_CALLER.get(), what) == self.where:
            self.inside.set()
            self.go_on.wait(20)

    def start(self, name, work):
        def run():
            _CALLER.set(name)
            with self.app.app_context():
                try:
                    self.outcome[name] = work()
                except Exception as e:  # noqa: BLE001 - the outcome is what is read
                    db.session.rollback()
                    self.outcome[name] = e
                db.session.remove()
        thread = threading.Thread(target=run, name=name)
        thread.start()
        return thread

    def run(self, first, second, patience=1.0):
        """*first* is (name, work); the second one starts while it is in the module."""
        Token.before = self.stop
        threads = [self.start(*first)]
        assert self.inside.wait(20), self.outcome
        threads.append(self.start(*second))
        threads[1].join(patience)
        self.overtook = not threads[1].is_alive()
        self.go_on.set()
        for thread in threads:
            thread.join(60)
            assert not thread.is_alive()
        Token.before = None
        return self.outcome


def _on(app, key_id):
    with app.app_context():
        return [c.descr for model in (CA, SSHCertificateAuthority) for c in model.query.filter_by(hsm_key_id=key_id)]


@pytest.mark.parametrize('row', ['same', 'second'])
@pytest.mark.parametrize('make', sorted(MAKERS))
def test_an_authority_never_gets_a_key_being_erased(app, bound, rows, make, row, monkeypatch):  # noqa: F811
    from tests import hsm_shared_token
    erased, identifier = rows.row()
    taken = erased if row == 'same' else rows.row(identifier)[0]
    monkeypatch.setitem(hsm_shared_token._ORIGINALS, identifier, Token.keys[identifier])
    outcome = _Meeting(app, ('erase', 'delete')).run(
        ('erase', lambda: HsmService.delete_key(erased)), ('take', lambda: MAKERS[make](taken).id))
    assert outcome['erase'] is True, outcome
    assert isinstance(outcome['take'], (ValueError, HsmError)), outcome
    assert _on(app, taken) == [] and identifier not in Token.keys


@pytest.mark.parametrize('row', ['same', 'second'])
@pytest.mark.parametrize('make', sorted(MAKERS))
def test_a_key_being_taken_is_not_erased(app, bound, rows, make, row):  # noqa: F811
    erased, identifier = rows.row()
    taken = erased if row == 'same' else rows.row(identifier)[0]
    outcome = _Meeting(app, ('take', 'sign')).run(
        ('take', lambda: MAKERS[make](taken).id), ('erase', lambda: HsmService.delete_key(erased)))
    assert isinstance(outcome['take'], int), outcome
    assert isinstance(outcome['erase'], HsmKeyBound), outcome
    assert len(_on(app, taken)) == 1 and identifier in Token.keys and _still_signs(app, taken)


def test_whoever_waits_too_long_is_told_to_try_again(app, bound, rows, monkeypatch):  # noqa: F811
    monkeypatch.setattr(key_binding, 'TURN_TIMEOUT', 0.2)
    erased, identifier = rows.row()
    other, _ = rows.row()
    answers = {}

    def ask():
        for name, work in {**MAKERS, 'erase': HsmService.delete_key}.items():
            try:
                answers[name] = work(other)
            except HsmKeyBound as e:  # what the routes answer 409 for
                db.session.rollback()
                answers[name] = str(e)
    _Meeting(app, ('erase', 'delete')).run(('erase', lambda: HsmService.delete_key(erased)), ('ask', ask), 30)
    assert len(answers) == 6 and all('ry again' in str(said) for said in answers.values()), answers
    assert rows.get(other, 'id')


def test_a_lock_that_cannot_be_had_is_not_a_matter_of_time(app, auth_client, rows, monkeypatch):  # noqa: F811
    """A data directory without file locks: no erasure, on any try; the creations go on."""
    import errno
    from utils import process_lock
    free, identifier = rows.row()

    def flock(fd, operation):
        raise OSError(errno.ENOLCK, 'No locks available')
    monkeypatch.setattr(process_lock.fcntl, 'flock', flock)
    r = auth_client.delete(f'/api/v2/hsm/keys/{free}')
    said = r.get_json()['message']
    assert r.status_code == 409 and 'file locks' in said and 'ry again' not in said, r.data
    assert identifier in Token.keys and Token.asked('delete') == []
    with app.app_context():
        assert root(free).id


def test_two_authorities_are_made_side_by_side(app, bound, rows):  # noqa: F811
    """Nobody but an erasure makes a creation wait."""
    one, other = rows.row()[0], rows.row()[0]
    meeting = _Meeting(app, ('one', 'sign'))
    outcome = meeting.run(('one', lambda: root(one).id), ('other', lambda: ssh(other).id), 20)
    assert all(isinstance(made, int) for made in outcome.values()), outcome
    assert meeting.overtook


def test_a_creation_that_has_written_gives_way_to_an_erasure(app, bound, rows):  # noqa: F811
    """An approval holds the write lock of SQLite, which the erasure needs once the module has erased."""
    erased, identifier = rows.row()
    other, _ = rows.row()

    def approved():
        from services.ca_service import CAService
        parent = CAService.create_internal_ca(descr='approver', dn={'CN': 'approver'}, key_type='prime256v1')
        parent.tag = 'approved'
        db.session.flush()
        return CAService.create_internal_ca(descr='approved', dn={'CN': 'approved'}, hsm_key_id=other,
                                            caref=parent.refid, keep_transaction=True).id
    meeting = _Meeting(app, ('erase', 'delete'))
    outcome = meeting.run(('erase', lambda: HsmService.delete_key(erased)), ('approve', approved), 15)
    assert outcome['erase'] is True and isinstance(outcome['approve'], HsmKeyBound), outcome
    assert meeting.overtook and rows.get(erased, 'id') is None and _on(app, other) == []


@pytest.mark.parametrize('row', ['same', 'other'])
@pytest.mark.parametrize('stored', ['missing', 'pkcs1'])
@pytest.mark.parametrize('make', sorted(MAKERS))
def test_an_erasure_ends_while_a_creation_that_read_the_key_waits(app, bound, rows, make, stored, row, monkeypatch):  # noqa: F811
    """What the creation read or repaired is not left unwritten in a transaction the erasure then waits for."""
    monkeypatch.setattr(key_binding, 'TURN_TIMEOUT', 9)
    from tests import hsm_shared_token
    erased, identifier = rows.row(rows.key('RSA-2048'))
    taken = erased if row == 'same' else rows.row(rows.key('RSA-2048'))[0]
    monkeypatch.setitem(hsm_shared_token._ORIGINALS, identifier, Token.keys[identifier])
    read = {'missing': None, 'pkcs1': pem_of(Token.keys[rows.get(taken, 'key_identifier')],
                                             serialization.PublicFormat.PKCS1)}[stored]

    def take():
        rows.set(taken, public_key_pem=read)  # once the erasure has read its own row
        return MAKERS[make](taken).id
    outcome = _Meeting(app, ('erase', 'delete')).run(('erase', lambda: HsmService.delete_key(erased)), ('take', take), 2)
    assert outcome['erase'] is True and rows.get(erased, 'id') is None, outcome
    if row == 'other':
        assert isinstance(outcome['take'], int), outcome
    else:
        assert isinstance(outcome['take'], (ValueError, HsmError)), outcome
        assert not isinstance(outcome['take'], key_binding.HsmKeysBusy), outcome


def test_a_creation_read_for_its_approver_takes_no_key(app, rows, monkeypatch):  # noqa: F811
    """It stops where it would sign: nothing committed, nothing waited for."""
    from services.ca_service import CAService
    from utils import signature_watch
    key_id, _ = rows.row(pem=None)
    monkeypatch.setattr(key_binding, 'no_erasure', lambda *a: pytest.fail('it takes a key'))
    with app.app_context():
        parent = CAService.create_internal_ca(descr='reader', dn={'CN': 'reader'}, key_type='prime256v1')
        with pytest.raises(signature_watch.Rehearsed), signature_watch.rehearsal():
            CAService.create_internal_ca(descr='read', dn={'CN': 'read'}, hsm_key_id=key_id, caref=parent.refid)
        db.session.rollback()
    assert _on(app, key_id) == []


@pytest.mark.parametrize('when', ['waiting', 'signing'])
def test_a_parent_deleted_while_its_ca_is_made(app, auth_client, rows, monkeypatch, when):  # noqa: F811
    from services.ca_service import CAService
    key_id, _ = rows.row()
    with app.app_context():
        parent = CAService.create_internal_ca(descr='gone', dn={'CN': 'gone'}, key_type='prime256v1')
        parent_id = parent.id

    def delete_parent():
        assert _on_its_own(app, lambda: CAService.delete_ca(parent_id)) is not None
    if when == 'waiting':
        real = key_binding._turn

        def turn(*args):
            delete_parent()
            return real(*args)
        monkeypatch.setattr(key_binding, '_turn', turn)
    else:
        def once(what, _identifier):
            if what == 'sign':
                Token.before = None
                delete_parent()
        Token.before = once
    r = auth_client.post('/api/v2/cas', json={
        'type': 'intermediate', 'parentCAId': parent_id, 'commonName': 'orphan', 'validityYears': 1, 'hsm_key_id': key_id})
    assert r.status_code == 409 and r.get_json()['message'] == 'The parent CA was deleted meanwhile', r.data
    with app.app_context():
        assert db.session.get(CA, parent_id) is None
    assert _on(app, key_id) == []


def test_an_approval_that_commits_nothing_reads_its_parent_once(app, rows, monkeypatch):  # noqa: F811
    """The parent its approval holds is not read over: gone, it is refused where its certificates are counted."""
    from services.ca_service import CAService
    from utils.ca_serial_counter import IssuerGone
    key_id, _ = rows.row()
    real = key_binding._turn
    with app.app_context():
        parent = CAService.create_internal_ca(descr='gone', dn={'CN': 'gone'}, key_type='prime256v1')
        parent_id, refid = parent.id, parent.refid

        def turn(*args):
            _on_its_own(app, lambda: CAService.delete_ca(parent_id))
            return real(*args)
        monkeypatch.setattr(key_binding, '_turn', turn)
        with pytest.raises(IssuerGone):
            CAService.create_internal_ca(descr='orphan', dn={'CN': 'orphan'}, hsm_key_id=key_id, caref=refid,
                                         keep_transaction=True)
        db.session.rollback()
    assert _on(app, key_id) == []


def test_an_erasure_waits_with_nothing_held(app, rows, monkeypatch):  # noqa: F811
    free, _ = rows.row()
    real, held_meanwhile = key_binding.erasing, []

    def erasing():
        held_meanwhile.append(db.session().in_transaction())
        return real()
    monkeypatch.setattr(key_binding, 'erasing', erasing)
    with app.app_context():
        db.session.get(HsmKey, free)
        assert HsmService.delete_key(free)
    assert held_meanwhile == [False]


def test_a_new_key_another_authority_took_meanwhile(app, bound, rows):  # noqa: F811
    """A second provider lists the key as soon as the module has it."""
    label, taker = f'new-{uuid.uuid4().hex[:6]}', []
    provider_id = rows.provider()

    def take(what, identifier):
        if what == 'sign' and not taker:
            taker.append(None)
            twin, _ = rows.row(identifier)
            taker[0] = _on_its_own(app, lambda: ssh(twin).id)
            taker.append(twin)
    Token.before = take
    from services.ca_service import CAService
    with app.app_context():
        with pytest.raises(HsmKeyBound):
            CAService.create_internal_ca(descr=label, dn={'CN': label}, hsm_provider_id=provider_id,
                                         hsm_key_label=label, hsm_key_algorithm='EC-P256')
        db.session.remove()
    Token.before = None
    assert isinstance(taker[0], int), taker
    assert Token.asked('delete') == [] and _still_signs(app, taker[1])


def _on_its_own(app, work):
    """What *work* gives on another thread, as another request."""
    meeting = _Meeting(app, None)
    meeting.start('other', work).join(30)
    return meeting.outcome.get('other')


@pytest.mark.parametrize('makers', [('root', 'root'), ('root', 'ssh'), ('ssh', 'pending'), ('attached', 'root'),
                                    ('subordinate', 'attached')], ids='-'.join)
def test_two_rows_of_one_key_make_one_authority(app, bound, rows, makers, monkeypatch):  # noqa: F811
    """Both have checked before either commits, unless the first keeps the second waiting."""
    one, identifier = rows.row()
    two, _ = rows.row(identifier)
    both, locked, real_check, real_lock = threading.Barrier(2), set(), key_binding.refuse_same_token_key, \
        key_binding.lock_key

    def lock(key_id):
        locked.add(threading.current_thread().name)
        return real_lock(key_id)

    def check(key, public_key):
        real_check(key, public_key)
        if threading.current_thread().name in locked:
            try:
                both.wait(2)
            except threading.BrokenBarrierError:
                pass
    monkeypatch.setattr(key_binding, 'lock_key', lock)
    monkeypatch.setattr(key_binding, 'refuse_same_token_key', check)
    meeting = _Meeting(app, None)
    threads = [meeting.start(name, lambda make=make, key_id=key_id: MAKERS[make](key_id).id)
               for name, make, key_id in zip(('first', 'second'), makers, (one, two))]
    for thread in threads:
        thread.join(60)
    outcome = sorted(meeting.outcome.values(), key=lambda made: isinstance(made, Exception))
    assert isinstance(outcome[0], int) and isinstance(outcome[1], HsmKeyBound), outcome
    assert len(_on(app, one) + _on(app, two)) == 1


@pytest.fixture
def cluster(app, bound, monkeypatch):  # noqa: F811
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('a cluster runs on PostgreSQL')
        url = db.engine.url
    import services.scheduler_leader
    monkeypatch.setattr(provider_guard, 'ha_enabled', lambda: True)
    monkeypatch.setattr(key_binding, 'ha_enabled', lambda: True)
    monkeypatch.setattr(services.scheduler_leader, 'application_url', lambda: url)


def test_creations_leave_the_logins_their_connections(app, cluster, rows):  # noqa: F811
    """A creation logs in to its module while it holds its turn."""
    with app.app_context():
        from contextlib import ExitStack
        from models import HsmProvider
        provider = db.session.get(HsmProvider, rows.provider())
        with ExitStack() as creations:
            for _ in range(5):  # all that one pool gives
                creations.enter_context(key_binding.no_erasure())
            for engine in provider_guard._cluster_engines.values():
                engine.pool._timeout = 1
            with provider_guard._login_turn(provider, 5) as connection:
                assert connection is not None


def test_more_creations_than_connections_are_told_to_try_again(app, cluster, rows, monkeypatch):  # noqa: F811
    monkeypatch.setattr(key_binding, 'TURN_TIMEOUT', 1.5)
    other, _ = rows.row()
    with app.app_context():
        from contextlib import ExitStack
        with ExitStack() as creations:
            for _ in range(5):  # all that the pool gives
                creations.enter_context(key_binding._cluster_turn(True, 'taking an HSM key', 1))
            with pytest.raises(key_binding.HsmKeysBusy, match='Try again shortly'):
                root(other)
        db.session.rollback()
        assert root(other).id


@pytest.mark.parametrize('first', ['erase', 'take'])
def test_nodes_that_share_the_database_alone_keep_to_it(app, cluster, rows, monkeypatch, tmp_path, first):  # noqa: F811
    erased, identifier = rows.row()
    taken, _ = rows.row(identifier)

    def on_a_node(name, work):
        def run():
            directory = tmp_path / name
            directory.mkdir()
            monkeypatch.setattr(key_binding.Config, 'DATA_DIR', directory)
            return work()
        return name, run
    callers = {'erase': on_a_node('erase', lambda: HsmService.delete_key(erased)),
               'take': on_a_node('take', lambda: root(taken).id)}
    second = 'take' if first == 'erase' else 'erase'
    outcome = _Meeting(app, (first, {'erase': 'delete', 'take': 'sign'}[first])).run(callers[first], callers[second])
    assert isinstance(outcome[second], (HsmKeyBound, HsmError)) and not isinstance(outcome[first], Exception), outcome
    assert (identifier in Token.keys) is (first == 'take') and len(_on(app, taken)) == (first == 'take')

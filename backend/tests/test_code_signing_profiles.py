"""Code signing profiles, the API key bound to one, and who can sign (#537)."""
import base64
import json
import re
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding

from auth.permissions import (
    CA_SCOPABLE_PERMISSIONS, CUSTOM_ROLE_GRANTABLE_PERMISSIONS, GROUP_GRANTABLE_PERMISSIONS, ROLE_PERMISSIONS,
    is_reserved_permission,
)
from models import APIKey, AuditLog, CA, Certificate, User, db
from models.code_signing import CodeSigningProfileKey
from tests.code_signing_support import BASE, PASSWORD, Api, clear, request_of
from tests.test_code_signing import TSA_KEYS, _check_signature, _configure, _row, pki  # noqa: F401  (fixture)
from services.code_signing import authenticode
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(scope='module')
def tsa(app, pki):  # noqa: F811
    from models import SystemConfig
    with app.app_context():
        before = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in TSA_KEYS}
        _configure(tsa_enabled='true', tsa_signer_cert_refid=pki['tsa'], tsa_ca_refid=None)
    yield pki
    with app.app_context():
        _configure(**before)


@pytest.fixture
def api(app, auth_client, tsa):
    clear(app)
    yield Api(app, auth_client)
    clear(app)


@pytest.fixture
def refid(tsa):
    return tsa['p256']


def _reason(response):
    return response.get_json()['details']['reason']


def _audited(app, action):
    with app.app_context():
        return [(row.success, row.details) for row in
                AuditLog.query.filter_by(action=action).order_by(AuditLog.id)]


# ---- The profile ------------------------------------------------------------------

def test_a_profile_has_safe_defaults(api, refid):
    made = api.profile(refid)
    assert (made['digest_algorithms'], made['file_types']) == (['sha256'], ['pe', 'msi'])
    assert (made['timestamp'], made['hourly_quota'], made['enabled']) == (True, 60, True)
    assert made['certificate']['refid'] == refid and made['warnings'] == []
    assert api.call('GET', f"{BASE}/profiles/{made['id']}").get_json()['data']['name'] == 'Profile'
    assert [p['name'] for p in api.call('GET', f'{BASE}/profiles').get_json()['data']] == ['Profile']


@pytest.mark.parametrize('field, value', [
    ('name', ''), ('name', 'x' * 101), ('name', 7), ('name', 'a\nb'),
    ('digest_algorithms', []), ('digest_algorithms', ['sha1']), ('digest_algorithms', 'sha256'),
    ('file_types', []), ('file_types', ['ps1']), ('hourly_quota', 0), ('hourly_quota', 3601),
    ('hourly_quota', True), ('timestamp', 'false'), ('timestamp_required', True), ('enabled', 'yes'), ('program_name', 'x' * 257),
    ('program_url', 'ftp://example.test'), ('certificate_refid', None), ('tipo', 1)])
def test_a_wrong_field_is_refused_by_its_name(api, refid, field, value):
    body = {'name': 'P', 'certificate_refid': refid, field: value}
    r = api.call('POST', f'{BASE}/profiles', body)
    assert r.status_code == 400, r.data
    assert r.get_json()['details']['field'] == field
    made = api.profile(refid)
    assert api.call('PUT', f"{BASE}/profiles/{made['id']}", {field: value}).status_code == 400


def test_a_name_is_taken_once(api, refid):
    api.profile(refid)
    assert api.profile(refid, expect=409)['details']['reason'] == 'name_taken'


@pytest.mark.parametrize('options, reason', [
    ({'eku': ()}, 'usage'), ({'start': -30, 'end': -1}, 'validity'), ({'revoked': True}, 'revoked'),
    ({'stored_key': None}, 'key'), ({'caref': None}, 'issuer')])
def test_a_certificate_that_cannot_sign_makes_no_profile(app, api, tsa, options, reason):
    with app.app_context():
        unfit = _row(tsa, **options)
    assert api.profile(unfit, expect=400)['details']['reason'] == reason
    assert api.profile('no-such-refid', expect=400)['details']['reason'] == 'not_found'
    made = api.profile(tsa['p256'])
    assert api.update(made, expect=400, certificate_refid=unfit)['details']['reason'] == reason


def test_a_profile_is_changed_and_deleted_with_its_keys(app, api, refid):
    made = api.profile(refid)
    key = api.key(made)
    assert api.update(made, hourly_quota=5, name='Renamed')['data']['hourly_quota'] == 5
    assert api.sign(key['key'], 'Renamed').status_code == 200
    r = api.call('DELETE', f"{BASE}/profiles/{made['id']}")
    assert r.status_code == 200 and r.get_json()['data']['revoked_keys'] == 1
    with app.app_context():
        assert CodeSigningProfileKey.query.count() == 0
        assert db.session.get(APIKey, key['id']).is_active is False
    assert api.sign(key['key'], made).status_code == 401
    assert {'code_signing_profile_created', 'code_signing_profile_updated', 'code_signing_profile_deleted'} <= {
        a for a in ('code_signing_profile_created', 'code_signing_profile_updated', 'code_signing_profile_deleted')
        if _audited(app, a)}


def test_the_audit_says_when_a_key_can_be_exported_again(app, api, tsa):
    one, two = tsa['p256'], tsa['p384']
    made, twin = api.profile(one), api.profile(one, 'Twin')
    with app.app_context():
        serial = Certificate.query.filter_by(refid=one).one().serial_number
    def last(action):
        return _audited(app, action)[-1][1]
    # Another profile still names it: its key stays reserved
    api.update(made, certificate_refid=two)
    said = last('code_signing_profile_updated')
    assert one in said and serial in said and 'stays reserved' in said and 'exported again' not in said
    api.update(twin, certificate_refid=two)
    said = last('code_signing_profile_updated')
    assert one in said and serial in said and 'private key can be exported again' in said
    api.update(twin, hourly_quota=7)
    assert 'exported again' not in last('code_signing_profile_updated')
    api.call('DELETE', f"{BASE}/profiles/{twin['id']}")
    assert two in last('code_signing_profile_deleted') and 'stays reserved' in last('code_signing_profile_deleted')
    api.call('DELETE', f"{BASE}/profiles/{made['id']}")
    said = last('code_signing_profile_deleted')
    assert two in said and 'private key can be exported again' in said


def test_an_older_node_of_the_cluster_holds_profiles_back(api, refid, monkeypatch):
    """A node before 3.17 would still export the reserved key."""
    from auth import api_key_networks
    monkeypatch.setattr(api_key_networks, 'nodes_not_enforcing', lambda since=None: ['n2 (3.16)'])
    assert 'n2 (3.16)' in api.profile(refid, expect=409)['message']


# ---- Rights -----------------------------------------------------------------------

def test_the_three_permissions_are_filed_with_their_neighbours():
    assert is_reserved_permission('write:code_signing')
    assert {'read:code_signing', 'sign:code_signing'} <= set(CUSTOM_ROLE_GRANTABLE_PERMISSIONS)
    assert 'write:code_signing' not in CUSTOM_ROLE_GRANTABLE_PERMISSIONS
    assert 'read:code_signing' in ROLE_PERMISSIONS['auditor']
    for role in ('operator', 'viewer', 'none'):
        assert not [p for p in ROLE_PERMISSIONS[role] if 'code_signing' in p]
    assert not {'write:code_signing', 'sign:code_signing'} & set(GROUP_GRANTABLE_PERMISSIONS)
    # Global permissions: none can be limited to some CAs (#464)
    assert not [p for p in CA_SCOPABLE_PERMISSIONS if 'code_signing' in p]


@pytest.mark.parametrize('role, reads', [('operator', False), ('viewer', False), ('auditor', True)])
def test_only_an_administrator_writes(app, api, refid, create_user, role, reads):
    made = api.profile(refid)
    user = create_user(username=f'cs-{role}', role=role)
    client = app.test_client()
    assert client.post('/api/v2/auth/login', json={'username': user['username'],
                                                   'password': 'TestPass123!'}).status_code == 200
    for method, path in (('POST', '/profiles'), ('PUT', f"/profiles/{made['id']}"),
                         ('DELETE', f"/profiles/{made['id']}"), ('POST', f"/profiles/{made['id']}/keys"),
                         ('POST', '/sign')):
        assert client.open(BASE + path, method=method, json={}).status_code == 403, path
    for path in ('/profiles', f"/profiles/{made['id']}", '/signatures'):
        assert client.get(BASE + path).status_code == (200 if reads else 403), path


def test_a_role_is_not_given_write(api):
    r = api.call('POST', '/api/v2/rbac/roles', {'name': 'cs-writer', 'permissions': ['write:code_signing']})
    assert r.status_code in (400, 403), r.data


# ---- The key bound to a profile ---------------------------------------------------

def test_a_linked_key_signs_and_does_nothing_else(app, api, refid):
    made = api.profile(refid, program_name='Tool', program_url='https://example.test/')
    key = api.key(made)
    assert key['permissions'] == ['sign:code_signing'] and key['key'].startswith('ucm_ak_')
    r = api.sign(key['key'], made, file_name='setup.exe')
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    signer, _certs, token = _check_signature(
        base64.b64decode(data['signature']), authenticode.read_signing_request(request_of()))
    assert token is not None and data['certificate_serial'] and data['timestamp_time']
    listed = api.call('GET', f"{BASE}/profiles/{made['id']}").get_json()['data']['keys']
    assert [(k['id'], k['name'], k['usable']) for k in listed] == [(key['id'], 'CI', True)]
    assert 'key' not in listed[0] and 'key_hash' not in json.dumps(listed)


def test_every_other_route_refuses_a_linked_key(app, api, refid):
    """By default: each route that signs an account in, those of its own account and /auth/verify included."""
    from auth.unified import has_permission
    made = api.profile(refid)
    key = api.key(made)
    mine = f"/api/v2/account/apikeys/{key['id']}"
    for method, path, body in (
            ('GET', '/api/v2/account/apikeys', None), ('GET', mine, None), ('PATCH', mine, {'name': 'taken'}),
            ('POST', f'{mine}/regenerate', {}), ('DELETE', mine, None),
            ('POST', '/api/v2/account/apikeys', {'name': 'x', 'permissions': ['sign:code_signing']}),
            ('GET', '/api/v2/auth/verify', None), ('GET', f'{BASE}/profiles', None)):
        r = api.call(method, path, body, key=key['key'])
        assert r.status_code == 403 and 'only signs' in r.get_json()['message'], (method, path, r.data)
    refused, guarded = [], 0
    for rule in app.url_map.iter_rules():
        view = app.view_functions[rule.endpoint]
        if not hasattr(view, 'key_scopes') or rule.endpoint == 'code_signing_v2.sign':
            continue
        guarded += 1
        path = rule.rule
        for name in rule.arguments:
            path = re.sub(rf'<[^<>]*\b{name}>', '1', path)
        method = sorted(rule.methods - {'HEAD', 'OPTIONS'})[0]
        r = api.call(method, path, None, key=key['key'])
        if r.status_code != 403 or 'only signs' not in r.get_data(as_text=True):
            refused.append((method, path, r.status_code))
    assert guarded > 500 and refused == []
    with app.app_context():
        row = db.session.get(APIKey, key['id'])
        assert (row.name, row.is_active, row.last_used_at) == ('CI', True, None)
    assert api.sign(key['key'], made).status_code == 200


def test_a_signing_key_that_lost_its_link_stays_one(app, api, refid):
    """A restore can drop the profile and leave the key: it opens nothing, and only a session manages it."""
    made = api.profile(refid)
    key = api.key(made)
    mine = f"/api/v2/account/apikeys/{key['id']}"
    star = api.call('POST', '/api/v2/account/apikeys', {
        'name': 'star', 'permissions': ['*'], 'password': PASSWORD}).get_json()['data']
    try:
        with app.app_context():
            CodeSigningProfileKey.query.delete()
            db.session.commit()
        for method, path in (('GET', mine), ('DELETE', mine), ('GET', '/api/v2/auth/verify')):
            r = api.call(method, path, key=key['key'])
            assert r.status_code == 403 and 'only signs' in r.get_json()['message'], (method, path, r.data)
        r = api.sign(key['key'], made)
        assert r.status_code == 403 and _reason(r) == 'not_linked'
        for method, path, body in (('PATCH', mine, {'name': 'taken'}), ('POST', f'{mine}/regenerate', {}),
                                   ('DELETE', mine, None)):
            r = api.call(method, path, body, key=star['key'])
            assert r.status_code == 403 and 'code signing profile' in r.get_json()['message'], (method, r.data)
        assert api.call('DELETE', mine).status_code == 200
    finally:
        _drop_key(api, star['id'])


def test_its_owner_and_an_administrator_manage_it_from_a_session_only(app, api, refid, drop_new_users):
    made = api.profile(refid)
    key = api.key(made)
    mine = f"/api/v2/account/apikeys/{key['id']}"
    star = api.call('POST', '/api/v2/account/apikeys', {
        'name': 'star', 'permissions': ['*'], 'password': PASSWORD}).get_json()['data']
    try:
        for method, path, body in (('PATCH', mine, {'name': 'taken'}), ('POST', f'{mine}/regenerate', {}),
                                   ('DELETE', mine, None)):
            r = api.call(method, path, body, key=star['key'])
            assert r.status_code == 403 and 'code signing profile' in r.get_json()['message'], (method, r.data)
        assert api.call('PATCH', mine, {'name': 'renamed'}).status_code == 200
        r = api.call('POST', f'{mine}/regenerate', {'password': PASSWORD})
        assert r.status_code == 201, r.data
        assert api.sign(r.get_json()['data']['key'], made).status_code == 200
        _owned_by(app, key['id'])  # now another account's, which the administrator manages
        shown, = api.call('GET', f"{BASE}/profiles/{made['id']}").get_json()['data']['keys']
        assert shown['owner'] == 'cs-owner'
        theirs = f"/api/v2/users/{shown['owner_id']}/apikeys/{key['id']}"
        assert api.call('DELETE', theirs, key=star['key']).status_code == 403
        assert api.call('DELETE', theirs).status_code == 200
        assert api.sign(r.get_json()['data']['key'], made).status_code == 401
    finally:
        _drop_key(api, star['id'])
        clear(app)


@pytest.mark.parametrize('fields', [{'expires_days': None}, {'expires_days': 0}, {'expires_days': 366},
                                    {'expires_days': 'x'}, {'name': ''}, {'allowed_networks': ['nonsense']}])
def test_a_linked_key_needs_an_end_a_name_and_real_networks(api, refid, fields):
    made = api.profile(refid)
    api.key(made, expect=400, **fields)


def test_a_linked_key_without_any_expiry_sent_is_refused(api, refid):
    made = api.profile(refid)
    r = api.call('POST', f"{BASE}/profiles/{made['id']}/keys", {'name': 'CI', 'password': PASSWORD})
    assert r.status_code == 400 and r.get_json()['details']['field'] == 'expires_days'


def test_creating_a_key_takes_a_session_and_its_password(api, refid):
    made = api.profile(refid)
    assert api.key(made, expect=403, password='wrong')['details']['reauth'] == 'password'
    star = api.call('POST', '/api/v2/account/apikeys', {
        'name': 'star', 'permissions': ['*'], 'password': PASSWORD}).get_json()['data']
    try:
        r = api.call('POST', f"{BASE}/profiles/{made['id']}/keys", {
            'name': 'x', 'expires_days': 3, 'password': PASSWORD}, key=star['key'])
        assert r.status_code == 403 and 'interactive session' in r.get_json()['message'], r.data
    finally:
        _drop_key(api, star['id'])


def _drop_key(api, key_id):
    for _ in range(2):
        api.call('DELETE', f'/api/v2/account/apikeys/{key_id}')


def test_its_networks_bind_it(api, refid):
    made = api.profile(refid)
    key = api.key(made, allowed_networks=['192.0.2.0/24'])
    assert key['allowed_networks'] == ['192.0.2.0/24']
    assert api.sign(key['key'], made).status_code == 403


def test_a_session_never_signs(app, api, refid):
    made = api.profile(refid)
    api.key(made)  # its account holds a key that may
    r = api.sign(None, made)
    assert r.status_code == 403 and _reason(r) == 'api_key_required'
    assert api.journal() == []


def test_a_wide_key_without_a_link_signs_nothing(app, api, refid):
    from auth.unified import AuthManager
    made = api.profile(refid)
    with app.app_context():
        admin = User.query.filter_by(username='admin').one().id
        keys = [AuthManager().create_api_key(admin, f'wide {perms}', perms, expires_days=1)
                for perms in (['*'], ['sign:code_signing'], ['sign:*'])]
    try:
        for key in keys:
            known, unknown = api.sign(key['key'], made), api.sign(key['key'], 999999)
            assert known.status_code == unknown.status_code == 403
            assert _reason(known) == 'not_linked'
            # Nothing tells a real profile from one that does not exist
            assert known.get_json()['message'] == unknown.get_json()['message']
            assert 'Profile' not in known.get_json()['message']
    finally:
        with app.app_context():
            APIKey.query.filter(APIKey.id.in_([k['id'] for k in keys])).delete(synchronize_session=False)
            db.session.commit()


def test_a_key_of_another_profile_learns_nothing(api, tsa):
    one, two = api.profile(tsa['p256'], 'One'), api.profile(tsa['p384'], 'Two')
    key = api.key(one)
    api.update(two, enabled=False)
    answers = [api.sign(key['key'], named) for named in (two, 'Two', 'Nobody', 999999)]
    assert {a.status_code for a in answers} == {403}
    assert len({a.get_json()['message'] for a in answers}) == 1


def test_ordinary_routes_never_give_the_right_nor_the_link(app, api, refid):
    made = api.profile(refid)
    r = api.call('POST', '/api/v2/account/apikeys', {
        'name': 'x', 'permissions': ['sign:code_signing'], 'password': PASSWORD})
    assert r.status_code == 400, r.data
    key = api.key(made)
    for change in ({'permissions': ['*']}, {'expires_at': None}, {'allowed_networks': ['192.0.2.0/24']}):
        assert api.call('PATCH', f"/api/v2/account/apikeys/{key['id']}", change).status_code == 400, change
    assert api.call('PATCH', f"/api/v2/account/apikeys/{key['id']}", {'name': 'renamed'}).status_code == 200
    with app.app_context():
        assert CodeSigningProfileKey.query.count() == 1


def test_a_regenerated_key_keeps_the_link_and_its_old_secret_loses_it(app, api, refid):
    made = api.profile(refid)
    key = api.key(made)
    r = api.call('POST', f"/api/v2/account/apikeys/{key['id']}/regenerate", {'password': PASSWORD})
    assert r.status_code == 201, r.data
    fresh = r.get_json()['data']
    assert fresh['expires_at']
    assert api.sign(key['key'], made).status_code == 401
    assert api.sign(fresh['key'], made).status_code == 200
    with app.app_context():
        link = CodeSigningProfileKey.query.one()
        assert link.key_hash == db.session.get(APIKey, key['id']).key_hash


def test_a_bound_key_has_a_reference_that_never_changes(app, api, refid):
    """Its name, prefix and secret change, and its number is reused: the reference names it in the journal
    and in the audit."""
    made = api.profile(refid)
    first, second = api.key(made, 'CI'), api.key(made, 'CI')
    ref = first['key_reference']
    assert len(ref) == 36 and ref != second['key_reference']
    mine = f"/api/v2/account/apikeys/{first['id']}"
    assert api.sign(first['key'], made).status_code == 200
    assert api.call('PATCH', mine, {'name': 'Renamed'}).status_code == 200
    fresh = api.call('POST', f'{mine}/regenerate', {'password': PASSWORD}).get_json()['data']
    assert api.sign(fresh['key'], made).status_code == 200
    assert api.sign(second['key'], made).status_code == 200
    shown = {k['id']: k['key_reference'] for k in api.call('GET', f"{BASE}/profiles/{made['id']}").get_json()['data']['keys']}
    assert shown == {first['id']: ref, second['id']: second['key_reference']}
    assert [(s['key_name'], s['key_reference']) for s in api.journal(key=ref)] == [('Renamed', ref), ('CI', ref)]
    assert [s['key_reference'] for s in api.journal(key='CI')] == [second['key_reference'], ref]
    for action, count in (('code_signing_key_created', 1), ('apikey_regenerate', 1), ('code_signed', 2)):
        assert sum(ref in details for _ok, details in _audited(app, action)) == count, action
    api.call('DELETE', mine)
    assert ref in _audited(app, 'apikey_revoke')[-1][1]
    api.call('DELETE', mine)
    assert ref in _audited(app, 'apikey_delete')[-1][1]
    assert len(api.journal(key=ref)) == 2  # still found once the key is gone


def test_a_wide_key_does_not_take_the_link_by_regenerating(app, api, refid):
    """A `*` key signs nothing itself: the new secret of a linked key would do it for it."""
    made = api.profile(refid)
    key = api.key(made)
    star = api.call('POST', '/api/v2/account/apikeys', {
        'name': 'star', 'permissions': ['*'], 'password': PASSWORD}).get_json()['data']
    try:
        r = api.call('POST', f"/api/v2/account/apikeys/{key['id']}/regenerate", {}, key=star['key'])
        assert r.status_code == 403 and 'key' not in (r.get_json().get('data') or {})
        assert api.sign(key['key'], made).status_code == 200
    finally:
        _drop_key(api, star['id'])


def test_deleting_the_owner_drops_the_link(app, api, refid, drop_new_users):
    made = api.profile(refid)
    key = api.key(made)
    _owned_by(app, key['id'])
    with app.app_context():
        owner = User.query.filter_by(username='cs-owner').one().id
    r = api.call('DELETE', f'/api/v2/users/{owner}')
    assert r.status_code in (200, 204), r.data
    with app.app_context():
        assert CodeSigningProfileKey.query.count() == 0


def test_a_deleted_key_leaves_no_link_to_the_next_one(app, api, refid):
    """SQLite gives the number of the last deleted key to the next one."""
    made = api.profile(refid)
    key = api.key(made)
    _drop_key(api, key['id'])
    with app.app_context():
        assert CodeSigningProfileKey.query.count() == 0
        # Deleted behind UCM's back, its link left: the number of a key proves nothing
        from auth.unified import AuthManager
        admin = User.query.filter_by(username='admin').one().id
        gone = AuthManager().create_api_key(admin, 'gone', ['sign:code_signing'], expires_days=1)
        row = db.session.get(APIKey, gone['id'])
        db.session.add(CodeSigningProfileKey(profile_id=made['id'], key_hash=row.key_hash))
        db.session.delete(row)
        db.session.commit()
        taken = AuthManager().create_api_key(admin, 'next', ['sign:code_signing'], expires_days=1)
    r = api.sign(taken['key'], made)
    assert r.status_code == 403 and _reason(r) == 'not_linked'


def _owned_by(app, key_id, **account):
    """Move the key to an account of its own, whose columns the test then changes."""
    with app.app_context():
        user = User.query.filter_by(username='cs-owner').first()
        if user is None:
            user = User(username='cs-owner', email='cs-owner@test.local', role='admin', active=True)
            user.set_password('TestPass123!')
            db.session.add(user)
            db.session.flush()
        user.role, user.active, user.force_password_change = 'admin', True, False
        for column, value in account.items():
            setattr(user, column, value)
        db.session.get(APIKey, key_id).user_id = user.id
        db.session.commit()


@pytest.mark.parametrize('account, status', [
    ({}, 200), ({'active': False}, 401), ({'role': 'operator'}, 403), ({'force_password_change': True}, 200)])
def test_the_owner_s_state_decides(app, api, refid, drop_new_users, account, status):
    made = api.profile(refid)
    key = api.key(made)
    _owned_by(app, key['id'], **account)
    assert api.sign(key['key'], made).status_code == status
    clear(app)


def test_two_factor_and_session_policies_leave_a_key_alone(app, api, refid):
    from models import SystemConfig
    made = api.profile(refid)
    key = api.key(made)
    with app.app_context():
        names = ('enforce_2fa', 'session_timeout', 'session_max_lifetime')
        before = {n: getattr(SystemConfig.query.filter_by(key=n).first(), 'value', None) for n in names}
        _configure(enforce_2fa='true', session_timeout='300', session_max_lifetime='3600')
    try:
        assert api.sign(key['key'], made).status_code == 200
    finally:
        with app.app_context():
            _configure(**before)


def test_an_expired_key_stops(app, api, refid):
    made = api.profile(refid)
    key = api.key(made)
    with app.app_context():
        db.session.get(APIKey, key['id']).expires_at = utc_now() - timedelta(seconds=1)
        db.session.commit()
    assert api.sign(key['key'], made).status_code == 401


# ---- What a profile lets through --------------------------------------------------

def test_the_profile_decides_types_and_algorithms(api, refid):
    made = api.profile(refid, file_types=['msi'], digest_algorithms=['sha384'])
    key = api.key(made)
    assert _reason(api.sign(key['key'], made, request_of('pe', 'sha384'))) == 'file_type'
    assert _reason(api.sign(key['key'], made, request_of('msi', 'sha256'))) == 'digest_algorithm'
    assert api.sign(key['key'], made, request_of('msi', 'sha384')).status_code == 200


def test_a_disabled_profile_refuses_at_once(api, refid):
    made = api.profile(refid)
    key = api.key(made)
    api.update(made, enabled=False)
    r = api.sign(key['key'], made)
    assert r.status_code == 403 and _reason(r) == 'profile_disabled'
    api.update(made, enabled=True)
    assert api.sign(key['key'], made).status_code == 200


@pytest.mark.parametrize('body, field', [
    ({'request': 'not base64 !'}, 'request'), ({'request': 'A' * 2000}, 'request'), ({'request': ''}, 'request'),
    ({'request': 5}, 'request'), ({'file_name': 'x' * 256}, 'file_name'), ({'file_name': 'a\x00b'}, 'file_name'),
    ({'file_name': 5}, 'file_name'), ({'profile': None}, 'profile'), ({'certificate_refid': 'x'}, 'certificate_refid')])
def test_a_wrong_request_is_bounded_and_named(api, refid, body, field):
    made = api.profile(refid)
    key = api.key(made)
    sent = {'profile': made['id'], 'request': base64.b64encode(request_of()).decode(), **body}
    r = api.call('POST', f'{BASE}/sign', sent, key=key['key'])
    assert r.status_code == 400 and r.get_json()['details']['field'] == field, r.data
    assert api.journal() == []


def test_octets_that_are_no_file_digest_are_refused(api, refid):
    made = api.profile(refid)
    r = api.sign(api.key(made)['key'], made, b'\x30\x03\x02\x01\x05')
    assert r.status_code == 400 and api.journal() == []


def test_the_certificate_is_read_again_at_each_signature(app, api, tsa):
    with app.app_context():
        refid = _row(tsa)
    made = api.profile(refid)
    key = api.key(made)
    assert api.sign(key['key'], made).status_code == 200
    with app.app_context():
        row = Certificate.query.filter_by(refid=refid).one()
        row.revoked = True
        db.session.commit()
    r = api.sign(key['key'], made)
    assert r.status_code == 409 and _reason(r) == 'revoked'
    assert len(api.journal()) == 1
    shown = api.call('GET', f"{BASE}/profiles/{made['id']}").get_json()['data']['certificate']
    assert shown['problem']['reason'] == 'revoked'


def test_the_profile_follows_a_renewal_in_place(app, api, create_cert, pki):  # noqa: F811
    with app.app_context():
        issuing = CA.query.filter_by(refid=pki['cas']['issuing']).one().id
    cert = create_cert(cn='Code renewed', ca_id=issuing, cert_type='code_signing', key_type='EC', curve='P-256')
    made = api.profile(cert['refid'])
    key = api.key(made)
    before = api.sign(key['key'], made).get_json()['data']['certificate_serial']
    r = api.call('POST', f"/api/v2/certificates/{cert['id']}/renew", {})
    assert r.status_code == 200, r.data
    after = api.sign(key['key'], made)
    assert after.status_code == 200, after.data
    assert after.get_json()['data']['certificate_serial'] != before


def test_a_profile_without_timestamp_never_asks_for_one(app, api, refid):
    """Even with a TSA that answers: what the profile says is what every signature gets."""
    made = api.profile(refid, timestamp=False)
    warning, = made['warnings']
    assert warning['code'] == 'no_timestamp' and 'expires' in warning['message']
    data = api.sign(api.key(made)['key'], made).get_json()['data']
    _signer, _certs, token = _check_signature(
        base64.b64decode(data['signature']), authenticode.read_signing_request(request_of()))
    assert (token, data['timestamp_time'], data['timestamp_serial']) == (None, None, None)
    assert 'timestamp none' in _audited(app, 'code_signed')[-1][1]
    assert 'timestamp none' in _audited(app, 'code_signing_profile_created')[-1][1]
    api.update(made, timestamp=True)
    data = api.sign(api.key(made, 'again')['key'], made).get_json()['data']
    assert data['timestamp_serial'] and f"timestamp {data['timestamp_serial']}" in _audited(app, 'code_signed')[-1][1]


def test_an_untimestamped_signature_takes_a_profile_that_allows_it(app, api, refid):
    made = api.profile(refid)
    loose = api.profile(refid, 'Loose', timestamp=False)
    strict_key, loose_key = api.key(made), api.key(loose)
    with app.app_context():
        _configure(tsa_enabled='false')
    try:
        r = api.sign(strict_key['key'], made)
        assert r.status_code == 503 and _reason(r) == 'timestamp_disabled'
        r = api.sign(loose_key['key'], loose)
        assert r.status_code == 200 and r.get_json()['data']['timestamp_time'] is None
        assert [w['code'] for w in api.update(made, hourly_quota=7)['data']['warnings']] == ['timestamp_unavailable']
    finally:
        with app.app_context():
            _configure(tsa_enabled='true')
    assert len(api.journal()) == 1


def _made_here(pki, **columns):  # noqa: F811
    """``_row`` whose key UCM recorded as its own, as each of its generations does."""
    from models.generated_key import remember_generated_key
    key = ec.generate_private_key(ec.SECP256R1())
    remember_generated_key(key.public_key())
    return _row(pki, key, **columns)


def _same_key(app, refid, model, **columns):
    """Another row holding the certificate and key of *refid*; its id."""
    import uuid
    with app.app_context():
        row = Certificate.query.filter_by(refid=refid).one()
        copy = model(**{'refid': str(uuid.uuid4()), 'descr': 'same key', 'crt': row.crt, 'prv': row.prv, **columns})
        db.session.add(copy)
        db.session.commit()
        return copy.id


@pytest.mark.parametrize('left', ['copy', 'ca', 'ca offline', 'ca sealed', 'request', 'deployed copy'])
def test_a_key_that_left_by_another_row_is_a_warning(app, api, tsa, left):
    from models.deploy import DeployBinding, DeployTarget
    with app.app_context():
        refid = _made_here(tsa)
    wanted, targets = {'key_exported'}, []
    if left == 'copy':
        other = _same_key(app, refid, Certificate)
        assert api.call('POST', f'/api/v2/certificates/{other}/export', {'format': 'key'}).status_code == 200
    elif left == 'ca':
        other = _same_key(app, refid, CA)
        assert api.call('POST', f'/api/v2/cas/{other}/export', {'format': 'key'}).status_code == 200
    elif left == 'ca offline':
        other = _same_key(app, refid, CA)
        r = api.call('POST', f'/api/v2/cas/{other}/offline', {'password': 'Offline-Pass-2027!', 'mode': 'file_exported'})
        assert r.status_code == 200, r.data
    elif left == 'ca sealed':
        # Encrypted under a password it did not leave UCM
        wanted, other = set(), _same_key(app, refid, CA)
        assert api.call('POST', f'/api/v2/cas/{other}/offline', {'password': 'Offline-Pass-2027!'}).status_code == 200
    elif left == 'request':
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from utils.key_codec import load_pem_bytes
        other = _same_key(app, refid, Certificate)
        with app.app_context():
            row = db.session.get(Certificate, other)
            key = serialization.load_pem_private_key(load_pem_bytes(row.prv), None)
            row.crt, row.csr = None, base64.b64encode(
                x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256())
                .public_bytes(serialization.Encoding.PEM)).decode()
            db.session.commit()
        assert api.call('POST', f'/api/v2/csrs/{other}/export', {'format': 'key'}).status_code == 200
    else:
        wanted, other = {'key_deployed'}, _same_key(app, refid, Certificate)
        with app.app_context():
            target = DeployTarget(name='cs-copy', host='h.example.test', username='u', private_key='x')
            db.session.add(target)
            db.session.flush()
            targets.append(target.id)
            db.session.add(DeployBinding(target_id=target.id, cert_path='/a.crt', key_path='/a.key', certificate_id=other))
            db.session.commit()
    try:
        assert {w['code'] for w in api.profile(refid)['warnings']} == wanted
        # Another certificate of the same CA, whose own key never left
        assert api.profile(tsa['p256'], 'Other')['warnings'] == []
    finally:
        with app.app_context():
            DeployBinding.query.filter(DeployBinding.target_id.in_(targets)).delete(synchronize_session=False)
            DeployTarget.query.filter(DeployTarget.id.in_(targets)).delete(synchronize_session=False)
            db.session.commit()


def _signed_csr(app, api, tsa, key=None):
    """The refid of a code signing certificate issued on a request UCM made, or on one from outside whose
    *key* is then attached to it."""
    if key is None:
        r = api.call('POST', '/api/v2/csrs', {'cn': 'Code request', 'key_type': 'RSA 3072'})
    else:
        r = api.call('POST', '/api/v2/csrs/upload', {'pem': x509.CertificateSigningRequestBuilder().subject_name(
            x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Code from outside')])).sign(
                key, hashes.SHA256()).public_bytes(Encoding.PEM).decode()})
    assert r.status_code in (200, 201), r.data
    csr_id = r.get_json()['data']['id']
    if key is not None:
        r = api.call('POST', f'/api/v2/csrs/{csr_id}/key', {'key': key.private_bytes(
            Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()})
        assert r.status_code == 200, r.data
    with app.app_context():
        issuing = CA.query.filter_by(refid=tsa['cas']['issuing']).one().id
    r = api.call('POST', f'/api/v2/csrs/{csr_id}/sign', {
        'ca_id': issuing, 'cert_type': 'code_signing', 'validity_days': 30})
    assert r.status_code == 200, r.data
    with app.app_context():
        return db.session.get(Certificate, csr_id).refid


def _codes(api, refid, name='Profile'):
    return {w['code'] for w in api.profile(refid, name)['warnings']}


def test_a_key_ucm_generated_is_not_an_imported_one(app, api, tsa):
    """Whatever row says so: its request, the CA signed on it, a Microsoft CA, a re-keyed import."""
    refid = _signed_csr(app, api, tsa)
    assert _codes(api, refid) == set()
    _same_key(app, refid, CA, imported_from='csr_signed')
    assert _codes(api, refid, 'CA') == set()
    with app.app_context():
        microsoft = _made_here(tsa, imported_from='msca:Corp')
        rekeyed = _made_here(tsa, imported_from='manual', renewed_at=utc_now())
        # The certificate alone, imported beside the one whose key was made here
        alone = _made_here(tsa)
    _same_key(app, alone, Certificate, imported_from='manual', prv=None)
    for number, made in enumerate((microsoft, rekeyed, alone)):
        assert _codes(api, made, f'made {number}') == set(), number


def test_a_key_that_came_from_outside_is_told(app, api, tsa):
    from models.generated_key import remember_generated_key
    attached = _signed_csr(app, api, tsa, key=ec.generate_private_key(ec.SECP256R1()))
    assert _codes(api, attached) == {'key_imported'}
    known = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        on_a_ca = _row(tsa)  # its key attached to the request a CA was signed on
        brought_back = _made_here(tsa, imported_from='manual')
        remember_generated_key(known.public_key(), origin='presumed')  # held before 3.7: nobody knows
        unknown = _row(tsa, known)
    _same_key(app, on_a_ca, CA, imported_from='csr_signed')
    for number, refid in enumerate((on_a_ca, brought_back, unknown)):
        assert _codes(api, refid, f'outside {number}') == {'key_imported'}, number


def test_warnings_say_when_the_key_already_left(app, api, create_cert, pki):  # noqa: F811
    with app.app_context():
        issuing = CA.query.filter_by(refid=pki['cas']['issuing']).one().id
    cert = create_cert(cn='Code exported', ca_id=issuing, cert_type='code_signing', key_type='RSA', key_size=2048)
    r = api.call('POST', f"/api/v2/certificates/{cert['id']}/export", {'format': 'key'})
    assert r.status_code == 200
    made = api.profile(cert['refid'])
    assert {w['code'] for w in made['warnings']} == {'key_exported', 'rsa_2048'}


def test_a_deployed_key_is_a_warning(app, api, tsa, monkeypatch):
    from models.deploy import DeployBinding, DeployTarget
    with app.app_context():
        refid = _made_here(tsa)
        target = DeployTarget(name='cs-target', host='h.example.test', username='u', private_key='x')
        db.session.add(target)
        db.session.flush()
        db.session.add(DeployBinding(target_id=target.id, cert_path='/a.crt', key_path='/a.key',
                                     certificate_id=Certificate.query.filter_by(refid=refid).one().id))
        db.session.commit()
        target_id = target.id
    try:
        assert [w['code'] for w in api.profile(refid)['warnings']] == ['key_deployed']
    finally:
        with app.app_context():
            DeployBinding.query.filter_by(target_id=target_id).delete()
            DeployTarget.query.filter_by(id=target_id).delete()
            db.session.commit()


def test_the_certificate_of_ucm_s_https_makes_no_profile(app, api, refid):
    """Its key is written to a file at each renewal."""
    with app.app_context():
        _configure(https_bound_certificate_refid=refid)
    try:
        assert api.profile(refid, expect=409)['details']['reason'] == 'https_certificate'
        with app.app_context():
            copy = db.session.get(Certificate, _same_key(app, refid, Certificate)).refid
            _configure(https_bound_certificate_refid=copy)
        assert api.profile(refid, expect=409)['details']['reason'] == 'https_certificate'
    finally:
        with app.app_context():
            _configure(https_bound_certificate_refid=None)


def test_a_post_quantum_tsa_is_refused(app, tsa):
    """An ML-DSA timestamp is not proven on the Windows versions in service."""
    from services.code_signing import TimestampFailed
    from services.code_signing import timestamp as timestamping
    from types import SimpleNamespace
    from cryptography import x509
    pq = SimpleNamespace(public_key_algorithm_oid=x509.ObjectIdentifier('2.16.840.1.101.3.4.3.18'))
    with app.app_context():
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(timestamping, 'load_configured_signer', lambda: (pq, None, []))
            with pytest.raises(TimestampFailed) as caught:
                timestamping.timestamp_authority()
    assert caught.value.reason == 'algorithm'

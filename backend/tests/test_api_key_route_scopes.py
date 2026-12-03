"""An API key reaches only what its scopes name; sessions are unchanged.

Every route behind ``require_auth`` names permissions, is session only, asks an API key for a
scope of its own (``key_scopes``), or is named in KEY_OPEN or NOT_HERE. A sweep calls every GET
route without parameters with a key of one unrelated scope and checks what answers.
"""
import json

import pytest

from auth.unified import AuthManager, has_permission
from models import User

SESSION, REFERENCE, VERIFY = 'session', 'reference', 'verify'
TOOLS = ('read:certificates', 'write:certificates', 'read:csrs', 'write:csrs')
DASHBOARD = ('read:certificates', 'read:cas')
MINIMAL = 'read:truststore'

ROWS = {
    'GET /api/v2/account/profile': SESSION,
    'GET /api/v2/account/preferences': SESSION,
    'PUT /api/v2/account/preferences': SESSION,
    'GET /api/v2/account/sessions': SESSION,
    'GET /api/v2/account/activity': ('read:audit',),
    'POST /api/v2/auth/logout': SESSION,
    'GET /api/v2/export/password-policy': REFERENCE,
    'GET /api/v2/stats/overview': DASHBOARD,
    'GET /api/v2/dashboard/stats': DASHBOARD,
    'GET /api/v2/dashboard/activity': ('read:audit',),
    'GET /api/v2/dashboard/certificate-trend': DASHBOARD,
    'GET /api/v2/dashboard/system-status': DASHBOARD,
    'GET /api/v2/mtls/certificates': SESSION,
    'GET /api/v2/mtls/available-certificates': SESSION,
    'GET /api/v2/policies/effective': ('read:policies', 'write:certificates', 'write:csrs'),
    'GET /api/v2/import/formats': REFERENCE,
    'GET /api/v2/system/compliance-profiles': REFERENCE,
    'POST /api/v2/tools/convert': TOOLS,
    'POST /api/v2/tools/decode-csr': TOOLS,
    'POST /api/v2/tools/decode-cert': TOOLS,
    'POST /api/v2/tools/match-keys': TOOLS,
    'POST /api/v2/tools/check-ssl': TOOLS,
    'GET /api/v2/webauthn/credentials': SESSION,
    'GET /api/v2/websocket/status': SESSION,
    'GET /api/v2/system/updates/whatsnew': SESSION,
    'GET /api/v2/auth/verify': VERIFY,
}

# Behind a bare require_auth, open to any key: constants, or routes that check scopes inline
KEY_OPEN = {
    'GET /api/v2/export/password-policy': 'reference: the export password rule',
    'GET /api/v2/import/formats': 'reference: the import formats',
    'GET /api/v2/system/compliance-profiles': 'reference: the compliance profiles',
    'GET /api/v2/account/apikeys': 'inline: read:apikeys to list other keys',
    'POST /api/v2/account/apikeys': 'inline: refused to every key',
    'GET /api/v2/account/apikeys/<int:key_id>': 'inline: itself, or read:apikeys',
    'PATCH /api/v2/account/apikeys/<int:key_id>': 'inline: itself, or write:apikeys',
    'DELETE /api/v2/account/apikeys/<int:key_id>': 'inline: itself, or write:apikeys',
    'POST /api/v2/account/apikeys/<int:key_id>/regenerate': 'inline: itself only',
    'GET /api/v2/search': 'inline: each category by the scope of its own list',
}
# Open to any key and left as they are by this fix: no account data
NOT_HERE = {}


def _gate(view):
    """The require_auth wrapper of a view (its attributes), or None."""
    while view is not None:
        if hasattr(view, 'session_only'):
            return view
        view = getattr(view, '__wrapped__', None)
    return None


def _labels(app):
    """label -> gate for every route of the application."""
    found = {}
    for rule in app.url_map.iter_rules():
        gate = _gate(app.view_functions.get(rule.endpoint))
        for method in sorted(rule.methods - {'HEAD', 'OPTIONS'}):
            found[f'{method} {rule.rule}'] = gate
    return found


def _open_to_any_key(gate):
    return not (gate.permissions or gate.session_only or gate.key_scopes)


class _KeyClient:
    def __init__(self, app, key):
        self._client, self._key = app.test_client(), key

    def open(self, path, method='GET', json_body=None):
        kwargs = {'headers': {'X-API-Key': self._key}, 'method': method}
        if json_body is not None:
            kwargs.update(data=json.dumps(json_body), content_type='application/json')
        return self._client.open(path, **kwargs)

    def get(self, path):
        return self.open(path)


@pytest.fixture(scope='module')
def owner(app):
    with app.app_context():
        admin = User.query.filter_by(username='admin').first()
        return {'id': admin.id, 'email': admin.email}


@pytest.fixture(scope='module')
def keys(app, owner):
    """API keys of the administrator, by scope list."""
    made = {}

    def key(*scopes):
        if scopes not in made:
            with app.app_context():
                made[scopes] = AuthManager().create_api_key(owner['id'], f'route-scopes-{len(made)}', list(scopes))
        client = _KeyClient(app, made[scopes]['key'])
        client.key_id = made[scopes]['id']
        return client
    return key


def _call(client, label):
    method, path = label.split(' ', 1)
    body = {} if method in ('POST', 'PUT', 'PATCH') else None
    if isinstance(client, _KeyClient):
        return client.open(path, method=method, json_body=body)
    kwargs = {'method': method}
    if body is not None:
        kwargs.update(data='{}', content_type='application/json')
    return client.open(path, **kwargs)


def _passed_the_gate(r, method):
    """A GET answers 200; a POST with an empty body reaches the view's own 400."""
    return r.status_code == 200 if method == 'GET' else r.status_code not in (401, 403)


@pytest.mark.parametrize('label', sorted(label for label, how in ROWS.items() if how != VERIFY))
def test_a_key_of_an_unrelated_scope(keys, label):
    r = _call(keys(MINIMAL), label)
    if ROWS[label] == REFERENCE:
        assert r.status_code == 200, (label, r.status_code, r.data[:200])
    else:
        assert r.status_code == 403, (label, r.status_code, r.data[:200])


@pytest.mark.parametrize('label', sorted(label for label, how in ROWS.items() if how == SESSION))
def test_a_session_only_route_refuses_even_a_full_key(keys, label):
    r = _call(keys('*'), label)
    assert r.status_code == 403 and b'interactive session' in r.data, (label, r.status_code)


@pytest.mark.parametrize('label, scope', sorted(
    (label, scope) for label, how in ROWS.items() if isinstance(how, tuple) for scope in how))
def test_a_key_holding_the_named_scope(keys, label, scope):
    r = _call(keys(scope), label)
    assert _passed_the_gate(r, label.split(' ', 1)[0]), (label, scope, r.status_code, r.data[:200])


@pytest.mark.parametrize('label', sorted(label for label in ROWS if label != 'POST /api/v2/auth/logout'))
def test_a_session_is_unchanged(auth_client, label):
    r = _call(auth_client, label)
    assert _passed_the_gate(r, label.split(' ', 1)[0]), (label, r.status_code, r.data[:200])


def test_a_session_still_signs_out(app, create_user):
    create_user(username='route_scopes_logout', role='viewer')
    client = app.test_client()
    r = client.post('/api/v2/auth/login', data=json.dumps(
        {'username': 'route_scopes_logout', 'password': 'TestPass123!'}), content_type='application/json')
    assert r.status_code == 200, r.data
    assert client.post('/api/v2/auth/logout').status_code == 200
    assert client.get('/api/v2/account/profile').status_code == 401


def test_the_refusal_names_the_scope(keys):
    r = keys(MINIMAL).get('/api/v2/policies/effective')
    assert r.status_code == 403
    message = r.get_json()['message']
    assert all(scope in message for scope in ROWS['GET /api/v2/policies/effective']), message


def test_verify_tells_a_key_what_it_is_and_nothing_of_the_account(keys, owner):
    key_client = keys(MINIMAL)
    r = key_client.get('/api/v2/auth/verify')
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['authenticated'] is True and data['auth_method'] == 'api_key'
    assert data['user_id'] == owner['id'] and data['user']['username'] == 'admin'
    assert data['permissions'] == [MINIMAL]
    assert set(data['api_key']) == {'id', 'name', 'expires_at'} and data['api_key']['id'] == key_client.key_id
    for field in ('csrf_token', 'mfa', 'preferences', 'session', 'session_timeout', 'must_enroll_2fa'):
        assert field not in data, field
    assert 'email' not in data['user'] and 'full_name' not in data['user']
    assert owner['email'] not in r.get_data(as_text=True)


def test_verify_by_session_is_unchanged(auth_client, owner):
    data = auth_client.get('/api/v2/auth/verify').get_json()['data']
    assert data['user']['email'] == owner['email']
    assert {'csrf_token', 'preferences', 'session_timeout'} <= set(data)


def test_every_route_that_opens_to_any_key_is_named(app):
    labels = _labels(app)
    opened = {label for label, gate in labels.items() if gate is not None and _open_to_any_key(gate)}
    named = set(KEY_OPEN) | set(NOT_HERE)
    assert not opened - named, f'routes open to any key: {sorted(opened - named)}'
    assert not named - opened, f'named routes that are not open to any key: {sorted(named - opened)}'


def test_every_row_has_its_attributes(app):
    labels = _labels(app)
    for label, how in ROWS.items():
        gate = labels[label]
        if label == 'GET /api/v2/auth/verify':
            assert gate is None, label  # authenticated by hand
        elif how == SESSION:
            assert gate.session_only, label
        elif how == REFERENCE:
            assert _open_to_any_key(gate) and label in KEY_OPEN, label
        else:
            assert tuple(gate.key_scopes) == how and not gate.permissions, label


def _holds(scopes, needed):
    return all(has_permission(p, list(scopes)) for p in needed)


def test_a_key_of_one_scope_sweeps_every_get_route(app, keys, owner):
    """Each GET without parameters, called with the key: refused, or opened by its own declaration."""
    key = keys(MINIMAL)
    leaks, reached = [], set()
    for rule in app.url_map.iter_rules():
        if 'GET' not in rule.methods or '<' in rule.rule:
            continue
        label = f'GET {rule.rule}'
        r = key.get(rule.rule)
        if r.status_code in (401, 403, 404, 405):
            continue
        reached.add(label)
        gate = _gate(app.view_functions.get(rule.endpoint))
        if gate is None:
            if label == 'GET /api/v2/auth/verify':
                continue
            anonymous = app.test_client().get(rule.rule)
            # Public: the key gets what anyone gets
            assert anonymous.status_code == r.status_code, (label, r.status_code, anonymous.status_code)
        elif label not in KEY_OPEN and label not in NOT_HERE:
            assert not gate.session_only, label
            declared = _holds([MINIMAL], gate.permissions) if gate.permissions else False
            assert declared or (gate.key_scopes and any(has_permission(s, [MINIMAL]) for s in gate.key_scopes)), \
                (label, r.status_code)
        if owner['email'] and owner['email'] in r.get_data(as_text=True):
            leaks.append(label)
    assert not leaks, f"the owner's e-mail reached a {MINIMAL} key: {leaks}"
    assert {'GET /api/v2/import/formats', 'GET /api/v2/auth/verify'} <= reached


SEARCH_SCOPES = {'certificates': 'read:certificates', 'cas': 'read:cas',
                 'templates': 'read:templates', 'users': 'read:users'}


@pytest.fixture(scope='module')
def searchable(app):
    """A certificate, a pending request, a CA and a template whose names hold one search term."""
    from models import db, CA, Certificate, CertificateTemplate
    term = 'srchscope'
    with app.app_context():
        ca = CA(refid='srchscope-ca', descr=f'{term} CA', subject=f'CN={term} CA', issuer=f'CN={term} CA', crt='-')
        db.session.add(ca)
        db.session.flush()
        db.session.add(Certificate(refid='srchscope-cert', descr=f'{term} cert', subject=f'CN={term}.test',
                                   issuer=f'CN={term} CA', caref=ca.refid, crt='-'))
        db.session.add(Certificate(refid='srchscope-csr', descr=f'{term} csr', subject=f'CN={term}-csr.test',
                                   caref=ca.refid, csr='-'))
        db.session.add(CertificateTemplate(name=f'{term} template', description=term,
                                           template_type='custom', extensions_template='{}'))
        db.session.commit()
    yield term
    with app.app_context():
        Certificate.query.filter(Certificate.refid.in_(['srchscope-cert', 'srchscope-csr'])).delete(
            synchronize_session=False)
        CertificateTemplate.query.filter_by(name=f'{term} template').delete()
        CA.query.filter_by(refid='srchscope-ca').delete()
        db.session.commit()


def test_search_gives_a_key_a_pending_request_only_with_read_csrs(keys, searchable):
    def names(*scopes):
        rows = keys(*scopes).get(f'/api/v2/search?q={searchable}').get_json()['data']['certificates']
        return sorted(r['name'] for r in rows)
    assert names('read:certificates') == [f'{searchable}.test']
    assert names('read:certificates', 'read:csrs') == [f'{searchable}-csr.test', f'{searchable}.test']


@pytest.mark.parametrize('category', sorted(SEARCH_SCOPES))
def test_search_gives_a_key_only_the_categories_of_its_scopes(keys, searchable, category):
    """A key without the scope of a category's list finds nothing there; holding it, finds it."""
    if category != 'users':
        without = keys(MINIMAL).get(f'/api/v2/search?q={searchable}')
        assert without.status_code == 200 and without.get_json()['data'][category] == [], category
        holding = keys(SEARCH_SCOPES[category]).get(f'/api/v2/search?q={searchable}')
        assert holding.status_code == 200 and holding.get_json()['data'][category], category
        others = {c for c, rows in holding.get_json()['data'].items() if rows and c != category}
        assert not others, (category, others)
    else:
        assert keys(MINIMAL).get('/api/v2/search?q=admin').get_json()['data']['users'] == []
        assert keys('read:users').get('/api/v2/search?q=admin').get_json()['data']['users']


def test_search_by_session_is_unchanged(auth_client, searchable):
    data = auth_client.get(f'/api/v2/search?q={searchable}').get_json()['data']
    assert data['certificates'] and data['cas'] and data['templates']

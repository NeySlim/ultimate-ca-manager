"""An API key reaches only what its scopes name; sessions are unchanged.

Every route behind ``require_auth`` names permissions, is session only, asks an API key for a
scope of its own (``key_scopes``, held on every CA or on some CAs only, #464), or is named in
KEY_OPEN. Routes without ``require_auth`` are a closed list (UNGATED). A sweep calls every GET
route without parameters with a ``read:instance`` key and checks what answers against both lists.
"""
import pytest

from auth.unified import AuthManager, has_permission
from models import User
from tests.ca_scope_scene import KeyClient
from tests.ca_scope_support import world  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('outside_unreachable')

SESSION, REFERENCE, VERIFY = 'session', 'reference', 'verify'
TOOLS = ('read:certificates', 'write:certificates', 'read:csrs', 'write:csrs')

# Study lines 7 to 36, except 13, 23, 25, 26 (unchanged) and 27, 29 (other lots)
ROWS = {
    'GET /api/v2/account/profile': SESSION,
    'GET /api/v2/account/preferences': SESSION,
    'PUT /api/v2/account/preferences': SESSION,
    'GET /api/v2/account/sessions': SESSION,
    'GET /api/v2/account/activity': ('read:audit',),
    'POST /api/v2/auth/logout': SESSION,
    'GET /api/v2/export/password-policy': REFERENCE,
    'GET /api/v2/stats/overview': ('read:dashboard',),
    'GET /api/v2/dashboard/stats': ('read:dashboard',),
    'GET /api/v2/dashboard/activity': ('read:audit',),
    'GET /api/v2/dashboard/certificate-trend': ('read:dashboard',),
    'GET /api/v2/dashboard/system-status': ('read:dashboard',),
    'GET /api/v2/mtls/certificates': SESSION,
    'GET /api/v2/mtls/available-certificates': SESSION,
    'GET /api/v2/policies/effective': ('read:policies', 'write:certificates', 'write:csrs'),
    'GET /api/v2/import/formats': REFERENCE,
    'GET /api/v2/system/compliance-profiles': REFERENCE,
    'POST /api/v2/tools/convert': TOOLS,
    'POST /api/v2/tools/decode-csr': TOOLS,
    'POST /api/v2/tools/decode-cert': TOOLS,
    'POST /api/v2/tools/match-keys': TOOLS,
    'GET /api/v2/webauthn/credentials': SESSION,
    'GET /api/v2/websocket/status': SESSION,
    'GET /api/v2/auth/verify': VERIFY,
}

# Behind a bare require_auth, open to any key: constants, or routes that filter by scope themselves
KEY_OPEN = {
    # A key acts on itself; another key needs read:apikeys or write:apikeys, checked in the view (lot A)
    'GET /api/v2/account/apikeys': 'needs read:apikeys, checked in the view',
    'POST /api/v2/account/apikeys': 'needs write:apikeys, checked in the view',
    'GET /api/v2/account/apikeys/<int:key_id>': 'the key itself; another with read:apikeys',
    'PATCH /api/v2/account/apikeys/<int:key_id>': 'the key itself; another with write:apikeys',
    'DELETE /api/v2/account/apikeys/<int:key_id>': 'the key itself; another with write:apikeys',
    'POST /api/v2/account/apikeys/<int:key_id>/regenerate': 'the key itself; another with write:apikeys',
    # The job's own read permission, then its type's permission, checked in the view (lot D)
    'POST /api/v2/system/jobs/<job_id>/cancel': 'read and type permission of the job, in the view',
    'GET /api/v2/export/password-policy': 'reference: the export password rule',
    'GET /api/v2/import/formats': 'reference: the import formats',
    'GET /api/v2/system/compliance-profiles': 'reference: the compliance profiles',
    'GET /api/v2/cas': 'filters by read:cas, CA by CA (#464)',
    'GET /api/v2/search': 'filters each category by its scope (#464)',
    'GET /api/v2/system/jobs': 'filters by the job types the caller may read',
    'GET /api/v2/system/jobs/<job_id>': 'filters by the job types the caller may read',
}
# Owned by the other lots of the series: open today, may close when those lots land

# Every route without require_auth: public, or authenticating by its protocol or by hand
UNGATED = {
    # By hand: the session or the key is read in the view, or a require_auth helper is called
    'GET /api/v2/auth/verify', 'POST /api/v2/auth/lock', 'POST /api/v2/auth/logout',
    # Sign-in, unlock and password recovery flows
    'GET /api/v2/auth/email-configured', 'GET /api/v2/auth/methods', 'GET /api/v2/sso/available',
    # The instance's default theme, which the sign-in page takes (#485)
    'GET /api/v2/instance-theme',
    'GET /api/v2/sso/callback/<provider_type>', 'GET /api/v2/sso/login/<provider_type>',
    'GET /api/v2/sso/saml/metadata', 'POST /api/v2/auth/forgot-password', 'POST /api/v2/auth/login',
    'POST /api/v2/auth/login/2fa', 'POST /api/v2/auth/login/2fa/webauthn/options',
    'POST /api/v2/auth/login/2fa/webauthn/verify', 'POST /api/v2/auth/login/mtls',
    'POST /api/v2/auth/login/password', 'POST /api/v2/auth/login/webauthn/start',
    'POST /api/v2/auth/login/webauthn/verify', 'POST /api/v2/auth/methods',
    'POST /api/v2/auth/reset-password', 'POST /api/v2/auth/unlock/2fa',
    'POST /api/v2/auth/unlock/2fa/webauthn/options', 'POST /api/v2/auth/unlock/2fa/webauthn/verify',
    'POST /api/v2/auth/unlock/certificate', 'POST /api/v2/auth/unlock/password',
    'POST /api/v2/auth/unlock/webauthn/options', 'POST /api/v2/auth/unlock/webauthn/verify',
    'POST /api/v2/sso/callback/<provider_type>', 'POST /api/v2/sso/ldap/login',
    # ACME and the ACME proxy (RFC 8555, JWS)
    'GET /.well-known/acme-challenge/<token>', 'GET /acme/device/directory',
    'GET /acme/directory', 'GET /acme/health',
    'GET /acme/new-nonce', 'GET /acme/proxy/<slug>/directory', 'GET /acme/proxy/<slug>/new-nonce',
    'GET /acme/proxy/<slug>/renewal-info/<path:certid>', 'GET /acme/proxy/directory',
    'GET /acme/proxy/new-nonce', 'GET /acme/proxy/renewal-info/<path:certid>',
    'GET /acme/renewalInfo/<certid>', 'GET /acme/terms', 'POST /acme/acct/<account_id>',
    'POST /acme/acct/<account_id>/orders', 'POST /acme/authz/<authorization_id>',
    'POST /acme/cert/<order_id>', 'POST /acme/cert/<order_id>/alt/<variant>',
    'POST /acme/challenge/<challenge_id>', 'POST /acme/device/new-account',
    'POST /acme/key-change', 'POST /acme/new-account',
    'POST /acme/new-authz', 'POST /acme/new-order', 'POST /acme/order/<order_id>',
    'POST /acme/order/<order_id>/finalize', 'POST /acme/proxy/<slug>/acct/<account_id>',
    'POST /acme/proxy/<slug>/acct/<account_id>/orders', 'POST /acme/proxy/<slug>/authz/<authz_id>',
    'POST /acme/proxy/<slug>/cert/<cert_id>', 'POST /acme/proxy/<slug>/challenge/<chall_id>',
    'POST /acme/proxy/<slug>/key-change', 'POST /acme/proxy/<slug>/new-account',
    'POST /acme/proxy/<slug>/new-order', 'POST /acme/proxy/<slug>/order/<order_id>',
    'POST /acme/proxy/<slug>/order/<order_id>/finalize', 'POST /acme/proxy/<slug>/revoke-cert',
    'POST /acme/proxy/acct/<account_id>', 'POST /acme/proxy/acct/<account_id>/orders',
    'POST /acme/proxy/authz/<authz_id>', 'POST /acme/proxy/cert/<cert_id>',
    'POST /acme/proxy/challenge/<chall_id>', 'POST /acme/proxy/key-change', 'POST /acme/proxy/new-account',
    'POST /acme/proxy/new-order', 'POST /acme/proxy/order/<order_id>',
    'POST /acme/proxy/order/<order_id>/finalize', 'POST /acme/proxy/revoke-cert', 'POST /acme/revoke-cert',
    # EST, SCEP, OCSP, TSA, CRL and CA distribution, Windows enrollment, SSH hosts
    'GET /.well-known/est/<label>/cacerts', 'GET /.well-known/est/<label>/csrattrs',
    'GET /.well-known/est/cacerts', 'GET /.well-known/est/csrattrs',
    'GET /ADCertificateService_CES_Certificate/service.svc',
    'GET /ADCertificateService_CES_Kerberos/service.svc',
    'GET /ADCertificateService_CES_UsernamePassword/service.svc',
    'GET /ADPolicyProvider_CEP_Certificate/service.svc', 'GET /ADPolicyProvider_CEP_Kerberos/service.svc',
    'GET /ADPolicyProvider_CEP_UsernamePassword/service.svc', 'GET /ca/<ca_ref>.cer', 'GET /ca/<ca_ref>.p7c',
    'GET /ca/<ca_ref>.pem', 'GET /ca/<ca_ref>/cross/<int:xid>.cer', 'GET /cdp/<ca_ref>-delta.crl',
    'GET /cdp/<ca_ref>.crl', 'GET /cgi-bin/pkiclient.exe', 'GET /ocsp', 'GET /ocsp/<path:encoded_request>',
    'GET /scep/<profile_slug>/pkiclient.exe', 'GET /scep/pkiclient.exe', 'GET /ssh/krl/<refid>',
    'GET /ssh/setup/<refid>', 'GET /ssh/setup/<refid>/agent', 'GET /ssh/setup/<refid>/public-key',
    'POST /.well-known/est/<label>/fullcmc', 'POST /.well-known/est/<label>/serverkeygen',
    'POST /.well-known/est/<label>/simpleenroll', 'POST /.well-known/est/<label>/simplereenroll',
    'POST /.well-known/est/fullcmc', 'POST /.well-known/est/serverkeygen',
    'POST /.well-known/est/simpleenroll', 'POST /.well-known/est/simplereenroll',
    'POST /ADCertificateService_CES_Certificate/service.svc',
    'POST /ADCertificateService_CES_Kerberos/service.svc',
    'POST /ADCertificateService_CES_UsernamePassword/service.svc',
    'POST /ADPolicyProvider_CEP_Certificate/service.svc', 'POST /ADPolicyProvider_CEP_Kerberos/service.svc',
    'POST /ADPolicyProvider_CEP_UsernamePassword/service.svc', 'POST /cgi-bin/pkiclient.exe', 'POST /ocsp',
    'POST /scep/<profile_slug>/pkiclient.exe', 'POST /scep/pkiclient.exe', 'POST /ssh/enroll/<refid>',
    'POST /ssh/renew/<host_refid>', 'POST /ssh/renew/<host_refid>/challenge', 'POST /tsa',
    # Health, metrics (own bearer token), version and public constants
    'GET /api/health', 'GET /api/health/live', 'GET /api/health/ready', 'GET /api/v2/health',
    'GET /api/v2/health/live', 'GET /api/v2/health/ready', 'GET /api/v2/metrics',
    'GET /api/v2/system/updates/version', 'GET /api/v2/users/password-policy', 'GET /api/v2/websocket/events',
    'GET /health', 'GET /health/live', 'GET /health/ready', 'GET /metrics',
    'POST /api/v2/users/password-strength',
    # Interface, static files and API documentation
    'GET /', 'GET /<path:path>', 'GET /api/docs', 'GET /api/docs/apispec.json', 'GET /apidocs/index.html',
    'GET /flasgger_static/<path:filename>', 'GET /oauth2-redirect.html', 'GET /static/<path:filename>',
}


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
        client = KeyClient(app, made[scopes]['key'])
        client.key_id = made[scopes]['id']
        return client
    return key


def _call(client, label):
    method, path = label.split(' ', 1)
    return client.open(path, method=method, json={} if method in ('POST', 'PUT', 'PATCH') else None)


def _passed_the_gate(r, method):
    """A GET answers 200; a POST with an empty body reaches the view's own 400."""
    return r.status_code == 200 if method == 'GET' else r.status_code not in (401, 403)


# ------------------------------------------------------------------ study lines 7 to 36

@pytest.mark.parametrize('label', sorted(label for label, how in ROWS.items() if how != VERIFY))
def test_a_read_instance_key(keys, label):
    r = _call(keys('read:instance'), label)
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


def test_a_session_still_signs_out(world):  # noqa: F811
    client, _ = world.login(world.user())
    assert client.post('/api/v2/auth/logout').status_code == 200
    assert client.get('/api/v2/account/profile').status_code == 401


def test_the_refusal_names_the_scope(keys):
    r = keys('read:instance').get('/api/v2/policies/effective')
    assert r.status_code == 403
    message = r.get_json()['message']
    assert all(scope in message for scope in ROWS['GET /api/v2/policies/effective']), message


def test_a_scope_held_on_some_cas_only_counts_for_a_key(app, world):  # noqa: F811
    """#464: the owner holds write:certificates on one CA only, never in its global permissions."""
    ca = world.ca()
    user = world.user(custom_role=world.role(permissions=['read:templates'], scoped=['write:certificates'],
                                             ca_ids=[ca]))
    with app.app_context():
        limited = KeyClient(app, AuthManager().create_api_key(user, 'limited', ['write:certificates'])['key'])
        other = KeyClient(app, AuthManager().create_api_key(user, 'other', ['read:templates'])['key'])
    r = limited.get(f'/api/v2/policies/effective?ca_id={ca}')
    assert r.status_code == 200, r.data[:200]
    assert limited.post('/api/v2/tools/decode-cert', json={}).status_code == 400
    assert other.get(f'/api/v2/policies/effective?ca_id={ca}').status_code == 403
    assert other.post('/api/v2/tools/decode-cert', json={}).status_code == 403


# ------------------------------------------------------------------ /auth/verify

def test_verify_tells_a_key_what_it_is_and_nothing_of_the_account(keys, owner):
    key_client = keys('read:instance')
    r = key_client.get('/api/v2/auth/verify')
    assert r.status_code == 200
    data = r.get_json()['data']
    assert data['authenticated'] is True and data['auth_method'] == 'api_key'
    assert data['user_id'] == owner['id'] and data['user']['username'] == 'admin'
    assert data['permissions'] == ['read:instance'] and data['ca_scopes'] == {}
    assert set(data['api_key']) == {'id', 'name', 'expires_at'} and data['api_key']['id'] == key_client.key_id
    for field in ('csrf_token', 'mfa', 'preferences', 'session', 'session_timeout', 'must_enroll_2fa'):
        assert field not in data, field
    assert 'email' not in data['user'] and 'full_name' not in data['user']
    assert owner['email'] not in r.get_data(as_text=True)


def test_verify_by_session_is_unchanged(auth_client, owner):
    data = auth_client.get('/api/v2/auth/verify').get_json()['data']
    assert data['user']['email'] == owner['email']
    assert {'csrf_token', 'mfa', 'preferences', 'session'} <= set(data)


# ------------------------------------------------------------------ the guard

def test_every_route_that_opens_to_any_key_is_named(app):
    labels = _labels(app)
    opened = {label for label, gate in labels.items() if gate is not None and _open_to_any_key(gate)}
    assert not opened - set(KEY_OPEN), f'routes open to any key: {sorted(opened - set(KEY_OPEN))}'
    stale = sorted(set(KEY_OPEN) - opened)
    assert not stale, f'KEY_OPEN names routes that are not open to any key: {stale}'


def test_the_routes_without_require_auth_are_a_closed_list(app):
    ungated = {label for label, gate in _labels(app).items() if gate is None}
    assert not ungated - UNGATED, f'routes without require_auth: {sorted(ungated - UNGATED)}'
    assert not UNGATED - ungated, f'UNGATED names routes that are gated or gone: {sorted(UNGATED - ungated)}'


def test_every_row_has_its_attributes(app):
    labels = _labels(app)
    for label, how in ROWS.items():
        gate = labels[label]
        if label in ('POST /api/v2/auth/logout', 'GET /api/v2/auth/verify'):
            assert gate is None and label in UNGATED, label  # authenticated by hand
        elif how == SESSION:
            assert gate.session_only, label
        elif how == REFERENCE:
            assert _open_to_any_key(gate) and label in KEY_OPEN, label
        else:
            assert tuple(gate.key_scopes) == how and not gate.permissions, label


def _holds(scopes, needed, any_of):
    held = [has_permission(p, list(scopes)) for p in needed]
    return any(held) if any_of else all(held)


def test_a_read_instance_key_sweeps_every_get_route(app, keys, owner):
    """Each GET without parameters, called with the key: refused, or opened by its own declaration."""
    key = keys('read:instance')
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
            assert label in UNGATED, label
            if label == 'GET /api/v2/auth/verify':
                continue
            anonymous = app.test_client().get(rule.rule)
            # Public: the key gets what anyone gets
            assert anonymous.status_code == r.status_code, (label, r.status_code, anonymous.status_code)
        elif label not in KEY_OPEN:
            assert not gate.session_only, label
            declared = _holds(['read:instance'], gate.permissions, gate.any_of) if gate.permissions else False
            assert declared or (gate.key_scopes and _holds(['read:instance'], gate.key_scopes, True)), \
                (label, r.status_code)
        if owner['email'] and owner['email'] in r.get_data(as_text=True):
            leaks.append(label)
    assert not leaks, f"the owner's e-mail reached a read:instance key: {leaks}"
    assert {'GET /api/v2/system/instance', 'GET /api/v2/import/formats', 'GET /api/v2/auth/verify'} <= reached

"""One contract for every connection test route.

`200` means the test passed (`data.success` true). A test that ran and failed answers `400`,
a problem of type urn:ucm:problem:connection-test-failed with `data.success` false and
`details.reason`. A body refused before any attempt stays a plain `400` (about:blank).
"""
import json
import re
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
import requests

PROBLEM = 'urn:ucm:problem:connection-test-failed'
REASONS = {'unreachable', 'timeout', 'tls', 'auth', 'host_key_mismatch', 'not_configured',
           'secret_unreadable', 'record_create_failed', 'record_delete_failed', 'loopback_blocked',
           'forbidden_target', 'failed'}


def _uid():
    return uuid.uuid4().hex[:8]


class Ctx:
    def __init__(self, app, client, monkeypatch):
        self.app, self.client, self.mp = app, client, monkeypatch
        self.cleanups = []

    def post(self, url, body=None):
        if body is None:
            return self.client.post(url)
        return self.client.post(url, data=json.dumps(body), content_type='application/json')

    def created(self, url, body):
        r = self.post(url, body)
        assert r.status_code == 201, r.data
        return r.get_json()['data']['id']

    def row(self, make):
        """A row added in an app context, deleted at teardown."""
        from models import db
        with self.app.app_context():
            obj = make()
            db.session.add(obj)
            db.session.commit()
            model, pk = type(obj), obj.id

        def drop():
            with self.app.app_context():
                gone = db.session.get(model, pk)
                if gone is not None:
                    db.session.delete(gone)
                    db.session.commit()
        self.cleanups.append(drop)
        return pk

    def sso_row(self, ptype, **values):
        """The provider of *ptype* (one per type), set to *values* and put back at teardown."""
        from models import db
        from models.sso import SSOProvider
        with self.app.app_context():
            row = SSOProvider.query.filter_by(provider_type=ptype).first()
            if row is None:
                row = SSOProvider(name=f'contract-{ptype}-{_uid()}', provider_type=ptype, enabled=False)
                db.session.add(row)
                db.session.flush()
                before = None
            else:
                before = {k: getattr(row, k) for k in values}
            for k, v in values.items():
                setattr(row, k, v)
            db.session.commit()
            pk = row.id

        def restore():
            with self.app.app_context():
                again = db.session.get(SSOProvider, pk)
                if again is None:
                    return
                if before is None:
                    db.session.delete(again)
                else:
                    for k, v in before.items():
                        setattr(again, k, v)
                db.session.commit()
        self.cleanups.append(restore)
        return pk


@pytest.fixture
def ctx(app, auth_client, monkeypatch):
    c = Ctx(app, auth_client, monkeypatch)
    yield c
    for drop in reversed(c.cleanups):
        drop()


# --- one case per route: (url, body) with the probe forced to pass (ok) or fail ---

def _hsm(ctx, ok):
    from services.hsm.hsm_service import HsmService
    pid = ctx.created('/api/v2/hsm/providers', {
        'name': f'contract-hsm-{_uid()}', 'type': 'pkcs11',
        'config': {'library_path': '/usr/lib/nonexistent.so'}})
    ctx.cleanups.append(lambda: ctx.client.delete(f'/api/v2/hsm/providers/{pid}'))
    ctx.mp.setattr(HsmService, 'test_provider', staticmethod(
        lambda provider_id, retry=False: {'success': ok, 'message': 'Connected' if ok else 'Token not found'}))
    return f'/api/v2/hsm/providers/{pid}/test', None


def _dns_provider(ctx):
    pid = ctx.created('/api/v2/dns-providers', {
        'name': f'contract-dns-{_uid()}', 'provider_type': 'easydns',
        'credentials': {'api_key': 'k', 'api_token': 't'}})
    ctx.cleanups.append(lambda: ctx.client.delete(f'/api/v2/dns-providers/{pid}'))
    return pid


class _FakeDns:
    def __init__(self, ok):
        self.ok = ok

    def test_connection(self):
        return (True, 'API reachable') if self.ok else (False, 'Invalid API token')

    def create_txt_record(self, domain, name, value, ttl=300):
        return (True, '') if self.ok else (False, 'Record refused')

    def delete_txt_record(self, domain, name, value):
        return True, ''


def _dns(ctx, ok):
    import api.v2.dns_providers as routes
    pid = _dns_provider(ctx)
    ctx.mp.setattr(routes, 'create_provider', lambda ptype, creds: _FakeDns(ok))
    return f'/api/v2/dns-providers/{pid}/test', None


def _database(ctx, ok):
    import api.v2.database as routes
    ctx.mp.setattr(routes.svc, 'test_connection',
                   lambda url: (True, 'Connected') if ok else (False, 'Connection refused'))
    return '/api/v2/database/test', {'database_url': 'postgresql://ucm@db.example:5432/ucm'}


def _deploy_target(ctx):
    tid = ctx.created('/api/v2/deploy/targets', {
        'name': f'contract-deploy-{_uid()}', 'kind': 'http',
        'url': 'https://fw.example.test/api/{{cn}}/add', 'http_method': 'POST',
        'body_template': '{"cert": {{cert_pem|json}}}'})
    ctx.cleanups.append(lambda: ctx.client.delete(f'/api/v2/deploy/targets/{tid}'))
    return tid


def _deploy(ctx, ok):
    import api.v2.deploy as routes

    def probe(target):
        if not ok:
            raise routes.DeployHTTPError('Request failed: connection refused')
        return {'status_code': 200}
    ctx.mp.setattr(routes.DeployService, 'test_target', staticmethod(probe))
    return f'/api/v2/deploy/targets/{_deploy_target(ctx)}/test', None


class _Directory:
    status_code = 200

    def json(self):
        return {'newNonce': 'https://acme.example/nonce', 'meta': {'website': 'https://acme.example'}}


def _proxy(ctx, ok):
    import api.v2.acme_client.proxy as routes

    def get(url, **kw):
        if not ok:
            raise requests.exceptions.ConnectionError('connection refused')
        return _Directory()
    ctx.mp.setattr(routes, 'safe_request_get', get)
    return '/api/v2/acme/client/proxy/test-connection', {'url': 'https://acme.example/directory'}


def _email(ctx, ok):
    from services.notification_service import NotificationService
    ctx.mp.setattr(NotificationService, 'send_test_email_with_detail', staticmethod(
        lambda to: (True, 'Email sent to 1 recipient(s)') if ok
        else (False, 'Failed to send email: connection refused')))
    return '/api/v2/settings/email/test', {'email': 'ops@example.test'}


def _reports(ctx, ok):
    import api.v2.reports as routes
    ctx.mp.setattr(routes, 'send_report', lambda key, to, fmt: ok)
    return '/api/v2/reports/send-test', {'report_type': 'expiring_certificates',
                                         'recipient': 'ops@example.test'}


def _opnsense(ctx, ok):
    import api.v2.import_opnsense as routes

    def rows(session, base_url, key, secret, resource, pin):
        if not ok:
            raise requests.exceptions.ConnectionError('connection refused')
        return []
    ctx.mp.setattr(routes, '_fetch_rows', rows)
    return '/api/v2/import/opnsense/test', {'host': '192.0.2.1', 'port': 443, 'api_key': 'k',
                                            'api_secret': 's', 'verify_ssl': False}


def _saml_certificate():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    from utils.datetime_utils import utc_now
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'idp.example')])
    now = utc_now()
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _sso(ctx, ok):
    pid = ctx.sso_row('saml', saml_certificate=_saml_certificate() if ok else 'not a certificate')
    return f'/api/v2/sso/providers/{pid}/test', None


def _ldap_row(ctx):
    return ctx.sso_row('ldap', ldap_server='ldap.invalid', ldap_port=389, ldap_use_ssl=False,
                       ldap_bind_dn='cn=svc,dc=example', ldap_base_dn='dc=example',
                       ldap_user_filter='(uid={username})')


def _mapping(ctx, ok):
    from api.v2.sso import connection_tests

    def find(provider, server, username):
        if not ok:
            raise ConnectionError('LDAP server unreachable')
        return None
    ctx.mp.setattr(connection_tests, '_ldap_find_user', find)
    return f'/api/v2/sso/providers/{_ldap_row(ctx)}/test-mapping', {'username': 'alice'}


def _webhook(ctx, ok):
    from services.webhook_service import WebhookService
    wid = ctx.created('/api/v2/webhooks', {'name': f'contract-hook-{_uid()}',
                                           'url': 'https://hook.example.com/contract',
                                           'events': ['certificate.issued']})
    ctx.cleanups.append(lambda: ctx.client.delete(f'/api/v2/webhooks/{wid}'))
    ctx.mp.setattr(WebhookService, '_perform_delivery', staticmethod(
        lambda endpoint, event, body: (True, 200, None) if ok else (False, None, 'connection refused')))
    return f'/api/v2/webhooks/{wid}/test', None


def _syslog(ctx, ok):
    import api.v2.system.audit as routes
    ctx.mp.setattr(routes.syslog_forwarder, 'test_connection', lambda: (
        {'success': True, 'message': 'Test message sent'} if ok
        else {'success': False, 'error': 'Connection refused'}))
    return '/api/v2/system/audit/syslog/test', None


def _intune_probe(ctx, ok):
    import api.v2.scep as routes
    ctx.mp.setattr(routes, '_test_intune_credentials', lambda t, c, s: (
        {'success': True, 'message': 'Connected to Intune successfully'} if ok
        else {'success': False, 'message': 'AADSTS7000215: Invalid client secret'}))


def _intune_app(ctx, ok):
    _intune_probe(ctx, ok)
    return '/api/v2/scep/intune-apps/test', {'tenant_id': 't.example', 'client_id': 'c',
                                             'client_secret': 's'}


def _intune_profile(ctx, ok):
    _intune_probe(ctx, ok)
    return '/api/v2/scep/profiles/test-intune-connection', {
        'intune_tenant_id': 't.example', 'intune_client_id': 'c', 'intune_client_secret': 's'}


def _ad_probe(ctx, ok):
    from api.v2 import ad_connector
    servers = [{'server': 'dc.example', 'success': ok, 'message': 'Bind OK' if ok else 'Bind refused'}]
    ctx.mp.setattr(ad_connector.lookup, 'test_connection', lambda config: {
        'success': ok, 'partial': False, 'message': 'Connected' if ok else 'No DC bound',
        'servers': servers})


def _ad_saved(ctx, ok):
    from models import ADConnectorConfig
    _ad_probe(ctx, ok)

    def make():
        row = ADConnectorConfig(name=f'contract-{_uid()}', server='dc.example', port=389,
                                bind_dn='cn=svc,dc=example', enabled=False)
        row.bind_password = 'pw'
        return row
    return f'/api/v2/ad-connectors/{ctx.row(make)}/test', None


def _ad_values(ctx, ok):
    _ad_probe(ctx, ok)
    return '/api/v2/ad-connectors/test', {'server': 'dc.example', 'bind_dn': 'cn=svc,dc=example',
                                          'bind_password': 'pw'}


def _msca_row(ctx):
    from models.msca import MicrosoftCA

    def make():
        row = MicrosoftCA(name=f'contract-{_uid()}', server='adcs.example', auth_method='basic',
                          username='u', enabled=True, winrm_enabled=True, winrm_transport='ntlm',
                          winrm_use_ssl=False, winrm_port=5985)
        row.password = 'p'
        return row
    return ctx.row(make)


def _msca_inline(ctx, ok):
    from api.v2 import msca
    ctx.mp.setattr(msca.MicrosoftCAService, 'test_connection_inline', staticmethod(
        lambda data: {'success': True, 'ca_name': 'X'} if ok else {'success': False, 'error': 'Bind refused'}))
    return '/api/v2/microsoft-cas/test', {'server': 'adcs.example', 'auth_method': 'basic',
                                          'username': 'u', 'password': 'p', 'ca_name': 'X'}


def _msca_saved(ctx, ok):
    from api.v2 import msca
    ctx.mp.setattr(msca.MicrosoftCAService, 'test_connection', staticmethod(
        lambda msca_id, overrides=None: {'success': True, 'ca_name': 'X'} if ok
        else {'success': False, 'error': 'Bind refused'}))
    return f'/api/v2/microsoft-cas/{_msca_row(ctx)}/test', None


def _msca_admin(ctx, ok):
    from api.v2 import msca
    from services.msca_service import MSCAAdminChannelError

    def probe(cfg):
        if not ok:
            raise MSCAAdminChannelError('WinRM connection refused')
        return {'certsvc_status': 'Running'}
    ctx.mp.setattr(msca.MicrosoftCAService, 'test_admin_channel_config', staticmethod(probe))
    return f'/api/v2/microsoft-cas/{_msca_row(ctx)}/admin-channel/test', None


def _acme_domain(ctx, ok):
    import services.acme.dns_providers as dns
    pid = _dns_provider(ctx)
    ctx.mp.setattr(dns, 'create_provider', lambda ptype, creds: _FakeDns(ok))
    ctx.mp.setattr('time.sleep', lambda s: None)
    return '/api/v2/acme/domains/test', {'domain': 'example.com', 'dns_provider_id': pid}


# rule -> (case, body refused before any attempt, or None when the route takes no body)
ROUTES = {
    '/api/v2/hsm/providers/<int:provider_id>/test': (_hsm, None),
    '/api/v2/dns-providers/<int:provider_id>/test': (_dns, None),
    '/api/v2/database/test': (_database, {}),
    '/api/v2/deploy/targets/<int:target_id>/test': (_deploy, None),
    '/api/v2/acme/client/proxy/test-connection': (_proxy, {'url': 'http://acme.example/dir'}),
    '/api/v2/settings/email/test': (_email, {}),
    '/api/v2/reports/send-test': (_reports, {'recipient': 'not-an-address'}),
    '/api/v2/import/opnsense/test': (_opnsense, {}),
    '/api/v2/sso/providers/<int:provider_id>/test': (_sso, None),
    '/api/v2/sso/providers/<int:provider_id>/test-mapping': (_mapping, {}),
    '/api/v2/webhooks/<int:endpoint_id>/test': (_webhook, None),
    '/api/v2/system/audit/syslog/test': (_syslog, None),
    '/api/v2/scep/intune-apps/test': (_intune_app, {}),
    '/api/v2/scep/profiles/test-intune-connection': (_intune_profile, {}),
    '/api/v2/ad-connectors/<int:connector_id>/test': (_ad_saved, None),
    '/api/v2/ad-connectors/test': (_ad_values, {}),
    '/api/v2/microsoft-cas/test': (_msca_inline, {}),
    '/api/v2/microsoft-cas/<int:msca_id>/test': (_msca_saved, None),
    '/api/v2/microsoft-cas/<int:msca_id>/admin-channel/test': (_msca_admin, None),
    '/api/v2/acme/domains/test': (_acme_domain, {}),
}

# Routes named like a test that are not connection tests of this contract
OUT_OF_SCOPE = {
    '/api/v2/sso/providers/<int:provider_id>/test-sign-in',
    '/api/v2/sso/sign-in-tests/<token>',
}

TEST_LIKE = re.compile(r'(^|[/-])tests?([/-]|$)')


def _problem(r):
    assert r.status_code == 400, r.data
    assert r.mimetype == 'application/problem+json'
    return r.get_json()


@pytest.mark.parametrize('rule', sorted(ROUTES))
def test_a_failed_test_is_a_typed_400(ctx, rule):
    url, body = ROUTES[rule][0](ctx, False)
    r = ctx.post(url, body)
    p = _problem(r)
    assert p['type'] == PROBLEM, p
    assert p['title'] == 'Connection test failed'
    assert p['status'] == 400 and p['code'] == 400 and p['error'] is True
    assert p['instance'] == url
    assert p['detail'] == p['message'] and p['message']
    assert p['details']['reason'] in REASONS, p
    assert p['data']['success'] is False
    assert p['data']['message'] == p['message']


@pytest.mark.parametrize('rule', sorted(ROUTES))
def test_a_passed_test_is_a_200_with_success(ctx, rule):
    url, body = ROUTES[rule][0](ctx, True)
    r = ctx.post(url, body)
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data['success'] is True, data
    assert data['message']


@pytest.mark.parametrize('rule', sorted(r for r, (_, bad) in ROUTES.items() if bad is not None))
def test_a_refused_body_stays_about_blank(ctx, rule):
    case, bad = ROUTES[rule]
    url, _ = case(ctx, False)
    p = _problem(ctx.post(url, bad))
    assert p['type'] == 'about:blank', p
    assert 'data' not in p


def test_every_test_route_is_in_the_contract_or_named_out_of_it(app):
    rules = {r.rule for r in app.url_map.iter_rules()}
    test_like = {r for r in rules if TEST_LIKE.search(r)}
    assert set(ROUTES) <= rules, set(ROUTES) - rules
    assert OUT_OF_SCOPE <= rules, OUT_OF_SCOPE - rules
    assert test_like <= set(ROUTES) | OUT_OF_SCOPE, sorted(test_like - set(ROUTES) - OUT_OF_SCOPE)


# --- the reasons a route can name, and the gaps closed with the contract ---

def _reason(r):
    return _problem(r)['details']['reason']


def test_a_changed_host_key_is_its_own_reason(ctx):
    import api.v2.deploy as routes

    def probe(target):
        raise routes.HostKeyMismatch('The host key of web.example.test changed')
    ctx.mp.setattr(routes.DeployService, 'test_target', staticmethod(probe))
    assert _reason(ctx.post(f'/api/v2/deploy/targets/{_deploy_target(ctx)}/test')) == 'host_key_mismatch'


@pytest.mark.parametrize('failure,reason', [
    ('Timeout', 'timeout'), ('SSLError', 'tls'), ('ConnectionError', 'unreachable')])
def test_opnsense_names_the_transport_failure(ctx, failure, reason):
    import api.v2.import_opnsense as routes
    url, body = _opnsense(ctx, True)

    def rows(*a):
        raise getattr(requests.exceptions, failure)('injected')
    ctx.mp.setattr(routes, '_fetch_rows', rows)
    assert _reason(ctx.post(url, body)) == reason


def test_opnsense_refused_credentials_are_auth(ctx):
    import api.v2.import_opnsense as routes
    url, body = '/api/v2/import/opnsense/test', {'host': '192.0.2.1', 'api_key': 'k', 'api_secret': 's'}

    class Refused:
        status_code = 401
        headers = {}

    class Session:
        def get(self, url, **kw):
            return Refused()
    ctx.mp.setattr(routes, 'create_session', lambda verify_ssl: Session())
    assert _reason(ctx.post(url, body)) == 'auth'


def test_an_unconfigured_smtp_is_not_configured(ctx):
    from services.email_service import EmailService
    ctx.mp.setattr(EmailService, 'get_smtp_config', staticmethod(lambda: None))
    p = _problem(ctx.post('/api/v2/settings/email/test', {'email': 'ops@example.test'}))
    assert p['details']['reason'] == 'not_configured'
    assert p['message'] == 'SMTP is not configured or disabled'


def test_an_unreadable_ldap_bind_password_is_a_typed_400(ctx):
    from api.v2.sso import connection_tests
    from utils.encryption import SecretUnreadable

    def unreadable(provider):
        raise SecretUnreadable('LDAP bind password cannot be decrypted')
    ctx.mp.setattr(connection_tests, '_decrypt_ldap_password', unreadable)
    assert _reason(ctx.post(f'/api/v2/sso/providers/{_ldap_row(ctx)}/test')) == 'secret_unreadable'


def test_an_unknown_webhook_is_404(ctx):
    assert ctx.post('/api/v2/webhooks/99999999/test').status_code == 404


def test_an_unknown_microsoft_ca_is_404(ctx):
    assert ctx.post('/api/v2/microsoft-cas/99999999/test').status_code == 404


def test_a_dns_record_the_provider_refused_fails_the_domain_test(ctx):
    """create_txt_record answers (False, why): the test did not pass, named, the provider's words kept."""
    url, body = _acme_domain(ctx, False)
    p = _problem(ctx.post(url, body))
    assert p['type'] == PROBLEM and 'Record refused' in p['message']
    assert p['details']['reason'] == 'record_create_failed'
    assert p['details']['provider_message'] == 'Record refused'


def test_a_test_record_left_behind_is_its_own_reason(ctx):
    import services.acme.dns_providers as dns

    class _Sticky(_FakeDns):
        def delete_txt_record(self, domain, name, value):
            return False, 'Record locked'
    url, body = _acme_domain(ctx, True)
    ctx.mp.setattr(dns, 'create_provider', lambda ptype, creds: _Sticky(True))
    p = _problem(ctx.post(url, body))
    assert p['type'] == PROBLEM
    assert p['details']['reason'] == 'record_delete_failed'
    assert p['details']['provider_message'] == 'Record locked'


def test_a_passed_sso_test_keeps_its_status(ctx):
    url, _ = _sso(ctx, True)
    data = ctx.post(url).get_json()['data']
    assert data['status'] == 'success' and data['success'] is True


def test_the_helper_is_not_collected_as_a_test():
    from utils.response import test_passed_response, test_verdict_response
    assert test_verdict_response.__test__ is False and test_passed_response.__test__ is False


def test_the_helper_keeps_the_route_fields_and_forces_the_verdict(app):
    from utils.response import test_verdict_response
    with app.test_request_context('/api/v2/x/test'):
        response, status = test_verdict_response('Bind refused', details={'servers': [1]},
                                                  data={'success': True, 'message': 'x', 'extra': 1})
    body = response.get_json()
    assert status == 400 and body['details'] == {'servers': [1], 'reason': 'failed'}
    assert body['data'] == {'success': False, 'message': 'Bind refused', 'extra': 1}
    assert SimpleNamespace(**body).instance == '/api/v2/x/test'


def test_a_passed_test_always_has_a_message(app):
    from utils.response import test_passed_response
    with app.test_request_context('/api/v2/x/test'):
        response, status = test_passed_response('Connected', data={'message': None, 'extra': 1})
    assert status == 200
    assert response.get_json()['data'] == {'message': 'Connected', 'extra': 1, 'success': True}


@pytest.mark.parametrize('payload', ['html', 'list', 'rows-text', 'rows-object', 'rows-scalars'])
def test_opnsense_answer_that_is_not_an_inventory_fails_the_test(ctx, payload):
    import api.v2.import_opnsense as routes
    rows = {'rows-text': 'abc', 'rows-object': {'a': 1}, 'rows-scalars': [1, 'x']}

    class Page:
        status_code = 200
        headers = {}

        def json(self):
            if payload == 'list':
                return ['not', 'an', 'object']
            if payload in rows:
                return {'rows': rows[payload]}
            raise requests.exceptions.JSONDecodeError('Expecting value', '<html>', 0)

    class Session:
        def get(self, url, **kw):
            return Page()
    ctx.mp.setattr(routes, 'create_session', lambda verify_ssl: Session())
    p = _problem(ctx.post('/api/v2/import/opnsense/test',
                          {'host': '192.0.2.1', 'api_key': 'k', 'api_secret': 's'}))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'failed', p


@pytest.mark.parametrize('url,body', [
    ('/api/v2/settings/email/test', {'email': 'not-an-address'}),
    ('/api/v2/database/test', {'database_url': 'mysql://ucm@db.example/ucm'}),
])
def test_a_body_no_attempt_could_use_is_refused_before_the_test(ctx, url, body):
    from services.email_service import EmailService
    import services.database_admin.status as status

    def attempted(*a, **kw):
        raise AssertionError('no attempt for a refused body')
    ctx.mp.setattr(EmailService, 'send_email', staticmethod(attempted))
    ctx.mp.setattr(status, 'create_engine', attempted)
    p = _problem(ctx.post(url, body))
    assert p['type'] == 'about:blank' and 'data' not in p, p


def _unreadable(what):
    from utils.encryption import SecretUnreadable

    def raise_it(*a, **kw):
        raise SecretUnreadable(f'{what} cannot be decrypted')
    return raise_it


def _webhook_unreadable(ctx):
    import services.webhook_service as service
    url, _ = _webhook(ctx, True)
    ctx.mp.undo()
    ctx.mp.setattr(service, 'decrypt_required', _unreadable('webhook secret'))
    return url


def _msca_unreadable(ctx):
    import services.msca.connection as connection
    ctx.mp.setattr(connection, 'decrypt_required', _unreadable('Microsoft CA password'))
    return f'/api/v2/microsoft-cas/{_msca_row(ctx)}/test'


def _ad_unreadable(ctx):
    from models import ADConnectorConfig
    from services.ad_connector import lookup

    def make():
        row = ADConnectorConfig(name=f'contract-{_uid()}', server='dc.example', port=389,
                                bind_dn='cn=svc,dc=example', enabled=False)
        row.bind_password = 'pw'
        return row

    def unreadable(config):
        raise lookup.ADSecretUnreadable('AD bind password cannot be decrypted')
    ctx.mp.setattr(lookup, '_bind_password', unreadable)
    return f'/api/v2/ad-connectors/{ctx.row(make)}/test'


def _mapping_unreadable(ctx):
    from api.v2.sso import connection_tests
    ctx.mp.setattr(connection_tests, '_decrypt_ldap_password', _unreadable('LDAP bind password'))
    return f'/api/v2/sso/providers/{_ldap_row(ctx)}/test-mapping'


@pytest.mark.parametrize('case', [_webhook_unreadable, _msca_unreadable, _ad_unreadable,
                                  _mapping_unreadable])
def test_an_unreadable_saved_secret_is_named(ctx, case):
    url = case(ctx)
    body = {'username': 'alice'} if url.endswith('test-mapping') else None
    p = _problem(ctx.post(url, body))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'secret_unreadable', p


class _Directory_answer:
    """An ldap3 connection whose searches end with *code*; no entry is returned."""
    code, description = 0, 'success'

    def __init__(self, *a, **kw):
        self.entries = []
        self.result = {}

    def search(self, *a, **kw):
        self.result = {'result': self.code, 'description': self.description,
                       'message': 'bind cn=svc password hunter2'}
        return False  # ldap3 answers False for a search without entries, even a successful one

    def bind(self):
        return True

    def unbind(self):
        pass


def _answering(code, description):
    return type('Answer', (_Directory_answer,), {'code': code, 'description': description})


def _ldap_test_with(ctx, answer):
    import ldap3
    from api.v2.sso import connection_tests
    ctx.mp.setattr(ldap3, 'Connection', answer)
    ctx.mp.setattr(connection_tests, '_service_connection', lambda provider, server, **kw: answer())
    pid = _ldap_row(ctx)
    return (ctx.post(f'/api/v2/sso/providers/{pid}/test'),
            ctx.post(f'/api/v2/sso/providers/{pid}/test-mapping', {'username': 'alice'}))


def test_a_refused_directory_search_fails_the_ldap_tests(ctx):
    for r in _ldap_test_with(ctx, _answering(32, 'noSuchObject')):
        p = _problem(r)
        assert p['type'] == PROBLEM and 'noSuchObject' in p['message'], p
        assert 'hunter2' not in json.dumps(p)


def test_a_search_that_finds_nothing_still_passes(ctx):
    test, mapping = _ldap_test_with(ctx, _answering(0, 'success'))
    assert test.status_code == 200, test.data
    assert mapping.status_code == 200 and mapping.get_json()['data']['found'] is False


def test_a_size_limit_on_the_one_entry_probe_passes(ctx):
    test, _ = _ldap_test_with(ctx, _answering(4, 'sizeLimitExceeded'))
    assert test.status_code == 200, test.data


def _unresolvable_target(ctx, kind, host):
    import socket
    import utils.ssrf_protection as ssrf

    def resolve(name, *a, **kw):
        if name == host:
            raise socket.gaierror(socket.EAI_NONAME, 'Name or service not known')
        raise AssertionError(f'unexpected lookup of {name}')
    ctx.mp.setattr(ssrf.socket, 'getaddrinfo', resolve)
    if kind == 'proxy':
        return '/api/v2/acme/client/proxy/test-connection', {'url': f'https://{host}/directory'}
    pid = ctx.sso_row('oauth2', oauth2_auth_url=f'https://{host}/authorize')
    return f'/api/v2/sso/providers/{pid}/test', None


@pytest.mark.parametrize('kind', ['proxy', 'oauth2'])
def test_a_host_the_dns_does_not_know_is_unreachable(ctx, kind):
    url, body = _unresolvable_target(ctx, kind, 'acme.invalid')
    p = _problem(ctx.post(url, body))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'unreachable', p


@pytest.mark.parametrize('kind', ['proxy', 'oauth2'])
def test_a_forbidden_address_stays_refused_before_the_test(ctx, kind):
    url, body = _unresolvable_target(ctx, kind, 'unused.invalid')
    if kind == 'proxy':
        body = {'url': 'https://169.254.169.254/directory'}
    else:
        url = f"/api/v2/sso/providers/{ctx.sso_row('oauth2', oauth2_auth_url='https://169.254.169.254/a')}/test"
    p = _problem(ctx.post(url, body))
    assert p['type'] == 'about:blank', p


def _smtp_with_unreadable_password(ctx):
    """An enabled SMTP server whose saved password this node cannot open; no socket is opened."""
    from unittest.mock import MagicMock
    from cryptography.fernet import Fernet
    import services.email_service as email_service
    from models.email_notification import SMTPConfig
    config = SMTPConfig(smtp_host='mail.example', smtp_port=587, smtp_user='ucm', smtp_from='ucm@example.test',
                        smtp_auth=True, smtp_auth_method='password', enabled=True)
    config._smtp_password = Fernet(Fernet.generate_key()).encrypt(b'pw').decode()
    ctx.mp.setattr(email_service.EmailService, 'get_smtp_config', staticmethod(lambda: config))
    ctx.mp.setattr(email_service, '_smtp_connect', lambda config, timeout=30: MagicMock())


@pytest.mark.parametrize('url,body', [
    ('/api/v2/settings/email/test', {'email': 'ops@example.test'}),
    ('/api/v2/reports/send-test', {'report_type': 'expiring_certificates', 'recipient': 'ops@example.test'}),
])
def test_an_unreadable_smtp_password_is_named(ctx, url, body):
    _smtp_with_unreadable_password(ctx)
    p = _problem(ctx.post(url, body))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'secret_unreadable', p
    assert 'SMTP password' in p['message']


def test_an_unreadable_hsm_secret_is_named(ctx):
    from services.hsm.base_provider import HsmSecretUnreadable
    from services.hsm.hsm_service import HsmService
    url, _ = _hsm(ctx, True)
    ctx.mp.undo()

    def unreadable(provider):
        raise HsmSecretUnreadable('HSM PIN cannot be decrypted')
    ctx.mp.setattr(HsmService, '_get_provider_instance', staticmethod(unreadable))
    p = _problem(ctx.post(url))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'secret_unreadable', p
    assert 'reason' not in p['data'] and 'HSM PIN' in p['message']


def test_an_opnsense_host_the_dns_does_not_know_is_unreachable(ctx):
    _unresolvable_target(ctx, 'proxy', 'fw.invalid')
    p = _problem(ctx.post('/api/v2/import/opnsense/test',
                          {'host': 'fw.invalid', 'api_key': 'k', 'api_secret': 's'}))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'unreachable', p


def test_an_opnsense_import_from_an_unknown_host_stays_refused(ctx):
    _unresolvable_target(ctx, 'proxy', 'fw.invalid')
    r = ctx.post('/api/v2/import/opnsense/import',
                 {'host': 'fw.invalid', 'api_key': 'k', 'api_secret': 's', 'items': ['x']})
    assert r.status_code == 400 and r.get_json()['type'] == 'about:blank', r.data


def test_an_unsaved_microsoft_ca_names_its_failure_as_a_saved_one(ctx):
    from services.msca.connection import MicrosoftCAConnectionMixin

    def unreachable(msca, typed=False):
        raise requests.exceptions.ConnectionError('connection refused')
    ctx.mp.setattr(MicrosoftCAConnectionMixin, '_get_client', staticmethod(unreachable))
    p = _problem(ctx.post('/api/v2/microsoft-cas/test', {
        'server': 'adcs.example', 'auth_method': 'basic', 'username': 'u', 'password': 'p', 'ca_name': 'X'}))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'unreachable', p
    assert 'reason' not in p['data']


def test_the_mapping_test_names_the_unreadable_bind_password(ctx):
    p = _problem(ctx.post(_mapping_unreadable(ctx), {'username': 'alice'}))
    assert p['details']['reason'] == 'secret_unreadable'
    assert p['message'] == 'LDAP bind password cannot be decrypted', p


def test_a_host_idna_cannot_encode_is_unreachable(ctx):
    """A 64-character label: the resolver's own encoding refuses it before any lookup."""
    import socket
    import utils.ssrf_protection as ssrf
    host, real = 'a' * 64 + '.example', socket.getaddrinfo

    def resolve(name, *a, **kw):
        assert name == host, f'unexpected lookup of {name}'
        return real(name, *a, **kw)
    ctx.mp.setattr(ssrf.socket, 'getaddrinfo', resolve)
    p = _problem(ctx.post('/api/v2/acme/client/proxy/test-connection', {'url': f'https://{host}/directory'}))
    assert p['type'] == PROBLEM and p['details']['reason'] == 'unreachable', p

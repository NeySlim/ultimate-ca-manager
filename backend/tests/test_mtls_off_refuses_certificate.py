"""mTLS turned off: no door signs in with a client certificate, direct or behind a trusted proxy."""
import pytest

from models import AuditLog, db
from tests.test_session_lifecycle import _cert_login, _sid, make_user  # noqa: F401 (fixture)

NGINX = {'X-SSL-Client-Verify': 'SUCCESS', 'X-SSL-Client-S-DN': 'CN=bob', 'X-SSL-Client-Serial': '0A'}


@pytest.fixture
def certificate_of(app, make_user, monkeypatch):
    """A user whose certificate the service would accept, presented natively or by a trusted proxy."""
    from services.certificate_parser import CertificateParser
    uid, username, _ = make_user()
    monkeypatch.setattr('utils.trusted_proxy.is_request_from_trusted_proxy', lambda: True)
    monkeypatch.setattr(CertificateParser, 'extract_from_nginx_headers',
                        staticmethod(lambda headers: {'serial': '0a'}))
    monkeypatch.setattr(CertificateParser, 'extract_from_flask_native',
                        staticmethod(lambda peercert: {'serial': '0a'}))
    _cert_login(monkeypatch, app, uid)
    return uid, username


def _mtls(monkeypatch, on):
    from services.mtls_auth_service import MTLSAuthService
    monkeypatch.setattr(MTLSAuthService, 'is_mtls_enabled', staticmethod(lambda: on))


PRESENTED = {
    'proxy': dict(headers=NGINX),
    'native': dict(environ_base={'peercert': {'subject': ()}}),
}


def _logins(app, uid):
    with app.app_context():
        return AuditLog.query.filter_by(action='login_success', resource_id=str(uid)).count()


@pytest.mark.parametrize('how', sorted(PRESENTED))
def test_off_the_certificate_login_is_refused(app, certificate_of, monkeypatch, how):
    uid, _ = certificate_of
    _mtls(monkeypatch, False)
    c = app.test_client()
    r = c.post('/api/v2/auth/login/mtls', **PRESENTED[how])
    assert r.status_code == 400, r.data
    assert r.get_json()['message'] == 'Client certificate authentication is disabled'
    assert c.get('/api/v2/account/profile', **PRESENTED[how]).status_code == 401
    assert _logins(app, uid) == 0


@pytest.mark.parametrize('how', sorted(PRESENTED))
def test_off_the_login_page_neither_offers_nor_reads_the_certificate(app, certificate_of, monkeypatch, how):
    _mtls(monkeypatch, False)
    data = app.test_client().get('/api/v2/auth/methods', **PRESENTED[how]).get_json()['data']
    assert data['mtls'] is False
    assert data['mtls_status'] == 'not_present'
    assert 'mtls_user' not in data


@pytest.mark.parametrize('how', sorted(PRESENTED))
def test_on_the_certificate_login_opens_a_session(app, certificate_of, monkeypatch, how):
    """Control: the same request signs in once mTLS is on."""
    uid, username = certificate_of
    _mtls(monkeypatch, True)
    c = app.test_client()
    data = c.get('/api/v2/auth/methods', **PRESENTED[how]).get_json()['data']
    assert data['mtls'] is True
    r = app.test_client().post('/api/v2/auth/login/mtls', **PRESENTED[how])
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['user']['username'] == username

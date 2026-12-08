"""Revoking a client certificate closes the sessions it opened, by whichever door it is withdrawn:
the user certificates page, the certificate itself in UCM, the enrolment's removal or disabling."""
import base64
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import AuditLog, Certificate, User, db
from models.auth_certificate import AuthCertificate
from tests.conftest import cert_factory

PASSWORD = 'Revoke-Sess10ns-42!'


@pytest.fixture(scope='module')
def issue(app, auth_client, create_ca):
    ca = create_ca(cn='mTLS session revocation CA')
    make = cert_factory(auth_client, create_ca)
    return lambda cn: make(cn=cn, ca_id=ca['id'])


@pytest.fixture
def holder(app, issue, monkeypatch):
    """A user, a certificate of theirs enrolled, its DER as the TLS stack hands it, mTLS on."""
    from services.mtls_auth_service import MTLSAuthService
    monkeypatch.setattr(MTLSAuthService, 'is_mtls_enabled', staticmethod(lambda: True))
    name = f'revoke-{uuid.uuid4().hex[:8]}'
    cert = issue(f'{name}.example')
    with app.app_context():
        user = User(username=name, email=f'{name}@example.test', role='viewer')
        user.set_password(PASSWORD)
        db.session.add(user)
        row = db.session.get(Certificate, cert['id'])
        db.session.flush()
        enrolment = AuthCertificate(user_id=user.id, cert_serial=row.serial_number, cert_subject=row.subject,
                                    cert_issuer=row.issuer, cert_fingerprint='', name=name, enabled=True)
        db.session.add(enrolment)
        db.session.commit()
        der = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_bytes(serialization.Encoding.DER)
        held = {'user_id': user.id, 'username': name, 'enrolment_id': enrolment.id,
                'certificate_id': row.id, 'der': der}
    yield held
    with app.app_context():
        AuthCertificate.query.filter_by(id=held['enrolment_id']).delete()
        User.query.filter_by(id=held['user_id']).delete()
        db.session.commit()


def _profile(c):
    return c.get('/api/v2/account/profile').status_code


def _sessions(app, holder):
    """An auto-login session, an explicit certificate sign-in and a password session of the holder."""
    auto = app.test_client()
    assert auto.get('/api/v2/account/profile', environ_overrides={'peercert': holder['der']}).status_code == 200
    explicit = app.test_client()
    r = explicit.post('/api/v2/auth/login/mtls', environ_overrides={'peercert': holder['der']})
    assert r.status_code == 200, r.data
    password = app.test_client()
    r = password.post('/api/v2/auth/login/password', data=json.dumps(
        {'username': holder['username'], 'password': PASSWORD}), content_type='application/json')
    assert r.status_code == 200, r.data
    # Without the certificate from here on: only the stored session lets them in
    assert _profile(auto) == _profile(explicit) == _profile(password) == 200
    return auto, explicit, password


def _closed(app, holder, auto, explicit, password):
    assert _profile(auto) == 401
    assert _profile(explicit) == 401
    assert _profile(password) == 200, 'a session the certificate did not open stays'
    with app.app_context():
        entry = AuditLog.query.filter(AuditLog.action == 'session_revoke',
                                      AuditLog.details.like(f"% opened with client certificate "
                                                            f"{holder['username']} (serial%")).first()
        assert entry is not None


def test_revoked_from_the_user_certificates_page(app, auth_client, holder):
    sessions = _sessions(app, holder)
    r = auth_client.post(f"/api/v2/user-certificates/{holder['enrolment_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    _closed(app, holder, *sessions)


def test_revoked_as_a_certificate_in_ucm(app, auth_client, holder):
    sessions = _sessions(app, holder)
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(AuthCertificate, holder['enrolment_id']).enabled is True
    _closed(app, holder, *sessions)
    # Account lists it as revoked, not as merely enabled or disabled
    listed = sessions[2].get('/api/v2/mtls/certificates').get_json()['data']
    assert [(c['id'], c['enabled'], c['revoked']) for c in listed] == [(holder['enrolment_id'], True, True)]


def test_account_lists_a_valid_certificate_as_not_revoked(app, holder):
    password = _sessions(app, holder)[2]
    listed = password.get('/api/v2/mtls/certificates').get_json()['data']
    assert [(c['id'], c['revoked']) for c in listed] == [(holder['enrolment_id'], False)]


def test_put_on_hold_in_ucm(app, auth_client, holder):
    sessions = _sessions(app, holder)
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'certificateHold'}), content_type='application/json')
    assert r.status_code == 200, r.data
    _closed(app, holder, *sessions)


def test_enrolment_removed_by_an_admin(app, auth_client, holder):
    sessions = _sessions(app, holder)
    r = auth_client.delete(f"/api/v2/users/{holder['user_id']}/mtls/certificates/{holder['enrolment_id']}")
    assert r.status_code == 204, r.data
    _closed(app, holder, *sessions)


def test_enrolment_removed_of_a_certificate_already_revoked(app, auth_client, holder, monkeypatch):
    """No revocation happens at the removal: the removal itself closes what is left."""
    from services.cert_service import CertificateService
    sessions = _sessions(app, holder)
    with monkeypatch.context() as m:
        m.setattr('utils.session_census.remove_sessions', lambda matches: 0)  # the revocation closes none
        with app.app_context():
            CertificateService.revoke_certificate(holder['certificate_id'], reason='superseded', username='admin')
    assert _profile(sessions[0]) == 200
    r = auth_client.delete(f"/api/v2/users/{holder['user_id']}/mtls/certificates/{holder['enrolment_id']}")
    assert r.status_code == 204, r.data
    _closed(app, holder, *sessions)


def test_enrolment_disabled_by_the_service(app, holder):
    from services.mtls_auth_service import MTLSAuthService
    sessions = _sessions(app, holder)
    with app.app_context():
        assert MTLSAuthService.revoke_certificate(holder['enrolment_id'])[0]
    _closed(app, holder, *sessions)


def test_another_certificate_of_the_same_user_keeps_its_session(app, auth_client, holder, issue):
    sessions = _sessions(app, holder)
    other = issue(f"{holder['username']}-2.example")
    with app.app_context():
        row = db.session.get(Certificate, other['id'])
        db.session.add(AuthCertificate(user_id=holder['user_id'], cert_serial=row.serial_number,
                                       cert_subject=row.subject, cert_issuer=row.issuer, cert_fingerprint='',
                                       name='second', enabled=True))
        db.session.commit()
        der = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_bytes(serialization.Encoding.DER)
    second = app.test_client()
    assert second.get('/api/v2/account/profile', environ_overrides={'peercert': der}).status_code == 200
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    _closed(app, holder, *sessions)
    assert _profile(second) == 200
    with app.app_context():
        AuthCertificate.query.filter_by(user_id=holder['user_id'], name='second').delete()
        db.session.commit()


def test_a_session_unlocked_by_the_certificate_closes_too(app, auth_client, holder):
    password = app.test_client()
    r = password.post('/api/v2/auth/login/password', data=json.dumps(
        {'username': holder['username'], 'password': PASSWORD}), content_type='application/json')
    assert r.status_code == 200, r.data
    assert password.post('/api/v2/auth/lock').status_code == 200
    r = password.post('/api/v2/auth/unlock/certificate', environ_overrides={'peercert': holder['der']})
    assert r.status_code == 200, r.data
    assert _profile(password) == 200
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    assert _profile(password) == 401


def test_a_revoked_certificate_is_logged_once_per_sign_in_request(app, auth_client, holder, caplog):
    """The sign-in page's detection logs it; the API calls of the same load do not, each again."""
    import logging
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    peer = {'environ_overrides': {'peercert': holder['der']}}

    def logged():
        return sum('Certificate revoked' in rec.getMessage() for rec in caplog.records
                   if rec.levelno >= logging.WARNING)
    caplog.set_level(logging.DEBUG, logger='services.mtls_auth_service')
    c = app.test_client()
    data = c.get('/api/v2/auth/methods', **peer).get_json()['data']
    assert data['mtls_status'] == 'present_not_enrolled'
    for url in ('/', '/api/v2/auth/verify', '/api/v2/settings/general', '/api/v2/account/profile'):
        c.get(url, **peer)
    assert logged() == 1
    assert c.post('/api/v2/auth/login/mtls', **peer).status_code == 401
    assert logged() == 2


def _mtls_on(monkeypatch, on):
    from services.mtls_auth_service import MTLSAuthService
    monkeypatch.setattr(MTLSAuthService, 'is_mtls_enabled', staticmethod(lambda: on))


def test_mtls_off_refuses_the_sessions_a_certificate_opened(app, holder, monkeypatch):
    auto, explicit, password = _sessions(app, holder)
    with password.session_transaction() as s:
        assert s['auth_method'] == 'password'
    legacy = app.test_client()
    assert legacy.get('/api/v2/account/profile', environ_overrides={'peercert': holder['der']}).status_code == 200
    with legacy.session_transaction() as s:
        s['auth_method'] = 'certificate'  # stored by an auto sign-in before 3.8
    _mtls_on(monkeypatch, False)
    assert _profile(auto) == 401
    assert _profile(explicit) == 401
    assert _profile(legacy) == 401
    assert _profile(password) == 200


def test_mtls_off_never_reports_an_automatic_sign_in(app, holder, monkeypatch):
    auto = _sessions(app, holder)[0]
    assert auto.get('/api/v2/auth/methods').get_json()['data']['mtls_status'] == 'auto_logged_in'
    _mtls_on(monkeypatch, False)
    data = auto.get('/api/v2/auth/methods').get_json()['data']
    assert data['mtls_status'] != 'auto_logged_in'
    assert data['mtls'] is False


@pytest.fixture
def stored_mtls_on(app, monkeypatch):
    """mTLS stored as on (the settings route reads the stored value), put back afterwards."""
    from models import SystemConfig
    monkeypatch.setattr('utils.listener_tls.reload_or_restart', lambda: ('reloading', 'test'))
    keys = ('mtls_enabled', 'mtls_required')
    with app.app_context():
        saved = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in keys}
        for key, value in (('mtls_enabled', 'true'), ('mtls_required', 'false')):
            row = SystemConfig.query.filter_by(key=key).first()
            if row is None:
                db.session.add(SystemConfig(key=key, value=value))
            else:
                row.value = value
        db.session.commit()
    yield
    with app.app_context():
        for key, value in saved.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if value is None and row is not None:
                db.session.delete(row)
            elif value is not None:
                row.value = value
        db.session.commit()


def test_turning_mtls_off_closes_the_certificate_sessions(app, auth_client, holder, monkeypatch, stored_mtls_on):
    auto, explicit, password = _sessions(app, holder)
    r = auth_client.put('/api/v2/mtls/settings', data=json.dumps({'enabled': False}), content_type='application/json')
    assert r.status_code == 200, r.data
    # The records are gone, not only refused: back on, they still do not let anyone in
    _mtls_on(monkeypatch, True)
    assert _profile(auto) == 401
    assert _profile(explicit) == 401
    assert _profile(password) == 200
    assert _profile(auth_client) == 200
    with app.app_context():
        entry = AuditLog.query.filter(AuditLog.action == 'session_revoke',
                                      AuditLog.details.like('%client certificate%mTLS turned off%')).first()
        assert entry is not None


def test_saving_mtls_still_off_closes_nothing(app, auth_client, holder, monkeypatch, stored_mtls_on):
    from models import SystemConfig
    auto = _sessions(app, holder)[0]
    with app.app_context():
        SystemConfig.query.filter_by(key='mtls_enabled').first().value = 'false'
        db.session.commit()
    calls = []
    monkeypatch.setattr('utils.session_census.remove_sessions', lambda matches: calls.append(matches) or 0)
    r = auth_client.put('/api/v2/mtls/settings', data=json.dumps({'enabled': False}), content_type='application/json')
    assert r.status_code == 200, r.data
    assert calls == []
    assert _profile(auto) == 200


def test_a_session_without_cert_id_is_known_by_its_serial(app, auth_client, holder):
    """A certificate sign-in stored before 3.8 carries the serial, not the enrolment id."""
    auto = _sessions(app, holder)[0]
    with app.app_context():
        serial = db.session.get(AuthCertificate, holder['enrolment_id']).cert_serial
    with auto.session_transaction() as s:
        s.pop('cert_id', None)
        s['cert_serial'] = serial
        s['auth_method'] = 'mtls'
    assert _profile(auto) == 200
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    assert _profile(auto) == 401


def test_a_revoked_certificate_on_the_api_warns_once_per_quarter_hour(app, auth_client, holder, caplog, monkeypatch):
    """API calls alone (no sign-in request): the first refusal is a warning, the next ones of the
    same enrolment within 15 minutes are debug, and a warning again once they have passed."""
    import logging
    import services.mtls_auth_service as svc
    clock = [10_000.0]
    monkeypatch.setattr(svc, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(svc, '_WARNED', {})
    r = auth_client.post(f"/api/v2/certificates/{holder['certificate_id']}/revoke",
                         data=json.dumps({'reason': 'keyCompromise'}), content_type='application/json')
    assert r.status_code == 200, r.data
    peer = {'environ_overrides': {'peercert': holder['der']}}
    caplog.set_level(logging.DEBUG, logger='services.mtls_auth_service')

    def warned():
        return sum('Certificate revoked' in rec.getMessage() for rec in caplog.records
                   if rec.levelno >= logging.WARNING)
    c = app.test_client()
    for _ in range(3):
        assert c.get('/api/v2/account/profile', **peer).status_code == 401
    assert warned() == 1
    clock[0] += 14 * 60
    c.get('/api/v2/account/profile', **peer)
    assert warned() == 1
    clock[0] += 2 * 60
    c.get('/api/v2/account/profile', **peer)
    assert warned() == 2


def test_the_warning_memory_stays_bounded(monkeypatch):
    import services.mtls_auth_service as svc
    clock = [0.0]
    monkeypatch.setattr(svc, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(svc, '_WARNED', {})
    for n in range(svc.WARNED_MAX + 50):
        assert svc._first_warning(('serial', n)) is True
    assert len(svc._WARNED) <= svc.WARNED_MAX
    clock[0] += svc.WARN_EVERY + 1
    svc._first_warning(('serial', 'late'))
    assert list(svc._WARNED) == [('serial', 'late')]

"""Revoking a CA closes the sessions opened with a client certificate whose path climbs through it:
issued by the CA itself or by a CA below it, by the revocation route, an approved request, or the
issuer's uploaded CRL. A certificate of a sibling CA and a password session keep theirs."""
import base64
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import AuditLog, CA, Certificate, User, db
from models.auth_certificate import AuthCertificate
from tests.test_ca_revocation import _intermediate

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

PASSWORD = 'CaRevoke-Sess10ns-42!'


@pytest.fixture
def mtls_on(monkeypatch):
    from services.mtls_auth_service import MTLSAuthService
    monkeypatch.setattr(MTLSAuthService, 'is_mtls_enabled', staticmethod(lambda: True))


@pytest.fixture
def enrol(app):
    """enrol(cert_id): a new user enrolled with that certificate; {'user_id', 'username', 'der'}."""
    made = []

    def _enrol(cert_id):
        with app.app_context():
            name = f'carev-{uuid.uuid4().hex[:8]}'
            user = User(username=name, email=f'{name}@example.test', role='viewer')
            user.set_password(PASSWORD)
            db.session.add(user)
            db.session.flush()
            made.append(user.id)
            row = db.session.get(Certificate, cert_id)
            parsed = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
            db.session.add(AuthCertificate(
                user_id=user.id, cert_serial=row.serial_number, cert_subject=row.subject,
                cert_issuer=row.issuer, cert_fingerprint='', name=name, enabled=True,
                cert_pem=parsed.public_bytes(serialization.Encoding.PEM)))
            db.session.commit()
            return {'user_id': user.id, 'username': name,
                    'der': parsed.public_bytes(serialization.Encoding.DER)}
    yield _enrol
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.user_id.in_(made)).delete(synchronize_session=False)
        User.query.filter(User.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def _profile(client):
    return client.get('/api/v2/account/profile').status_code


def _certificate_session(app, held):
    client = app.test_client()
    assert client.get('/api/v2/account/profile', environ_overrides={'peercert': held['der']}).status_code == 200
    return client


def _password_session(app, held):
    client = app.test_client()
    r = client.post('/api/v2/auth/login/password', data=json.dumps(
        {'username': held['username'], 'password': PASSWORD}), content_type='application/json')
    assert r.status_code == 200, r.data
    return client


def _closure_audited(app, held):
    with app.app_context():
        return AuditLog.query.filter(AuditLog.action == 'session_revoke',
                                     AuditLog.details.like(f"% opened with client certificate %"),
                                     AuditLog.details.like(f"%{held['username']} (serial%")).count()


@pytest.fixture
def world(app, auth_client, create_ca, create_cert, enrol, mtls_on):
    """Root > Sub > Sub2 and Root > Sibling; one enrolled certificate under Sub, Sub2 and Sibling,
    each with a certificate session open, plus a password session of the holder under Sub."""
    tag = uuid.uuid4().hex[:6]
    root = create_ca(cn=f'CaRev Root {tag}')
    sub = _intermediate(auth_client, root, f'CaRev Sub {tag}')
    sub2 = _intermediate(auth_client, sub, f'CaRev Sub2 {tag}')
    sibling = _intermediate(auth_client, root, f'CaRev Sibling {tag}')
    held = {name: enrol(create_cert(cn=f'carev-{name}-{tag}.example.test', ca_id=ca['id'])['id'])
            for name, ca in (('sub', sub), ('sub2', sub2), ('sibling', sibling))}
    sessions = {name: _certificate_session(app, h) for name, h in held.items()}
    sessions['password'] = _password_session(app, held['sub'])
    assert all(_profile(c) == 200 for c in sessions.values())
    return {'root': root, 'sub': sub, 'sub2': sub2, 'sibling': sibling, 'held': held, 'sessions': sessions}


def _closed_under_sub(app, w):
    s = w['sessions']
    assert _profile(s['sub']) == 401, 'issued by the revoked CA'
    assert _profile(s['sub2']) == 401, 'issued under the revoked CA'
    assert _profile(s['sibling']) == 200, 'a sibling CA is not on the path'
    assert _profile(s['password']) == 200, 'a session the certificate did not open stays'
    assert _closure_audited(app, w['held']['sub']) == 1
    assert _closure_audited(app, w['held']['sub2']) == 1
    assert _closure_audited(app, w['held']['sibling']) == 0


def test_revoked_by_the_route(app, auth_client, world):
    r = auth_client.post(f"/api/v2/cas/{world['sub']['id']}/revoke",
                         data=json.dumps({'reason': 'cessationOfOperation'}), content_type='application/json')
    assert r.status_code == 200, r.data
    _closed_under_sub(app, world)


def test_revoked_by_an_approved_request(app, auth_client, create_user, world):
    from tests.test_approval_revoke_renew import _drop_policy, _login, _policy
    pid = _policy(app, world['root']['id'], f'carev-{uuid.uuid4().hex[:6]}', ['revocation'])
    try:
        operator, _ = _login(app, create_user)
        r = operator.post(f"/api/v2/cas/{world['sub']['id']}/revoke",
                          data=json.dumps({'reason': 'superseded'}), content_type='application/json')
        assert r.status_code in (200, 202), r.data
        approval_id = r.get_json()['data']['approval_id']
        assert _profile(world['sessions']['sub']) == 200, 'nothing closes while the request waits'
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 200, r.data
    finally:
        _drop_policy(app, pid)
    _closed_under_sub(app, world)


def test_revoking_the_lower_ca_leaves_the_upper_one_s_sessions(app, auth_client, world):
    r = auth_client.post(f"/api/v2/cas/{world['sub2']['id']}/revoke",
                         data=json.dumps({'reason': 'superseded'}), content_type='application/json')
    assert r.status_code == 200, r.data
    s = world['sessions']
    assert _profile(s['sub2']) == 401
    assert _profile(s['sub']) == 200
    assert _profile(s['sibling']) == 200


def test_the_revocation_stands_when_the_lookup_fails(app, auth_client, world, monkeypatch):
    def broken(ca):
        raise RuntimeError('lookup failed')
    monkeypatch.setattr('services.mtls_enrollment.enrolments_under', broken)
    r = auth_client.post(f"/api/v2/cas/{world['sub']['id']}/revoke",
                         data=json.dumps({'reason': 'superseded'}), content_type='application/json')
    assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(CA, world['sub']['id']).revoked is True
    # A new request is refused by the issuer check, whatever the stored session
    assert app.test_client().get('/api/v2/account/profile', environ_overrides={
        'peercert': world['held']['sub']['der']}).status_code == 401


@pytest.fixture
def offline(app, auth_client, create_cert, enrol, mtls_on):
    """An offline root held without its key, a managed child holding its own, one enrolled
    certificate under the child with a certificate session, and a password session."""
    from tests.test_revocation_external_crl_ca import _ca_cert, _import, _key
    root_key = _key()
    root_cert = _ca_cert(f'CaRev Offline {uuid.uuid4().hex[:8]}', root_key)
    root = _import(auth_client, root_cert)
    child_key = _key()
    child_cert = _ca_cert(f'CaRev Child {uuid.uuid4().hex[:8]}', child_key, root_cert, root_key)
    child = _import(auth_client, child_cert, child_key)
    held = enrol(create_cert(cn=f'carev-offline-{uuid.uuid4().hex[:6]}.example.test', ca_id=child['id'])['id'])
    session = _certificate_session(app, held)
    password = _password_session(app, held)
    return {'root_key': root_key, 'root_cert': root_cert, 'root': root, 'child_cert': child_cert,
            'child_key': child_key, 'child': child, 'held': held, 'session': session, 'password': password}


@pytest.mark.parametrize('reason', [None, 'key_compromise', 'certificate_hold'])
def test_listed_by_the_issuer_s_uploaded_crl(app, auth_client, offline, reason):
    from tests.test_revocation_external_crl_ca import _crl, _seconds_ago, _upload
    o = offline
    flag = getattr(x509.ReasonFlags, reason) if reason else None
    r = _upload(auth_client, o['root']['id'], _crl(o['root_key'], o['root_cert'], entries=[
        (o['child_cert'].serial_number, _seconds_ago(1), flag, None)]))
    assert r.status_code == 200, r.data[:300]
    assert _profile(o['session']) == 401
    assert _profile(o['password']) == 200
    assert _closure_audited(app, o['held']) == 1


def test_an_uploaded_crl_that_lists_no_ca_closes_nothing(app, auth_client, offline):
    from tests.test_revocation_external_crl_ca import _crl, _upload
    o = offline
    assert _upload(auth_client, o['root']['id'], _crl(o['root_key'], o['root_cert'])).status_code == 200
    assert _profile(o['session']) == 200


def _renewal_revoked_by_the_served_crl(auth_client, o, reason='superseded'):
    """A renewal of the active child (same key, same issuer) whose serial the root's uploaded CRL lists."""
    from tests.test_revocation_external_crl_ca import _ca_cert, _crl, _seconds_ago, _upload
    renewal = _ca_cert(o['child_cert'].subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value,
                       o['child_key'], o['root_cert'], o['root_key'])
    r = _upload(auth_client, o['root']['id'], _crl(o['root_key'], o['root_cert'], entries=[
        (renewal.serial_number, _seconds_ago(1), getattr(x509.ReasonFlags, reason), None)]))
    assert r.status_code == 200, r.data[:300]
    assert _profile(o['session']) == 200, 'the CRL lists no certificate the child holds yet'
    return renewal


def _closed_by_the_renewal(app, o, reason='superseded'):
    with app.app_context():
        # A hold is never recorded as revoked, yet it refuses a sign-in: the sessions end all the same
        assert db.session.get(CA, o['child']['id']).revoked is (reason != 'certificate_hold')
    assert _profile(o['session']) == 401
    assert _profile(o['password']) == 200
    assert _closure_audited(app, o['held']) == 1


@pytest.mark.parametrize('reason', ['superseded', 'certificate_hold'])
@pytest.mark.parametrize('route', ['/api/v2/cas/import', '/api/v2/certificates/import'])
def test_an_imported_renewal_the_served_crl_revokes(app, auth_client, offline, route, reason):
    from tests.test_revocation_external_crl_ca import _pem
    renewal = _renewal_revoked_by_the_served_crl(auth_client, offline, reason)
    r = auth_client.post(route, data={'pem_content': _pem(renewal), 'import_key': 'false'})
    assert r.status_code in (200, 201), r.data[:400]
    _closed_by_the_renewal(app, offline, reason)


@pytest.mark.parametrize('reason', ['superseded', 'certificate_hold'])
def test_an_installed_renewal_the_served_crl_revokes(app, auth_client, offline, reason):
    from tests.test_revocation_external_crl_ca import _pem
    renewal = _renewal_revoked_by_the_served_crl(auth_client, offline, reason)
    r = auth_client.post(f"/api/v2/cas/{offline['child']['id']}/certificate",
                         data=json.dumps({'pem_content': _pem(renewal)}), content_type='application/json')
    assert r.status_code == 200, r.data[:400]
    _closed_by_the_renewal(app, offline, reason)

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


def _closure_reason(app, held):
    with app.app_context():
        return AuditLog.query.filter(AuditLog.action == 'session_revoke',
                                     AuditLog.details.like(f"%{held['username']} (serial%")).one().details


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
                       o['child_key'], o['root_cert'], o['root_key'], days_ago=0)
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


@pytest.fixture
def orphan(app, auth_client, create_cert, enrol, mtls_on):
    """A key-less root P, a CA I imported with its key while its issuer X is absent, one enrolled
    certificate under I with a certificate session, and a password session of its holder."""
    from tests.test_revocation_external_crl_ca import _ca_cert, _import, _key
    p_key, x_key, i_key = _key(), _key(), _key()
    p_cert = _ca_cert(f'CaRev P {uuid.uuid4().hex[:8]}', p_key)
    x_cert = _ca_cert(f'CaRev X {uuid.uuid4().hex[:8]}', x_key, p_cert, p_key)
    i_cert = _ca_cert(f'CaRev I {uuid.uuid4().hex[:8]}', i_key, x_cert, x_key)
    p = _import(auth_client, p_cert)
    i = _import(auth_client, i_cert, i_key)
    held = enrol(create_cert(cn=f'carev-orphan-{uuid.uuid4().hex[:6]}.example.test', ca_id=i['id'])['id'])
    return {'p_key': p_key, 'p_cert': p_cert, 'p': p, 'x_cert': x_cert, 'held': held,
            'session': _certificate_session(app, held), 'password': _password_session(app, held)}


def _import_new_ca(app, auth_client, monkeypatch, route, cert):
    from tests.test_revocation_external_crl_ca import _pem
    pem_text = _pem(cert)
    b64 = base64.b64encode(pem_text.encode()).decode()
    if route in ('/api/v2/cas/import', '/api/v2/certificates/import'):
        r = auth_client.post(route, data={'pem_content': pem_text, 'import_key': 'false'})
        assert r.status_code in (200, 201), r.data[:400]
    elif route == 'smart':
        r = auth_client.post('/api/v2/import/execute', json={'content': pem_text})
        assert r.status_code == 200, r.data[:400]
        assert r.get_json()['data']['cas_imported'] == 1, r.data[:400]
    elif route == 'opnsense':
        from api.v2 import import_opnsense
        from tests.test_opnsense_import import _Session
        row = {'uuid': str(uuid.uuid4()), 'refid': uuid.uuid4().hex[:13], 'descr': f'opn {uuid.uuid4().hex[:6]}',
               'crt': b64, 'serial': '1'}
        monkeypatch.setattr(import_opnsense, 'create_session', lambda verify_ssl=True: _Session([row], []))
        r = auth_client.post('/api/v2/import/opnsense/import', json={
            'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'verify_ssl': False, 'items': []})
        assert r.status_code == 200, r.data[:400]
        assert r.get_json()['data']['imported']['cas'] == 1, r.data[:400]
    else:
        from services.opnsense.importer import ImportMixin
        with app.app_context():
            assert ImportMixin().import_cas([{
                'refid': uuid.uuid4().hex[:13], 'descr': f'opn {uuid.uuid4().hex[:6]}', 'crt': b64,
                'subject': cert.subject.rfc4514_string(), 'issuer': cert.issuer.rfc4514_string()}])['imported'] == 1


@pytest.mark.parametrize('reason', ['key_compromise', 'certificate_hold'])
@pytest.mark.parametrize('route', ['/api/v2/cas/import', '/api/v2/certificates/import', 'smart',
                                   'opnsense', 'opnsense-service'])
def test_a_new_ca_imported_blocked_closes_the_sessions_below_it(app, auth_client, orphan, monkeypatch,
                                                              route, reason):
    from tests.test_revocation_external_crl_ca import _crl, _seconds_ago, _upload
    o = orphan
    r = _upload(auth_client, o['p']['id'], _crl(o['p_key'], o['p_cert'], entries=[
        (o['x_cert'].serial_number, _seconds_ago(1), getattr(x509.ReasonFlags, reason), None)]))
    assert r.status_code == 200, r.data[:300]
    assert _profile(o['session']) == 200, 'I hangs under no CA UCM holds yet'
    _import_new_ca(app, auth_client, monkeypatch, route, o['x_cert'])
    assert app.test_client().get('/api/v2/account/profile', environ_overrides={
        'peercert': o['held']['der']}).status_code == 401
    assert _profile(o['session']) == 401
    assert _profile(o['password']) == 200
    assert _closure_audited(app, o['held']) == 1
    assert _closure_reason(app, o['held']).endswith('was imported into a revoked or held chain')


def test_a_new_ca_imported_active_closes_nothing(app, auth_client, orphan):
    _import_new_ca(app, auth_client, None, '/api/v2/cas/import', orphan['x_cert'])
    assert _profile(orphan['session']) == 200


def test_a_parent_confirmed_by_hand_that_is_revoked_closes_the_sessions(app, auth_client, create_cert,
                                                                        enrol, mtls_on):
    """A child whose GOST root cannot check its signature, its issuer DN differing only by case, hangs
    under no CA until its parent is confirmed by hand; once linked under that revoked root, its certificates' sessions end."""
    from cryptography.hazmat.primitives.asymmetric import rsa
    from tests.test_ca_parent_confirmation import _confirm, _gost_pem, _import
    from tests.test_revocation_external_crl_ca import _key_pem
    tag, ski, child_key = uuid.uuid4().hex[:8], uuid.uuid4().bytes, rsa.generate_private_key(65537, 2048)
    root = _import(auth_client, _gost_pem(f'CaRev Gost Root {tag}', serial=uuid.uuid4().int >> 66, ski=ski))
    child = _import(auth_client, _gost_pem(f'CaRev Gost Child {tag}', issuer_cn=f'CAREV GOST ROOT {tag}',
                                           serial=uuid.uuid4().int >> 66, aki=ski, key=child_key)
                    + _key_pem(child_key), import_key='true')
    with app.app_context():
        db.session.get(CA, root['id']).revoked = True
        db.session.commit()
    held = enrol(create_cert(cn=f'carev-gost-{tag}.example.test', ca_id=child['id'])['id'])
    session, password = _certificate_session(app, held), _password_session(app, held)
    assert _profile(session) == 200
    r = _confirm(auth_client, child['id'], root['id'])
    assert r.status_code == 200, r.data[:400]
    assert _profile(session) == 401
    assert _profile(password) == 200
    assert _closure_audited(app, held) == 1
    assert _closure_reason(app, held).endswith(
        f"was linked by hand under {root['descr']} into a revoked or held chain")


def test_the_audit_names_only_the_certificates_whose_session_closed(app, auth_client, create_ca, create_cert,
                                                                    enrol, mtls_on):
    tag = uuid.uuid4().hex[:6]
    sub = _intermediate(auth_client, create_ca(cn=f'CaRev Audit Root {tag}'), f'CaRev Audit Sub {tag}')
    idle = enrol(create_cert(cn=f'carev-idle-{tag}.example.test', ca_id=sub['id'])['id'])
    active = enrol(create_cert(cn=f'carev-active-{tag}.example.test', ca_id=sub['id'])['id'])
    session = _certificate_session(app, active)
    r = auth_client.post(f"/api/v2/cas/{sub['id']}/revoke",
                         data=json.dumps({'reason': 'superseded'}), content_type='application/json')
    assert r.status_code == 200, r.data
    assert _profile(session) == 401
    with app.app_context():
        entry = AuditLog.query.filter(AuditLog.action == 'session_revoke',
                                      AuditLog.details.like(f"%{active['username']} (serial%")).one()
        assert entry.resource_name == active['username']
        assert idle['username'] not in entry.details


def test_an_unreadable_stored_certificate_skips_only_its_enrolment(app, auth_client, world):
    from utils.serial_format import canonical_serial
    serial = x509.load_der_x509_certificate(world['held']['sibling']['der']).serial_number
    with app.app_context():
        row = Certificate.query.filter_by(serial_number=canonical_serial(serial)).one()
        row.crt = 'abc'  # not base64: decoding it raises
        db.session.commit()
    r = auth_client.post(f"/api/v2/cas/{world['sub']['id']}/revoke",
                         data=json.dumps({'reason': 'superseded'}), content_type='application/json')
    assert r.status_code == 200, r.data
    s = world['sessions']
    assert _profile(s['sub']) == 401
    assert _profile(s['sub2']) == 401
    assert _profile(s['password']) == 200
    assert _closure_audited(app, world['held']['sub']) == 1


def test_an_unreadable_state_before_keeps_the_caller_s_transaction(app, create_ca, monkeypatch):
    """On PostgreSQL a failed read aborts the transaction it ran in: it runs in a savepoint, so the
    caller's pending change still commits."""
    from sqlalchemy import text
    from auth.certificate_sessions import blocked_before
    ca_id = create_ca(cn=f'CaRev Nested {uuid.uuid4().hex[:6]}')['id']
    note = f'kept {uuid.uuid4().hex[:6]}'

    def broken(self):
        db.session.execute(text('SELECT no_such_column FROM no_such_table'))
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        ca.description = note
        monkeypatch.setattr(CA, 'chain_block', broken)
        assert blocked_before(ca) is False
        db.session.commit()
        db.session.expire_all()
        assert db.session.get(CA, ca_id).description == note


def test_reading_the_state_before_flushes_nothing_of_the_caller(app, create_ca):
    """blocked_before runs between a change and its commit: the change stays pending, so a flush-time
    guard (lock_parents_on_flush) still fires at the caller's commit, not inside the read."""
    from sqlalchemy import inspect
    from auth.certificate_sessions import blocked_before
    ca_id = create_ca(cn=f'CaRev Pending {uuid.uuid4().hex[:6]}')['id']
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        ca.description = f'pending {uuid.uuid4().hex[:6]}'
        assert blocked_before(ca) is False
        assert ca in db.session.dirty
        assert inspect(ca).attrs.description.history.has_changes()
        db.session.rollback()


def test_new_cas_are_read_by_id_inside_the_guard(app, world, monkeypatch):
    """close_under_new_cas takes ids read after the commit: a row gone or a failed read skips that id only."""
    from auth.certificate_sessions import close_under_new_cas
    with app.app_context():
        db.session.get(CA, world['sub']['id']).revoked = True
        db.session.commit()
        real_get = db.session.get

        def get(model, ident, *a, **kw):
            if ident == -1:
                raise RuntimeError('read failed')
            return real_get(model, ident, *a, **kw)
        monkeypatch.setattr(db.session, 'get', get)
        close_under_new_cas([-1, None, 2 ** 31 - 1, world['sub']['id']], username='import')
    _closed_under_sub(app, world)

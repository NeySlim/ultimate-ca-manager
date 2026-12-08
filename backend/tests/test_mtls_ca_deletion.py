"""Deleting a CA withdraws the mTLS enrolments of the certificates it issued (#490): by the
cascade and by the plain DELETE, valid or revoked before, with or without a stored PEM; and a
certificate whose enrolled issuer is gone from UCM signs no one in (RFC 5280 §6.3)."""
import base64
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import AuditLog, CA, Certificate, User, db
from models.auth_certificate import AuthCertificate
from tests.test_ca_tree_deletion import CAS, _intermediate, tree  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def mtls_on(monkeypatch):
    from services.mtls_auth_service import MTLSAuthService
    monkeypatch.setattr(MTLSAuthService, 'is_mtls_enabled', staticmethod(lambda: True))


@pytest.fixture
def enrol(app):
    """enrol(cert_id, pem=True, user_id=None): a user (new unless given) enrolled with that
    certificate; returns {'user_id', 'username', 'enrolment_id', 'der'}."""
    made = []

    def _enrol(cert_id, pem=True, user_id=None):
        with app.app_context():
            if user_id is None:
                name = f'casdel-{uuid.uuid4().hex[:8]}'
                user = User(username=name, email=f'{name}@example.test', role='viewer')
                user.set_password('CaDelete-Passw0rd!')
                db.session.add(user)
                db.session.flush()
                made.append(user.id)
            else:
                user = db.session.get(User, user_id)
            row = db.session.get(Certificate, cert_id)
            parsed = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
            enrolment = AuthCertificate(
                user_id=user.id, cert_serial=row.serial_number, cert_subject=row.subject,
                cert_issuer=row.issuer, cert_fingerprint='', name=f'enrolment of {row.id}', enabled=True,
                cert_pem=parsed.public_bytes(serialization.Encoding.PEM) if pem else None)
            db.session.add(enrolment)
            db.session.commit()
            return {'user_id': user.id, 'username': user.username, 'enrolment_id': enrolment.id,
                    'der': parsed.public_bytes(serialization.Encoding.DER)}
    yield _enrol
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.user_id.in_(made)).delete(synchronize_session=False)
        User.query.filter(User.id.in_(made)).delete(synchronize_session=False)
        db.session.commit()


def _presented(app, held):
    """The certificate presented alone, on a fresh client: the status of a request."""
    return app.test_client().get('/api/v2/account/profile',
                                 environ_overrides={'peercert': held['der']}).status_code


def _session(app, held):
    client = app.test_client()
    assert client.get('/api/v2/account/profile', environ_overrides={'peercert': held['der']}).status_code == 200
    return client


def _gone(app, held):
    with app.app_context():
        return db.session.get(AuthCertificate, held['enrolment_id']) is None


def _revoke(client, cert_id):
    r = client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'keyCompromise'})
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('pem', [True, False], ids=['pem', 'no-pem'])
def test_the_cascade_withdraws_the_enrolment_of_a_valid_certificate(app, auth_client, tree, enrol, mtls_on, pem):
    held = enrol(tree['certs'][3], pem=pem)  # issued by the leaf CA
    session = _session(app, held)
    preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
    assert preview['mtls_enrolments'] == 1
    assert preview['mtls_accounts'] == [held['username']]
    assert preview['includes_own_enrolment'] is False
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['mtls_enrolments'] == 1
    assert _gone(app, held)
    assert session.get('/api/v2/account/profile').status_code == 401
    assert _presented(app, held) == 401
    with app.app_context():
        # Same resource_type as the removal of one enrolment by its route
        assert AuditLog.query.filter(AuditLog.action == 'mtls_cert_delete', AuditLog.resource_type == 'certificate',
                                     AuditLog.resource_id == str(held['enrolment_id'])).count() == 1


@pytest.mark.parametrize('pem', [True, False], ids=['pem', 'no-pem'])
def test_the_cascade_withdraws_the_enrolment_of_a_certificate_revoked_before(app, auth_client, tree, enrol,
                                                                             mtls_on, pem):
    held = enrol(tree['certs'][2], pem=pem)  # issued by the sub-CA
    _revoke(auth_client, tree['certs'][2])
    assert _presented(app, held) == 401
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert _gone(app, held)
    assert _presented(app, held) == 401


@pytest.mark.parametrize('pem', [True, False], ids=['pem', 'no-pem'])
def test_the_plain_delete_withdraws_the_enrolment(app, auth_client, create_ca, create_cert, enrol, mtls_on, pem):
    ca = create_ca(cn=f'CaDel mTLS {uuid.uuid4().hex[:6]}')
    cert = create_cert(cn=f'casdel-{uuid.uuid4().hex[:6]}.example.test', ca_id=ca['id'])
    held = enrol(cert['id'], pem=pem)
    _revoke(auth_client, cert['id'])
    assert auth_client.delete(f"/api/v2/certificates/{cert['id']}").status_code in (200, 204)
    assert _presented(app, held) == 401
    r = auth_client.delete(f"{CAS}/{ca['id']}")
    assert r.status_code == 204, r.data
    assert _gone(app, held)
    assert _presented(app, held) == 401


def test_an_enrolment_whose_issuer_is_gone_signs_no_one_in(app, auth_client, create_ca, create_cert, enrol,
                                                           mtls_on, monkeypatch):
    """The issuer is unknown, so is the status: refused, never taken for not revoked."""
    import services.mtls_enrollment as enrolment_service
    ca = create_ca(cn=f'CaDel orphan {uuid.uuid4().hex[:6]}')
    cert = create_cert(cn=f'orphan-{uuid.uuid4().hex[:6]}.example.test', ca_id=ca['id'])
    held = enrol(cert['id'])
    assert _presented(app, held) == 200
    _revoke(auth_client, cert['id'])
    assert auth_client.delete(f"/api/v2/certificates/{cert['id']}").status_code in (200, 204)
    # An enrolment left behind by an older version: the deletion does not withdraw it here
    monkeypatch.setattr(enrolment_service, 'enrolments_issued_by', lambda cas: [])
    assert auth_client.delete(f"{CAS}/{ca['id']}").status_code == 204
    assert not _gone(app, held)
    assert _presented(app, held) == 401


def test_the_preview_says_when_the_callers_own_enrolment_goes(app, auth_client, tree, enrol, mtls_on):
    with app.app_context():
        admin_id = User.query.filter_by(username='admin').first().id
    enrol(tree['certs'][0], user_id=admin_id)
    try:
        preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
        assert preview['includes_own_enrolment'] is True
    finally:
        with app.app_context():
            AuthCertificate.query.filter_by(user_id=admin_id, name=f"enrolment of {tree['certs'][0]}").delete()
            db.session.commit()


def test_the_accounts_are_named_only_to_a_reader_of_users(app, tree, enrol, mtls_on):
    from tests.ca_scope_support import World
    enrol(tree['certs'][0])
    world = World(app)
    user = world.user(custom_role=world.role(permissions=['delete:cas', 'delete:certificates', 'read:cas']))
    client = world.login(user)[0]
    try:
        preview = client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
        assert preview['mtls_enrolments'] == 1
        assert 'mtls_accounts' not in preview
    finally:
        world.clean()


def test_a_revoked_certificate_is_refused_once_its_ca_is_recreated_under_the_same_name(
        app, auth_client, create_ca, create_cert, enrol, mtls_on, monkeypatch):
    """A new CA of the same name signed nothing of this certificate: the name never stands
    for the issuer of a certificate that can be read."""
    import services.mtls_enrollment as enrolment_service
    cn = f'CaDel twin name {uuid.uuid4().hex[:6]}'
    ca = create_ca(cn=cn)
    cert = create_cert(cn=f'twin-{uuid.uuid4().hex[:6]}.example.test', ca_id=ca['id'])
    held = enrol(cert['id'])
    _revoke(auth_client, cert['id'])
    assert auth_client.delete(f"/api/v2/certificates/{cert['id']}").status_code in (200, 204)
    monkeypatch.setattr(enrolment_service, 'enrolments_issued_by', lambda cas: [])
    assert auth_client.delete(f"{CAS}/{ca['id']}").status_code == 204
    create_ca(cn=cn)
    assert not _gone(app, held)
    assert _presented(app, held) == 401

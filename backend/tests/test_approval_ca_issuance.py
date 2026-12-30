"""A CA certificate signed by a CA of the instance is an issuance of that CA: an intermediate created here
and a cross-certificate wait for the same approval as a certificate, and what is signed is what was read."""
import base64
import hashlib
from unittest.mock import MagicMock, patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, AuditLog, db
from models.ca_cross_certificate import CACrossCertificate
from models.policy import ApprovalRequest, CertificatePolicy
from tests.ca_scope_support import world  # noqa: F401 - a fixture
from tests.test_approval_on_sign_and_renew import _operator, _policy
from tests.test_certificate_one_name import _tag
from tests.test_cross_sign import _spki, _world
from tests.test_hsm_key_name_taken import _Fake, hsm_provider  # noqa: F401 - a fixture

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture
def operator(app, create_user):
    return _operator(app, create_user)


@pytest.fixture
def held(app, create_ca):
    ca = create_ca(cn=f'Held {_tag()} Root', pathLength=2)
    policy_id = _policy(app, ca['id'], f'ca-held-{_tag()}')
    yield ca
    with app.app_context():
        db.session.rollback()
        ApprovalRequest.query.filter_by(ca_id=ca['id']).delete()
        CertificatePolicy.query.filter_by(id=policy_id).delete()
        db.session.commit()


def _sub(client, parent, **over):
    return client.post('/api/v2/cas', json={
        'type': 'intermediate', 'parentCAId': parent['id'], 'commonName': f'Sub {_tag()} CA', 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'ECDSA', 'keySize': 'P-256', 'validityYears': 2, **over})


def _cas(app):
    with app.app_context():
        return CA.query.count()


def _held(r):
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert data['approval_required'] is True, data
    return data['approval_id']


def _read(client, approval_id):
    r = client.get(f'/api/v2/approvals/{approval_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _approve(client, approval_id, **body):
    r = client.post(f'/api/v2/approvals/{approval_id}/approve', json=body)
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _certificate(app, ca_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))


# --- an intermediate created under a CA of the instance

def test_an_intermediate_waits_and_is_created_as_it_was_read(app, auth_client, operator, held):
    before = _cas(app)
    r = _sub(operator, held, pathLength=1, nameConstraintsPermitted=[{'type': 'dns', 'value': 'corp.test'}],
             approval_comment='for the factory')
    approval_id = _held(r)
    assert _cas(app) == before  # nothing half created
    row = _read(auth_client, approval_id)
    summary, terms = row['request_summary'], row['request_summary']['terms']
    assert (row['request_type'], row['requester_comment']) == ('ca_creation', 'for the factory')
    assert (terms['kind'], terms['cert_type'], terms['path_length']) == ('ca', 'intermediate_ca', 1)
    assert terms['name_constraints'] == {'permitted': ['DNS:corp.test'], 'excluded': []}
    assert terms['issuer'] == _certificate(app, held['id']).subject.rfc4514_string()
    assert terms['validity_seconds'] == 730 * 86400 and terms['key_type'] == 'EC-P256'
    assert (summary['key_origin'], terms['public_key']) == ('generated', None)
    done = _approve(auth_client, approval_id, terms_digest=terms['digest'])
    assert done['status'] == 'approved' and done['certificate_issued'] is True, done
    certificate = _certificate(app, done['certificate']['ca_id'])
    assert certificate.subject.rfc4514_string() == terms['subject']
    assert certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length == 1
    assert certificate.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees == [
        x509.DNSName('corp.test')]
    with app.app_context():
        ca = db.session.get(CA, done['certificate']['ca_id'])
        requester = db.session.get(ApprovalRequest, approval_id).requester_username
        assert (ca.caref, ca.created_by) == (held['refid'], requester)
        entry = AuditLog.query.filter_by(action='ca_created', resource_id=str(ca.id)).one()
        assert entry.username == requester and ca.serial_number in entry.details
        assert f'CA: {held["id"]} ' in entry.details
        assert f'approval #{approval_id}, requested by {requester}, approved by admin' in entry.details


def test_a_rejected_intermediate_never_exists(app, auth_client, operator, held):
    before = _cas(app)
    approval_id = _held(_sub(operator, held))
    assert auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'no'}).status_code == 200
    assert _cas(app) == before


def test_a_root_and_an_administrator_are_not_held(app, auth_client, operator, held, create_ca):
    every = _policy(app, None, f'every-{_tag()}')
    try:
        r = operator.post('/api/v2/cas', json={'type': 'root', 'commonName': f'Own {_tag()} Root', 'organization': 'T',
                                               'country': 'US', 'keyAlgo': 'ECDSA', 'keySize': 'P-256'})
        assert r.status_code == 201, r.data  # a root signs itself: no issuer's policy holds it
        _held(_sub(operator, r.get_json()['data']))
        assert _sub(auth_client, held).status_code == 201
    finally:
        with app.app_context():
            ApprovalRequest.query.filter_by(policy_id=every).delete()
            CertificatePolicy.query.filter_by(id=every).delete()
            db.session.commit()


def test_what_could_never_be_signed_is_refused_at_once(app, operator, held, auth_client):
    below = _sub(auth_client, held, pathLength=0).get_json()['data']
    pid = _policy(app, below['id'], f'below-{_tag()}')
    r = _sub(operator, below)
    assert r.status_code == 400 and 'path' in r.get_json()['detail'].lower(), r.data
    with app.app_context():
        assert ApprovalRequest.query.filter_by(policy_id=pid).count() == 0


def test_a_policy_changed_since_is_told_before_anything_is_signed(app, auth_client, operator, held):
    before = _cas(app)
    approval_id = _held(_sub(operator, held))
    digest = _read(auth_client, approval_id)['request_summary']['terms']['digest']
    with app.app_context():
        ca = db.session.get(CA, held['id'])
        ca.cps_enabled, ca.cps_uri = True, 'https://pki.test/cps'
        request = db.session.get(ApprovalRequest, approval_id)
        import json
        data = json.loads(request.request_data)
        data['options']['path_length'] = 0
        request.request_data = json.dumps(data)
        db.session.commit()
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'terms_digest': digest})
    assert r.status_code == 409 and r.get_json()['type'].endswith('approval-terms-changed'), r.data
    assert _cas(app) == before


def test_the_decision_signs_nothing_else_than_what_was_read(app, auth_client, operator, held):
    from services.ca import ca_approval
    from utils import signature_watch
    before, create = _cas(app), ca_approval._create

    def deeper(parent, options, username, **kwargs):
        return create(parent, options if signature_watch.rehearsing() else {**options, 'path_length': 1}, username, **kwargs)
    approval_id = _held(_sub(operator, held, pathLength=0))
    with patch.object(ca_approval, '_create', deeper):
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={})
    assert r.status_code == 409 and r.get_json()['type'].endswith('approval-terms-changed'), r.data
    assert _cas(app) == before and _read(auth_client, approval_id)['status'] == 'pending'


def test_the_parent_deleted_or_the_right_lost_closes_the_request(app, auth_client, create_user, held):
    user = create_user(username=f'ca-{_tag()}', role='operator', email=f'{_tag()}@ca.test')
    client = app.test_client()
    client.post('/api/v2/auth/login', json={'username': user['username'], 'password': 'TestPass123!'})
    approval_id = _held(_sub(client, held))
    assert auth_client.put(f"/api/v2/users/{user['id']}", json={'role': 'viewer'}).status_code == 200
    before = _cas(app)
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={}).get_json()['data']
    assert r['status'] == 'rejected' and 'write:cas' in r['issue_error'] and _cas(app) == before


def _hsm(provider_id, label):
    return {'hsm_provider_id': provider_id, 'hsm_key_label': label, 'hsm_key_algorithm': 'EC-P256'}


def _signing():
    """A module that signs: a new intermediate CA is made only on a key that does."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    fake = _Fake()
    fake.sign = lambda _identifier, data, _algorithm=None, hash_algorithm=None: fake.key.sign(
        data, ec.ECDSA(getattr(hashes, hash_algorithm.upper())()))
    return fake


def test_a_new_hsm_key_is_made_at_the_decision_only(app, auth_client, operator, held, hsm_provider):  # noqa: F811
    fake, label = _signing(), f'sub-{_tag()}'
    made = []
    generate = fake.generate_key
    fake.generate_key = lambda *a, **k: made.append(1) or generate(*a, **k)
    from models.hsm import HsmKey, HsmProvider
    with patch('services.hsm.HsmService._get_provider_instance', return_value=fake):
        approval_id = _held(_sub(operator, held, **_hsm(hsm_provider, label)))
        summary = _read(auth_client, approval_id)['request_summary']
        with app.app_context():
            name = db.session.get(HsmProvider, hsm_provider).name
        assert summary['key_origin'] == 'hsm' and summary['hsm'] == {'provider': name, 'key': label}
        assert summary['terms']['key_type'] == 'EC-P256' and made == []
        done = _approve(auth_client, approval_id)
    assert done['certificate_issued'] is True and made == [1] and fake.deleted == [], done
    ca_id = done['certificate']['ca_id']
    assert _spki(_certificate(app, ca_id)) == fake.key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    with app.app_context():
        assert db.session.get(HsmKey, db.session.get(CA, ca_id).hsm_key_id).label == label
    assert auth_client.delete(f'/api/v2/cas/{ca_id}').status_code in (200, 204)


@pytest.mark.parametrize('failure', ['signature', 'storage'])
def test_a_failed_approved_creation_leaves_no_key_and_a_pending_request(
        app, auth_client, operator, held, hsm_provider, failure):  # noqa: F811
    from models.hsm import HsmKey
    from services.trust_store import TrustStoreService
    fake, label = _signing(), f'lost-{_tag()}'
    real_commit = db.session.commit

    def refuse_the_ca():
        if any(isinstance(row, CA) for row in db.session.new):
            raise RuntimeError('database gone')
        real_commit()
    with patch('services.hsm.HsmService._get_provider_instance', return_value=fake):
        approval_id = _held(_sub(operator, held, **_hsm(hsm_provider, label)))
        before = _cas(app)
        broken = (patch.object(db.session, 'commit', side_effect=refuse_the_ca) if failure == 'storage' else
                  patch.object(TrustStoreService, 'create_ca_certificate', side_effect=_fails_when_signing()))
        with broken:
            r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={})
    assert r.get_json()['data'].get('certificate_issued') is not True, r.data
    assert fake.deleted == [label] and _cas(app) == before
    with app.app_context():
        assert HsmKey.query.filter_by(provider_id=hsm_provider).count() == 0
        row = db.session.get(ApprovalRequest, approval_id)
        assert (row.status, row.get_approvals()) == ('pending', [])


@pytest.mark.parametrize('audit', ['works', 'fails'])
def test_a_new_key_the_module_would_not_delete_is_told_once(app, auth_client, operator, held, hsm_provider, audit):  # noqa: F811
    from services.audit_service import AuditService
    from services.hsm.base_provider import HsmOperationError
    from services.trust_store import TrustStoreService
    fake, label = _signing(), f'kept-{_tag()}'
    fake.delete_key = MagicMock(side_effect=HsmOperationError('not allowed'))
    log = AuditService.log_action

    def refuse(*args, **kwargs):
        if kwargs.get('action') == 'hsm_key_deleted':
            raise RuntimeError('no audit')
        return log(*args, **kwargs)
    with patch('services.hsm.HsmService._get_provider_instance', return_value=fake):
        approval_id = _held(_sub(operator, held, **_hsm(hsm_provider, label)))
        with patch.object(TrustStoreService, 'create_ca_certificate', side_effect=_fails_when_signing()), \
                patch.object(AuditService, 'log_action', side_effect=refuse if audit == 'fails' else log):
            done = _approve(auth_client, approval_id)
    assert done['certificate_issued'] is False and fake.delete_key.call_count == 1, done
    with app.app_context():
        entries = AuditLog.query.filter_by(action='hsm_key_deleted', resource_name=label).all()
        assert [e.success for e in entries] == ([False] if audit == 'works' else [])
        assert all('not allowed' in e.details for e in entries)
        assert db.session.get(ApprovalRequest, approval_id).status == 'pending'


def test_an_approved_creation_whose_files_are_not_written_is_carried_out(app, auth_client, operator, held):
    """The files mirror the row: the disk full after the commit takes nothing back from the decision."""
    from services.ca import ca_creation
    from services.file_regen_service import reconcile_files
    from services.webhook_service import emit_ca_created
    from utils.file_naming import ca_cert_path
    approval_id = _held(_sub(operator, held))

    def full(ca, cert_pem, _key_pem=None):
        ca_cert_path(ca).write_bytes(cert_pem[:20])
        raise OSError(28, 'No space left on device')
    with patch.object(ca_creation, 'save_ca_files', side_effect=full), \
            patch('services.webhook_service.emit_ca_created', side_effect=emit_ca_created) as told:
        done = _approve(auth_client, approval_id)
    assert done['certificate_issued'] is True and done['status'] == 'approved', done
    told.assert_called_once()
    with app.app_context():
        ca = db.session.get(CA, done['certificate']['ca_id'])
        assert not ca_cert_path(ca).exists()
        reconcile_files()
        assert ca_cert_path(ca).read_bytes() == base64.b64decode(ca.crt)


def _fails_when_signing():
    from services.trust_store import TrustStoreService
    from utils import signature_watch
    real = TrustStoreService.create_ca_certificate

    def create(*args, **kwargs):
        if not signature_watch.rehearsing():
            raise RuntimeError('the device went away')
        return real(*args, **kwargs)
    return create


# --- a cross-certificate

@pytest.fixture
def cross(app):
    """(signing CA, CA whose key is outside UCM) held by an approval policy on the first."""
    pki, a, b = _world(app)
    policy_id = _policy(app, a, f'cross-held-{_tag()}')
    yield pki, a, b
    with app.app_context():
        db.session.rollback()
        ApprovalRequest.query.filter_by(ca_id=a).delete()
        CertificatePolicy.query.filter_by(id=policy_id).delete()
        db.session.commit()


def _cross(client, a, b, **over):
    return client.post(f'/api/v2/cas/{a}/cross-sign', json={'subject_ca_id': b, 'validity_days': 90, **over})


def test_a_cross_certificate_waits_and_is_signed_as_it_was_read(app, auth_client, operator, cross):
    pki, a, b = cross
    approval_id = _held(_cross(operator, a, b, path_length=1))
    with app.app_context():
        assert CACrossCertificate.query.filter_by(ca_id=b).count() == 0
    summary = _read(auth_client, approval_id)['request_summary']
    terms = summary['terms']
    assert (terms['kind'], terms['path_length'], summary['key_origin']) == ('ca', 1, 'outside')
    assert terms['public_key'] == hashlib.sha256(_spki(pki.root_b)).hexdigest()
    assert terms['subject'] == pki.root_b.subject.rfc4514_string()
    assert summary['description'] == pki.name_b
    done = _approve(auth_client, approval_id, terms_digest=terms['digest'])
    assert done['certificate_issued'] is True, done
    with app.app_context():
        row = CACrossCertificate.query.filter_by(ca_id=b).one()
        requester = db.session.get(ApprovalRequest, approval_id).requester_username
        assert row.created_by == requester and row.serial_number == done['certificate']['serial_number']
        entry = AuditLog.query.filter_by(action='ca_cross_certificate_issued', resource_id=str(b)).one()
        assert f'approval #{approval_id}, requested by {requester}, approved by admin' in entry.details


def test_the_name_given_to_the_ca_to_certify_is_for_who_may_read_it(app, auth_client, operator, cross, world):  # noqa: F811
    """Its subject is in the certificate to sign: the approver reads it, whatever CA it may read."""
    pki, a, b = cross
    approval_id = _held(_cross(operator, a, b))
    role = world.role(scoped=['read:approvals', 'write:approvals', 'read:cas'], ca_ids=[a])
    limited, _ = world.login(world.user(custom_role=role))
    summary = _read(limited, approval_id)['request_summary']
    assert (summary['description'], summary['target_ca_id']) == (None, None)
    assert summary['terms']['subject'] == pki.root_b.subject.rfc4514_string()
    [listed] = [r for r in limited.get('/api/v2/approvals').get_json()['data'] if r['id'] == approval_id]
    assert listed['request_summary']['target_ca_id'] is None
    done = _approve(limited, approval_id)
    assert (done['request_summary']['description'], done['certificate']['ca_id']) == (None, None)
    whole = _read(auth_client, approval_id)['request_summary']
    assert (whole['description'], whole['target_ca_id']) == (pki.name_b, b)


def test_an_administrator_still_cross_signs_directly(auth_client, cross):
    _pki, a, b = cross
    assert _cross(auth_client, a, b).status_code == 201


def test_a_cross_certificate_that_could_not_be_signed_is_refused_at_once(app, operator, cross):
    _pki, a, _b = cross
    r = _cross(operator, a, a)
    assert r.status_code == 400, r.data
    with app.app_context():
        assert ApprovalRequest.query.filter_by(ca_id=a).count() == 0


def test_deleting_either_ca_closes_the_request(app, auth_client, operator, cross):
    _pki, a, b = cross
    approval_id = _held(_cross(operator, a, b))
    with app.app_context():
        from services.approval_gate import close_requests_of_deleted_ca
        assert [r.id for r in close_requests_of_deleted_ca(db.session.get(CA, b), 'admin')] == [approval_id]
        db.session.rollback()
        assert [r.id for r in close_requests_of_deleted_ca(db.session.get(CA, a), 'admin')] == [approval_id]
        db.session.rollback()


def test_an_approver_of_another_ca_does_not_decide(app, operator, cross):
    """The request belongs to the CA that signs, as any issuance."""
    _pki, a, b = cross
    approval_id = _held(_cross(operator, a, b))
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).ca_id == a

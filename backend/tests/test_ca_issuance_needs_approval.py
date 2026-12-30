"""A CA certificate signed by a CA of the instance is an issuance of that CA: where one of its policies
requires approval, only an administrator creates an intermediate CA under it or has it cross-sign.
Every path that makes a CA certificate is here, with those that sign nothing."""
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID

from auth.unified import AuthManager
from models import CA, Certificate, User, db
from models.api_key import APIKey
from models.ca_cross_certificate import CACrossCertificate
from models.hsm import HsmKey, HsmProvider
from models.policy import ApprovalRequest, CertificatePolicy
from tests.fixtures.cross_pki import key_pem, make_cert, new_key, pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


class _World:
    """A root whose issuances wait for approval, and an operator."""

    def __init__(self, app, root, operator, user_id, policy_id):
        self.app, self.root, self.operator = app, root, operator
        self.user_id, self.policy_id, self.tag = user_id, policy_id, uuid.uuid4().hex[:8]

    def change(self, **fields):
        with self.app.app_context():
            CertificatePolicy.query.filter_by(id=self.policy_id).update(fields)
            db.session.commit()

    def name(self, what='Sub'):
        return f'{what} {self.tag}'

    def create(self, client=None, **fields):
        return (client or self.operator).post('/api/v2/cas', json={
            'type': 'intermediate', 'parentCAId': self.root['id'], 'commonName': self.name(), 'keyAlgo': 'EC',
            'keySize': 'prime256v1', 'validityYears': 2, **fields})

    def import_ca(self, cert, key=None, **fields):
        return self.operator.post('/api/v2/cas/import', data={
            'pem_content': pem(cert) + (key_pem(key) if key else ''), 'name': self.name('Imported'),
            'import_key': 'true' if key else 'false', **fields})

    def subject(self):
        """A root of another key, imported by the operator."""
        key = new_key()
        r = self.import_ca(make_cert(self.name('Other'), key, days=900))
        assert r.status_code == 201, r.data
        return r.get_json()['data']['id'], key

    def cross_sign(self, subject_id, client=None):
        return (client or self.operator).post(f"/api/v2/cas/{self.root['id']}/cross-sign",
                                              json={'subject_ca_id': subject_id, 'validity_days': 200})

    def made(self, what='Sub'):
        with self.app.app_context():
            return CA.query.filter(CA.subject.contains(self.name(what))).count()

    def crosses(self, subject_id):
        with self.app.app_context():
            return CACrossCertificate.query.filter_by(ca_id=subject_id).count()

    def policy_name(self):
        with self.app.app_context():
            return db.session.get(CertificatePolicy, self.policy_id).name

    def refused(self, r):
        assert r.status_code == 403, (r.status_code, r.data)
        message = r.get_json()['message']
        assert f'"{self.policy_name()}" requires approval' in message and 'administrator' in message, message


@pytest.fixture
def world(app, auth_client, create_ca, create_user):
    tag = uuid.uuid4().hex[:8]
    root = create_ca(cn=f'Held Root {tag}')
    user = create_user(username=f'held-{tag}', role='operator', email=f'{tag}@held.test')
    operator = app.test_client()
    r = operator.post('/api/v2/auth/login', json={'username': user['username'], 'password': 'TestPass123!'})
    assert r.status_code == 200, r.data
    with app.app_context():
        policy = CertificatePolicy(name=f'held-{tag}', ca_id=root['id'], requires_approval=True, min_approvers=1,
                                   is_active=True, priority=1)
        policy.set_rules({})
        policy.set_operations(['issuance'])
        db.session.add(policy)
        db.session.commit()
        policy_id = policy.id
    yield _World(app, root, operator, user['id'], policy_id)
    with app.app_context():
        ApprovalRequest.query.filter_by(policy_id=policy_id).delete()
        CertificatePolicy.query.filter_by(id=policy_id).delete()
        APIKey.query.filter(APIKey.name.like('held-%')).delete(synchronize_session=False)
        db.session.commit()
    assert auth_client.delete(f"/api/v2/users/{user['id']}").status_code in (200, 204)


class _KeyClient:
    def __init__(self, app, key):
        self._client, self._headers = app.test_client(), {'X-API-Key': key}

    def post(self, path, json):
        return self._client.post(path, json=json, headers=self._headers)


def _api_key(app, user_id):
    with app.app_context():
        return _KeyClient(app, AuthManager().create_api_key(
            user_id, f'held-{uuid.uuid4().hex[:6]}', ['read:cas', 'write:cas'])['key'])


# --- an intermediate CA created here

def test_an_intermediate_ca_is_refused_and_nothing_is_made(app, world):
    with app.app_context():
        serial = db.session.get(CA, world.root['id']).serial
    world.refused(world.create())
    assert world.made() == 0
    with app.app_context():
        assert db.session.get(CA, world.root['id']).serial == serial
        assert ApprovalRequest.query.filter_by(policy_id=world.policy_id).count() == 0


def test_a_policy_on_every_ca_holds_it_too(world):
    world.change(ca_id=None)
    world.refused(world.create())


def test_an_administrator_still_creates_it(auth_client, world):
    r = world.create(auth_client)
    assert r.status_code == 201, r.data


def test_an_api_key_is_judged_as_its_account(app, world):
    world.refused(world.create(_api_key(app, world.user_id)))
    with app.app_context():
        admin_id = User.query.filter_by(username='admin').one().id
    r = world.create(_api_key(app, admin_id))
    assert r.status_code == 201, r.data


@pytest.fixture
def hsm_key(app, monkeypatch):
    """A provider with a key; every key asked of the provider is noted, none is made."""
    from services.hsm import HsmService
    asked = []

    def generate(*args, **kwargs):
        asked.append(kwargs)
        raise ValueError('no key is made here')
    monkeypatch.setattr(HsmService, 'generate_key', generate)
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        provider = HsmProvider(name=f'held-{tag}', type='pkcs11', config='{}')
        db.session.add(provider)
        db.session.flush()
        key = HsmKey(provider_id=provider.id, key_identifier=tag, label=f'held-{tag}', algorithm='EC-P256',
                     key_type='asymmetric', purpose='signing')
        db.session.add(key)
        db.session.commit()
        provider_id, key_id = provider.id, key.id
    yield provider_id, key_id, asked
    with app.app_context():
        HsmKey.query.filter_by(id=key_id).delete()
        HsmProvider.query.filter_by(id=provider_id).delete()
        db.session.commit()


def test_a_key_of_the_hsm_changes_nothing_and_none_is_generated(world, hsm_key):
    provider_id, key_id, asked = hsm_key
    world.refused(world.create(hsm_key_id=key_id))
    world.refused(world.create(hsm_provider_id=provider_id, hsm_key_label=world.name('key'),
                               hsm_key_algorithm='EC-P256'))
    assert asked == [] and world.made() == 0


# --- the scope is the one of the certificates

@pytest.mark.parametrize('fields', [
    {'is_active': False}, {'requires_approval': False}, {'operations': json.dumps(['renewal', 'revocation'])},
    {'rules': json.dumps({'san_restrictions': {'dns_pattern': '*.elsewhere.test'}})}])
def test_a_policy_that_holds_no_such_certificate_holds_no_ca(world, fields):
    world.change(**fields)
    r = world.create()
    assert r.status_code == 201, r.data
    subject_id, _key = world.subject()
    assert world.cross_sign(subject_id).status_code == 201


def test_a_policy_of_another_ca_or_of_a_template_holds_no_ca(app, world, create_ca):
    from models import CertificateTemplate
    world.change(ca_id=create_ca(cn=world.name('Elsewhere'))['id'])
    assert world.create().status_code == 201
    with app.app_context():
        template_id = db.session.query(CertificateTemplate.id).order_by(CertificateTemplate.id).first()[0]
    world.change(ca_id=world.root['id'], template_id=template_id)
    assert world.create(commonName=world.name('Second')).status_code == 201


def test_a_name_pattern_holds_the_ca_it_covers(world):
    world.change(rules=json.dumps({'san_restrictions': {'dns_pattern': '*.held.test'}}))
    world.refused(world.create(commonName=f'{world.tag}.held.test'))


@pytest.mark.parametrize('stored', ['issuance', '{"a": 1}', ''])
def test_a_policy_whose_operations_do_not_read_is_named_once_in_the_journal(app, caplog, stored):
    from models.policy import OPERATIONS, CertificatePolicy
    with app.app_context():
        policy = CertificatePolicy(name=f'Torn {uuid.uuid4().hex[:8]}', operations=stored)
        db.session.add(policy)
        db.session.commit()
        try:
            for _ in range(3):
                assert policy.get_operations() == list(OPERATIONS)
            said = [r.getMessage() for r in caplog.records if policy.name in r.getMessage()]
            assert len(said) == 1 and 'issuance, renewal, revocation' in said[0], said
            policy.operations = '["renewal"]'
            assert policy.get_operations() == ['renewal']
        finally:
            db.session.delete(policy)
            db.session.commit()


@pytest.mark.parametrize('fields', [{'rules': '[1]'}, {'operations': 'issuance'}, {'operations': '{"a": 1}'}])
def test_a_policy_that_does_not_read_lets_nothing_through(world, fields):
    subject_id, _key = world.subject()
    world.change(**fields)
    for r in (world.create(), world.cross_sign(subject_id)):
        assert r.status_code in (403, 500), r.data
    assert world.made() == 0 and world.crosses(subject_id) == 0
    r = world.operator.post('/api/v2/certificates', json={
        'cn': f'{world.tag}.held.test', 'ca_id': world.root['id'], 'validity_days': 30})
    assert r.status_code == 500 or r.get_json()['data'].get('approval_required') is True, r.data


def test_policies_that_cannot_be_evaluated_refuse(world, monkeypatch):
    from services.policy_service import PolicyEvaluationService
    subject_id, _key = world.subject()

    def fails(*args, **kwargs):
        raise RuntimeError('not evaluated')
    monkeypatch.setattr(PolicyEvaluationService, 'check_approval_required', fails)
    for r in (world.create(), world.cross_sign(subject_id)):
        assert r.status_code == 500 and 'Policy evaluation failed' in r.get_json()['message'], r.data
    assert world.made() == 0 and world.crosses(subject_id) == 0


def test_an_alternative_name_of_the_ca_to_cross_sign_brings_its_policy(world):
    world.change(rules=json.dumps({'san_restrictions': {'dns_pattern': '*.held.test'}}))
    r = world.import_ca(make_cert(world.name('Named'), new_key(), days=900, san='x.held.test'))
    world.refused(world.cross_sign(r.get_json()['data']['id']))


def test_names_under_two_approvals_are_refused(app, world):
    """The certificate of the CA to cross-sign has names of two policies, none of which covers the other."""
    from models.group import Group
    with app.app_context():
        groups = [Group(name=f'held-{n}-{world.tag}') for n in 'ab']
        db.session.add_all(groups)
        db.session.flush()
        world_policy = db.session.get(CertificatePolicy, world.policy_id)
        world_policy.set_rules({'san_restrictions': {'dns_pattern': '*.a.test'}})
        world_policy.approval_group_id = groups[0].id
        other = CertificatePolicy(name=f'held-b-{world.tag}', ca_id=world.root['id'], requires_approval=True,
                                  min_approvers=1, is_active=True, priority=2, approval_group_id=groups[1].id)
        other.set_rules({'san_restrictions': {'dns_pattern': '*.b.test'}})
        other.set_operations(['issuance'])
        db.session.add(other)
        db.session.commit()
        other_id, group_ids = other.id, [group.id for group in groups]
    try:
        r = world.import_ca(make_cert('x.a.test', new_key(), days=900, san='x.b.test'))
        subject_id = r.get_json()['data']['id']
        r = world.cross_sign(subject_id)
        assert r.status_code == 403 and 'administrator' in r.get_json()['message'], r.data
        assert world.crosses(subject_id) == 0
    finally:
        with app.app_context():
            CertificatePolicy.query.filter_by(id=other_id).delete()
            CertificatePolicy.query.filter_by(id=world.policy_id).update({'approval_group_id': None})
            Group.query.filter(Group.id.in_(group_ids)).delete()
            db.session.commit()


# --- a cross-certificate

def test_a_cross_signing_is_refused_and_nothing_is_signed(app, auth_client, world):
    subject_id, _key = world.subject()
    world.refused(world.cross_sign(subject_id))
    world.refused(world.cross_sign(subject_id, _api_key(app, world.user_id)))
    assert world.crosses(subject_id) == 0
    assert world.cross_sign(subject_id, auth_client).status_code == 201


@pytest.mark.parametrize('mode', ['auto', 'attach', 'replace'])
def test_an_import_signs_nothing_and_stays_allowed(world, mode):
    """A cross-certificate made elsewhere is stored, by *cross_mode* or on its CA; UCM signs none."""
    subject_id, key = world.subject()
    outside = new_key()
    cross = make_cert(world.name('Other'), key, world.name('Outside'), outside, days=300)
    r = world.import_ca(cross, cross_mode=mode)
    assert r.status_code in (200, 201, 409), r.data
    second = make_cert(world.name('Other'), key, world.name('Outside 2'), new_key(), days=300)
    r = world.operator.post(f'/api/v2/cas/{subject_id}/cross-certificates', json={'certificate': pem(second)})
    assert r.status_code == 201, r.data


# --- what no issuer signs

def test_a_root_and_a_ca_awaiting_its_certificate_depend_on_no_issuer(world):
    world.change(ca_id=None)
    r = world.create(type='root', parentCAId=None, commonName=world.name('Root'))
    assert r.status_code == 201, r.data
    r = world.create(type='external', parentCAId=None, commonName=world.name('External'))
    assert r.status_code == 201, r.data
    ca_id = r.get_json()['data']['id']
    with world.app.app_context():
        assert not db.session.get(CA, ca_id).crt


# --- the other doors to a CA certificate

def _csr(name):
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(new_key(), hashes.SHA256()))


def _upload(world, request_pem):
    r = world.operator.post('/api/v2/csrs/upload', json={'name': world.tag, 'pem': request_pem})
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']['id']


def test_a_ca_request_waits_for_approval(world):
    csr_id = _upload(world, pem(_csr(world.name('Asked'))))
    r = world.operator.post(f'/api/v2/csrs/{csr_id}/sign', json={
        'ca_id': world.root['id'], 'cert_type': 'intermediate_ca', 'validity_days': 30})
    assert r.status_code == 200 and r.get_json()['data']['approval_required'] is True, r.data
    r = world.operator.post('/api/v2/csrs/bulk/sign', json={
        'ids': [csr_id], 'ca_id': world.root['id'], 'cert_type': 'intermediate_ca', 'validity_days': 30})
    assert r.get_json()['data']['success'] == [], r.data
    assert world.made('Asked') == 0


def test_the_renewal_request_of_a_ca_waits_as_any_request(world):
    """A CA with its key here renews by a request, which a CA of the instance signs as any other."""
    r = world.create(type='external', parentCAId=None, commonName=world.name('Renewed'))
    ca_id = r.get_json()['data']['id']
    r = world.operator.post(f'/api/v2/cas/{ca_id}/renew-csr', json={})
    assert r.status_code == 200, r.data
    with world.app.app_context():
        import base64
        request_pem = base64.b64decode(db.session.get(CA, ca_id).csr).decode()
    csr_id = _upload(world, request_pem)
    r = world.operator.post(f'/api/v2/csrs/{csr_id}/sign', json={
        'ca_id': world.root['id'], 'cert_type': 'intermediate_ca', 'validity_days': 30})
    assert r.get_json()['data'].get('approval_required') is True, r.data
    with world.app.app_context():
        assert not db.session.get(CA, ca_id).crt and not db.session.get(Certificate, csr_id).crt


@pytest.mark.parametrize('asked', ['intermediate_ca', 'ca_cert', 'ca'])
def test_the_issue_form_waits_whatever_type_it_names(world, asked):
    r = world.operator.post('/api/v2/certificates', json={
        'cn': f'{world.tag}.form.test', 'ca_id': world.root['id'], 'cert_type': asked, 'validity_days': 30})
    assert r.status_code == 400 or r.get_json()['data'].get('approval_required') is True, r.data
    with world.app.app_context():
        assert Certificate.query.filter(Certificate.subject.contains(f'{world.tag}.form.test')).count() == 0

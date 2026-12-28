"""A revocation says what falls with it and what it leaves valid: the previous versions, for the approver and
in the answer, and the certificates of a key revoked as compromised. A renewal revokes nothing a policy
submits to approval."""
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import Certificate, SystemConfig, db
from models.compromised_key import CompromisedKeyRecord
from models.policy import ApprovalRequest
from services.cert import versions
from services.cert.mixins.lifecycle import LifecycleMixin
from tests.ca_scope_support import World
from tests.test_approval_revoke_renew import _cert, _cert_row, _json, _login, _request, scoped  # noqa: F401  (fixture)
from tests.test_compromised_key_every_door import _issue, _name
from tests.test_related_certificates_pair import HYBRID
from utils import key_algorithms
from utils.key_codec import load_pem_bytes

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
CERTS = '/api/v2/certificates'


@pytest.fixture(autouse=True)
def _own_register(app):
    with app.app_context():
        before = {row.id for row in CompromisedKeyRecord.query.all()}
    yield
    with app.app_context():
        db.session.rollback()
        CompromisedKeyRecord.query.filter(CompromisedKeyRecord.id.notin_(before)).delete()
        db.session.commit()


def _renew(client, cid, choice='keep'):
    r = _json(client, 'post', f'{CERTS}/{cid}/renew', {'old_certificate': choice} if choice else {})
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _revoke(client, cid, reason='superseded', **body):
    r = _json(client, 'post', f'{CERTS}/{cid}/revoke', {'reason': reason, **body})
    assert r.status_code == 200, r.data
    return r.get_json()


def _held(answer):
    assert answer['data']['approval_required'], answer
    return answer['data']['approval_id']


def _summary(client, approval_id):
    return client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']['request_summary']


def _approve(client, approval_id):
    r = _json(client, 'post', f'/api/v2/approvals/{approval_id}/approve')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _failing_on(version):
    """``revoke_certificate``, which fails for that certificate alone."""
    real = LifecycleMixin.revoke_certificate

    def broken(cert_id, *args, **kwargs):
        if cert_id == version:
            raise RuntimeError('database is locked')
        return real(cert_id, *args, **kwargs)
    return broken


def _rows(app, cid):
    """{serial: (revoked, reason)} of the record and of its previous versions."""
    with app.app_context():
        db.session.expire_all()
        return {c.serial_number: (bool(c.revoked), c.revoke_reason) for c in Certificate.query.filter(
            (Certificate.id == cid) | (Certificate.version_of_id == cid))}


# --------------------------------------------------------------- the approver reads what falls

def test_the_approver_reads_the_previous_versions_and_the_decision_names_them(app, auth_client, create_user, scoped):  # noqa: F811
    ca, _pid = scoped('told-old')
    cid = scoped.cert(ca, 'told-old.example.test')
    operator, _user = _login(app, create_user)
    old = _cert(app, cid)['serial']
    _renew(auth_client, cid)
    approval_id = _held(_revoke(operator, cid))
    [told] = _summary(auth_client, approval_id)['previous_certificates']
    assert told['serial_number'] == old and told['valid_to']
    done = _approve(auth_client, approval_id)['certificate']
    assert [row['serial_number'] for row in done['previous_revoked']] == [old] and done['previous_not_revoked'] == []
    assert {revoked for revoked, _r in _rows(app, cid).values()} == {True}


def test_the_decision_revokes_the_versions_read_even_renewed_since(app, auth_client, create_user, scoped):  # noqa: F811
    ca, _pid = scoped('read-old')
    cid = scoped.cert(ca, 'read-old.example.test')
    operator, _user = _login(app, create_user)
    first = _cert(app, cid)['serial']
    _renew(auth_client, cid)
    second = _cert(app, cid)['serial']
    approval_id = _held(_revoke(operator, cid, 'affiliationChanged'))
    _renew(auth_client, cid)
    current = _cert(app, cid)['serial']
    done = _approve(auth_client, approval_id)['certificate']
    assert (done['serial_number'], [r['serial_number'] for r in done['previous_revoked']]) == (second, [first])
    assert _rows(app, cid) == {current: (False, None), second: (True, 'affiliationChanged'), first: (True, 'affiliationChanged')}


def test_the_versions_of_a_related_member_are_told_and_fall(app, auth_client, create_user, create_ca):
    from tests.test_approval_revoke_renew import _drop_policy, _policy
    from tests.test_related_certificates_pair import _pair
    a, b = _pair(auth_client, create_ca, 'told-pair.example.com')
    olds = {_cert(app, m['id'])['serial'] for m in (a, b)}
    _renew(auth_client, a['id'])
    with app.app_context():
        row = db.session.get(Certificate, a['id'])
        from services.cert.renewal import resolve_issuing_ca
        ca_id = resolve_issuing_ca(row).id
    pid = _policy(app, ca_id, 'told-pair', ['revocation'])
    try:
        operator, _user = _login(app, create_user)
        approval_id = _held(_revoke(operator, a['id']))
        summary = _summary(auth_client, approval_id)
        told = summary['previous_certificates'] + (summary.get('related_certificate') or {}).get('previous_certificates', [])
        assert {row['serial_number'] for row in told} == olds
        _approve(auth_client, approval_id)
        for member in (a, b):
            assert {revoked for revoked, _r in _rows(app, member['id']).values()} == {True}
    finally:
        _drop_policy(app, pid)


# --------------------------------------------------------------- a renewal does not go round the approval

@pytest.mark.parametrize('body', [{'old_certificate': 'now'}, {'old_certificate': 'after_days', 'old_certificate_days': 2},
                                  {'old_certificate': 'after_deployment'}])
def test_a_renewal_revokes_nothing_a_policy_submits_to_approval(app, auth_client, create_user, scoped, body):  # noqa: F811
    ca, _pid = scoped('round-gate')
    cid = scoped.cert(ca, 'round-gate.example.test')
    operator, _user = _login(app, create_user)
    before = _cert(app, cid)['serial']
    r = _json(operator, 'post', f'{CERTS}/{cid}/renew', body)
    assert r.status_code == 403 and 'requires approval to revoke' in r.get_json()['message'], r.data
    r = _json(operator, 'post', f'{CERTS}/bulk/renew', {'ids': [cid], **body}).get_json()['data']
    assert r['success'] == [] and 'requires approval to revoke' in r['failed'][0]['error']
    assert _cert(app, cid)['serial'] == before
    r = _json(auth_client, 'post', f'{CERTS}/{cid}/renew', body)  # an administrator revokes unasked
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('bulk', [False, True])
def test_there_the_default_of_a_renewal_is_to_keep(app, auth_client, create_user, scoped, bulk):  # noqa: F811
    ca, _pid = scoped('gate-default')
    cid = scoped.cert(ca, 'gate-default.example.test')
    operator, _user = _login(app, create_user)
    with app.app_context():
        db.session.add(SystemConfig(key=versions.DEFAULT_KEY, value='now'))
        db.session.commit()
    try:
        shown = operator.get(f'{CERTS}/{cid}').get_json()['data']['old_certificate_default']
        assert shown['old_certificate'] == 'keep' and shown['held_by'].startswith('gate-default')
        assert auth_client.get(f'{CERTS}/{cid}').get_json()['data']['old_certificate_default'] == {
            'old_certificate': 'now', 'deployment': 'no_deployment', 'held_by': None}
        if bulk:
            assert _json(operator, 'post', f'{CERTS}/bulk/renew', {'ids': [cid]}).get_json()['data']['success'] == [cid]
        else:
            _renew(operator, cid, None)
        with app.app_context():
            old = Certificate.query.filter_by(version_of_id=cid).one()
            assert (old.old_certificate_policy, old.revoked, old.planned_revocation_at) == ('keep', False, None)
            # The schedule follows the setting: it is the administrator's
            from services.auto_renewal_service import AutoRenewalService
            assert AutoRenewalService.renew_certificate(db.session.get(Certificate, cid))[0]
            assert sorted(v.revoked for v in versions.versions_of(cid)) == [False, True]
    finally:
        with app.app_context():
            SystemConfig.query.filter_by(key=versions.DEFAULT_KEY).delete()
            db.session.commit()


def test_a_request_older_than_the_choice_revokes_nothing(app, auth_client, create_user, scoped):  # noqa: F811
    """The setting changed between the reading and the decision does not change what was read."""
    ca, _pid = scoped('older-choice', ('renewal',))
    cid = scoped.cert(ca, 'older-choice.example.test')
    operator, _user = _login(app, create_user)
    approval_id = _held(_json(operator, 'post', f'{CERTS}/{cid}/renew').get_json())
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        row.request_data = json.dumps({k: v for k, v in json.loads(row.request_data).items() if k != 'old_certificate'})
        db.session.commit()
    terms = _summary(auth_client, approval_id)['terms']
    assert terms['old_certificate'] == {'policy': 'keep', 'days': None}
    with app.app_context():
        db.session.add(SystemConfig(key=versions.DEFAULT_KEY, value='now'))
        db.session.commit()
    try:
        r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve', {'terms_digest': terms['digest']})
        assert r.status_code == 200 and r.get_json()['data']['certificate_issued'], r.data
        with app.app_context():
            assert not Certificate.query.filter_by(version_of_id=cid).one().revoked
    finally:
        with app.app_context():
            SystemConfig.query.filter_by(key=versions.DEFAULT_KEY).delete()
            db.session.commit()


# --------------------------------------------------------------- which request a revocation answers

def test_revoking_the_record_alone_leaves_the_request_for_its_old_certificate(app, auth_client, create_user, scoped):  # noqa: F811
    ca, _pid = scoped('moot-old')
    cid = scoped.cert(ca, 'moot-old.example.test')
    operator, _user = _login(app, create_user)
    old = _cert(app, cid)['serial']
    approval_id = _held(_revoke(operator, cid, 'affiliationChanged'))
    version = _renew(auth_client, cid)['previous_version']['id']
    _revoke(auth_client, cid, revoke_previous=False)
    assert _request(app, approval_id).status == 'pending' and _rows(app, cid)[old] == (False, None)
    _revoke(auth_client, version, 'affiliationChanged')  # the certificate it names
    assert _request(app, approval_id).status == 'approved'


def test_a_request_that_names_old_certificates_waits_until_they_fall_too(app, auth_client, create_user, scoped):  # noqa: F811
    ca, _pid = scoped('moot-both')
    cid = scoped.cert(ca, 'moot-both.example.test')
    operator, _user = _login(app, create_user)
    old = _cert(app, cid)['serial']
    _renew(auth_client, cid)
    approval_id = _held(_revoke(operator, cid))
    _revoke(auth_client, cid, revoke_previous=False)
    assert _request(app, approval_id).status == 'pending'
    done = _approve(auth_client, approval_id)['certificate']
    assert done['already_revoked'] and [r['serial_number'] for r in done['previous_revoked']] == [old]
    assert _rows(app, cid)[old] == (True, 'superseded')


def test_a_previous_version_that_fails_leaves_the_request_decided(app, auth_client, create_user, scoped, monkeypatch):  # noqa: F811
    """The record revoked meanwhile: the vote was lost with the failure, on a request still said to be open."""
    ca, _pid = scoped('moot-fails')
    cid = scoped.cert(ca, 'moot-fails.example.test')
    operator, _user = _login(app, create_user)
    old = _cert(app, cid)['serial']
    version = _renew(auth_client, cid)['previous_version']['id']
    approval_id = _held(_revoke(operator, cid))
    _revoke(auth_client, cid, revoke_previous=False)
    with monkeypatch.context() as m:
        m.setattr(LifecycleMixin, 'revoke_certificate', staticmethod(_failing_on(version)))
        done = _approve(auth_client, approval_id)['certificate']
    assert [r['serial_number'] for r in done['previous_not_revoked']] == [old] and done['previous_not_revoked'][0]['retried']
    request = _request(app, approval_id)
    assert (request.status, request.certificate_id) == ('approved', cid)
    with app.app_context():
        assert [v['action'] for v in request.votes_now()] == ['approve']
        assert versions.process_previous_versions()['revoked'] == 1
    assert _rows(app, cid)[old] == (True, 'superseded')


# --------------------------------------------------------------- the same key

def _without_ski(app, *ids):
    with app.app_context():
        Certificate.query.filter(Certificate.id.in_(ids)).update({'ski': None})
        db.session.commit()


def test_a_key_is_compared_by_itself_not_by_its_identifier(app, auth_client, create_user, scoped):  # noqa: F811
    """Without an SKI, another key was taken for the same one, and its exposed certificate left valid."""
    ca, _pid = scoped('no-ski')
    cid = scoped.cert(ca, 'no-ski.example.test')
    operator, _user = _login(app, create_user)
    old = _cert(app, cid)['serial']
    approval_id = _held(_revoke(operator, cid, 'keyCompromise'))
    version = _renew(auth_client, cid)['previous_version']['id']  # a new key
    _without_ski(app, cid, version)
    done = _approve(auth_client, approval_id)
    assert done['certificate_issued'] and _rows(app, cid)[old] == (True, 'keyCompromise'), done


def test_a_revocation_for_key_compromise_names_what_stays_valid_on_the_key(app, auth_client, create_ca):
    ca, other = create_ca(cn=f'Same key {_name("a")[:20]}'), create_ca(cn=f'Same key {_name("b")[:20]}')
    cid = _cert_row(app, ca['id'], _name('scheduled'))
    with app.app_context():
        from services.cert.renewal import renew_certificate_in_place
        renew_certificate_in_place(db.session.get(Certificate, cid), rekey=False, trigger='auto', username='t')
        row = db.session.get(Certificate, cid)
        key = serialization.load_pem_private_key(load_pem_bytes(row.prv, context='test'), None)
        version, name = Certificate.query.filter_by(version_of_id=cid).one().id, row.subject_cn
    twin = _issue(auth_client, other['id'], key, _name('elsewhere'))
    unrelated = _issue(auth_client, ca['id'], ec.generate_private_key(ec.SECP256R1()), _name('unrelated'))
    _without_ski(app, twin, unrelated)
    world = World(app)
    try:
        role = world.role(scoped=['read:certificates', 'write:certificates'], ca_ids=[ca['id']])
        client, _ = world.login(world.user(custom_role=role))
        body = _revoke(client, version, 'keyCompromise')
        left = body['data']['same_key_certificates']
        assert ([c['id'] for c in left['certificates']], left['others']) == ([cid], True), left
        assert f'"{name}" (#{cid})' in body['message'] and 'others you may not read' in body['message']
        assert 'elsewhere' not in json.dumps(body)
    finally:
        world.clean()
    done = _json(auth_client, 'post', f'{CERTS}/bulk/revoke', {'ids': [cid], 'reason': 'keyCompromise'}).get_json()
    assert [c['id'] for c in done['data']['same_key_certificates']['certificates']] == [twin]
    body = _revoke(auth_client, twin, 'keyCompromise')
    assert body['data']['same_key_certificates'] is None and 'same key' not in body['message']


@pytest.mark.parametrize('digest', ['sha256', 'sha1 of the key info'])
def test_a_certificate_of_the_key_is_found_whatever_its_identifier(app, auth_client, create_ca, digest):
    """RFC 5280 §4.2.1.2 leaves the CA free to compute the SKI its own way."""
    import hashlib
    ca, key = create_ca(cn=f'Other SKI {_name("c")[:20]}'), ec.generate_private_key(ec.SECP256R1())
    one, two = (_issue(auth_client, ca['id'], key, _name(n)) for n in ('one', 'two'))
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ski = hashlib.sha256(spki[-65:]).digest()[:20] if digest == 'sha256' else hashlib.sha1(spki, usedforsecurity=False).digest()
    with app.app_context():
        db.session.get(Certificate, two).ski = ski.hex(':').upper()
        db.session.commit()
    left = _revoke(auth_client, one, 'keyCompromise')['data']['same_key_certificates']
    assert [c['id'] for c in left['certificates']] == [two] and left['others'] is False


@pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')
@pytest.mark.parametrize('door', ['single', 'bulk', 'approval', 'alone'])
def test_the_key_of_the_related_member_is_looked_up_too(app, auth_client, create_user, create_ca, scoped, door):  # noqa: F811
    """Revoked together as compromised: what stays valid on the key of either member is named."""
    ca, name = (scoped('pair-key')[0] if door == 'approval' else create_ca(cn=f'Pair {_name("k")[:20]}')), _name('pair')
    r = _json(auth_client, 'post', CERTS, {'cn': name, 'ca_id': ca['id'], 'validity_days': 30, 'hybrid': HYBRID})
    assert r.status_code == 201, r.data
    a, b = (r.get_json()['data'][which]['id'] for which in ('certificate', 'related'))
    with app.app_context():
        key = serialization.load_pem_private_key(
            load_pem_bytes(db.session.get(Certificate, a).prv, context='test'), None)
    twin = _issue(auth_client, create_ca(cn=f'Twin {_name("t")[:20]}')['id'], key, _name('twin'))
    if door == 'approval':
        operator, _user = _login(app, create_user)
        done = _approve(auth_client, _held(_revoke(operator, b, 'keyCompromise')))['certificate']
    elif door == 'bulk':
        done = _json(auth_client, 'post', f'{CERTS}/bulk/revoke',
                     {'ids': [b], 'reason': 'keyCompromise'}).get_json()['data']
    else:
        done = _revoke(auth_client, b, 'keyCompromise', revoke_related=door == 'single')['data']
    left = done.get('same_key_certificates')
    assert ([c['id'] for c in left['certificates']] if left else []) == ([] if door == 'alone' else [twin])


def test_another_reason_names_nothing(app, auth_client, create_ca):
    ca, key = create_ca(cn=f'Other reason {_name("c")[:20]}'), ec.generate_private_key(ec.SECP256R1())
    one, _two = (_issue(auth_client, ca['id'], key, _name(n)) for n in ('one', 'two'))
    assert _revoke(auth_client, one, 'superseded')['data']['same_key_certificates'] is None


# --------------------------------------------------------------- an earlier one that fails

@pytest.mark.parametrize('rekey, reason, expected', [
    (False, 'keyCompromise', 'keyCompromise'), (True, 'keyCompromise', 'superseded'),
    (True, 'cessationOfOperation', 'cessationOfOperation')])
def test_a_previous_version_that_could_not_be_revoked_is_said_then_taken_again(
        app, auth_client, create_ca, monkeypatch, rekey, reason, expected):
    from services.cert.renewal import renew_certificate_in_place
    cid = _cert_row(app, create_ca(cn=f'Failed {_name("d")[:20]}')['id'], _name('failed'))
    old = _cert(app, cid)['serial']
    with app.app_context():
        version = renew_certificate_in_place(db.session.get(Certificate, cid), rekey=rekey, username='t')['previous_id']
    with monkeypatch.context() as m:
        m.setattr(LifecycleMixin, 'revoke_certificate', staticmethod(_failing_on(version)))
        body = _revoke(auth_client, cid, reason)
    assert body['data']['previous_not_revoked'] == [{'id': version, 'serial_number': old, 'retried': True}], body
    assert f'Previous versions not revoked: {old}' in body['message'] and 'tries again' in body['message']
    assert _rows(app, cid)[old] == (False, None)
    with app.app_context():
        assert versions.process_previous_versions()['revoked'] == 1
    assert _rows(app, cid)[old] == (True, expected)


def test_the_answer_names_the_previous_versions_revoked(app, auth_client, create_ca):
    cid = _cert_row(app, create_ca(cn=f'Named {_name("e")[:20]}')['id'], _name('named'))
    old = _cert(app, cid)['serial']
    _renew(auth_client, cid)
    body = _revoke(auth_client, cid)
    assert [r['serial_number'] for r in body['data']['previous_revoked']] == [old]
    assert f'Previous versions revoked with it: {old}' in body['message']

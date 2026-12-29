"""Revoking a CA settles every certificate of its key: a compromise revokes all those UCM can, another reason
names them, and only its own issuer can revoke an outside one (RFC 5280 §3.3, §5.3.1)."""
import base64

import pytest

from models import ApprovalRequest, CA, RevokedSerial, db
from models.audit_log import AuditLog
from models.ca_cross_certificate import CACrossCertificate
from models.ca_previous_certificate import CAPreviousCertificate
from services.ca import cross_certs
from tests.fixtures.ca_key_world import (
    b64, build_key_world, crl_entries, fingerprint, ocsp_status, served_crl_serials, store_ca)
from tests.fixtures.cross_pki import make_cert, new_key, pem
from tests.test_approval_revoke_renew import _drop_policy, _login, _policy

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def world(app, auth_client):
    """I1 holds ``renewed``; its other certificates: the replaced one and two crosses, the held one served."""
    w = build_key_world(app, served=True)
    r = auth_client.post(f'/api/v2/cas/{w.ca}/certificate', json={'pem_content': pem(w.renewed)})
    assert r.status_code == 200, r.data
    return w


def _others(client, ca_id):
    r = client.get(f'/api/v2/cas/{ca_id}/key-certificates')
    assert r.status_code == 200, r.data
    return {e['fingerprint_sha256']: e for e in r.get_json()['data']}


def _revoke(client, world, status=200, path='revoke', **body):
    r = client.post(f'/api/v2/cas/{world.ca}/{path}', json=body)
    assert r.status_code == status, r.data
    return r.get_json()


def _prints(entries):
    return {e['fingerprint_sha256'] for e in entries}


def _states(app, world):
    with app.app_context():
        return {'renewed': ocsp_status(world.r1, world.renewed), 'current': ocsp_status(world.r1, world.current),
                'by_r2': ocsp_status(world.r2, world.by_r2)}


def test_every_certificate_of_the_key_is_listed_with_who_can_revoke_it(app, auth_client, world):
    found = _others(auth_client, world.ca)
    assert set(found) == {fingerprint(c) for c in (world.current, world.by_r2, world.by_ext)}
    old, held, outside = (found[fingerprint(c)] for c in (world.current, world.by_r2, world.by_ext))
    assert (old['kind'], old['action'], old['issuer_ca_id']) == ('previous', 'revoke', world.r1)
    assert (held['kind'], held['action'], held['issuer_ca_id']) == ('cross', 'revoke', world.r2)
    assert (outside['kind'], outside['action'], outside['issuer_ca_id']) == ('cross', 'at_issuer', None)
    assert outside['issuer'] == f'CN=KW Outside {world.tag}'
    assert not any(e['revoked'] or e['expired'] for e in found.values())


@pytest.mark.parametrize('reason', ['keyCompromise', 'cACompromise'])
def test_a_compromise_revokes_every_one_ucm_can_and_names_the_rest(app, auth_client, world, reason):
    body = _revoke(auth_client, world, reason=reason, invalidity_date='2026-07-01T00:00:00Z')
    told = body['data']['key_certificates']
    assert _prints(told['revoked']) == {fingerprint(world.current), fingerprint(world.by_r2)}
    assert _prints(told['still_valid']) == {fingerprint(world.by_ext)}
    assert f'{world.by_ext.serial_number:x} issued by CN=KW Outside {world.tag}' in body['message']
    assert '2 other certificate(s)' in body['message']
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'revoked')
    with app.app_context():
        records = [db.session.query(RevokedSerial).filter_by(
            caref=db.session.get(CA, issuer).refid, serial_number=str(cert.serial_number)).one()
            for issuer, cert in ((world.r1, world.renewed), (world.r1, world.current), (world.r2, world.by_r2))]
        assert {r.revoke_reason for r in records} == {reason}
        assert len({r.revoked_at for r in records}) == 1
        assert {r.invalidity_at.isoformat() for r in records} == {'2026-07-01T00:00:00'}
        assert db.session.get(CACrossCertificate, world.ids['r2']).served is False
        # The CRLs served are already the new ones: nobody has to ask for them
        assert {world.renewed.serial_number, world.current.serial_number} <= served_crl_serials(world.r1)
        assert world.by_r2.serial_number in served_crl_serials(world.r2)
        actions = {(a.action, str(a.resource_id)) for a in AuditLog.query.filter(
            AuditLog.action.in_(('ca_revoked', 'ca_previous_certificate_revoked', 'ca_cross_certificate_revoked')))}
        assert {(a, str(world.ca)) for a in ('ca_revoked', 'ca_previous_certificate_revoked',
                                             'ca_cross_certificate_revoked')} <= actions


def test_another_reason_revokes_the_current_one_and_names_all_the_others(app, auth_client, world):
    body = _revoke(auth_client, world, reason='superseded')
    told = body['data']['key_certificates']
    assert told['revoked'] == []
    assert _prints(told['still_valid']) == {fingerprint(c) for c in (world.current, world.by_r2, world.by_ext)}
    for cert in (world.current, world.by_r2, world.by_ext):
        assert f'{cert.serial_number:x}' in body['message']
    assert _states(app, world) == {'renewed': 'revoked', 'current': 'good', 'by_r2': 'good'}
    with app.app_context():
        # Valid still, but served nowhere: nor again with a later certificate of the CA
        assert db.session.get(CACrossCertificate, world.ids['r2']).served is False


@pytest.mark.parametrize('reason', ['superseded', 'keyCompromise'])
def test_exactly_the_certificates_named_are_revoked(app, auth_client, world, reason):
    body = _revoke(auth_client, world, reason=reason, certificates=[fingerprint(world.by_r2).upper()])
    assert _prints(body['data']['key_certificates']['revoked']) == {fingerprint(world.by_r2)}
    assert _states(app, world) == {'renewed': 'revoked', 'current': 'good', 'by_r2': 'revoked'}


def test_a_compromise_can_still_leave_them_when_told_so(app, auth_client, world):
    _revoke(auth_client, world, reason='keyCompromise', certificates=[])
    assert _states(app, world) == {'renewed': 'revoked', 'current': 'good', 'by_r2': 'good'}


@pytest.mark.parametrize('named, said', [
    (lambda w: fingerprint(w.by_ext), 'revoke it at CN=KW Outside'),
    (lambda w: fingerprint(w.leaf), 'is not another certificate of the key'),
    (lambda w: fingerprint(w.renewed), 'is not another certificate of the key'),
    (lambda w: 7, 'must be a list of SHA-256 fingerprints'),
])
def test_one_it_cannot_revoke_refuses_the_whole(app, auth_client, world, named, said):
    body = _revoke(auth_client, world, 400, reason='keyCompromise', certificates=[fingerprint(world.by_r2), named(world)])
    assert said in body['message']
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'good')


def test_a_failure_on_one_revokes_none(app, auth_client, world, monkeypatch):
    from services.ca import key_certificates
    staged = []

    def second_fails(entry, *args, **kwargs):
        if staged:
            raise RuntimeError('disk')
        staged.append(entry)
        return stage(entry, *args, **kwargs)
    stage = key_certificates.stage
    monkeypatch.setattr(key_certificates, 'stage', second_fails)
    _revoke(auth_client, world, 500, reason='keyCompromise')
    assert staged and _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'good')


def test_those_left_are_revoked_afterwards(app, auth_client, world):
    _revoke(auth_client, world, reason='superseded')
    refused = _revoke(auth_client, world, 409, reason='keyCompromise', certificates=[fingerprint(world.current)])
    assert '2 other certificate(s)' in refused['message'] and 'key-certificates/revoke' in refused['message']
    wanted = [fingerprint(world.current), fingerprint(world.by_r2)]
    body = _revoke(auth_client, world, path='key-certificates/revoke', reason='keyCompromise', certificates=wanted)
    assert _prints(body['data']['key_certificates']['revoked']) == set(wanted)
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'revoked')
    again = _revoke(auth_client, world, 409, path='key-certificates/revoke', reason='keyCompromise', certificates=wanted)
    assert 'already revoked' in again['message']


def test_a_replaced_certificate_is_revoked_alone(app, auth_client, world):
    body = _revoke(auth_client, world, path='key-certificates/revoke', reason='superseded',
                   certificates=[fingerprint(world.current)])
    assert body['data']['revoked'] is False
    assert _states(app, world) == {'renewed': 'good', 'current': 'revoked', 'by_r2': 'good'}
    with app.app_context():
        assert world.current.serial_number in served_crl_serials(world.r1)
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        assert (row.revoked, row.revoke_reason) == (True, 'superseded')
        assert db.session.get(CA, world.ca).is_revoked is False


@pytest.mark.parametrize('body, status', [({}, 400), ({'certificates': []}, 400), ({'certificates': 'x'}, 400),
                                          ({'certificates': ['00' * 32]}, 400)])
def test_the_certificates_to_revoke_are_named(auth_client, world, body, status):
    _revoke(auth_client, world, status, path='key-certificates/revoke', reason='superseded', **body)


def test_a_copy_of_the_ca_under_another_issuer_falls_with_a_compromise(app, auth_client, world):
    """Two CA records of one key: a stolen key signs for both."""
    third = world.sign('r2', days=250)
    with app.app_context():
        r2 = db.session.get(CA, world.r2)
        copy = store_ca(third, world.key, caref=r2.refid, descr=f'KW copy {world.tag}').id
    assert _others(auth_client, world.ca)[fingerprint(third)]['kind'] == 'ca'
    _revoke(auth_client, world, reason='keyCompromise')
    with app.app_context():
        row = db.session.get(CA, copy)
        assert (row.revoked, row.revoke_reason) == (True, 'keyCompromise')
        assert ocsp_status(world.r2, third) == 'revoked'
        assert AuditLog.query.filter_by(action='ca_revoked', resource_id=str(copy)).count() == 1


def test_a_certificate_of_the_same_name_and_another_key_is_not_one(app, auth_client, world):
    with app.app_context():
        name, key = world.roots['r1']
        store_ca(make_cert(world.cn, new_key(), name, key), descr='KW namesake')
    assert len(_others(auth_client, world.ca)) == 3


def test_a_previous_self_signed_certificate_is_for_the_trust_stores(app, auth_client, world):
    alone = make_cert(world.cn, world.key)
    with app.app_context():
        db.session.add(CAPreviousCertificate(
            ca_id=world.ca, crt=b64(alone), fingerprint_sha256=fingerprint(alone),
            serial_number=str(alone.serial_number), issuer=alone.issuer.rfc4514_string()))
        db.session.commit()
    assert _others(auth_client, world.ca)[fingerprint(alone)]['action'] == 'trust_stores'
    body = _revoke(auth_client, world, 400, reason='keyCompromise', certificates=[fingerprint(alone)])
    assert 'trust stores' in body['message']
    assert fingerprint(alone) in _prints(
        _revoke(auth_client, world, reason='keyCompromise')['data']['key_certificates']['still_valid'])


@pytest.mark.parametrize('by', ['its cross-certificate', 'its fingerprint'])
def test_one_certificate_kept_twice_is_listed_once_and_revoked_everywhere(app, auth_client, world, by):
    """The replaced certificate also attached as a cross-certificate: one number, two rows."""
    with app.app_context():
        xid = cross_certs.attach_certificate(db.session.get(CA, world.ca), world.current, 'test')[0].id
    assert len(_others(auth_client, world.ca)) == 3
    if by == 'its fingerprint':
        _revoke(auth_client, world, path='key-certificates/revoke', reason='superseded',
                certificates=[fingerprint(world.current)])
    else:
        r = auth_client.post(f'/api/v2/cas/{world.ca}/cross-certificates/{xid}/revoke', json={'reason': 'superseded'})
        assert r.status_code == 200, r.data
    with app.app_context():
        assert db.session.get(CACrossCertificate, xid).revoked is True
        assert CAPreviousCertificate.query.filter_by(ca_id=world.ca).one().revoked is True
    assert _others(auth_client, world.ca)[fingerprint(world.current)]['revoked'] is True


def test_a_crl_that_cannot_be_signed_is_told_for_its_issuer(app, auth_client, world, monkeypatch):
    from services.crl_service import CRLService
    real = CRLService.generate_crl

    def offline(ca_id, *args, **kwargs):
        if ca_id == world.r2:
            raise RuntimeError('CA is offline')
        return real(ca_id, *args, **kwargs)
    monkeypatch.setattr(CRLService, 'generate_crl', staticmethod(offline))
    data = _revoke(auth_client, world, reason='keyCompromise')['data']
    assert 'other_crl_not_regenerated' in data['warning_codes']
    assert any(f'KW R2 {world.tag}'.lower() in w.lower() or 'kw-r2' in w for w in data['warnings'])
    # Decided all the same: the next CRL of that issuer lists it
    monkeypatch.undo()
    with app.app_context():
        assert world.by_r2.serial_number in crl_entries(world.r2)


def test_the_list_stays_within_the_scope_of_the_reader(app, world):
    """Another CA record of the key is not shown, nor an issuer named, outside the read:cas of the caller."""
    from tests.ca_scope_support import World
    with app.app_context():
        r2 = db.session.get(CA, world.r2)
        copy = world.sign('r2', days=250)
        store_ca(copy, world.key, caref=r2.refid, descr='KW copy')
    people = World(app)
    try:
        client, _ = people.login(people.user(custom_role=people.role(scoped=['read:cas'], ca_ids=[world.ca])))
        found = _others(client, world.ca)
        assert fingerprint(copy) not in found
        assert found[fingerprint(world.by_r2)]['issuer_ca_id'] is found[fingerprint(world.by_r2)]['issuer_ca_name'] is None
        assert found[fingerprint(world.by_r2)]['action'] == 'revoke'
        assert client.get(f'/api/v2/cas/{world.r1}/key-certificates').status_code == 404
        assert client.post(f'/api/v2/cas/{world.ca}/key-certificates/revoke', json={}).status_code == 403
    finally:
        people.clean()


# --- Approvals

@pytest.fixture
def held(app, world):
    """A policy on R2 alone: the CA itself is certified by R1, only its cross-certificate falls under it."""
    pid = _policy(app, world.r2, f'kw-{world.tag}', ['revocation'])
    yield pid
    _drop_policy(app, pid)


def _approve(auth_client, approval_id):
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={})
    assert r.status_code == 200, r.data
    return r.get_json()


def test_the_policy_of_another_issuer_holds_the_whole_revocation(app, auth_client, create_user, world, held):
    operator, _ = _login(app, create_user)
    queued = _revoke(operator, world, reason='keyCompromise')['data']
    assert queued['approval_required'] is True
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'good')
    summary = auth_client.get(f"/api/v2/approvals/{queued['approval_id']}").get_json()['data']['request_summary']
    assert _prints(summary['other_certificates']) == {fingerprint(world.current), fingerprint(world.by_r2)}
    assert _prints(summary['certificates_left']) == {fingerprint(world.by_ext)}
    _approve(auth_client, queued['approval_id'])
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'revoked')


def test_without_that_certificate_the_policy_holds_nothing(app, create_user, world, held):
    operator, _ = _login(app, create_user)
    assert 'approval_required' not in _revoke(operator, world, reason='superseded')['data']


def test_a_request_outlives_the_revocation_of_the_ca_alone(app, auth_client, create_user, world, held):
    """What it asks beside the CA is still to decide; approving it revokes that."""
    operator, _ = _login(app, create_user)
    approval_id = _revoke(operator, world, reason='keyCompromise')['data']['approval_id']
    _revoke(auth_client, world, reason='superseded')
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
    _approve(auth_client, approval_id)
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'revoked')


def test_a_request_with_nothing_left_to_revoke_is_closed(app, auth_client, create_user, world, held):
    operator, _ = _login(app, create_user)
    approval_id = _revoke(operator, world, reason='keyCompromise')['data']['approval_id']
    _revoke(auth_client, world, reason='keyCompromise')
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'approved'


def test_a_named_certificate_alone_waits_for_its_approval(app, auth_client, create_user, world, held):
    operator, _ = _login(app, create_user)
    queued = _revoke(operator, world, path='key-certificates/revoke', reason='superseded',
                     certificates=[fingerprint(world.by_r2)])['data']
    assert queued['approval_required'] is True
    summary = auth_client.get(f"/api/v2/approvals/{queued['approval_id']}").get_json()['data']['request_summary']
    assert summary['others_only'] is True
    _approve(auth_client, queued['approval_id'])
    assert _states(app, world) == {'renewed': 'good', 'current': 'good', 'by_r2': 'revoked'}


# --- CA/Browser Forum mode (BR 7.2.2)

def test_an_issuing_ca_in_the_mode_lists_the_compromise_as_it_may(app, auth_client, world):
    """cACompromise is a root's: an intermediate issuer in the mode says keyCompromise."""
    from cryptography import x509
    (r1_name, r1_key), (r2_name, r2_key) = world.roots['r1'], world.roots['r2']
    with app.app_context():
        r2 = db.session.get(CA, world.r2)
        r2.crt, r2.issuer, r2.cabf_mode = b64(make_cert(r2_name, r2_key, r1_name, r1_key)), f'CN={r1_name}', True
        db.session.commit()
    _revoke(auth_client, world, reason='cACompromise')
    with app.app_context():
        assert db.session.get(CA, world.ca).revoke_reason == 'cACompromise'
        assert db.session.get(CACrossCertificate, world.ids['r2']).revoke_reason == 'keyCompromise'
        listed = crl_entries(world.r2)[world.by_r2.serial_number].extensions.get_extension_for_class(x509.CRLReason)
        assert listed.value.reason == x509.ReasonFlags.key_compromise


def test_an_issuer_in_the_mode_requires_a_reason_for_the_whole(app, auth_client, world):
    with app.app_context():
        db.session.get(CA, world.r2).cabf_mode = True
        db.session.commit()
    _revoke(auth_client, world, 400, reason='unspecified', certificates=[fingerprint(world.by_r2)])
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'good')


def test_a_revoked_certificate_without_a_reason_is_given_one(app, auth_client, world):
    """Revoked as unspecified before its issuer joined the mode: BR 7.2.2 asks for a reason."""
    wanted = [fingerprint(world.by_r2)]
    _revoke(auth_client, world, path='key-certificates/revoke', certificates=wanted)
    with app.app_context():
        db.session.get(CA, world.r2).cabf_mode = True
        db.session.commit()
    _revoke(auth_client, world, path='key-certificates/revoke', reason='superseded', certificates=wanted)
    with app.app_context():
        r2 = db.session.get(CA, world.r2)
        assert cross_certs.record_of_serial(r2, world.by_r2.serial_number).revoke_reason == 'superseded'
        assert db.session.get(CACrossCertificate, world.ids['r2']).revoke_reason == 'superseded'
        assert AuditLog.query.filter_by(action='ca_revocation_reason_set', resource_id=str(world.ca)).count() == 1


def test_a_certificate_installed_meanwhile_on_the_copy_is_the_one_judged(app, auth_client, world, monkeypatch):
    """The copy got a new certificate between the reading and the lock: that one is revoked, by its own number."""
    from sqlalchemy import text
    from services import import_service
    third, later = world.sign('r2', days=250), world.sign('r2', days=260)
    with app.app_context():
        r2 = db.session.get(CA, world.r2)
        copy = store_ca(third, world.key, caref=r2.refid, descr=f'KW copy {world.tag}').id
    real = import_service.lock_ca_row

    def replaced_meanwhile(ca_id):
        if ca_id == copy:
            db.session.execute(text('UPDATE certificate_authorities SET crt = :c, serial_number = :s WHERE id = :i'),
                               {'c': b64(later), 's': str(later.serial_number), 'i': copy})
        return real(ca_id)
    monkeypatch.setattr(import_service, 'lock_ca_row', replaced_meanwhile)
    told = _revoke(auth_client, world, reason='keyCompromise')['data']['key_certificates']
    assert fingerprint(later) in _prints(told['revoked']) and fingerprint(third) not in _prints(told['revoked'])
    with app.app_context():
        assert ocsp_status(world.r2, later) == 'revoked'


def test_the_detail_says_whether_a_replaced_certificate_can_be_revoked_here(app, auth_client, world):
    def held():
        detail = auth_client.get(f'/api/v2/cas/{world.ca}').get_json()['data']
        return [row['issuer_held'] for row in detail['previous_certificates']]
    assert held() == [True]
    with app.app_context():
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        row.crt, row.issuer, row.issuer_caref = b64(world.by_ext), f'CN=KW Outside {world.tag}', None
        db.session.commit()
    assert held() == [False]


def test_a_served_cross_certificate_revoked_by_its_fingerprint_is_no_longer_served(app, auth_client, world):
    _revoke(auth_client, world, path='key-certificates/revoke', reason='superseded',
            certificates=[fingerprint(world.by_r2)])
    with app.app_context():
        assert db.session.get(CACrossCertificate, world.ids['r2']).served is False


def test_a_request_for_a_named_certificate_outlives_a_renewal_of_the_ca(app, auth_client, create_user, world, held):
    """It names a certificate, not the one the CA holds."""
    from datetime import datetime, timedelta, timezone
    operator, _ = _login(app, create_user)
    queued = _revoke(operator, world, path='key-certificates/revoke', reason='superseded',
                     certificates=[fingerprint(world.by_r2)])['data']
    third = world.sign('r1', days=330, not_before=datetime.now(timezone.utc) - timedelta(hours=1))
    r = auth_client.post(f'/api/v2/cas/{world.ca}/certificate', json={'pem_content': pem(third)})
    assert r.status_code == 200, r.data
    _approve(auth_client, queued['approval_id'])
    assert _states(app, world)['by_r2'] == 'revoked'


def test_a_direct_revocation_closes_the_request_that_named_the_same_certificate(app, auth_client, create_user, world, held):
    operator, _ = _login(app, create_user)
    body = {'path': 'key-certificates/revoke', 'reason': 'superseded', 'certificates': [fingerprint(world.by_r2)]}
    approval_id = _revoke(operator, world, **body)['data']['approval_id']
    _revoke(auth_client, world, path='key-certificates/revoke', reason='superseded',
            certificates=[fingerprint(world.current)])
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
    _revoke(auth_client, world, **body)
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'approved'
        assert AuditLog.query.filter_by(action='approval_approved', resource_id=str(approval_id)).count() == 1


def test_a_cross_certificate_revoked_directly_closes_its_request_in_the_audit_log(app, auth_client, create_user, world, held):
    operator, _ = _login(app, create_user)
    path = f"cross-certificates/{world.ids['r2']}/revoke"
    approval_id = _revoke(operator, world, path=path, reason='superseded')['data']['approval_id']
    _revoke(auth_client, world, path=path, reason='superseded')
    with app.app_context():
        assert db.session.get(ApprovalRequest, approval_id).status == 'approved'
        assert AuditLog.query.filter_by(action='approval_approved', resource_id=str(approval_id)).count() == 1


def test_a_request_to_revoke_the_ca_outlives_that_of_a_replaced_certificate(app, auth_client, create_user, world):
    pid = _policy(app, world.r1, f'kw-r1-{world.tag}', ['revocation'])
    try:
        operator, _ = _login(app, create_user)
        approval_id = _revoke(operator, world, reason='superseded')['data']['approval_id']
        _revoke(auth_client, world, path='key-certificates/revoke', reason='superseded',
                certificates=[fingerprint(world.current)])
        with app.app_context():
            assert db.session.get(ApprovalRequest, approval_id).status == 'pending'
    finally:
        _drop_policy(app, pid)


def test_a_ca_certificate_is_never_put_on_hold(app, auth_client, world):
    body = _revoke(auth_client, world, 400, path='key-certificates/revoke', reason='certificateHold',
                   certificates=[fingerprint(world.by_r2)])
    assert 'cannot be put on hold' in body['message']
    assert _states(app, world)['by_r2'] == 'good'


@pytest.mark.parametrize('gone', ['the cross-certificate', 'its issuer'])
def test_an_approval_leaves_out_what_can_no_longer_be_revoked(app, auth_client, create_user, world, held, gone):
    """The CA and the rest are revoked all the same: an urgent revocation is not lost for one certificate."""
    operator, _ = _login(app, create_user)
    wanted = [fingerprint(world.by_r2), fingerprint(world.current)]
    approval_id = _revoke(operator, world, reason='keyCompromise', certificates=wanted)['data']['approval_id']
    with app.app_context():
        row = db.session.get(CACrossCertificate, world.ids['r2'])
        if gone == 'its issuer':
            db.session.get(CA, world.r2).subject = 'CN=Renamed'
            db.session.get(CA, world.r2).crt = b64(make_cert('Renamed', new_key()))
        else:
            db.session.delete(row)
        db.session.commit()
    _approve(auth_client, approval_id)
    with app.app_context():
        assert ocsp_status(world.r1, world.renewed) == ocsp_status(world.r1, world.current) == 'revoked'


# --- Concurrency

def test_a_certificate_installed_before_the_lock_is_the_one_revoked(app, auth_client, world, monkeypatch):
    """The CA is renewed while its revocation is asked: the number published is that of the certificate it holds."""
    from datetime import datetime, timedelta, timezone
    from tests.test_ca_completion_lock import _race
    third = world.sign('r1', days=330, not_before=datetime.now(timezone.utc) - timedelta(hours=1))
    raced = _race(monkeypatch, world.ca, crt=b64(third), serial_number=str(third.serial_number))
    _revoke(auth_client, world, reason='superseded')
    assert raced
    with app.app_context():
        assert ocsp_status(world.r1, third) == 'revoked'
        assert RevokedSerial.query.filter_by(serial_number=str(world.renewed.serial_number)).count() == 0


def test_a_cross_certificate_revoked_before_the_lock_is_not_revoked_twice(app, auth_client, world, monkeypatch):
    from sqlalchemy import update
    from services import import_service
    xid, real = world.ids['r2'], import_service.lock_ca_row

    def revoked_meanwhile(ca_id):
        db.session.execute(update(CACrossCertificate.__table__).where(
            CACrossCertificate.__table__.c.id == xid).values(revoked=True, revoke_reason='superseded'))
        db.session.commit()
        return real(ca_id)
    monkeypatch.setattr(import_service, 'lock_ca_row', revoked_meanwhile)
    r = auth_client.post(f'/api/v2/cas/{world.ca}/cross-certificates/{xid}/revoke', json={'reason': 'keyCompromise'})
    assert r.status_code == 409, r.data
    with app.app_context():
        assert db.session.get(CACrossCertificate, xid).revoke_reason == 'superseded'


@pytest.mark.parametrize('path', ['revoke', 'key-certificates/revoke', 'cross'])
def test_a_deadlock_answers_409_try_again(app, auth_client, world, monkeypatch, path):
    from tests.test_ca_completion_lock import _deadlock
    _deadlock(monkeypatch)
    body = {'certificates': [fingerprint(world.by_r2)]}
    if path == 'cross':
        path, body = f"cross-certificates/{world.ids['r2']}/revoke", {}
    answer = _revoke(auth_client, world, 409, path=path, reason='superseded', **body)
    assert 'Try again' in answer['message']
    monkeypatch.undo()
    assert _states(app, world) == dict.fromkeys(('renewed', 'current', 'by_r2'), 'good')


def test_an_unpublished_revocation_of_the_ca_says_its_cause_once_beside_the_other_issuers(
        app, auth_client, world, monkeypatch):
    """The CA's own state comes with its cause; the warning about its parent does not repeat it."""
    from services.crl import generation
    from services.hsm.base_provider import HsmError

    def down(ca, cert):
        raise HsmError('PIN 1234 refused')
    with app.app_context():
        for root in (world.r1, world.r2):
            db.session.get(CA, root).cdp_enabled = True
        db.session.commit()
        from services.crl_service import CRLService
        CRLService.generate_crl(world.r1, username='test')
    monkeypatch.setattr(generation, '_signing_key_for', down)
    body = _revoke(auth_client, world, reason='keyCompromise')
    data = body['data']
    assert data['revocation_publication']['cause'] == 'hsm_unreachable'
    assert set(data['warning_codes']) == {'parent_crl_not_regenerated', 'other_crl_not_regenerated'}
    assert body['message'].count('the HSM that holds the key') == 1 and 'could not be regenerated' in body['message']
    assert "parent CA '" not in body['message'] and '1234' not in body['message']
    with app.app_context():
        told = AuditLog.query.filter_by(action='revocation_not_published', resource_type='ca', resource_id=str(world.ca)).count()
        assert told == 1 + len(data['key_certificates']['revoked'])

"""A renewal in place keeps the certificate and key it replaces, and revokes it only when it is told to or
when every deployment has put the new one in service (services/cert/versions.py)."""
import base64
import json
import uuid
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, AuditLog, Certificate, DeployBinding, DeployDelivery, DeployTarget, RevokedSerial, SystemConfig, db
from services.cert import versions
from services.cert.versions import AFTER_DAYS, AFTER_DEPLOYMENT, GRACE, KEEP, NOW, Choice
from tests.test_deploy_hooks import _FakeSSH
from tests.test_renewal_in_place import _pkcs8, _refusal, _renew, _state, ca, leaf, rows  # noqa: F401
from utils.datetime_utils import utc_now
from utils.key_codec import load_pem_bytes
from utils.serial_format import serial_to_int


@pytest.fixture
def fake_ssh(monkeypatch):
    return _FakeSSH(monkeypatch)


@pytest.fixture
def deploy(app, leaf):  # noqa: F811
    """Bind a certificate to a target of its own; everything is dropped after the test."""
    made = []

    def bind(cid, *, reload_command='reload', kind='ssh', enabled=True):
        from security.encryption import encrypt_text
        with app.app_context():
            target = DeployTarget(name=f'versions-{uuid.uuid4().hex[:8]}', kind=kind, host='h.test', port=22, username='u',
                                  private_key=encrypt_text('k'), url='https://h.test/x', created_by='admin')
            db.session.add(target)
            db.session.flush()
            binding = DeployBinding(target_id=target.id, certificate_id=cid, cert_path='/c.pem',
                                    reload_command=reload_command, enabled=enabled)
            db.session.add(binding)
            db.session.commit()
            made.append(target.id)
            return binding.id
    yield bind
    with app.app_context():
        db.session.rollback()
        for binding in DeployBinding.query.filter(DeployBinding.target_id.in_(made)).all():
            DeployDelivery.query.filter_by(binding_id=binding.id).delete()
            db.session.delete(binding)
        db.session.flush()
        DeployTarget.query.filter(DeployTarget.id.in_(made)).delete()
        db.session.commit()


@pytest.fixture
def default(app):
    """Set the instance's default for one test."""
    def save(policy, days=None):
        with app.app_context():
            for key, value in ((versions.DEFAULT_KEY, policy), (versions.DEFAULT_DAYS_KEY, days)):
                if value is not None:
                    db.session.add(SystemConfig(key=key, value=str(value)))
            db.session.commit()
    yield save
    with app.app_context():
        SystemConfig.query.filter(SystemConfig.key.in_((versions.DEFAULT_KEY, versions.DEFAULT_DAYS_KEY))).delete()
        db.session.commit()


def _versions(app, cid):
    with app.app_context():
        return [v.to_dict() | {'prv': v.prv, 'crt': v.crt} for v in versions.versions_of(cid)]


def _deliver(binding):
    from services.deploy.service import DeployService
    delivery = DeployDelivery(binding_id=binding.id, event_type='certificate.renewed', status='pending',
                              attempts=1, max_attempts=3, triggered_by='test')
    db.session.add(delivery)
    db.session.commit()
    done = DeployService.execute_delivery(delivery)
    db.session.commit()
    return done


def _push(app, cid):
    """Deliver the certificate to each of its bindings, as the queue does."""
    with app.app_context():
        return [_deliver(binding) for binding in DeployBinding.query.filter_by(certificate_id=cid, enabled=True).all()]


def _pass(app, after=timedelta(0), monkeypatch=None):
    """One pass of the scheduled task, *after* from now."""
    with app.app_context():
        if after:
            real = versions.cluster_utc_now
            with monkeypatch.context() as m:
                m.setattr(versions, 'cluster_utc_now', lambda *a: real() + after)
                return versions.process_previous_versions()
        return versions.process_previous_versions()


def _ocsp(app, ca_id, serial):
    from services.ocsp_service import OCSPService
    with app.app_context():
        return OCSPService().generate_response(db.session.get(CA, ca_id), serial_to_int(serial))[1]


# --------------------------------------------------------------- nothing is overwritten

def test_the_replaced_certificate_becomes_a_row_with_its_key(app, ca, leaf):  # noqa: F811
    cid = leaf()
    before = _state(app, cid)
    _renew(app, cid)
    after = _state(app, cid)
    assert (after['id'], after['refid']) == (before['id'], before['refid'])
    [old] = _versions(app, cid)
    assert (old['crt'], old['serial_number'], old['valid_to'][:19]) == (
        before['crt'], before['serial'], before['valid_to'].isoformat()[:19])
    assert old['archived'] and not old['revoked'] and old['version_of_id'] == cid and old['caref'] == ca['refid']
    assert old['refid'] != before['refid']
    with app.app_context():
        row = db.session.get(Certificate, old['id'])
        key = serialization.load_pem_private_key(load_pem_bytes(row.prv, context='t'), None)
        held = versions.x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        assert key.public_key() == held.public_key()
        assert row.subject_holder == f"cert:{before['refid']}"


def test_every_earlier_certificate_names_the_record_that_goes_on(app, leaf):  # noqa: F811
    cid = leaf()
    serials = [_state(app, cid)['serial']]
    for _ in range(2):
        _renew(app, cid)
        serials.append(_state(app, cid)['serial'])
    kept = _versions(app, cid)
    assert [v['serial_number'] for v in kept] == [serials[1], serials[0]]
    assert {v['version_of_id'] for v in kept} == {cid} and len(set(serials)) == 3
    # When each was issued: the record's creation, then its first renewal
    assert kept[0]['created_at'] > kept[1]['created_at']


def test_its_scts_and_files_follow_it(app, leaf):  # noqa: F811
    from utils.file_naming import cert_cert_path
    cid = leaf()
    with app.app_context():
        db.session.add(SystemConfig(key=f'cert_scts_{cid}', value='[{"log": "old"}]'))
        db.session.commit()
    before = _state(app, cid)
    _renew(app, cid)
    [old] = _versions(app, cid)
    with app.app_context():
        scts = SystemConfig.query.filter_by(key=f"cert_scts_{old['id']}").one()
        assert scts.value == '[{"log": "old"}]'
        path = cert_cert_path(db.session.get(Certificate, old['id']))
        assert path.read_bytes() == base64.b64decode(before['crt'])
        db.session.delete(scts)
        db.session.commit()


def test_a_ca_with_unique_subjects_renews_twice(app, ca, leaf):  # noqa: F811
    with app.app_context():
        db.session.get(CA, ca['id']).enforce_unique_subject = True
        db.session.commit()
    cid = leaf()
    for _ in range(3):
        _renew(app, cid)
    assert len(_versions(app, cid)) == 3 and _state(app, cid)['renewed_times'] == 3


def test_an_earlier_certificate_is_not_renewed(app, leaf):  # noqa: F811
    cid = leaf()
    _renew(app, cid)
    refused = _refusal(app, _versions(app, cid)[0]['id'])
    assert (refused.status, 'renew the current certificate' in refused.message) == (409, True)


def test_a_key_recorded_as_compromised_is_revoked_not_renewed(app, leaf, rows):  # noqa: F811
    key = ec.generate_private_key(ec.SECP256R1())
    cid, twin = leaf(key=key), leaf(key=key)
    with app.app_context():
        from services.cert_service import CertificateService
        CertificateService.revoke_certificate(twin, 'keyCompromise', username='admin')
    refused = _refusal(app, cid)
    assert refused.status == 409 and refused.message.startswith('The key of this certificate was revoked as compromised: issue a new certificate')
    assert _versions(app, cid) == []


# --------------------------------------------------------------- nothing is revoked unasked

def test_without_deployment_the_old_certificate_stays_valid(app, ca, leaf, monkeypatch):  # noqa: F811
    cid = leaf()
    old = _state(app, cid)['serial']
    _renew(app, cid)
    [version] = _versions(app, cid)
    assert (version['old_certificate_policy'], version['planned_revocation_at']) == (KEEP, None)
    _pass(app, timedelta(days=5), monkeypatch)
    assert _ocsp(app, ca['id'], old) == 'good'
    with app.app_context():
        assert RevokedSerial.query.filter_by(serial_number=old).count() == 0


@pytest.mark.parametrize('how', [{'reload_command': None}, {'kind': 'http', 'reload_command': 'true'}])
def test_a_deployment_that_reloads_nothing_proves_nothing(app, leaf, deploy, how):  # noqa: F811
    cid = leaf()
    deploy(cid)
    deploy(cid, **how)
    _renew(app, cid)
    assert _versions(app, cid)[0]['old_certificate_policy'] == KEEP
    with app.app_context():
        assert versions.deployment_proof(cid) == 'no_reload'


def test_revoked_once_every_deployment_reloaded_the_new_one(app, ca, leaf, deploy, fake_ssh, monkeypatch):  # noqa: F811
    cid = leaf()
    deploy(cid), deploy(cid)
    old = _state(app, cid)['serial']
    _push(app, cid)  # the certificate about to be replaced: proves nothing of the next one
    _renew(app, cid)
    assert _versions(app, cid)[0]['old_certificate_policy'] == AFTER_DEPLOYMENT
    assert _pass(app) == {'confirmed': 0, 'revoked': 0}
    fake_ssh.reload_result = (1, 'refused')
    _push(app, cid)
    assert _pass(app)['confirmed'] == 0
    fake_ssh.reload_result = (0, '')
    _push(app, cid)
    assert _pass(app) == {'confirmed': 1, 'revoked': 0}
    [version] = _versions(app, cid)
    assert version['replacement_deployed_at'] and version['planned_revocation_at'] and not version['revoked']
    assert _ocsp(app, ca['id'], old) == 'good'
    assert _pass(app, GRACE - timedelta(minutes=5), monkeypatch)['revoked'] == 0
    assert _pass(app, GRACE + timedelta(minutes=5), monkeypatch)['revoked'] == 1
    assert _pass(app, GRACE + timedelta(minutes=5), monkeypatch)['revoked'] == 0
    assert _ocsp(app, ca['id'], old) == 'revoked'
    with app.app_context():
        record = RevokedSerial.query.filter_by(serial_number=old).one()
        assert (record.revoke_reason, record.certificate_id) == ('superseded', version['id'])
        assert AuditLog.query.filter_by(action='cert_revoked', resource_id=str(version['id'])).count() == 1
    assert _state(app, cid)['revoked'] is False


def test_a_delivery_of_the_old_certificate_ending_last_proves_nothing(app, leaf, deploy, fake_ssh):  # noqa: F811
    cid = leaf()
    binding = deploy(cid)
    _push(app, cid)
    _renew(app, cid)
    with app.app_context():
        # Read before the renewal, pushed after the one it queued
        before = DeployDelivery.query.filter_by(binding_id=binding, status='delivered').one()
        db.session.add(DeployDelivery(binding_id=binding, event_type='manual', status='delivered', attempts=1,
                                      detail=before.detail))
        db.session.commit()
    assert _pass(app)['confirmed'] == 0
    _push(app, cid)
    assert _pass(app)['confirmed'] == 1


def test_a_delivery_made_before_the_reload_command_proves_nothing(app, leaf, deploy, fake_ssh):  # noqa: F811
    cid = leaf()
    binding = deploy(cid)
    _renew(app, cid)
    for command in (None, 'systemctl reload web'):
        with app.app_context():
            db.session.get(DeployBinding, binding).reload_command = command
            db.session.commit()
        if command is None:
            _push(app, cid)
    assert _pass(app)['confirmed'] == 0


def test_a_revocation_that_waits_for_a_deployment_can_be_cancelled(app, auth_client, leaf, deploy, fake_ssh, monkeypatch):  # noqa: F811
    cid = leaf()
    deploy(cid)
    _renew(app, cid)
    version = _versions(app, cid)[0]
    assert (version['old_certificate_policy'], version['planned_revocation_at']) == (AFTER_DEPLOYMENT, None)
    url = f"/api/v2/certificates/{version['id']}/planned-revocation"
    assert auth_client.delete(url).status_code == 200
    assert auth_client.delete(url).status_code == 409
    _push(app, cid)
    assert _pass(app)['confirmed'] == 1
    assert _pass(app, GRACE * 2, monkeypatch)['revoked'] == 0


def test_one_deployment_left_behind_holds_the_revocation(app, leaf, deploy, fake_ssh, monkeypatch):  # noqa: F811
    cid = leaf()
    first, _second = deploy(cid), deploy(cid)
    _renew(app, cid)
    _push(app, cid)
    with app.app_context():
        # The second one's last delivery is still to be made
        db.session.add(DeployDelivery(binding_id=_second, event_type='manual', status='pending', attempts=0))
        db.session.commit()
    assert _pass(app)['confirmed'] == 0
    with app.app_context():
        DeployDelivery.query.filter_by(binding_id=_second).delete()
        db.session.delete(db.session.get(DeployBinding, _second))
        db.session.commit()
    assert _pass(app)['confirmed'] == 1 and first


@pytest.mark.parametrize('what', ['binding', 'server'])
def test_a_paused_deployment_may_still_serve_the_old_certificate(app, auth_client, leaf, deploy, fake_ssh, what):  # noqa: F811
    """Paused before the renewal or after: nothing proves its server dropped it until it is delivered again."""
    cid = leaf()
    deploy(cid)
    paused = deploy(cid)

    def switch(enabled):
        with app.app_context():
            binding = db.session.get(DeployBinding, paused)
            (binding if what == 'binding' else binding.target).enabled = enabled
            db.session.commit()
    _push(app, cid)
    switch(False)
    assert auth_client.get(f'/api/v2/certificates/{cid}').get_json()['data']['old_certificate_default']['deployment'] == 'paused'
    _renew(app, cid)
    [version] = _versions(app, cid)
    assert version['old_certificate_policy'] == AFTER_DEPLOYMENT
    with app.app_context():
        for binding in DeployBinding.query.filter(DeployBinding.certificate_id == cid, DeployBinding.id != paused):
            _deliver(binding)
    assert _pass(app)['confirmed'] == 0
    switch(True)
    _push(app, cid)
    assert _pass(app)['confirmed'] == 1


def test_after_a_number_of_days(app, ca, leaf, monkeypatch):  # noqa: F811
    cid = leaf(days=30)
    old = _state(app, cid)['serial']
    _renew(app, cid, old_certificate=Choice(AFTER_DAYS, 3))
    [version] = _versions(app, cid)
    assert version['old_certificate_policy'] == AFTER_DAYS and version['planned_revocation_at'] is not None
    assert _pass(app, timedelta(days=2), monkeypatch)['revoked'] == 0
    assert _pass(app, timedelta(days=3, minutes=1), monkeypatch)['revoked'] == 1
    assert _ocsp(app, ca['id'], old) == 'revoked'
    # Past its end first: nothing to plan
    other = leaf(days=2)
    _renew(app, other, old_certificate=Choice(AFTER_DAYS, 3))
    assert _versions(app, other)[0]['old_certificate_policy'] == KEEP


def test_a_pass_publishes_one_crl_for_what_it_revoked(app, ca, leaf, monkeypatch):  # noqa: F811
    from models.crl import CRLMetadata
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled, row.delta_crl_enabled = True, False
        db.session.commit()
    cids = [leaf(), leaf()]
    olds = [_state(app, cid)['serial'] for cid in cids]
    for cid in cids:
        _renew(app, cid, old_certificate=Choice(AFTER_DAYS, 1))
    with app.app_context():
        before = CRLMetadata.query.filter_by(ca_id=ca['id']).count()
    assert _pass(app, timedelta(days=1, minutes=1), monkeypatch)['revoked'] == 2
    with app.app_context():
        crls = CRLMetadata.query.filter_by(ca_id=ca['id']).order_by(CRLMetadata.id).all()
        assert len(crls) == before + 1
        listed = versions.x509.load_pem_x509_crl(crls[-1].crl_pem.encode())
        assert all(listed.get_revoked_certificate_by_serial_number(serial_to_int(old)) for old in olds)


def test_now_revokes_with_the_renewal(app, ca, leaf):  # noqa: F811
    cid = leaf()
    old = _state(app, cid)['serial']
    result = _renew(app, cid, old_certificate=Choice(NOW))
    [version] = _versions(app, cid)
    assert result['revoked_versions'] == [version['id']] and version['revoked']
    assert (version['revoke_reason'], version['planned_revocation_at']) == ('superseded', None)
    assert _ocsp(app, ca['id'], old) == 'revoked'


def test_a_revocation_that_fails_is_taken_by_the_next_pass(app, leaf, monkeypatch):  # noqa: F811
    from services.cert.mixins.lifecycle import LifecycleMixin

    def broken(*_a, **_k):
        raise RuntimeError('database is locked')
    cid = leaf()
    with monkeypatch.context() as m:
        m.setattr(LifecycleMixin, 'revoke_certificate', staticmethod(broken))
        assert _renew(app, cid, old_certificate=Choice(NOW))['revoked_versions'] == []
    assert _versions(app, cid)[0]['planned_revocation_at'] is not None
    assert _pass(app)['revoked'] == 1 and _versions(app, cid)[0]['revoked']


def test_a_ca_that_cannot_sign_its_crl_keeps_the_revocation(app, ca, leaf, monkeypatch):  # noqa: F811
    from services.crl import CRLService

    def broken(*_a, **_k):
        raise RuntimeError('HSM away')
    with app.app_context():
        db.session.get(CA, ca['id']).cdp_enabled = True
        db.session.commit()
    cid = leaf()
    old = _state(app, cid)['serial']
    with monkeypatch.context() as m:
        m.setattr(CRLService, 'generate_crl', staticmethod(broken))
        _renew(app, cid, old_certificate=Choice(NOW))
    with app.app_context():
        crl = CRLService.generate_crl(ca['id'], username='test')
        listed = versions.x509.load_pem_x509_crl(crl.crl_pem.encode())
        assert listed.get_revoked_certificate_by_serial_number(serial_to_int(old)) is not None


@pytest.mark.parametrize('state', ['revoked', 'expired', 'cancelled'])
def test_the_pass_leaves_what_needs_nothing_more(app, leaf, monkeypatch, state):  # noqa: F811
    from services.cert_service import CertificateService
    cid = leaf()
    _renew(app, cid, old_certificate=Choice(AFTER_DAYS, 1))
    vid = _versions(app, cid)[0]['id']
    with app.app_context():
        if state == 'revoked':
            CertificateService.revoke_certificate(vid, 'cessationOfOperation', username='admin')
        elif state == 'expired':
            db.session.get(Certificate, vid).valid_to = utc_now() - timedelta(minutes=1)
        else:
            assert versions.cancel_planned_revocation(vid)
        db.session.commit()
    assert _pass(app, timedelta(days=2), monkeypatch)['revoked'] == 0
    [version] = _versions(app, cid)
    assert version['revoke_reason'] == ('cessationOfOperation' if state == 'revoked' else None)


def test_a_cancellation_under_way_wins_over_the_pass(app, leaf):  # noqa: F811
    """The pass listed the row as due; the operator's cancellation commits before its turn."""
    cid = leaf()
    _renew(app, cid, old_certificate=Choice(AFTER_DAYS, 1))
    vid = _versions(app, cid)[0]['id']
    with app.app_context():
        assert versions.cancel_planned_revocation(vid)
        db.session.commit()
        assert versions.revoke_due(vid) is False
        assert not db.session.get(Certificate, vid).revoked


def test_the_default_is_the_instance_setting(app, auth_client, leaf, default):  # noqa: F811
    seen = auth_client.get('/api/v2/settings/auto-renewal').get_json()['data']
    assert seen['old_certificate'] == AFTER_DEPLOYMENT and 'old_certificate_days' not in seen
    default(NOW)
    cid = leaf()
    _renew(app, cid)
    assert _versions(app, cid)[0]['revoked']


def test_both_members_of_a_pair_keep_their_earlier_certificate(app, auth_client, create_ca):
    from tests.test_related_certificates_pair import _pair
    a, b = _pair(auth_client, create_ca, 'versions-pair.example.com')
    with app.app_context():
        versions_kept = _renew(app, a['id'], old_certificate=Choice(NOW))['revoked_versions']
    kept = [_versions(app, m['id']) for m in (a, b)]
    assert [len(k) for k in kept] == [1, 1] and all(k[0]['revoked'] for k in kept)
    assert sorted(versions_kept) == sorted(k[0]['id'] for k in kept)
    assert [_state(app, m['id'])['revoked'] for m in (a, b)] == [False, False]


# --------------------------------------------------------------- the record is revoked, or goes

@pytest.mark.parametrize('rekey, reason, expected', [
    (False, 'keyCompromise', 'keyCompromise'), (True, 'keyCompromise', 'superseded'),
    (True, 'cessationOfOperation', 'cessationOfOperation'), (True, 'certificateHold', 'certificateHold')])
def test_revoking_the_record_revokes_its_earlier_certificates(app, ca, leaf, rekey, reason, expected):  # noqa: F811
    from services.cert_service import CertificateService
    cid = leaf()
    old = _state(app, cid)['serial']
    _renew(app, cid, rekey=rekey)
    with app.app_context():
        CertificateService.revoke_certificate(cid, reason, username='admin')
    assert _versions(app, cid)[0]['revoke_reason'] == expected
    assert _ocsp(app, ca['id'], old) == 'revoked'


def test_deleting_the_record_keeps_its_earlier_certificates(app, leaf, rows):  # noqa: F811
    from services.cert_service import CertificateService
    cid = leaf()
    _renew(app, cid)
    vid = _versions(app, cid)[0]['id']
    with app.app_context():
        assert CertificateService.delete_certificate(cid, username='admin')
        row = db.session.get(Certificate, vid)
        assert row.archived and row.version_of_id is None and row.prv


# --------------------------------------------------------------- the API

def _post(client, url, body=None):
    return client.post(url, data=json.dumps(body or {}), content_type='application/json')


def test_the_renew_route_takes_the_choice_and_says_what_it_did(app, auth_client, leaf):  # noqa: F811
    cid = leaf()
    old = _state(app, cid)['serial']
    answer = _post(auth_client, f'/api/v2/certificates/{cid}/renew',
                   {'old_certificate': 'after_days', 'old_certificate_days': 5}).get_json()['data']
    previous = answer['previous_version']
    assert (previous['serial_number'], previous['old_certificate_policy'], previous['status']) == (
        old, 'after_days', 'expiring')
    listed = auth_client.get(f'/api/v2/certificates/{cid}/versions').get_json()['data']
    assert [v['id'] for v in listed] == [previous['id']] and listed[0]['deployment'] == 'no_deployment'
    cancelled = auth_client.delete(f"/api/v2/certificates/{previous['id']}/planned-revocation")
    assert cancelled.status_code == 200 and cancelled.get_json()['data']['planned_revocation_at'] is None
    assert auth_client.delete(f"/api/v2/certificates/{previous['id']}/planned-revocation").status_code == 409
    detail = auth_client.get(f"/api/v2/certificates/{previous['id']}").get_json()['data']
    assert detail['current_version']['id'] == cid
    detail = auth_client.get(f'/api/v2/certificates/{cid}').get_json()['data']
    assert detail['previous_versions'] == {'total': 1, 'valid': 1}
    assert detail['old_certificate_default'] == {
        'old_certificate': 'after_deployment', 'deployment': 'no_deployment', 'held_by': None}


@pytest.mark.parametrize('body', [
    {'old_certificate': 'later'}, {'old_certificate': 'after_days', 'old_certificate_days': 0},
    {'old_certificate': 'after_days', 'old_certificate_days': '5'}, {'old_certificate': 'keep', 'old_certificate_days': 5},
    {'old_certificate_days': 5}, {'old_certificate': ['keep']}])
def test_a_choice_that_reads_wrong_is_refused(app, auth_client, leaf, body):  # noqa: F811
    cid = leaf()
    assert _post(auth_client, f'/api/v2/certificates/{cid}/renew', body).status_code == 400
    assert _post(auth_client, '/api/v2/certificates/bulk/renew', {'ids': [cid], **body}).status_code == 400
    assert auth_client.patch('/api/v2/settings/auto-renewal', json=body).status_code == 400
    assert _state(app, cid)['renewed_times'] == 0


def test_the_bulk_route_and_the_setting_take_it_too(app, auth_client, leaf, default):  # noqa: F811
    default(KEEP)
    one, two = leaf(), leaf()
    assert _post(auth_client, '/api/v2/certificates/bulk/renew',
                 {'ids': [one, two], 'old_certificate': 'now'}).status_code == 200
    assert all(_versions(app, c)[0]['revoked'] for c in (one, two))
    saved = auth_client.patch('/api/v2/settings/auto-renewal',
                              json={'old_certificate': 'after_days', 'old_certificate_days': 9}).get_json()['data']
    assert (saved['old_certificate'], saved['old_certificate_days']) == ('after_days', 9)
    with app.app_context():
        assert versions.default_choice() == Choice(AFTER_DAYS, 9)
    # The days alone change those of the choice saved; with another choice they mean nothing
    url = '/api/v2/settings/auto-renewal'
    assert auth_client.patch(url, json={'old_certificate_days': 21}).get_json()['data']['old_certificate_days'] == 21
    assert auth_client.patch(url, json={'old_certificate': 'keep'}).get_json()['data']['old_certificate'] == 'keep'
    assert auth_client.patch(url, json={'old_certificate_days': 5}).status_code == 400


def test_the_revoke_route_may_keep_them(app, auth_client, leaf):  # noqa: F811
    cid = leaf()
    _renew(app, cid)
    answer = _post(auth_client, f'/api/v2/certificates/{cid}/revoke', {'reason': 'superseded', 'revoke_previous': False})
    assert answer.status_code == 200
    assert _state(app, cid)['revoked'] and not _versions(app, cid)[0]['revoked']


# --------------------------------------------------------------- what a batch says of its CRL

def _told(app, version_id):
    with app.app_context():
        return AuditLog.query.filter_by(
            action='revocation_not_published', resource_type='certificate', resource_id=str(version_id)).count()


def test_an_old_certificate_revoked_and_listed_is_not_said_unpublished(app, ca, leaf):  # noqa: F811
    """The CRL of a batch is signed at its end: the revocation is judged against that one."""
    with app.app_context():
        db.session.get(CA, ca['id']).cdp_enabled = True
        db.session.commit()
    cid = leaf()
    _renew(app, cid, old_certificate=Choice(NOW))
    [old] = _versions(app, cid)
    assert old['revoked'] and _told(app, old['id']) == 0


def test_an_old_certificate_no_crl_lists_is_said_unpublished_once(app, ca, leaf, monkeypatch):  # noqa: F811
    from services.crl import generation
    with app.app_context():
        db.session.get(CA, ca['id']).cdp_enabled = True
        db.session.commit()
    cid = leaf()

    def down(*a):
        raise RuntimeError('no key')
    monkeypatch.setattr(generation, '_signing_key_for', down)
    _renew(app, cid, old_certificate=Choice(NOW))
    [old] = _versions(app, cid)
    assert old['revoked'] and _told(app, old['id']) == 1

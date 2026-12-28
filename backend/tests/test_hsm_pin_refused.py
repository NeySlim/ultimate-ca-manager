"""A module that refuses its PIN is asked once: most tokens lock, or erase themselves, after a few refusals."""
import json
import uuid

import pytest

from models import HsmProvider, db
from tests.hsm_module_support import ask_ocsp, hsm_ca, issue, module, needs_module  # noqa: F401

pytestmark = [needs_module, pytest.mark.usefixtures('drop_new_config_rows', 'drop_new_cas_and_certificates')]


def _provider(client, provider_id):
    return client.get(f'/api/v2/hsm/providers/{provider_id}').get_json()['data']


def _audited(app, action, provider_id):
    from models.audit_log import AuditLog
    with app.app_context():
        return [(row.success, row.details) for row in AuditLog.query.filter_by(
            action=action, resource_id=str(provider_id), resource_type='hsm_provider').order_by(AuditLog.id)]


@pytest.fixture
def refused(app, auth_client, client, module):  # noqa: F811
    """An authority whose module took another PIN, after the one refusal UCM gets."""
    provider_id, ca = hsm_ca(auth_client, module)
    assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'
    module.change_pin('9999')
    before = module.logins()
    ask_ocsp(app, client, ca['id'])
    assert module.logins() == before + 1
    return provider_id, ca


def test_anonymous_requests_make_one_attempt_in_all(app, client, module, refused):  # noqa: F811
    provider_id, ca = refused
    before = module.logins()
    for _ in range(12):
        # RFC 6960 section 2.3: the responder works and cannot sign for now
        assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
    assert module.logins() == before


def test_no_page_and_no_task_tries_again(app, auth_client, module, refused):  # noqa: F811
    provider_id, ca = refused
    before = module.logins()
    assert issue(auth_client, ca['id']).status_code == 503
    assert auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate").status_code == 503
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/sync').status_code == 503
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={
        'label': 'k', 'algorithm': 'EC-P256'}).status_code == 503
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/test')
    assert r.status_code == 400 and r.get_json()['details']['reason'] == 'suspended'
    with app.app_context():
        from services.crl_scheduler_task import CRLSchedulerTask
        CRLSchedulerTask.execute()
    assert module.logins() == before


def test_the_provider_says_why_and_since_when(app, auth_client, refused):
    provider_id, _ca = refused
    provider = _provider(auth_client, provider_id)
    assert provider['suspended'] is True
    assert provider['failure_cause'] == 'credentials_refused' and provider['failing_since']
    assert provider['status'] == 'error' and 'PIN' in provider['error_message']
    listed = auth_client.get('/api/v2/hsm/providers').get_json()['data']
    assert next(p for p in listed if p['id'] == provider_id)['suspended'] is True
    assert len(_audited(app, 'hsm_provider_suspended', provider_id)) == 1


def test_the_pin_is_nowhere(app, auth_client, client, module, caplog):  # noqa: F811
    # Four digits turn up in a log by chance: a serial number, a duration
    secret, new = (f'zq{uuid.uuid4().hex[:10]}' for _ in range(2))
    module.change_pin(secret)
    caplog.set_level('DEBUG')
    provider_id, ca = hsm_ca(auth_client, module, pin=secret)
    module.change_pin(new)
    ask_ocsp(app, client, ca['id'])
    answers = [issue(auth_client, ca['id']).data,
               auth_client.post(f'/api/v2/hsm/providers/{provider_id}/retry').data,
               json.dumps(_provider(auth_client, provider_id)).encode()]
    assert not any(secret.encode() in answer for answer in answers)
    assert secret not in caplog.text and new not in caplog.text
    assert secret not in str(_audited(app, 'hsm_provider_suspended', provider_id))


def test_a_new_process_does_not_try_either(app, client, module, refused):  # noqa: F811
    """What stops the attempts is on record, not in the memory of the process that was refused."""
    from services.hsm import module_lane
    module_lane.forget()
    before = module.logins()
    assert ask_ocsp(app, client, refused[1]['id']) == 'TRY_LATER'
    assert module.logins() == before


def test_a_new_pin_lifts_the_suspension(app, auth_client, client, module, refused):  # noqa: F811
    provider_id, ca = refused
    r = auth_client.put(f'/api/v2/hsm/providers/{provider_id}', json={'config': module.config(pin='9999')})
    assert r.status_code == 200 and r.get_json()['data']['suspended'] is False
    assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'


@pytest.mark.parametrize('change', [
    {'name': 'renamed'}, {'certification': 'other'}, {'pin': '***'}, {'pin': '1234'}, {'timeout': 20}, {'blank': ''}])
def test_a_change_that_keeps_the_pin_does_not(app, auth_client, client, module, refused, change):  # noqa: F811
    provider_id, ca = refused
    body = dict(change)
    if 'pin' in change:
        body = {'config': module.config(pin=change['pin'])}
    elif 'blank' in change:
        body = {'config': module.config(pin='***', slot_index='', hsm_user=None)}
    elif 'timeout' in change:
        body = {'config': module.config(pin='***', call_timeout=change['timeout'])}
    elif 'name' in change:
        body['name'] = f'renamed-{uuid.uuid4().hex[:6]}'
    before = module.logins()
    r = auth_client.put(f'/api/v2/hsm/providers/{provider_id}', json=body)
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['suspended'] is True
    assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
    assert module.logins() == before


def test_a_retry_is_one_attempt_and_an_accepted_pin_resumes(app, auth_client, client, module, refused):  # noqa: F811
    provider_id, ca = refused
    before = module.logins()
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/retry')
    assert r.status_code == 400 and r.get_json()['details']['reason'] == 'credentials_refused'
    assert module.logins() == before + 1
    assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
    assert module.logins() == before + 1
    # The administrator put the PIN UCM holds back on the token
    module.change_pin('1234')
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/retry')
    assert r.status_code == 200, r.data
    provider = _provider(auth_client, provider_id)
    assert provider['suspended'] is False and provider['status'] == 'connected' and not provider['error_message']
    assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'
    assert [ok for ok, _ in _audited(app, 'hsm_provider_retried', provider_id)] == [False, True]


def test_a_retry_needs_the_write_permission(app, viewer_client, refused):
    assert viewer_client.post(f'/api/v2/hsm/providers/{refused[0]}/retry').status_code == 403


def test_a_test_with_a_wrong_pin_suspends(auth_client, module):  # noqa: F811
    r = auth_client.post('/api/v2/hsm/providers', json={
        'name': f'wrong-{uuid.uuid4().hex[:8]}', 'type': 'pkcs11', 'config': module.config(pin='0000')})
    provider_id = r.get_json()['data']['id']
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/test')
    assert r.status_code == 400 and r.get_json()['details']['reason'] == 'credentials_refused'
    assert 'PIN' in r.get_json()['message']
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/test').get_json()['details']['reason'] == 'suspended'
    assert module.logins() == 1


def test_a_route_with_words_of_its_own_names_the_refusal_too(app, auth_client, module):  # noqa: F811
    provider_id, _ca = hsm_ca(auth_client, module)
    r = auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={
        'label': f'ssh-{uuid.uuid4().hex[:6]}', 'algorithm': 'EC-P256', 'purpose': 'signing'})
    assert r.status_code == 201, r.data
    module.change_pin('9999')
    body = {'descr': f'SSH {uuid.uuid4().hex[:6]}', 'ca_type': 'user', 'hsm_key_id': r.get_json()['data']['id'],
            'allow_any_principal': True}
    r = auth_client.post('/api/v2/ssh/cas', json=body)
    assert r.status_code == 503 and 'refused its PIN' in r.get_json()['message'], r.data
    r = auth_client.post('/api/v2/ssh/cas', json=body)
    assert r.status_code == 503 and 'is suspended' in r.get_json()['message'], r.data


@pytest.mark.parametrize('pin, suspended', [('9999', False), ('1234', True)])
def test_a_restore_that_brings_another_pin_lifts_it(app, auth_client, module, refused, pin, suspended):  # noqa: F811
    from services.backup import BackupService
    provider_id, _ca = refused
    with app.app_context():
        row = db.session.get(HsmProvider, provider_id)
        archived = {'name': row.name, 'type': row.type, 'config': json.dumps(module.config(pin=pin))}
        results = {'hsm_providers': 0}
        BackupService()._restore_hsm_providers({'hsm_providers': [archived]}, results)
        db.session.commit()
        assert results['hsm_providers'] == 1
        assert db.session.get(HsmProvider, provider_id).suspended is suspended

"""SCEP auto-approval is not saved without a challenge password, profile or default endpoint:
the server refuses such enrollments (RFC 8894 §2.4 leaves the CA to reject or queue them, UCM
rejects in automatic mode). A state already saved so stays saveable and is flagged."""
import json
import uuid
from pathlib import Path

import pytest

from models import CA, SystemConfig, db
from models.scep import ScepProfile
from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

PROFILES = '/api/v2/scep/profiles'
ENV = 'UCM_SCEP_ALLOW_NO_CHALLENGE'


@pytest.fixture(autouse=True)
def _no_opt_in(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)


def _create(auth_client, ca, **fields):
    body = {'name': f'aa-{uuid.uuid4().hex[:8]}', 'ca_id': ca['id'], **fields}
    return auth_client.post(PROFILES, data=json.dumps(body), content_type='application/json')


def _update(auth_client, profile_id, method='patch', **fields):
    call = auth_client.put if method == 'put' else auth_client.patch
    return call(f'{PROFILES}/{profile_id}', data=json.dumps(fields), content_type='application/json')


def _refused(r, field='challenge_password'):
    assert r.status_code == 400, r.get_json()
    body = r.get_json()
    assert body['details']['reason'] == 'scep_challenge_required'
    assert body['details']['field'] == field
    return body


def _profile(app, profile_id):
    with app.app_context():
        db.session.expire_all()
        return db.session.get(ScepProfile, profile_id).to_dict()


class TestProfile:

    def test_create_auto_without_challenge_is_refused(self, app, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA create CA')
        with app.app_context():
            before = ScepProfile.query.count()
        body = _refused(_create(auth_client, ca, auto_approve=True))
        assert 'needs a challenge password' in body['message']
        with app.app_context():
            assert ScepProfile.query.count() == before

    def test_create_auto_with_challenge(self, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA create ok CA')
        r = _create(auth_client, ca, auto_approve=True, challenge_password='s3cret')
        assert r.status_code == 200, r.get_json()
        assert get_json(r)['data']['enrollment_blocked'] is None

    def test_manual_without_challenge_is_accepted(self, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA manual CA')
        r = _create(auth_client, ca, auto_approve=False)
        assert r.status_code == 200, r.get_json()

    def test_turning_auto_on_without_challenge_is_refused(self, app, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA patch on CA')
        pid = get_json(_create(auth_client, ca, auto_approve=False))['data']['id']
        _refused(_update(auth_client, pid, auto_approve=True))
        assert _profile(app, pid)['auto_approve'] is False

    def test_clearing_the_challenge_of_an_auto_profile_is_refused(self, app, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA clear CA')
        pid = get_json(_create(auth_client, ca, auto_approve=True, challenge_password='s3cret'))['data']['id']
        _refused(_update(auth_client, pid, challenge_password=''))
        assert _profile(app, pid)['challenge_set'] is True
        # Off and cleared together: the requests wait for approval
        r = _update(auth_client, pid, auto_approve=False, challenge_password='')
        assert r.status_code == 200, r.get_json()

    def test_the_opt_in_lets_auto_run_without_challenge(self, monkeypatch, app, auth_client, create_ca):
        monkeypatch.setenv(ENV, '1')
        ca = create_ca(cn='SCEP AA opt-in CA')
        pid = get_json(_create(auth_client, ca, auto_approve=False))['data']['id']
        r = _update(auth_client, pid, auto_approve=True)
        assert r.status_code == 200, r.get_json()
        assert get_json(r)['data']['enrollment_blocked'] is None

    def test_intune_needs_no_local_challenge(self, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA intune CA')
        r = _create(auth_client, ca, auto_approve=True, intune_enabled=True,
                    intune_tenant_id='contoso.onmicrosoft.com',
                    intune_client_id=f'client-{uuid.uuid4().hex[:8]}', intune_client_secret='secret-1')
        assert r.status_code == 200, r.get_json()
        prof = get_json(r)['data']
        assert prof['enrollment_blocked'] is None
        # Intune off leaves auto-approval with no challenge at all
        _refused(_update(auth_client, prof['id'], intune_enabled=False))

    def test_inherited_state_saves_back_and_is_flagged(self, app, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA inherited CA')
        prof = get_json(_create(auth_client, ca, auto_approve=False, description='before'))['data']
        with app.app_context():
            db.session.get(ScepProfile, prof['id']).auto_approve = True
            db.session.commit()
        listed = next(p for p in get_json(auth_client.get(PROFILES))['data'] if p['id'] == prof['id'])
        assert listed['enrollment_blocked'] == 'no_challenge'
        r = _update(auth_client, prof['id'], description='after')
        assert r.status_code == 200, r.get_json()
        assert get_json(r)['data']['enrollment_blocked'] == 'no_challenge'
        # The form's full PUT at the same values, the challenge left out as the form does
        full = {'name': prof['name'], 'url_slug': prof['url_slug'], 'description': 'again', 'ca_id': ca['id'],
                'template_id': None, 'auto_approve': True, 'enabled': True, 'intune_enabled': False,
                'intune_app_id': None, 'ra_enabled': False}
        r = _update(auth_client, prof['id'], method='put', **full)
        assert r.status_code == 200, r.get_json()
        # A blank challenge on a profile that has none changes nothing
        assert _update(auth_client, prof['id'], challenge_password='').status_code == 200

    def test_regenerating_the_challenge_clears_the_flag(self, app, auth_client, create_ca):
        ca = create_ca(cn='SCEP AA regen profile CA')
        pid = get_json(_create(auth_client, ca, auto_approve=False))['data']['id']
        with app.app_context():
            db.session.get(ScepProfile, pid).auto_approve = True
            db.session.commit()
        r = auth_client.post(f'{PROFILES}/{pid}/challenge/regenerate')
        assert r.status_code == 200, r.get_json()
        assert _profile(app, pid)['enrollment_blocked'] is None


def _cfg(key):
    row = SystemConfig.query.filter_by(key=key).first()
    return row.value if row else None


def _put(key, value):
    row = SystemConfig.query.filter_by(key=key).first()
    if value is None:
        if row is not None:
            db.session.delete(row)
    elif row is None:
        db.session.add(SystemConfig(key=key, value=value))
    else:
        row.value = value


@pytest.fixture
def global_scep(app, create_ca):
    """The default endpoint on a CA without a challenge, auto-approval off; restored after."""
    bare = create_ca(cn=f'SCEP AA global bare {uuid.uuid4().hex[:6]}')
    other = create_ca(cn=f'SCEP AA global other {uuid.uuid4().hex[:6]}')
    # Every key a PATCH of the whole configuration read back writes
    keys = ['scep_ca_id', 'scep_auto_approve', 'scep_enabled', 'scep_challenge_validity', 'scep_getcacert_chain',
            'scep_plain_http', 'scep_enforce_signing_time', 'scep_time_skew_minutes'] + [
        f'scep_challenge_{ca["id"]}{suffix}' for ca in (bare, other) for suffix in ('', '_generated_at')]
    with app.app_context():
        before = {key: _cfg(key) for key in keys}
        _put('scep_ca_id', str(bare['id']))
        _put('scep_auto_approve', 'false')
        db.session.commit()
    yield bare, other
    with app.app_context():
        for key, value in before.items():
            _put(key, value)
        db.session.commit()


def _interface_path():
    """Where the interface shows the challenge of the default CA, by the names it gives."""
    names = json.loads((Path(__file__).parents[2] / 'frontend/src/i18n/locales/en.json').read_text(encoding='utf-8'))
    return ' > '.join((names['common']['scep'], names['common']['settings'], names['scep']['serverSettings']))


class TestDefaultEndpoint:

    def test_auto_on_without_challenge_then_after_regenerate(self, app, auth_client, global_scep):
        bare, _other = global_scep
        r = auth_client.patch('/api/v2/scep/config', json={'auto_approve': True, 'enabled': False})
        body = _refused(r, 'auto_approve')
        with app.app_context():
            name = db.session.get(CA, bare['id']).descr
        assert f'for the CA {name}:' in body['message'] and _interface_path() in body['message'], body['message']
        with app.app_context():
            assert _cfg('scep_auto_approve') == 'false'
        assert auth_client.post(f'/api/v2/scep/challenge/{bare["id"]}/regenerate').status_code == 200
        r = auth_client.patch('/api/v2/scep/config', json={'auto_approve': True})
        assert r.status_code == 200, r.get_json()
        assert auth_client.get('/api/v2/scep/config').get_json()['data']['auto_approve_blocked'] is False

    def test_moving_to_a_ca_without_challenge_is_refused(self, app, auth_client, global_scep):
        bare, other = global_scep
        assert auth_client.post(f'/api/v2/scep/challenge/{bare["id"]}/regenerate').status_code == 200
        assert auth_client.patch('/api/v2/scep/config', json={'auto_approve': True}).status_code == 200
        _refused(auth_client.patch('/api/v2/scep/config', json={'ca_id': other['id']}), 'auto_approve')
        with app.app_context():
            assert _cfg('scep_ca_id') == str(bare['id'])
        # Turning auto-approval off in the same request is accepted
        r = auth_client.patch('/api/v2/scep/config', json={'ca_id': other['id'], 'auto_approve': False})
        assert r.status_code == 200, r.get_json()

    def test_inherited_state_saves_back_and_is_flagged(self, app, auth_client, global_scep):
        with app.app_context():
            _put('scep_auto_approve', 'true')
            db.session.commit()
        config = auth_client.get('/api/v2/scep/config').get_json()['data']
        assert config['auto_approve_blocked'] is True
        # The screen sends back what it read with another setting changed
        r = auth_client.patch('/api/v2/scep/config', json={**config, 'getcacert_chain': True})
        assert r.status_code == 200, r.get_json()

    def test_the_opt_in_lets_auto_run_without_challenge(self, monkeypatch, auth_client, global_scep):
        monkeypatch.setenv(ENV, 'true')
        r = auth_client.patch('/api/v2/scep/config', json={'auto_approve': True})
        assert r.status_code == 200, r.get_json()
        data = auth_client.get('/api/v2/scep/config').get_json()['data']
        assert data['auto_approve_blocked'] is False
        assert data['no_challenge_allowed'] is True

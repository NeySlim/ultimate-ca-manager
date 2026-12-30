"""A new Google Cloud KMS key takes its time: nothing is locked nor written while it is waited for, one decision
makes one CA on one key, and a key left in the service is always told of."""
import json
import os
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from models import CA, AuditLog, db
from models.hsm import HsmKey
from models.policy import ApprovalRequest
from services.hsm import hsm_service
from tests.kms_service import RING, State, kms, kms_server  # noqa: F401 - fixtures
from tests.test_approval_ca_issuance import _approve, _held, _hsm, _sub, held, operator  # noqa: F401 - fixtures
from tests.test_hsm_google_kms import _made, _new_ca, _rows, _sync, _works, ring  # noqa: F401 - a fixture
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
VERSION = f'{RING}/cryptoKeys/sub/cryptoKeyVersions/1'


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr('services.hsm.gcp_provider.READY_POLL', 0, raising=False)
    monkeypatch.setattr(hsm_service, 'READY_POLL', 0, raising=False)


@pytest.fixture
def second(app, create_user):
    """Another administrator."""
    user, client = create_user(role='admin'), app.test_client()
    r = client.post('/api/v2/auth/login', json={'username': user['username'], 'password': 'TestPass123!'})
    assert r.status_code == 200, r.data
    return client


@pytest.fixture
def asked(kms, ring, operator, held):  # noqa: F811
    """(the provider, a request for a CA on a new key, 'sub')"""
    provider_id = ring()
    return provider_id, _held(_sub(operator, held, **_hsm(provider_id, 'sub')))


def _vote(client, approval_id, **body):
    return client.post(f'/api/v2/approvals/{approval_id}/approve', json=body)


def _state(app, approval_id):
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        return row.status, len(row.get_approvals())


def _cas_on(app, provider_id):
    with app.app_context():
        return [ca.id for ca in CA.query.join(HsmKey, CA.hsm_key_id == HsmKey.id).filter(
            HsmKey.provider_id == provider_id)]


def _nobody_waits(app, approval_id, seen):
    """What another node or worker does at that instant: takes the row of the request, and writes. On SQLite the
    tests share one connection: that no transaction has written is read on it."""
    def look():
        with app.app_context():
            if db.engine.dialect.name == 'sqlite':
                assert db.engine.raw_connection().driver_connection.in_transaction is False
            else:
                with db.engine.connect() as other:
                    other.execute(text("SET LOCAL lock_timeout = '500ms'"))
                    other.execute(text('UPDATE approval_requests SET requester_comment = requester_comment'))
                    other.commit()
        seen.append(True)
    return look


@pytest.mark.parametrize('method', ['CreateCryptoKey', 'ListCryptoKeyVersions'], ids=['asked for', 'waited for'])
def test_nothing_is_locked_while_the_key_of_an_approved_ca_is_made(
        app, auth_client, client, kms, asked, method):  # noqa: F811
    provider_id, approval_id = asked
    seen, kms.pending = [], 3
    kms.during = {method: _nobody_waits(app, approval_id, seen)}
    done = _approve(auth_client, approval_id)
    assert kms.failures == [] and len(seen) == 1
    assert done['certificate_issued'] is True and done['status'] == 'approved', done
    assert kms.state(VERSION) == State.ENABLED and list(_rows(app, provider_id)) == ['sub/cryptoKeyVersions/1']
    assert _cas_on(app, provider_id) == [done['certificate']['ca_id']]


def _reject(app, second, approval_id):
    r = second.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'no'})
    assert r.status_code == 200, r.data


def _expire(app, second, approval_id):
    with app.app_context():
        db.session.get(ApprovalRequest, approval_id).expires_at = utc_now() - timedelta(minutes=1)
        db.session.commit()


def _change(app, second, approval_id):
    with app.app_context():
        row = db.session.get(ApprovalRequest, approval_id)
        data = json.loads(row.request_data)
        data['options']['hsm_key_label'] = data['hsm']['key'] = 'other'
        row.request_data = json.dumps(data)
        db.session.commit()


@pytest.mark.parametrize('meanwhile, status, said, after', [
    (_reject, 400, 'already rejected', ('rejected', 1)), (_expire, 410, 'expired', ('expired', 0)),
    (_change, 200, 'changed while its key was being made', ('pending', 0))], ids=['rejected', 'expired', 'changed'])
def test_a_request_decided_while_its_key_is_made_leaves_no_key(
        app, auth_client, second, kms, asked, meanwhile, status, said, after):  # noqa: F811
    provider_id, approval_id = asked
    kms.during = {'ListCryptoKeyVersions': lambda: meanwhile(app, second, approval_id)}
    r = _vote(auth_client, approval_id)
    assert kms.failures == [] and r.status_code == status and said in r.get_data(as_text=True), r.data
    assert kms.state(VERSION) == State.DESTROY_SCHEDULED
    assert _rows(app, provider_id) == {} and _cas_on(app, provider_id) == [] and _state(app, approval_id) == after


def test_a_key_that_could_not_be_deleted_is_told(app, auth_client, second, kms, asked):  # noqa: F811
    provider_id, approval_id = asked
    kms.during = {'ListCryptoKeyVersions': lambda: _reject(app, second, approval_id)}
    kms.denied = {'DestroyCryptoKeyVersion'}
    assert _vote(auth_client, approval_id).status_code == 400
    assert list(_rows(app, provider_id)) == ['sub/cryptoKeyVersions/1'], 'its row stays, to delete it later'
    with app.app_context():
        entry = AuditLog.query.filter_by(action='hsm_key_deleted', resource_name='sub').order_by(
            AuditLog.id.desc()).first()
        assert entry.success is False and 'was not kept and could not be deleted' in entry.details


def test_a_last_vote_during_the_wait_of_another(app, auth_client, second, kms, asked):  # noqa: F811
    provider_id, approval_id = asked
    answers = []
    kms.during = {'ListCryptoKeyVersions': lambda: answers.append(_vote(second, approval_id).get_json()['data'])}
    done = _approve(auth_client, approval_id)
    assert kms.failures == [] and done['certificate_issued'] is True, done
    (late,) = answers
    assert late['certificate_issued'] is False and 'another approval of this request' in late['issue_error'], late
    assert len(_cas_on(app, provider_id)) == 1 and kms.state(VERSION) == State.ENABLED
    assert kms.asked('DestroyCryptoKeyVersion') == [] and len(kms.keys) == 1


@pytest.mark.skipif(not os.environ.get('UCM_TEST_APP_PG_URL'), reason='UCM_TEST_APP_PG_URL not set: SQLite in memory has one connection')
def test_two_last_votes_at_once(app, auth_client, second, kms, asked):  # noqa: F811
    provider_id, approval_id = asked
    start, answers = threading.Barrier(2), []
    kms.pending = 3

    def vote(client):
        start.wait()
        answers.append(_vote(client, approval_id))
    threads = [threading.Thread(target=vote, args=(c,)) for c in (auth_client, second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    issued = [r for r in answers if r.status_code == 200 and r.get_json()['data'].get('certificate_issued')]
    assert len(answers) == 2 and len(issued) == 1, [r.data for r in answers]
    assert _state(app, approval_id) == ('approved', 1) and len(_cas_on(app, provider_id)) == 1
    assert list(_rows(app, provider_id)) == ['sub/cryptoKeyVersions/1'] and kms.state(VERSION) == State.ENABLED
    assert len(kms.keys) == 1 and kms.asked('DestroyCryptoKeyVersion') == []


def test_no_key_is_made_for_a_vote_that_signs_nothing(app, auth_client, kms, asked):  # noqa: F811
    _provider_id, approval_id = asked
    r = _vote(auth_client, approval_id, terms_digest='0' * 64)
    assert r.status_code == 409 and kms.asked('CreateCryptoKey') == [], r.data


def test_no_key_is_made_for_a_request_that_could_not_be_read(app, auth_client, kms, asked, monkeypatch):  # noqa: F811
    from services import approval_terms
    _provider_id, approval_id = asked
    monkeypatch.setattr(approval_terms, 'rehearse', lambda *a, **kw: approval_terms.Outcome(error='not read'))
    r = _vote(auth_client, approval_id)
    assert r.status_code == 409 and kms.asked('CreateCryptoKey') == [], r.data
    assert _state(app, approval_id) == ('pending', 0)


# ---------------------------------------------------------------- a key made and not usable yet

def _late(kms, monkeypatch, how):  # noqa: F811
    if how == 'pending':
        kms.pending = 10 ** 6
    elif how == 'denied':
        kms.denied = {'ListCryptoKeyVersions'}
    else:
        kms.fails = {'ListCryptoKeyVersions': how}


CASES = [('pending', 'key_not_ready', 'is not done making it'),
         ('denied', 'key_unread', 'cloudkms.cryptoKeyVersions.list'),
         ('INTERNAL', 'key_unread', 'could not read it'), ('RESOURCE_EXHAUSTED', 'key_unread', 'could not read it')]


@pytest.mark.parametrize('how, cause, says', CASES)
def test_a_direct_creation_says_what_to_do_with_the_key(
        app, auth_client, client, kms, ring, monkeypatch, how, cause, says):  # noqa: F811
    provider_id = ring(call_timeout=1)
    _late(kms, monkeypatch, how)
    for r in (_new_ca(auth_client, provider_id, label='late'),
              auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={
                  'label': 'late2', 'algorithm': 'EC-P256', 'purpose': 'signing'})):
        said = r.get_json()
        assert r.status_code == 409 and said['details']['cause'] == cause, r.data
        assert says in said['message'] and 'sync the keys' in said['message']
        assert 'existing key' in said['message']
    r = _new_ca(auth_client, provider_id, label='late')
    assert r.status_code == 409 and 'already exists' in r.get_json()['message']
    assert 'existing key' in r.get_json()['message']
    kms.denied, kms.fails = set(), {}
    kms.set(f'{RING}/cryptoKeys/late/cryptoKeyVersions/1', State.ENABLED)
    _sync(auth_client, provider_id)
    ca = _made(auth_client, auth_client.post('/api/v2/cas', json={
        'type': 'root', 'commonName': 'KMS root late', 'validityYears': 5,
        'hsm_key_id': _rows(app, provider_id)['late/cryptoKeyVersions/1']}))
    _works(app, auth_client, client, ca)


@pytest.mark.parametrize('how, _cause, says', CASES)
def test_an_approval_says_the_request_is_to_be_made_again(
        app, auth_client, operator, held, kms, ring, monkeypatch, how, _cause, says):  # noqa: F811
    provider_id = ring(call_timeout=1)
    approval_id = _held(_sub(operator, held, **_hsm(provider_id, 'sub')))
    _late(kms, monkeypatch, how)
    first = _approve(auth_client, approval_id)
    assert first['certificate_issued'] is False and says in first['issue_error'], first
    kms.denied, kms.fails = set(), {}
    kms.set(VERSION, State.ENABLED)
    _sync(auth_client, provider_id)
    before = _rows(app, provider_id)
    again = _approve(auth_client, approval_id)
    for error in (first['issue_error'], again['issue_error']):
        assert 'sync the keys' in error and 'reject this request' in error, error
    assert again['certificate_issued'] is False and 'by its name alone' in again['issue_error']
    assert _rows(app, provider_id) == before and _cas_on(app, provider_id) == []
    assert kms.state(VERSION) == State.ENABLED and _state(app, approval_id) == ('pending', 0)
    # Made again with that key, it goes through; the first one is still there to reject
    key_id = before['sub/cryptoKeyVersions/1']
    done = _approve(auth_client, _held(_sub(operator, held, hsm_key_id=key_id)))
    assert done['certificate_issued'] is True, done
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/reject', json={'comment': 'made again'})
    assert r.status_code == 200 and _state(app, approval_id)[0] == 'rejected'


def test_a_key_google_could_not_make(app, auth_client, kms, ring, monkeypatch):  # noqa: F811
    provider_id = ring()
    monkeypatch.setattr(kms, 'rotate', lambda key, state=None, _made=kms.rotate, **kw: _made(
        key, state=State.GENERATION_FAILED, **kw))
    r = _new_ca(auth_client, provider_id, label='lost')
    said = r.get_json()
    assert r.status_code == 409 and said['details']['cause'] == 'key_missing', r.data
    assert 'could not make' in said['message'] and 'no longer' not in said['message']


def test_a_creation_google_did_not_answer(auth_client, kms, ring):  # noqa: F811
    """The key may be there: the message says so."""
    kms.fails = {'CreateCryptoKey': 'INTERNAL'}
    r = _new_ca(auth_client, ring(), label='maybe')
    said = r.get_json()
    assert r.status_code == 409 and said['details']['cause'] == 'key_unread', r.data
    assert 'may have made the key' in said['message'] and 'sync the keys' in said['message']


def test_others_sign_while_a_key_is_waited_for(app, auth_client, client, kms, ring, monkeypatch):  # noqa: F811
    """The wait keeps no place in the calls to the provider, nor the turn of the next generation."""
    from services.hsm import module_lane
    provider_id = ring()
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='first'))
    kms.pending, places = 4, []

    def pause(_seconds):
        places.append([len(lane._running) for lane in module_lane._lanes.values()])
        if len(places) == 1:
            _works(app, auth_client, client, ca)
            assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={
                'label': 'other', 'algorithm': 'EC-P256', 'purpose': 'signing'}).status_code in (200, 201)
    monkeypatch.setattr(hsm_service, 'time', SimpleNamespace(monotonic=time.monotonic, sleep=pause))
    assert _new_ca(auth_client, provider_id, label='slow').status_code == 201
    assert places and all(running == [0] * len(running) for running in places)


# ---------------------------------------------------------------- a key made for nothing

def _failures(app, label):
    with app.app_context():
        return [e.details for e in AuditLog.query.filter_by(action='hsm_key_deleted', resource_name=label, success=False).order_by(
            AuditLog.id)]


def _disable_the_requester(app, approval_id, active=False):
    with app.app_context():
        db.session.get(ApprovalRequest, approval_id).requester.active = active
        db.session.commit()


@pytest.mark.parametrize('how', ['no right to sign', 'quota', 'requester disabled'])
def test_a_key_made_then_deleted_leaves_its_name_taken_and_it_is_said_at_once(
        app, auth_client, operator, held, kms, asked, how):  # noqa: F811
    provider_id, approval_id = asked
    if how == 'no right to sign':
        kms.denied = {'AsymmetricSign'}
    elif how == 'quota':
        kms.fails = {'AsymmetricSign': 'RESOURCE_EXHAUSTED'}
    else:
        kms.during = {'ListCryptoKeyVersions': lambda: _disable_the_requester(app, approval_id)}
    r = _vote(auth_client, approval_id)
    body = r.get_json()
    first = body['message'] if r.status_code == 409 else body['data']['issue_error']
    assert r.status_code == (409 if how == 'requester disabled' else 200), r.data
    assert kms.state(VERSION) == State.DESTROY_SCHEDULED and _state(app, approval_id) == ('pending', 0)
    kms.denied, kms.fails = set(), {}
    _disable_the_requester(app, approval_id, active=True)
    _sync(auth_client, provider_id)
    assert _rows(app, provider_id) == {}, 'nothing to choose'
    again = _approve(auth_client, approval_id)['issue_error']
    for said in (first, again):
        assert "'sub'" in said and 'sync the keys' in said and 'another key name' in said, said
    done = _approve(auth_client, _held(_sub(operator, held, **_hsm(provider_id, 'sub2'))))
    assert done['certificate_issued'] is True, done


@pytest.mark.parametrize('how, why', [
    ({'fails': {'AsymmetricSign': 'RESOURCE_EXHAUSTED'}}, 'quota is exceeded'),
    ({'slow': {'AsymmetricSign': 3}}, 'did not answer in time'),
    ({'slow': {'CreateCryptoKey': 6}}, 'may still make the key')], ids=['quota', 'proof unanswered', 'creation unanswered'])
def test_a_request_that_lost_its_key_is_not_told_to_try_again(app, operator, held, auth_client, kms, ring, how, why):  # noqa: F811
    approval_id = _held(_sub(operator, held, **_hsm(ring(call_timeout=1), 'sub')))
    for name, value in how.items():
        setattr(kms, name, value)
    said = _approve(auth_client, approval_id)['issue_error']
    assert why in said and 'reject this request' in said and 'try again' not in said.lower(), said
    assert said.count('sync the keys') == 1, said


def test_a_failure_before_any_key_still_says_to_try_again(auth_client, kms, asked):  # noqa: F811
    kms.fails = {'CreateCryptoKey': 'RESOURCE_EXHAUSTED'}
    assert _approve(auth_client, asked[1])['issue_error'].endswith('Try again shortly.')


def test_a_failure_that_made_no_key_says_nothing_of_one(auth_client, kms, asked):  # noqa: F811
    kms.fails = {'CreateCryptoKey': 'PERMISSION_DENIED'}
    assert 'key name' not in _approve(auth_client, asked[1])['issue_error']


def test_a_key_google_could_not_make_asks_for_another_name(auth_client, kms, asked, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kms, 'rotate', lambda key, state=None, _made=kms.rotate, **kw: _made(
        key, state=State.GENERATION_FAILED, **kw))
    said = _approve(auth_client, asked[1])['issue_error']
    assert 'could not make' in said and 'reject this request' in said and 'another key name' in said


def test_a_name_taken_says_what_to_do_when_no_sync_lists_it(auth_client, kms, ring):  # noqa: F811
    provider_id = ring()
    kms.set(kms.key('gone') + '/cryptoKeyVersions/1', State.DESTROYED)
    said = _new_ca(auth_client, provider_id, label='gone').get_json()['message']
    assert 'sync the keys' in said and 'does not list it' in said and 'another name' in said


@pytest.mark.parametrize('method, ready', [
    ('CreateCryptoKey', False), ('ListCryptoKeyVersions', False), ('ListCryptoKeyVersions', True)],
                         ids=['asked for', 'waited for', 'ready'])
@pytest.mark.parametrize('how', ['ca', 'key', 'approval'])
def test_a_provider_deleted_while_its_key_is_made(app, auth_client, kms, asked, method, ready, how):  # noqa: F811
    from services.hsm import HsmService
    provider_id, approval_id = asked

    def delete():
        with app.app_context():
            HsmService.delete_provider(provider_id)
        if ready:
            kms.set(VERSION, State.ENABLED)
    kms.during, told = {method: delete}, _failures(app, 'sub')
    if how == 'approval':
        said = _approve(auth_client, approval_id)['issue_error']
    else:
        r = (_new_ca(auth_client, provider_id, label='sub') if how == 'ca' else
             auth_client.post(f'/api/v2/hsm/providers/{provider_id}/keys', json={
                 'label': 'sub', 'algorithm': 'EC-P256', 'purpose': 'signing'}))
        assert r.status_code == 409, r.data
        said = r.get_json()['message']
    assert kms.failures == [] and said.count('was deleted') == 1 and "'sub'" in said, said
    assert kms.asked('DestroyCryptoKeyVersion') == []
    (entry,) = _failures(app, 'sub')[len(told):]
    assert f'{RING}/cryptoKeys/sub' in entry
    with app.app_context():
        assert HsmKey.query.filter_by(provider_id=provider_id).count() == 0


def test_a_provider_made_since_under_the_same_number_takes_no_key(app, kms, ring):  # noqa: F811
    """SQLite gives the number of the last row deleted to the next one."""
    from models.hsm import HsmProvider
    from services.hsm import HsmService
    from services.hsm.base_provider import HsmProviderGone
    provider_id = ring()

    def replace():
        with app.app_context():
            HsmService.delete_provider(provider_id)
            other = HsmProvider(id=provider_id, name='other', type='google-kms')
            other.set_config({'project_id': 'other', 'location': 'global', 'key_ring': 'other'})
            db.session.add(other)
            db.session.commit()
    kms.during = {'ListCryptoKeyVersions': replace}
    with app.app_context(), pytest.raises(HsmProviderGone):
        HsmService.generate_key(provider_id, 'sub', 'EC-P256')
    assert kms.failures == [] and _rows(app, provider_id) == {}


def test_a_row_taken_by_another_key_is_neither_used_nor_deleted(app, kms, ring):  # noqa: F811
    from services.ca.ca_creation import NewKey
    provider_id, others = ring(), kms.key('others') + '/cryptoKeyVersions/1'
    with app.app_context():
        made = NewKey((provider_id, 'sub', 'EC-P256'))
        row = db.session.get(HsmKey, made._named.id)
        row.key_identifier, row.label = others, 'others'
        db.session.commit()
        with pytest.raises(ValueError, match='deleted meanwhile'):
            made.take(provider_id, 'sub', 'EC-P256')
        made.drop()
    assert kms.state(others) == State.ENABLED and list(_rows(app, provider_id)) == ['others/cryptoKeyVersions/1']
    assert kms.state(VERSION) == State.DESTROY_SCHEDULED


# ---------------------------------------------------------------- the approver, once the key is made

def _loses_the_right(app, user_id):
    from models import User
    with app.app_context():
        db.session.get(User, user_id).role = 'viewer'
        db.session.commit()


def _is_disabled(app, user_id):
    from models import User
    with app.app_context():
        db.session.get(User, user_id).active = False
        db.session.commit()


@pytest.mark.parametrize('change, said', [(_loses_the_right, 'no longer has the right'), (_is_disabled, 'disabled')],
                         ids=['right', 'account'])
def test_an_approver_who_may_no_longer_decide_once_the_key_is_made(
        app, auth_client, create_user, kms, asked, change, said):  # noqa: F811
    provider_id, approval_id = asked
    user, client = create_user(role='admin'), app.test_client()
    assert client.post('/api/v2/auth/login', json={
        'username': user['username'], 'password': 'TestPass123!'}).status_code == 200
    kms.during = {'ListCryptoKeyVersions': lambda: change(app, user['id'])}
    r = _vote(client, approval_id)
    assert kms.failures == [] and r.status_code == 403 and said in r.get_json()['message'], r.data
    assert _state(app, approval_id) == ('pending', 0) and _cas_on(app, provider_id) == []
    assert kms.state(VERSION) == State.DESTROY_SCHEDULED

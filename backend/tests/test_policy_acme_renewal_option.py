"""The policy option ``acme_renewal_without_approval`` (#514) over the API and through a backup:
a strict boolean, false unless asked, carried by an archive; an archive without it reads as false."""
import uuid

import pytest

from models import db
from models.policy import CertificatePolicy
from tests.test_backup_cross_installation import Keys, _installation
from tests.test_backup_hostile_corpus import PASSWORD, _forged, _service

OPTION = 'acme_renewal_without_approval'


@pytest.fixture
def made(app):
    ids = []
    yield ids
    with app.app_context():
        CertificatePolicy.query.filter(CertificatePolicy.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


def _create(client, made, **fields):
    r = client.post('/api/v2/policies', json={'name': f'arw-{uuid.uuid4().hex[:8]}', 'operations': ['issuance'],
                                              **fields})
    if r.status_code == 200:
        made.append(r.get_json()['data']['id'])
    return r


def _read(client, policy_id):
    return client.get(f'/api/v2/policies/{policy_id}').get_json()['data'][OPTION]


def test_a_new_policy_has_it_off(auth_client, made):
    data = _create(auth_client, made, requires_approval=True).get_json()['data']
    assert data[OPTION] is False
    assert _read(auth_client, data['id']) is False


def test_it_is_created_read_listed_and_updated(auth_client, made):
    data = _create(auth_client, made, requires_approval=True, **{OPTION: True}).get_json()['data']
    pid = data['id']
    assert data[OPTION] is True and _read(auth_client, pid) is True
    listed = {p['id']: p for p in auth_client.get('/api/v2/policies').get_json()['data']}
    assert listed[pid][OPTION] is True
    # Another field alone leaves it
    assert auth_client.put(f'/api/v2/policies/{pid}', json={'priority': 7}).status_code == 200
    assert _read(auth_client, pid) is True
    assert auth_client.put(f'/api/v2/policies/{pid}', json={OPTION: False}).get_json()['data'][OPTION] is False
    assert _read(auth_client, pid) is False


@pytest.mark.parametrize('value', ['yes', 1, 0, None])
def test_it_must_be_a_boolean(auth_client, made, value):
    expected = {'reason': f'{OPTION}_invalid', 'field': OPTION}
    r = _create(auth_client, made, **{OPTION: value})
    assert r.status_code == 400, r.data
    assert r.get_json()['details'] == expected
    pid = _create(auth_client, made).get_json()['data']['id']
    r = auth_client.put(f'/api/v2/policies/{pid}', json={OPTION: value})
    assert r.status_code == 400, r.data
    assert r.get_json()['details'] == expected
    assert _read(auth_client, pid) is False


@pytest.fixture
def here(app, tmp_path):
    with _installation(app, f"sqlite:///{tmp_path / 'renewal-option.db'}", Keys(tmp_path, 'renewal-option')), \
            app.app_context():
        yield
        db.session.rollback()


def _restored(value_here, archived):
    """The option of a policy after an archive's row of the same name is merged over it."""
    if value_here is not None:
        db.session.add(CertificatePolicy(name='arw', rules='{}', requires_approval=True, **{OPTION: value_here}))
        db.session.commit()
    row = {'name': 'arw', 'rules': '{}', 'requires_approval': True, **archived}
    blob = _forged(['certificate_policies'], mutate=lambda data: data.update(certificate_policies=[row]))
    _service().restore_backup(blob, PASSWORD, mode='merge')
    db.session.expire_all()
    return getattr(CertificatePolicy.query.filter_by(name='arw').one(), OPTION)


def test_a_backup_carries_it(here):
    db.session.add(CertificatePolicy(name='arw', rules='{}', requires_approval=True, **{OPTION: True}))
    db.session.commit()
    svc = _service()
    _key, archived = svc._decrypt_framed(svc.create_backup(PASSWORD), PASSWORD)
    assert [row[OPTION] for row in archived['certificate_policies']] == [True]
    assert _restored(None, archived['certificate_policies'][0]) is True


def test_an_archive_that_has_it_sets_it(here):
    assert _restored(False, {OPTION: True}) is True


def test_an_archive_without_it_creates_the_policy_with_it_off(here):
    assert _restored(None, {}) is False


def test_an_archive_without_it_turns_it_off_on_the_policy_it_replaces(here):
    assert _restored(True, {}) is False

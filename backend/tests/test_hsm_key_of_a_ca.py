"""The key of the HSM that backs a CA signs through that CA only, whichever row of hsm_keys names it."""
import base64
import threading
import uuid
from contextlib import contextmanager

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from models import CA, AuditLog, db
from models.hsm import HsmKey
from services.hsm import HsmService
from services.hsm.hsm_private_key import load_hsm_private_key
from tests.fixtures.cross_pki import make_cert, new_key, pem
from tests.test_issue_366_hsm_ecdsa_der import _hsm_ec_key

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _end_requests():
    """The context the fixture keeps open lends its session to the requests of the test client, which do not
    close it: a lock they took stays until here. In service each request closes its own (see the last test)."""
    db.session.rollback()


@contextmanager
def _key(app, algorithm):
    """A key of the HSM: (id, public key, digest); the CAs a test puts on it go before it."""
    with _hsm_ec_key(app, algorithm, raw=True) as key:
        try:
            yield key
        finally:
            _end_requests()
            CA.query.filter_by(hsm_key_id=key[0]).delete()
            db.session.commit()


@pytest.fixture
def hsm(app):
    with _key(app, 'EC-P256') as key:
        yield key


def _bind(app, key_id, **fields):
    """A CA on this key; its name."""
    name = f'HSM bound {uuid.uuid4().hex[:6]}'
    with app.app_context():
        db.session.add(CA(refid=str(uuid.uuid4()), descr=name, serial=0, **{'crt': '', 'hsm_key_id': key_id, **fields}))
        db.session.commit()
    return name


@contextmanager
def _twin(app, key_id, public_key_pem=None):
    """A second row for the same key of the token."""
    with app.app_context():
        held = db.session.get(HsmKey, key_id)
        twin = HsmKey(provider_id=held.provider_id, key_identifier=f'{held.key_identifier}-twin',
                      label=f'{held.label}-twin', algorithm=held.algorithm, key_type='asymmetric', purpose='signing',
                      public_key_pem=public_key_pem)
        db.session.add(twin)
        db.session.commit()
        twin_id = twin.id
    try:
        yield twin_id
    finally:
        _end_requests()
        with app.app_context():
            CA.query.filter_by(hsm_key_id=twin_id).delete()
            HsmKey.query.filter_by(id=twin_id).delete()
            db.session.commit()


def _sign(client, key_id):
    return client.post(f'/api/v2/hsm/keys/{key_id}/sign', json={'data': base64.b64encode(b'tbs').decode()})


def _refused(app, client, key_id, name):
    r = _sign(client, key_id)
    assert r.status_code == 409 and f"X.509 CA '{name}'" in r.get_json()['message'], r.get_json()
    with app.app_context():
        entry = AuditLog.query.filter_by(action='hsm_key_used_sign', resource_id=str(key_id)).order_by(
            AuditLog.id.desc()).first()
        assert entry.success is False and name in entry.details


def test_the_sign_route_refuses_the_key_of_a_ca(app, auth_client, hsm):
    _refused(app, auth_client, hsm[0], _bind(app, hsm[0]))


def test_its_own_row_needs_no_public_key_to_be_refused(app, auth_client, hsm):
    """The module of this key gives none: the row the CA points to is enough."""
    name = _bind(app, hsm[0])
    with app.app_context():
        db.session.get(HsmKey, hsm[0]).public_key_pem = None
        db.session.commit()
    _refused(app, auth_client, hsm[0], name)


def test_a_key_no_ca_holds_still_signs(app, auth_client):
    with _key(app, 'EC-P384') as (other, _public, _digest), _key(app, 'EC-P256') as (key_id, public_key, digest):
        _bind(app, other)
        r = _sign(auth_client, key_id)
        assert r.status_code == 200, r.get_json()
        public_key.verify(base64.b64decode(r.get_json()['data']['signature']), b'tbs', ec.ECDSA(digest))


def test_a_revoked_ca_keeps_its_key(app, auth_client, hsm):
    _refused(app, auth_client, hsm[0], _bind(app, hsm[0], revoked=True))


def test_the_service_signs_for_the_ca_only(app, hsm):
    from services.hsm.hsm_signer import sign_with_hsm
    from services.hsm.key_binding import HsmKeyBound
    key_id, public_key, digest = hsm
    _bind(app, key_id)
    with app.app_context():
        for sign in (HsmService.sign, lambda key, data: sign_with_hsm(data, key)):
            with pytest.raises(HsmKeyBound):
                sign(key_id, b'tbs')
        public_key.verify(load_hsm_private_key(key_id).sign(b'tbs', ec.ECDSA(digest)), b'tbs', ec.ECDSA(digest))
        with pytest.raises(HsmKeyBound):  # and nothing stays open after it
            HsmService.sign(key_id, b'tbs')


@pytest.mark.parametrize('known', ['row', 'certificate'])
@pytest.mark.parametrize('read', [True, False], ids=['read', 'never read'])
def test_another_row_of_the_same_token_key_is_refused(app, auth_client, hsm, monkeypatch, known, read):
    """Known by the public key of the row of the CA or of its certificate; the other row may never have been read."""
    key_id, public_key, _digest = hsm
    with app.app_context():
        row = db.session.get(HsmKey, key_id)
        public_pem = row.public_key_pem
        crt = ''
        if known == 'certificate':
            holder = type('Key', (), {'public_key': lambda self: public_key})()
            crt = base64.b64encode(pem(make_cert('On HSM', holder, 'Outside', new_key())).encode()).decode()
            row.public_key_pem = None
            db.session.commit()
        provider = HsmService._get_provider_instance(row.provider)
    monkeypatch.setattr(type(provider), 'get_public_key', lambda self, identifier: public_pem, raising=False)
    name = _bind(app, key_id, crt=crt)
    with _twin(app, key_id, public_pem if read else None) as twin_id:
        _refused(app, auth_client, twin_id, name)


@pytest.mark.parametrize('kind', ['root', 'external'])
def test_no_second_ca_is_created_on_the_same_token_key(app, auth_client, hsm, kind):
    key_id = hsm[0]
    _bind(app, key_id)
    with app.app_context():
        public_pem = db.session.get(HsmKey, key_id).public_key_pem
    with _twin(app, key_id, public_pem) as twin_id:
        name = f'Second {uuid.uuid4().hex[:6]}'
        r = auth_client.post('/api/v2/cas', json={'type': kind, 'commonName': name, 'hsm_key_id': twin_id,
                                                  'validityYears': 2})
        assert r.status_code == 400 and 'already bound to another CA' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert CA.query.filter(CA.subject.contains(name)).count() == 0


def test_a_refused_creation_leaves_the_key_unlocked(app, auth_client, hsm):
    """In service no context surrounds a request: its session, and its lock on the key, end with it."""
    if db.engine.dialect.name != 'postgresql':
        pytest.skip('row locks are PostgreSQL behaviour')
    key_id = hsm[0]
    _bind(app, key_id)

    def create():
        r = auth_client.post('/api/v2/cas', json={
            'type': 'root', 'commonName': f'Second {uuid.uuid4().hex[:6]}', 'hsm_key_id': key_id, 'validityYears': 2})
        assert r.status_code == 400 and 'already bound' in r.get_json()['message'], r.get_json()
        return True

    def locked():
        with db.engine.connect() as other:
            try:
                other.execute(select(HsmKey.id).where(HsmKey.id == key_id).with_for_update(nowait=True))
                return False
            except OperationalError:
                return True
    assert create() and locked()  # the context of the fixture surrounds this one
    _end_requests()
    answers = []
    sender = threading.Thread(target=lambda: answers.append(create()))  # a thread inherits no context
    sender.start()
    sender.join(60)
    assert answers == [True] and not locked()

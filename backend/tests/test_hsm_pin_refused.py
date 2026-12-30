"""A PIN the module refused is shown to it once, whatever asks next, until it changes or an administrator tests."""
import base64
import contextlib
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
import uuid
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509 import ocsp

from config.settings import Config
from models import CA, Certificate, RevokedSerial, SystemConfig, db
from models.hsm import HsmKey, HsmProvider
from services.hsm import HsmService
from services.hsm import pkcs11_provider
from services.hsm.base_provider import HsmConnectionError, HsmCredentialsRefused, HsmError, HsmSuspended, HsmTryAgain
from tests.test_hsm_pss import HAS_SOFTHSM, SOFTHSM_LIB
from tests.test_one_decision_per_request import _two_connections

pkcs11 = pytest.importorskip('pkcs11')
BACKEND = Path(__file__).resolve().parent.parent


class _Object(dict):
    """The private or the public half of the one key the module holds."""

    def __init__(self, module, attributes):
        super().__init__(attributes)
        self.module = module

    def __missing__(self, attribute):
        raise pkcs11.exceptions.AttributeTypeInvalid()

    def sign(self, data, mechanism=None, mechanism_param=None):
        digest = {'SHA256_RSA_PKCS': hashes.SHA256(), 'SHA384_RSA_PKCS': hashes.SHA384(),
                  'SHA512_RSA_PKCS': hashes.SHA512()}[mechanism.name]
        return self.module.key.sign(data, padding.PKCS1v15(), digest)


class _Module:
    """A Cryptoki library with one token: it counts every PIN shown to it."""
    library_description = manufacturer_id = 'counting module'
    library_version = cryptoki_version = (2, 40)

    def __init__(self, path):
        self.path, self.pin, self.pins = str(path), '1234', []
        self.refusal = pkcs11.exceptions.PinIncorrect
        self.hold = 0
        self.key, self.key_id = rsa.generate_private_key(65537, 2048), uuid.uuid4().bytes
        self.label = self.manufacturer_id
        self.model = 'counting'
        self.serial = b'\x01'

    def get_token(self, token_label=None):
        return self

    def open(self, rw=False, user_pin=None):
        self.pins.append(user_pin)
        time.sleep(self.hold)
        if user_pin != self.pin:
            raise self.refusal()
        return self

    def close(self):
        pass

    def get_objects(self, wanted):
        from pkcs11 import Attribute, KeyType, ObjectClass
        numbers = self.key.public_key().public_numbers()
        common = {Attribute.ID: self.key_id, Attribute.LABEL: 'counted', Attribute.KEY_TYPE: KeyType.RSA,
                  Attribute.MODULUS: numbers.n.to_bytes(256, 'big'), Attribute.SIGN: True}
        if wanted[Attribute.CLASS] == ObjectClass.PRIVATE_KEY:
            yield _Object(self, common)
        elif wanted[Attribute.CLASS] == ObjectClass.PUBLIC_KEY:
            yield _Object(self, {**common, Attribute.PUBLIC_EXPONENT: b'\x01\x00\x01'})

    def config(self, pin='1234', **more):
        return {'module_path': self.path, 'token_label': 'counted', 'user_pin': pin, **more}


@pytest.fixture
def module(tmp_path, monkeypatch):
    path = tmp_path / 'counting.so'
    path.write_bytes(b'')
    double = _Module(path)
    monkeypatch.setattr(pkcs11_provider, 'cryptoki_library', lambda _path: double)
    return double


@pytest.fixture
def provider(app, module):
    """Id of a provider on the module, with its key synchronized."""
    with app.app_context():
        pid = HsmService.create_provider(f'counted {uuid.uuid4().hex[:8]}', 'pkcs11', module.config()).id
        HsmService.sync_keys(pid)
    yield pid
    _forget(app, pid)


def _forget(app, pid):
    with app.app_context():
        db.session.rollback()
        HsmKey.query.filter_by(provider_id=pid).delete()
        HsmProvider.query.filter_by(id=pid).delete()
        SystemConfig.query.filter(SystemConfig.key.in_([f'hsm_pin_refused_{pid}', f'busy_{pid}'])).delete()
        db.session.commit()
    _marker(pid).unlink(missing_ok=True)


@pytest.fixture
def own_connections(app, provider, tmp_path):
    """As in service: each caller has its own database connection, and SQLite its write lock."""
    with _two_connections(app, tmp_path / 'pin.db'):
        yield


@pytest.fixture
def ca(app, auth_client, provider):
    """A CA whose key is in the module, OCSP on."""
    with app.app_context():
        key_id = HsmKey.query.filter_by(provider_id=provider).one().id
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': f'Counted {uuid.uuid4().hex[:6]}',
                                              'hsm_key_id': key_id, 'validityYears': 5})
    assert r.status_code in (200, 201), r.data
    ca = r.get_json()['data']
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.ocsp_enabled = row.cdp_enabled = True
        db.session.commit()
    yield ca
    with app.app_context():
        from models import OCSPResponse
        from models.crl import CRLMetadata
        db.session.rollback()
        for model in (CRLMetadata, OCSPResponse):
            model.query.filter_by(ca_id=ca['id']).delete()
        row = db.session.get(CA, ca['id'])
        for model in (RevokedSerial, Certificate):
            model.query.filter_by(caref=row.refid).delete()
        db.session.delete(row)
        db.session.commit()


def _marker(pid):
    return Path(Config.DATA_DIR) / f'.ucm_hsm_refused_{pid}'


def _row(pid):
    db.session.expire_all()
    return SystemConfig.query.filter_by(key=f'hsm_pin_refused_{pid}').first()


def _key(pid):
    return HsmKey.query.filter_by(provider_id=pid).one().id


def _refuse(app, module, pid):
    """The PIN is changed on the module, UCM meets the refusal once."""
    module.pin = 'changed on the module'
    module.pins.clear()
    with app.app_context(), pytest.raises(HsmCredentialsRefused):
        HsmService.sync_keys(pid)
    assert module.pins == ['1234']


def _ask_ocsp(app, ca_id, serial):
    with app.app_context():
        issuer = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))

    def digest(data):
        h = hashes.Hash(hashes.SHA1())
        h.update(data)
        return h.finalize()
    request = ocsp.OCSPRequestBuilder().add_certificate_by_hash(
        digest(issuer.subject.public_bytes()),
        digest(issuer.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.PKCS1)),
        serial, hashes.SHA1()).build()
    r = app.test_client().post('/ocsp', data=request.public_bytes(serialization.Encoding.DER),
                               content_type='application/ocsp-request')
    return ocsp.load_der_ocsp_response(r.data).response_status.name


# -- every path

def _scheduled_crl(app, auth_client, ca, pid):
    from services.crl_service import CRLService
    with app.app_context(), pytest.raises(HsmError):
        CRLService.generate_crl(ca['id'], username='scheduler')


def _tsa_signer(app, auth_client, ca, pid):
    from services.tsa_signer_cert import issue_tsa_signer_certificate
    with app.app_context():
        with pytest.raises(HsmError):
            issue_tsa_signer_certificate(ca=db.session.get(CA, ca['id']), cn='tsa.counted.test')
        db.session.rollback()


def _availability(app, auth_client, ca, pid):
    from services.hsm.hsm_signer import verify_hsm_available
    with app.app_context():
        assert verify_hsm_available(pid) is False


def _uncached_public_key(app, auth_client, ca, pid):
    with app.app_context():
        db.session.get(HsmKey, _key(pid)).public_key_pem = None
        db.session.commit()
        assert auth_client.get(f'/api/v2/hsm/keys/{_key(pid)}/public').status_code == 500


def _api_generate(app, auth_client, ca, pid):
    r = auth_client.post(f'/api/v2/hsm/providers/{pid}/keys', json={'label': 'n', 'algorithm': 'RSA-2048'})
    assert r.status_code == 500 and 'suspended' in r.get_json()['message']


def _api_sync(app, auth_client, ca, pid):
    r = auth_client.post(f'/api/v2/hsm/providers/{pid}/sync')
    assert r.status_code == 500 and 'suspended' in r.get_json()['message']


def _spare(app, pid, public_key_pem=None):
    """Id of a key of the provider that backs no CA."""
    with app.app_context():
        spare = HsmKey(provider_id=pid, key_identifier='ab', label='spare', algorithm='RSA-2048',
                       key_type='asymmetric', purpose='signing', public_key_pem=public_key_pem)
        db.session.add(spare)
        db.session.commit()
        return spare.id


def _api_sign(app, auth_client, ca, pid):
    key_id = _spare(app, pid, rsa.generate_private_key(65537, 2048).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode())
    r = auth_client.post(f'/api/v2/hsm/keys/{key_id}/sign', json={'data': base64.b64encode(b'x').decode()})
    assert r.status_code == 500 and 'suspended' in r.get_json()['message']


def _api_delete(app, auth_client, ca, pid):
    r = auth_client.delete(f'/api/v2/hsm/keys/{_spare(app, pid)}')
    assert r.status_code == 500 and 'suspended' in r.get_json()['message']


def _issue(app, auth_client, ca, pid):
    r = auth_client.post('/api/v2/certificates', json={'cn': 'counted.test', 'ca_id': ca['id'], 'validity_days': 30})
    assert r.status_code >= 400


def _manual_crl(app, auth_client, ca, pid):
    assert auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate").status_code >= 400


def _ocsp(app, auth_client, ca, pid):
    assert {_ask_ocsp(app, ca['id'], 0x2000 + i) for i in range(5)} == {'INTERNAL_ERROR'}


PATHS = [_ocsp, _manual_crl, _scheduled_crl, _issue, _tsa_signer, _api_sync, _api_generate, _api_sign, _api_delete,
         _uncached_public_key, _availability]


@pytest.mark.parametrize('path', PATHS, ids=lambda p: p.__name__.strip('_'))
def test_no_path_shows_a_refused_pin_again(app, auth_client, module, provider, ca, path):
    _refuse(app, module, provider)
    path(app, auth_client, ca, provider)
    assert module.pins == ['1234']


@pytest.mark.parametrize('path', [_ocsp, _manual_crl, _scheduled_crl, _issue, _tsa_signer],
                         ids=lambda p: p.__name__.strip('_'))
def test_the_first_refusal_suspends_wherever_it_is_met(app, auth_client, module, provider, ca, path):
    module.pin = 'changed on the module'
    module.pins.clear()
    path(app, auth_client, ca, provider)
    path(app, auth_client, ca, provider)
    assert module.pins == ['1234']


@pytest.mark.parametrize('error, suspends', [
    ('PinIncorrect', True), ('PinInvalid', True), ('PinLenRange', True), ('PinExpired', True), ('PinLocked', True),
    ('UserPinNotInitialized', True), ('DeviceError', False), ('TokenNotPresent', False), ('GeneralError', False)])
def test_only_an_answer_about_the_pin_suspends(app, module, provider, error, suspends):
    module.refusal, module.pin = getattr(pkcs11.exceptions, error), 'other'
    module.pins.clear()
    with app.app_context():
        for _ in range(2):
            with pytest.raises(HsmConnectionError):
                HsmService.sync_keys(provider)
        assert bool(_row(provider)) is suspends
    assert len(module.pins) == (1 if suspends else 2)


# -- what is kept, and shown

def test_the_state_is_shared_and_says_nothing_of_the_pin(app, auth_client, module, provider):
    _refuse(app, module, provider)
    with app.app_context():
        row = _row(provider)
        from datetime import datetime
        datetime.fromisoformat(row.value)  # a date, nothing else
        assert not _marker(provider).exists()
    shown = auth_client.get(f'/api/v2/hsm/providers/{provider}').get_json()['data']
    assert shown['status'] == 'error' and 'refused the PIN' in shown['error_message']


def test_another_process_does_not_try_it_even_before_the_transaction_ends(app, module, provider, own_connections):
    """The scheduler is a process of its own: it reads the refusal while the caller that met it still works."""
    module.pin = 'changed on the module'
    module.pins.clear()
    with app.app_context():
        db.session.add(SystemConfig(key=f'busy_{provider}', value='x'))
        db.session.flush()  # the caller's transaction holds the write lock
        started = time.monotonic()
        with pytest.raises(HsmCredentialsRefused):
            HsmService.sign(_key(provider), b'x')
        assert time.monotonic() - started < 2  # nobody waits for that lock
        assert _marker(provider).exists()
        assert module.pin not in _marker(provider).read_text() and '1234' not in _marker(provider).read_text()
        with pytest.raises(HsmSuspended):
            HsmService.sign(_key(provider), b'x')
        db.session.rollback()
        assert _row(provider) and not _marker(provider).exists()
        assert SystemConfig.query.filter_by(key=f'busy_{provider}').first() is None
    assert module.pins == ['1234']


def test_a_refusal_left_by_a_process_that_died_holds(app, module, provider):
    _marker(provider).write_text('')
    module.pins.clear()
    with app.app_context(), pytest.raises(HsmSuspended):
        HsmService.sync_keys(provider)
    assert module.pins == []


def test_a_row_that_cannot_be_written_still_suspends(app, module, provider, monkeypatch):
    from services.hsm import pin_guard

    def broken(*_args):
        raise RuntimeError('database is locked')
    monkeypatch.setattr(pin_guard, '_store', broken)
    _refuse(app, module, provider)
    with app.app_context(), pytest.raises(HsmSuspended):
        HsmService.sync_keys(provider)
    assert module.pins == ['1234'] and _marker(provider).exists()


def _elsewhere(app, call):
    """What *call* returns in another request, with its own session."""
    answers = []

    def run():
        with app.app_context():
            answers.append(call())
    thread = threading.Thread(target=run)
    thread.start()
    thread.join(60)
    return answers[0]


@pytest.mark.parametrize('told', [True, False], ids=['same process', 'another process'])
def test_a_refused_request_that_ends_after_a_test_does_not_suspend_again(
        app, module, provider, own_connections, told):
    from services.hsm import pin_guard
    module.pin = 'changed on the module'
    with app.app_context():
        with pytest.raises(HsmCredentialsRefused):
            HsmService.sign(_key(provider), b'x')
        module.pin = '1234'  # set back on the module, while the request goes on
        known = dict(getattr(pin_guard, '_unsaved', {}))
        assert _elsewhere(app, lambda: HsmService.test_provider(provider, retry=True))['success'] is True
        if not told:  # a test made in another process empties no memory here
            pin_guard._unsaved.update(known)
        else:
            module.pin, module.refusal = 'x', pkcs11.exceptions.DeviceError
            assert _elsewhere(app, lambda: HsmService.test_provider(provider))['success'] is False
            module.pin = '1234'
        db.session.rollback()
        assert _row(provider) is None and not _marker(provider).exists()
        assert db.session.get(HsmProvider, provider).status == ('error' if told else 'connected')
        HsmService.sync_keys(provider)


def test_a_test_made_while_the_refusal_is_being_written_wins(app, module, provider, own_connections, monkeypatch):
    from services.hsm import pin_guard
    module.pin = 'changed on the module'
    real, me, tests = pin_guard.same_login, threading.get_ident(), []

    def test():  # in another process: it only knows the file
        pin_guard._unsaved.clear()
        with app.app_context():
            tests.append(HsmService.test_provider(provider, retry=True)['success'])
    admin = threading.Thread(target=test)

    def compared(*logins):  # between the reading of the provider and the writing of the row
        if threading.get_ident() == me:
            admin.start()
            time.sleep(0.7)
        return real(*logins)
    with app.app_context():
        with pytest.raises(HsmCredentialsRefused):
            HsmService.sign(_key(provider), b'x')
        module.pin = '1234'
        monkeypatch.setattr(pin_guard, 'same_login', compared)
        db.session.rollback()
        admin.join(60)
        assert tests == [True]
        assert _row(provider) is None and not _marker(provider).exists()


@pytest.fixture
def no_file(monkeypatch, tmp_path):
    """The data directory takes no new file."""
    from services.hsm import pin_guard
    monkeypatch.setattr(pin_guard, '_marker', lambda pid: tmp_path / 'absent' / str(pid))


@pytest.mark.parametrize('wrote', [False, True])
def test_a_refusal_that_no_file_takes_still_holds(app, module, provider, own_connections, no_file, wrote):
    """Known at once to this process, and to every one as soon as the database takes it."""
    module.pin = 'changed on the module'
    module.pins.clear()
    with app.app_context():
        if wrote:
            db.session.add(SystemConfig(key=f'busy_{provider}', value='x'))
            db.session.flush()
        with pytest.raises(HsmCredentialsRefused):
            HsmService.sign(_key(provider), b'x')
        if not wrote:
            assert _elsewhere(app, lambda: _row(provider) is not None)
        with pytest.raises(HsmSuspended):
            HsmService.sign(_key(provider), b'x')
        db.session.rollback()
        assert _row(provider)
        with pytest.raises(HsmSuspended):
            HsmService.sign(_key(provider), b'x')
    assert module.pins == ['1234']


# -- who holds SQLite's write lock waits shortly, and lets no other request of the process run into that lock

@contextlib.contextmanager
def _another_login(pid, seconds, pause=None):
    """Another process is logging in to the provider: once, or again and again after each *pause*."""
    script = textwrap.dedent('''
        import sys, time
        from utils.process_lock import process_lock
        seconds, pause = float(sys.argv[2]), float(sys.argv[3])
        while True:
            with process_lock(sys.argv[1], timeout=5):
                print('held', flush=True)
                time.sleep(seconds)
            if not pause:
                break
            time.sleep(pause)
    ''')
    path = Path(Config.DATA_DIR) / f'.ucm_hsm_login_{pid}.lock'
    other = subprocess.Popen([sys.executable, '-c', script, str(path), str(seconds), str(pause or 0)],
                             cwd=BACKEND, stdout=subprocess.PIPE)
    try:
        assert other.stdout.readline().strip() == b'held'
        yield
    finally:
        other.kill()
        other.wait(20)
        other.stdout.close()


def test_a_caller_that_has_written_waits_two_seconds_at_most(app, module, provider, own_connections):
    """Then it is told to try again, never let in without its turn, and its session does not wait a second time
    (a bulk action is one session). PostgreSQL has no such lock: it waits to the end."""
    module.pins.clear()

    def sign_after_a_write():
        db.session.add(SystemConfig(key=f'busy_{provider}', value='x'))
        db.session.flush()
        started = time.monotonic()
        try:
            HsmService.sign(key, b'x')
        except HsmTryAgain:
            return False, time.monotonic() - started
        finally:
            db.session.rollback()
        return True, time.monotonic() - started
    with app.app_context():
        key, sqlite = _key(provider), db.engine.dialect.name == 'sqlite'
        with _another_login(provider, 4):
            signed, waited = sign_after_a_write()
            assert (signed, 1.8 < waited < 2.5 if sqlite else waited > 2.5) == (not sqlite, True), waited
            assert module.pins == ([] if sqlite else ['1234'])
            if sqlite:
                signed, waited = sign_after_a_write()
                assert not signed and waited < 0.5, waited
        HsmService.sign(key, b'x')
        with _another_login(provider, 1):  # its turn came since: it waits again
            assert sign_after_a_write()[0]
        assert not _row(provider)


@pytest.fixture
def acme_issuer(app, ca, own_connections):
    """The CA issues for ACME; the orders leave before it."""
    from models.acme_models import AcmeAccount, AcmeOrder

    def choose(value):
        """The setting as given, None for no row; what it was."""
        rows = SystemConfig.query.filter_by(key='acme.issuing_ca_id')
        before = rows.with_entities(SystemConfig.value).scalar()
        rows.delete()
        if value is not None:
            db.session.add(SystemConfig(key='acme.issuing_ca_id', value=value))
        db.session.commit()
        return before
    with app.app_context():
        floors = [(model, db.session.query(db.func.max(model.id)).scalar() or 0) for model in (AcmeOrder, AcmeAccount)]
        before = choose(str(ca['id']))
    yield
    with app.app_context():
        for model, floor in floors:
            for row in model.query.filter(model.id > floor):
                db.session.delete(row)
            db.session.flush()
        choose(before)


def test_a_module_in_use_elsewhere_fails_no_acme_order_and_no_approval(
        app, auth_client, create_user, module, provider, ca, acme_issuer, monkeypatch):
    """Both write before they sign, while another process logs in for 100 ms every 130 ms."""
    from tests.test_acme_issuing_ca_unusable import _domain, _finalize
    from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
    policy_id, client = _policy(app, ca['id'], 'in use'), _operator(app, create_user)
    try:
        waiting = [client.post('/api/v2/certificates', json={
            'cn': f'v{uuid.uuid4().hex[:8]}.example.com', 'ca_id': ca['id'], 'validity_days': 30,
        }).get_json()['data']['approval_id'] for _ in range(10)]
        with _another_login(provider, 0.1, pause=0.03):
            votes = [auth_client.post(f'/api/v2/approvals/{number}/approve', json={'comment': 'ok'}).get_json()
                     for number in waiting]
            _drop_policy(app, policy_id)
            with app.app_context():
                orders = [_finalize(monkeypatch, _domain())[:2] for _ in range(15)]
        assert [vote['data'].get('issue_error') or vote['data']['status'] for vote in votes] == ['approved'] * 10, votes
        assert orders == [(True, None)] * 15
    finally:
        _drop_policy(app, policy_id)


# Real gevent, in a process of its own: one thread, one SQLite database, the 5 s UCM waits for its lock
_GREENLETS = '''
from gevent import monkey
monkey.patch_all()
import json, sys, time
import gevent
from flask import Flask
from config.settings import Config
from models import SystemConfig, db
from models.hsm import HsmProvider
from services.hsm import pin_guard
from services.hsm.base_provider import HsmTryAgain
data, held_by = sys.argv[1:]
Config.DATA_DIR = data
app = Flask('greenlets')
app.config.update(SQLALCHEMY_DATABASE_URI=f'sqlite:///{data}/one.db', SQLALCHEMY_ENGINE_OPTIONS={'connect_args': {'timeout': 5}})
db.init_app(app)
said = {}
def turn(seconds=0):
    with pin_guard.login_turn(1, 'one', 'pkcs11', '{}'):
        gevent.sleep(seconds)
def write(key):
    db.session.add(SystemConfig(key=key, value='x'))
    db.session.flush()
def timed(name, call):
    started = time.monotonic()
    try:
        with app.app_context():
            call()
            db.session.commit()
            said[name] = 'ok'
    except Exception as e:
        said[name] = 'locked' if 'database is locked' in str(e) else type(e).__name__
    said[name + '_took'] = time.monotonic() - started
with app.app_context():
    HsmProvider.__table__.create(db.engine), SystemConfig.__table__.create(db.engine)
    db.session.add(HsmProvider(id=1, name='one', type='pkcs11', config='{}'))
    db.session.commit()
def write_then_sign():
    write('first')
    gevent.spawn(timed, 'other', lambda: write('second'))
    turn()
tasks = [gevent.spawn(timed, 'holder', lambda: turn(1))] if held_by == 'greenlet' else []
gevent.sleep(0.1)
gevent.joinall(tasks + [gevent.spawn(timed, 'writer', write_then_sign)])
gevent.sleep(0)
gevent.wait(timeout=10)
print(json.dumps(said))
'''


def _greenlets(directory, held_by):
    ran = subprocess.run([sys.executable, '-c', _GREENLETS, str(directory), held_by], cwd=BACKEND, timeout=60,
                         capture_output=True, text=True, env={**os.environ, 'DATA_DIR': str(directory)})
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_no_other_request_meets_the_lock_of_one_that_waits_for_its_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, 'DATA_DIR', tmp_path)
    with _another_login(1, 20):
        said = _greenlets(tmp_path, 'process')
    assert said['writer'] == 'HsmTryAgain' and 1.8 < said['writer_took'] < 2.5, said
    assert said['other'] == 'ok' and said['other_took'] < 2.5, said


def test_a_turn_held_by_another_request_of_the_process_is_not_waited_for(tmp_path):
    """It cannot end while the thread waits."""
    said = _greenlets(tmp_path, 'greenlet')
    assert said['writer'] == 'HsmTryAgain' and said['writer_took'] < 0.5, said
    assert said['holder'] == said['other'] == 'ok', said


def test_a_refusal_does_not_wait_for_the_database(app, module, provider, own_connections):
    """The file stands in while another request holds the write lock, and the next caller writes the row."""
    module.pin = 'changed on the module'
    module.pins.clear()
    with app.app_context():
        if db.engine.dialect.name != 'sqlite':
            pytest.skip('one writer at a time: SQLite')
        key = _key(provider)
        with db.engine.connect() as other:
            with pytest.raises(HsmCredentialsRefused):
                HsmService.sign(key, b'x')
            other.exec_driver_sql('BEGIN IMMEDIATE')
            started = time.monotonic()
            db.session.rollback()
            assert time.monotonic() - started < 0.5
            assert _marker(provider).exists()
            other.rollback()
        with pytest.raises(HsmSuspended):
            HsmService.sign(key, b'x')
        assert _row(provider) and not _marker(provider).exists()
        assert db.session.get(HsmProvider, provider).status == 'error'
        with db.engine.connect() as other:  # the others still wait for the lock as they did
            assert other.exec_driver_sql('PRAGMA busy_timeout').scalar() == 30000
    assert module.pins == ['1234']


def test_a_test_that_finds_the_module_busy_says_nothing_of_the_provider(
        app, auth_client, module, provider, monkeypatch):
    from services.hsm import pin_guard
    monkeypatch.setattr(pin_guard, 'LOGIN_LOCK_TIMEOUT', 0.2)
    url = f'/api/v2/hsm/providers/{provider}'
    assert auth_client.post(f'{url}/test').get_json()['data']['success'] is True
    before = auth_client.get(url).get_json()['data']
    with _another_login(provider, 20):
        answer = auth_client.post(f'{url}/test').get_json()['data']
    assert answer['success'] is False and 'try again' in answer['message'], answer
    after = auth_client.get(url).get_json()['data']
    assert after == before and after['status'] == 'connected'


# -- one attempt at a time

def test_simultaneous_callers_make_one_attempt(app, module, provider, own_connections):
    module.pin, module.hold = 'changed on the module', 0.3
    module.pins.clear()
    met = []

    def call():
        with app.app_context():
            try:
                HsmService.sync_keys(provider)
            except HsmError as e:
                met.append(type(e))
    callers = [threading.Thread(target=call) for _ in range(6)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(30)
    assert module.pins == ['1234']
    assert sorted(kind.__name__ for kind in met) == ['HsmCredentialsRefused'] + ['HsmSuspended'] * 5


def test_two_processes_take_turns(app, provider):
    """The turn is a lock file: a login in another process is waited for."""
    with _another_login(provider, 1.5), app.app_context():
        started = time.monotonic()
        HsmService.sync_keys(provider)
        assert time.monotonic() - started > 1


def test_a_caller_that_still_holds_the_old_pin_does_not_show_it(app, module, provider):
    """The PIN was changed while the caller waited for its turn."""
    with app.app_context():
        stale = HsmService._get_provider_instance(db.session.get(HsmProvider, provider))
        module.pin = '5678'
        HsmService.update_provider(provider, config=module.config(pin='5678'))
        module.pins.clear()
        with pytest.raises(HsmConnectionError):
            stale.__enter__()
        HsmService.sync_keys(provider)
    assert module.pins == ['5678']


def test_a_pin_saved_while_the_refused_caller_ends_is_not_suspended(app, module, provider, own_connections):
    module.pin = '5678'
    module.pins.clear()

    def save():
        with app.app_context():
            HsmService.update_provider(provider, config=module.config(pin='5678'))

    def write_then_sign():  # another request, which reads nothing again of the refusal: it has written
        db.session.add(SystemConfig(key=f'busy_{provider}', value='x'))
        db.session.flush()
        HsmService.sign(_key(provider), b'x')
        db.session.rollback()
        return b'signed'
    with app.app_context():
        with pytest.raises(HsmCredentialsRefused):
            HsmService.sign(_key(provider), b'x')
        admin = threading.Thread(target=save)
        admin.start()
        admin.join(30)
        assert _elsewhere(app, write_then_sign) == b'signed'
        db.session.rollback()  # the caller ends after the new PIN was saved
        assert _row(provider) is None and not _marker(provider).exists()
        HsmService.sync_keys(provider)
    assert module.pins == ['1234', '5678', '5678']


# -- a refusal ends with the commit that lifts it, not before

@pytest.fixture(params=['row', 'file', 'memory'])
def refused(request, app, module, provider, own_connections, monkeypatch):
    """A refusal known by its row, or only by its file or this process: the database did not take it."""
    from services.hsm import pin_guard
    store, broken = pin_guard._store, []

    def not_yet(*args):
        if request.param != 'row' and not broken:
            raise RuntimeError('database is locked')
        return store(*args)
    if request.param == 'memory':
        request.getfixturevalue('no_file')
    monkeypatch.setattr(pin_guard, '_store', not_yet)
    _refuse(app, module, provider)
    yield request.param
    broken.append(True)
    pin_guard._unsaved.pop(provider, None)


@contextlib.contextmanager
def _commit_fails_once():
    """The database refuses the next COMMIT it is sent."""
    from sqlalchemy import event
    engine, left = db.engine, [True]

    def fail(_connection):
        if left:
            left.clear()
            raise RuntimeError('database is locked')
    event.listen(engine, 'commit', fail)
    try:
        with pytest.raises(Exception):  # noqa: B017 - the session says it, or that it cannot go on
            yield
    finally:
        event.remove(engine, 'commit', fail)
        db.session.rollback()
    assert not left


def _still_refused(app, module, pid):
    module.pins.clear()
    with app.app_context():
        with pytest.raises(HsmSuspended):
            HsmService.sync_keys(pid)
    assert module.pins == []


def test_a_test_whose_commit_fails_keeps_the_refusal(app, module, provider, refused):
    module.pin = '1234'
    with app.app_context(), _commit_fails_once():
        HsmService.test_provider(provider, retry=True)
    _still_refused(app, module, provider)
    with app.app_context():
        assert HsmService.test_provider(provider, retry=True)['success'] is True
        HsmService.sync_keys(provider)
        assert _row(provider) is None and not _marker(provider).exists()


def test_a_new_pin_whose_commit_fails_keeps_the_refusal(app, module, provider, refused):
    with app.app_context(), _commit_fails_once():
        HsmService.update_provider(provider, config=module.config(pin='5678'))
    _still_refused(app, module, provider)


@pytest.mark.parametrize('undone', ['savepoint', 'outer savepoint', 'whole', 'closed'])
def test_a_lift_undone_by_a_savepoint_keeps_the_refusal(app, module, provider, refused, undone):
    from services.hsm import pin_guard
    with app.app_context():
        db.session.add(SystemConfig(key=f'busy_{provider}', value='x'))
        db.session.flush()  # SQLite: a savepoint inside a transaction, not one of its own
        outer = db.session.begin_nested()
        inner = db.session.begin_nested()
        assert pin_guard.lift(provider)
        assert pin_guard.refused_since(provider) is None  # for this transaction
        assert _elsewhere(app, lambda: pin_guard.refused_since(provider))
        if undone == 'savepoint':
            inner.rollback()
            outer.commit()
            db.session.commit()
        elif undone == 'outer savepoint':
            inner.commit()
            outer.rollback()
            db.session.commit()
        else:
            inner.commit()
            outer.commit()
            db.session.rollback() if undone == 'whole' else db.session.close()
        db.session.add(SystemConfig(key=f'busy_{provider}_2', value='x'))
        db.session.commit()  # the next transaction of the session
        SystemConfig.query.filter_by(key=f'busy_{provider}_2').delete()
        db.session.commit()
    _still_refused(app, module, provider)


def test_a_refusal_met_before_the_commit_of_an_earlier_test_holds(app, module, provider, refused):
    from services.hsm import pin_guard

    def another_test():
        hsm = HsmService._get_provider_instance(db.session.get(HsmProvider, provider))
        with pytest.raises(HsmCredentialsRefused), hsm.login_turn(retry_of=pin_guard.refused_since(provider)):
            hsm.test_connection()
        return True
    with app.app_context():
        assert pin_guard.lift(provider)
        assert _elsewhere(app, another_test)
        db.session.commit()
    _still_refused(app, module, provider)


def test_a_lift_ends_the_refusals_two_processes_met(app, module, provider, own_connections, monkeypatch):
    """The file of another one, later than what this process still remembers."""
    from services.hsm import pin_guard
    monkeypatch.setattr(pin_guard, '_store', lambda *_: 1 / 0)
    _refuse(app, module, provider)
    _marker(provider).write_text('2999-01-01T00:00:00+00:00')
    with app.app_context():
        assert pin_guard.lift(provider)
        assert pin_guard.refused_since(provider) is None
        db.session.commit()
        assert pin_guard.refused_since(provider) is None and not _marker(provider).exists()


# -- what ends it

def test_a_new_pin_ends_it(app, auth_client, module, provider):
    _refuse(app, module, provider)
    r = auth_client.put(f'/api/v2/hsm/providers/{provider}', json={'config': module.config(pin='5678')})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['status'] == 'unknown' and r.get_json()['data']['error_message'] is None
    module.pin = '5678'
    with app.app_context():
        assert _row(provider) is None
        HsmService.sync_keys(provider)
    assert module.pins == ['1234', '5678']


@pytest.mark.parametrize('config', [{'user_pin': '********'}, {'user_pin': '1234'},
                                    {'user_pin': '1234', 'slot_index': ''}])
def test_saving_the_same_pin_does_not(app, auth_client, module, provider, config):
    _refuse(app, module, provider)
    r = auth_client.put(f'/api/v2/hsm/providers/{provider}', json={'config': {**module.config(), **config}})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['status'] == 'error' and 'PIN' in r.get_json()['data']['error_message']
    with app.app_context(), pytest.raises(HsmSuspended):
        HsmService.sync_keys(provider)
    assert module.pins == ['1234']


def test_renaming_it_does_not(app, auth_client, module, provider):
    _refuse(app, module, provider)
    assert auth_client.put(f'/api/v2/hsm/providers/{provider}',
                           json={'name': f'renamed {uuid.uuid4().hex[:6]}'}).status_code == 200
    with app.app_context(), pytest.raises(HsmSuspended):
        HsmService.sync_keys(provider)
    assert module.pins == ['1234']


def test_an_administrator_s_test_is_one_attempt_and_ends_it_when_taken(app, auth_client, module, provider):
    _refuse(app, module, provider)
    url = f'/api/v2/hsm/providers/{provider}/test'
    r = auth_client.post(url).get_json()['data']
    assert r['success'] is False and 'refused its PIN' in r['message']
    assert module.pins == ['1234', '1234']
    with app.app_context():
        assert _row(provider)
        with pytest.raises(HsmSuspended):
            HsmService.sync_keys(provider)
    module.pin = '1234'  # set back on the module
    assert auth_client.post(url).get_json()['data']['success'] is True
    assert module.pins == ['1234'] * 3
    with app.app_context():
        assert _row(provider) is None and not _marker(provider).exists()
        HsmService.sync_keys(provider)
        assert db.session.get(HsmProvider, provider).status == 'connected'


def test_two_tests_at_once_are_one_attempt(app, module, provider, own_connections):
    _refuse(app, module, provider)
    module.hold = 0.5
    results = []

    def test():
        with app.app_context():
            results.append(HsmService.test_provider(provider, retry=True))
    both = [threading.Thread(target=test) for _ in range(2)]
    for one in both:
        one.start()
    for one in both:
        one.join(30)
    assert [r['success'] for r in results] == [False, False]
    assert module.pins == ['1234', '1234']


@pytest.mark.parametrize('pin, lifted', [('5678', True), ('1234', False)])
def test_a_restore_ends_it_only_with_another_pin(app, module, provider, pin, lifted):
    from services.backup import BackupService
    _refuse(app, module, provider)
    with app.app_context():
        row = db.session.get(HsmProvider, provider)
        archived = {'name': row.name, 'type': row.type, 'config': json.dumps(module.config(pin=pin))}
        BackupService()._restore_hsm_providers({'hsm_providers': [archived]}, {'hsm_providers': 0})
        db.session.commit()
        assert (_row(provider) is None) is lifted
        assert db.session.get(HsmProvider, provider).status == ('unknown' if lifted else 'error')


def test_the_state_never_travels_in_a_backup(app, module, provider):
    from services.backup import BackupService
    _refuse(app, module, provider)
    key = f'hsm_pin_refused_{provider}'
    with app.app_context():
        service = BackupService()
        assert key not in service._export_configuration(True)['settings']
        db.session.delete(_row(provider))
        db.session.commit()
        for marked in ([], [key]):
            service._restore_settings({'configuration': {'settings': {key: 'x'}, 'encrypted_settings': marked}},
                                      {'settings': 0})
            db.session.commit()
            assert _row(provider) is None


def test_a_deleted_provider_leaves_nothing_to_the_next_one(app, module):
    with app.app_context():
        pid = HsmService.create_provider(f'gone {uuid.uuid4().hex[:8]}', 'pkcs11', module.config()).id
        _refuse(app, module, pid)
        HsmService.delete_provider(pid)
        assert _row(pid) is None
        # Rows left by a bulk deletion: the id serves again
        db.session.add(SystemConfig(key=f'hsm_pin_refused_{pid}', value='x'))
        db.session.commit()
        _marker(pid).write_text('x')
        db.session.add(HsmProvider(id=pid, name=f'next {uuid.uuid4().hex[:8]}', type='pkcs11',
                                   config=json.dumps(module.config())))
        db.session.commit()
        assert _row(pid) is None and not _marker(pid).exists()
    _forget(app, pid)


def test_a_new_token_with_the_same_pin_is_tried(app, module, monkeypatch):
    """The image made the token anew: what the old one refused says nothing of it."""
    with app.app_context():
        kept = HsmProvider.query.filter_by(name='SoftHSM-Default').first()
        if kept:
            pytest.skip('a SoftHSM-Default provider exists here')
        pid = HsmService.create_provider('SoftHSM-Default', 'pkcs11',
                                         {**module.config(), 'token_label': 'UCM-Default'}).id
    try:
        _refuse(app, module, pid)
        monkeypatch.setenv('HSM_DEFAULT_PIN', '1234')
        monkeypatch.setenv('HSM_TOKEN_CREATED', '1')
        module.pin = '1234'
        with app.app_context():
            HsmService.auto_register_softhsm()
            assert _row(pid) is None
            HsmService.sync_keys(pid)
        assert module.pins == ['1234', '1234']
        # A later start of the same image finds the token as it was
        monkeypatch.delenv('HSM_TOKEN_CREATED')
        module.pin = 'changed on the module'
        with app.app_context():
            with pytest.raises(HsmCredentialsRefused):
                HsmService.sync_keys(pid)
            HsmService.auto_register_softhsm()
            with pytest.raises(HsmSuspended):
                HsmService.sync_keys(pid)
        assert module.pins == ['1234'] * 3
    finally:
        _forget(app, pid)


def test_a_cloudhsm_password_counts_as_the_pin(app, module):
    with app.app_context():
        config = {'module_path': module.path, 'token_label': 'counted', 'hsm_user': 'cu', 'hsm_password': 'one'}
        pid = HsmService.create_provider(f'cloudhsm {uuid.uuid4().hex[:8]}', 'aws-cloudhsm', config).id
        try:
            for _ in range(2):
                with pytest.raises(HsmCredentialsRefused):
                    HsmService.sync_keys(pid)
            HsmService.update_provider(pid, config={**config, 'hsm_password': 'two'})
            with pytest.raises(HsmCredentialsRefused):
                HsmService.sync_keys(pid)
        finally:
            _forget(app, pid)
    assert module.pins == ['cu:one', 'cu:two']


# -- a real library

@pytest.mark.skipif(not HAS_SOFTHSM, reason='SoftHSM not installed')
def test_softhsm_sees_a_wrong_pin_once(app, tmp_path, monkeypatch):
    from tests.test_issue_366_hsm_ecdsa_der import _release_pkcs11_lib
    conf = tmp_path / 'softhsm2.conf'
    (tmp_path / 'tokens').mkdir()
    conf.write_text(f"directories.tokendir = {tmp_path / 'tokens'}\nobjectstore.backend = file\nlog.level = ERROR\n")
    monkeypatch.setenv('SOFTHSM2_CONF', str(conf))
    label = f'pin{uuid.uuid4().hex[:6]}'
    subprocess.run(['softhsm2-util', '--init-token', '--free', '--label', label, '--so-pin', '1234', '--pin', '1234'],
                   check=True, capture_output=True, env={**os.environ, 'SOFTHSM2_CONF': str(conf)})
    _release_pkcs11_lib(pkcs11, SOFTHSM_LIB)
    asked = []
    real = pkcs11_provider.Pkcs11Provider.connect

    def counted(self):
        asked.append(self.user_pin)
        return real(self)
    monkeypatch.setattr(pkcs11_provider.Pkcs11Provider, 'connect', counted)
    config = {'module_path': SOFTHSM_LIB, 'token_label': label, 'user_pin': '9999'}
    with app.app_context():
        pid = HsmService.create_provider(label, 'pkcs11', config).id
        try:
            for _ in range(3):
                with pytest.raises(HsmCredentialsRefused):
                    HsmService.sync_keys(pid)
            HsmService.update_provider(pid, config={**config, 'user_pin': '1234'})
            assert HsmService.sync_keys(pid)['listing_errors'] == 0
        finally:
            _forget(app, pid)
            _release_pkcs11_lib(pkcs11, SOFTHSM_LIB)
    assert asked == ['9999', '1234']

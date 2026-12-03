"""The TOTP secret is stored under the database key (RFC 6238 §5.1), once no node older than
3.5 reads the column: such a node would take the token for the secret and refuse every code.

A secret stored in the clear before is still accepted, and encrypted by the elected node's
task or by its next accepted code. A token this node's key does not open refuses the code.
Runs on SQLite and, through scripts/ci/pg-app-tests.txt, on PostgreSQL (a token of a 32
character secret is 140 characters long).
"""
import logging
import uuid
from datetime import timedelta

import pyotp
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from models import User, db
from tests.cluster_clock_support import freeze_cluster_clock
from tests.test_webauthn_second_factor import _password, _post, make_user  # noqa: F401 (fixture)
from utils.encryption import SecretUnreadable, decrypt_value, get_cipher, is_encrypted

RECOVERY = 'ABCD-EF01-2345-6789'


def _stored(username):
    return db.session.execute(text('SELECT totp_secret FROM users WHERE username = :u'),
                              {'u': username}).scalar()


def _store_raw(username, value):
    db.session.execute(text('UPDATE users SET totp_secret = :v WHERE username = :u'),
                       {'v': value, 'u': username})
    db.session.commit()
    db.session.expire_all()


def _user(username):
    return User.query.filter_by(username=username).one()


def _clear_secret(app, make_user, secret=None, recovery=False):
    """A confirmed TOTP account whose secret was written in the clear by an earlier version."""
    from utils.backup_codes import hash_codes
    username, _key, _ = make_user(key=False)
    secret = secret or pyotp.random_base32()
    with app.app_context():
        _store_raw(username, secret)
        if recovery:
            _user(username).backup_codes = hash_codes([RECOVERY])
            db.session.commit()
    return username, secret


def _sign_in(app, username, code):
    c = app.test_client()
    assert _password(c, username).status_code == 200
    return _post(c, '/api/v2/auth/login/2fa', {'code': code})


def test_a_confirmed_secret_is_stored_encrypted_and_its_code_accepted(app, make_user):
    username, _key, _ = make_user(totp=False, key=False)
    c = app.test_client()
    assert _password(c, username).status_code == 200
    r = _post(c, '/api/v2/account/2fa/enable', {})
    assert r.status_code == 200, r.data
    secret = r.get_json()['data']['secret']
    with app.app_context():
        stored = _stored(username)
        assert stored.startswith('gAAAAA') and secret not in stored
        assert decrypt_value(stored) == secret
    r = _post(c, '/api/v2/account/2fa/confirm', {'code': pyotp.TOTP(secret).now()})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _user(username).totp_confirmed is True
        assert _stored(username).startswith('gAAAAA')


def test_a_token_of_a_32_character_secret_fits_the_column(app, make_user):
    username, _key, _ = make_user(totp=False, key=False)
    secret = pyotp.random_base32(32)
    with app.app_context():
        user = _user(username)
        user.totp_secret = secret
        db.session.commit()
        db.session.expire_all()
        assert len(_stored(username)) == 140
        assert _user(username).totp_secret == secret


def test_a_secret_in_the_clear_is_accepted_then_encrypted_by_its_accepted_code(app, make_user):
    username, secret = _clear_secret(app, make_user)
    r = _sign_in(app, username, '000000' if pyotp.TOTP(secret).now() != '000000' else '111111')
    assert r.status_code == 401
    with app.app_context():
        assert _stored(username) == secret  # a wrong code writes nothing
    r = _sign_in(app, username, pyotp.TOTP(secret).now())
    assert r.status_code == 200, r.data
    with app.app_context():
        stored = _stored(username)
        assert is_encrypted(stored) and decrypt_value(stored) == secret
        assert _user(username).totp_secret == secret


def test_the_task_encrypts_the_secrets_in_the_clear_once_and_keeps_them_usable(app, make_user):
    from auth.totp import consume_totp
    username, secret = _clear_secret(app, make_user)
    assert app.scheduler.run_task_now('totp_secret_encryption')['last_status'] == 'ok'
    with app.app_context():
        token = _stored(username)
        assert is_encrypted(token) and decrypt_value(token) == secret
    assert app.scheduler.run_task_now('totp_secret_encryption')['last_status'] == 'ok'
    with app.app_context():
        assert _stored(username) == token  # a second pass changes nothing
        user = _user(username)
        assert consume_totp(user, pyotp.TOTP(secret).now())
        db.session.commit()


def test_the_task_leaves_a_value_written_meanwhile(app, make_user, monkeypatch):
    """Each row is written only where it still holds the value the pass read."""
    import auth.totp as totp
    username, secret = _clear_secret(app, make_user)
    newer = pyotp.random_base32()
    real = totp.encrypt_value

    def racing(value):
        db.session.execute(text('UPDATE users SET totp_secret = :v WHERE username = :u'),
                           {'v': newer, 'u': username})
        return real(value)
    monkeypatch.setattr(totp, 'encrypt_value', racing)
    with app.app_context():
        totp.scheduled_encrypt_secrets()
        assert _stored(username) == newer


@pytest.fixture
def older_node(app, monkeypatch):
    """HA, this node 'totp-a', a 3.4 node 'totp-b' beating; yields a function that stops it."""
    from config.settings import Config
    from models.cluster import ClusterNode
    from services.scheduler_leader import cluster_utc_now
    monkeypatch.setattr(Config, 'HA_MODE', True)
    monkeypatch.setattr(Config, 'NODE_ID', 'totp-a')
    freeze_cluster_clock(monkeypatch)
    name = f'totp-b-{uuid.uuid4().hex[:6]}'
    with app.app_context():
        now = cluster_utc_now()
        db.session.add(ClusterNode(node_id=name, started_at=now - timedelta(minutes=10),
                                   heartbeat_at=now, is_leader=False, pid=1, version='3.4'))
        db.session.commit()

    def stops():
        with app.app_context():
            db.session.get(ClusterNode, name).pid = None
            db.session.commit()
    yield stops
    with app.app_context():
        ClusterNode.query.filter_by(node_id=name).delete(synchronize_session=False)
        db.session.commit()


def test_a_3_4_node_keeps_the_secrets_in_the_clear_until_it_is_gone(app, make_user, older_node):
    from auth.totp import consume_totp, scheduled_encrypt_secrets
    username, _key, _ = make_user(totp=False, key=False)
    secret = pyotp.random_base32()
    with app.app_context():
        user = _user(username)
        user.totp_secret, user.totp_confirmed = secret, True
        db.session.commit()
        assert _stored(username) == secret  # the 3.4 node reads it as it is
        scheduled_encrypt_secrets()
        assert _stored(username) == secret
        assert consume_totp(_user(username), pyotp.TOTP(secret).now())
        db.session.commit()
        assert _stored(username) == secret
    older_node()
    with app.app_context():
        scheduled_encrypt_secrets()  # the next pass, without a restart
        stored = _stored(username)
        assert is_encrypted(stored) and decrypt_value(stored) == secret
        user = _user(username)
        user.totp_secret = secret
        db.session.commit()
        assert is_encrypted(_stored(username))


def _unreadable(app, make_user):
    """A confirmed account whose secret is a token under another installation's key."""
    username, secret = _clear_secret(app, make_user, recovery=True)
    token = Fernet(Fernet.generate_key()).encrypt(secret.encode()).decode()
    with app.app_context():
        _store_raw(username, token)
    return username, secret, token


def test_a_token_this_key_does_not_open_refuses_the_code_and_names_no_value(app, make_user, caplog):
    username, secret, token = _unreadable(app, make_user)
    with caplog.at_level(logging.WARNING, logger='auth.totp'):
        r = _sign_in(app, username, pyotp.TOTP(secret).now())
    assert r.status_code == 401, r.data
    assert 'cannot be decrypted' in caplog.text
    assert secret not in caplog.text and token not in caplog.text
    with app.app_context():
        assert _stored(username) == token  # nothing is written over it
        with pytest.raises(SecretUnreadable):
            _user(username).totp_secret  # never the stored token in its place
    # The recovery codes are the way back in
    r = _sign_in(app, username, RECOVERY)
    assert r.status_code == 200, r.data


def test_an_unreadable_secret_refuses_the_disable_code_without_an_error(app, make_user):
    username, secret, _token = _unreadable(app, make_user)
    c = app.test_client()
    assert _password(c, username).status_code == 200
    assert _post(c, '/api/v2/auth/login/2fa', {'code': RECOVERY}).status_code == 200
    r = _post(c, '/api/v2/account/2fa/disable', {'code': pyotp.TOTP(secret).now()})
    assert r.status_code == 400 and r.get_json()['message'] == 'Invalid verification code', r.data


def test_the_database_key_rewrap_reencrypts_the_secret(app, make_user, monkeypatch):
    import services.db_key_rewrap as rewrap_mod
    username, _key, _ = make_user(totp=False, key=False)
    secret = pyotp.random_base32()
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    with app.app_context():
        _store_raw(username, Fernet(old_key).encrypt(secret.encode()).decode())
        user_id = _user(username).id
    real = rewrap_mod.secret_values
    label = f'users {user_id} totp_secret'
    monkeypatch.setattr(rewrap_mod, 'secret_values', lambda: [s for s in real() if s.label == label])
    with app.app_context():
        assert rewrap_mod.rewrap([old_key], new_key)['rewritten'] == 1
        assert Fernet(new_key).decrypt(_stored(username).encode()).decode() == secret


def test_the_current_key_opens_what_the_setter_wrote(app, make_user):
    username, _key, _ = make_user(totp=False, key=False)
    with app.app_context():
        user = _user(username)
        user.totp_secret = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'
        db.session.commit()
        assert get_cipher().decrypt(_stored(username).encode()) == b'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'
        user = _user(username)
        user.totp_secret = None
        db.session.commit()
        assert _stored(username) is None


@pytest.fixture
def hex_database_key(monkeypatch):
    """UCM_DB_ENCRYPTION_KEY set to hex output, which no Fernet cipher accepts."""
    monkeypatch.setenv('UCM_DB_ENCRYPTION_KEY', 'a1' * 32)
    get_cipher.cache_clear()
    yield
    monkeypatch.undo()
    get_cipher.cache_clear()


def test_a_database_key_that_is_not_a_fernet_key_leaves_the_secrets_in_the_clear(app, make_user, hex_database_key):
    username, secret = _clear_secret(app, make_user)
    r = _sign_in(app, username, pyotp.TOTP(secret).now())
    assert r.status_code == 200, r.data
    assert app.scheduler.run_task_now('totp_secret_encryption')['last_status'] == 'ok'
    with app.app_context():
        assert _stored(username) == secret

    fresh, _key, _ = make_user(totp=False, key=False)
    c = app.test_client()
    assert _password(c, fresh).status_code == 200
    r = _post(c, '/api/v2/account/2fa/enable', {})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _stored(fresh) == r.get_json()['data']['secret']

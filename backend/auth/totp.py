"""TOTP verification with one-time use (RFC 6238 §5.2)."""
import hmac
import logging
import time
import unicodedata

import pyotp
from sqlalchemy import or_, select, update
from sqlalchemy.orm.attributes import set_committed_value

from models import User, db
from utils.encryption import SecretUnreadable, encrypt_value, is_encrypted

logger = logging.getLogger(__name__)

# One time step of clock drift either way, as RFC 6238 §5.2 recommends at most.
VALID_WINDOW = 1

# The first version that reads a secret stored under the database key: an older node in HA
# takes the token for the secret and refuses every code, so nothing is encrypted while one beats.
ENCRYPTED_FROM = '3.5-dev'


def encryption_allowed() -> bool:
    """The database key makes a cipher and no node older than ENCRYPTED_FROM beats in the cluster."""
    from auth.api_key_networks import nodes_not_enforcing
    from utils.encryption import get_cipher
    from utils.ha import ha_enabled
    # A key that is not a Fernet key (hex, say) keeps the secrets in the clear, as before 3.5
    try:
        get_cipher()
    except Exception:
        return False
    if not ha_enabled():
        return True
    with db.session.no_autoflush:  # called from a setter: never flushes a half-built row
        return not nodes_not_enforcing(ENCRYPTED_FROM)


def stored_secret(value):
    """What users.totp_secret holds for ``value``: a token once encryption is allowed."""
    if not value:
        return None
    if is_encrypted(value) or not encryption_allowed():
        return value
    return encrypt_value(value)


def matched_step(secret, code, now=None):
    """Time step whose code equals ``code`` within the window, or None."""
    if not secret or not code:
        return None
    # NFKC like pyotp (fullwidth digits); compare_digest needs ASCII, so compare bytes.
    code = unicodedata.normalize('NFKC', str(code)).strip()
    if not (code.isascii() and code.isdigit()):
        return None
    try:
        totp = pyotp.TOTP(secret)
        totp.byte_secret()
    except ValueError:
        # pyotp refuses secrets under 112 bits or not base32: their codes are wrong codes
        logger.warning('TOTP secret unusable (not base32 or under 112 bits): code refused')
        return None
    current = int((time.time() if now is None else now) // totp.interval)
    for step in range(current - VALID_WINDOW, current + VALID_WINDOW + 1):
        if hmac.compare_digest(totp.generate_otp(step).encode(), code.encode()):
            return step
    return None


def consume_totp(user, code) -> bool:
    """Accept ``code`` once: its step must be later than the last one accepted.

    The step is claimed with a conditional UPDATE in the caller's transaction,
    so two requests racing with the same code cannot both succeed; the caller
    commits.
    """
    try:
        secret = user.totp_secret
    except SecretUnreadable as exc:
        logger.warning('User %s: code refused, %s', user.id, exc)
        return False
    if not secret:
        return False
    step = matched_step(secret, code)
    if step is None:
        return False
    claimed = db.session.execute(
        update(User)
        .where(User.id == user.id,
               or_(User.totp_last_step.is_(None), User.totp_last_step < step))
        .values(totp_last_step=step)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        return False
    set_committed_value(user, 'totp_last_step', step)
    _encrypt_in_place(user, secret)
    return True


def _encrypt_in_place(user, secret):
    """A secret still in the clear, encrypted in the caller's transaction once allowed."""
    stored = user._totp_secret
    if stored != secret or not encryption_allowed():
        return
    token = encrypt_value(secret)
    if _write_token(user.id, stored, token):
        set_committed_value(user, '_totp_secret', token)


def _write_token(user_id, stored, token) -> bool:
    """Only over the value read: a secret changed meanwhile is left as it is."""
    return db.session.execute(
        update(User).where(User.id == user_id, User._totp_secret == stored)
        .values({User._totp_secret: token})
        .execution_options(synchronize_session=False)
    ).rowcount == 1


def scheduled_encrypt_secrets() -> int:
    """Elected node: every secret still in the clear, encrypted once no older node beats.
    Replayed by the scheduler, so a cluster upgraded without a restart gets there too."""
    if not encryption_allowed():
        return 0
    rows = db.session.execute(
        select(User.id, User._totp_secret)
        .where(User._totp_secret.isnot(None), User._totp_secret != '')
    ).all()
    done = 0
    try:
        for user_id, stored in rows:
            if not is_encrypted(stored):
                done += _write_token(user_id, stored, encrypt_value(stored))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    if done:
        logger.info('%d TOTP secret(s) encrypted under the database key', done)
    return done

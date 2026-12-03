"""A session proves its holder again before an act that outlives it (OWASP ASVS 4.0.3 V3.7.1).

Password checks made here count per account apart from the login's, so a stolen session
cannot lock the holder out of signing in; the authenticator code shares the login's counter.
"""
# user id -> {'count', 'locked_until'}, as the second factor's tracker
_SESSION_PASSWORD_FAILED = {}


def _too_many():
    from utils.response import error_response
    return error_response('Too many failed attempts. Try again later.', 429)


def _check_password(user, password):
    from api.v2.auth_methods import _check_2fa_lockout, _clear_2fa_failures, _record_2fa_failure
    from models import db
    from utils.response import error_response
    key = str(user.id)
    if _check_2fa_lockout(key, _SESSION_PASSWORD_FAILED):
        return _too_many()
    if user.check_password(password):
        _clear_2fa_failures(key, _SESSION_PASSWORD_FAILED)
        db.session.commit()  # saves a rehashed password
        return None
    _record_2fa_failure(key, _SESSION_PASSWORD_FAILED)
    if _check_2fa_lockout(key, _SESSION_PASSWORD_FAILED):
        from services.audit_service import AuditService
        AuditService.log_action(
            action='session_password_locked', resource_type='user', resource_id=key,
            resource_name=user.username, success=False,
            details=f'Password checks in a session locked for {user.username}',
        )
    return error_response('Invalid password', 403, details={'reauth': 'password'})


def confirm_account_holder(user, data):
    """None once the caller proved again that the account is theirs, else the 403 or 429 to
    send: the local password when the account has one, its authenticator code otherwise."""
    from api.v2.sso.account_state import SSO_NO_PASSWORD
    from utils.response import error_response
    data = data if isinstance(data, dict) else {}
    if user.password_hash != SSO_NO_PASSWORD:
        password = data.get('password')
        if not isinstance(password, str) or not password:
            return error_response('Enter your password to confirm this change', 403,
                                  details={'reauth': 'password'})
        return _check_password(user, password)
    if not user.totp_confirmed:
        return error_response('This account has no password and no authenticator app to '
                              'confirm this change: set up an authenticator app first', 403,
                              details={'reauth': 'none'})
    code = data.get('code')
    if not isinstance(code, str) or not code.strip():
        return error_response('Enter your authenticator code to confirm this change', 403,
                              details={'reauth': 'code'})
    from api.v2.auth_methods import (
        _2fa_failed_attempts, _check_2fa_lockout, _clear_2fa_failures, _record_2fa_failure,
    )
    from auth.totp import consume_totp
    from auth.twofa_enforcement import lock_user
    from models import db
    key = str(user.id)
    if _check_2fa_lockout(key, _2fa_failed_attempts):
        return _too_many()
    holder = lock_user(user.id)
    if holder is None or not consume_totp(holder, code.strip()):
        db.session.rollback()
        _record_2fa_failure(key, _2fa_failed_attempts)
        return error_response('Invalid verification code', 403, details={'reauth': 'code'})
    db.session.commit()  # the step is spent even if the change fails afterwards
    _clear_2fa_failures(key, _2fa_failed_attempts)
    return None

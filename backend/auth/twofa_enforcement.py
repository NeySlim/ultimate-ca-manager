"""2FA enforcement policy (#141).

Centralises the decision "must this login enrol a second factor (TOTP or a
security key) before getting a full session?" so the login flows, the
require_auth gate, and the factor-removal guards all agree. Local accounts are gated by the global ``enforce_2fa`` setting; SSO
accounts by their provider's own ``enforce_2fa`` toggle (independent switches).
"""
import logging

logger = logging.getLogger(__name__)

# Session flag marking a partially-authenticated session that may only reach the
# 2FA enrolment endpoints until TOTP is confirmed or a security key registered.
ENROLL_SESSION_KEY = 'must_enroll_2fa'

# Exact request paths reachable while in the forced-enrolment state. Everything
# else returns 403 until the user confirms TOTP (or logs out).
# Read only, for both forced prompts: they render in the user's language and theme
PROMPT_READABLE_PATHS = frozenset({'/api/v2/account/preferences'})

ENROLL_ALLOWED_PATHS = frozenset({
    '/api/v2/account/2fa/enable',
    '/api/v2/account/2fa/confirm',
    '/api/v2/webauthn/register/options',
    '/api/v2/webauthn/register/verify',
    '/api/v2/auth/logout',
    '/api/v2/auth/lock',
})

# Auth methods that are themselves a strong second factor — never additionally
# forced to enrol TOTP. mTLS in particular is the documented break-glass path.
_EXEMPT_AUTH_METHODS = frozenset({'mtls', 'webauthn'})


def global_enforce_2fa():
    """True when the global 'Enforce Two-Factor Authentication' toggle is ON."""
    try:
        from models import SystemConfig
        cfg = SystemConfig.query.filter_by(key='enforce_2fa').first()
        return bool(cfg and cfg.value == 'true')
    except Exception as e:  # pragma: no cover - defensive
        logger.warning(f"Failed to read enforce_2fa setting: {e}")
        return False


def enforcement_active_for(user, *, provider=None):
    """Whether 2FA is *mandated* for this user, ignoring current enrolment state.

    Local accounts are gated by the global toggle; SSO accounts by their
    provider's own toggle. Exempt users are never subject to enforcement. Used
    both by :func:`must_enroll_2fa` and by the self-disable guard.
    """
    if user is None:
        return False
    if getattr(user, 'totp_exempt', False):
        return False
    if user.is_local:
        return global_enforce_2fa()
    if provider is not None:
        return bool(getattr(provider, 'enforce_2fa', False))
    # Outside a sign-in through one of them: any provider of the account that enforces it
    return any(row.provider is not None and row.provider.enforce_2fa for row in user.sso_identities)


def has_security_key(user, *, excluding=None):
    """Whether ``user`` keeps an enabled WebAuthn key (other than ``excluding``)."""
    from models.webauthn import WebAuthnCredential
    query = WebAuthnCredential.query.filter_by(user_id=user.id, enabled=True)
    if excluding is not None:
        query = query.filter(WebAuthnCredential.id != excluding)
    return query.first() is not None


def key_is_second_factor(user):
    """A password login must also present a key: enforced 2FA or the user's own choice."""
    return enforcement_active_for(user) or bool(getattr(user, 'webauthn_2fa', False))


def second_factor_methods(user):
    """Second factors a password login asks for: empty when it asks for none."""
    methods = ['totp'] if getattr(user, 'totp_confirmed', False) else []
    if has_security_key(user) and (methods or key_is_second_factor(user)):
        methods.append('webauthn')
    return methods


def would_leave_no_second_factor(user, *, dropping_totp=False, dropping_key=None,
                                 dropping_choice=False):
    """True when required 2FA (enforced, or a key the user turned on) would be left
    with neither TOTP nor an enabled key.

    ``dropping_choice``: the key stops being the user's own second factor. Under
    enforcement without TOTP that choice is what keeps a factor once enforcement is
    lifted (disable_2fa sets it), so it stays; outside enforcement it is the user's own."""
    if dropping_choice:
        return (enforcement_active_for(user) and bool(getattr(user, 'webauthn_2fa', False))
                and not getattr(user, 'totp_confirmed', False) and has_security_key(user))
    required = enforcement_active_for(user) or (
        bool(getattr(user, 'webauthn_2fa', False)) and has_security_key(user))
    if not required:
        return False
    totp_left = bool(getattr(user, 'totp_confirmed', False)) and not dropping_totp
    return not totp_left and not has_security_key(user, excluding=dropping_key)


def lock_user(user_id):
    """The user row, read afresh after a no-op UPDATE of it: that write holds the row
    lock on PostgreSQL and the database write lock on SQLite until commit, so changes
    to one account's second factors run one at a time."""
    from sqlalchemy import update
    from sqlalchemy.orm import selectinload
    from models import User, db
    db.session.execute(update(User).where(User.id == user_id)
                       .values(webauthn_2fa=User.webauthn_2fa)
                       .execution_options(synchronize_session=False))
    # Its SSO identities read under the lock as well
    return (db.session.query(User).filter_by(id=user_id)
            .options(selectinload(User.sso_identities)).populate_existing().one_or_none())


def lock_for_factor_change(user_id, *, dropping_totp=False, dropping_key=None,
                           dropping_choice=False):
    """(locked user, refused): the guard is read under the lock, never before it."""
    user = lock_user(user_id)
    if user is None:
        return None, False
    return user, would_leave_no_second_factor(
        user, dropping_totp=dropping_totp, dropping_key=dropping_key,
        dropping_choice=dropping_choice)


# Every refusal to remove the last factor of required 2FA carries this reason
LAST_FACTOR_REASON = 'last_second_factor'


def last_factor_refusal(message):
    """The 403 of a user's own request that would leave required 2FA without a factor."""
    from utils.response import error_response
    return error_response(message, 403, {'reason': LAST_FACTOR_REASON})


def must_enroll_2fa(user, *, auth_method='password', provider=None):
    """Whether this login gets a restricted session until a second factor is enrolled.

    Enrolled means confirmed TOTP or an enabled security key. Password and LDAP
    logins are later challenged for that factor; OIDC and SAML logins get this
    enrolment gate alone. False for exempt users and for mTLS/WebAuthn logins.
    """
    if getattr(user, 'totp_confirmed', False) or has_security_key(user):
        return False
    if auth_method in _EXEMPT_AUTH_METHODS:
        return False
    return enforcement_active_for(user, provider=provider)

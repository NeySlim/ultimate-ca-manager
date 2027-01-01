"""
Unified Authentication Manager v3.0
Supports: Session Cookies, API Keys

SIMPLE, ROBUST, TESTABLE
"""

import hashlib
import logging
import secrets
import json
from datetime import datetime, timedelta
from functools import wraps
from flask import request, jsonify, g, session, current_app, has_request_context
from services.settings_registry import SETTINGS
from utils.datetime_utils import utc_now, utc_isoformat
from utils.db_transaction import commit_or_rollback

# Import models (will be created)
try:
    from models import User, db
    from models.api_key import APIKey
except ImportError:
    # For testing without full app
    APIKey = None
    User = None
    db = None

logger = logging.getLogger(__name__)


# Every UCM API key starts with it; a bearer token without it is not ours.
API_KEY_PREFIX = 'ucm_ak_'


def presented_api_key(request_obj):
    """API key from ``X-API-Key``, or from ``Authorization: Bearer`` when the token
    carries the UCM key prefix; any other bearer token (an IdP token relayed by an
    authenticating proxy) is ignored."""
    key = (request_obj.headers.get('X-API-Key') or '').strip()
    if key:
        return key
    scheme, _, token = (request_obj.headers.get('Authorization') or '').partition(' ')
    token = token.strip()
    if scheme.lower() == 'bearer' and token.startswith(API_KEY_PREFIX):
        return token
    return None


# The identity this request already proved against the database (I6): one check per credential
_IDENTITY = '_ucm_identity'
# What a session.clear() or a lock changes in the session; a memo taken before it never matches
_SESSION_MARKS = ('session_version', 'restore_epoch', 'account_created', 'login_time',
                  'auth_method', 'cert_id', 'locked')


def _identity_key(request_obj):
    """(presented API key's digest, session id, user_id, the session's marks)."""
    key = presented_api_key(request_obj)
    if key:
        return hashlib.sha256(key.encode()).hexdigest(), None, None, None
    return (None, getattr(session, 'sid', None), session.get('user_id'),
            tuple(repr(session.get(name)) for name in _SESSION_MARKS))


def _window_open():
    """Whether this request sees a restore window or a maintenance now (no query)."""
    from services import cluster_maintenance
    from utils.sqlite_wait import window
    view = cluster_maintenance.current(refresh=False)
    return window() is not None or (view is not None and view.active())


def forget_identity():
    """The next identity check of this request goes to the database again."""
    if has_request_context():
        g.pop(_IDENTITY, None)


class AuthManager:
    """
    Unified Authentication Manager
    Handles: Sessions, API Keys
    """
    
    def __init__(self):
        """Initialize auth manager"""
        pass
    
    def authenticate_request(self, request_obj, fresh=False):
        """
        Auto-detect and authenticate request
        Priority: API Key (X-API-Key or Bearer) → Session Cookie

        A success is kept for the rest of the request under its credential; ``fresh`` checks
        against the database whatever was kept (a restore's gate, auth/restore_hold.py).

        Returns:
            dict: User info with permissions, or None if not authenticated
        """
        memo = has_request_context()
        key = _identity_key(request_obj) if memo else None
        held = g.get(_IDENTITY) if memo and not fresh else None
        opened = _window_open() if memo else False
        # A memo may predate the maintenance gate (mTLS middleware): served only when no
        # window is open now and none was open when it was taken (I4)
        if held is not None and held[0] == key and not opened and not held[2]:
            return dict(held[1], permissions=list(held[1]['permissions'] or []))
        result = self._authenticate(request_obj)
        if memo:
            # Only a success is kept: a failure takes the full path again (session cleared, certificate)
            if result:
                setattr(g, _IDENTITY, (_identity_key(request_obj), dict(result), opened))
            else:
                forget_identity()
        return result

    def _authenticate(self, request_obj):
        # 1. API key (highest priority). A key that fails is refused outright:
        # its header skipped CSRF, so it must not fall back to the session.
        api_key = presented_api_key(request_obj)
        if api_key:
            return self.verify_api_key(api_key, addr=request_obj.remote_addr)
        
        # 2. Check Session Cookie (Flask session)
        if 'user_id' in session:
            result = self.verify_session()
            if result:
                return result
        
        return None
    
    def verify_api_key(self, key, addr=None):
        """
        Verify API key and return user info
        
        Args:
            key: API key string (ucm_ak_...)
            addr: the client address, checked against the key's allowed networks
        
        Returns:
            dict: User info with permissions, or None
        """
        if not APIKey or not User:
            return None
        
        # Hash the key
        key_hash = hashlib.sha256(key.encode()).hexdigest()
        
        # Find API key in database
        api_key = APIKey.query.filter_by(
            key_hash=key_hash,
            is_active=True
        ).first()
        
        if not api_key:
            return None
        
        # Check expiration
        if api_key.expires_at and api_key.expires_at < utc_now():
            return None

        # Read here, not only cascaded at revocation: a node, a restore or an edit may skip the cascade
        if not api_key.lineage_alive():
            return None
        
        # Reject if the linked user is missing or deactivated. Without this,
        # API keys belonging to a disabled user remain valid until the key
        # itself is revoked.
        linked_user = api_key.user
        if not linked_user or not getattr(linked_user, 'active', False):
            return None

        # Outside its networks the key opens nothing and its use is not recorded; require_auth answers 403
        from auth import api_key_networks
        if not api_key_networks.admits(api_key.networks, addr):
            api_key_networks.log_refusal(api_key.id, addr, api_key.networks)
            g.api_key_refused_address = True
            return None
        
        from auth.key_scopes import hold_signing_key
        hold_signing_key(api_key)

        # last_used is telemetry: a lock its write swallows is not the request's
        from utils.sqlite_wait import lock_not_marked
        api_key.last_used_at = utc_now()
        with lock_not_marked():
            commit_or_rollback(logger, "Failed to update api_key.last_used_at")
        
        # Parse permissions from JSON
        try:
            permissions = json.loads(api_key.permissions)
        except Exception:
            permissions = []

        # Re-bind the key's scopes to the owner's CURRENT effective permissions.
        # The stored list is a snapshot from mint time, so without this a key
        # minted while its owner was an admin/operator keeps those scopes after
        # the owner is demoted (e.g. to viewer) — privilege that outlives the
        # role change. A key may narrow what its owner can do, never widen it.
        from auth.permissions import get_access
        access = get_access(linked_user)
        owner_permissions = access.global_perms
        ca_scope = {}
        if '*' not in owner_permissions:
            ca_scope = key_ca_scope(permissions, access.scoped)
            if '*' in permissions:
                # A wildcard key is worth exactly its owner's current scopes.
                permissions = list(owner_permissions)
            else:
                # Category wildcards ('read:*', 'write:*' — the shapes the UI's
                # scope presets mint) expand to the owner's current scopes in
                # that category, symmetric with the bare-'*' branch above.
                # Filtering them through has_permission() alone would drop them
                # entirely, because named roles hold only concrete scopes: a
                # demoted admin's ['read:*'] key would authenticate with NO
                # permissions even though the owner legitimately retains
                # read:cas, read:certificates, etc.
                rebound = []
                for perm in permissions:
                    if ':' in perm and perm.endswith(':*'):
                        category = perm.split(':', 1)[0]
                        matched = [
                            p for p in owner_permissions
                            if p == perm or p.split(':', 1)[0] == category
                        ]
                    elif has_permission(perm, owner_permissions):
                        matched = [perm]
                    else:
                        matched = []
                    for p in matched:
                        if p not in rebound:
                            rebound.append(p)
                permissions = rebound
        permissions = with_implied(permissions)

        return {
            'user_id': api_key.user_id,
            'user': api_key.user,
            'auth_method': 'api_key',
            'permissions': permissions,
            'ca_scope': ca_scope,
            'api_key_id': api_key.id,
            'api_key_name': api_key.name,
            'api_key_expires_at': api_key.expires_at
        }
    
    def verify_session(self):
        """
        Verify Flask session with inactivity + absolute lifetime checks.
        
        Returns:
            dict: User info, or None if session is invalid/expired
        """
        if not User:
            return None
        
        user_id = session.get('user_id')
        if not user_id:
            return None
        # A locked session opens nothing, and stays as it is until unlocked or signed out
        from auth.session_lock import is_locked
        if is_locked():
            return None
        
        user = db.session.get(User, user_id)
        if not user or not user.active:
            return None

        from auth.session_start import session_is_current
        if not session_is_current(user):
            logger.info(f"Session closed by a credential change: user={user.username}")
            session.clear()
            return None
        # mTLS off means no session a client certificate opened or unlocked lets anyone in
        from auth.certificate_sessions import is_certificate_session
        if is_certificate_session(session):
            from services.mtls_auth_service import MTLSAuthService
            if not MTLSAuthService.is_mtls_enabled():
                logger.info(f"Certificate session refused, mTLS is off: user={user.username}")
                session.clear()
                return None

        now = utc_now()
        if self.session_ended(session, now, label=user.username):
            session.clear()
            return None

        # Update last activity timestamp
        session['last_activity'] = now.isoformat()
        
        from auth.permissions import get_access
        access = get_access(user)

        return {
            'user_id': user.id,
            'user': user,
            'auth_method': 'session',
            'permissions': access.global_perms,
            'ca_scope': access.scoped,
            'session_expires': session.get('expires_at')
        }
    
    @classmethod
    def session_ended(cls, data, now, label='', limits=None, log=True):
        """Whether the session ``data`` is past its maximum lifetime or its inactivity
        timeout at ``now``; ``limits`` = (max lifetime, inactivity timeout) in seconds."""
        max_lifetime, inactivity_timeout = limits or cls.session_limits()
        for key, limit, reason, name in (('login_time', max_lifetime, 'max lifetime', 'max'),
                                         ('last_activity', inactivity_timeout, 'inactivity',
                                          'timeout')):
            value = data.get(key)
            if not value:
                continue
            try:
                if (now - datetime.fromisoformat(value)).total_seconds() > limit:
                    if log:
                        logger.info(f"Session expired ({reason}): user={label}, {key}={value}, "
                                    f"{name}={limit}s")
                    return True
            except (ValueError, TypeError) as e:
                if log:
                    logger.warning(f"Malformed session {key}={value!r} for user={label}: {e}")
        return False

    @classmethod
    def session_limits(cls):
        return cls._get_session_max_lifetime(), cls._get_session_timeout()

    @staticmethod
    def _get_session_timeout():
        """Get inactivity timeout in seconds from DB config (default 8h = 28800s)"""
        try:
            from utils.request_settings import setting_value
            return SETTINGS['session_timeout'].read(setting_value('session_timeout'))
        except Exception as e:
            logger.warning(f"Failed to read session_timeout from SystemConfig, using 8h default: {e}")
        return SETTINGS['session_timeout'].default
    
    @staticmethod
    def _get_session_max_lifetime():
        """Get absolute max session lifetime in seconds from DB config (default 24h = 86400s)"""
        try:
            from utils.request_settings import setting_value
            return SETTINGS['session_max_lifetime'].read(setting_value('session_max_lifetime'))
        except Exception as e:
            logger.warning(f"Failed to read session_max_lifetime from SystemConfig, using 24h default: {e}")
        return SETTINGS['session_max_lifetime'].default
    
    @staticmethod
    def new_api_key_secret():
        """A fresh secret, its SHA-256 and the prefix the list shows: (key, key_hash, key_prefix)."""
        key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
        # First 12 chars identify a key in the UI (e.g. 'ucm_ak_AbC1') without revealing it
        return key, hashlib.sha256(key.encode()).hexdigest(), key[:12]

    def create_api_key(self, user_id, name, permissions, expires_days=365, not_after=None,
                       allowed_networks=None, parent_key_hash=None, beside=None):
        """
        Create new API key

        Args:
            user_id: User ID
            name: Friendly name for the key
            permissions: List of permissions (e.g., ['read:cas', 'write:certificates'])
            expires_days: Days until expiration. Pass ``None`` or ``0`` for a
                key that never expires.
            not_after: Latest expiry allowed, e.g. that of the key asking.
            allowed_networks: Canonical source networks, None or empty for any address.
            parent_key_hash: Hash of the API key asking, which the new key stops working with.
            beside: ``beside(key_hash)`` gives a row written in the same transaction as the key.

        Returns:
            dict: API key info (key is shown ONLY ONCE!)
        """
        if not APIKey:
            raise Exception("APIKey model not available")

        key, key_hash, key_prefix = self.new_api_key_secret()

        # ``None`` or ``0`` => no expiration
        if expires_days in (None, 0):
            expires_at = None
        else:
            expires_at = utc_now() + timedelta(days=int(expires_days))
        if not_after is not None and (expires_at is None or expires_at > not_after):
            expires_at = not_after

        # Create API key record
        api_key = APIKey(
            user_id=user_id,
            key_hash=key_hash,
            key_prefix=key_prefix,
            name=name,
            permissions=json.dumps(permissions),
            expires_at=expires_at,
            allowed_networks=json.dumps(allowed_networks) if allowed_networks else None,
            parent_key_hash=parent_key_hash,
        )

        db.session.add(api_key)
        if beside is not None:
            db.session.add(beside(key_hash))
        if not commit_or_rollback(logger, "Failed to create api_key"):
            raise RuntimeError("Failed to persist API key, see logs")

        # Return key - ONLY TIME WE SHOW IT!
        return {
            'allowed_networks': api_key.networks,
            'key': key,  # ⚠️ Store this! We won't show it again
            'id': api_key.id,
            'name': name,
            'key_prefix': key_prefix,
            'permissions': permissions,
            'created_at': utc_isoformat(api_key.created_at),
            'expires_at': utc_isoformat(api_key.expires_at)
        }
    


def key_ca_scope(key_permissions, owner_scoped) -> dict:
    """The owner's limited permissions a key holds, on the owner's CAs of the moment: ``*``
    and ``read:*`` stand for every one of them, or of that action."""
    held = {}
    for perm in key_permissions or []:
        if not isinstance(perm, str):
            continue
        for owned, ca_ids in owner_scoped.items():
            if perm in ('*', owned) or (perm.endswith(':*') and owned.split(':', 1)[0] == perm[:-2]):
                held[owned] = ca_ids
    return held


def refuse_api_key_on_own_account(user_id):
    """403 when an API key reaches its owner's own account through an admin
    route, which would undo ``session_only`` on the account routes; else None."""
    if getattr(g, 'auth_method', None) == 'api_key' and g.current_user.id == user_id:
        return jsonify({
            'error': 'Forbidden',
            'message': 'This operation requires an interactive session'
        }), 403
    return None


def require_auth(permissions=None, session_only=False, any_of=False, ca_scoped=False, key_scopes=None):
    """
    Decorator to protect routes with authentication
    Supports: Session, JWT, API Key (auto-detected)
    
    Args:
        permissions: Optional list of required permissions
                    Examples: ['read:cas'], ['write:certificates', 'read:cas']
        session_only: refuse API keys; for routes that change how the
                    account signs in, whatever scopes the key holds
        any_of: one of the permissions suffices instead of all of them
        ca_scoped: a permission held on some CAs only passes too; the route filters by
                    ``g.ca_scope`` (auth/ca_scope.py). Without it such a holder gets 403.
        key_scopes: sessions pass unchanged, an API key must hold one of these scopes, on
                    every CA or on some CAs only (auth/key_scopes.py)
    
    Usage:
        @require_auth()  # Any authenticated user
        @require_auth(['read:cas'])  # Need specific permission
        @require_auth(['write:certificates'])  # Need write access
    """
    def decorator(f):
        # Recorded so custom role validation knows every scope a route checks
        from auth.permissions import ENFORCED_PERMISSIONS
        ENFORCED_PERMISSIONS.update(permissions or [])
        ENFORCED_PERMISSIONS.update(key_scopes or [])

        @wraps(f)
        def wrapper(*args, **kwargs):
            # Initialize auth manager
            auth_manager = AuthManager()
            
            # Authenticate request
            auth_result = auth_manager.authenticate_request(request)
            
            if not auth_result:
                from auth import restore_hold
                restore_hold.forget()
                if getattr(g, 'api_key_refused_address', False):
                    from auth.api_key_networks import REFUSAL_MESSAGE
                    from utils.response import error_response
                    return error_response(REFUSAL_MESSAGE, 403)
                from auth.session_lock import locked_refusal, locks_this_request
                if locks_this_request():
                    return locked_refusal()
                from utils.response import error_response, AUTHENTICATION_REQUIRED_PROBLEM
                return error_response('Authentication required', 401,
                                      problem_type=AUTHENTICATION_REQUIRED_PROBLEM)
            if session_only and auth_result['auth_method'] != 'session':
                return jsonify({
                    'error': 'Forbidden',
                    'message': 'This operation requires an interactive session'
                }), 403

            # Forced-2FA-enrolment gate (#141): a session flagged for mandatory
            # enrolment may only reach the enrolment endpoints (and logout) until
            # TOTP is confirmed. Checked before permissions so an un-enrolled
            # session is uniformly blocked regardless of its permissions.
            from auth.twofa_enforcement import ENROLL_SESSION_KEY, ENROLL_ALLOWED_PATHS, PROMPT_READABLE_PATHS
            if session.get(ENROLL_SESSION_KEY) and request.path not in ENROLL_ALLOWED_PATHS \
                    and not (request.method == 'GET' and request.path in PROMPT_READABLE_PATHS):
                return jsonify({
                    'error': 'Forbidden',
                    'message': '2FA enrollment required',
                    'must_enroll_2fa': True
                }), 403

            from auth.password_change_gate import password_change_allows, password_change_pending
            if password_change_pending(auth_result) and not password_change_allows(request.path, request.method):
                return jsonify({
                    'error': 'Forbidden',
                    'message': 'Password change required',
                    'must_change_password': True
                }), 403

            # A limited permission is never in g.permissions: it counts only where declared
            ca_scope = dict(auth_result.get('ca_scope') or {}) if ca_scoped else {}

            # Check permissions if specified
            if permissions:
                user_perms = auth_result['permissions']
                
                # Wildcard check - '*' means all permissions
                held = [has_permission(perm, user_perms) or bool(ca_scope.get(perm))
                        for perm in permissions]
                if '*' not in user_perms and not (any(held) if any_of else all(held)):
                    return jsonify({
                        'error': 'Forbidden',
                        'message': 'Insufficient permissions'
                    }), 403

            # Read on the key's whole CA scope, whether or not the route filters by it (#464)
            from auth.key_scopes import key_scope_refusal
            refusal = key_scope_refusal(key_scopes, auth_result)
            if refusal is not None:
                return refusal

            # Inject auth info into Flask's g object
            g.current_user = auth_result['user']
            g.auth_method = auth_result['auth_method']
            g.permissions = auth_result['permissions']
            g.ca_scope = ca_scope
            # Every limited permission, read only to narrow what an answer names (ca_scope.read_scope_of)
            g.ca_scope_held = dict(auth_result.get('ca_scope') or {})
            g.user_id = auth_result['user_id']
            g.api_key_id = auth_result.get('api_key_id')
            # Checked against the database during a restore's gate: kept for its held window
            from auth import restore_hold
            restore_hold.remember(auth_result)

            # Call the actual route function
            return f(*args, **kwargs)

        # What the route asks, read by the route guard (tests/test_api_key_route_scopes.py)
        wrapper.permissions = tuple(permissions or ())
        wrapper.any_of = bool(any_of)
        wrapper.session_only = bool(session_only)
        wrapper.key_scopes = tuple(key_scopes or ())
        wrapper.ca_scoped = bool(ca_scoped)
        return wrapper
    return decorator


def has_permission(required, user_permissions):
    """
    Check if user has required permission
    Supports wildcards: 'write:*' matches 'write:cas'
    
    Args:
        required: Required permission (e.g., 'read:cas')
        user_permissions: List of user's permissions
    
    Returns:
        bool: True if user has permission
    """
    # Admin wildcard - '*' grants everything
    if '*' in user_permissions:
        return True
    
    # Exact match
    if required in user_permissions:
        return True
    
    # Wildcard match: 'write:*' matches 'write:cas'
    if ':' in required:
        category = required.split(':')[0]
        if f"{category}:*" in user_permissions:
            return True

    # write:cas is held on every CA, so it reads every CA too (#504)
    implied_by = IMPLIED_BY.get(required)
    return implied_by is not None and has_permission(implied_by, user_permissions)


# A permission held whenever the other one is: only write:cas -> read:cas (#504)
IMPLIED_BY = {'read:cas': 'write:cas'}


def with_implied(permissions) -> list:
    """``permissions`` with every permission they imply added, so lists announce what is held."""
    held = list(permissions)
    for implied in IMPLIED_BY:
        if implied not in held and '*' not in held and has_permission(implied, held):
            held.append(implied)
    return held


def hsm_binding_refusal(authority):
    """403 naming read:hsm when the caller may not put *authority* ('an SSH CA', 'an X.509 CA')
    on an HSM key: binding a key takes the right to see the HSM inventory too. None otherwise."""
    if has_permission('read:hsm', getattr(g, 'permissions', None) or []):
        return None
    from utils.response import error_response
    return error_response(f'Creating {authority} on an HSM key requires the read:hsm permission', 403)


def verify_request_auth(request_obj=None):
    """
    Manually verify authentication without aborting with 401.
    Useful for 'check auth' endpoints that should return {authenticated: false} instead of error.
    
    Returns:
        dict: User info or None if not authenticated
    """
    if request_obj is None:
        request_obj = request
        
    auth_manager = AuthManager()
    result = auth_manager.authenticate_request(request_obj)
    
    if result:
        # Inject into g context if successful, just like require_auth
        g.current_user = result['user']
        g.auth_method = result['auth_method']
        g.permissions = result['permissions']
        g.ca_scope = {}
        g.user_id = result['user_id']
        return result
        
    return None


# Convenience function for testing
def mock_auth(user_id=1, permissions=None):
    """
    Mock authentication for testing
    Bypasses actual auth and sets g.current_user
    
    Usage:
        with app.test_request_context():
            mock_auth(user_id=1, permissions=['read:cas'])
            # Now g.current_user is set
    """
    class MockUser:
        def __init__(self, user_id):
            self.id = user_id
            self.is_active = True
    
    g.current_user = MockUser(user_id)
    g.auth_method = 'mock'
    g.permissions = permissions or ['*']
    g.ca_scope = {}
    g.user_id = user_id


def require_permission(permission):
    """
    Decorator to require a specific permission.
    Shorthand for @require_auth([permission])
    
    Usage:
        @require_permission('admin:groups')
        def create_group():
            ...
    """
    return require_auth([permission])

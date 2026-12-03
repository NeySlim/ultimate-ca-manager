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
from flask import request, jsonify, g, session, current_app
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


class AuthManager:
    """
    Unified Authentication Manager
    Handles: Sessions, API Keys
    """
    
    def __init__(self):
        """Initialize auth manager"""
        pass
    
    def authenticate_request(self, request_obj):
        """
        Auto-detect and authenticate request
        Priority: API Key (X-API-Key or Bearer) → Session Cookie
        
        Returns:
            dict: User info with permissions, or None if not authenticated
        """
        # 1. API key (highest priority). A key that fails is refused outright:
        # its header skipped CSRF, so it must not fall back to the session.
        api_key = presented_api_key(request_obj)
        if api_key:
            return self.verify_api_key(api_key)
        
        # 2. Check Session Cookie (Flask session)
        if 'user_id' in session:
            result = self.verify_session()
            if result:
                return result
        
        return None
    
    def verify_api_key(self, key):
        """
        Verify API key and return user info
        
        Args:
            key: API key string (ucm_ak_...)
        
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
        
        # Reject if the linked user is missing or deactivated. Without this,
        # API keys belonging to a disabled user remain valid until the key
        # itself is revoked.
        linked_user = api_key.user
        if not linked_user or not getattr(linked_user, 'active', False):
            return None
        
        # Update last_used timestamp
        api_key.last_used_at = utc_now()
        if not commit_or_rollback(logger, "Failed to update api_key.last_used_at"):
            # Don't fail the auth — last_used is non-critical telemetry
            pass
        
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
        from auth.permissions import get_effective_permissions
        owner_permissions = get_effective_permissions(linked_user)
        if '*' not in owner_permissions:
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

        return {
            'user_id': api_key.user_id,
            'user': api_key.user,
            'auth_method': 'api_key',
            'permissions': permissions,
            'api_key_id': api_key.id,
            'api_key_name': api_key.name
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
        
        user = db.session.get(User, user_id)
        if not user or not user.active:
            return None

        from auth.session_start import session_is_current
        if not session_is_current(user):
            logger.info(f"Session closed by a credential change: user={user.username}")
            session.clear()
            return None

        now = utc_now()
        
        # Check absolute session lifetime (default 24h)
        login_time_str = session.get('login_time')
        if login_time_str:
            try:
                login_time = datetime.fromisoformat(login_time_str)
                max_lifetime = self._get_session_max_lifetime()
                if (now - login_time).total_seconds() > max_lifetime:
                    logger.info(
                        f"Session expired (max lifetime): user={user.username}, "
                        f"login_time={login_time_str}, max={max_lifetime}s"
                    )
                    session.clear()
                    return None
            except (ValueError, TypeError) as e:
                logger.warning(
                    f"Malformed session login_time={login_time_str!r} for user={user.username}: {e}"
                )
        
        # Check inactivity timeout (default 8h)
        last_activity_str = session.get('last_activity')
        if last_activity_str:
            try:
                last_activity = datetime.fromisoformat(last_activity_str)
                inactivity_timeout = self._get_session_timeout()
                if (now - last_activity).total_seconds() > inactivity_timeout:
                    logger.info(
                        f"Session expired (inactivity): user={user.username}, "
                        f"last_activity={last_activity_str}, timeout={inactivity_timeout}s"
                    )
                    session.clear()
                    return None
            except (ValueError, TypeError) as e:
                logger.warning(
                    f"Malformed session last_activity={last_activity_str!r} for user={user.username}: {e}"
                )
        
        # Update last activity timestamp
        session['last_activity'] = now.isoformat()
        
        from auth.permissions import get_effective_permissions
        permissions = get_effective_permissions(user)
        
        return {
            'user_id': user.id,
            'user': user,
            'auth_method': 'session',
            'permissions': permissions,
            'session_expires': session.get('expires_at')
        }
    
    @staticmethod
    def _get_session_timeout():
        """Get inactivity timeout in seconds from DB config (default 8h = 28800s)"""
        try:
            from models import SystemConfig
            config = SystemConfig.query.filter_by(key='session_timeout').first()
            if config and config.value:
                return int(config.value)
        except Exception as e:
            logger.warning(f"Failed to read session_timeout from SystemConfig, using 8h default: {e}")
        return 28800  # 8 hours default
    
    @staticmethod
    def _get_session_max_lifetime():
        """Get absolute max session lifetime in seconds from DB config (default 24h = 86400s)"""
        try:
            from models import SystemConfig
            config = SystemConfig.query.filter_by(key='session_max_lifetime').first()
            if config and config.value:
                return int(config.value)
        except Exception as e:
            logger.warning(f"Failed to read session_max_lifetime from SystemConfig, using 24h default: {e}")
        return 86400  # 24 hours default
    
    def create_api_key(self, user_id, name, permissions, expires_days=365, not_after=None):
        """
        Create new API key

        Args:
            user_id: User ID
            name: Friendly name for the key
            permissions: List of permissions (e.g., ['read:cas', 'write:certificates'])
            expires_days: Days until expiration. Pass ``None`` or ``0`` for a
                key that never expires.
            not_after: Latest expiry allowed, e.g. that of the key asking.

        Returns:
            dict: API key info (key is shown ONLY ONCE!)
        """
        if not APIKey:
            raise Exception("APIKey model not available")

        # Generate secure random key
        key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
        key_hash = hashlib.sha256(key.encode()).hexdigest()
        # First 12 chars are enough to identify a key in the UI
        # (e.g. 'ucm_ak_AbC1') without revealing it.
        key_prefix = key[:12]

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
            expires_at=expires_at
        )

        db.session.add(api_key)
        if not commit_or_rollback(logger, "Failed to create api_key"):
            raise RuntimeError("Failed to persist API key, see logs")

        # Return key - ONLY TIME WE SHOW IT!
        return {
            'key': key,  # ⚠️ Store this! We won't show it again
            'id': api_key.id,
            'name': name,
            'key_prefix': key_prefix,
            'permissions': permissions,
            'created_at': utc_isoformat(api_key.created_at),
            'expires_at': utc_isoformat(api_key.expires_at)
        }
    


def refuse_api_key_on_own_account(user_id):
    """403 when an API key reaches its owner's own account through an admin
    route, which would undo ``session_only`` on the account routes; else None."""
    if getattr(g, 'auth_method', None) == 'api_key' and g.current_user.id == user_id:
        return jsonify({
            'error': 'Forbidden',
            'message': 'This operation requires an interactive session'
        }), 403
    return None


def require_auth(permissions=None, session_only=False, key_scopes=None):
    """
    Decorator to protect routes with authentication
    Supports: Session, JWT, API Key (auto-detected)
    
    Args:
        permissions: Optional list of required permissions
                    Examples: ['read:cas'], ['write:certificates', 'read:cas']
        session_only: refuse API keys; for routes that change how the
                    account signs in, whatever scopes the key holds
        key_scopes: sessions pass unchanged, an API key must hold one of these scopes
    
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
                from utils.response import error_response
                return error_response('Authentication required', 401)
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
                    'message': '2FA enrolment required',
                    'must_enroll_2fa': True
                }), 403

            from auth.password_change_gate import password_change_allows, password_change_pending
            if password_change_pending(auth_result) and not password_change_allows(request.path, request.method):
                return jsonify({
                    'error': 'Forbidden',
                    'message': 'Password change required',
                    'must_change_password': True
                }), 403

            # Check permissions if specified
            if permissions:
                user_perms = auth_result['permissions']
                
                # Wildcard check - '*' means all permissions
                if '*' not in user_perms:
                    # Check each required permission
                    for perm in permissions:
                        if not has_permission(perm, user_perms):
                            return jsonify({
                                'error': 'Forbidden',
                                'message': 'Insufficient permissions'
                            }), 403

            if key_scopes and auth_result['auth_method'] == 'api_key' and not any(
                    has_permission(scope, auth_result['permissions'] or []) for scope in key_scopes):
                named = key_scopes[0] if len(key_scopes) == 1 else 'one of ' + ', '.join(key_scopes)
                return jsonify({
                    'error': 'Forbidden',
                    'message': f'This API key needs the scope {named}'
                }), 403

            # Inject auth info into Flask's g object
            g.current_user = auth_result['user']
            g.auth_method = auth_result['auth_method']
            g.permissions = auth_result['permissions']
            g.user_id = auth_result['user_id']
            g.api_key_id = auth_result.get('api_key_id')

            # Call the actual route function
            return f(*args, **kwargs)

        # What the route asks, read by the route guard (tests/test_api_key_route_scopes.py)
        wrapper.permissions = tuple(permissions or ())
        wrapper.session_only = bool(session_only)
        wrapper.key_scopes = tuple(key_scopes or ())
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
    
    return False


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

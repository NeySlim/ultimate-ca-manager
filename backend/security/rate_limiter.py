"""
Rate Limiting Module
Per-endpoint rate limiting with configurable limits
Configurable via environment variables in /etc/ucm/ucm.env
"""
import ipaddress

from utils.public_endpoints import PROTOCOL_EXACT_PATHS
import os
import time
import logging
from collections import defaultdict
from threading import Lock
from typing import Dict, Any, Optional, Tuple
from functools import wraps
from flask import request, jsonify, g

logger = logging.getLogger(__name__)


def _get_env_int(key: str, default: int) -> int:
    """Get integer from environment variable"""
    try:
        return int(os.environ.get(key, default))
    except (ValueError, TypeError):
        return default


def _get_env_bool(key: str, default: bool) -> bool:
    """Get boolean from environment variable"""
    val = os.environ.get(key, str(default)).lower()
    return val in ('true', '1', 'yes', 'on')


def _is_lan_ip(ip: str) -> bool:
    """Return True if ``ip`` is RFC1918, loopback, or link-local.

    UCM is a LAN-deployed PKI — clients hammering issuance from a private
    subnet are the primary use case, not an attack vector. We auto-bypass
    the rate limiter for these (gated by RATE_LIMIT_TRUST_LAN).
    """
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback or addr.is_link_local


# HA: the rate limit settings changed through the API, stored for every node
STORED_KEY = 'rate_limit_overrides'


class RateLimitConfig:
    """Rate limit configuration per endpoint pattern
    
    Environment variables (set in /etc/ucm/ucm.env):
    
    RATE_LIMIT_ENABLED=true           # Enable/disable rate limiting globally
    RATE_LIMIT_AUTH_RPM=30            # Auth endpoints: requests per minute
    RATE_LIMIT_AUTH_BURST=10          # Auth endpoints: burst allowance
    RATE_LIMIT_HEAVY_RPM=60           # Heavy ops (issue cert, create CA): rpm
    RATE_LIMIT_HEAVY_BURST=15         # Heavy ops: burst
    RATE_LIMIT_STANDARD_RPM=600       # Standard API endpoints: rpm
    RATE_LIMIT_STANDARD_BURST=100     # Standard API: burst
    RATE_LIMIT_PROTOCOL_RPM=500       # Protocol (ACME/SCEP/OCSP): rpm
    RATE_LIMIT_PROTOCOL_BURST=100     # Protocol: burst
    RATE_LIMIT_WHITELIST=127.0.0.1,::1  # Comma-separated IPs to whitelist
    """
    
    # Limits loaded from environment or defaults
    _limits_loaded = False
    _default_limits: Dict[str, Dict] = {}
    
    @classmethod
    def _load_limits(cls):
        """Load limits from environment variables"""
        if cls._limits_loaded:
            return
        
        # Auth limits - more permissive defaults
        auth_rpm = _get_env_int('RATE_LIMIT_AUTH_RPM', 30)
        auth_burst = _get_env_int('RATE_LIMIT_AUTH_BURST', 10)
        
        # Heavy operation limits
        heavy_rpm = _get_env_int('RATE_LIMIT_HEAVY_RPM', 60)
        heavy_burst = _get_env_int('RATE_LIMIT_HEAVY_BURST', 15)
        
        # Standard API limits - higher for normal browsing
        # v2.155: bumped (300→600 rpm, 50→100 burst) — LAN deployments
        # routinely fan out parallel requests from the UI.
        standard_rpm = _get_env_int('RATE_LIMIT_STANDARD_RPM', 600)
        standard_burst = _get_env_int('RATE_LIMIT_STANDARD_BURST', 100)
        
        # Protocol limits (ACME, SCEP, OCSP, CDP)
        protocol_rpm = _get_env_int('RATE_LIMIT_PROTOCOL_RPM', 500)
        protocol_burst = _get_env_int('RATE_LIMIT_PROTOCOL_BURST', 100)
        
        cls._default_limits = {
            # Authentication - strict limits
            '/api/v2/auth/login': {'rpm': auth_rpm, 'burst': auth_burst},
            '/api/v2/auth/register': {'rpm': auth_rpm // 2, 'burst': auth_burst - 1},
            '/api/v2/auth/reset-password': {'rpm': auth_rpm // 2, 'burst': auth_burst - 1},
            '/api/v2/auth/forgot-password': {'rpm': auth_rpm // 2, 'burst': auth_burst - 1},
            # SSO endpoints - auth-level limits
            '/api/v2/sso/callback': {'rpm': auth_rpm, 'burst': auth_burst},
            '/api/v2/sso/ldap/login': {'rpm': auth_rpm, 'burst': auth_burst},
            # Public auth endpoints - no rate limit (read-only checks)
            '/api/v2/auth/email-configured': {'rpm': 1000, 'burst': 100},
            '/api/v2/sso/available': {'rpm': 1000, 'burst': 100},
            
            # Heavy operations - moderate limits
            '/api/v2/certificates/issue': {'rpm': heavy_rpm, 'burst': heavy_burst},
            '/api/v2/cas': {'rpm': heavy_rpm, 'burst': heavy_burst},
            '/api/v2/csrs/sign': {'rpm': heavy_rpm // 2, 'burst': heavy_burst},
            '/api/v2/import': {'rpm': heavy_rpm // 3, 'burst': 2},
            '/api/v2/export': {'rpm': heavy_rpm // 3, 'burst': 2},
            '/api/v2/backup': {'rpm': heavy_rpm // 6, 'burst': 2},
            '/api/v2/ssh/cas/import': {'rpm': 10, 'burst': 3},
            '/api/v2/ssh/certificates/import': {'rpm': 30, 'burst': 5},
            
            # Standard endpoints - reasonable limits
            '/api/v2/users': {'rpm': standard_rpm // 2, 'burst': standard_burst // 2},
            '/api/v2/certificates': {'rpm': standard_rpm, 'burst': standard_burst},
            '/api/v2/audit': {'rpm': standard_rpm // 2, 'burst': standard_burst // 2},
            
            # Protocol endpoints - higher limits
            '/acme/': {'rpm': protocol_rpm // 2, 'burst': protocol_burst // 2},
            '/scep/': {'rpm': protocol_rpm // 2, 'burst': protocol_burst // 2},
            '/.well-known/est/': {'rpm': protocol_rpm // 2, 'burst': protocol_burst // 2},
            '/ocsp/': {'rpm': protocol_rpm, 'burst': protocol_burst},
            '/ocsp': {'rpm': protocol_rpm, 'burst': protocol_burst},
            '/cdp/': {'rpm': protocol_rpm, 'burst': protocol_burst},

            # The rest of utils/public_endpoints.PROTOCOL_PREFIXES. Missing
            # here, they shared the `_default` bucket with the admin API: a
            # timestamping client and the interface spent the same quota.
            # They keep the standard rate: giving them a bucket of their own
            # must not take throughput away from a machine client, and
            # `protocol_rpm` is *lower* than `standard_rpm` by default.
            '/ca/': {'rpm': standard_rpm, 'burst': standard_burst},
            '/tsa/': {'rpm': standard_rpm, 'burst': standard_burst},
            '/tsa': {'rpm': standard_rpm, 'burst': standard_burst},
            '/ssh/setup/': {'rpm': standard_rpm, 'burst': standard_burst},
            '/ssh/krl/': {'rpm': standard_rpm, 'burst': standard_burst},
            # A token guess costs an enrollment request; a renewal needs the host key, and every
            # agent of a fleet behind one address asks at each sync: the standard rate
            '/ssh/enroll/': {'rpm': 10, 'burst': 5},
            '/ssh/renew/': {'rpm': standard_rpm, 'burst': standard_burst},
            '/.well-known/acme-challenge/': {'rpm': standard_rpm, 'burst': standard_burst},
            # Windows enrolment: a GPO refresh fans a fleet out at once, and
            # these had `_default` before. Separate bucket, same rate.
            '/ADPolicyProvider_CEP_': {'rpm': standard_rpm, 'burst': standard_burst},
            '/ADCertificateService_CES_': {'rpm': standard_rpm, 'burst': standard_burst},

            # Default for unspecified endpoints
            '_default': {'rpm': standard_rpm, 'burst': standard_burst}
        }
        
        # Load whitelist from env
        whitelist_str = os.environ.get('RATE_LIMIT_WHITELIST', '127.0.0.1,::1')
        if whitelist_str:
            for ip in whitelist_str.split(','):
                ip = ip.strip()
                if ip:
                    cls._whitelist.add(ip)
        
        cls._limits_loaded = True
        logger.info(f"Rate limits loaded: auth={auth_rpm}rpm, heavy={heavy_rpm}rpm, "
                   f"standard={standard_rpm}rpm, protocol={protocol_rpm}rpm")
    
    @classmethod
    def get_default_limits(cls) -> Dict[str, Dict]:
        """Get default limits (loads from env if not loaded)"""
        cls._load_limits()
        return cls._default_limits
    
    # Global settings
    _enabled: bool = None  # Will be loaded from env
    _custom_limits: Dict[str, Dict] = {}
    _whitelist: set = set()  # IPs that bypass rate limiting
    
    @classmethod
    def is_enabled(cls) -> bool:
        if cls._enabled is None:
            from config.settings import rate_limit_enabled
            cls._enabled = rate_limit_enabled()
        return cls._enabled
    
    @classmethod
    def set_enabled(cls, enabled: bool):
        cls._enabled = enabled
        logger.info(f"Rate limiting {'enabled' if enabled else 'disabled'}")
    
    @classmethod
    def get_limit(cls, path: str) -> Dict[str, int]:
        """Get rate limit for a path"""
        cls._load_limits()
        
        pattern = cls.pattern_for(path)
        if pattern in cls._custom_limits:
            return cls._custom_limits[pattern]
        return cls._default_limits.get(pattern, cls._default_limits['_default'])

    @classmethod
    def pattern_for(cls, path: str) -> str:
        """The one pattern a path answers to, for its limit and its bucket.

        Both used to resolve the path on their own and could disagree, so a
        request could be measured against one limit and counted in another.
        """
        cls._load_limits()
        # A bare protocol path is matched exactly: `/tsa` is the protocol,
        # `/tsa-config` the admin page that configures it.
        for pattern in PROTOCOL_EXACT_PATHS:
            if path == pattern and (pattern in cls._default_limits
                                    or pattern in cls._custom_limits):
                return pattern
        for source in (cls._custom_limits, cls._default_limits):
            for pattern in source:
                if pattern in PROTOCOL_EXACT_PATHS or pattern == '_default':
                    continue
                if path.startswith(pattern):
                    return pattern
        return '_default'
    
    @classmethod
    def set_custom_limit(cls, path: str, rpm: int, burst: int):
        """Set custom rate limit for a path pattern"""
        cls._custom_limits[path] = {'rpm': rpm, 'burst': burst}
        logger.info(f"Custom rate limit set: {path} -> {rpm} rpm, {burst} burst")
    
    @classmethod
    def remove_custom_limit(cls, path: str):
        """Remove custom rate limit"""
        if path in cls._custom_limits:
            del cls._custom_limits[path]
    
    @classmethod
    def add_whitelist(cls, ip: str):
        """Add IP to whitelist"""
        cls._whitelist.add(ip)
    
    @classmethod
    def remove_whitelist(cls, ip: str):
        """Remove IP from whitelist"""
        cls._whitelist.discard(ip)
    
    @classmethod
    def is_whitelisted(cls, ip: str) -> bool:
        """Check if IP is whitelisted.

        v2.155: when ``RATE_LIMIT_TRUST_LAN`` is true (default), all
        RFC1918 / loopback / link-local addresses bypass rate limiting.
        UCM is on-prem PKI; the LAN is the primary use case, not the
        attack surface.
        """
        cls._load_limits()  # Load whitelist from env
        if ip in cls._whitelist:
            return True
        if _get_env_bool('RATE_LIMIT_TRUST_LAN', True) and _is_lan_ip(ip):
            return True
        return False
    
    @classmethod
    def get_config(cls) -> Dict[str, Any]:
        """Get full configuration"""
        cls._load_limits()
        return {
            'enabled': cls.is_enabled(),
            'default_limits': cls._default_limits,
            'custom_limits': cls._custom_limits,
            'whitelist': list(cls._whitelist)
        }
    
    @classmethod
    def is_current(cls, config: Any) -> bool:
        """Whether *config* is ``get_config`` as read, the order of the whitelist aside."""
        def comparable(value):
            return {**value, 'whitelist': sorted(value.get('whitelist') or [], key=str)}
        return isinstance(config, dict) and isinstance(config.get('whitelist', []), list) \
            and comparable(config) == comparable(cls.get_config())

    @staticmethod
    def validate_update(data: Any) -> Optional[str]:
        """Error naming the first field of a settings request that cannot be stored, else None."""
        if not isinstance(data, dict):
            return 'request body must be an object'
        if 'enabled' in data and not isinstance(data['enabled'], bool):
            return 'enabled must be a boolean'
        limits = data.get('custom_limits')
        if limits is not None:
            if not isinstance(limits, dict):
                return 'custom_limits must be an object keyed by path'
            for path, limit in limits.items():
                if not isinstance(limit, dict):
                    return f'custom_limits[{path}] must be an object with rpm and burst'
                unknown = [name for name in limit if name not in ('rpm', 'burst')]
                if unknown:
                    return f'Unknown field: custom_limits[{path}].{str(unknown[0])[:40]} (one of: rpm, burst)'
                for name, required in (('rpm', True), ('burst', False)):
                    value = limit.get(name)
                    if value is None and not required:
                        continue
                    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                        return f'custom_limits[{path}].{name} must be an integer of at least 1'
        for name in ('whitelist_add', 'whitelist_remove'):
            values = data.get(name)
            if values is None:
                continue
            if not isinstance(values, list):
                return f'{name} must be a list of IP addresses'
            for value in values:
                try:
                    if not isinstance(value, str):
                        raise ValueError(value)  # ip_address() would read an int as an address
                    ipaddress.ip_address(value)
                except ValueError:
                    return f'{name} holds an invalid IP address: {str(value)[:64]}'
        return None

    @staticmethod
    def merge_stored(stored: Optional[Dict[str, Any]], data: Dict[str, Any]) -> Dict[str, Any]:
        """The settings stored in the database (HA) after a settings API request ``data``.

        Only what the API changed is kept: each node adds it to its own environment.
        """
        out = {'custom_limits': dict((stored or {}).get('custom_limits') or {}),
               'whitelist_add': set((stored or {}).get('whitelist_add') or []),
               'whitelist_remove': set((stored or {}).get('whitelist_remove') or [])}
        if 'enabled' in (stored or {}):
            out['enabled'] = bool(stored['enabled'])
        if 'enabled' in data:
            out['enabled'] = bool(data['enabled'])
        for path, limit in (data.get('custom_limits') or {}).items():
            rpm = int(limit['rpm'])
            out['custom_limits'][path] = {'rpm': rpm, 'burst': int(limit.get('burst', max(1, rpm // 3)))}
        for ip in data.get('whitelist_add') or []:
            ip = str(ipaddress.ip_address(ip))
            out['whitelist_add'].add(ip)
            out['whitelist_remove'].discard(ip)
        for ip in data.get('whitelist_remove') or []:
            ip = str(ipaddress.ip_address(ip))
            out['whitelist_remove'].add(ip)
            out['whitelist_add'].discard(ip)
        out['whitelist_add'] = sorted(out['whitelist_add'])
        out['whitelist_remove'] = sorted(out['whitelist_remove'])
        return out

    @classmethod
    def compose(cls, stored: Optional[Dict[str, Any]]):
        """This node's environment, then the settings stored in the database (HA)."""
        stored = stored or {}
        cls._limits_loaded, cls._enabled, cls._whitelist = False, None, set()
        cls._load_limits()
        if 'enabled' in stored:
            cls._enabled = bool(stored['enabled'])
        cls._custom_limits = {k: {'rpm': int(v['rpm']), 'burst': int(v['burst'])}
                              for k, v in (stored.get('custom_limits') or {}).items()}
        cls._whitelist |= set(stored.get('whitelist_add') or [])
        cls._whitelist -= set(stored.get('whitelist_remove') or [])

    @staticmethod
    def read_stored() -> Optional[Dict[str, Any]]:
        import json
        from models import SystemConfig
        row = SystemConfig.query.filter_by(key=STORED_KEY).first()
        return json.loads(row.value) if row and row.value else None

    @classmethod
    def reload(cls):
        """Reload configuration from environment"""
        cls._limits_loaded = False
        cls._enabled = None
        cls._whitelist = set()
        cls._load_limits()
        logger.info("Rate limit configuration reloaded")


class RateLimiter:
    """
    Token bucket rate limiter with sliding window
    Thread-safe implementation
    """
    
    def __init__(self):
        self._buckets: Dict[str, Dict[str, Any]] = defaultdict(dict)
        self._lock = Lock()
        self._stats = {
            'total_requests': 0,
            'rate_limited': 0,
            'by_endpoint': defaultdict(lambda: {'allowed': 0, 'blocked': 0})
        }
    
    def _get_key(self, ip: str, path: str) -> str:
        """Generate bucket key from IP and path pattern"""
        # Normalize path to pattern
        pattern = RateLimitConfig.pattern_for(path)
        return f"{ip}:{pattern}"
    
    def check_rate_limit(self, ip: str, path: str) -> Tuple[bool, Dict[str, Any]]:
        """
        Check if request should be rate limited
        
        Args:
            ip: Client IP address
            path: Request path
            
        Returns:
            (allowed: bool, info: dict with remaining, reset_time, etc.)
        """
        if not RateLimitConfig.is_enabled():
            return True, {'enabled': False}
        
        if RateLimitConfig.is_whitelisted(ip):
            return True, {'whitelisted': True}
        
        limit = RateLimitConfig.get_limit(path)
        rpm = limit['rpm']
        burst = limit['burst']
        
        key = self._get_key(ip, path)
        now = time.time()
        window = 60.0  # 1 minute window
        
        with self._lock:
            self._stats['total_requests'] += 1
            
            if key not in self._buckets:
                self._buckets[key] = {
                    'tokens': burst,
                    'last_update': now,
                    'requests': []
                }
            
            bucket = self._buckets[key]
            
            # Clean old requests outside window
            bucket['requests'] = [t for t in bucket['requests'] if now - t < window]
            
            # Replenish tokens based on time elapsed
            elapsed = now - bucket['last_update']
            tokens_to_add = (elapsed / window) * rpm
            bucket['tokens'] = min(burst, bucket['tokens'] + tokens_to_add)
            bucket['last_update'] = now
            
            # Check if we have tokens
            requests_in_window = len(bucket['requests'])
            
            if bucket['tokens'] >= 1 and requests_in_window < rpm:
                bucket['tokens'] -= 1
                bucket['requests'].append(now)
                self._stats['by_endpoint'][path]['allowed'] += 1
                
                return True, {
                    'allowed': True,
                    'remaining': int(bucket['tokens']),
                    'limit': rpm,
                    'reset': int(now + window - (bucket['requests'][0] if bucket['requests'] else now))
                }
            else:
                self._stats['rate_limited'] += 1
                self._stats['by_endpoint'][path]['blocked'] += 1
                
                # Calculate retry-after
                if bucket['requests']:
                    oldest = bucket['requests'][0]
                    retry_after = int(window - (now - oldest)) + 1
                else:
                    retry_after = int(window)
                
                return False, {
                    'allowed': False,
                    'remaining': 0,
                    'limit': rpm,
                    'retry_after': retry_after,
                    'message': f'Rate limit exceeded. Try again in {retry_after}s'
                }
    
    def get_stats(self) -> Dict[str, Any]:
        """Get rate limiting statistics"""
        with self._lock:
            return {
                'total_requests': self._stats['total_requests'],
                'rate_limited': self._stats['rate_limited'],
                'rate_limited_percent': round(
                    (self._stats['rate_limited'] / self._stats['total_requests'] * 100)
                    if self._stats['total_requests'] > 0 else 0, 2
                ),
                'by_endpoint': dict(self._stats['by_endpoint'])
            }
    
    def reset_stats(self):
        """Reset statistics"""
        with self._lock:
            self._stats = {
                'total_requests': 0,
                'rate_limited': 0,
                'by_endpoint': defaultdict(lambda: {'allowed': 0, 'blocked': 0})
            }
    
    def clear_bucket(self, ip: str = None):
        """Clear rate limit buckets"""
        with self._lock:
            if ip:
                keys_to_remove = [k for k in self._buckets.keys() if k.startswith(f"{ip}:")]
                for key in keys_to_remove:
                    del self._buckets[key]
            else:
                self._buckets.clear()


# Global rate limiter instance — preserved across importlib.reload() so tests
# that reload this module don't wipe out the instance held by middleware closures.
_rate_limiter: Optional[RateLimiter] = globals().get('_rate_limiter')


def get_rate_limiter() -> RateLimiter:
    """Get or create global rate limiter"""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter


def _describe_route_limit(response):
    try:
        from app import limiter
        current = limiter.current_limit
        if current is None or not current.breached:
            return
        response.headers['X-RateLimit-Limit'] = str(current.limit.amount)
        response.headers['X-RateLimit-Remaining'] = '0'
        response.headers['X-RateLimit-Reset'] = str(current.reset_at)
        if 'Retry-After' not in response.headers:
            response.headers['Retry-After'] = str(max(1, current.reset_at - int(time.time())))
    except Exception:
        logger.debug("Route rate limit not described", exc_info=True)


def is_interface_file(req) -> bool:
    """A file of the build or of a blueprint, public and immutable: no limit counts it,
    else opening the interface spends the quota of the API calls it makes next."""
    from api.ui_routes import is_static_file_request
    return is_static_file_request(req)


def init_rate_limiter(app=None) -> RateLimiter:
    """Initialize rate limiter and optionally register middleware"""
    global _rate_limiter
    _rate_limiter = RateLimiter()
    
    if app:
        @app.before_request
        def rate_limit_middleware():
            # Skip for certain paths
            if request.path.startswith('/static') or request.path in ['/health', '/api/health', '/api/v2/health']:
                return None
            if is_interface_file(request):
                return None
            
            ip = request.remote_addr
            if ip and ',' in ip:
                ip = ip.split(',')[0].strip()
            
            allowed, info = get_rate_limiter().check_rate_limit(ip, request.path)
            
            if not allowed:
                from services.audit_service import AuditService
                AuditService.log_action(
                    action='rate_limited',
                    resource_type='api',
                    details=f"Rate limited: {request.path}",
                    success=False
                )
                
                if request.path.startswith('/.well-known/est/'):
                    # RFC 8951 §5: an EST error is a plain-text message
                    from flask import Response
                    response = Response('Rate limit exceeded, retry after '
                                        f"{info.get('retry_after', 60)} seconds",
                                        mimetype='text/plain')
                else:
                    response = jsonify({
                        'success': False,
                        'error': 'Rate limit exceeded',
                        'retry_after': info.get('retry_after', 60)
                    })
                response.status_code = 429
                response.headers['Retry-After'] = str(info.get('retry_after', 60))
                response.headers['X-RateLimit-Limit'] = str(info.get('limit', 0))
                response.headers['X-RateLimit-Remaining'] = '0'
                return response
            
            # Add rate limit headers to response
            g.rate_limit_info = info
        
        @app.after_request
        def add_rate_limit_headers(response):
            if response.status_code == 429:
                # Refused by the per-route Flask-Limiter layer: describe its limit, not this one's
                _describe_route_limit(response)
                return response
            if hasattr(g, 'rate_limit_info') and g.rate_limit_info.get('allowed'):
                info = g.rate_limit_info
                response.headers['X-RateLimit-Limit'] = str(info.get('limit', 0))
                response.headers['X-RateLimit-Remaining'] = str(info.get('remaining', 0))
                if 'reset' in info:
                    response.headers['X-RateLimit-Reset'] = str(info['reset'])
            return response
        
        logger.info("Rate limiter middleware registered")
    
    return _rate_limiter


def rate_limit(rpm: int = None, burst: int = None):
    """
    Decorator for custom rate limiting on specific endpoints
    
    Usage:
        @rate_limit(rpm=10, burst=3)
        def login():
            ...
    """
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            limiter = get_rate_limiter()
            
            ip = request.remote_addr
            if ip and ',' in ip:
                ip = ip.split(',')[0].strip()
            
            # Use custom or default limits
            path = request.path
            if rpm is not None:
                RateLimitConfig.set_custom_limit(path, rpm, burst or rpm // 3)
            
            allowed, info = limiter.check_rate_limit(ip, path)
            
            if not allowed:
                return jsonify({
                    'success': False,
                    'error': 'Rate limit exceeded',
                    'retry_after': info.get('retry_after', 60)
                }), 429
            
            return f(*args, **kwargs)
        return wrapper
    return decorator


def start_rate_limiting(app):
    """Start-up: register the limiter, then read again the settings the API stored."""
    from config.settings import rate_limit_enabled
    try:
        if rate_limit_enabled():
            init_rate_limiter(app)
        else:
            app.logger.info("Rate limiter disabled via RATE_LIMIT_ENABLED")
    except Exception as e:
        app.logger.warning(f"Rate limiter not loaded: {e}")
    try:  # the settings stored by the API, by this node before a restart or by another node
        with app.app_context():
            RateLimitConfig.compose(RateLimitConfig.read_stored())
    except Exception as e:
        app.logger.error(f"Stored rate limit settings not loaded: {e}")

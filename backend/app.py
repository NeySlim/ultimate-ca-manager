"""
Ultimate Certificate Manager - Main Application
Flask application with HTTPS-only enforcement
"""
import os
import time
from os import environ
import sys
from pathlib import Path
from flask import Flask, jsonify as flask_jsonify, redirect, request
from flask_migrate import Migrate
from flask_caching import Cache
from flask_session import Session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from flasgger import Swagger

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent))

from config.settings import get_config, BASE_DIR, redis_url as config_redis_url, session_store, SESSION_TABLE
from config.settings import rate_limit_enabled
from config.https_manager import HTTPSManager
from models import db, User, SystemConfig
from websocket import socketio, init_websocket
from utils.datetime_utils import utc_now
from utils.key_codec import private_key_to_pem
from utils.db_url import log_normalised_scheme

# Initialize cache globally
cache = Cache()

# Initialize rate limiter globally
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["200 per minute", "2000 per hour"],
    storage_uri="memory://"
)


@limiter.request_filter
def _rate_limit_lan_exempt():
    """Bypass flask-limiter for the interface's files, and for LAN/loopback/link-local peers.

    UCM is a LAN-deployed PKI: RFC1918, loopback and link-local clients are
    the primary use case, not an attack vector. This mirrors the LAN-trust
    bypass in security.rate_limiter (v2.155) so the per-endpoint login limits
    (`@limiter.limit(...)`) don't lock out internal clients (or CI runners on
    127.0.0.1). Gated by RATE_LIMIT_TRUST_LAN (default: true).

    What stops a spoofed X-Forwarded-For from buying the exemption is
    ForwardedHeadersGate, which strips those headers from any peer that is not
    listed in UCM_TRUSTED_PROXIES, not the choice of key function: behind a
    declared proxy, ProxyFix has already rewritten REMOTE_ADDR, so
    get_remote_address() is the client's address and the exemption is decided
    on the client, which is what it should be. Without UCM_BEHIND_PROXY the
    address is the proxy's, every client shares one bucket, and the startup
    log says so.

    Do not swap this for client_ip(): that reads the left-most value of a
    forwarded header, which a proxy relaying its client's header makes
    attacker-controlled, and the exemption would follow it.
    """
    try:
        from security.rate_limiter import _is_lan_ip, _get_env_bool, is_interface_file
        if is_interface_file(request):
            return True
        if not _get_env_bool('RATE_LIMIT_TRUST_LAN', True):
            return False
        return _is_lan_ip(get_remote_address())
    except Exception:
        return False


def run_startup_housekeeping(app, inventory=True):
    """Files reconciled with the database, a restored HTTPS pair settled, the certificates strict
    readers refuse logged (``inventory``: the scheduler process logs them off its path), ACME
    orders reset."""
    try:
        with app.app_context():
            from services.file_regen_service import reconcile_files
            stats = reconcile_files()
            app.logger.info(f"File reconciliation at start: {stats}")
    except Exception as e:
        app.logger.error(f"File reconciliation failed, retried by its task: {e}")

    try:
        with app.app_context():
            from services.https_binding import settle_restored_https
            settle_restored_https()
    except Exception as e:
        app.logger.warning(f"Restored HTTPS certificate not settled (non-fatal): {e}")

    if inventory:
        try:
            with app.app_context():
                from services.strict_reader_inventory import log_at_startup
                log_at_startup()
        except Exception as e:
            app.logger.warning(f"Certificates strict readers refuse not inventoried (non-fatal): {e}")

    # No auto-poll thread survives a restart: its orders go back to pending
    try:
        with app.app_context():
            from services.acme.order_housekeeping import recover_interrupted_orders
            recover_interrupted_orders()
    except Exception as e:
        app.logger.warning(f"Interrupted ACME orders not recovered (non-fatal): {e}")


def create_app(config_name=None):
    """Application factory"""
    # Stamps this process's start before any setting is read (HA cluster commands)
    import services.cluster_commands  # noqa: F401
    app = Flask(__name__,
                static_folder=str(BASE_DIR / "frontend" / "static"),
                template_folder=str(BASE_DIR / "frontend" / "templates"))
    
    # Disable template caching for development
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
    
    # Load configuration
    config = get_config(config_name)
    app.config.from_object(config)
    
    # ── Centralized logging ──────────────────────────────────────
    # Configure the root Python logger so that ALL module-level loggers
    # (logging.getLogger(__name__)) inherit a common handler.
    # Without this, only Flask's app.logger writes to the log file;
    # services, schedulers, and protocol handlers log into the void.
    import logging as _logging
    _is_docker = os.path.exists('/.dockerenv') or os.getenv('UCM_DOCKER') == '1'
    _log_level = getattr(_logging, config.LOG_LEVEL.upper(), _logging.INFO)
    _log_fmt = _logging.Formatter(
        '%(asctime)s [%(name)s] %(levelname)s %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    root_logger = _logging.getLogger()
    root_logger.setLevel(_log_level)
    # One set of these handlers per process: an application built again replaces them
    for _h in [h for h in root_logger.handlers if getattr(h, '_ucm_root', False)]:
        root_logger.removeHandler(_h)
        _h.close()
    _kept = list(root_logger.handlers)

    if _is_docker:
        # Docker: everything to stdout (captured by docker logs)
        _sh = _logging.StreamHandler(sys.stdout)
        _sh.setFormatter(_log_fmt)
        root_logger.addHandler(_sh)

    if app.config.get('TESTING'):
        # Never touch the production log from a test run: on a host that also
        # runs UCM, writing there pollutes real logs and — if the suite runs as
        # a different user — silently steals ownership of the file at rotation,
        # after which the service can no longer write its own log at all.
        _sh = _logging.StreamHandler(sys.stderr)
        _sh.setFormatter(_log_fmt)
        root_logger.addHandler(_sh)
    else:
        # A file UCM can read back, on every deployment — Docker keeps its
        # stdout stream above and gains log history that survives the container.
        from utils.app_log import install_file_handler
        if install_file_handler(root_logger, _log_fmt) is None and not _is_docker:
            _sh = _logging.StreamHandler(sys.stderr)
            _sh.setFormatter(_log_fmt)
            root_logger.addHandler(_sh)

    for _h in root_logger.handlers:
        if _h not in _kept:
            _h._ucm_root = True

    # Quiet noisy third-party libraries
    for _lib in ('urllib3', 'gevent', 'geventwebsocket', 'engineio',
                 'socketio', 'werkzeug', 'flask_limiter', 'flask_caching'):
        _logging.getLogger(_lib).setLevel(_logging.WARNING)

    app.logger.setLevel(_log_level)

    # Before any database work, after logging so its warnings reach the handlers
    from utils.ha import validate_ha_config
    validate_ha_config(config)
    # ─────────────────────────────────────────────────────────────
    # Here, not where settings read the URL: logging did not exist yet
    log_normalised_scheme(os.getenv('DATABASE_URL', ''), _logging.getLogger('utils.db_url'))
    
    # Reverse proxy support (handles X-Forwarded-* headers).
    #
    # SECURITY: ProxyFix(x_for=1) trusts the rightmost X-Forwarded-For hop.
    # Without an actual trusted proxy in front, ANY client can spoof the
    # header to rotate their apparent IP and bypass the brute-force login
    # rate limiter or pollute audit logs. We therefore default to OFF and
    # require the operator to opt in via UCM_BEHIND_PROXY=1 (or equivalently
    # set UCM_TRUSTED_PROXY_HOPS to the number of trusted hops). Containers
    # behind nginx-proxy-manager / traefik / k8s ingress should set this.
    _trusted_hops = os.getenv('UCM_TRUSTED_PROXY_HOPS')
    if _trusted_hops is not None:
        try:
            _trusted_hops = max(0, int(_trusted_hops))
        except (TypeError, ValueError):
            _trusted_hops = 0
    elif os.getenv('UCM_BEHIND_PROXY', '').lower() in ('1', 'true', 'yes', 'on'):
        _trusted_hops = 1
    else:
        _trusted_hops = 0

    app.config['TRUSTED_PROXY_HOPS'] = _trusted_hops

    if _trusted_hops > 0:
        from utils.trusted_proxy import ForwardedHeadersGate
        # The gate runs first and strips X-Forwarded-* from any peer outside
        # UCM_TRUSTED_PROXIES, so ProxyFix never rewrites REMOTE_ADDR, scheme
        # or host on a direct client's say-so (#339).
        app.wsgi_app = ForwardedHeadersGate(ProxyFix(
            app.wsgi_app,
            x_for=_trusted_hops,
            x_proto=_trusted_hops,
            x_host=_trusted_hops,
            x_prefix=_trusted_hops,
        ))
        app.logger.info(
            f"ProxyFix enabled (trusting {_trusted_hops} X-Forwarded-* hop(s) "
            "from peers in UCM_TRUSTED_PROXIES)"
        )
    else:
        app.logger.info(
            "ProxyFix disabled (set UCM_BEHIND_PROXY=1 when running behind a "
            "trusted reverse proxy)"
        )
    
    import fips_mode
    fips_mode.enforce_at_startup(app.logger, app.config.get('SQLALCHEMY_DATABASE_URI') or '')

    # Validate secrets at runtime (not during package installation)
    try:
        config.validate_secrets()
    except ValueError as e:
        app.logger.error(f"Configuration error: {e}")
        # During install, this is OK - the service will fail to start until configured
        # but the package installation should complete
        if not os.getenv("UCM_SKIP_SECRET_VALIDATION"):
            raise
    
    # Ensure HTTPS certificate exists
    if config.HTTPS_AUTO_GENERATE:
        HTTPSManager.ensure_https_cert(
            config.HTTPS_CERT_PATH,
            config.HTTPS_KEY_PATH,
            auto_generate=True
        )
    
    # Run schema migrations BEFORE SQLAlchemy init: the runner upgrades a 2.254 or 3.0 database,
    # refuses any other existing one without writing, and leaves a fresh one to build_fresh_schema
    # below. See migration_runner.py.
    #
    # Failure here MUST stop startup: continuing with a broken schema causes
    # silent data corruption or 500s on every request. Operators should see
    # the failure immediately and fix it before the service comes back up.
    from migration_runner import _get_db_url
    from services.scheduler_leader import boot_lock
    from startup_refusal import migrate_or_refuse
    db_path = config.DATABASE_PATH
    if db_path:
        os.environ.setdefault('DATABASE_PATH', str(db_path))
    # HA: once no restore holds the cluster, one node at a time migrates; the next one finds
    # nothing left to apply
    migrate_or_refuse(boot_lock)
    
    # A backend switch that asked for this restart has now been applied: the
    # configuration read above is the new one. Clearing the marker is what
    # lets the next migration start (see services/database_admin/lock.py).
    from services.database_admin.lock import clear_switch_pending
    clear_switch_pending()

    # Initialize extensions
    db.init_app(app)
    migrate = Migrate(app, db)
    # SQLite in WAL from the application's first connection (a no-op on PostgreSQL)
    from utils import sqlite_journal
    with app.app_context():
        for _engine in db.engines.values():
            sqlite_journal.attach(_engine)

    # Write cert/CA files to disk immediately after any INSERT so they are
    # available without waiting for the next service restart.
    from sqlalchemy import event as sa_event
    from models import Certificate as _Certificate, CA as _CA

    @sa_event.listens_for(_Certificate, 'after_insert')
    def _on_cert_insert(mapper, connection, target):
        try:
            from services.file_regen_service import insert_file_writes_enabled, write_cert_files
            if insert_file_writes_enabled():
                write_cert_files(target)
        except Exception as e:
            app.logger.warning(f"Could not write files for cert {target.refid}: {e}")

    @sa_event.listens_for(_CA, 'after_insert')
    def _on_ca_insert(mapper, connection, target):
        try:
            from services.file_regen_service import insert_file_writes_enabled, write_ca_files
            if insert_file_writes_enabled():
                write_ca_files(target)
        except Exception as e:
            app.logger.warning(f"Could not write files for CA {target.refid}: {e}")

    # Log database type
    app.logger.info(f"✓ Database: {config.DATABASE_TYPE.upper()}")
    
    # Initialize server-side session storage
    # If Redis URL is configured, set up Redis connection
    redis_url = config_redis_url()
    if redis_url:
        try:
            import redis
            app.config['SESSION_REDIS'] = redis.from_url(redis_url)
            app.logger.info("✓ Redis session store enabled")
        except (ImportError, ValueError) as exc:
            reason = "redis library not installed" if isinstance(exc, ImportError) else "unsupported Redis URL"
            fallback = session_store(None, config.DATABASE_TYPE)
            app.logger.warning(f"⚠ {reason}, falling back to {fallback} sessions")
            app.config['SESSION_TYPE'] = fallback
            app.config['SESSION_FILE_DIR'] = config.DATA_DIR / 'sessions'
            app.config['SESSION_SQLALCHEMY_TABLE'] = SESSION_TABLE
            app.config.pop('SESSION_REDIS', None)
    if app.config.get('SESSION_TYPE') == 'sqlalchemy':
        app.config['SESSION_SQLALCHEMY'] = db
        app.config.pop('SESSION_FILE_DIR', None)  # no directory to harden
        # Flask-Session defines its model on each call; a second app in this process must not clash
        stale = db.metadata.tables.get(app.config['SESSION_SQLALCHEMY_TABLE'])
        if stale is not None:
            db.metadata.remove(stale)
    
    # Flask-Session creates its table here: under the HA boot lock, or two nodes
    # starting on an empty schema both try to create it and one fails
    with boot_lock(_get_db_url()):
        Session(app)
        if app.config.get('SESSION_TYPE') == 'sqlalchemy':
            from utils.session_store import IsolatedSqlSessionInterface
            # Same object and model, only the transaction handling differs
            IsolatedSqlSessionInterface.adopt(app)
            # The purge filters on expiry; fresh or switched installs never ran upgrade step 138
            from sqlalchemy import Index
            model = app.session_interface.sql_session_model
            try:
                with app.app_context():
                    Index(f'ix_{model.__tablename__}_expiry', model.expiry).create(db.engine, checkfirst=True)
            except Exception as exc:
                app.logger.warning("Could not create the session expiry index: %s", exc)
        elif app.config.get('SESSION_TYPE') == 'filesystem':
            from utils.session_store import GuardedFileSystemSessionInterface
            GuardedFileSystemSessionInterface.adopt(app)
        elif app.config.get('SESSION_TYPE') == 'redis':
            from utils.session_store_redis import GuardedRedisSessionInterface
            GuardedRedisSessionInterface.adopt(app)

    # Ensure session directory exists with correct permissions (filesystem mode).
    # Session files contain CSRF tokens and authenticated user IDs — anyone with
    # read access to /opt/ucm/data/sessions can hijack live sessions. Pin the
    # directory mode to 0o700 (and chmod each pre-existing one), and refuse to
    # start if the perms are wider than that on a non-empty session store.
    session_dir = app.config.get('SESSION_FILE_DIR')
    if session_dir:
        from pathlib import Path as _Path
        sd = _Path(session_dir)
        sd.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(sd, 0o700)
        except OSError as e:
            app.logger.warning("Could not tighten session dir perms on %s: %s", sd, e)
        try:
            mode = sd.stat().st_mode & 0o777
            if mode & 0o077:
                app.logger.error(
                    "Session directory %s has world/group-readable perms (%o). "
                    "Session files contain CSRF tokens; refusing to start.",
                    sd, mode,
                )
                raise SystemExit(1)
        except FileNotFoundError:
            pass

    # Sensitive directories must not be group/world accessible: private key
    # files are chmod 0600 but transit through the default umask between
    # write and chmod, and db_migration holds raw unencrypted DB copies
    # (password hashes, SMTP credentials).
    for sensitive_dir in (config.PRIVATE_DIR, config.BACKUP_DIR / 'db_migration'):
        try:
            sensitive_dir.mkdir(parents=True, exist_ok=True)
            if sensitive_dir.stat().st_mode & 0o077:
                os.chmod(sensitive_dir, 0o700)
                app.logger.info("Tightened sensitive dir perms to 0700: %s", sensitive_dir)
        except OSError as e:
            app.logger.warning("Could not tighten perms on %s: %s", sensitive_dir, e)

    # Uploads spool under DATA_DIR/tmp: the system temp dir may be a small tmpfs
    from utils.upload_spool import SpoolingRequest, prepare_spool_dir
    app.config['UPLOAD_SPOOL_DIR'] = prepare_spool_dir(config.DATA_DIR)
    app.request_class = SpoolingRequest
    from services.backup.section_store import sweep_stale_stores
    sweep_stale_stores(spool=app.config['UPLOAD_SPOOL_DIR'])
    from services.backup.storage import sweep_orphan_spools
    sweep_orphan_spools()

    # Initialize cache
    cache.init_app(app, config={
        'CACHE_TYPE': 'SimpleCache',  # In-memory cache
        'CACHE_DEFAULT_TIMEOUT': 300   # 5 minutes default
    })
    
    # Initialize rate limiter
    if rate_limit_enabled():
        limiter.init_app(app)
        app.logger.info("✓ Rate limiting enabled")
    
    # Initialize WebSocket support
    init_websocket(app)
    app.logger.info("✓ WebSocket support enabled")

    # Flask-SocketIO answers /socket.io/ before any before_request hook runs.
    from websocket.origin_gate import SocketIOOriginGate
    app.wsgi_app = SocketIOOriginGate(app.wsgi_app, app)
    from utils.admin_allowlist import SocketIOAllowlistGate, disabled_by_env as _allowlist_off
    app.wsgi_app = SocketIOAllowlistGate(app.wsgi_app, app, trusted_hops=_trusted_hops)
    if _allowlist_off():
        app.logger.warning(
            "UCM_ADMIN_ALLOWLIST_DISABLE is set: the admin source-address "
            "allowlist is not enforced")
    
    # CORS: Flask-CORS's headers, its options resolved per request so the allowlist (admin base
    # URL + localhost + env extras) is the one stored now; CORS(app) would freeze it at start.
    import re
    from urllib.parse import unquote
    from flask_cors.core import ACL_ORIGIN, get_cors_options, probably_regex, set_cors_headers
    _cors_resources = [
        (re.compile(r"/api/*"), {
            "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
            "allow_headers": ["Content-Type", "Authorization", "X-CSRF-Token"],
            "expose_headers": ["Content-Disposition", "X-Skipped-Certificates", "X-Skipped-Certificates-Count",
                               "X-Skipped-CAs", "X-Skipped-CAs-Count", "X-Exported-Count",
                               "X-Chain-Incomplete", "X-Chain-Missing-Issuer"],
            "supports_credentials": True
        }),
        (re.compile(r"/socket.io/*"), {
            "methods": ["GET", "POST", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization"],
            "supports_credentials": True
        }),
    ]

    @app.after_request
    def _cors_headers(resp):
        if resp.headers.get(ACL_ORIGIN):
            return resp
        path = unquote(request.path)
        for pattern, options in _cors_resources:
            if pattern.match(path):
                if not request.headers.get('Origin'):
                    # Not a CORS request: nothing to allow, no database read (health probes)
                    resp.vary.add('Origin')
                    return resp
                from utils.public_endpoints import get_cors_origins
                # Literal origins only (no '*', no pattern): an Origin is echoed only when listed
                origins = [o for o in get_cors_origins() if not probably_regex(o)]
                return set_cors_headers(resp, get_cors_options(app, options, {'origins': origins}))
        return resp

    # Swagger/OpenAPI Documentation
    swagger_config = {
        "headers": [],
        "specs": [
            {
                "endpoint": 'apispec',
                "route": '/api/docs/apispec.json',
                # Paths come from the route table (api/route_table_spec.py), no docstring is parsed
                "rule_filter": lambda rule: False,
                "model_filter": lambda tag: True,
            }
        ],
        "static_url_path": "/flasgger_static",
        "swagger_ui": True,
        "specs_route": "/api/docs"
    }
    
    swagger_template = {
        "swagger": "2.0",
        "info": {
            "title": "UCM API v2.0",
            "description": "Ultimate Certificate Manager - REST API Documentation",
            "version": config.APP_VERSION,
            "contact": {
                "name": "UCM Support",
                "url": "https://github.com/NeySlim/ultimate-ca-manager"
            }
        },
        "basePath": "/api/v2",
        "paths": {},  # filled from the route table once every blueprint is registered
        "schemes": ["https"],
        "securityDefinitions": {
            "ApiKey": {
                "type": "apiKey",
                "name": "X-API-Key",
                "in": "header",
                "description": "API Key authentication. Example: 'ucm_ak_...'"
            },
            "Bearer": {
                "type": "apiKey",
                "name": "Authorization",
                "in": "header",
                "description": "Same API key as a bearer token. Example: 'Bearer ucm_ak_...'"
            },
            "Session": {
                "type": "apiKey",
                "name": "Cookie",
                "in": "header",
                "description": "Session cookie (set after login)"
            }
        },
        "security": [{"ApiKey": []}, {"Bearer": []}, {"Session": []}],
        "tags": [
            {"name": "auth", "description": "Authentication endpoints"},
            {"name": "cas", "description": "Certificate Authorities"},
            {"name": "certificates", "description": "Certificates management"},
            {"name": "csrs", "description": "Certificate Signing Requests"},
            {"name": "crl", "description": "Certificate Revocation Lists"},
            {"name": "acme", "description": "ACME protocol"},
            {"name": "scep", "description": "SCEP protocol"},
            {"name": "dashboard", "description": "Dashboard statistics"},
            {"name": "users", "description": "User management"},
            {"name": "settings", "description": "System settings"},
            {"name": "templates", "description": "Certificate templates"},
            {"name": "truststore", "description": "Trust store"},
            {"name": "account", "description": "Account management"},
            {"name": "system", "description": "System operations"}
        ]
    }
    
    Swagger(app, config=swagger_config, template=swagger_template)
    
    # Initialize mTLS middleware
    from middleware.mtls_middleware import init_mtls_middleware
    init_mtls_middleware(app)
    
    # Create database tables FIRST (before scheduler which may query DB)
    # Use file lock to prevent race condition with multiple Gunicorn workers
    app.logger.info("=" * 60)
    app.logger.info("Starting database initialization...")
    app.logger.info("=" * 60)
    
    import fcntl
    import time
    from config.settings import DATA_DIR
    
    lock_file = os.path.join(DATA_DIR, '.db_init.lock')
    
    # The host flock orders this node's processes, the HA boot lock the other nodes
    with app.app_context(), boot_lock(_get_db_url()):
        # Acquire exclusive lock to ensure only one worker initializes DB
        with open(lock_file, 'w') as lock:
            app.logger.info("Waiting for database initialization lock...")
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            app.logger.info("✓ Database lock acquired")
            
            try:
                # Registry first, then tables, then any index a cut start left out; a failure stops the start
                from sqlalchemy import inspect
                from migration_runner import start_schema
                if start_schema(db.engine, db.metadata, db.create_all):
                    app.logger.info("✓ Database tables created/verified, migration baseline marked")
                else:
                    app.logger.info("✓ Database tables already exist")
                
                # ===== EXTENDED TABLES =====
                # Import models to register them with SQLAlchemy
                try:
                    from models.rbac import CustomRole, RolePermission
                    from models.sso import SSOProvider, SSOSession
                    from models.policy import CertificatePolicy, ApprovalRequest
                    from models.hsm import HsmProvider, HsmKey
                    from services.webhook_service import WebhookEndpoint
                    
                    # Check if tables exist, create if missing
                    inspector = inspect(db.engine)
                    tables = inspector.get_table_names()
                    extended_tables = ['pro_custom_roles', 'pro_role_permissions', 
                                  'pro_sso_providers', 'pro_sso_sessions',
                                  'certificate_policies', 'approval_requests',
                                  'hsm_providers', 'hsm_keys',
                                  'webhook_endpoints']
                    missing = [t for t in extended_tables if t not in tables]
                    
                    if missing:
                        app.logger.info(f"Creating tables: {', '.join(missing)}")
                        db.create_all()
                        app.logger.info("✓ Extended database tables created")
                    else:
                        app.logger.info("✓ Extended database tables already exist")
                except ImportError:
                    pass
                # =======================
                
                # Always verify critical tables exist (whether just created or pre-existing)
                inspector = inspect(db.engine)
                tables = inspector.get_table_names()
                
                critical_tables = ['users', 'certificate_authorities', 'certificates', 'crl_metadata']
                missing_tables = [t for t in critical_tables if t not in tables]
                
                if missing_tables:
                    raise RuntimeError(f"Critical tables missing: {missing_tables}")
                
                app.logger.info(f"✓ All critical tables verified: {', '.join(critical_tables)}")
                
                # Pending migrations ran before SQLAlchemy init; a fresh install recorded its registry above
                
                # Run database health check and repair
                app.logger.info("Running database health check...")
                from database_health import check_and_repair_database
                check_and_repair_database(app)
                app.logger.info("✓ Database health check complete")
                
                # Initialize default data (runs even if tables already existed)
                app.logger.info("Initializing default data...")
                init_database(app)
                app.logger.info("✓ Default data initialized")
                
            except Exception as e:
                app.logger.error(f"❌ FATAL: Database initialization failed: {e}")
                raise
            finally:
                # Lock is automatically released when exiting 'with' block
                app.logger.info("✓ Database lock released")
    
    app.logger.info("=" * 60)
    app.logger.info("✓ DATABASE INITIALIZATION COMPLETE - Safe to proceed")
    app.logger.info("=" * 60)
    
    # ===== HA NODE IDENTIFIER =====
    # Right after the schema, before anything this node's start changes (housekeeping, scan
    # recovery, master key): a second live process under this identifier stops here (NodeIdTaken
    # is a SystemExit); a registry that cannot be read leaves it to the heartbeat
    from utils.ha import ha_enabled
    if ha_enabled():
        with app.app_context():
            from services.scheduler_leader import claim_node_at_start
            try:
                claim_node_at_start()
            except Exception as e:
                db.session.rollback()
                app.logger.error(f"HA: node identifier not claimed at start: {type(e).__name__}: {e}")
            # Secrets saved under another key (a former single instance): named, the service starts
            if os.environ.get('UCM_SCHEDULER_PROCESS') != '1':
                from services.db_key_rewrap import report_unreadable_at_start
                report_unreadable_at_start()

    # FIPS mode: each blocker of the readiness check as an ERROR line, on every node; the
    # operations it names are refused at use, the service itself always starts
    with app.app_context():
        try:
            from services import fips_preflight
            fips_preflight.log_startup_blockers(app.logger)
        except Exception as e:
            app.logger.error(f"FIPS readiness check at startup failed: {type(e).__name__}: {e}")

    # Under gunicorn the scheduler process does this before its loop (the strict readers
    # inventory, in a thread once it runs): the master leaves the database alone once forked
    from services.scheduler_service import supervised
    if not supervised():
        run_startup_housekeeping(app)

    # Initialize general task scheduler (CRL auto-regen, etc) - AFTER database is ready
    try:
        from services.scheduler_service import init_scheduler
        from services.crl_scheduler_task import CRLSchedulerTask
        
        # Initialize and start scheduler (using global instance)
        # using autostart=False to ensure tasks are registered before first run
        scheduler = init_scheduler(app=app, autostart=False)
        
        # Register CRL auto-regeneration task (runs every hour)
        scheduler.register_task(
            name="crl_auto_regen",
            func=CRLSchedulerTask.execute,
            interval=3600,  # "interval" parameter, not "interval_seconds"
            description="Auto-regenerate expiring CRLs"
        )
        
        # Purge expired local ACME server orders (#303) — every 6 hours
        try:
            from services.acme.order_purge import scheduled_purge
            scheduler.register_task(
                name="acme_order_purge",
                func=scheduled_purge,
                interval=21600,
                description="Purge expired local ACME orders, authorizations, challenges and spent nonces"
            )
        except ImportError:
            pass

        # An order a restart cut short resumes once idle, whichever instance restarted
        try:
            from services.acme.order_housekeeping import scheduled_order_recovery
            scheduler.register_task(
                name="acme_order_recovery",
                func=scheduled_order_recovery,
                interval=900,
                description="Set ACME orders interrupted by a restart back to pending, "
                            "release proxy TXT records whose deletion a restart lost, "
                            "finish the CA account key changes cut short"
            )
        except ImportError:
            pass

        from security.dek_rotation import scheduled_retire, scheduled_sweep
        scheduler.register_task(
            name="dek_retire",
            func=scheduled_retire,
            interval=60,
            description="End the grace period of a key change, drop old data-encryption "
                        "keys past their retention"
        )
        scheduler.register_task(
            name="dek_sweep",
            func=scheduled_sweep,
            interval=86400,
            description="Rewrite under the current data-encryption key every value still "
                        "under an old one"
        )

        from services.sso_sign_in_test_purge import scheduled_purge as purge_sign_in_tests
        scheduler.register_task(
            name="sso_sign_in_test_purge",
            func=purge_sign_in_tests,
            interval=60,
            description="Purge OIDC and SAML sign-in tests and their reports past their expiry"
        )

        from services.ssh_host_service import REVOKED_HOST_SWEEP_SECONDS, sweep_revoked_hosts
        scheduler.register_task(
            name="ssh_revoked_host_sweep",
            func=sweep_revoked_hosts,
            interval=REVOKED_HOST_SWEEP_SECONDS,
            description="Revoke the certificates an interrupted SSH host revocation left live"
        )

        from security.session_key import scheduled_retire as retire_session_key
        scheduler.register_task(
            name="session_key_retire",
            func=retire_session_key,
            interval=600,
            description="Drop the previous session key once its grace period is over"
        )

        from auth.totp import scheduled_encrypt_secrets
        scheduler.register_task(
            name="totp_secret_encryption",
            func=scheduled_encrypt_secrets,
            interval=900,
            description="Encrypt under the database key the TOTP secrets still in the clear, "
                        "once no node older than 3.5 runs"
        )

        from services.validation_type_catch_up import scheduled_catch_up as validation_type_catch_up
        scheduler.register_task(
            name="validation_type_catch_up",
            func=validation_type_catch_up,
            interval=900,
            description="Record the validation type of the certificates a node older than 3.7 "
                        "wrote during a rolling update, once none runs"
        )

        from utils.ha import ha_enabled
        if ha_enabled():
            from services.cluster_commands import purge_old_commands
            scheduler.register_task(
                name="cluster_command_purge",
                func=purge_old_commands,
                interval=3600,
                description="Delete HA cluster commands older than 24 hours"
            )
            from services.update_campaign import campaign_tick
            scheduler.register_task(
                name="update_campaign",
                func=campaign_tick,
                interval=60,
                description="Move the HA rolling update to its next node"
            )

        # Delivery history does not grow for ever (webhooks, deployments,
        # notifications) — every 6 hours, same cadence as the ACME purge
        try:
            from services.delivery_retention import scheduled_purge as _delivery_purge
            scheduler.register_task(
                name="delivery_retention",
                func=_delivery_purge,
                interval=21600,
                description="Delete delivery history past its retention window"
            )
        except ImportError:
            pass

        # Expire stale approval requests (hourly)
        try:
            from services.approval_gate import scheduled_expiry
            scheduler.register_task(
                name="approval_expiry",
                func=scheduled_expiry,
                interval=3600,
                description="Expire approval requests past their expiry"
            )
        except ImportError:
            pass

        # Register audit log cleanup task (runs daily)
        try:
            from services.retention_service import scheduled_audit_cleanup
            scheduler.register_task(
                name="audit_log_cleanup",
                func=scheduled_audit_cleanup,
                interval=86400,  # 24 hours
                description="Clean up old audit logs based on retention policy"
            )
            app.logger.info("Registered audit log cleanup task (daily)")
        except ImportError:
            pass
        
        # Register certificate/CRL expiry notification task (runs daily)
        # Uses NotificationService which respects DB enabled/disabled settings
        # and uses the custom email template
        try:
            from services.notification_service import NotificationService
            scheduler.register_task(
                name="cert_expiry_alerts",
                func=NotificationService.run_scheduled_checks,
                interval=86400,  # 24 hours
                description="Check for expiring certificates/CRLs and send notifications"
            )
            app.logger.info("Registered certificate expiry notification task (daily)")
        except ImportError:
            pass
        
        # Register ACME auto-renewal task (runs every 6 hours)
        try:
            from services.acme_renewal_service import RENEWAL_PASS_SECONDS, scheduled_acme_renewal
            scheduler.register_task(
                name="acme_auto_renewal",
                func=scheduled_acme_renewal,
                interval=RENEWAL_PASS_SECONDS,  # 6 hours
                description="Auto-renew Let's Encrypt certificates"
            )
            app.logger.info("Registered ACME auto-renewal task (every 6 hours)")
        except ImportError:
            pass
        
        # Register SKI/AKI backfill task (runs once at startup, then daily to catch new imports)
        try:
            from services.ski_aki_backfill import backfill_ski_aki
            scheduler.register_task(
                name="ski_aki_backfill",
                func=backfill_ski_aki,
                interval=3600,  # Hourly — handles late imports (CA after its certs)
                description="Backfill SKI/AKI and repair certificate chain links"
            )
            app.logger.info("Registered SKI/AKI backfill task")
        except ImportError:
            pass
        
        # Register certificate auto-renewal task (runs every 12 hours)
        try:
            from services.auto_renewal_service import PASS_INTERVAL, run_auto_renewal_task
            scheduler.register_task(
                name="cert_auto_renewal",
                func=run_auto_renewal_task,
                interval=int(PASS_INTERVAL.total_seconds()),  # 12 hours
                description="Auto-renew certificates before expiry"
            )
            app.logger.info("Registered certificate auto-renewal task (every 12 hours)")
        except ImportError:
            pass
        
        # Register delegated OCSP responder renewal task (runs daily)
        try:
            from services.ocsp_responder_renewal import run_ocsp_responder_renewal
            scheduler.register_task(
                name="ocsp_responder_renewal",
                func=run_ocsp_responder_renewal,
                interval=86400,  # 24 hours
                description="Renew delegated OCSP responder certificates before expiry"
            )
            app.logger.info("Registered OCSP responder renewal task (daily)")
        except ImportError:
            pass

        # Register OCSP cache cleanup task (runs daily)
        try:
            from services.ocsp_service import OCSPService
            ocsp_svc = OCSPService()
            scheduler.register_task(
                name="ocsp_cache_cleanup",
                func=ocsp_svc.cleanup_expired_responses,
                interval=86400,  # 24 hours
                description="Clean up expired OCSP response cache"
            )
            app.logger.info("Registered OCSP cache cleanup task (daily)")
        except ImportError:
            pass
        
        # Register update check task (hourly tick; the task itself checks at
        # most daily and only installs in the configured window, #301)
        try:
            from services.updates import scheduled_update_check, scheduled_update_result
            scheduler.register_task(
                name="update_check",
                func=scheduled_update_check,
                interval=3600,  # hourly gate for the auto-install window
                description="Check for available UCM updates (opt-in auto-install)"
            )
            scheduler.register_task(
                name="update_result",
                func=scheduled_update_result,
                interval=3600,
                description="Report the outcome of the last update installed on this node",
                per_node=True
            )
            app.logger.info("Registered update check task (hourly)")
        except ImportError:
            pass

        # Every node: its certificate and key files follow the rows, after a restore anywhere
        from services.file_regen_service import reconcile_if_behind
        scheduler.register_task(
            name="files_reconcile",
            func=reconcile_if_behind,
            interval=60,
            description="Write and remove this node's certificate and key files after a restore",
            per_node=True
        )

        # HA: the passes of the queues run on the leader; on a single node they do this themselves
        from utils.ha import ha_enabled
        if ha_enabled():
            from services.events.kept import replay_all
            scheduler.register_task(
                name="kept_events",
                func=replay_all,
                interval=60,
                description="Queue the events this node kept while the database was unavailable",
                per_node=True
            )
        
        # SQLite only: its statistics stay as the last ANALYZE left them (PostgreSQL has autovacuum)
        if app.config.get('SQLALCHEMY_DATABASE_URI', '').startswith('sqlite'):
            from services.sqlite_statistics import scheduled_refresh
            scheduler.register_task(
                name="sqlite_statistics",
                func=scheduled_refresh,
                interval=3600,
                description="Refresh the SQLite planner statistics (PRAGMA optimize from 3.46, bounded ANALYZE before)"
            )

        # Leader-only; each certificate is decided again under its row's lock
        from services.cert.versions import process_previous_versions
        scheduler.register_task(
            name="previous_certificates",
            func=process_previous_versions,
            interval=300,
            description="Revoke replaced certificates once their replacement is deployed or their delay is over"
        )

        # HA: dates a node still on the former version shifted during a rolling update (step 211)
        from utils.ha import ha_enabled
        if ha_enabled():
            from utils.certificate_dates import recheck_after_rolling_update
            scheduler.register_task(
                name="certificate_dates_recheck",
                func=recheck_after_rolling_update,
                interval=300,
                description="Compare the stored certificate dates once more after a rolling update"
            )

        # Register discovery scheduler task (checks every 60s for due profiles)
        try:
            from services.discovery_scheduler_task import DiscoverySchedulerTask
            DiscoverySchedulerTask.register(scheduler, app)
            app.logger.info("Registered discovery scan scheduler task (every 60s)")
        except ImportError:
            pass
        
        # Register Microsoft CA CRL revocation sync (hourly, opt-in per connection)
        try:
            from services.msca.crl_sync import scheduled_msca_crl_sync
            scheduler.register_task(
                name="msca_crl_sync",
                func=scheduled_msca_crl_sync,
                interval=3600,  # 1 hour
                description="Sync revocations from Microsoft CA CRLs"
            )
            app.logger.info("Registered Microsoft CA CRL sync task (hourly)")
        except ImportError:
            pass

        # Register Microsoft CA inventory sync (every 6h, opt-in per connection)
        try:
            from services.msca.inventory import scheduled_msca_inventory_sync
            scheduler.register_task(
                name="msca_inventory_sync",
                func=scheduled_msca_inventory_sync,
                interval=21600,  # 6 hours
                description="Import certificates issued directly on Microsoft CAs"
            )
            app.logger.info("Registered Microsoft CA inventory sync task (every 6h)")
        except ImportError:
            pass

        # Register scheduled reports task (checks every minute for due reports)
        try:
            from services.report_service import run_scheduled_reports
            scheduler.register_task(
                name="scheduled_reports",
                func=run_scheduled_reports,
                interval=60,  # Check every minute (sends only at configured time)
                description="Send scheduled email reports"
            )
            app.logger.info("Registered scheduled reports task (every 60s)")
        except ImportError:
            pass
        
        # Register scheduled backup task (every minute; runs only at configured time)
        try:
            from services.backup.schedule import run_scheduled_backup
            scheduler.register_task(
                name="scheduled_backup",
                func=run_scheduled_backup,
                interval=60,  # Check every minute (creates a backup only when due)
                description="Create scheduled encrypted backups with retention"
            )
            app.logger.info("Registered scheduled backup task (every 60s)")
        except ImportError:
            pass

        # Register backup retention task (daily; runs even when auto-backup is off)
        try:
            from services.backup.schedule import run_backup_retention
            scheduler.register_task(
                name="backup_retention",
                func=run_backup_retention,
                interval=86400,  # 24 hours
                description="Prune backups past their retention period"
                # HA: the leader alone, over the archives of the database
            )
            app.logger.info("Registered backup retention task (daily)")
        except ImportError:
            pass

        # Register webhook delivery task (drains the durable delivery queue with retry)
        try:
            from services.webhook_service import WebhookService
            scheduler.register_task(
                name="webhook_delivery",
                func=WebhookService.process_pending_deliveries,
                interval=30,  # Drain pending webhook deliveries every 30s
                description="Deliver queued webhooks asynchronously with retry/backoff"
            )
            app.logger.info("Registered webhook delivery task (every 30s)")
        except ImportError:
            pass

        # Register deploy-hook delivery task (#299) — importing the service
        # also wires its event-bus subscriber (certificate.issued/renewed).
        try:
            from services.deploy import DeployService
            DeployService.register(scheduler)
            app.logger.info("Registered deploy delivery task (every 30s)")
        except ImportError:
            pass

        # Register AD Connector domain controller health probe.
        # Registered at the scheduler's own cadence; the real period comes
        # from the connector row on each wake (see health._is_due), so an
        # interval change takes effect without a restart and without the
        # web worker having to reach the process holding the scheduler lock.
        try:
            from services.ad_connector.health import run_health_probe
            scheduler.register_task(
                name="ad_connector_health",
                func=run_health_probe,
                interval=60,
                description="Probe Active Directory domain controllers and skip unreachable ones"
            )
            app.logger.info("Registered AD Connector health probe task")
        except ImportError:
            pass

        # Wire email + WebSocket notifications onto the event bus so lifecycle
        # code emits one event instead of calling three notification systems.
        try:
            from services.events.subscribers import register_notification_subscribers
            register_notification_subscribers()
            from services.https_binding import register_https_binding_subscriber
            register_https_binding_subscriber(app)
        except ImportError:
            pass

        # Register session cleanup task (every 15 minutes)
        try:
            from services.session_cleanup_task import SessionCleanupTask
            scheduler.register_task(
                name="session_cleanup",
                func=SessionCleanupTask.execute,
                interval=900,  # Every 15 minutes
                description="Clean up expired sessions"
            )
            app.logger.info("Registered session cleanup task (every 15m)")
        except ImportError:
            pass
        
        # Start scheduler now that tasks are registered. Skip the background
        # thread under tests: the test SQLite backend uses a single shared
        # (StaticPool) connection, so a scheduler thread running a query while
        # a request commits raises "cannot commit transaction - SQL statements
        # in progress" intermittently. Tasks stay registered (the admin view
        # and run-now execute them synchronously).
        from services.scheduler_service import start_scheduler
        if start_scheduler(app):
            app.logger.info("Scheduler service started with all tasks")
        elif app.config.get('TESTING'):
            app.logger.info("Scheduler tasks registered (background thread disabled under TESTING)")
        else:
            app.logger.info("Scheduler tasks registered: the loop runs in the scheduler process")
        
        # Register scheduler in app context for graceful shutdown
        app.scheduler = scheduler
    except Exception as e:
        app.logger.error(f"Failed to start scheduler service: {e}")
    
    # Register blueprints
    register_blueprints(app)
    from api.route_table_spec import route_table_paths
    swagger_template['paths'].update(route_table_paths(app))
    
    # ===== MASTER KEY AND SAFE MODE =====
    # A new installation gets its master key here; encrypted keys without one
    # put the API in safe mode
    try:
        with app.app_context():
            from security.master_key_bootstrap import check_master_key_at_start
            check_master_key_at_start(app)
    except Exception as e:
        app.config['SAFE_MODE'] = False
        app.logger.warning(f"Safe mode check skipped: {e}")

    # After the master key: the keytab is stored under it and written from the database
    from services.kerberos.negotiate_auth import restore_keytab_at_start
    restore_keytab_at_start(app)

    # After the master key and before any request: the stored session key replaces the
    # environment's when it opens (security.session_key); load() never raises
    from security.session_key import load_keys as load_session_key, reload_if_pending
    with app.app_context():
        load_session_key(app, at_start=True)
    # HA cluster maintenance: first hook, so a node in maintenance refuses before any other work
    from services import cluster_maintenance
    cluster_maintenance.init_app(app)
    # After the gate (a node in maintenance refuses without a read), before a login route
    # checks an identity; the certificate hook reads the epoch for itself
    from auth.session_epoch import remember_request_epoch
    app.before_request(remember_request_epoch)
    # Before the CSRF check registered below: a failed load is retried before a token is checked
    app.before_request(reload_if_pending)
    
    # HSM availability check at startup
    try:
        from utils.hsm_check import log_hsm_warning
        log_hsm_warning()
    except Exception as e:
        app.logger.debug(f"HSM check skipped: {e}")

    try:
        from utils.serial_duplicates import check_pending_serial_index
        check_pending_serial_index(app)
    except Exception as e:
        app.logger.debug(f"Serial index check skipped: {e}")
    try:
        from utils.trust_pem import report_removed_keys
        report_removed_keys(app)
    except Exception as e:
        app.logger.warning(f"Trust store key report skipped: {e}")
    try:
        from utils import ssh_serials
        ssh_serials.report_marked_duplicates(app)
    except Exception as e:
        app.logger.warning(f"SSH serial report skipped: {e}")

    # Auto-register SoftHSM provider if Docker entrypoint initialized a token
    try:
        with app.app_context():
            from services.hsm.hsm_service import HsmService
            HsmService.auto_register_softhsm()
    except Exception as e:
        app.logger.debug(f"SoftHSM auto-register skipped: {e}")
    # Once per node: the gunicorn master warns, the scheduler process it starts does not
    if os.environ.get('UCM_SCHEDULER_PROCESS') != '1':
        try:
            with app.app_context():
                from services.hsm.hsm_service import HsmService
                HsmService.warn_local_softhsm()
        except Exception as e:
            app.logger.debug(f"SoftHSM HA warning skipped: {e}")
    
    # Load syslog forwarder config
    try:
        with app.app_context():
            from services.syslog_service import syslog_forwarder
            syslog_forwarder.load_from_db()
    except Exception as e:
        app.logger.debug(f"Syslog config load skipped: {e}")
    
    # Enable CSRF protection middleware
    try:
        from security.csrf import init_csrf_middleware
        init_csrf_middleware(app)
    except Exception as e:
        app.logger.warning(f"CSRF middleware not loaded: {e}")

    # Enable rate-limiting middleware (auth brute-force protection, etc.)
    from security.rate_limiter import start_rate_limiting
    start_rate_limiting(app)
    
    # Security headers and cleanup
    @app.teardown_request
    def _drop_ca_chain_caches(_exc=None):
        # The chain walks cached on g for one request must not outlive it:
        # g is app-context scoped, and a request served inside an outer app
        # context (test harness, scripts) would otherwise reuse them
        from models.ca import clear_request_caches
        clear_request_caches()
        # Likewise the settings and the identity this request read: the next one reads them again
        from utils import request_settings
        from auth.unified import forget_identity
        request_settings.forget()
        forget_identity()

    @app.after_request
    def _audit_approval_cancellations(response):
        # Requests cancelled in a transaction the route committed itself
        try:
            from services.approval_gate import record_cancellations
            record_cancellations()
        except Exception as e:  # never fails the response
            app.logger.warning(f"Approval cancellation audit failed: {e}")
        return response

    # An API route that failed on an HSM answers with the cause, whatever generic 500 it built
    from services.hsm.provider_guard import answer_hsm_500
    app.after_request(answer_hsm_500)

    @app.after_request
    def add_security_headers(response):
        """Add security headers and fix deprecated headers"""
        # Set Permissions-Policy without deprecated features
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        
        # Content-Security-Policy
        if 'Content-Security-Policy' not in response.headers:
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; "
                "font-src 'self'; "
                "connect-src 'self' wss: ws:; "
                "frame-ancestors 'none'; "
                "base-uri 'self'; "
                "form-action 'self'"
            )
        
        # Add security headers if not present
        # HSTS is operator-configurable (Settings -> General, or UCM_HSTS_*
        # env vars) so instances serving self-signed certs during setup can
        # opt out entirely — see issue #154.
        from utils.public_endpoints import PROBE_PATHS
        # HSTS settings live in the database: a probe answers without them
        if 'Strict-Transport-Security' not in response.headers and request.path not in PROBE_PATHS:
            from utils.hsts import build_hsts_header
            hsts_value = build_hsts_header()
            if hsts_value:
                response.headers['Strict-Transport-Security'] = hsts_value
        if 'X-Content-Type-Options' not in response.headers:
            response.headers['X-Content-Type-Options'] = 'nosniff'
        if 'X-Frame-Options' not in response.headers:
            response.headers['X-Frame-Options'] = 'DENY'
        if 'X-XSS-Protection' not in response.headers:
            response.headers['X-XSS-Protection'] = '1; mode=block'
        if 'Referrer-Policy' not in response.headers:
            response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        
        return response
    
    # Canonical admin redirect + public Host-role enforcement (admin vs ACME split)
    from middleware.public_host_middleware import init_public_host_middleware
    init_public_host_middleware(app)

    # Context processor to inject variables into all templates
    @app.context_processor
    def inject_global_vars():
        return {
            'is_self_signed': HTTPSManager.is_self_signed(config.HTTPS_CERT_PATH)
        }

    # HTTPS redirect middleware (if enabled)
    if config.HTTP_REDIRECT:
        @app.before_request
        def enforce_https():
            if not request.is_secure and request.url.startswith('http://'):
                # Skip protocol endpoints — CRL/OCSP/SCEP/ACME/EST/XCEP/WSTEP clients often can't follow redirects
                from utils.public_endpoints import is_public_protocol_path
                if is_public_protocol_path(request.path):
                    return None
                url = request.url.replace('http://', 'https://', 1)
                url = url.replace(f':{config.HTTPS_PORT}', f':{config.HTTPS_PORT}')
                return redirect(url, code=301)
    
    # Safe mode middleware — block most API calls when key is missing
    @app.before_request
    def check_safe_mode():
        if not app.config.get('SAFE_MODE'):
            return None
        
        # Allow health, auth, static, frontend, and protocol routes
        allowed_prefixes = (
            '/api/v2/health', '/api/health', '/health',
            '/metrics', '/api/v2/metrics',  # Prometheus (own bearer-token gate)
            '/api/v2/auth/', '/api/auth/',
            '/api/v2/system/security/encryption-status',
            '/static/', '/assets/', '/favicon',
            '/socket.io/',
        )
        # Protocol endpoints must remain available (revocation, enrollment)
        from utils.public_endpoints import is_public_protocol_path
        if request.path.startswith(allowed_prefixes) or is_public_protocol_path(request.path):
            return None
        
        # Allow frontend routes (no /api/ prefix)
        if not request.path.startswith('/api/'):
            return None
        
        from flask import jsonify as _jsonify
        from security import encryption as _encryption
        return _jsonify({
            'error': True,
            'message': 'UCM is in safe mode: encryption key missing. '
                       f'Place your master.key at {_encryption.MASTER_KEY_PATH} and restart UCM.',
            'safe_mode': True
        }), 503
    
    # Admin source-address allowlist (#402). Registered first so no other hook
    # (mTLS login, CSRF, redirects) acts for a refused peer; protocols are exempt.
    def enforce_admin_allowlist():
        from utils import admin_allowlist, trusted_proxy
        path = request.path
        if admin_allowlist.is_exempt_path(path):
            return None
        addr = request.remote_addr or ''
        if admin_allowlist.is_allowed(addr):
            return None
        # A forward-auth subrequest for a refused client gets verify's own
        # unauthenticated answer; the session's inactivity clock is not advanced.
        if path in admin_allowlist.FORWARD_AUTH_PATHS and trusted_proxy.is_request_from_trusted_proxy():
            from utils.response import success_response
            return success_response(data={'authenticated': False, 'cert_error': None})
        admin_allowlist.log_refusal(addr, path)
        if path.startswith('/api/'):
            from utils.response import error_response
            return error_response(admin_allowlist.REFUSAL_MESSAGE, 403)
        return (admin_allowlist.REFUSAL_MESSAGE, 403,
                {'Content-Type': 'text/plain; charset=utf-8'})

    app.before_request_funcs.setdefault(None, []).insert(0, enforce_admin_allowlist)
    # First of all: a client certificate trusted on a former CA alone reaches WSTEP renewal only
    from utils.client_cert import set_aside_former_ca_peercert
    app.before_request_funcs[None].insert(0, set_aside_former_ca_peercert)

    # ── Global error handlers ─────────────────────────────────
    # Ensure ALL errors return JSON (not HTML) for API requests
    
    def _json_error(code, message):
        # Same RFC 7807 + legacy superset as utils.response.error_response, so
        # framework-level errors are shaped like handler-level ones.
        from utils.response import build_problem, PROBLEM_CONTENT_TYPE
        response = flask_jsonify(build_problem(message, code))
        response.mimetype = PROBLEM_CONTENT_TYPE
        return response, code
    
    from api.acme.routing_problems import is_acme_path, routing_problem

    @app.errorhandler(400)
    def handle_400(e):
        if request.path.startswith('/api/'):
            return _json_error(400, 'Bad request')
        return e
    
    from utils.pagination import InvalidSort

    @app.errorhandler(InvalidSort)
    def handle_invalid_sort(e):
        from utils.response import error_response
        return error_response(str(e), 400, details={'allowed_sort_by': e.allowed})

    from auth.session_lock import SessionLocked

    @app.errorhandler(SessionLocked)
    def handle_session_locked(e):
        from auth.session_lock import locked_refusal
        return locked_refusal()

    from auth.ca_scope import OutOfScope

    @app.errorhandler(OutOfScope)
    def handle_out_of_scope(e):
        return e.response()

    from auth.key_scopes import SigningKeyOnly

    @app.errorhandler(SigningKeyOnly)
    def handle_signing_key_only(e):
        from utils.response import error_response
        return error_response(str(e), 403)

    from auth.session_start import SessionNotKept

    @app.errorhandler(SessionNotKept)
    def handle_session_not_kept(e):
        app.logger.error("Session not renewed after a committed change (path: %s)", request.path,
                         exc_info=e.__cause__ or e)
        from utils.response import error_response
        from utils.sqlite_wait import keep_this_500
        keep_this_500()
        return error_response(e.message, 500, data=e.data)

    @app.errorhandler(404)
    def handle_404(e):
        if request.path.startswith('/api/'):
            return _json_error(404, 'Not found')
        if is_acme_path(request.path):
            return routing_problem(e)
        return e
    
    @app.errorhandler(405)
    def handle_405(e):
        if request.path.startswith('/api/'):
            return _json_error(405, 'Method not allowed')
        if is_acme_path(request.path):
            return routing_problem(e)
        return e
    
    @app.errorhandler(413)
    def handle_413(e):
        if request.path.startswith('/api/'):
            from services.backup.storage import restore_body_limit, restore_body_too_large_message
            # A restore route's body ceiling exists only when BACKUP_MAX_ARCHIVE_MB is set
            if request.max_content_length == restore_body_limit():
                return _json_error(413, restore_body_too_large_message())
            return _json_error(413, 'Request too large')
        if is_acme_path(request.path):
            return routing_problem(e)
        return e
    
    @app.errorhandler(500)
    def handle_500(e):
        app.logger.error("Unhandled 500 error: %s (path: %s)", e, request.path)
        if request.path.startswith('/api/'):
            return _json_error(500, 'Internal server error')
        return e
    
    @app.errorhandler(Exception)
    def handle_exception(e):
        # An HTTP error without its own handler (415, 416, 429...) keeps its status and
        # headers (Retry-After, Content-Range), under a fixed label like the handlers above
        if isinstance(e, HTTPException):
            if e.response is not None or not request.path.startswith('/api/'):
                return e
            response, code = _json_error(e.code, e.name)
            response.headers.extend(
                (k, v) for k, v in e.get_headers() if k.lower() != 'content-type')
            return response, code
        from utils.ha import HaRestricted, ha_refusal
        if isinstance(e, HaRestricted):
            return ha_refusal(str(e))
        from fips_mode import FipsRestricted, PROBLEM_TYPE as FIPS_PROBLEM
        if isinstance(e, FipsRestricted):
            from compliance_profiles import ProfileRestricted, PROBLEM_TYPE as PROFILE_PROBLEM
            from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
            from utils.response import build_problem, PROBLEM_CONTENT_TYPE
            from services.cabf.errors import CabfRefused, PROBLEM_TYPE as CABF_PROBLEM
            if isinstance(e, CabfRefused):
                response = flask_jsonify(build_problem(
                    str(e), 400, details=e.as_details(), problem_type=CABF_PROBLEM))
                response.mimetype = PROBLEM_CONTENT_TYPE
                return response, 400
            from services import compromised_keys
            if isinstance(e, compromised_keys.CompromisedKey):
                response = flask_jsonify(build_problem(
                    compromised_keys.told(e), 400, details=compromised_keys.named(e),
                    problem_type=compromised_keys.PROBLEM_TYPE))
                response.mimetype = PROBLEM_CONTENT_TYPE
                return response, 400
            if isinstance(e, UnsupportedForKeyAlgorithm):
                from utils.algorithm_refusal import PROBLEM_TYPE as ALGORITHM_PROBLEM
                response = flask_jsonify(build_problem(
                    str(e), 400, details=e.details, problem_type=ALGORITHM_PROBLEM))
                response.mimetype = PROBLEM_CONTENT_TYPE
                return response, 400
            response = flask_jsonify(build_problem(
                str(e), 400, problem_type=PROFILE_PROBLEM if isinstance(e, ProfileRestricted)
                else FIPS_PROBLEM))
            response.mimetype = PROBLEM_CONTENT_TYPE
            return response, 400
        if isinstance(e, (OverflowError, ValueError)):
            return _json_error(400, 'Invalid parameter value')
        from utils.export_slices import RestoredWhileRead, restored_refusal
        if isinstance(e, RestoredWhileRead):
            app.logger.warning("Database restored while %s was read: answered 503", request.path)
            return restored_refusal()
        # A SQLite lock this request may not wait for is a 503 with Retry-After, never a 500
        from utils.sqlite_wait import locked_refusal
        refused = locked_refusal(e)
        if refused is not None:
            app.logger.warning("Database busy on %s: answered 503", request.path)
            return refused
        # Two transactions that locked the same rows in opposite orders (PostgreSQL): nothing kept, retried
        from utils.db_transaction import DEADLOCK_RETRY, is_deadlock
        if is_deadlock(e):
            db.session.rollback()
            app.logger.warning("Deadlock on %s: answered 409", request.path)
            return _json_error(409, DEADLOCK_RETRY)
        app.logger.error("Unhandled exception on %s: %s", request.path, e, exc_info=True)
        return _json_error(500, 'Internal server error')

    # Outermost WSGI layer (after ProxyFix and Socket.IO): with HOST=::
    # (dual-stack) IPv4 peers arrive as ::ffff:a.b.c.d — normalize
    # REMOTE_ADDR before anything (ProxyFix's original-peer record,
    # trusted-proxy / loopback / LAN checks, audit) reads it.
    from listen_address import PeerAddressNormalizer
    app.wsgi_app = PeerAddressNormalizer(app.wsgi_app)

    return app


def init_database(app):
    """Initialize database with default data and verify schema"""
    from datetime import datetime
    from sqlalchemy.exc import IntegrityError, OperationalError
    from sqlalchemy import inspect
    from utils import sqlite_journal
    
    # Verify all tables exist, create if missing
    inspector = inspect(db.engine)
    existing_tables = inspector.get_table_names()
    
    # Get all model tables
    expected_tables = db.Model.metadata.tables.keys()
    missing_tables = [table for table in expected_tables if table not in existing_tables]
    
    if missing_tables:
        app.logger.warning(f"Missing database tables detected: {missing_tables}")
        app.logger.info("Running automatic schema migration...")
        db.create_all()
        app.logger.info("Schema migration completed successfully")
    
    # Auto-detect and add missing columns (SQLAlchemy create_all doesn't add new columns to existing tables)
    def add_missing_columns():
        """Automatically add missing columns to existing tables"""
        conn = sqlite_journal.connect(app.config['DATABASE_PATH'])
        cursor = conn.cursor()
        
        # Define expected columns for tables that may need migration
        # Format: (column_name, sql_type, default_value_or_None)
        expected_columns = {
            'users': [
                ('totp_secret', 'VARCHAR(255)', None),
                ('totp_confirmed', 'BOOLEAN', '0'),
                ('backup_codes', 'TEXT', None),
                ('failed_logins', 'INTEGER', '0'),
                ('locked_until', 'DATETIME', None),
                ('login_count', 'INTEGER', '0'),
            ],
            'certificates': [
                ('archived', 'BOOLEAN', '0'),
                ('source', 'VARCHAR(50)', None),
                ('template_id', 'INTEGER', None),
                ('owner_group_id', 'INTEGER', None),
                ('key_algo', 'VARCHAR(20)', None),
                ('subject_cn', 'VARCHAR(255)', None),
            ],
            'certificate_authorities': [
                ('cdp_enabled', 'BOOLEAN', '0'),
                ('cdp_url', 'VARCHAR(512)', None),
                ('ocsp_enabled', 'BOOLEAN', '0'),
                ('ocsp_url', 'VARCHAR(512)', None),
                ('aia_ca_issuers_enabled', 'BOOLEAN', '0'),
                ('aia_ca_issuers_url', 'VARCHAR(512)', None),
                ('owner_group_id', 'INTEGER', None),
                ('serial_number', 'VARCHAR(64)', None),
                ('delta_crl_enabled', 'BOOLEAN', '0'),
                ('delta_crl_interval', 'INTEGER', '4'),
            ],
            'groups': [
                ('description', 'TEXT', None),
            ],
            'audit_logs': [
                ('resource_name', 'VARCHAR(255)', None),
                ('entry_hash', 'VARCHAR(64)', None),
                ('prev_hash', 'VARCHAR(64)', None),
            ],
            'notification_log': [
                ('retry_count', 'INTEGER', '0'),
            ],
            'dns_providers': [
                ('zones', 'TEXT', None),
                ('enabled', 'BOOLEAN', '1'),
            ],
            'acme_client_orders': [
                ('account_url', 'VARCHAR(500)', None),
                ('renewal_enabled', 'BOOLEAN', '1'),
                ('last_renewal_at', 'DATETIME', None),
                ('renewal_failures', 'INTEGER', '0'),
                ('last_error_at', 'DATETIME', None),
                ('key_type', "VARCHAR(20)", "'RSA-2048'"),
                ('key_source', "VARCHAR(20)", "'generate'"),
                ('csr_pem', 'TEXT', None),
                ('source_certificate_id', 'INTEGER', None),
            ],
            'crl_metadata': [
                ('is_delta', 'BOOLEAN', '0'),
                ('base_crl_number', 'INTEGER', None),
            ],
            'approval_requests': [
                ('request_data', 'TEXT', None),
            ],
            'msca_requests': [
                ('enrollee_name', 'VARCHAR(500)', None),
                ('enrollee_upn', 'VARCHAR(500)', None),
            ],
            'discovered_certificates': [
                ('san_emails', 'TEXT', "'[]'"),
                ('san_uris', 'TEXT', "'[]'"),
            ],
        }
        
        for table, columns in expected_columns.items():
            # Get existing columns - skip if table doesn't exist
            try:
                cursor.execute(f"PRAGMA table_info({table})")
                existing_cols = {row[1] for row in cursor.fetchall()}
                if not existing_cols:
                    # Table doesn't exist yet, skip
                    continue
                    
                for col_name, col_type, default_value in columns:
                    if col_name not in existing_cols:
                        default_clause = f"DEFAULT {default_value}" if default_value else ""
                        sql = f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type} {default_clause}".strip()
                        app.logger.info(f"✅ Adding missing column: {table}.{col_name}")
                        cursor.execute(sql)
            except Exception as e:
                app.logger.debug(f"Skipping migration for {table}: {e}")
        
        conn.commit()
        conn.close()
    
    def create_missing_tables():
        """Create tables that SQLAlchemy might miss"""
        conn = sqlite_journal.connect(app.config['DATABASE_PATH'])
        cursor = conn.cursor()
        
        # Get existing tables
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cursor.fetchall()}
        
        # Define tables to create if missing
        tables_sql = {
            'api_keys': """
                CREATE TABLE api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    name VARCHAR(128) NOT NULL,
                    key_hash VARCHAR(256) NOT NULL,
                    key_preview VARCHAR(16),
                    permissions TEXT DEFAULT '[]',
                    is_active BOOLEAN DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_used_at TIMESTAMP,
                    expires_at TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            """,
            'webauthn_credentials': """
                CREATE TABLE webauthn_credentials (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    credential_id BLOB UNIQUE NOT NULL,
                    public_key BLOB NOT NULL,
                    sign_count INTEGER DEFAULT 0 NOT NULL,
                    name VARCHAR(128),
                    aaguid VARCHAR(36),
                    transports TEXT,
                    is_backup_eligible BOOLEAN DEFAULT 0,
                    is_backup_device BOOLEAN DEFAULT 0,
                    user_verified BOOLEAN DEFAULT 0,
                    enabled BOOLEAN DEFAULT 1 NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_used_at TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            """,
            'webauthn_challenges': """
                CREATE TABLE webauthn_challenges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    challenge VARCHAR(128) UNIQUE NOT NULL,
                    challenge_type VARCHAR(20) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    expires_at TIMESTAMP NOT NULL,
                    used BOOLEAN DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            """
        }
        
        for table_name, create_sql in tables_sql.items():
            if table_name not in existing_tables:
                app.logger.info(f"Creating missing table: {table_name}")
                cursor.execute(create_sql)
                # Create indexes
                if table_name == 'api_keys':
                    cursor.execute("CREATE INDEX IF NOT EXISTS idx_api_key_hash ON api_keys(key_hash)")
                elif table_name == 'webauthn_credentials':
                    cursor.execute("CREATE INDEX IF NOT EXISTS idx_webauthn_credential_id ON webauthn_credentials(credential_id)")
                    cursor.execute("CREATE INDEX IF NOT EXISTS idx_webauthn_user_id ON webauthn_credentials(user_id)")
                elif table_name == 'webauthn_challenges':
                    cursor.execute("CREATE INDEX IF NOT EXISTS idx_webauthn_challenge ON webauthn_challenges(challenge)")
        
        conn.commit()
        conn.close()
    
    try:
        # These helpers speak raw sqlite3 to DATABASE_PATH: meaningless on other backends.
        if db.engine.dialect.name == 'sqlite':
            add_missing_columns()
            create_missing_tables()
    except Exception as e:
        app.logger.warning(f"Schema migration check failed (may be normal): {e}")
    
    # Create initial admin user if none exists (auth.initial_admin: provided or generated)
    from auth import initial_admin
    try:
        if User.query.count() == 0:
            admin = initial_admin.seed_admin(app.config)

            # Add initial system config; an existing app.version is never rewritten here
            if not SystemConfig.query.filter_by(key="app.version").first():
                db.session.add(SystemConfig(key="app.version", value=app.config["APP_VERSION"],
                                            description="Application version"))
            db.session.commit()
            app.logger.info(f"Initial administrator '{admin.username}' created")
    except IntegrityError:
        # Another worker already created the initial data
        db.session.rollback()
    initial_admin.sweep(app.config)
    if os.environ.get('UCM_SCHEDULER_PROCESS') != '1':  # the web master already said it
        initial_admin.announce(app.config)

    # Create system certificate templates if none exist
    try:
        from models.certificate_template import CertificateTemplate
        from services.template_service import TemplateService

        if CertificateTemplate.query.count() == 0:
            # One list for fresh installs and upgrades: TemplateService.SYSTEM_TEMPLATES
            created = TemplateService.seed_system_templates()
            app.logger.info(f"✓ Created {created} system certificate templates")

        # System templates added after initial install (upgraded instances
        # skip the count()==0 block above) — ensure they exist by name
        for _tmpl_name in ("OCSP Signing", "Smartcard Logon"):
            if CertificateTemplate.query.filter_by(name=_tmpl_name).first():
                continue
            _tmpl_def = next(t for t in TemplateService.SYSTEM_TEMPLATES
                             if t['name'] == _tmpl_name)
            tmpl = CertificateTemplate(**_tmpl_def)
            tmpl.created_by = 'system'
            db.session.add(tmpl)
            db.session.commit()
            app.logger.info("✓ Created %s system template", _tmpl_name)
    except IntegrityError:
        db.session.rollback()
        app.logger.info("✓ System templates already exist")
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Failed to create system templates: {e}")
    
    # Generate self-signed HTTPS certificate if none exists
    try:
        from pathlib import Path
        from config.settings import DATA_DIR
        https_cert_path = DATA_DIR / 'https_cert.pem'
        https_key_path = DATA_DIR / 'https_key.pem'
        
        if not https_cert_path.exists() or not https_key_path.exists():
            app.logger.info("No HTTPS certificate found, generating self-signed certificate...")
            
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            from cryptography.hazmat.primitives import hashes, serialization
            from datetime import timedelta
            import socket
            import ipaddress
            
            # Get hostname
            try:
                hostname = socket.gethostname()
            except Exception:
                hostname = 'ucm.local'
            
            # Generate private key
            from utils import key_algorithms
            private_key = key_algorithms.generate('RSA-2048')
            HTTPSManager.note_generated_key(private_key.public_key())
            
            # Create certificate
            subject = issuer = x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, hostname[:64]),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "UCM Self-Signed"),
            ])
            
            cert_builder = x509.CertificateBuilder()
            cert_builder = cert_builder.subject_name(subject)
            cert_builder = cert_builder.issuer_name(issuer)
            cert_builder = cert_builder.public_key(private_key.public_key())
            cert_builder = cert_builder.serial_number(x509.random_serial_number())
            now = utc_now()
            cert_builder = cert_builder.not_valid_before(now)
            cert_builder = cert_builder.not_valid_after(now + timedelta(days=3650))
            
            # Add Subject Alternative Names
            san_list = [
                x509.DNSName(hostname),
                x509.DNSName("localhost"),
                x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))
            ]
            
            cert_builder = cert_builder.add_extension(
                x509.SubjectAlternativeName(san_list),
                critical=False
            )
            
            # Self-sign certificate
            certificate = cert_builder.sign(private_key, hashes.SHA256())
            
            # Write cert and key
            https_cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
            https_key_path.write_bytes(private_key_to_pem(private_key))
            
            # Set permissions
            os.chmod(https_key_path, 0o600)
            os.chmod(https_cert_path, 0o644)
            
            app.logger.info(f"✓ Self-signed HTTPS certificate created (CN={hostname}, 10 years)")
        else:
            app.logger.info("✓ HTTPS certificate already exists")
    except Exception as e:
        app.logger.error(f"Failed to generate HTTPS certificate: {e}")
    # Apart: a failed record of the key (BR 6.1.1.3) leaves the session usable for what follows
    try:
        HTTPSManager.record_generated_keys()
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Failed to record the generated HTTPS key: {e}")
    
    # ===== INITIALIZE DEFAULT DATA =====
    try:
        from models.group import seed_default_groups
        from models.rbac import CustomRole, RolePermission
        
        created = seed_default_groups()
        if created:
            app.logger.info(f"✓ Created {created} default Pro groups")
        
        # Create default custom roles if none exist
        if CustomRole.query.count() == 0:
            app.logger.info("Creating default Pro roles...")
            
            # System roles (built-in, cannot be deleted)
            system_roles = [
                {
                    "name": "Administrator",
                    "description": "Full system access with all permissions",
                    "is_system": True,
                    "permissions": ["*"]  # Wildcard = all permissions
                },
                {
                    "name": "Operator",
                    "description": "Day-to-day certificate operations",
                    "is_system": True,
                    "permissions": [
                        "read:dashboard", "read:cas", "read:certificates", "write:certificates",
                        "read:csrs", "write:csrs", "read:templates", "read:crl", "write:crl",
                        "read:scep", "read:acme", "read:truststore", "write:truststore"
                    ]
                },
                {
                    "name": "Auditor",
                    "description": "Read-only access to all operational data for compliance and audit",
                    "is_system": True,
                    "permissions": [
                        "read:dashboard", "read:certificates", "read:cas", "read:csrs",
                        "read:templates", "read:truststore", "read:crl", "read:acme",
                        "read:scep", "read:hsm", "read:policies", "read:approvals",
                        "read:audit", "read:groups"
                    ]
                },
                {
                    "name": "Viewer",
                    "description": "Basic read access to certificates and CAs",
                    "is_system": True,
                    "permissions": [
                        "read:dashboard", "read:certificates", "read:cas", "read:csrs",
                        "read:templates", "read:truststore"
                    ]
                },
                {
                    "name": "No access",
                    "description": "No permission of its own: a custom role or groups grant them",
                    "is_system": True,
                    "permissions": []
                }
            ]
            
            # Custom roles (can be modified/deleted)
            custom_roles = [
                {
                    "name": "Certificate Manager",
                    "description": "Full certificate lifecycle management",
                    "permissions": [
                        "read:certificates", "write:certificates", "delete:certificates",
                        "read:csrs", "write:csrs", "delete:csrs",
                        "read:templates", "read:cas"
                    ]
                },
                {
                    "name": "CA Administrator",
                    "description": "Certificate Authority management",
                    "permissions": [
                        "read:cas", "write:cas", "delete:cas",
                        "read:certificates", "write:certificates",
                        "read:crl", "write:crl"
                    ]
                },
                {
                    "name": "Security Auditor",
                    "description": "Read-only audit and compliance access",
                    "permissions": [
                        "read:audit", "read:dashboard", "read:certificates",
                        "read:cas", "read:users", "read:settings"
                    ]
                }
            ]
            
            # Create system roles first
            for role_data in system_roles:
                role = CustomRole(
                    name=role_data["name"],
                    description=role_data["description"],
                    permissions=role_data["permissions"],
                    is_system=True
                )
                db.session.add(role)
            
            # Create custom roles
            for role_data in custom_roles:
                role = CustomRole(
                    name=role_data["name"],
                    description=role_data["description"],
                    permissions=role_data["permissions"],
                    is_system=False
                )
                db.session.add(role)
            
            db.session.commit()
            app.logger.info(f"✓ Created {len(system_roles)} system roles and {len(custom_roles)} custom roles")
    
    except ImportError:
        pass  # Pro not available
    except Exception as e:
        db.session.rollback()
        app.logger.warning(f"⚠️ Failed to initialize Pro default data: {e}")


def register_blueprints(app):
    """Register all API blueprints"""
    # Import UI and public routes
    from api.ui_routes import ui_bp
    from api.cdp_routes import cdp_bp
    from api.aia_routes import aia_bp
    from api.ocsp_routes import ocsp_bp
    from api.health_routes import health_bp
    from api.scep_protocol import bp as scep_protocol_bp
    
    # Register Unified API v2.0 FIRST (routes already have /api/* prefix)
    # This must be before ui_bp which has catch-all routing
    from api.v2 import register_api_v2
    register_api_v2(app)
    
    # Public endpoints (no auth, no /api prefix - standard paths)
    app.register_blueprint(cdp_bp, url_prefix='/cdp')     # CRL Distribution Points
    app.register_blueprint(aia_bp, url_prefix='/ca')      # AIA CA Issuers (RFC 5280)
    app.register_blueprint(ocsp_bp)                        # OCSP Responder (/ocsp)
    app.register_blueprint(scep_protocol_bp)               # SCEP Protocol (/scep)
    app.register_blueprint(health_bp)  # Health check endpoints (no auth)

    from api.acme_http01_routes import acme_http01_bp
    app.register_blueprint(acme_http01_bp)  # HTTP-01 tokens of ACME client orders
    
    # SSH CA Setup Script (public, curl-friendly)
    try:
        from api.ssh_setup import bp as ssh_setup_bp
        app.register_blueprint(ssh_setup_bp)
        app.logger.info("✓ SSH public setup endpoint enabled (/ssh/setup)")
    except ImportError as e:
        app.logger.warning(f"⚠️ SSH setup endpoint not available: {e}")
    from api.ssh_host_agent import bp as ssh_host_agent_bp
    app.register_blueprint(ssh_host_agent_bp)  # SSH host enrollment and renewal (/ssh/enroll, /ssh/renew)
    
    # ACME Protocol (RFC 8555) - /acme/*
    try:
        from api.acme import acme_bp, acme_proxy_bp
        app.register_blueprint(acme_bp)
        app.register_blueprint(acme_proxy_bp)
        app.logger.info("✓ ACME protocol enabled (/acme, /acme/proxy)")
    except ImportError as e:
        app.logger.warning(f"⚠️ ACME protocol not available: {e}")
    
    # EST Protocol (RFC 7030) - /.well-known/est/*
    try:
        from api.est_protocol import bp as est_bp
        app.register_blueprint(est_bp)
        app.logger.info("✓ EST protocol enabled (/.well-known/est)")
    except ImportError:
        pass

    # MS-XCEP Protocol (Certificate Enrollment Policy) - policy discovery
    # for Windows autoenrollment clients (MMC, certreq, GPO).
    try:
        from api.xcep_protocol import bp as xcep_bp
        app.register_blueprint(xcep_bp)
        app.logger.info("✓ MS-XCEP protocol enabled")
    except ImportError:
        pass

    # MS-WSTEP Protocol (WS-Trust Enrollment) - certificate issuance/renewal
    # for Windows autoenrollment clients, discovered via MS-XCEP above.
    try:
        from api.wstep_protocol import bp as wstep_bp
        app.register_blueprint(wstep_bp)
        app.logger.info("✓ MS-WSTEP protocol enabled")
    except ImportError:
        pass

    # TSA Protocol (RFC 3161) - /tsa
    try:
        from api.tsa_protocol import bp as tsa_bp
        app.register_blueprint(tsa_bp)
        app.logger.info("✓ TSA protocol enabled (/tsa)")
    except ImportError:
        pass
    
    # Register UI routes LAST (catch-all for React SPA)
    app.register_blueprint(ui_bp)


def main():
    """Main entry point"""
    config = get_config()
    app = create_app()
    
    # Get SSL context with optional client certificate verification
    import ssl
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.load_cert_chain(
        str(config.HTTPS_CERT_PATH),
        str(config.HTTPS_KEY_PATH)
    )
    
    # Check if mTLS is enabled and configure client cert verification
    from models import SystemConfig
    import tempfile
    
    ca_cert_path = None
    with app.app_context():
        mtls_enabled = SystemConfig.query.filter_by(key='mtls_enabled').first()
        mtls_required = SystemConfig.query.filter_by(key='mtls_required').first()
        mtls_ca_id = SystemConfig.query.filter_by(key='mtls_trusted_ca_id').first()
        
        if mtls_enabled and mtls_enabled.value == 'true' and mtls_ca_id:
            # Load trusted CA for client certificate verification
            from models import CA
            ca = CA.query.filter_by(refid=mtls_ca_id.value).first()
            if ca and ca.crt:
                # CA certificate is base64 encoded in database - decode it
                import base64
                try:
                    ca_pem = base64.b64decode(ca.crt).decode('utf-8')
                except Exception:
                    # If decode fails, assume it's already in PEM format
                    ca_pem = ca.crt
                
                # Create temp CA file (kept for app lifetime)
                ca_file = tempfile.NamedTemporaryFile(mode='w', suffix='.pem', delete=False)
                ca_file.write(ca_pem)
                ca_file.flush()
                ca_cert_path = ca_file.name
                ca_file.close()
                
                # Verify file exists and is readable
                if not os.path.exists(ca_cert_path):
                    print(f"  ERROR: CA cert file not found at {ca_cert_path}")
                    ca_cert_path = None
                else:
                    # Configure client cert verification
                    if mtls_required and mtls_required.value == 'true':
                        ssl_context.verify_mode = ssl.CERT_REQUIRED
                        print(f"  mTLS: REQUIRED (client cert mandatory)")
                    else:
                        ssl_context.verify_mode = ssl.CERT_OPTIONAL
                        print(f"  mTLS: OPTIONAL (client cert enhances security)")
                    
                    try:
                        ssl_context.load_verify_locations(ca_cert_path)
                        from boot_config import anchor_client_verification
                        anchor_client_verification(ssl_context)
                        print(f"  mTLS CA: {ca.descr}")
                        print(f"  mTLS CA file: {ca_cert_path}")
                    except Exception as e:
                        print(f"  ERROR loading mTLS CA: {e}")
                        ca_cert_path = None
    
    print(f"\n{'='*60}")
    print(f"  {config.APP_NAME} v{config.APP_VERSION}")
    print(f"{'='*60}")
    print(f"  HTTPS Server: https://{config.HOST}:{config.HTTPS_PORT}")
    print(f"  Certificate: {config.HTTPS_CERT_PATH}")
    from utils.db_url import database_label
    print(f"  Database: {database_label(os.getenv('DATABASE_URL'), config.DATABASE_PATH)}")
    print(f"{'='*60}\n")
    
    # Start HTTP protocol server for CDP/OCSP (dev mode, non-blocking thread)
    try:
        from protocol_http_server import get_http_protocol_port, ProtocolOnlyMiddleware
        http_port = get_http_protocol_port()
        if http_port > 0:
            import threading
            from werkzeug.serving import make_server
            http_srv = make_server(config.HOST, http_port, ProtocolOnlyMiddleware(app))
            http_thread = threading.Thread(target=http_srv.serve_forever, daemon=True)
            http_thread.start()
            print(f"  HTTP protocol server (CDP/OCSP) on port {http_port}")
    except Exception as e:
        print(f"  ⚠ HTTP protocol server failed: {e}")

    # Start the DNS UPDATE (RFC 2136) listener (dev mode). The gevent servers bind and
    # run in one daemon thread, which owns its own hub (the dev server is not patched).
    # With DEBUG the Werkzeug reloader also runs main() in a parent process. Only the
    # child (which serves the API and its cache invalidations) may bind the listener.
    try:
        if not config.DEBUG or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
            from services.acme.dns_update.status import get_dns_update_port
            with app.app_context():
                dns_update_port = get_dns_update_port()
            if dns_update_port > 0:
                import threading

                def _run_dns_update_listener():
                    from services.acme.dns_update.server import start_dns_update_server
                    srv = start_dns_update_server(app)
                    if srv is None:
                        print(f"  ⚠ DNS UPDATE listener failed to start on port {dns_update_port}")
                        return
                    print(f"  DNS UPDATE listener on port {dns_update_port} (UDP/TCP)")
                    srv.serve_forever()

                threading.Thread(target=_run_dns_update_listener, daemon=True).start()
    except Exception as e:
        print(f"  ⚠ DNS UPDATE listener failed: {e}")

    # Run HTTPS server
    try:
        app.run(
            host=config.HOST,
            port=config.HTTPS_PORT,
            ssl_context=ssl_context,
            debug=config.DEBUG,
            threaded=True
        )
    finally:
        # Cleanup temp CA file
        if ca_cert_path and os.path.exists(ca_cert_path):
            try:
                os.unlink(ca_cert_path)
            except Exception:
                pass


if __name__ == "__main__":
    main()

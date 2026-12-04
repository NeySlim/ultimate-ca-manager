"""
DNS Providers API Routes
CRUD operations for DNS provider configurations
"""
import json
from flask import Blueprint, request
from auth.unified import require_auth
from fips_mode import FipsRestricted
from utils.response import (success_response, error_response, test_passed_response, test_verdict_response,
                            connection_failure_reason)
from utils.db_transaction import safe_commit
from utils.encryption import SecretUnreadable, decrypt_required
from utils.secret_target import retarget_error
from models import db, DnsProvider
from services.audit_service import AuditService
from services.acme.dns_providers import (
    get_available_providers, 
    is_valid_provider_type,
    create_provider,
    get_provider_class,
    saved_credentials,
)

import logging
logger = logging.getLogger(__name__)

bp = Blueprint('dns_providers', __name__)

_SECRET_HINTS = ('secret', 'token', 'password', 'key')


def _provider_dict(provider):
    """Key names plus the saved checkbox values, so the edit form shows them; never a secret."""
    data = provider.to_dict(include_credentials=True)
    provider_class = get_provider_class(provider.provider_type)
    try:
        saved = json.loads(provider.credentials or '{}') or {}
    except (TypeError, ValueError):
        saved = {}
    if provider_class and isinstance(saved, dict):
        data['credential_flags'] = {
            f['name']: provider_class.parse_flag(saved[f['name']], f.get('default', False))
            for f in provider_class.get_credential_schema()
            if f.get('type') == 'checkbox' and f['name'] in saved
            and not any(h in f['name'].lower() for h in _SECRET_HINTS)}
    return data


@bp.route('/api/v2/dns-providers', methods=['GET'])
@require_auth(['read:acme'])
def list_providers():
    """List all configured DNS providers"""
    providers = DnsProvider.query.order_by(DnsProvider.name).all()
    return success_response(data=[_provider_dict(p) for p in providers])


@bp.route('/api/v2/dns-providers/types', methods=['GET'])
@require_auth(['read:acme'])
def list_provider_types():
    """List available DNS provider types with their credential schemas"""
    types = get_available_providers()
    return success_response(data=types)


@bp.route('/api/v2/dns-providers', methods=['POST'])
@require_auth(['write:acme'])
def create_dns_provider():
    """Create a new DNS provider configuration"""
    data = request.json
    
    if not data:
        return error_response('Request body required', 400)
    
    name = data.get('name')
    provider_type = data.get('provider_type')
    credentials = data.get('credentials', {})
    if credentials and not isinstance(credentials, dict):
        return error_response('Credentials must be an object', 400)
    is_default = data.get('is_default', False)
    
    if not name:
        return error_response('Name is required', 400)
    if not provider_type:
        return error_response('Provider type is required', 400)
    if not is_valid_provider_type(provider_type):
        return error_response(f'Invalid provider type: {provider_type}', 400)
    if _name_taken(name):
        return error_response(f'A DNS provider named {name!r} already exists', 409)
    
    # Validate credentials against provider schema
    try:
        provider_class = get_provider_class(provider_type)
        if provider_class:
            # Check required credentials
            for key in provider_class.REQUIRED_CREDENTIALS:
                if not credentials.get(key):
                    return error_response(f'Missing required credential: {key}', 400)
            provider_class.validate_credentials(credentials)
            if hasattr(provider_class, 'refuse_short_secret'):
                provider_class.refuse_short_secret(credentials)
    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except ValueError as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.warning(f"Invalid DNS provider credentials: {e}")
        return error_response('Invalid credentials format', 400)
    
    # If setting as default, unset any existing default
    if is_default:
        DnsProvider.query.filter_by(is_default=True).update({'is_default': False})
    
    provider = DnsProvider(
        name=name,
        provider_type=provider_type,
        credentials=json.dumps(credentials) if credentials else None,
        is_default=is_default,
        enabled=data.get('enabled', True)
    )
    
    db.session.add(provider)
    ok, _err = safe_commit(logger, "Failed to create DNS provider")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='dns_provider_create',
        resource_type='dns_provider',
        resource_id=str(provider.id),
        resource_name=provider.name,
        details=f'Created DNS provider: {provider.name} ({provider_type})',
        success=True
    )
    
    return success_response(
        data=provider.to_dict(),
        message='DNS provider created',
        status=201
    )


@bp.route('/api/v2/dns-providers/<int:provider_id>', methods=['GET'])
@require_auth(['read:acme'])
def get_provider(provider_id):
    """Get a specific DNS provider"""
    provider = db.session.get(DnsProvider, provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    return success_response(data=_provider_dict(provider))


def _name_taken(name, except_id=None):
    """Names are unique (migration 124): a restore tells providers apart by name."""
    query = DnsProvider.query.filter(DnsProvider.name == name)
    if except_id is not None:
        query = query.filter(DnsProvider.id != except_id)
    return db.session.query(query.exists()).scalar()


def _given(value):
    """A blank field keeps the saved value; False and 0 are values."""
    return value is not None and value != ''


def _secret_names(schema, names):
    """Values are never shown back, so anything that looks secret is treated as one."""
    return {n for n in names
            if any(f['name'] == n and f.get('type') == 'password' for f in schema)
            or any(h in n.lower() for h in _SECRET_HINTS)}


def _saved_credentials(provider, credentials):
    """The saved credentials to merge *credentials* into. Saved ones this node cannot open
    are replaced only by a full entry (every required field, and a secret when the provider has one), never merged."""
    try:
        stored = decrypt_required(provider._credentials, f'DNS provider {provider.id} credentials')
    except SecretUnreadable as e:
        provider_class = get_provider_class(provider.provider_type)
        schema = provider_class.get_credential_schema() if provider_class else []
        # Without a schema (manual, a type no longer known) nothing makes an entry full
        if not schema:
            raise SecretUnreadable(
                f'DNS provider {provider.id} credentials cannot be decrypted with this node\'s '
                'database encryption key (UCM_DB_ENCRYPTION_KEY): restore the key they were saved '
                'under; this provider type takes no credentials entry') from None
        given = {k for k, v in credentials.items() if _given(v)}
        required = set(provider_class.REQUIRED_CREDENTIALS)
        # A schema with no secret field (custom_command) is full with its required fields alone
        secrets = sorted(_secret_names(schema, {f['name'] for f in schema}))
        if required <= given and (_secret_names(schema, given) or not secrets):
            return {}
        missing = sorted(required - given) or [f"a secret ({', '.join(secrets)})"]
        need = 'every required field and a secret' if secrets else 'every required field'
        raise SecretUnreadable(f"{e} in full, {need} in one request; "
                               f"missing: {', '.join(missing)}") from None
    return json.loads(stored) if stored else None


def _credentials_retarget_error(provider, credentials):
    """Saved credential secrets stay with the server and account they were saved for."""
    if not isinstance(credentials, dict) or not credentials or not provider.credentials:
        return None
    try:
        existing = json.loads(provider.credentials) or {}
    except (TypeError, ValueError):
        return None
    provider_class = get_provider_class(provider.provider_type)
    schema = provider_class.get_credential_schema() if provider_class else []
    names = {f['name'] for f in schema} | set(existing) | set(credentials)
    secret = _secret_names(schema, names)
    # The form shows an unsaved checkbox without a default as unticked
    defaults = {f['name']: f.get('default', False if f.get('type') == 'checkbox' else None)
                for f in schema}
    current = {n: existing.get(n, defaults.get(n)) for n in names - secret}
    requested = {k: v for k, v in credentials.items() if _given(v)}
    keeping = any(existing.get(k) and not credentials.get(k) for k in secret)
    return retarget_error(current, requested, keeping)


@bp.route('/api/v2/dns-providers/<int:provider_id>', methods=['PATCH'])
@require_auth(['write:acme'])
def update_provider(provider_id):
    """Update a DNS provider configuration"""
    provider = db.session.get(DnsProvider, provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    data = request.json
    if not data:
        return error_response('Request body required', 400)
    if 'name' in data and _name_taken(data['name'], provider_id):
        return error_response(f"A DNS provider named {data['name']!r} already exists", 409)
    # Merged and checked before anything changes: a refused algorithm or a
    # moved target leaves the provider as it was
    credentials = data.get('credentials')
    merged = None
    if credentials and isinstance(credentials, dict):
        merged = credentials
        try:
            saved = _saved_credentials(provider, credentials)
        except SecretUnreadable as e:
            return error_response(str(e), 400)  # kept as stored
        if saved is not None:
            merged = saved
            for key, value in credentials.items():
                if _given(value):
                    merged[key] = value
        provider_class = get_provider_class(provider.provider_type)
        if provider_class:
            try:
                provider_class.validate_credentials(merged)
                if hasattr(provider_class, 'refuse_short_secret'):
                    provider_class.refuse_short_secret(credentials)  # a secret given now only
            except FipsRestricted:
                raise
            except ValueError as e:
                return error_response(str(e), 400)
    err = _credentials_retarget_error(provider, credentials)
    if err:
        return err

    if 'name' in data:
        provider.name = data['name']
    if merged is not None:
        provider.credentials = json.dumps(merged) if merged else None
    
    if 'enabled' in data:
        provider.enabled = data['enabled']
    
    if 'is_default' in data:
        if data['is_default']:
            # Unset any existing default
            DnsProvider.query.filter(
                DnsProvider.id != provider_id,
                DnsProvider.is_default == True
            ).update({'is_default': False})
        provider.is_default = data['is_default']
    
    ok, _err = safe_commit(logger, "Failed to update DNS provider")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='dns_provider_update',
        resource_type='dns_provider',
        resource_id=str(provider_id),
        resource_name=provider.name,
        details=f'Updated DNS provider: {provider.name}',
        success=True
    )
    
    return success_response(
        data=provider.to_dict(),
        message='DNS provider updated'
    )


@bp.route('/api/v2/dns-providers/<int:provider_id>', methods=['DELETE'])
@require_auth(['delete:acme'])
def delete_provider(provider_id):
    """Delete a DNS provider"""
    provider = db.session.get(DnsProvider, provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    # Check if provider is in use
    if provider.client_orders.count() > 0:
        return error_response(
            'Cannot delete provider: it is used by existing orders. '
            'Disable it instead.',
            400
        )
    
    provider_name = provider.name
    try:
        db.session.delete(provider)
        db.session.commit()
        
        AuditService.log_action(
            action='dns_provider_delete',
            resource_type='dns_provider',
            resource_id=str(provider_id),
            resource_name=provider_name,
            details=f'Deleted DNS provider: {provider_name}',
            success=True
        )
        
        return success_response(message='DNS provider deleted')
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete DNS provider {provider_name}: {e}")
        return error_response('Failed to delete DNS provider', 500)


@bp.route('/api/v2/dns-providers/<int:provider_id>/test', methods=['POST'])
@require_auth(['write:acme'])
def test_provider(provider_id):
    """Test DNS provider connection"""
    provider_model = db.session.get(DnsProvider, provider_id)
    if not provider_model:
        return error_response('Provider not found', 404)
    
    try:
        credentials = saved_credentials(provider_model)
        provider = create_provider(provider_model.provider_type, credentials)
        
        success, message = provider.test_connection()
        if success:
            return test_passed_response(message or 'Connection successful')
        return test_verdict_response(message)
    except SecretUnreadable as e:
        return test_verdict_response(str(e), reason='secret_unreadable')
    except Exception as e:
        logger.error(f"DNS provider test failed: {e}")
        return test_verdict_response('Connection test failed', reason=connection_failure_reason(e))

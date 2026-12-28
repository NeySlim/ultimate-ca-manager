"""
HSM Management Routes v2.0
/api/v2/hsm/* - Hardware Security Module management

Supports:
- PKCS#11 (SoftHSM, Thales, nCipher, AWS CloudHSM)
- Azure Key Vault
- Google Cloud KMS
"""

from flask import Blueprint, request, g
from fips_mode import FipsRestricted
from utils.ha import HaRestricted
from auth.unified import require_auth
from utils.secret_target import MASKS, changed_targets, retarget_error
from utils.response import (success_response, error_response, created_response, no_content_response,
                            test_passed_response, test_verdict_response)
from services import compliance_signer
from services.hsm import HsmService, key_binding
from utils.process_lock import LockBusyError
from services.hsm.base_provider import (
    HsmError, HsmKeyExistsError, HsmConfigError, HsmSecretUnreadable, call_seconds_error)
from models import db
from models.hsm import TARGET_DEFAULTS, HsmProvider, HsmKey
from services.audit_service import AuditService
import logging

bp = Blueprint('hsm_v2', __name__)
logger = logging.getLogger(__name__)


# Maximum data payload accepted by /keys/<id>/sign (after base64 decode).
# 1 MiB is well above any legitimate signing input (hash, CSR digest, JWS
# payload) and prevents an authenticated operator from flooding the HSM.
MAX_SIGN_INPUT_BYTES = 1 * 1024 * 1024


def _audit_user():
    """Return (user_id, username) for AuditService.log_action calls."""
    user = getattr(g, 'current_user', None)
    if user is None:
        return None, None
    return getattr(user, 'id', None), getattr(user, 'username', None)


# =============================================================================
# PROVIDERS CRUD
# =============================================================================

@bp.route('/api/v2/hsm/providers', methods=['GET'])
@require_auth(['read:hsm'])
def list_providers():
    """
    List all HSM providers
    
    Returns:
        List of provider objects with status and key counts
    """
    providers = HsmService.list_providers()
    return success_response(data=providers)


@bp.route('/api/v2/hsm/providers', methods=['POST'])
@require_auth(['write:hsm'])
def create_provider():
    """
    Create a new HSM provider
    
    Body:
        name: Unique provider name
        type: Provider type (pkcs11, azure-keyvault, google-kms, aws-cloudhsm)
        config: Provider-specific configuration
        certification: Certification the operator declares for the hardware (optional)
    """
    data = request.get_json()
    
    if not data:
        return error_response('Request body required', 400)
    
    name = data.get('name', '').strip()
    provider_type = data.get('type', '').strip()
    config = data.get('config', {})
    certification, cert_error = compliance_signer.normalize_certification(data.get('certification'))
    
    # Validation
    if not name:
        return error_response('Provider name is required', 400)
    
    if len(name) > 255:
        return error_response('Provider name must be 255 characters or less', 400)
    
    if not provider_type:
        return error_response('Provider type is required', 400)
    
    if provider_type not in HsmProvider.VALID_TYPES:
        return error_response(
            f"Invalid provider type. Valid types: {', '.join(HsmProvider.VALID_TYPES)}",
            400
        )
    
    if not isinstance(config, dict):
        return error_response('Config must be an object', 400)
    if timeout_error := call_seconds_error(config):
        return error_response(timeout_error, 400)

    if cert_error:
        return error_response(cert_error, 400)
    
    try:
        user_id, username = _audit_user()

        provider = HsmService.create_provider(
            name=name,
            provider_type=provider_type,
            config=config,
            created_by=user_id,
            certification=certification
        )
        
        AuditService.log_action(
            action='hsm_provider_created',
            resource_type='hsm_provider',
            resource_id=provider.id,
            resource_name=name,
            details=f'Created HSM provider: {name} ({provider_type})',
            success=True,
            user_id=user_id,
            username=username,
        )
        
        return created_response(data=provider.to_dict())
        
    except (FipsRestricted, HaRestricted):
        raise
    except ValueError as e:
        logger.warning(f"HSM provider validation error: {e}")
        return error_response('Invalid provider configuration', 400)
    except Exception as e:
        logger.exception(f"Failed to create HSM provider: {name}")
        user_id, username = _audit_user()
        AuditService.log_action(
            action='hsm_provider_created',
            resource_type='hsm_provider',
            resource_name=name,
            details=f'Create failed: {e}',
            success=False,
            user_id=user_id,
            username=username,
        )
        return error_response('Failed to create provider', 500)


@bp.route('/api/v2/hsm/providers/<int:provider_id>', methods=['GET'])
@require_auth(['read:hsm'])
def get_provider(provider_id):
    """Get HSM provider details"""
    provider = HsmService.get_provider(provider_id)
    
    if not provider:
        return error_response('Provider not found', 404)
    
    # Include masked config in single-provider view
    return success_response(data=provider.to_dict(include_config=True))


_HSM_TARGET_FIELDS = {
    'pkcs11': ('module_path', 'token_label', 'slot_index'),
    'openbao': ('url', 'mount_path', 'namespace', 'tls_skip_verify'),
    'azure-keyvault': ('vault_url', 'tenant_id', 'client_id', 'use_managed_identity'),
    'google-kms': ('project_id', 'location', 'key_ring'),
    'aws-cloudhsm': ('cluster_id', 'region', 'hsm_user'),
}


def _hsm_retarget_error(provider, config):
    """A masked credential is kept only while the provider still points where it did."""
    from models.hsm import _is_sensitive_key
    if not isinstance(config, dict):
        return None
    # A secret this node cannot open is still kept by set_config: it counts as kept
    existing = provider.editable_config() if provider.config else {}
    keeping = any(_is_sensitive_key(k) and isinstance(v, str) and v in MASKS and existing.get(k)
                  for k, v in config.items())
    # The service carries the previous PIN over unless a new PIN comes with the request
    new_pin = isinstance(config.get('user_pin'), str) and config['user_pin'] not in MASKS + ('',)
    keeping = keeping or bool(existing.get('previous_user_pin') and 'previous_user_pin' not in config
                              and not new_pin)
    return retarget_error(*_hsm_targets(provider, existing, config), keeping)


def _hsm_targets(provider, existing, config):
    # The config is replaced whole: a target left out is a target cleared, or its default
    defaults = TARGET_DEFAULTS.get(provider.type, {})
    return tuple({k: defaults.get(k) if values.get(k) in (None, '') else values[k]
                  for k in _HSM_TARGET_FIELDS.get(provider.type, ())} for values in (existing, config))


def _hsm_target_moved(provider, config):
    existing = provider.editable_config() if provider.config else {}
    return bool(changed_targets(*_hsm_targets(provider, existing, config)))


@bp.route('/api/v2/hsm/providers/<int:provider_id>', methods=['PUT'])
@require_auth(['write:hsm'])
def update_provider(provider_id):
    """
    Update an HSM provider
    
    Body:
        name: New name (optional)
        config: New configuration (optional)
        certification: Declared certification (optional; null keeps it, "" clears it)
    """
    provider = HsmService.get_provider(provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    data = request.get_json()
    if not data:
        return error_response('Request body required', 400)
    
    name = data.get('name')
    config = data.get('config')
    # Absent or null keeps the declaration, a blank string clears it
    certification = data.get('certification')
    _, cert_error = compliance_signer.normalize_certification(certification)
    if cert_error:
        return error_response(cert_error, 400)
    
    if name is not None:
        name = name.strip()
        if not name:
            return error_response('Provider name cannot be empty', 400)
        if len(name) > 255:
            return error_response('Provider name must be 255 characters or less', 400)
    
    if config is not None and not isinstance(config, dict):
        return error_response('Config must be an object', 400)
    if timeout_error := call_seconds_error(config):
        return error_response(timeout_error, 400)
    err = _hsm_retarget_error(provider, config)
    if err:
        return err
    if isinstance(config, dict) and 'previous_user_pin' not in config and _hsm_target_moved(provider, config):
        # The previous PIN belongs to the old module and token: never carried to a new one
        config = {**config, 'previous_user_pin': None}
    
    try:
        updated = HsmService.update_provider(
            provider_id=provider_id,
            name=name,
            config=config,
            certification=certification
        )
        
        user_id, username = _audit_user()
        AuditService.log_action(
            action='hsm_provider_updated',
            resource_type='hsm_provider',
            resource_id=provider_id,
            resource_name=updated.name,
            details=f'Updated HSM provider: {updated.name}',
            success=True,
            user_id=user_id,
            username=username,
        )
        
        return success_response(data=updated.to_dict(include_config=True))
        
    except (FipsRestricted, HaRestricted):
        raise
    except ValueError as e:
        logger.warning(f"HSM provider update validation error: {e}")
        return error_response('Invalid provider configuration', 400)
    except Exception as e:
        logger.exception(f"Failed to update HSM provider: {provider_id}")
        # Before the audit. The service renames the provider before it writes
        # the configuration, and writing the configuration is what reaches
        # the key material and can fail; `log_action` commits the session it
        # is given, so recording this refusal committed the rename on a call
        # answered 500.
        db.session.rollback()
        user_id, username = _audit_user()
        AuditService.log_action(
            action='hsm_provider_updated',
            resource_type='hsm_provider',
            resource_id=provider_id,
            resource_name=provider.name,
            details=f'Update failed: {e}',
            success=False,
            user_id=user_id,
            username=username,
        )
        return error_response('Failed to update provider', 500)


@bp.route('/api/v2/hsm/providers/<int:provider_id>', methods=['DELETE'])
@require_auth(['delete:hsm'])
def delete_provider(provider_id):
    """Delete an HSM provider and all its keys"""
    provider = HsmService.get_provider(provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    name = provider.name

    # The cascade on hsm_keys would leave an X.509 or SSH CA without its signing key
    held = key_binding.holders(provider_id=provider_id)
    if held:
        return error_response(
            f"Cannot delete provider: its keys back {len(held)} authorit{'y' if len(held) == 1 else 'ies'}: "
            f"{key_binding.summary(held)}",
            409,
        )

    try:
        HsmService.delete_provider(provider_id)

        user_id, username = _audit_user()
        AuditService.log_action(
            action='hsm_provider_deleted',
            resource_type='hsm_provider',
            resource_id=provider_id,
            resource_name=name,
            details=f'Deleted HSM provider: {name}',
            success=True,
            user_id=user_id,
            username=username,
        )

        return no_content_response()

    except ValueError as e:
        logger.warning(f"HSM provider delete validation error: {e}")
        return error_response('Invalid request', 400)
    except Exception as e:
        logger.exception(f"Failed to delete HSM provider: {provider_id}")
        user_id, username = _audit_user()
        AuditService.log_action(
            action='hsm_provider_deleted',
            resource_type='hsm_provider',
            resource_id=provider_id,
            resource_name=name,
            details=f'Delete failed: {e}',
            success=False,
            user_id=user_id,
            username=username,
        )
        return error_response('Failed to delete provider', 500)


@bp.route('/api/v2/hsm/providers/<int:provider_id>/test', methods=['POST'])
@require_auth(['write:hsm'])
def test_provider(provider_id):
    """Test connection to an HSM provider; a suspended one is not asked (retry does)"""
    return _tested(provider_id, 'hsm_provider_tested', 'HSM test', retry=False)


@bp.route('/api/v2/hsm/providers/<int:provider_id>/retry', methods=['POST'])
@require_auth(['write:hsm'])
def retry_provider(provider_id):
    """
    One login attempt on a provider suspended after a refused PIN

    The module counts it: most lock, or erase their keys, after a few refusals.
    """
    return _tested(provider_id, 'hsm_provider_retried', 'HSM retry', retry=True)


def _tested(provider_id, action, what, retry):
    provider = HsmService.get_provider(provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    try:
        result = HsmService.test_provider(provider_id, retry=retry)
        
        AuditService.log_action(
            action=action,
            resource_type='hsm_provider',
            resource_id=provider_id,
            resource_name=provider.name,
            details=f"{what}: {'success' if result.get('success') else 'failed'}",
            success=result.get('success', False),
            user_id=_audit_user()[0],
            username=_audit_user()[1],
        )
        
        if result.get('success'):
            return test_passed_response(result.get('message') or 'Connection successful', data=result)
        reason = result.pop('reason', None) or 'failed'
        return test_verdict_response(result.get('message'), reason=reason, data=result)

    except HsmConfigError as e:
        logger.warning(f"HSM config error: {e}")
        return error_response('HSM configuration error', 400)
    except Exception as e:
        logger.exception(f"Failed to test HSM provider: {provider_id}")
        return error_response('Failed to test provider', 500)


@bp.route('/api/v2/hsm/providers/<int:provider_id>/sync', methods=['POST'])
@require_auth(['write:hsm'])
def sync_provider_keys(provider_id):
    """Sync keys from HSM to database"""
    provider = HsmService.get_provider(provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    try:
        result = HsmService.sync_keys(provider_id)
        
        AuditService.log_action(
            action='hsm_keys_synced',
            resource_type='hsm_provider',
            resource_id=provider_id,
            resource_name=provider.name,
            details=(f"Synced keys: +{result['added']} -{result['removed']} ={result['unchanged']}; "
                     f"Changed key material referenced by authorities: "
                     f"{result['changed_referenced_key_ids']}"),
            success=True,
            user_id=_audit_user()[0],
            username=_audit_user()[1],
        )
        
        return success_response(data=result)
        
    except HaRestricted:
        raise
    except HsmSecretUnreadable as e:
        return error_response(str(e), 400)  # names the field, never its value
    except HsmError as e:
        logger.error(f"HSM sync error: {e}")
        return error_response('HSM synchronization error', 500)
    except Exception as e:
        logger.exception(f"Failed to sync HSM keys: {provider_id}")
        return error_response('Failed to sync keys', 500)


# =============================================================================
# KEYS CRUD
# =============================================================================

@bp.route('/api/v2/hsm/keys', methods=['GET'])
@require_auth(['read:hsm'])
def list_keys():
    """
    List HSM keys
    
    Query params:
        provider_id: Filter by provider (optional)
        unused: bool — return only signing keys NOT bound to any CA
    """
    provider_id = request.args.get('provider_id', type=int)
    unused = request.args.get('unused', '').lower() in ('true', '1', 'yes')
    
    if provider_id:
        provider = HsmService.get_provider(provider_id)
        if not provider:
            return error_response('Provider not found', 404)
    
    keys = HsmService.list_keys(provider_id=provider_id)

    if unused:
        # Signing-capable asymmetric keys no X.509 or SSH CA holds yet, through this row or another
        bound_ids = key_binding.taken_key_ids()
        keys = [
            k for k in keys
            if k.get('id') not in bound_ids
            and k.get('key_type') == 'asymmetric'
            and k.get('purpose') in ('signing', 'all')
        ]

    return success_response(data=keys)


@bp.route('/api/v2/hsm/providers/<int:provider_id>/keys', methods=['POST'])
@require_auth(['write:hsm'])
def generate_key(provider_id):
    """
    Generate a new key in the HSM
    
    Body:
        label: Human-readable key label
        algorithm: Key algorithm (RSA-2048, RSA-4096, EC-P256, EC-P384, AES-256, etc.)
        purpose: Key purpose (signing, encryption, wrapping, all)
        extractable: Whether key can be exported (default: false)
    """
    provider = HsmService.get_provider(provider_id)
    if not provider:
        return error_response('Provider not found', 404)
    
    data = request.get_json()
    if not data:
        return error_response('Request body required', 400)
    
    label = data.get('label', '').strip()
    algorithm = data.get('algorithm', '').strip()
    purpose = data.get('purpose', 'signing').strip()
    extractable = data.get('extractable', False)
    
    # Validation
    if not label:
        return error_response('Key label is required', 400)
    
    if len(label) > 255:
        return error_response('Key label must be 255 characters or less', 400)
    
    if not algorithm:
        return error_response('Algorithm is required', 400)
    
    if algorithm not in HsmKey.VALID_ALGORITHMS:
        return error_response(
            f"Invalid algorithm. Valid algorithms: {', '.join(HsmKey.VALID_ALGORITHMS)}",
            400
        )
    
    if purpose not in HsmKey.VALID_PURPOSES:
        return error_response(
            f"Invalid purpose. Valid purposes: {', '.join(HsmKey.VALID_PURPOSES)}",
            400
        )
    
    # bool("false") is True: text would make the key exportable
    if not isinstance(extractable, bool):
        return error_response('extractable must be true or false', 400)

    refusal = HsmService.algorithm_refusal(provider.type, algorithm)
    if refusal:
        return error_response(refusal, 400)

    try:
        key = HsmService.generate_key(
            provider_id=provider_id,
            label=label,
            algorithm=algorithm,
            purpose=purpose,
            extractable=extractable
        )
        
        AuditService.log_action(
            action='hsm_key_generated',
            resource_type='hsm_key',
            resource_id=key.id,
            resource_name=label,
            details=f'Generated HSM key: {label} ({algorithm}) in {provider.name}',
            success=True,
            user_id=_audit_user()[0],
            username=_audit_user()[1],
        )
        
        return created_response(data=key.to_dict())
        
    except (FipsRestricted, HaRestricted):
        raise
    except ValueError as e:
        # Only the service's own checks raise ValueError (provider failures become HsmError)
        logger.warning(f"HSM key generation validation error: {e}")
        return error_response(str(e), 400)
    except (HsmKeyExistsError, LockBusyError) as e:
        return error_response(str(e), 409)
    except HsmError as e:
        logger.error(f"HSM key generation error: {e}")
        return error_response('HSM key generation error', 500)
    except Exception as e:
        logger.exception(f"Failed to generate HSM key: {label}")
        return error_response('Failed to generate key', 500)


@bp.route('/api/v2/hsm/keys/<int:key_id>', methods=['GET'])
@require_auth(['read:hsm'])
def get_key(key_id):
    """Get HSM key details"""
    key = HsmService.get_key(key_id)
    
    if not key:
        return error_response('Key not found', 404)
    
    return success_response(data=key.to_dict())


@bp.route('/api/v2/hsm/keys/<int:key_id>', methods=['DELETE'])
@require_auth(['delete:hsm'])
def delete_key(key_id):
    """Delete a key from the HSM"""
    key = HsmService.get_key(key_id)
    if not key:
        return error_response('Key not found', 404)
    
    label = key.label
    provider_name = key.provider.name

    held = key_binding.holders(key_id=key_id)
    if held:
        return error_response(f"Cannot delete key: it backs the {key_binding.summary(held)}", 409)

    try:
        HsmService.delete_key(key_id)

        user_id, username = _audit_user()
        AuditService.log_action(
            action='hsm_key_deleted',
            resource_type='hsm_key',
            resource_id=key_id,
            resource_name=label,
            details=f'Deleted HSM key: {label} from {provider_name}',
            success=True,
            user_id=user_id,
            username=username,
        )

        return no_content_response()

    except HsmError as e:
        logger.error(f"HSM key deletion error: {e}")
        return error_response('HSM key deletion error', 500)
    except Exception as e:
        logger.exception(f"Failed to delete HSM key: {key_id}")
        return error_response('Failed to delete key', 500)


@bp.route('/api/v2/hsm/keys/<int:key_id>/public', methods=['GET'])
@require_auth(['read:hsm'])
def get_public_key(key_id):
    """Get public key in PEM format (for asymmetric keys only)"""
    key = HsmService.get_key(key_id)
    if not key:
        return error_response('Key not found', 404)
    
    if key.key_type != 'asymmetric':
        return error_response('Public key only available for asymmetric keys', 400)
    
    try:
        pem = HsmService.get_public_key(key_id)
        return success_response(data={'pem': pem})
        
    except HsmError as e:
        logger.error(f"HSM public key error: {e}")
        return error_response('Failed to retrieve public key', 500)
    except Exception as e:
        logger.exception(f"Failed to get public key: {key_id}")
        return error_response('Failed to get public key', 500)


def _refused_sign(key, message):
    """409 for the key of an authority, audited as every refused signature of the route."""
    user_id, username = _audit_user()
    AuditService.log_action(action='hsm_key_used_sign', resource_type='hsm_key', resource_id=key.id,
                            resource_name=key.label, details=f'Sign refused: {message}', success=False,
                            user_id=user_id, username=username)
    return error_response(message, 409)


@bp.route('/api/v2/hsm/keys/<int:key_id>/sign', methods=['POST'])
@require_auth(['write:hsm'])
def sign_data(key_id):
    """
    Sign data using HSM key
    
    Body:
        data: Base64-encoded data to sign
        algorithm: Signature algorithm (optional, uses default for key type)
    """
    key = HsmService.get_key(key_id)
    if not key:
        return error_response('Key not found', 404)
    
    if key.purpose not in ('signing', 'all'):
        return error_response('This key is not authorized for signing', 400)
    # An authority's key signs through it, where a CA in the CA/Browser Forum mode checks first
    held = key_binding.token_key_holders(key)
    if held:
        return _refused_sign(key, f"Cannot sign with this key: it backs the {key_binding.summary(held)}")

    data = request.get_json()
    if not data:
        return error_response('Request body required', 400)
    
    data_b64 = data.get('data')
    algorithm = data.get('algorithm')
    
    if not data_b64:
        return error_response('Data is required (base64-encoded)', 400)

    if not isinstance(data_b64, str):
        return error_response('Data must be a base64-encoded string', 400)

    # Cheap pre-decode size guard: base64 expands ~4/3, so reject anything
    # whose decoded form would exceed MAX_SIGN_INPUT_BYTES before we hand it
    # to the HSM driver.
    if len(data_b64) > MAX_SIGN_INPUT_BYTES * 2:
        return error_response(
            f'Data too large (max {MAX_SIGN_INPUT_BYTES} bytes after base64 decode)',
            413,
        )

    try:
        import base64
        data_bytes = base64.b64decode(data_b64, validate=True)
    except Exception:
        return error_response('Invalid base64 data', 400)

    if len(data_bytes) > MAX_SIGN_INPUT_BYTES:
        return error_response(
            f'Data too large (max {MAX_SIGN_INPUT_BYTES} bytes)',
            413,
        )

    user_id, username = _audit_user()
    try:
        signature = HsmService.sign(key_id, data_bytes, algorithm)

        import base64
        signature_b64 = base64.b64encode(signature).decode('ascii')

        AuditService.log_action(
            action='hsm_key_used_sign',
            resource_type='hsm_key',
            resource_id=key_id,
            resource_name=key.label,
            details=f'Signed {len(data_bytes)} bytes with {key.label}',
            success=True,
            user_id=user_id,
            username=username,
        )

        return success_response(data={'signature': signature_b64})

    except FipsRestricted as e:
        # Audited like any failed signature; the app handler answers 400 with the FIPS problem type
        AuditService.log_action(
            action='hsm_key_used_sign',
            resource_type='hsm_key',
            resource_id=key_id,
            resource_name=key.label,
            details=f'Sign refused: {e}',
            success=False,
            user_id=user_id,
            username=username,
        )
        raise
    except key_binding.HsmKeyBound as e:  # bound since the check above
        return _refused_sign(key, str(e))
    except HsmError as e:
        logger.error(f"HSM signing error: {e}")
        AuditService.log_action(
            action='hsm_key_used_sign',
            resource_type='hsm_key',
            resource_id=key_id,
            resource_name=key.label,
            details=f'Sign failed: {e}',
            success=False,
            user_id=user_id,
            username=username,
        )
        return error_response('HSM signing operation failed', 500)
    except Exception as e:
        logger.exception(f"Failed to sign with HSM key: {key_id}")
        AuditService.log_action(
            action='hsm_key_used_sign',
            resource_type='hsm_key',
            resource_id=key_id,
            resource_name=key.label,
            details=f'Sign failed: {e}',
            success=False,
            user_id=user_id,
            username=username,
        )
        return error_response('Failed to sign data', 500)


# =============================================================================
# PROVIDER INFO
# =============================================================================

@bp.route('/api/v2/hsm/provider-types', methods=['GET'])
@require_auth(['read:hsm'])
def get_provider_types():
    """Get available HSM provider types and their configuration schemas"""
    
    available = HsmService.get_available_providers()
    
    types = [
        {
            'type': 'pkcs11',
            'label': 'PKCS#11 (Local HSM)',
            'description': 'PKCS#11 compatible HSM including SoftHSM, Thales, nCipher',
            'available': 'pkcs11' in available,
            'config_schema': {
                'module_path': {'type': 'string', 'required': True, 'description': 'Path to PKCS#11 library'},
                'token_label': {'type': 'string', 'required': True, 'description': 'Token label'},
                'user_pin': {'type': 'password', 'required': True, 'description': 'User PIN'},
                'slot_index': {'type': 'number', 'required': False, 'description': 'Slot index (default: 0)'}
            }
        },
        {
            'type': 'aws-cloudhsm',
            'label': 'AWS CloudHSM',
            'description': 'AWS CloudHSM via PKCS#11 library',
            'available': 'pkcs11' in available,  # Uses PKCS#11
            'config_schema': {
                'module_path': {'type': 'string', 'required': True, 'description': 'Path to CloudHSM PKCS#11 library'},
                'token_label': {'type': 'string', 'required': True, 'description': 'Token label'},
                'hsm_user': {'type': 'string', 'required': True, 'description': 'HSM crypto user name'},
                'hsm_password': {'type': 'password', 'required': True, 'description': 'HSM user password'},
                'cluster_id': {'type': 'string', 'required': False, 'description': 'CloudHSM cluster ID'}
            }
        },
        {
            'type': 'azure-keyvault',
            'label': 'Azure Key Vault',
            'description': 'Azure Key Vault for cloud key management',
            'available': 'azure-keyvault' in available,
            'config_schema': {
                'vault_url': {'type': 'string', 'required': True, 'description': 'Key Vault URL'},
                'tenant_id': {'type': 'string', 'required': False, 'description': 'Azure AD tenant ID (empty: managed identity)'},
                'client_id': {'type': 'string', 'required': False, 'description': 'Application client ID (empty: managed identity)'},
                'client_secret': {'type': 'password', 'required': False, 'description': 'Application client secret (empty: managed identity)'},
                'use_managed_identity': {'type': 'boolean', 'required': False, 'description': 'Use managed identity instead of client credentials'}
            }
        },
        {
            'type': 'google-kms',
            'label': 'Google Cloud KMS',
            'description': 'Google Cloud Key Management Service',
            'available': 'google-kms' in available,
            'config_schema': {
                'project_id': {'type': 'string', 'required': True, 'description': 'GCP project ID'},
                'location': {'type': 'string', 'required': True, 'description': 'Key ring location (e.g., us-east1)'},
                'key_ring': {'type': 'string', 'required': True, 'description': 'Key ring name'},
                'service_account_json': {'type': 'textarea', 'required': False, 'description': 'Service account JSON key (empty: default credentials)'}
            }
        },
        {
            'type': 'openbao',
            'label': 'OpenBao / Vault Transit',
            'description': 'OpenBao or HashiCorp Vault Transit Secrets Engine',
            'available': 'openbao' in available,
            'config_schema': {
                'url': {'type': 'string', 'required': True, 'description': 'Server URL (e.g., https://openbao:8200)'},
                'token': {'type': 'password', 'required': True, 'description': 'Authentication token'},
                'mount_path': {'type': 'string', 'required': False, 'description': 'Transit engine mount path (default: transit)'},
                'namespace': {'type': 'string', 'required': False, 'description': 'Namespace (optional)'},
                'tls_skip_verify': {'type': 'boolean', 'required': False, 'description': 'Skip TLS certificate verification'}
            }
        }
    ]
    
    return success_response(data=types)


@bp.route('/api/v2/hsm/dependencies', methods=['GET'])
@require_auth(['read:hsm'])
def get_dependencies_status():
    """
    Get HSM dependencies installation status
    
    Returns status for each provider type:
    - installed: True if Python packages are installed
    - packages: List of required pip packages
    - install_command: Command to install the packages
    """
    
    dependencies = []
    
    # Check PKCS#11
    try:
        import pkcs11
        pkcs11_installed = True
    except ImportError:
        pkcs11_installed = False
    
    dependencies.append({
        'provider': 'pkcs11',
        'label': 'PKCS#11 (SoftHSM, Thales, nCipher, AWS CloudHSM)',
        'installed': pkcs11_installed,
        'packages': ['python-pkcs11>=0.9.5'],
        'install_command': 'pip install python-pkcs11',
        'system_packages': {
            'debian': 'apt install softhsm2',
            'rhel': 'dnf install softhsm'
        }
    })
    
    # Check Azure
    try:
        from azure.keyvault.keys import KeyClient
        from azure.identity import DefaultAzureCredential
        azure_installed = True
    except ImportError:
        azure_installed = False
    
    dependencies.append({
        'provider': 'azure-keyvault',
        'label': 'Azure Key Vault',
        'installed': azure_installed,
        'packages': ['azure-keyvault-keys>=4.12.0', 'azure-identity>=1.27'],
        'install_command': 'pip install azure-keyvault-keys azure-identity'
    })
    
    # Check GCP
    try:
        from google.cloud import kms_v1
        gcp_installed = True
    except ImportError:
        gcp_installed = False
    
    dependencies.append({
        'provider': 'google-kms',
        'label': 'Google Cloud KMS',
        'installed': gcp_installed,
        'packages': ['google-cloud-kms>=3.11.0'],
        'install_command': 'pip install google-cloud-kms'
    })
    
    # OpenBao / Vault — uses requests (always available)
    dependencies.append({
        'provider': 'openbao',
        'label': 'OpenBao / Vault Transit',
        'installed': True,
        'packages': ['requests (built-in)'],
        'install_command': 'No additional packages required'
    })
    
    return success_response(data={
        'dependencies': dependencies,
        'install_script': '/opt/ucm/backend/scripts/install_hsm_deps.py'
    })


@bp.route('/api/v2/hsm/dependencies/install', methods=['POST'])
@require_auth(['admin:system'])
def install_dependencies():
    """
    Install HSM dependencies (requires admin).

    DISABLED BY DEFAULT. Runtime ``pip install`` against the live
    deployment is intentionally gated for several reasons:

      * On DEB / RPM installs the ``/opt/ucm/venv`` (or system Python)
        site-packages may be owned by root or read-only; a half-failed
        install corrupts the running interpreter.
      * Docker images should bake dependencies at build time; a runtime
        ``pip install`` is lost on the next container restart.
      * Reaching out to PyPI from the production host expands the
        attack surface (DNS, TLS, and now an unpinned upstream feed)
        without a corresponding hash check.
      * Even though ``provider`` is whitelisted to (pkcs11, azure, gcp,
        all), an admin-credential compromise should not also grant
        arbitrary package installation on the host.

    Operators who genuinely want the in-app installer can opt in:

        UCM_ALLOW_RUNTIME_PIP=1 systemctl restart ucm

    The recommended path is still the system package or a one-shot
    ``/opt/ucm/venv/bin/pip install`` from a shell.
    """
    import os
    import subprocess
    import sys

    if os.environ.get('UCM_ALLOW_RUNTIME_PIP', '').strip() not in ('1', 'true', 'yes'):
        return error_response(
            'Runtime pip install is disabled. Install HSM dependencies '
            'via your system package manager (apt/dnf) or run '
            '`/opt/ucm/venv/bin/pip install <pkgs>` manually. To allow '
            'in-app installation set UCM_ALLOW_RUNTIME_PIP=1 and '
            'restart UCM.',
            403,
        )

    data = request.get_json() or {}
    provider = data.get('provider', '').lower()
    
    if not provider:
        return error_response('Provider type required (pkcs11, azure, gcp, all)', 400)
    
    packages_map = {
        'pkcs11': ['python-pkcs11'],
        'azure': ['azure-keyvault-keys', 'azure-identity'],
        'gcp': ['google-cloud-kms'],
    }
    
    if provider == 'all':
        packages = []
        for pkgs in packages_map.values():
            packages.extend(pkgs)
    elif provider in packages_map:
        packages = packages_map[provider]
    else:
        return error_response(f'Unknown provider: {provider}. Use: pkcs11, azure, gcp, all', 400)
    
    try:
        # Run pip install
        result = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', '--quiet'] + packages,
            capture_output=True,
            text=True,
            timeout=120
        )
        
        if result.returncode == 0:
            # Log the action
            AuditService.log_action(
                action='hsm_dependencies_install',
                resource_type='hsm',
                resource_id=provider,
                details=f"Installed packages: {', '.join(packages)}",
                user_id=g.current_user.id if hasattr(g, 'current_user') else None
            )
            
            return success_response(
                message=f'Successfully installed {provider} dependencies',
                data={'packages': packages}
            )
        else:
            return error_response(
                'HSM dependency installation failed',
                500
            )
            
    except subprocess.TimeoutExpired:
        return error_response('Installation timed out', 504)
    except Exception as e:
        logger.exception(f"Failed to install HSM dependencies: {e}")
        return error_response('HSM dependency installation failed', 500)

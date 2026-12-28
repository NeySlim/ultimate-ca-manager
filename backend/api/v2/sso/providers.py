from . import bp, VALID_ROLES, logger
from flask import g, request
from auth.unified import has_permission, require_auth
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from models import Certificate, db, UserSSOIdentity
from models.sso import SAMLMessageId, SSOProvider, SSOSession, SSOSignInTest
from services.audit_service import AuditService
import json
from .helpers import _encrypt_ldap_password, _parse_json_field, _parse_group_list, validate_role_mapping
from .connection_tests import _test_ldap_connection, _test_oauth2_connection, _test_saml_connection
from utils.ssrf_protection import validate_url_not_cloud_metadata
from utils.secret_target import MASKS, keeps_saved_secret, retarget_error
from services.oidc_id_token import clear_oidc_cache, has_tenants, normalize_tenants, provider_tenants, OIDCValidationError
from utils.dn_parse import parse_dn
from utils.kept_keys import refuse_kept_key
from utils.request_fields import (
    BOOL, CHECKED, OBJECT, TEXTS, Body, Field, accepts, nullable, number, one_of, text, whole_number)
from . import saml_sp


def _mapping_fits(value):
    """An object, or its JSON text; null or an empty text for none."""
    if isinstance(value, str) and value:
        try:
            value = json.loads(value)
        except ValueError:
            return False
    return value in (None, '') or isinstance(value, dict)


_TEXT = nullable(text())
_SECRET = nullable(text(secret=True))
# A bundle was read back as a boolean once: taken, and changes nothing
_BUNDLE = one_of(_TEXT, BOOL)
# The fields of the three types together, as the form sends them; those of another type have no effect.
# CHECKED: judged by the route, with a message of its own
_PROVIDER_FIELDS = {
    **{name: CHECKED for name in ('name', 'provider_type', 'default_role', 'role_mapping', 'saml_name_id_format',
                                  'oauth2_tenants', 'oauth2_role_tenants', 'ldap_group_base_dn')},
    **{name: BOOL for name in (
        'enabled', 'is_default', 'auto_create_users', 'auto_update_users', 'sync_role_on_login', 'enforce_2fa',
        'saml_sign_requests', 'saml_allow_idp_initiated', 'saml_verify_ssl', 'oauth2_verify_ssl', 'id_token_verify',
        'ldap_use_ssl', 'ldap_start_tls', 'ldap_verify_ssl', 'ldap_nested_groups')},
    **{name: _TEXT for name in (
        'display_name', 'icon', 'saml_metadata_url', 'saml_entity_id', 'saml_sso_url', 'saml_slo_url',
        'saml_certificate', 'oauth2_client_id', 'oauth2_auth_url', 'oauth2_token_url', 'oauth2_userinfo_url',
        'oauth2_issuer', 'oauth2_jwks_uri', 'ldap_server', 'ldap_bind_dn', 'ldap_base_dn', 'ldap_user_filter',
        'ldap_group_filter', 'ldap_group_member_attr', 'ldap_username_attr', 'ldap_email_attr', 'ldap_fullname_attr',
        'ldap_uid_attr', 'account_status_attr')},
    'saml_ca_bundle': _BUNDLE, 'oauth2_ca_bundle': _BUNDLE, 'ldap_ca_bundle': _BUNDLE,
    'oauth2_client_secret': _SECRET, 'ldap_bind_password': _SECRET,
    'saml_sp_cert_source': one_of(_TEXT, number(1)),
    'oauth2_scopes': one_of(TEXTS, _TEXT),
    'ldap_port': nullable(number(1, 65535)),
    'ldap_required_groups': one_of(TEXTS, OBJECT, _TEXT),
    'attribute_mapping': Field('an object, or its JSON text', _mapping_fits),
}
_PROVIDER_BODY = Body(_PROVIDER_FIELDS, read_only=('id', 'created_at', 'updated_at', 'last_used_at'))

# SSO provider URL fields that the backend will dereference (metadata fetch,
# token exchange, userinfo). Cloud metadata endpoints and loopback are blocked
# to prevent credential exfiltration / probing UCM's own internals; LAN/RFC1918
# remains allowed since on-prem IdP deployments are the norm.
_SSO_OUTBOUND_URL_FIELDS = (
    'saml_metadata_url',
    'oauth2_auth_url',
    'oauth2_token_url',
    'oauth2_userinfo_url',
    'oauth2_issuer',
    'oauth2_jwks_uri',
)


def _validate_sso_outbound_urls(data):
    """Return an error_response if any outbound URL field is forbidden, else None."""
    for field in _SSO_OUTBOUND_URL_FIELDS:
        value = data.get(field)
        if not value:
            continue
        # The Entra preset leaves {tenant} for the administrator to fill in
        if isinstance(value, str) and '{tenant}' in value:
            return error_response(
                f"{field}: replace {{tenant}} with the directory (tenant) ID", 400)
        try:
            validate_url_not_cloud_metadata(value)
        except ValueError as e:
            return error_response(f"{field}: {e}", 400)
    return None

# ============ Provider Management ============

@bp.route('/api/v2/sso/providers', methods=['GET'])
@require_auth(['read:sso'])
def list_providers():
    """List all SSO providers"""
    providers = SSOProvider.query.all()
    return success_response(data=[p.to_dict() for p in providers])


@bp.route('/api/v2/sso/providers/<int:provider_id>', methods=['GET'])
@require_auth(['read:sso'])
def get_provider(provider_id):
    """Get SSO provider details"""
    provider = db.get_or_404(SSOProvider, provider_id)
    include_secrets = request.args.get('include_secrets') == 'true'
    if include_secrets and not has_permission('admin:system', g.permissions):
        return error_response('Secrets available to administrators only', 403)
    return success_response(data=provider.to_dict(include_secrets=include_secrets))


def _name_id_format(value):
    """Stored NameID format: None for unspecified, ValueError when not a standard user format."""
    value = (value or '').strip() or None
    if value is not None and value not in saml_sp.NAMEID_FORMATS:
        raise ValueError('Unsupported SAML NameID format')
    return None if value == saml_sp.NAMEID_UNSPECIFIED else value


def _sp_signing_error(provider):
    """Refusal message when the provider signs requests with an unusable SP key, else None."""
    if provider.provider_type != 'saml' or not provider.saml_sign_requests:
        return None
    try:
        saml_sp.load_sp_credentials(provider, with_key=True)
    except ValueError as e:
        return f"Cannot sign SAML requests: {e}"
    except Exception as e:
        logger.warning(f"SAML SP key for provider {provider.name} cannot be loaded: {e}")
        return "Cannot sign SAML requests: the SP certificate or its private key cannot be loaded"
    return None


def _kept_sp_certificate(data):
    """403 when the payload names, as SAML SP certificate, one whose key never leaves UCM."""
    source = data.get('saml_sp_cert_source')
    if source in (None, '', 'https'):
        return None
    try:
        row = db.session.get(Certificate, int(source))
    except (TypeError, ValueError):
        return None
    return refuse_kept_key(row) if row is not None else None


_DEFAULT_SCOPES = ('openid', 'profile', 'email')


def _scopes(value):
    """Stored scopes: a JSON array, from a list or from text separated by blanks; null for the default ones."""
    if value is None:
        value = _DEFAULT_SCOPES
    return json.dumps(value.split() if isinstance(value, str) else list(value))


def _attribute_mapping(value):
    """Stored attribute mapping: a JSON object, ``{}`` for none."""
    return json.dumps((json.loads(value) if isinstance(value, str) and value else value) or {})


def _group_base_dn(value):
    """Stored LDAP group search base: None when empty, ValueError when not a DN."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        raise ValueError('ldap_group_base_dn must be a distinguished name')
    try:
        parse_dn(value)
    except ValueError:
        raise ValueError('ldap_group_base_dn is not a valid distinguished name') from None
    return value.strip()


def _default_role(value):
    """Stored default role: a base role, or None (unmapped users refused). ValueError otherwise."""
    if value in (None, ''):
        return None
    if value not in VALID_ROLES:
        raise ValueError(f"Invalid default_role '{value}'. Must be one of: "
                         f"{', '.join(sorted(VALID_ROLES))}, or empty to refuse unmapped users")
    return value


def _tenants(value):
    """Stored accepted tenants: a JSON array of GUIDs, None for none. ValueError otherwise."""
    tenants = normalize_tenants(value)
    return json.dumps(tenants) if tenants else None


def _tenants_error(provider):
    """Why the accepted tenants of ``provider`` cannot be used as configured, else None."""
    if provider.provider_type != 'oauth2' or not has_tenants(provider):
        return None
    if provider.id_token_verify is False:
        return 'Accepted tenants require ID token verification'
    if not (provider.oauth2_issuer or '').strip():
        return 'Accepted tenants need the OIDC issuer of a multi-tenant authority (organizations or common)'
    return None


def _role_tenants_error(provider):
    """Why ``oauth2_role_tenants`` is not a subset of the accepted tenants, else None."""
    honoured = json.loads(provider.oauth2_role_tenants) if provider.oauth2_role_tenants else []
    if not honoured:
        return None
    try:
        accepted = provider_tenants(provider)
    except OIDCValidationError:
        accepted = ()
    outside = [t for t in honoured if t not in accepted]
    if outside:
        return (f'Role tenant {outside[0]} is not an accepted tenant: the roles of a tenant are '
                'honoured only among the accepted tenants')
    return None


def _blank_name(name) -> bool:
    """A provider is named by non-blank text: what a restore of its own backup expects."""
    return not isinstance(name, str) or not name.strip()


def _taken(data):
    """The answer to a creation whose name or type a provider already holds, else None."""
    if SSOProvider.query.filter_by(name=data['name']).first():
        return error_response("Provider name already exists", 400)
    if SSOProvider.query.filter_by(provider_type=data['provider_type']).first():
        return error_response(f"A {data['provider_type'].upper()} provider already exists. "
                              "Only one provider per type is allowed.", 400)
    return None


@bp.route('/api/v2/sso/providers', methods=['POST'])
@require_auth(['write:sso'])
@accepts(_PROVIDER_BODY)
def create_provider():
    """Create new SSO provider"""
    data = request.get_json()

    if _blank_name(data.get('name')):
        return error_response("Provider name is required", 400)
    if not data.get('provider_type'):
        return error_response("Provider type is required", 400)
    if data['provider_type'] not in SSOProvider.TYPES:
        return error_response("Invalid provider type. Must be: saml, oauth2, ldap", 400)
    kept = _kept_sp_certificate(data)
    if kept:
        return kept

    # Check name uniqueness
    if SSOProvider.query.filter_by(name=data['name']).first():
        return error_response("Provider name already exists", 400)

    # Enforce 1 provider per type (uq_pro_sso_providers_provider_type holds it against a race)
    if SSOProvider.query.filter_by(provider_type=data['provider_type']).first():
        return _taken(data)

    # SSRF guard on URLs the backend will dereference
    err = _validate_sso_outbound_urls(data)
    if err:
        return err
    try:
        default_role = _default_role(data.get('default_role', 'viewer'))
    except ValueError as e:
        return error_response(str(e), 400)

    provider = SSOProvider(
        name=data['name'],
        provider_type=data['provider_type'],
        display_name=data.get('display_name'),
        icon=data.get('icon'),
        enabled=data.get('enabled', False),
        is_default=data.get('is_default', False),
        default_role=default_role,
        auto_create_users=data.get('auto_create_users', True),
        auto_update_users=data.get('auto_update_users', True),
        sync_role_on_login=data.get('sync_role_on_login', False),
        enforce_2fa=data.get('enforce_2fa', False),
    )

    # If setting as default, clear other providers
    if provider.is_default:
        SSOProvider.query.filter(SSOProvider.id != provider.id).update({'is_default': False})

    # Type-specific fields
    if data['provider_type'] == 'saml':
        provider.saml_metadata_url = data.get('saml_metadata_url')
        provider.saml_entity_id = data.get('saml_entity_id')
        provider.saml_sso_url = data.get('saml_sso_url')
        provider.saml_slo_url = data.get('saml_slo_url')
        provider.saml_certificate = data.get('saml_certificate')
        provider.saml_sign_requests = data.get('saml_sign_requests', False)
        provider.saml_sp_cert_source = data.get('saml_sp_cert_source', 'https')
        provider.saml_verify_ssl = data.get('saml_verify_ssl', True)
        provider.saml_allow_idp_initiated = data.get('saml_allow_idp_initiated', False)
        try:
            provider.saml_name_id_format = _name_id_format(data.get('saml_name_id_format'))
        except ValueError as e:
            db.session.rollback()
            return error_response(str(e), 400)
        ca = data.get('saml_ca_bundle')
        provider.saml_ca_bundle = ca if isinstance(ca, str) and ca.strip() else None

    elif data['provider_type'] == 'oauth2':
        provider.oauth2_client_id = data.get('oauth2_client_id')
        provider.oauth2_client_secret = data.get('oauth2_client_secret')
        provider.oauth2_auth_url = data.get('oauth2_auth_url')
        provider.oauth2_token_url = data.get('oauth2_token_url')
        provider.oauth2_userinfo_url = data.get('oauth2_userinfo_url')
        provider.oauth2_scopes = _scopes(data.get('oauth2_scopes'))
        provider.oauth2_issuer = data.get('oauth2_issuer')
        provider.oauth2_jwks_uri = data.get('oauth2_jwks_uri')
        # Verification is fail-closed unless an administrator explicitly opts out.
        provider.id_token_verify = data.get('id_token_verify', True)
        try:
            provider.oauth2_tenants = _tenants(data.get('oauth2_tenants'))
            provider.oauth2_role_tenants = _tenants(data.get('oauth2_role_tenants'))
        except ValueError as e:
            db.session.rollback()
            return error_response(str(e), 400)
        provider.oauth2_verify_ssl = data.get('oauth2_verify_ssl', True)
        ca = data.get('oauth2_ca_bundle')
        provider.oauth2_ca_bundle = ca if isinstance(ca, str) and ca.strip() else None

    elif data['provider_type'] == 'ldap':
        provider.ldap_server = data.get('ldap_server')
        provider.ldap_port = whole_number(data.get('ldap_port', 389))
        provider.ldap_use_ssl = data.get('ldap_use_ssl', False)
        # RFC 4513 §6.3.3: no clear text password by default, so StartTLS unless LDAPS.
        provider.ldap_start_tls = data.get('ldap_start_tls', not provider.ldap_use_ssl)
        provider.ldap_verify_ssl = data.get('ldap_verify_ssl', True)
        ca = data.get('ldap_ca_bundle')
        provider.ldap_ca_bundle = ca if isinstance(ca, str) and ca.strip() else None
        provider.ldap_bind_dn = data.get('ldap_bind_dn')
        provider.ldap_bind_password = _encrypt_ldap_password(data.get('ldap_bind_password'))
        provider.ldap_base_dn = data.get('ldap_base_dn')
        provider.ldap_user_filter = data.get('ldap_user_filter', '(uid={username})')
        provider.ldap_group_filter = data.get('ldap_group_filter')
        provider.ldap_group_member_attr = data.get('ldap_group_member_attr', 'member')
        provider.ldap_nested_groups = data.get('ldap_nested_groups', False)
        try:
            provider.ldap_group_base_dn = _group_base_dn(data.get('ldap_group_base_dn'))
        except ValueError as e:
            db.session.rollback()
            return error_response(str(e), 400)
        provider.ldap_username_attr = data.get('ldap_username_attr', 'uid')
        provider.ldap_email_attr = data.get('ldap_email_attr', 'mail')
        provider.ldap_fullname_attr = data.get('ldap_fullname_attr', 'cn')
        provider.ldap_uid_attr = data.get('ldap_uid_attr') or None
        required = _parse_group_list(data.get('ldap_required_groups'))
        provider.ldap_required_groups = json.dumps(required) if required else None
        provider.account_status_attr = data.get('account_status_attr')

    # JSON fields - normalize to ensure clean JSON string storage
    if data.get('attribute_mapping'):
        provider.attribute_mapping = _attribute_mapping(data['attribute_mapping'])
    if data.get('role_mapping'):
        val, role_error = validate_role_mapping(data['role_mapping'], provider.provider_type)
        if role_error:
            db.session.rollback()
            return error_response(role_error, 400)
        provider.role_mapping = json.dumps(val)

    signing_error = (_sp_signing_error(provider) or _tenants_error(provider)
                     or (_role_tenants_error(provider) if provider.provider_type == 'oauth2' else None))
    if signing_error:
        db.session.rollback()
        return error_response(signing_error, 400)

    db.session.add(provider)
    ok, _err = safe_commit(logger, "Failed to create SSO provider", on_conflict=lambda: _taken(data))
    if not ok:
        return _err
    clear_oidc_cache()

    AuditService.log_action(
        action='sso_provider_created',
        resource_type='sso_provider',
        resource_id=provider.id,
        resource_name=provider.name,
        details=f"Type: {provider.provider_type}",
        success=True,
    )

    return success_response(data=provider.to_dict(), message="SSO provider created")


_SSO_SECRET_TARGETS = {
    'oauth2': ('oauth2_client_secret', ('oauth2_client_id', 'oauth2_auth_url', 'oauth2_token_url',
                                        'oauth2_userinfo_url', 'oauth2_issuer', 'oauth2_jwks_uri',
                                        'oauth2_verify_ssl', 'oauth2_ca_bundle')),
    'ldap': ('ldap_bind_password', ('ldap_server', 'ldap_port', 'ldap_use_ssl', 'ldap_start_tls',
                                    'ldap_bind_dn', 'ldap_verify_ssl', 'ldap_ca_bundle')),
}


def _sso_retarget_error(provider, data):
    """The saved client secret or bind password stays with its saved server."""
    secret_key, targets = _SSO_SECRET_TARGETS.get(provider.provider_type, (None, ()))
    if not secret_key or not isinstance(data, dict):
        return None
    current = {k: getattr(provider, k) for k in targets}
    # Read back as the form shows them, so an unchanged form compares equal
    for k in current:
        if k.endswith('_verify_ssl'):
            current[k] = current[k] is not False
        elif k.endswith('_use_ssl') or k == 'ldap_start_tls':
            current[k] = bool(current[k])
    if 'ldap_port' in current:
        current['ldap_port'] = current['ldap_port'] or 389
    # to_dict sends ca_bundle back as a boolean, which the update ignores
    requested = {k: v for k, v in data.items()
                 if not (k.endswith('_ca_bundle') and not isinstance(v, str))}
    # The stored token: a secret this node cannot open is kept all the same
    return retarget_error(current, requested,
                          keeps_saved_secret(data, secret_key, getattr(provider, '_' + secret_key)))


@bp.route('/api/v2/sso/providers/<int:provider_id>', methods=['PUT'])
@bp.route('/api/v2/sso/providers/<string:provider_type_name>', methods=['PUT'])
@require_auth(['write:sso'])
@accepts(_PROVIDER_BODY)
def update_provider(provider_id=None, provider_type_name=None):
    """Update SSO provider by ID or by type name (for single-provider types)"""
    if provider_id:
        provider = db.get_or_404(SSOProvider, provider_id)
    elif provider_type_name:
        # Find provider by type (for backward compatibility / simple configs)
        provider = SSOProvider.query.filter_by(provider_type=provider_type_name).order_by(SSOProvider.id).first()
        if not provider:
            return error_response(f"No provider found with type: {provider_type_name}", 404)
        provider_id = provider.id
    else:
        return error_response("Provider ID or type required", 400)

    data = request.get_json()

    # SSRF guard on URLs the backend will dereference
    err = (_validate_sso_outbound_urls(data) or _sso_retarget_error(provider, data)
           or _kept_sp_certificate(data))
    if err:
        return err

    try:
        default_role = _default_role(data.get('default_role'))
    except ValueError as e:
        return error_response(str(e), 400)

    # Update common fields
    if 'name' in data:
        if _blank_name(data['name']):
            return error_response("Provider name is required", 400)
        # Check uniqueness
        existing = SSOProvider.query.filter_by(name=data['name']).first()
        if existing and existing.id != provider_id:
            return error_response("Provider name already exists", 400)
        provider.name = data['name']

    if 'display_name' in data:
        provider.display_name = data['display_name']
    if 'icon' in data:
        provider.icon = data['icon']
    if 'enabled' in data:
        provider.enabled = data['enabled']
    if 'is_default' in data:
        provider.is_default = data['is_default']
        if provider.is_default:
            SSOProvider.query.filter(SSOProvider.id != provider.id).update({'is_default': False})
    if 'default_role' in data:
        provider.default_role = default_role
    if 'auto_create_users' in data:
        provider.auto_create_users = data['auto_create_users']
    if 'auto_update_users' in data:
        provider.auto_update_users = data['auto_update_users']
    if 'sync_role_on_login' in data:
        provider.sync_role_on_login = data['sync_role_on_login']
    if 'enforce_2fa' in data:
        provider.enforce_2fa = data['enforce_2fa']

    # Type-specific fields
    if provider.provider_type == 'saml':
        for field in ['saml_metadata_url', 'saml_entity_id', 'saml_sso_url', 'saml_slo_url',
                      'saml_certificate', 'saml_sign_requests', 'saml_sp_cert_source',
                      'saml_verify_ssl']:
            if field in data:
                setattr(provider, field, data[field])
        if 'saml_allow_idp_initiated' in data:
            provider.saml_allow_idp_initiated = data['saml_allow_idp_initiated']
        if 'saml_name_id_format' in data:
            try:
                provider.saml_name_id_format = _name_id_format(data['saml_name_id_format'])
            except ValueError as e:
                db.session.rollback()
                return error_response(str(e), 400)
        # ca_bundle: only update if string PEM content (ignore bool from to_dict round-trip)
        if 'saml_ca_bundle' in data and isinstance(data['saml_ca_bundle'], str):
            provider.saml_ca_bundle = data['saml_ca_bundle'] or None

    elif provider.provider_type == 'oauth2':
        for field in ['oauth2_client_id', 'oauth2_auth_url',
                      'oauth2_token_url', 'oauth2_userinfo_url',
                      'oauth2_issuer', 'oauth2_jwks_uri',
                      'oauth2_verify_ssl']:
            if field in data:
                setattr(provider, field, data[field])
        # ca_bundle: only update if string PEM content (ignore bool from to_dict round-trip)
        if 'oauth2_ca_bundle' in data and isinstance(data['oauth2_ca_bundle'], str):
            provider.oauth2_ca_bundle = data['oauth2_ca_bundle'] or None
        # Only update secret if non-empty (empty = keep existing)
        if data.get('oauth2_client_secret') and data['oauth2_client_secret'] not in MASKS:
            provider.oauth2_client_secret = data['oauth2_client_secret']
        if 'oauth2_scopes' in data:
            provider.oauth2_scopes = _scopes(data['oauth2_scopes'])
        if 'id_token_verify' in data:
            provider.id_token_verify = data['id_token_verify']
        try:
            if 'oauth2_tenants' in data:
                provider.oauth2_tenants = _tenants(data['oauth2_tenants'])
            if 'oauth2_role_tenants' in data:
                provider.oauth2_role_tenants = _tenants(data['oauth2_role_tenants'])
        except ValueError as e:
            db.session.rollback()
            return error_response(str(e), 400)
        tenants_error = _tenants_error(provider) or _role_tenants_error(provider)
        if tenants_error:
            db.session.rollback()
            return error_response(tenants_error, 400)

    elif provider.provider_type == 'ldap':
        for field in ['ldap_server', 'ldap_use_ssl', 'ldap_bind_dn',
                      'ldap_base_dn', 'ldap_user_filter',
                      'ldap_group_filter', 'ldap_group_member_attr', 'ldap_username_attr', 'ldap_email_attr',
                      'ldap_fullname_attr', 'ldap_uid_attr', 'ldap_verify_ssl']:
            if field in data:
                setattr(provider, field, data[field])
        if 'ldap_port' in data:
            provider.ldap_port = whole_number(data['ldap_port'])
        if 'ldap_start_tls' in data:
            provider.ldap_start_tls = data['ldap_start_tls']
        if 'ldap_nested_groups' in data:
            provider.ldap_nested_groups = data['ldap_nested_groups']
        if 'ldap_group_base_dn' in data:
            try:
                provider.ldap_group_base_dn = _group_base_dn(data['ldap_group_base_dn'])
            except ValueError as e:
                db.session.rollback()
                return error_response(str(e), 400)
        # ldap_required_groups: normalize list/CSV string → JSON string (empty = clear)
        if 'ldap_required_groups' in data:
            required = _parse_group_list(data['ldap_required_groups'])
            provider.ldap_required_groups = json.dumps(required) if required else None
        if 'account_status_attr' in data:
            provider.account_status_attr = data['account_status_attr'] or None
        # ca_bundle: only update if string PEM content (ignore bool from to_dict round-trip)
        if 'ldap_ca_bundle' in data and isinstance(data['ldap_ca_bundle'], str):
            provider.ldap_ca_bundle = data['ldap_ca_bundle'] or None
        # Only update password if non-empty (empty = keep existing)
        if data.get('ldap_bind_password') and data['ldap_bind_password'] not in MASKS:
            provider.ldap_bind_password = _encrypt_ldap_password(data['ldap_bind_password'])

    # JSON fields
    if 'attribute_mapping' in data:
        provider.attribute_mapping = _attribute_mapping(data['attribute_mapping'])
    if 'role_mapping' in data:
        val, role_error = validate_role_mapping(data['role_mapping'], provider.provider_type)
        if role_error:
            db.session.rollback()
            return error_response(role_error, 400)
        provider.role_mapping = json.dumps(val)

    if 'saml_sign_requests' in data or 'saml_sp_cert_source' in data:
        signing_error = _sp_signing_error(provider)
        if signing_error:
            db.session.rollback()
            return error_response(signing_error, 400)

    ok, _err = safe_commit(logger, "Failed to update SSO provider")
    if not ok:
        return _err
    clear_oidc_cache()
    AuditService.log_action(
        action='sso_provider_updated',
        resource_type='sso_provider',
        resource_id=provider.id,
        resource_name=provider.name,
        details=f"Updated fields: {', '.join(data.keys())}",
        success=True,
    )
    return success_response(data=provider.to_dict(), message="SSO provider updated")


@bp.route('/api/v2/sso/providers/<int:provider_id>', methods=['DELETE'])
@require_auth(['delete:sso'])
def delete_provider(provider_id):
    """Delete SSO provider"""
    provider = db.get_or_404(SSOProvider, provider_id)
    provider_name = provider.name
    provider_type = provider.provider_type

    # Delete associated sessions first, and its sign-in tests: a later provider may take its id
    SSOSession.query.filter_by(provider_id=provider_id).delete()
    SSOSignInTest.query.filter_by(provider_id=provider_id).delete()
    # Its pending AuthnRequests: a provider that takes its id never answers them (replay rows stay)
    SAMLMessageId.query.filter_by(provider_id=provider_id, kind=SAMLMessageId.KIND_REQUEST).delete()
    # Its attachments become orphans on both backends (SQLite does not apply ON DELETE
    # SET NULL), keeping its IdP so that only a provider recreated for it takes them back.
    UserSSOIdentity.query.filter_by(provider_id=provider_id).update(
        {UserSSOIdentity.provider_id: None, UserSSOIdentity.orphan_of: provider.idp_key()},
        synchronize_session=False)

    db.session.delete(provider)
    ok, _err = safe_commit(logger, "Failed to delete SSO provider")
    if not ok:
        return _err
    clear_oidc_cache()

    AuditService.log_action(
        action='sso_provider_deleted',
        resource_type='sso_provider',
        resource_id=provider_id,
        resource_name=provider_name,
        details=f"Type: {provider_type}",
        success=True,
    )

    return success_response(message="SSO provider deleted")


@bp.route('/api/v2/sso/providers/<int:provider_id>/toggle', methods=['POST'])
@require_auth(['write:sso'])
def toggle_provider(provider_id):
    """Enable/disable SSO provider"""
    provider = db.get_or_404(SSOProvider, provider_id)
    provider.enabled = not provider.enabled
    ok, _err = safe_commit(logger, "Failed to toggle SSO provider")
    if not ok:
        return _err

    status = "enabled" if provider.enabled else "disabled"
    AuditService.log_action(
        action=f'sso_provider_{status}',
        resource_type='sso_provider',
        resource_id=provider.id,
        resource_name=provider.name,
        details=f"Type: {provider.provider_type}",
        success=True,
    )
    return success_response(data=provider.to_dict(), message=f"SSO provider {status}")


@bp.route('/api/v2/sso/providers/<int:provider_id>/test', methods=['POST'])
@require_auth(['write:sso'])
def test_provider(provider_id):
    """Test SSO provider connection"""
    provider = db.get_or_404(SSOProvider, provider_id)

    if provider.provider_type == 'ldap':
        return _test_ldap_connection(provider)
    elif provider.provider_type == 'oauth2':
        return _test_oauth2_connection(provider)
    elif provider.provider_type == 'saml':
        return _test_saml_connection(provider)

    return error_response("Unknown provider type", 400)

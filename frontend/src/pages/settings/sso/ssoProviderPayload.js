/**
 * An SSO provider as the form and the setup assistant hold it (`initialSsoForm`) and as they send
 * it (`ssoPayload`): one module, so both write the same provider.
 */

export const NAMEID_UNSPECIFIED = 'urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified'

// The saved client secret or bind password stays with these fields (as on the server)
export const SSO_SECRET_TARGETS = {
  oauth2: ['oauth2_client_secret', ['oauth2_client_id', 'oauth2_auth_url', 'oauth2_token_url',
    'oauth2_userinfo_url', 'oauth2_issuer', 'oauth2_jwks_uri', 'oauth2_verify_ssl', 'oauth2_ca_bundle']],
  ldap: ['ldap_bind_password', ['ldap_server', 'ldap_port', 'ldap_use_ssl', 'ldap_start_tls',
    'ldap_bind_dn', 'ldap_verify_ssl', 'ldap_ca_bundle']],
}

// Stored as JSON array string in DB — display as comma-separated text
const requiredGroupsToText = (raw) => {
  if (!raw) return ''
  if (Array.isArray(raw)) return raw.join(', ')
  try {
    const parsed = JSON.parse(raw)
    if (Array.isArray(parsed)) return parsed.join(', ')
  } catch { /* legacy plain-text value */ }
  return raw
}

// A stored list one per line; a value the server could not read is shown as it is
const tenantLines = (value) => (Array.isArray(value) ? value.join('\n') : (value || ''))

/** The form's values for `provider` (as GET returns it, secrets masked), or a new one of `type`. */
export function initialSsoForm(provider, type) {
  const providerType = provider?.provider_type || type || 'ldap'
  return {
    name: provider?.name || '',
    display_name: provider?.display_name || '',
    provider_type: providerType,
    enabled: provider?.enabled ?? false,
    is_default: provider?.is_default ?? false,
    // Empty: users no mapping rule matches are refused.
    default_role: provider ? (provider.default_role ?? '') : 'viewer',
    auto_create_users: provider?.auto_create_users ?? true,
    auto_update_users: provider?.auto_update_users ?? true,
    sync_role_on_login: provider?.sync_role_on_login ?? false,
    enforce_2fa: provider?.enforce_2fa ?? false,
    attribute_mapping: provider?.attribute_mapping || {},
    role_mapping: provider?.role_mapping || {},
    // LDAP
    ldap_server: provider?.ldap_server || '',
    ldap_port: provider?.ldap_port || 389,
    ldap_use_ssl: provider?.ldap_use_ssl ?? false,
    // RFC 4513 §6.3.3: a new provider never sends a clear text password by default.
    ldap_start_tls: provider ? (provider.ldap_start_tls ?? false) : true,
    ldap_verify_ssl: provider?.ldap_verify_ssl ?? true,
    ldap_ca_bundle: '',
    ldap_bind_dn: provider?.ldap_bind_dn || '',
    ldap_bind_password: '',
    ldap_base_dn: provider?.ldap_base_dn || '',
    ldap_user_filter: provider?.ldap_user_filter || '(uid={username})',
    ldap_group_filter: provider?.ldap_group_filter || '',
    ldap_group_member_attr: provider?.ldap_group_member_attr || 'member',
    ldap_group_base_dn: provider?.ldap_group_base_dn || '',
    ldap_nested_groups: provider?.ldap_nested_groups === true,
    ldap_username_attr: provider?.ldap_username_attr || 'uid',
    ldap_email_attr: provider?.ldap_email_attr || 'mail',
    ldap_fullname_attr: provider?.ldap_fullname_attr || 'cn',
    ldap_uid_attr: provider?.ldap_uid_attr || '',
    ldap_required_groups: requiredGroupsToText(provider?.ldap_required_groups),
    account_status_attr: provider?.account_status_attr || '',
    // OAuth2
    oauth2_client_id: provider?.oauth2_client_id || '',
    oauth2_client_secret: '',
    oauth2_auth_url: provider?.oauth2_auth_url || '',
    oauth2_token_url: provider?.oauth2_token_url || '',
    oauth2_userinfo_url: provider?.oauth2_userinfo_url || '',
    oauth2_scopes: provider?.oauth2_scopes?.join(' ') || 'openid profile email',
    oauth2_verify_ssl: provider?.oauth2_verify_ssl ?? true,
    oauth2_ca_bundle: '',
    oauth2_issuer: provider?.oauth2_issuer || '',
    oauth2_jwks_uri: provider?.oauth2_jwks_uri || '',
    // Entra multi-tenant: accepted tenant ids, and those whose roles are honoured, one per line
    oauth2_tenants: tenantLines(provider?.oauth2_tenants),
    oauth2_role_tenants: tenantLines(provider?.oauth2_role_tenants),
    id_token_verify: provider?.id_token_verify ?? true,
    // SAML
    saml_metadata_url: provider?.saml_metadata_url || '',
    saml_entity_id: provider?.saml_entity_id || '',
    saml_sso_url: provider?.saml_sso_url || '',
    saml_slo_url: provider?.saml_slo_url || '',
    saml_certificate: provider?.saml_certificate || '',
    saml_sign_requests: provider?.saml_sign_requests ?? false,
    saml_sp_cert_source: provider?.saml_sp_cert_source || 'https',
    saml_allow_idp_initiated: provider?.saml_allow_idp_initiated ?? false,
    saml_name_id_format: provider?.saml_name_id_format || NAMEID_UNSPECIFIED,
    saml_verify_ssl: provider?.saml_verify_ssl ?? true,
    saml_ca_bundle: '',
  }
}

/** The body a save sends: lists for scopes, tenants and required groups; empty bundles and rows left out. */
export function ssoPayload(form) {
  const data = { ...form }
  delete data._directoryType
  if (!data.oauth2_ca_bundle) delete data.oauth2_ca_bundle
  if (!data.saml_ca_bundle) delete data.saml_ca_bundle
  if (!data.ldap_ca_bundle) delete data.ldap_ca_bundle
  if (data.provider_type === 'oauth2') {
    data.oauth2_scopes = (data.oauth2_scopes || '').split(/\s+/).filter(Boolean)
    data.oauth2_tenants = (data.oauth2_tenants || '').split(/[\s,;]+/).filter(Boolean)
    data.oauth2_role_tenants = (data.oauth2_role_tenants || '').split(/[\s,;]+/).filter(Boolean)
  } else {
    delete data.oauth2_tenants
    delete data.oauth2_role_tenants
  }
  if (data.provider_type === 'ldap') {
    const groups = (data.ldap_required_groups || '').split(',').map(s => s.trim()).filter(Boolean)
    data.ldap_required_groups = groups.length ? groups : null
  }
  if (data.attribute_mapping) {
    data.attribute_mapping = Object.fromEntries(Object.entries(data.attribute_mapping).filter(([k, v]) => k && v))
  }
  if (data.role_mapping) {
    data.role_mapping = Object.fromEntries(Object.entries(data.role_mapping).filter(([k, v]) => k && v))
  }
  return data
}

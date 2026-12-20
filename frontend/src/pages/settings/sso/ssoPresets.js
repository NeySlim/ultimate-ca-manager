/**
 * The presets the SSO form and the setup assistant share: OAuth2 providers, LDAP directories,
 * and the Entra URLs composed from a directory (tenant) ID.
 */

// Entra keeps {tenant} in its URLs and issuer for the administrator to replace (the server
// refuses it left in). GitHub is not an OpenID Connect provider: no ID token to verify.
export const OAUTH2_PRESETS = {
  azure: { fields: {
    oauth2_auth_url: 'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize',
    oauth2_token_url: 'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token',
    oauth2_userinfo_url: 'https://graph.microsoft.com/oidc/userinfo',
    oauth2_scopes: 'openid profile email',
    oauth2_issuer: 'https://login.microsoftonline.com/{tenant}/v2.0',
    id_token_verify: true,
  } },
  google: { fields: {
    oauth2_auth_url: 'https://accounts.google.com/o/oauth2/v2/auth',
    oauth2_token_url: 'https://oauth2.googleapis.com/token',
    oauth2_userinfo_url: 'https://openidconnect.googleapis.com/v1/userinfo',
    oauth2_scopes: 'openid profile email',
    oauth2_issuer: 'https://accounts.google.com',
    id_token_verify: true,
  } },
  github: { fields: {
    oauth2_auth_url: 'https://github.com/login/oauth/authorize',
    oauth2_token_url: 'https://github.com/login/oauth/access_token',
    oauth2_userinfo_url: 'https://api.github.com/user',
    oauth2_scopes: 'read:user user:email',
    oauth2_issuer: '',
    id_token_verify: false,
  }, mapping: { login: 'username' } },
}
// What a field a preset set goes back to when another preset is chosen
export const PRESET_RESET = { oauth2_issuer: '', id_token_verify: true }

// Anyone with a Google or GitHub account can sign in there: the assistant starts these without account creation
export const NO_AUTO_CREATE_PRESETS = ['google', 'github']

const mapsUsername = (mapping) => Object.entries(mapping || {}).some(([k, v]) => k === 'username' || v === 'username')
const withPresetRows = (mapping, rows) => (rows && !mapsUsername(mapping) ? { ...mapping, ...rows } : mapping)
const withoutPresetRows = (mapping, rows) => {
  if (!rows) return mapping
  const kept = { ...mapping }
  for (const [key, value] of Object.entries(rows)) if (kept[key] === value) delete kept[key]
  return kept
}

/** `data` with preset `next` applied, first putting back what `previous` set and nobody changed since. */
export function applyOAuth2Preset(data, previous, next) {
  const before = OAUTH2_PRESETS[previous]
  const after = OAUTH2_PRESETS[next]
  const out = { ...data }
  if (before) {
    for (const [field, value] of Object.entries(PRESET_RESET)) {
      if (out[field] === before.fields[field]) out[field] = value
    }
    out.attribute_mapping = withoutPresetRows(out.attribute_mapping, before.mapping)
  }
  if (after) {
    Object.assign(out, after.fields)
    out.attribute_mapping = withPresetRows(out.attribute_mapping, after.mapping)
  }
  return out
}

// The values each directory kind uses; Active Directory's port follows LDAPS
export const LDAP_DIRECTORY_PRESETS = {
  openldap: (prev) => ({
    ldap_port: prev.ldap_port || 389,
    ldap_user_filter: '(uid={username})',
    ldap_username_attr: 'uid',
    ldap_email_attr: 'mail',
    ldap_fullname_attr: 'cn',
    ldap_group_filter: '(objectClass=groupOfNames)',
    ldap_group_member_attr: 'member',
  }),
  ad: (prev) => ({
    ldap_port: prev.ldap_use_ssl ? 636 : 389,
    ldap_user_filter: '(sAMAccountName={username})',
    ldap_username_attr: 'sAMAccountName',
    ldap_email_attr: 'mail',
    ldap_fullname_attr: 'displayName',
    ldap_group_filter: '(objectClass=group)',
    ldap_group_member_attr: 'memberOf',
  }),
}

/** `data` with the directory kind `value` (openldap, ad or custom) noted and its values applied. */
export function applyLdapDirectory(data, value) {
  const preset = LDAP_DIRECTORY_PRESETS[value]
  return { ...data, _directoryType: value, ...(preset ? preset(data) : {}) }
}

const GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Whether `value` is a directory (tenant) ID: a GUID, never a domain, `common` or `organizations`. */
export const isTenantGuid = (value) => GUID.test(String(value ?? '').trim())

/**
 * The Entra URLs and issuer for one directory: the issuer is compared as is to the token's, which
 * carries the GUID, so a domain in its place would fail every sign-in. Null when `tenantId` is no GUID.
 */
export function composeEntraUrls(tenantId) {
  if (!isTenantGuid(tenantId)) return null
  const tenant = String(tenantId).trim().toLowerCase()
  const { fields } = OAUTH2_PRESETS.azure
  return {
    oauth2_auth_url: fields.oauth2_auth_url.replace('{tenant}', tenant),
    oauth2_token_url: fields.oauth2_token_url.replace('{tenant}', tenant),
    oauth2_issuer: fields.oauth2_issuer.replace('{tenant}', tenant),
  }
}

/** The Entra fields back to their {tenant} templates (no directory ID, or not a GUID). */
export const entraTemplates = () => {
  const { fields } = OAUTH2_PRESETS.azure
  return { oauth2_auth_url: fields.oauth2_auth_url, oauth2_token_url: fields.oauth2_token_url, oauth2_issuer: fields.oauth2_issuer }
}

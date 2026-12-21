/**
 * A DNS provider entry as the provider dialog and the proxy setup type it: its empty form, the
 * secrets a changed target asks for again, and why it cannot be saved (the server checks the same).
 */

// Same split as the server: anything that looks secret is one, the rest is the target
const SECRET_HINTS = ['secret', 'token', 'password', 'key']
const isSecretField = (field) =>
  field.type === 'password' || SECRET_HINTS.some(h => field.name.toLowerCase().includes(h))

/** A credential field's label or help: the client key of its provider type, the server's English as fallback. */
export function credentialText(t, providerType, field, part) {
  return field[part] && t(`dnsProviderFields.${providerType}.${field.name}.${part}`, { defaultValue: field[part] })
}

/** Why the entry cannot be saved (a translated message), or null; the server checks the same. */
export function dnsProviderProblem({ formData, provider, providerTypes, t }) {
  const selectedType = providerTypes.find(pt => pt.type === formData.provider_type)
  if (!formData.name.trim()) return t('acme.providerNameRequired')
  if (!formData.provider_type && !provider) return t('acme.proxyWizard.dnsTypeRequired')
  const schema = selectedType?.credentials_schema || []
  if (provider && schema.some(f => secretMissingIn(formData, provider, schema, f))) return t('common.secretRequiredForTarget')
  if (selectedType?.credentials_schema && !provider) {
    const missing = selectedType.credentials_schema
      .filter(field => field.required && !formData.credentials[field.name])
      .map(field => credentialText(t, formData.provider_type, field, 'label'))
    if (missing.length > 0) return t('acme.missingCredentials', { fields: missing.join(', ') })
    // Cloudflare: a token, or the legacy key with its email (the server refuses anything else)
    const c = formData.credentials
    if (formData.provider_type === 'cloudflare' && !c.api_token && !(c.api_key && c.email)) return t('acme.credentialsEitherOr')
  }
  return null
}

// Saved text values are never shown: typing a target field asks for the saved secrets again
export function secretMissingIn(formData, provider, schema, field) {
  const savedFlags = provider?.credential_flags || {}
  const typed = (name) => String(formData.credentials[name] || '').trim() !== ''
  const flagValue = (f) => formData.credentials[f.name] ?? savedFlags[f.name] ?? f.default ?? false
  const changed = (f) => f.type === 'checkbox'
    ? f.name in formData.credentials && flagValue(f) !== (savedFlags[f.name] ?? f.default ?? false)
    : typed(f.name)
  const targetTyped = Boolean(provider) && schema.some(f => !isSecretField(f) && changed(f))
  return targetTyped && isSecretField(field) && (provider?.credential_keys || []).includes(field.name) && !typed(field.name)
}

export const emptyDnsProvider = (provider, type = 'manual') => ({
  name: provider?.name || '',
  provider_type: provider?.provider_type || type,
  credentials: {},
  is_default: provider?.is_default || false,
})


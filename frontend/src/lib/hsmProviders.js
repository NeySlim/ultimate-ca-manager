/** HSM providers as the CA creation forms offer them: every one, its state beside it. */

/** Connected is what the server reports as `enabled` (status == 'connected'). */
export const hsmConnected = (provider) => !!provider && (provider.enabled === true || provider.status === 'connected')

/** `name (type)`, followed by the state when the provider is not connected. */
export function hsmProviderLabel(provider, t) {
  const params = { name: provider.name, type: provider.provider_type }
  if (hsmConnected(provider)) return `${provider.name} (${provider.provider_type})`
  return t(provider.status === 'error' ? 'cas.create.hsmProviderTestFailedOption' : 'cas.create.hsmProviderNotTestedOption', params)
}

/** The first connected provider, else the first one so that its cause shows at once. */
export function initialHsmProviderId(providers) {
  const first = (providers || []).find(hsmConnected) || (providers || [])[0]
  return first ? String(first.id) : ''
}

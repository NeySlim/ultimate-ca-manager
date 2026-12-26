/** The client views /acme held before the ACME client had a page of its own: ?tab= then, and its view now. */
const CLIENT_VIEW = { letsencryptorders: 'orders', upstream: 'accounts', dns: 'dns', domains: 'domains', letsencrypt: 'config' }

/** Where an address of /acme that names a client view leads, its other parameters kept; null for the server's. */
export function clientAddress(params) {
  const view = CLIENT_VIEW[params.get('tab')]
  if (!view) return null
  const next = new URLSearchParams(params)
  // The orders open first: they are the page's own address
  if (view === 'orders') next.delete('tab')
  else next.set('tab', view)
  const query = next.toString()
  return query ? `/acme-client?${query}` : '/acme-client'
}

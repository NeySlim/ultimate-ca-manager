/**
 * The values and request bodies of a deploy target and of a certificate's deployment, shared by
 * Paramètres › Déploiement, « Attacher une cible » and the deployment assistant.
 */
export const EMPTY_TARGET_FORM = {
  kind: 'ssh', name: '', host: '', port: 22, username: '', private_key: '', enabled: true,
  url: '', http_method: 'POST', http_headers: '', body_template: '', tls_ca_pem: '', allow_private_key: false,
  clear_headers: false,
}

/** The form of an existing target (secrets are never read back). */
export const targetForm = (target) => ({
  ...EMPTY_TARGET_FORM,
  kind: target.kind || 'ssh', name: target.name, host: target.host, port: target.port,
  username: target.username, private_key: '', enabled: target.enabled,
  url: target.url || '', http_method: target.http_method || 'POST', http_headers: '',
  body_template: target.body_template || '', tls_ca_pem: target.tls_ca_pem || '',
  allow_private_key: Boolean(target.allow_private_key),
})

/** The body of POST or PATCH /deploy/targets; `editing`: the target exists, its kind is not sent again. */
export function targetPayload(form, { editing = false } = {}) {
  if (form.kind === 'http') {
    const payload = {
      name: form.name.trim(), url: form.url.trim(), http_method: form.http_method,
      body_template: form.body_template, tls_ca_pem: form.tls_ca_pem.trim(),
      allow_private_key: form.allow_private_key, enabled: form.enabled,
    }
    // Header values are never read back: an empty box keeps the stored ones, {} removes them
    if (form.http_headers.trim()) payload.http_headers = form.http_headers
    else if (form.clear_headers) payload.http_headers = {}
    if (!editing) payload.kind = 'http'
    return payload
  }
  const payload = {
    name: form.name.trim(), host: form.host.trim(),
    port: Number(form.port) || 22, username: form.username.trim(),
    enabled: form.enabled,
  }
  // The stored key is kept unless another one is typed
  if (form.private_key.trim()) payload.private_key = form.private_key
  return payload
}

export const EMPTY_BINDING_FORM = {
  cert_path: '', key_path: '', fullchain_path: '', include_root: false, reload_command: '', chain_variant: 'auto',
}

/** The form of an existing binding. */
export const bindingForm = (binding) => ({
  cert_path: binding.cert_path || '',
  key_path: binding.key_path || '',
  fullchain_path: binding.fullchain_path || '',
  include_root: Boolean(binding.include_root),
  reload_command: binding.reload_command || '',
  chain_variant: binding.chain_variant || 'auto',
})

/** Whether the form names a destination (an SSH target needs one). */
export const bindingHasPath = (form) => Boolean(form.cert_path.trim() || form.key_path.trim() || form.fullchain_path.trim())

/** The body of POST or PATCH /deploy/bindings; `editing` is the binding changed (an emptied path is sent null). */
export function bindingPayload(form, { httpTarget, editing } = {}) {
  const optionalPath = (value) => value.trim() || (editing ? null : undefined)
  const chainWanted = httpTarget || Boolean(form.fullchain_path.trim())
  const payload = httpTarget ? {
    include_root: Boolean(form.include_root),
  } : {
    cert_path: optionalPath(form.cert_path),
    key_path: optionalPath(form.key_path),
    fullchain_path: optionalPath(form.fullchain_path),
    include_root: Boolean(form.fullchain_path.trim() && form.include_root),
    reload_command: form.reload_command.trim(),
  }
  if (form.chain_variant !== 'auto' || (editing?.chain_variant && editing.chain_variant !== 'auto')) {
    payload.chain_variant = chainWanted ? form.chain_variant : 'auto'
  }
  return payload
}

const stored = (value) => (value === undefined || value === null || value === '' ? null : value)

/** The keys of `payload` whose value differs from the binding's own (an empty path and none are the same). */
export function changedBindingFields(payload, binding) {
  const changed = {}
  for (const [key, value] of Object.entries(payload)) {
    const before = key === 'chain_variant' ? (binding[key] || 'auto') : key === 'include_root' ? Boolean(binding[key]) : stored(binding[key])
    const after = key === 'include_root' ? Boolean(value) : stored(value)
    if (before !== after) changed[key] = value
  }
  return changed
}

/** Whether the deployment assistant is offered for a certificate: issued (not a CSR alone), neither revoked, archived nor expired. */
export function deployWizardOffered(cert, now = Date.now()) {
  if (!cert || !cert.pem || cert.revoked || cert.archived || cert.status === 'revoked' || cert.status === 'expired') return false
  const end = cert.valid_to ? Date.parse(cert.valid_to) : NaN
  return cert.no_expiry || Number.isNaN(end) || end > now
}

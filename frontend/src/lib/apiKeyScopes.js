/**
 * Scope presets offered when creating an API key. "Certificates Only" issues
 * X.509 and SSH certificates and reads the CAs, but creates or edits no CA.
 */
import { describePermissions, summarizePermissions } from './rbacPermissions'

export const API_KEY_SCOPES = {
  full: ['*'],
  read: ['read:*'],
  readwrite: ['read:*', 'write:*'],
  certificates: [
    'read:certificates', 'write:certificates', 'read:cas', 'read:crl',
    'read:ssh', 'write:ssh', 'read:ssh_cas',
  ],
  // A fleet console: reads the instance state and settings, starts a backup or an update
  instance: ['read:instance', 'read:settings', 'write:backups', 'write:updates'],
}

/**
 * Permissions of a preset (an unknown one means full access), cut down to those
 * `holds(permission)` grants. Only an administrator may ask for a wildcard: for any other
 * account it becomes the permissions of `held` it stands for (#536).
 */
export function apiKeyScopePermissions(scope, holds = () => true, held = ['*']) {
  const wanted = API_KEY_SCOPES[scope] || ['*']
  if (held.includes('*')) return wanted.filter(p => p.includes('*') || holds(p))
  const named = wanted.flatMap((p) => {
    if (p === '*') return held.filter((h) => !h.startsWith('sign:')) // given with a code signing profile only
    if (p.endsWith(':*')) return held.filter((h) => h.startsWith(p.slice(0, -1)))
    return holds(p) ? [p] : []
  })
  return [...new Set(named)]
}

const SCOPE_LABELS = { full: 'account.scopeFull', read: 'account.scopeReadOnly', readwrite: 'account.scopeReadWrite', certificates: 'account.scopeCertificates', instance: 'account.scopeInstance' }

/** The preset a key was given, by its permissions; undefined for any other list. */
export function apiKeyPreset(permissions) {
  const list = Array.isArray(permissions) ? permissions : [permissions].filter(Boolean)
  return Object.keys(API_KEY_SCOPES).find((k) => API_KEY_SCOPES[k].length === list.length && API_KEY_SCOPES[k].every((p) => list.includes(p)))
}

/** A key's scope in words: its preset's name, else its permissions by resource, a long list in short. */
export function apiKeyScopeLabel(t, permissions) {
  const list = Array.isArray(permissions) ? permissions : [permissions].filter(Boolean)
  const preset = apiKeyPreset(list)
  return preset ? t(SCOPE_LABELS[preset]) : summarizePermissions(t, list) || describePermissions(t, list)
}

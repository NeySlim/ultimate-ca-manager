/**
 * Pure rules of the forest wizard: the service host, the shared SPN as the server reads it, the
 * service account, the Kerberos policy URL, what a forest still lacks, and a free profile name.
 */
import { uniqueLabel } from '../../lib/uniqueLabel'

const DNS_LABEL = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/
const IPV4 = /^\d{1,3}(\.\d{1,3}){3}$/
const ACCOUNT_CHARS = /^[A-Za-z0-9._-]+$/
export const KERBEROS_POLICY_PATH = '/ADPolicyProvider_CEP_Kerberos/service.svc'

export const normalizeServiceHost = (value) => String(value ?? '').trim().toLowerCase()

/** Why *value* is no host name the stations reach UCM by (a code), or null. */
export function serviceHostProblem(value) {
  const host = normalizeServiceHost(value)
  if (!host) return 'required'
  if (host.includes('://')) return 'scheme'
  if (/\s/.test(host)) return 'spaces'
  if (host.includes('/')) return 'path'
  if (host.includes(':')) return 'port'
  if (!host.includes('.')) return 'noDot'
  if (IPV4.test(host)) return 'ip'
  if (host.length > 253 || !host.split('.').every((label) => DNS_LABEL.test(label))) return 'label'
  return null
}

/** `{ service, host }` of an SPN exactly as the server's `_parse_spn` reads it, or null. */
export function parseSpn(spn) {
  const name = String(spn ?? '').split('@', 1)[0]
  const slash = name.indexOf('/')
  if (slash < 0) return null
  const service = name.slice(0, slash)
  const host = name.slice(slash + 1)
  if (!service || !host) return null
  return { service, host }
}

export const spnOf = (host, service = 'HTTP') => `${service}/${normalizeServiceHost(host)}`

/** The saved SPN names *service* on *host* (host case and realm aside): nothing to send then. */
export function sameSpn(saved, host, service = 'HTTP') {
  const parsed = parseSpn(saved)
  return Boolean(parsed) && parsed.service === service && parsed.host.toLowerCase() === normalizeServiceHost(host)
}

/** The host the field opens with: the SPN's, else the page's when it is a DNS name with a dot. */
export function defaultServiceHost(spn, pageHost) {
  const parsed = parseSpn(spn)
  if (parsed) return parsed.host.toLowerCase()
  const host = normalizeServiceHost(pageHost)
  return host && host !== 'localhost' && serviceHostProblem(host) === null ? host : ''
}

/** Why *name* is no sAMAccountName the commands can carry unquoted (a code), or null. */
export function accountNameProblem(name) {
  const value = String(name ?? '')
  if (!value) return 'required'
  if (value.length > 20) return 'length'
  if (!ACCOUNT_CHARS.test(value)) return 'chars'
  // PowerShell would read a leading hyphen as a parameter name
  if (value.startsWith('-')) return 'dash'
  if (value.endsWith('.')) return 'dot'
  return null
}

/** The Kerberos policy URL on *host*, with the page's port unless it is the default one. */
export function kerberosPolicyUrl(host, port) {
  const p = String(port ?? '')
  return `https://${normalizeServiceHost(host)}${p && p !== '443' ? `:${p}` : ''}${KERBEROS_POLICY_PATH}`
}

const autoenrollOffered = (profile, templates) => {
  const offered = profile?.template_ids || []
  return (templates || []).some((tpl) => tpl.autoenroll_enabled && tpl.is_active !== false
    && (!offered.length || offered.includes(tpl.id)))
}

/** What the forest of *profile* lacks, item by item, in the order the wizard lists them; `templatesUnknown`: unreadable templates make that item unknown. */
export function forestReadiness(settings, profile, connector, templates, { templatesUnknown = false } = {}) {
  const s = settings || {}
  return [
    { key: 'xcep', ok: Boolean(s.xcep_enabled) },
    { key: 'wstep', ok: Boolean(s.wstep_enabled) },
    { key: 'kerberos', ok: Boolean(s.kerberos_enabled) },
    { key: 'library', ok: s.library_available !== false },
    { key: 'spn', ok: Boolean(parseSpn(s.kerberos_spn)) },
    { key: 'realmKey', ok: Boolean(profile?.realm) && (s.keytab_entries || []).some((e) => e.realm === profile.realm) },
    { key: 'connector', ok: Boolean(connector?.enabled && connector.health_fresh && connector.health?.state === 'up') },
    templatesUnknown ? { key: 'templates', ok: false, unknown: true } : { key: 'templates', ok: autoenrollOffered(profile, templates) },
    { key: 'enabled', ok: Boolean(profile?.enabled) },
    { key: 'served', ok: Boolean(profile) && profile.kerberos_refusal == null },
  ]
}

/** The realm as a profile name, made unique among *names*. */
export const uniqueProfileName = (realm, names) => uniqueLabel(realm, names || [])

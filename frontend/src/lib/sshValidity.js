/**
 * The validity choices of an SSH certificate under a CA (#497): the CA's max_ttl is the policy, so
 * a preset beyond it is not offered (the server refuses it); « No expiry » only under max_ttl 0.
 */
export const SSH_VALIDITY_PRESETS = [
  { value: '1h', seconds: 3600 },
  { value: '8h', seconds: 28800 },
  { value: '24h', seconds: 86400 },
  { value: '7d', seconds: 604800 },
  { value: '30d', seconds: 2592000 },
  { value: '90d', seconds: 7776000 },
  { value: '365d', seconds: 31536000 },
  { value: 'never', noExpiry: true },
  { value: 'custom', seconds: 0 },
]

// A finite end is before 9999-12-31T23:59:59Z, the no-expiry instant; minutes: 23:59Z is the last
const NO_EXPIRY_MS = Date.UTC(9999, 11, 31, 23, 59, 59)
const LAST_END_MS = Date.UTC(9999, 11, 31, 23, 59)
const pad = (n, size = 2) => String(n).padStart(size, '0')

/** The latest value of a datetime-local input, in the browser's zone: 9999-12-31T23:59Z read locally. */
export function sshLastLocalEnd() {
  const d = new Date(LAST_END_MS)
  return `${pad(d.getFullYear(), 4)}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** Whether a datetime-local value (local time) names an instant before the no-expiry one. */
export function sshLocalEndWithin(value) {
  const ms = new Date(value).getTime()
  return Number.isFinite(ms) && ms < NO_EXPIRY_MS
}

/** The presets *ca* signs: within its max_ttl, « No expiry » only without one. */
export function sshPresetsFor(ca) {
  const max = Number(ca?.max_ttl) || 0
  return SSH_VALIDITY_PRESETS.filter((p) => (p.noExpiry ? max === 0 : !p.seconds || max === 0 || p.seconds <= max))
}

/** *value* when *ca* offers it, else the longest preset it offers. */
export function sshPresetWithin(value, ca) {
  const offered = sshPresetsFor(ca)
  if (offered.some((p) => p.value === value)) return value
  const timed = offered.filter((p) => p.seconds)
  return timed.length ? timed[timed.length - 1].value : 'custom'
}

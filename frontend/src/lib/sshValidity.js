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

// A datetime-local input ends before 9999-12-31T23:59:59Z, the no-expiry instant
export const SSH_LAST_END = '9999-12-31T23:58'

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

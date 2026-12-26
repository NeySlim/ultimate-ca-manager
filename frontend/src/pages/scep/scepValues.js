/**
 * The values a SCEP profile is declared with on the other side, as docs/integrations/intune-scep.md
 * gives them: the URL per platform (Windows appends /pkiclient.exe itself), the Root Certificate,
 * the template's usages and validity under Intune's names, the trusted certificates, the Cisco snippet.
 */

// Intune's own field names and fixed values, kept in English: the console is not checked in other languages
export const INTUNE_FIELDS = {
  scepUrls: 'SCEP Server URLs', rootCertificate: 'Root Certificate', certificateType: 'Certificate type',
  subjectName: 'Subject name format', san: 'Subject alternative name', keyUsage: 'Key usage',
  eku: 'Extended key usage', validity: 'Certificate validity period', keySize: 'Key size (bits)',
  hash: 'Hash algorithm', renewal: 'Renewal threshold (%)',
}
export const INTUNE_VALUES = {
  certificateType: 'Device', subjectName: 'CN={{DeviceId}}', sanType: 'URI', sanValue: 'IntuneDeviceId://{{DeviceId}}',
  hash: 'SHA-2', renewal: '20', keySize: '2048',
}

const KEY_USAGES = { digitalSignature: 'Digital signature', keyEncipherment: 'Key encipherment' }
const EKUS = [
  ['clientAuth', '1.3.6.1.5.5.7.3.2', 'Client Authentication'],
  ['serverAuth', '1.3.6.1.5.5.7.3.1', 'Server Authentication'],
  ['codeSigning', '1.3.6.1.5.5.7.3.3', 'Code Signing'],
  ['emailProtection', '1.3.6.1.5.5.7.3.4', 'Secure Email'],
  ['ipsecEndSystem', '1.3.6.1.5.5.7.3.5', 'IP Security End System'],
  ['ipsecUser', '1.3.6.1.5.5.7.3.7', 'IP Security User'],
  ['timeStamping', '1.3.6.1.5.5.7.3.8', 'Time Stamping'],
  ['OCSPSigning', '1.3.6.1.5.5.7.3.9', 'OCSP Signing'],
  ['msSmartcardLogin', '1.3.6.1.4.1.311.20.2.2', 'Smart Card Logon'],
  ['anyExtendedKeyUsage', '2.5.29.37.0', 'Any Purpose'],
]

/** The public address typed, without its spaces nor trailing slashes. */
export const trimBase = (base) => String(base || '').trim().replace(/\/+$/, '')

/** Whether an address only answers on this machine or this network's own names: loopback, or a name without a domain. */
export function isLocalAddress(base) {
  let host
  try { host = new URL(trimBase(base)).hostname.toLowerCase() } catch { return false }
  if (host.startsWith('[')) return ['[::1]', '[::]'].includes(host)
  if (/^[\d.]+$/.test(host)) return host.startsWith('127.') || host === '0.0.0.0'
  return !host.includes('.') || host.endsWith('.localhost')
}

/** A profile's SCEP URL: Windows takes it without `/pkiclient.exe` (its client appends it), iOS and devices with. */
export function scepUrl(base, slug, platform) {
  const root = `${trimBase(base)}/scep/${slug}`
  return platform === 'windows' ? root : `${root}/pkiclient.exe`
}

/** The profile's address on the plain HTTP listener, or null when no protocol base URL is known. */
export const httpScepUrl = (effectiveUrl, slug) => (effectiveUrl ? `${trimBase(effectiveUrl)}/scep/${slug}/pkiclient.exe` : null)

/** The certificate Intune names as Root Certificate: the root on Windows with RA, else the issuing CA. */
export function rootCertificate({ platform, raEnabled, issuing, root, details = {} }) {
  const role = platform === 'windows' && raEnabled ? 'root' : 'issuing'
  const ca = role === 'root' ? root || null : issuing || null
  return { ca, role, sha1: (ca && details[ca.id]?.thumbprint_sha1) || null }
}

const extensionsOf = (template) => {
  const ext = template?.extensions_template
  if (typeof ext !== 'string') return ext || {}
  try { return JSON.parse(ext) || {} } catch { return {} }
}

const ekuName = (value) => {
  const known = EKUS.find(([name, oid]) => name === value || oid === value)
  return known ? `${known[2]} (${known[1]})` : String(value)
}

/** The template's key usages and EKUs in Intune's names (unknown ones as they came) and its validity; null without one. */
export function templateValues(template) {
  if (!template) return null
  const ext = extensionsOf(template)
  const list = (v) => (Array.isArray(v) ? v : [])
  return {
    keyUsage: list(ext.key_usage).map((k) => KEY_USAGES[k] || String(k)),
    eku: list(ext.extended_key_usage).map(ekuName),
    validityDays: Number(template.validity_days) > 0 ? Number(template.validity_days) : null,
  }
}

/**
 * The trusted certificate profiles to create first, one CA each, from the root down: on Windows the
 * root goes to the Root store and every CA under it to Intermediate; iOS has no store. A root UCM does
 * not hold stays in the list, unknown.
 */
export function trustedCertificates({ platform, chain, complete }) {
  const list = [...(chain || [])]
  if (!complete) list.unshift(null)
  const last = list.length - 1
  return list.map((ca, i) => {
    const role = i === 0 ? 'root' : i === last ? 'issuing' : 'intermediate'
    return { ca, role, store: platform === 'windows' ? (i === 0 ? 'Root' : 'Intermediate') : null }
  })
}

/** The Cisco IOS trustpoint of the SCEP page, on the profile's URL. */
export const ciscoSnippet = (url) => `crypto ca trustpoint UCM-CA
 enrollment url ${url}
 subject-name CN=device.example.com
 revocation-check none
 auto-enroll 70
!
crypto ca authenticate UCM-CA
crypto ca enroll UCM-CA`

/**
 * The pure rules of the PKI setup assistant: the roots and issuing CAs it may reuse, the pointers a
 * PATCH turns on (never off), how the issuing CA's certificate reads at the check, and the subjects
 * it refuses.
 */
import { canSignNow } from '../../lib/caSelection'

export const POINTERS = ['cdp', 'ocsp', 'aia']

// The CA record's flag and primary URL of each pointer (crud.py update_ca)
const FLAG = { cdp: 'cdp_enabled', ocsp: 'ocsp_enabled', aia: 'aia_ca_issuers_enabled' }
const PRIMARY = { cdp: ['cdp_url', 'cdp_urls'], ocsp: ['ocsp_url', 'ocsp_urls'], aia: ['aia_ca_issuers_url', 'aia_ca_issuers_urls'] }

const time = (ca) => Date.parse(ca?.created_at || '') || 0
const newestFirst = (list) => [...list].sort((a, b) => time(b) - time(a) || Number(b.id) - Number(a.id))
const usable = (ca) => canSignNow(ca) && ca.status !== 'Expired'
const sameId = (a, b) => a != null && b != null && String(a) === String(b)

/** The roots the assistant may reuse, newest first: able to sign now, not expired, not in CA/Browser Forum mode. */
export const eligibleRoots = (cas) => newestFirst((cas || []).filter((ca) => ca.is_root && usable(ca) && !ca.cabf_mode))

/** The roots it would reuse but for the CA/Browser Forum mode: listed disabled, the full form handles them. */
export const cabfRoots = (cas) => newestFirst((cas || []).filter((ca) => ca.is_root && usable(ca) && ca.cabf_mode))

/** The children of `rootId` able to sign now and not expired, newest first. */
export const eligibleIssuing = (cas, rootId) => (rootId == null ? []
  : newestFirst((cas || []).filter((ca) => !ca.is_root && sameId(ca.parent_id, rootId) && usable(ca))))

export const primaryUrl = (ca, pointer) => {
  const [one, many] = PRIMARY[pointer]
  return ca?.[one] || (Array.isArray(ca?.[many]) ? ca[many][0] : '') || ''
}

/** Published as the server keeps it: flag on and an http primary URL (an empty or https one is written again, crud.py _needs_protocol_url). */
export const pointerActive = (ca, pointer) => {
  const url = primaryUrl(ca, pointer)
  return !!ca?.[FLAG[pointer]] && !!url && !url.startsWith('https://')
}

/** The PATCH body that turns on what `wanted` asks and `ca` lacks; never a false, empty when nothing is to set. */
export function pointerPatch(ca, wanted) {
  const patch = {}
  for (const p of POINTERS) if (wanted?.[p] && !pointerActive(ca, p)) patch[FLAG[p]] = true
  return patch
}

/**
 * The pointers of `ca`, active or turned on by `wanted`, whose kept http URL lies outside `base`: the server
 * keeps such a URL when the flag goes on, and an issuing CA signed now would copy that other address.
 */
export function pointersElsewhere(ca, base, wanted) {
  const root = String(base || '').replace(/\/+$/, '')
  if (!root) return []
  return POINTERS.filter((p) => {
    const url = primaryUrl(ca, p)
    const kept = !!url && !url.startsWith('https://') && (!!ca?.[FLAG[p]] || !!wanted?.[p])
    return kept && url !== root && !url.startsWith(`${root}/`)
  })
}

const certUrls = (detail, pointer) => {
  const ext = detail?.extensions || {}
  if (pointer === 'cdp') return ext.crl_distribution_points?.urls || []
  return (pointer === 'ocsp' ? ext.authority_info_access?.ocsp : ext.authority_info_access?.ca_issuers) || []
}

/**
 * Each pointer of the issuing CA's certificate: `present`, `https` (present, a TLS loop for clients),
 * `missing` (absent while asked or published by the root today) or `notRequested`. The CRL of a root
 * the assistant created was always asked: the server turns it on at the creation.
 */
export function pointerReport(root, issuingDetail, requested, { createdRoot = false } = {}) {
  return POINTERS.map((pointer) => {
    const urls = certUrls(issuingDetail, pointer)
    if (urls.length) return { pointer, urls, state: urls.some((u) => u.startsWith('https://')) ? 'https' : 'present' }
    const asked = !!requested?.[pointer] || (pointer === 'cdp' && createdRoot)
    return { pointer, urls, state: asked || pointerActive(root, pointer) ? 'missing' : 'notRequested' }
  })
}

// RFC 5280 §7.1: case ignored, outer spaces dropped, inner runs reduced to one
const norm = (v) => String(v ?? '').trim().replace(/\s+/g, ' ').toLowerCase()
const DN = [['commonName', 'common_name'], ['organization', 'organization'], ['country', 'country'],
  [null, 'organizational_unit'], [null, 'state'], [null, 'locality']]

/** Why a subject is refused (a key of the assistant), null when it is fine; against `root`, its whole DN. */
export function subjectProblem({ commonName = '', organization = '', country = '' } = {}, root = null) {
  if (!commonName.trim()) return 'nameRequired'
  if (commonName.trim().length > 64) return 'nameTooLong'
  if (country && !/^[A-Z]{2}$/.test(country)) return 'countryInvalid'
  if (root) {
    const typed = { commonName, organization, country }
    if (DN.every(([mine, theirs]) => norm(mine ? typed[mine] : '') === norm(root[theirs]))) return 'sameAsRoot'
  }
  return null
}

/**
 * The rules of the SCEP setup that the server applies too, kept beside the dialog that follows them:
 * profile names and addresses (api/v2/scep.py), the templates a profile may bind, a CA's chain by
 * parent_id, the CA and template picked first, where the RA certificate is offered.
 */
import { uniqueLabel } from '../../lib/uniqueLabel'

// _SLUG_REGEX of api/v2/scep.py: a test compares the two
export const SLUG_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}[a-z0-9]$|^[a-z0-9]$/
export const SLUG_MAX = 64
export const NAME_MAX = 100

const sameId = (a, b) => a != null && b != null && String(a) === String(b)

/** The address a name gives (the server's _slugify, accents folded); `scep` when nothing is left. */
export function slugifyName(name) {
  const slug = String(name || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
    .replace(/[^a-z0-9-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, SLUG_MAX).replace(/-+$/, '')
  return slug || 'scep'
}

/** `base`, else `base-2`, `base-3`… the first no other profile holds; `ownId` (the wizard's profile) is not counted. */
export function uniqueSlug(base, profiles, ownId = null) {
  const taken = new Set((profiles || []).filter((p) => !sameId(p.id, ownId)).map((p) => p.url_slug))
  if (!taken.has(base)) return base
  for (let n = 2; ; n++) {
    const suffix = `-${n}`
    const candidate = `${base.slice(0, SLUG_MAX - suffix.length).replace(/-+$/, '')}${suffix}`
    if (!taken.has(candidate)) return candidate
  }
}

/** `base`, else `base (2)`… among the other profiles' names; `ownId` (the wizard's profile) is not counted. */
export const uniqueProfileName = (base, profiles, ownId = null) =>
  uniqueLabel(base, (profiles || []).filter((p) => !sameId(p.id, ownId)).map((p) => p.name))

/** The CAs from the top down to `ca`, climbed by parent_id; `complete` when the top is a root UCM holds. */
export function chainOf(ca, cas) {
  if (!ca) return { chain: [], complete: false }
  const byId = new Map((cas || []).map((c) => [String(c.id), c]))
  const chain = [ca]
  const seen = new Set([String(ca.id)])
  let cur = ca
  while (!cur.is_root) {
    const up = cur.parent_id == null ? null : byId.get(String(cur.parent_id))
    if (!up || seen.has(String(up.id))) return { chain, complete: false }
    seen.add(String(up.id))
    chain.unshift(up)
    cur = up
  }
  return { chain, complete: true }
}

/** The root above `ca` (itself when it is one), or `known: false` when UCM does not hold it. */
export function rootOf(ca, cas) {
  const { chain, complete } = chainOf(ca, cas)
  return complete ? { root: chain[0], known: true } : { root: null, known: false }
}

/** The templates a profile may bind: the active ones, plus the one it already binds; never a CA template. */
export const scepTemplateOptions = (templates, boundId = null) => (templates || [])
  .filter((tpl) => tpl.template_type !== 'ca' && (tpl.is_active !== false || sameId(tpl.id, boundId)))

/** The bundled Client Authentication template (template_service.py), when it is active and listed. */
export const clientAuthTemplate = (options) =>
  (options || []).find((tpl) => tpl.is_system && tpl.template_type === 'client_auth' && tpl.is_active !== false) || null

/** The saved SCEP CA when listed, else the first listed CA that is not a root, else the first. */
export function defaultScepCa(listed, configCaId) {
  const list = listed || []
  return list.find((ca) => sameId(ca.id, configCaId)) || list.find((ca) => !ca.is_root) || list[0] || null
}

/** The RA certificate is offered for Intune on Windows alone, from a CA that is not a root. */
export const raOffered = ({ type, platforms, ca }) =>
  type === 'intune' && !!platforms?.windows && !platforms?.ios && !!ca && !ca.is_root

/** When a challenge stops being accepted: its creation plus the global validity (scep_protocol.py). */
export function challengeExpiresAt(generatedAt, hours) {
  const start = generatedAt ? Date.parse(generatedAt) : NaN
  if (Number.isNaN(start) || !(Number(hours) > 0)) return null
  return new Date(start + Number(hours) * 3600 * 1000)
}

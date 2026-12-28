/**
 * The CA scope of a role or a group (#464): `permissions` hold on every CA, `scoped_permissions`
 * on the CAs of `ca_ids` only. A permission is in one list at most; the server refuses both.
 */

/** 'all' (every CA), 'scoped' (the holder's CAs only) or 'none'. */
export function scopeState(perm, holder) {
  if ((holder?.scoped_permissions || []).includes(perm)) return 'scoped'
  if ((holder?.permissions || []).includes(perm)) return 'all'
  return 'none'
}

/** The holder's two lists with `perm` set to `state`. */
export function withScopeState(holder, perm, state) {
  const permissions = (holder?.permissions || []).filter((p) => p !== perm)
  const scoped = (holder?.scoped_permissions || []).filter((p) => p !== perm)
  if (state === 'all') permissions.push(perm)
  if (state === 'scoped') scoped.push(perm)
  return { permissions, scoped_permissions: scoped }
}

// A permission held on every CA whenever another one is (#504): write:cas reads every CA.
// A wildcard a role or group stores is never granted to it, so it includes nothing here.
const INCLUDED_BY = { 'read:cas': 'write:cas' }

/** The permission that holds `perm` on every CA among `held` (own and inherited), or null. */
export function includedBy(perm, held) {
  const by = INCLUDED_BY[perm]
  return by && (held || []).includes(by) ? by : null
}

/** The holder's state as drawn: 'all' for a permission another one it holds includes. */
export function shownScopeState(perm, holder, above = []) {
  return includedBy(perm, [...(holder?.permissions || []), ...above]) ? 'all' : scopeState(perm, holder)
}

/** The holder's limited permissions that limit something: one a held permission includes is left out. */
export function limitedOf(holder, above = []) {
  const held = [...(holder?.permissions || []), ...above]
  return (holder?.scoped_permissions || []).filter((p) => !includedBy(p, held))
}

/** `permissions` with every permission they include added, as the server's with_implied. */
export const withIncluded = (permissions) => {
  const list = [...(permissions || [])]
  for (const perm of Object.keys(INCLUDED_BY)) if (!list.includes(perm) && includedBy(perm, list)) list.push(perm)
  return list
}

/** Same members, in any order. */
export const sameSet = (a, b) => [...new Set((a || []).map(String))].sort().join() === [...new Set((b || []).map(String))].sort().join()

export const caLabel = (ca) => ca.descr || ca.common_name || ca.name || `#${ca.id}`

/**
 * The CAs in the order of their hierarchy: each root, then the CAs it signed, depth first.
 * Each row: { ca, depth, below: ids of every CA under it }. A CA whose parent is not listed is a root.
 */
export function caForest(cas) {
  const list = cas || []
  const byId = new Map(list.map((c) => [c.id, c]))
  const children = new Map()
  for (const c of list) {
    const parent = c.parent_id != null && byId.has(c.parent_id) && c.parent_id !== c.id ? c.parent_id : null
    if (!children.has(parent)) children.set(parent, [])
    children.get(parent).push(c)
  }
  const rows = []
  const seen = new Set()
  const walk = (ca, depth) => {
    if (seen.has(ca.id)) return []
    seen.add(ca.id)
    const row = { ca, depth, below: [] }
    rows.push(row)
    for (const child of children.get(ca.id) || []) row.below.push(child.id, ...walk(child, depth + 1))
    return row.below
  }
  for (const root of children.get(null) || []) walk(root, 0)
  // A cycle of parents leaves CAs unreached: listed flat rather than dropped
  for (const c of list) if (!seen.has(c.id)) walk(c, 0)
  return rows
}

/** The CA an approval request names: its column when sent, else its summary's raw id, which may differ. */
export const requestCaId = (req) => req?.ca_id ?? req?.request_summary?.ca_id ?? null

/**
 * Whether write:approvals covers the request: the server's decision_rights when it sent them (it
 * judged the request's own CA), else the CA the request names.
 */
export function decidesOn(req, { canAny, canOnCa }) {
  const rights = req?.decision_rights
  if (rights && typeof rights === 'object') return canAny('write:approvals') && rights.approve !== 'not_in_scope'
  return canOnCa('write:approvals', requestCaId(req))
}

/**
 * The server's reason this user may not decide on `req` (decision_rights), shown even without the
 * buttons; none for an account without write:approvals anywhere, which the page already tells.
 */
export const refusalOf = (req) => {
  const rights = req?.decision_rights
  const reason = (rights && typeof rights === 'object' && (rights.approve || rights.reject)) || null
  return reason === 'no_permission' ? null : reason
}

/**
 * The id of the CA that issued `entity` (a certificate): its `ca_id` when the API gives one, else
 * the CA of `cas` whose refid is its `caref`; null when neither names one.
 */
export function caIdOf(entity, cas) {
  if (!entity) return null
  if (Number.isInteger(entity.ca_id)) return entity.ca_id
  if (!entity.caref) return null
  const ca = (cas || []).find((c) => c.refid === entity.caref)
  return ca ? ca.id : null
}

/** Whether *ca*, or a listed CA under it, keeps its key in an HSM. */
export function treeUsesHsm(ca, cas) {
  const below = caForest(cas).find((row) => row.ca.id === ca?.id)?.below || []
  return [ca, ...(cas || []).filter((c) => below.includes(c.id))].some((c) => c?.uses_hsm)
}

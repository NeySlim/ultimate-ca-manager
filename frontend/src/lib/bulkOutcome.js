/**
 * What a bulk route answered, item by item, and the order a bulk deletion of CAs is sent in.
 */

/** The refused items of a bulk answer, each named and with the server's reason (`failed[].error`). */
export function refusedItems(data, nameOf) {
  return (data?.failed || []).map((entry) => {
    const id = entry && typeof entry === 'object' ? entry.id : entry
    return { id, name: nameOf?.(id) || `#${id}`, reason: (entry && typeof entry === 'object' && entry.error) || '' }
  })
}

/**
 * CA ids, the deepest first: cas/bulk/delete takes them in the order sent and refuses a CA
 * that still has sub-CAs, so a child goes before its parent. `byId` holds the CAs, `parent_id` their link.
 */
export function leavesFirst(ids, byId) {
  const depth = (id) => {
    let n = 0
    const seen = new Set()
    for (let ca = byId.get(id); ca?.parent_id != null && !seen.has(ca.id); ca = byId.get(ca.parent_id)) {
      seen.add(ca.id)
      n += 1
    }
    return n
  }
  return ids.map((id, i) => ({ id, i, d: depth(id) })).sort((a, b) => b.d - a.d || a.i - b.i).map((x) => x.id)
}

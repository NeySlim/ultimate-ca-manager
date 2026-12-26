/** Overview card layout: default order, presets, and the stored preference (`dashboard` key). */
// The mockup's cards (dashCards) and the widgets of the overview study, two per line where they pair
export const CARD_IDS = ['queue', 'health', 'issuance', 'horizon', 'compliance', 'revocation', 'hierarchy', 'activity', 'authorities', 'revocations']
// A card renamed since: a stored layout keeps its place and its visibility under the new id
const RENAMED = { trend: 'issuance' }
// Statistics, folded until asked for on an overview its user never arranged
const DEFAULT_FOLDED = ['issuance', 'revocation', 'hierarchy', 'activity', 'authorities', 'revocations']
export const PRESETS = {
  operator: ['queue', 'health', 'hierarchy', 'horizon'],
  manager: ['compliance', 'horizon', 'hierarchy', 'activity'],
  all: CARD_IDS,
}

/** A stored value reduced to known ids: no duplicate, no unknown id, every card kept in the order. */
export function normalizeLayout(pref) {
  const known = new Set(CARD_IDS)
  const list = (v) => (Array.isArray(v) ? v.map((id) => RENAMED[id] || id).filter((id) => known.has(id)) : [])
  const order = [...new Set(list(pref?.order))]
  for (const id of CARD_IDS) if (!order.includes(id)) order.push(id)
  // A layout arranged before folding existed shows its cards open, as it did
  const folded = Array.isArray(pref?.folded) ? list(pref.folded) : pref?.order || pref?.hidden ? [] : DEFAULT_FOLDED
  // What waits for an action is hidden or shown, never folded
  return { order, hidden: [...new Set(list(pref?.hidden))], folded: [...new Set(folded)].filter((id) => id !== 'queue'),
    queueShowAll: pref?.queueShowAll === true }
}

export function presetLayout(name, current) {
  const cards = PRESETS[name]
  if (!cards) return normalizeLayout(current)
  return normalizeLayout({
    order: cards, hidden: CARD_IDS.filter((id) => !cards.includes(id)), folded: [], queueShowAll: current?.queueShowAll,
  })
}

export const visibleCards = (layout) => layout.order.filter((id) => !layout.hidden.includes(id))

/** True when the cards shown are exactly the preset's, open and in its order. */
export function presetActive(name, layout) {
  const cards = PRESETS[name] || []
  const shown = visibleCards(layout)
  return !shown.some((id) => layout.folded.includes(id)) && shown.length === cards.length && shown.every((id, i) => id === cards[i])
}

/** The card takes the place of `target` in the order; the cards between shift by one. */
export function moveCard(layout, id, target) {
  const from = layout.order.indexOf(id)
  const to = layout.order.indexOf(target)
  if (from < 0 || to < 0 || from === to) return layout
  const order = layout.order.filter((c) => c !== id)
  order.splice(to, 0, id)
  return { ...layout, order }
}

const put = (list, id, on) => [...list.filter((c) => c !== id), ...(on ? [id] : [])]
export const setCardHidden = (layout, id, hidden) => ({ ...layout, hidden: put(layout.hidden, id, hidden) })
export const setCardFolded = (layout, id, folded) => ({ ...layout, folded: put(layout.folded, id, folded) })

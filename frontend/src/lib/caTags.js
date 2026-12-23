/** The free tag of a CA (#499), as the lists offer and filter it. Two spellings by case or by spaces are one tag. */
const keyOf = (tag) => String(tag || '').normalize('NFC').trim().replace(/\s+/g, ' ').toLowerCase()

export const sameTag = (a, b) => keyOf(a) === keyOf(b)

/** The effective tags of the CAs listed, each once, sorted. */
export function tagsOf(cas) {
  const seen = new Map()
  for (const ca of cas || []) {
    const tag = ca?.effective_tag
    if (tag && !seen.has(keyOf(tag))) seen.set(keyOf(tag), tag)
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b))
}

/** tag: null keeps every CA, '' those without a tag. */
export const matchesTag = (ca, tag) => tag == null || sameTag(ca.effective_tag, tag)

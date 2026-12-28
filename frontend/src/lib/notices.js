/**
 * Server notices: what was done on other terms than the ones asked for.
 *
 * A notice is not an error. The request succeeded, and something about it was
 * decided for the caller: a validity shortened by a policy or by the issuing
 * CA's own expiry. The server puts these in `meta.notices`; without showing
 * them, the only trace is a date nobody reads until it matters.
 */

/** The notices carried by a response, or an empty array. */
export function noticesOf(response) {
  const list = response?.meta?.notices
  return Array.isArray(list) ? list.filter(Boolean) : []
}

const LINE_MS = 5000
const LONGEST_MS = 20000
const LINES_SHOWN = 6

/** The warnings of one answer as one message, a line each (raised apart, only the last would be read); past
 * LINES_SHOWN, the number of those left out. *stays*: until it is closed. */
export function showWarnings(lines, showWarning, { stays = false } = {}) {
  const said = [...new Set(lines.filter(Boolean))]
  if (!said.length) return 0
  const cut = said.length - LINES_SHOWN
  const text = [...said.slice(0, LINES_SHOWN), ...(cut > 0 ? [`… (+${cut})`] : [])].join('\n')
  if (stays) showWarning(text, 0)
  else if (said.length === 1) showWarning(text)
  else showWarning(text, Math.min(said.length * LINE_MS, LONGEST_MS))
  return said.length
}

/**
 * Show the notices as a warning.
 *
 * Returns how many were shown, so a caller can keep its success toast quiet
 * when the server had something to say instead.
 */
export function showNotices(response, showWarning) {
  const list = noticesOf(response)
  showWarnings(list, showWarning)
  return list.length
}

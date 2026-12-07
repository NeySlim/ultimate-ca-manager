/**
 * The instance's default theme (#485): the family and mode an administrator set for whoever chose
 * none, the sign-in page included. Read without a session from GET /api/v2/instance-theme and kept in
 * the browser, so the next page opens in it before the answer arrives.
 */
export const FAMILY_IDS = ['atelier', 'aurore', 'sunset', 'metal', 'verre', 'encre', 'phosphore']
export const MODE_IDS = ['system', 'dark', 'light']
export const DEFAULT_INSTANCE_THEME = Object.freeze({ family: 'atelier', mode: 'system' })
const CACHE_KEY = 'ucm-instance-theme'

/** A family and a mode the interface knows, else the default of each. */
export function validInstanceTheme(value) {
  const family = FAMILY_IDS.includes(value?.family) ? value.family : DEFAULT_INSTANCE_THEME.family
  const mode = MODE_IDS.includes(value?.mode) ? value.mode : DEFAULT_INSTANCE_THEME.mode
  return { family, mode }
}

export function readCachedInstanceTheme() {
  try {
    return validInstanceTheme(JSON.parse(localStorage.getItem(CACHE_KEY) || 'null'))
  } catch {
    return { ...DEFAULT_INSTANCE_THEME }
  }
}

export function cacheInstanceTheme(theme) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify(validInstanceTheme(theme)))
  } catch {
    // localStorage unavailable (private browsing)
  }
}

/** The server's value, or null when it cannot be read (the cached one then stays). */
export async function loadInstanceTheme() {
  if (typeof fetch !== 'function') return null
  try {
    const response = await fetch('/api/v2/instance-theme', { credentials: 'same-origin', headers: { Accept: 'application/json' } })
    if (!response.ok) return null
    const body = await response.json()
    return validInstanceTheme({ family: body?.data?.theme_family, mode: body?.data?.theme_mode })
  } catch {
    return null
  }
}

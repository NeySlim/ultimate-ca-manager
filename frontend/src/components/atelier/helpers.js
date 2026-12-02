/**
 * Helpers of the Atelier gabarits (not components): skeleton widths, tone icons, dock heights,
 * and the focus moves the mockup makes after an operation.
 */
export const skWidth = (i, base, spread) => `${base + ((i * 37) % spread)}%`

/** A column's skeleton bar: { width } fixed, or { base, spread } varying from row to row. */
export const barOf = (sk, i) => (sk?.base !== undefined ? skWidth(i, sk.base, sk.spread) : sk?.width)

export const TONE_ICONS = { good: 'check', warn: 'clock', bad: 'warning', muted: 'block' }

/**
 * The bottom dock keeps 210 to 450 px, never more than 60 % of the window height nor than `room`
 * (listRoom), and never less than its floor: its tab bar, heading and section tabs.
 */
export const DOCK_FLOOR = 120
export const heightMax = (room = Infinity) => Math.max(DOCK_FLOOR, Math.min(450, Math.floor(window.innerHeight * 0.6), Math.floor(room)))
export const heightMin = (room = Infinity) => Math.min(210, heightMax(room))

const LIST_ROWS = 3
const ROW = 44
/** The page beside the dock, also when a view draws the dock through its slot (a portal in .dock-slot). */
export const dockPage = (dock) => dock?.closest?.('.stage')?.querySelector(':scope > .page-content') || null

/**
 * The height the bottom dock may take while its page's list keeps its header and three rows in view:
 * the dock's height plus what the list's region holds beyond them. Infinity when the page has no list.
 */
export function listRoom(dock) {
  const content = dockPage(dock)
  if (!content) return Infinity
  const scroll = [...content.querySelectorAll('.table-scroll')].find((el) => el.getClientRects().length > 0)
  if (!scroll) return Infinity
  // Read with the dock at its floor: a dock taller than the room would have crushed the list to nothing.
  // A taller list may clamp the scroll of the list and of every scroller up to the page (Firefox keeps it so):
  // each one is given its scroll back after.
  const scrollers = []
  for (let el = scroll; el; el = el === content ? null : el.parentElement) scrollers.push(el)
  const tops = scrollers.map((el) => el.scrollTop)
  dock.style.height = `${DOCK_FLOOR}px`
  const own = dock.offsetHeight
  const view = scroll.clientHeight
  const head = scroll.querySelector('thead')?.offsetHeight || 0
  const row = [...scroll.querySelectorAll('tbody tr')].find((tr) => tr.cells.length > 1)?.offsetHeight || ROW
  dock.style.removeProperty('height')
  scrollers.forEach((el, i) => { if (el.scrollTop !== tops[i]) el.scrollTop = tops[i] })
  if (!own) return Infinity
  return own + view - head - LIST_ROWS * row
}

export const focusMainTitle = () => requestAnimationFrame(() => document.getElementById('main-title')?.focus())

/** A jump to a settings section: the contents that follow the reading keep it marked until its scroll ends. */
export const SECTION_JUMP = 'ucm:section-jump'
export const holdSection = (id) => window.dispatchEvent(new CustomEvent(SECTION_JUMP, { detail: id }))

/**
 * Scrolls to a settings section and gives its title the focus without moving the page again.
 * `quiet` (a link landing, no key pressed) keeps the focus without its keyboard outline until the title loses it.
 */
export function jumpTo(id, { quiet = false } = {}) {
  const sec = document.getElementById(`set-sec-${id}`)
  if (!sec) return
  holdSection(id)
  sec.scrollIntoView?.({ block: 'start' })
  const title = document.getElementById(`set-title-${id}`)
  if (!title) return
  if (quiet) {
    title.setAttribute('data-quiet-focus', '')
    title.addEventListener('blur', () => title.removeAttribute('data-quiet-focus'), { once: true })
  }
  title.focus({ preventScroll: true })
}

/** Where the focus goes after a queue operation: the action of the row now at the same place, else the history toggle. */
export function workSpot(ids) {
  return [...document.querySelectorAll('.work-row')].findIndex((li) => ids.map(String).includes(li.dataset.workRow))
}
export function focusWork(index) {
  const list = [...document.querySelectorAll('.work-row')]
  const row = list[Math.min(Math.max(index, 0), list.length - 1)]
  ;(row?.querySelector('.work-action .btn:not(:disabled)') || document.getElementById('work-history-toggle') || document.getElementById('main-title'))?.focus()
}

const COLON_HEX = /^[0-9A-F]{2}(:[0-9A-F]{2})+$/i

/** Bytes written as colon hex (a digest, a serial), the only text drawn in equal lines. */
export const isColonHex = (text) => COLON_HEX.test(String(text ?? ''))

// Bytes a line when the room is unknown or wide: 29 characters, a SHA-1 in two lines, a SHA-256 in four
export const HEX_PER_LINE = 10

/**
 * A colon-separated digest in equal lines of at most `room` bytes (10 when unknown): the widest divisor of its
 * length, or lines as even as they can be when no divisor is at least half the room; any other text whole.
 */
export function hexLines(text, room) {
  const value = String(text ?? '')
  if (!COLON_HEX.test(value)) return value
  const bytes = value.split(':')
  const limit = room === undefined || room === null ? HEX_PER_LINE : Math.min(HEX_PER_LINE, Math.max(1, Math.floor(room)))
  let per = bytes.length
  if (per > limit) {
    per = limit
    while (bytes.length % per) per -= 1
    if (per * 2 < limit) per = Math.ceil(bytes.length / Math.ceil(bytes.length / limit))
  }
  const lines = []
  for (let i = 0; i < bytes.length; i += per) lines.push(bytes.slice(i, i + per).join(':') + (i + per < bytes.length ? ':' : ''))
  return lines.join('\n')
}

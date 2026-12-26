/**
 * The console's one listener of Back and Forward. On `window` the listeners run in the order they were added, capture or
 * not: it is added when this module loads, before BrowserRouter mounts, so what it keeps the router never hears.
 */
const takers = []
const onDrawerEntry = () => Boolean(window.history.state?.menuDrawer)

// The console's own steps under way: { to, then }, `to` the number the router gave the entry aimed at, null when it gave
// none. A press made meanwhile takes the browser elsewhere and may cancel the step: it is then made again, once nothing
// has moved for STILL ms, TRIES times at most.
const steps = []
const STILL = 150
const LATE = 1000
const TRIES = 3
let timer = null
let tries = 0
let givingUp = false
const at = () => window.history.state?.idx ?? null
const goal = () => steps.at(-1)?.to ?? null

function made() {
  clearTimeout(timer)
  tries = 0
  for (const { then } of steps.splice(0)) then?.()
}
const wait = (ms, next) => { clearTimeout(timer); timer = setTimeout(next, ms) }

function makeAgain() {
  const from = at()
  if (from === goal()) { made(); return }
  if (from === null || tries === TRIES) {
    // Out of reach: the router takes the page to the address, which no longer moves
    givingUp = true
    window.dispatchEvent(new PopStateEvent('popstate', { state: window.history.state }))
    givingUp = false
    made()
    return
  }
  tries += 1
  window.history.go(goal() - from)
  wait(LATE, () => wait(STILL, makeAgain))
}

function onPop(e) {
  if (givingUp) return
  if (steps.length) {
    const here = at()
    const arrived = goal() === null || here === goal()
    if (arrived || here !== null) {
      e.stopImmediatePropagation()
      if (arrived) made()
      else wait(STILL, makeAgain)
      return
    }
    // An entry of no number, from which no step can be counted: a press like another
    made()
  }
  let kept = false
  // The menu's entry with no menu over the page (Forward, a reload): the page's own is under it, one step back
  if (onDrawerEntry()) {
    kept = true
    // The page's own is then a press like another: the page shown may not be that one
    stepUnheard(-1, () => window.dispatchEvent(new PopStateEvent('popstate', { state: window.history.state })))
  } else kept = [...takers].some((take) => take(e))
  if (kept) e.stopImmediatePropagation()
}

if (typeof window !== 'undefined') {
  window.addEventListener('popstate', onPop)
  if (onDrawerEntry()) window.history.back()
}

/** `take(event)` is asked first, before those already there: true keeps the event from them and from the router. Returns its removal. */
export function takePops(take) {
  takers.unshift(take)
  return () => { takers.splice(takers.indexOf(take), 1) }
}

/** A step of the console's own, unheard by the rest; `then` runs once it is made. */
export function stepUnheard(delta, then) {
  const from = goal() ?? at()
  const to = from === null ? null : from + delta
  steps.push({ to, then })
  window.history.go(delta)
  // One the browser never answers
  if (to !== null) wait(LATE, () => wait(STILL, makeAgain))
}

/** `fn()` once the history no longer moves: at once with no step under way. */
export function whenStill(fn) {
  if (!steps.length) { fn(); return }
  steps.push({ to: goal(), then: fn })
  // A step that cannot be told to have failed holds nothing for ever
  if (goal() === null) wait(LATE, made)
}

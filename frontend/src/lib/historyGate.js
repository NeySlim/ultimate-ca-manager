/**
 * The console's one listener of Back and Forward. On `window` the listeners run in the order they were added, capture or
 * not: it is added when this module loads, before BrowserRouter mounts, so what it keeps the router never hears.
 */
const steps = []
const takers = []
const onDrawerEntry = () => Boolean(window.history.state?.menuDrawer)

function onPop(e) {
  const step = steps.shift()
  let kept = Boolean(step)
  if (step) step.then?.()
  // The menu's entry with no menu over the page (Forward, a reload): the page's own is under it, one step back
  else if (onDrawerEntry()) {
    kept = true
    window.history.back()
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
  steps.push({ then })
  window.history.go(delta)
}

/** Shows a field and gives it the focus: a folded part opens on the `invalid` event it hears from its fields. */
export function revealField(field) {
  field.dispatchEvent(new Event('invalid', { cancelable: true }))
  // Two frames: the fold opens, and a dialog that closes gives its focus back first
  requestAnimationFrame(() => requestAnimationFrame(() => {
    field.scrollIntoView?.({ block: 'center' })
    field.focus({ preventScroll: true })
  }))
}

// A segmented choice or a list carries the id on a group: its first control takes the focus
const controlOf = (el) => (el.matches('input,select,textarea,button') ? el : el.querySelector('input,select,textarea,button') || el)
const FIND_MS = 6000

/**
 * Waits for the field `id` (else the first of `nearIds`, once the section is drawn without it) and reveals it; gives
 * up after a while or at the first gesture. Returns what stops the wait.
 */
export function revealWhenDrawn(root, id, nearIds = []) {
  let observer = null
  const events = ['keydown', 'pointerdown', 'wheel']
  const stop = () => {
    observer?.disconnect()
    clearTimeout(timer)
    events.forEach((e) => window.removeEventListener(e, stop))
  }
  const look = () => {
    const el = [id, ...nearIds].map((name) => document.getElementById(name)).find(Boolean)
    if (!el || !root.contains(el)) return
    stop()
    revealField(controlOf(el))
  }
  const timer = setTimeout(stop, FIND_MS)
  events.forEach((e) => window.addEventListener(e, stop, { passive: true }))
  observer = new MutationObserver(look)
  observer.observe(root, { childList: true, subtree: true })
  look()
  return stop
}

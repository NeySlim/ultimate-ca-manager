/**
 * Code-only prefetch of the menu pages: at idle once the current page is ready, and when an entry is hovered
 * or focused. Only pages the account's menu shows, nothing on a data-saving connection, never an API call,
 * and a failure is silent (Page.prefetch, not the reloading preload).
 */
import { pages } from './pages'
import { MODULES, isVisible } from './registry'

const saveData = () => !!(typeof navigator !== 'undefined' && navigator.connection && navigator.connection.saveData)

/** Fetch one page's chunk when `can` sees it; true when a prefetch was started. */
export function prefetchModule(id, can) {
  const mod = MODULES.find(m => m.id === id)
  const page = pages[id]
  if (!mod || !page || saveData() || !isVisible(mod, can)) return false
  page.prefetch()
  return true
}

/** Prefetch every visible page one by one at idle; returns the cancel. */
export function prefetchMenuAtIdle(can) {
  if (saveData()) return () => {}
  const queue = MODULES.filter(m => isVisible(m, can)).map(m => m.id)
  let handle = null
  let cancelled = false
  const useIdle = typeof window !== 'undefined' && typeof window.requestIdleCallback === 'function'
  const schedule = (fn) => { handle = useIdle ? window.requestIdleCallback(fn) : setTimeout(fn, 200) }
  const step = () => {
    if (cancelled) return
    const id = queue.shift()
    if (id === undefined) return
    prefetchModule(id, can)
    schedule(step)
  }
  schedule(step)
  return () => {
    cancelled = true
    if (handle == null) return
    if (useIdle) window.cancelIdleCallback?.(handle)
    else clearTimeout(handle)
  }
}

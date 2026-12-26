/**
 * The question asked before a form with changes pending is left: a link, a script's navigation, the
 * browser's Back; a reload or a close of the tab is the browser's own question. The console runs under
 * BrowserRouter, which has no blocker: its navigator is held while `active`, and Back is undone.
 */
import { useContext, useEffect, useRef, useState } from 'react'
import { UNSAFE_NavigationContext as NavigationContext, parsePath, useLocation } from 'react-router'
import { stepUnheard, takePops, whenStill } from '../lib/historyGate'
import { useUnloadGuard } from './useSaveParts'

const viewOf = (search) => {
  const params = new URLSearchParams(search || '')
  return params.get('tab') || params.get('section') || ''
}

/** Another page, or another tab of the same page; a sort, a filter or a hash stays on the view. */
export const leavesView = (from, to) => (to.pathname ?? from.pathname) !== from.pathname || viewOf(from.search) !== viewOf(to.search)

export function useLeaveGuard(active, leaves = leavesView) {
  const { navigator } = useContext(NavigationContext)
  const location = useLocation()
  const here = useRef(location)
  here.current = location
  // Where the shown entry stands in the browser's history, as the router numbers it
  const entry = useRef(null)
  useEffect(() => { entry.current = window.history.state?.idx ?? null }, [location])
  const [blocked, setBlocked] = useState(null)
  const passing = useRef(false)
  useUnloadGuard(active)

  useEffect(() => {
    if (!active) return undefined
    // A way out was given for what was pending then, not for this change
    passing.current = false
    const { push, replace } = navigator
    const hold = (go) => (to, ...rest) => {
      const target = typeof to === 'string' ? parsePath(to) : to
      if (passing.current || !leaves(here.current, target)) return go(to, ...rest)
      return setBlocked({ go: () => go(to, ...rest) })
    }
    navigator.push = hold(push)
    navigator.replace = hold(replace)
    // The entry left is put back, then the question asked; an entry the router did not number is taken for a Back
    const release = takePops(() => {
      const delta = (window.history.state?.idx ?? entry.current - 1) - entry.current
      if (passing.current || !delta || !leaves(here.current, window.location)) return false
      stepUnheard(-delta)
      setBlocked({ go: () => window.history.go(delta) })
      return true
    })
    return () => {
      navigator.push = push
      navigator.replace = replace
      release()
    }
  }, [active, navigator, leaves])

  // The view the answer led to: a page still mounted there asks again at its next change
  useEffect(() => { passing.current = false }, [location])

  const pass = (go) => {
    passing.current = true
    setBlocked(null)
    // Counted from the page's own entry, once back on it
    if (go) whenStill(go)
  }
  return {
    active,
    blocked: Boolean(blocked),
    stay: () => setBlocked(null),
    proceed: () => pass(blocked?.go),
    /** `go()`, asked first while something is pending: for a step that touches the form before it navigates. */
    ask: (go) => (active ? setBlocked({ go }) : go()),
    /** `go()` without the question: what was pending is gone. */
    pass,
  }
}

export default useLeaveGuard

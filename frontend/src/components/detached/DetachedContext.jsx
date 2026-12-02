/**
 * The detached windows of the console: objects (a certificate, an authority, a request) and
 * comparisons shown in floating windows over the pages, several at once, the last touched in
 * front. Their list, order, geometry and maximized state last the browser session (sessionStorage);
 * a window reopened later takes back its place. None on a phone (800 px and under): the list stays, unseen.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useMobile } from '../../contexts/MobileContext'
import { useAuth } from '../../contexts/AuthContext'
import { cascadeRect, clampRect, viewport, workArea } from './geometry'
import { DetachedContext, windowKey } from './useDetached'

const KEY = 'ucm-detached'

// The size a window opens at, by kind: a comparison takes the width of its columns
const SIZES = {
  compare: (view) => ({ w: Math.min(1120, view.w - 120), h: Math.min(820, view.h - 140) }),
  default: (view) => ({ w: Math.min(620, view.w - 120), h: Math.min(560, view.h - 140) }),
}

// The windows keep the order they opened in (the DOM never moves under a click); `z` says which is in front
const topZ = (windows) => windows.reduce((m, w) => Math.max(m, w.z || 0), 0)
function raise(s, key) {
  const w = s.windows.find((x) => x.key === key)
  const top = topZ(s.windows)
  if (!w || (w.z === top && s.windows.filter((x) => x.z === top).length === 1)) return s
  return { ...s, windows: s.windows.map((x) => (x === w ? { ...x, z: top + 1 } : x)) }
}

// A window's own identity (`uid`), kept when its object is replaced: React keeps it mounted, focus included
let lastUid = 0
const newUid = () => `w${Date.now().toString(36)}-${++lastUid}`

// `rects`: the places the user chose, never rewritten by the browser's size (the layer fits them to it when it draws);
// `maxed` marks the maximized windows, their `rects` the place a restore gives back
const EMPTY = { windows: [], rects: {}, maxed: {} }

const isRect = (r) => !!r && ['x', 'y', 'w', 'h'].every((k) => Number.isFinite(r[k]))

function readStored() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) || 'null')
    if (saved && Array.isArray(saved.windows) && saved.rects && typeof saved.rects === 'object') {
      const rects = Object.fromEntries(Object.entries(saved.rects).filter(([, r]) => isRect(r)))
      // A window without a place could never be drawn nor opened again: it goes with its place
      const windows = saved.windows.filter((w) => w && Object.hasOwn(rects, w.key))
      return { ...saved, windows, rects, maxed: saved.maxed && typeof saved.maxed === 'object' ? saved.maxed : {} }
    }
  } catch { /* storage refused or garbled: start empty */ }
  return EMPTY
}

export function DetachedProvider({ children }) {
  const { isMobile } = useMobile()
  const auth = useAuth()
  const signedIn = !!auth?.isAuthenticated
  const [state, setState] = useState(readStored)
  const now = useRef(state)
  now.current = state
  const openers = useRef(new Map())
  // A window that asked to come forward takes the focus once drawn
  const [focusKey, setFocusKey] = useState(null)

  useEffect(() => {
    try { sessionStorage.setItem(KEY, JSON.stringify(state)) } catch { /* private mode */ }
  }, [state])

  // Nothing stays open across a sign-out; the session still being checked at load is not one
  const wasSignedIn = useRef(signedIn)
  useEffect(() => {
    if (wasSignedIn.current && !signedIn) setState(EMPTY)
    wasSignedIn.current = signedIn
  }, [signedIn])

  const open = useCallback((kind, ids, { title = '' } = {}) => {
    const key = windowKey(kind, ids)
    openers.current.set(key, document.activeElement)
    setState((s) => {
      if (s.windows.some((w) => w.key === key)) return raise(s, key)
      // A window reopened takes back the place chosen; a new one opens in the cascade, in the work area
      const rect = s.rects[key] || cascadeRect(s.windows.length, (SIZES[kind] || SIZES.default)(viewport()), workArea())
      return { ...s, windows: [...s.windows, { key, uid: newUid(), kind, ids: [].concat(ids), title, z: topZ(s.windows) + 1 }], rects: { ...s.rects, [key]: rect } }
    })
    setFocusKey(key)
    return key
  }, [])

  const close = useCallback((key) => {
    setState((s) => ({ ...s, windows: s.windows.filter((w) => w.key !== key) }))
    const back = openers.current.get(key)
    openers.current.delete(key)
    requestAnimationFrame(() => {
      if (back?.isConnected && back.getClientRects().length) back.focus()
    })
  }, [])

  const front = useCallback((key, { focus = false } = {}) => {
    setState((s) => raise(s, key))
    if (focus) setFocusKey(key)
  }, [])

  // A move stores the new corner only: the size chosen stays, whatever size a smaller browser draws it at
  const place = useCallback((key, rect, { move = false } = {}) => {
    setState((s) => {
      const kept = s.rects[key]
      const next = move && kept ? { ...kept, x: Math.round(rect.x), y: Math.round(rect.y) } : clampRect(rect, workArea())
      return { ...s, rects: { ...s.rects, [key]: next } }
    })
  }, [])

  // Maximized or restored, the window comes in front; its restored place is never touched
  const toggleMax = useCallback((key) => {
    setState((s) => {
      const maxed = { ...s.maxed }
      if (maxed[key]) delete maxed[key]
      else maxed[key] = true
      return raise({ ...s, maxed }, key)
    })
  }, [])

  const retitle = useCallback((key, title) => {
    setState((s) => (s.windows.some((w) => w.key === key && w.title !== title)
      ? { ...s, windows: s.windows.map((w) => (w.key === key ? { ...w, title } : w)) } : s))
  }, [])

  // An authority picked inside its window replaces it there, as a page would
  const replace = useCallback((key, ids) => {
    const w = now.current.windows.find((x) => x.key === key)
    if (!w) return
    const next = windowKey(w.kind, ids)
    if (next === key) return
    // The opener of the window replaced is the one its close gives the focus back to
    if (!openers.current.has(next) && openers.current.has(key)) openers.current.set(next, openers.current.get(key))
    openers.current.delete(key)
    if (now.current.windows.some((x) => x.key === next)) {
      setState((s) => raise({ ...s, windows: s.windows.filter((x) => x.key !== key) }, next))
      setFocusKey(next)
      return
    }
    setState((s) => {
      const maxed = { ...s.maxed }
      if (maxed[key]) maxed[next] = true
      else delete maxed[next]
      return {
        windows: s.windows.map((x) => (x.key === key ? { ...x, key: next, ids: [].concat(ids), title: '' } : x)),
        rects: { ...s.rects, [next]: s.rects[key] },
        maxed,
      }
    })
    // Its control that had the focus may go with the former object: the window then takes it
    requestAnimationFrame(() => {
      const at = document.activeElement
      if (!at || at === document.body || !at.isConnected) setFocusKey(next)
    })
  }, [])

  const value = useMemo(() => ({
    available: !isMobile,
    windows: state.windows,
    rects: state.rects,
    maxed: state.maxed,
    focusKey,
    clearFocus: () => setFocusKey(null),
    open, close, front, place, toggleMax, retitle, replace,
  }), [isMobile, state, focusKey, open, close, front, place, toggleMax, retitle, replace])

  return <DetachedContext.Provider value={value}>{children}</DetachedContext.Provider>
}

export { useDetached } from './useDetached'

/**
 * Inspector: the certificates open in the Certificates zone's dock, the active one and the dock
 * geometry. An object opened from any page goes to the zone that draws it (ZONES), as the
 * mockup's openCert() and navigate(). Position and size follow the user (server preference
 * `inspector`), with a local copy when the server is unreachable; every page's dock reads them
 * (DockPreferenceContext), as the mockup's one state.dock.
 */
import { createContext, useContext, useState, useCallback, useRef, useEffect, useMemo } from 'react'
import { useInRouterContext, useLocation, useNavigate } from 'react-router'
import { useAuth } from './AuthContext'
import { arePreferencesLoaded, getPreferences, persistPreference, subscribePreferences } from '../stores/userPreferencesStore'
import { pageOf } from '../lib/pageOf'
import { DOCK_DEFAULTS, DOCK_LIST_WIDTH, DockPreferenceContext } from '../components/atelier/dockSide'

const InspectorContext = createContext(null)

export const MAX_OPEN = 8
export const SIZE_LIMITS = { height: [200, 4000], width: [360, 720] }
const DEFAULTS = DOCK_DEFAULTS
const PREFS_KEY = 'ucm-inspector-prefs'
// The module docks' former per-browser geometry, carried over once into the account preference
const LEGACY_DOCK = { position: 'ucm-atelier-dock-side', height: 'ucm-atelier-dock-height', width: 'ucm-atelier-dock-width' }

const keyOf = (type, id) => `${type}:${id}`
// The dock a zone draws
const DOCKS = '#inspector'
// Per type, the page whose dock draws it and the route that opens it there; `page`: docked in place on it
const ZONES = {
  certificate: { page: '/certificates', to: (id) => `/certificates/${encodeURIComponent(id)}` },
  ca: { to: (id) => `/cas?authority=${encodeURIComponent(id)}` },
  truststore: { to: (id) => `/truststore/${encodeURIComponent(id)}` },
}

// Keep only what the server would accept; anything else falls back to the default
export function cleanGeometry(raw) {
  const out = {}
  if (!raw || typeof raw !== 'object') return out
  if (raw.position === 'bottom' || raw.position === 'right') out.position = raw.position
  for (const k of ['height', 'width']) {
    const [lo, hi] = SIZE_LIMITS[k]
    if (Number.isInteger(raw[k]) && raw[k] >= lo && raw[k] <= hi) out[k] = raw[k]
  }
  return out
}

// Up to 3.15 the default width was saved with any change: alone it is no choice. `width_set` marks the one the user made
function readSaved(raw) {
  const out = cleanGeometry(raw)
  if (out.width === DOCK_LIST_WIDTH && raw.width_set !== true) delete out.width
  return out
}
const toSave = ({ position, height, width }) => ({
  position, height, ...(width && { width }), ...(width === DOCK_LIST_WIDTH && { width_set: true }),
})
// The account's choice wins whole: where it has no width, one this browser kept is not its own
const withAccount = (own, server) => (Object.keys(server).length ? { ...own, width: undefined, ...server } : own)

function readLocal() {
  try { return readSaved(JSON.parse(localStorage.getItem(PREFS_KEY))) } catch { return {} }
}
// Off unless this browser set it: the open objects stay across pages, as the mockup's state.opened
function readLocalCloseOnNav() {
  try { return JSON.parse(localStorage.getItem(PREFS_KEY))?.closeOnNav ?? false } catch { return false }
}
// null when this browser holds none of the former keys
function readLegacyDock() {
  let found = false
  const raw = {}
  for (const [k, key] of Object.entries(LEGACY_DOCK)) {
    try {
      const v = localStorage.getItem(key)
      if (v === null) continue
      found = true
      raw[k] = JSON.parse(v)
    } catch { /* storage unavailable or value unreadable: that one is not carried over */ }
  }
  return found ? readSaved(raw) : null
}
function dropLegacyDock() {
  try { for (const key of Object.values(LEGACY_DOCK)) localStorage.removeItem(key) } catch { /* storage unavailable */ }
}
function writeLocal(patch) {
  try {
    const cur = JSON.parse(localStorage.getItem(PREFS_KEY)) || {}
    localStorage.setItem(PREFS_KEY, JSON.stringify({ ...cur, ...patch }))
  } catch { /* storage unavailable: the server copy still applies */ }
}

// Holds the router's navigate and current page for the provider, when it sits inside a router
function NavigateCapture({ into, page }) {
  into.current = useNavigate()
  page.current = pageOf(useLocation().pathname)
  return null
}

export function InspectorProvider({ children }) {
  const { isAuthenticated } = useAuth()
  const inRouter = useInRouterContext()
  const navigateRef = useRef(null)
  const pageRef = useRef(null)
  const [opened, setOpened] = useState([])
  const [activeKey, setActiveKey] = useState(null)
  const [geometry, setGeometry] = useState(() => withAccount({ ...DEFAULTS, ...readLegacyDock(), ...readLocal() }, readSaved(getPreferences().inspector)))
  const [closeOnNav, setCloseOnNav] = useState(readLocalCloseOnNav)
  const [focusToken, setFocusToken] = useState(0)
  // Folded to its tab strip; any opening unfolds it (session only, like the active object)
  const [collapsed, setCollapsed] = useState(false)
  const origins = useRef(new Map())
  const openedRef = useRef([])
  const geometryRef = useRef(geometry)
  const activeRef = useRef(null)
  activeRef.current = activeKey

  // `persist: false` follows a drag in progress; the last call of the drag persists
  const updateGeometry = useCallback((patch, { persist = true } = {}) => {
    const cur = geometryRef.current
    const next = { ...cur, ...cleanGeometry({ ...cur, ...patch }) }
    geometryRef.current = next
    setGeometry(next)
    if (!persist) return
    writeLocal({ width: undefined, width_set: undefined, ...toSave(next) })
    persistPreference('inspector', toSave(next))
  }, [])

  // The server copy arrives after sign-in and wins over the local one. Once it is loaded, the
  // former per-browser keys of the module docks go: they become the account's choice if it has none
  useEffect(() => {
    const apply = (prefs) => {
      const server = readSaved(prefs.inspector)
      if (Object.keys(server).length) {
        geometryRef.current = withAccount(geometryRef.current, server)
        setGeometry(geometryRef.current)
      }
      if (!arePreferencesLoaded()) return
      const legacy = readLegacyDock()
      if (!legacy) return
      dropLegacyDock()
      const carried = { ...legacy, ...readLocal() }
      if (!Object.keys(server).length && Object.keys(carried).length) updateGeometry(carried)
    }
    if (arePreferencesLoaded()) apply(getPreferences())
    return subscribePreferences(apply)
  }, [updateGeometry])

  // The object opened takes the place of the one shown; those kept open (toggleKept, or `keep`) stay beside it.
  // `origin` names the control to refocus on close when it is not the one focused now (the palette)
  const openEntity = useCallback((type, entityId, { data, origin, keep = false } = {}) => {
    const zone = ZONES[type]
    if (entityId == null || !zone) return
    // Off its zone's page the object goes there; that page docks it (the Authorities page beside its tree)
    if (navigateRef.current && (!zone.page || pageRef.current !== zone.page)) {
      navigateRef.current(zone.to(entityId))
      return
    }
    if (!zone.page) return
    const key = keyOf(type, entityId)
    const from = origin || document.activeElement
    // Reopening replaces the origin, unless the focus is on body or in the dock (then the old one stays)
    if (from && from !== document.body && !from.closest?.(DOCKS)) origins.current.set(key, from)
    if (!openedRef.current.some((o) => o.key === key)) {
      const next = [...openedRef.current.filter((o) => o.kept), { key, type, entityId, data: data || null, kept: keep }]
      openedRef.current = next.length > MAX_OPEN ? next.slice(next.length - MAX_OPEN) : next
      // An object replaced, or pushed out by the limit, takes its origin with it
      for (const k of [...origins.current.keys()]) if (!openedRef.current.some((o) => o.key === k)) origins.current.delete(k)
      setOpened(openedRef.current)
    }
    setActiveKey(key)
    setCollapsed(false)
    setFocusToken((n) => n + 1)
  }, [])

  const closeEntity = useCallback((key) => {
    const list = openedRef.current
    const idx = list.findIndex((o) => o.key === key)
    if (idx < 0) return
    const next = list.filter((o) => o.key !== key)
    const origin = origins.current.get(key)
    origins.current.delete(key)
    const focused = document.activeElement
    const focusInDock = !focused || focused === document.body || !!focused.closest?.(DOCKS)
    openedRef.current = next
    setOpened(next)
    setActiveKey((cur) => (cur === key ? (next[Math.min(idx, next.length - 1)]?.key ?? null) : cur))
    // Last object closed: the focus goes back to the control that opened it
    if (!next.length && origin?.isConnected) queueMicrotask(() => origin.focus())
    // Another object stays open: the active tab takes the focus if the closed object
    // held it or the focus sat in the dock (an inactive tab's own close button)
    else if (next.length && (key === activeRef.current || focusInDock)) setFocusToken((n) => n + 1)
  }, [])

  // refocus: Escape and the close button always give the focus back to the opener, as the mockup
  const closeAll = useCallback(({ refocus = false } = {}) => {
    // The opener of the active object, else the latest one still in the page, gets the focus back
    const cands = [origins.current.get(activeRef.current), ...[...origins.current.values()].reverse()]
    const origin = cands.find((o) => o?.isConnected)
    origins.current.clear()
    // Focus the operator moved elsewhere (a link, a field) is left alone; a control
    // that closes the inspector goes away with it and does not count
    const focused = document.activeElement
    const free = !focused || focused === document.body || !focused.isConnected
      || !!focused.closest?.(DOCKS)
    if (origin && (free || refocus)) queueMicrotask(() => origin.focus())
    openedRef.current = []
    setOpened([])
    setActiveKey(null)
    setCollapsed(false)
  }, [])

  const setEntityData = useCallback((key, data) => {
    openedRef.current = openedRef.current.map((o) => (o.key === key ? { ...o, data } : o))
    setOpened(openedRef.current)
  }, [])

  const toggleKept = useCallback((key) => {
    openedRef.current = openedRef.current.map((o) => (o.key === key ? { ...o, kept: !o.kept } : o))
    setOpened(openedRef.current)
  }, [])

  const toggleCloseOnNav = useCallback(() => {
    setCloseOnNav((prev) => { writeLocal({ closeOnNav: !prev }); return !prev })
  }, [])

  // Nothing stays open across a sign-out
  useEffect(() => { if (!isAuthenticated) closeAll() }, [isAuthenticated, closeAll])

  const value = useMemo(() => ({
    opened, activeKey, setActiveKey, openEntity, closeEntity, closeAll, setEntityData, toggleKept,
    openCount: opened.length, focusToken,
    ...geometry, setGeometry: updateGeometry,
    closeOnNav, toggleCloseOnNav, collapsed, setCollapsed,
  }), [opened, activeKey, openEntity, closeEntity, closeAll, setEntityData, toggleKept, focusToken, geometry, updateGeometry, closeOnNav, toggleCloseOnNav, collapsed])
  const dock = useMemo(() => ({ ...geometry, setGeometry: updateGeometry, collapsed, setCollapsed }), [geometry, updateGeometry, collapsed])

  return (
    <InspectorContext.Provider value={value}>
      <DockPreferenceContext.Provider value={dock}>
        {inRouter && <NavigateCapture into={navigateRef} page={pageRef} />}
        {children}
      </DockPreferenceContext.Provider>
    </InspectorContext.Provider>
  )
}

export function useInspector() {
  const ctx = useContext(InspectorContext)
  if (!ctx) throw new Error('useInspector must be used within InspectorProvider')
  return ctx
}

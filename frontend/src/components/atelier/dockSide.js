import { createContext, useContext, useState } from 'react'

/** Set by the Zone: the dock tells it where it stands, 'right' of the page, 'cover' over it, null under it. */
export const DockSideContext = createContext(null)

// Beside the panel a list keeps its name, state and expiry in view: under this width the panel covers it
export const LIST_MIN = 560
// The panel's own width, and the gap between the two (maquette.css: margin-left of the anchored inspector)
export const DOCK_WIDTH = [360, 720]
export const DOCK_GAP = 16

/** The width the panel may take beside the list on a stage `stage` px wide; 0: no room for both. */
export const widthBeside = (stage) => {
  const room = Math.min(DOCK_WIDTH[1], Math.floor(stage) - DOCK_GAP - LIST_MIN)
  return room >= DOCK_WIDTH[0] ? room : 0
}

// The defaults: a column beside the list; a 278 px band when the account puts it at the bottom. No width: the
// user set none, and the panel takes the one its content asks for, of the two below
export const DOCK_DEFAULTS = { position: 'right', height: 278 }
export const DOCK_LIST_WIDTH = 460
// A panel that shows a PEM: 64 characters of 8 px at most, the frame and a scroll bar
export const DOCK_PEM_WIDTH = 584
/** Given by the dock to a PEM frame (PemFrame), which tells it that it shows one. */
export const DockPemContext = createContext(null)

/** The one dock preference of the user (position, height, width, fold), held by InspectorProvider. */
export const DockPreferenceContext = createContext(null)

/** The user's dock preference; outside an InspectorProvider (an isolated render), a state of its own. */
export function useDockPreference() {
  const held = useContext(DockPreferenceContext)
  const [own, setOwn] = useState(DOCK_DEFAULTS)
  const [ownCollapsed, setOwnCollapsed] = useState(false)
  if (held) return held
  return { ...own, setGeometry: (patch) => setOwn((cur) => ({ ...cur, ...patch })), collapsed: ownCollapsed, setCollapsed: setOwnCollapsed }
}

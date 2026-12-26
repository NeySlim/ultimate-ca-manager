import { createContext } from 'react'

/**
 * What the detail panel adds to its object's « … » menu, { label, items, claim }: set by the Dock, handed by DockBody
 * to the heading's actions alone. The menu that draws them claims them; without one the Dock keeps a menu of its own.
 */
export const PanelOptionsContext = createContext(null)
export const HeadingOptionsContext = createContext(null)

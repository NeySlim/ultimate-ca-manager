import { createContext } from 'react'

/** Set by the shell: { label, current, tabs: [{ id, labelKey, to }] }, the pages that share the menu entry of the one shown; null when it is alone. */
export const PageTabsContext = createContext(null)

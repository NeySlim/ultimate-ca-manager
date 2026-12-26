/**
 * The side menu's form: whole, or folded to its icons (`rail`) by the account's choice or because the window
 * is under 1200 px. The choice is the `sidebar_collapsed` preference; a copy in the browser draws the first frame.
 */
import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { arePreferencesLoaded, getPreferences, persistPreference, subscribePreferences } from '../../stores/userPreferencesStore'

// Under this width the page needs the menu's room
const NARROW = '(max-width: 1199px)'
// The stylesheets' phone, whatever layout the account forces
const PHONE = '(max-width: 800px)'
const KEY = 'ucm-side-menu-folded'

const useMedia = (text) => useSyncExternalStore((cb) => {
  const q = window.matchMedia?.(text)
  q?.addEventListener?.('change', cb)
  return () => q?.removeEventListener?.('change', cb)
}, () => !!window.matchMedia?.(text)?.matches, () => false)
const readLocal = () => { try { return localStorage.getItem(KEY) === '1' } catch { return false } }
const writeLocal = (on) => { try { localStorage.setItem(KEY, on ? '1' : '0') } catch { /* storage unavailable: the account's copy applies */ } }
const read = () => (arePreferencesLoaded() ? getPreferences().sidebar_collapsed === true : readLocal())

/** { rail, narrow, phone, toggle }: narrow, the menu stays folded and its button opens the drawer; on a phone, the drawer alone. */
export function useSideMenu() {
  const narrow = useMedia(NARROW)
  const phone = useMedia(PHONE)
  const [folded, setFolded] = useState(read)
  useEffect(() => {
    const apply = () => {
      const on = read()
      setFolded(on)
      if (arePreferencesLoaded()) writeLocal(on)
    }
    apply()
    return subscribePreferences(apply)
  }, [])
  const toggle = useCallback(() => {
    const on = !read()
    writeLocal(on)
    setFolded(on)
    persistPreference('sidebar_collapsed', on)
  }, [])
  return { rail: narrow || folded, narrow, phone, toggle }
}

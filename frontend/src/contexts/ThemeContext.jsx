import { createContext, useContext, useState, useEffect, useCallback } from 'react'
import { subscribePreferences, persistPreference, getPreferences, arePreferencesLoaded } from '../stores/userPreferencesStore'
import { cacheInstanceTheme, loadInstanceTheme, readCachedInstanceTheme, validInstanceTheme } from '../lib/instanceTheme'

// Colours live in styles/tokens.css, selected by data-theme / data-mode on <html>.
// Here only what the pickers need: id, name, label key and a per-mode preview (surface, accent).
const family = (id, name, dark, light) => ({
  id, name, nameKey: `settings.themeFamilies.${id}`,
  swatch: { dark: { surface: dark[0], accent: dark[1] }, light: { surface: light[0], accent: light[1] } },
})
const themeFamilies = {
  atelier: family('atelier', 'Atelier', ['#202c3c', '#86b8ff'], ['#e6edf6', '#1d55bc']),
  aurore: family('aurore', 'Aurore', ['#1a2036', '#a5b4ff'], ['#eef0f8', '#3742bd']),
  sunset: family('sunset', 'Sunset', ['#37221b', '#ffa15a'], ['#fbe8da', '#a8410a']),
  metal: family('metal', 'Metal', ['#292d32', '#d2dbe4'], ['#e2e6ea', '#2b3640']),
  verre: family('verre', 'Verre', ['#152e35', '#7fe6f2'], ['#f1f4fc', '#0a6378']),
  encre: family('encre', 'Encre', ['#2e2a23', '#aac0f6'], ['#ece4d4', '#1f3a8a']),
  phosphore: family('phosphore', 'Phosphore', ['#132618', '#5dff8f'], ['#e3eedc', '#0f6a2e']),
}
const MODES = ['system', 'dark', 'light']

// A stored family that no longer exists (gray, purple of 2.x) reads as Atelier; Sunset of 2.x is back
const normalizeFamily = (id) => (Object.prototype.hasOwnProperty.call(themeFamilies, id) ? id : 'atelier')

const ThemeContext = createContext()

// The browser's own choice, read at the first render: a page the server drew is not repainted first.
// Before format 2 the defaults (atelier, system) were written whether chosen or not: they read as no choice.
const FORMAT_KEY = 'ucm-theme-v'
function savedChoice() {
  try {
    const legacy = localStorage.getItem(FORMAT_KEY) !== '2'
    const storedFamily = localStorage.getItem('ucm-theme-family')
    const storedMode = localStorage.getItem('ucm-theme-mode')
    const family = storedFamily && !(legacy && storedFamily === 'atelier') ? normalizeFamily(storedFamily) : null
    const mode = MODES.includes(storedMode) && !(legacy && storedMode === 'system') ? storedMode : null
    return { family, mode }
  } catch {
    return { family: null, mode: null }
  }
}
const systemMode = () => (typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches === false ? 'light' : 'dark')

export function ThemeProvider({ children }) {
  // The account's or the browser's own choice, null where it follows the instance's default
  const [ownFamily, setOwnFamily] = useState(() => savedChoice().family)
  const [ownMode, setOwnMode] = useState(() => savedChoice().mode)
  const [instanceTheme, setInstanceThemeState] = useState(readCachedInstanceTheme)
  // An explicit choice wins, family and mode each on its own
  const themeFamily = ownFamily ?? instanceTheme.family
  const mode = ownMode ?? instanceTheme.mode
  const [resolvedMode, setResolvedMode] = useState(() => (mode === 'system' ? systemMode() : mode))

  // Listen to system preference changes
  useEffect(() => {
    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)')
    const updateResolvedMode = () => setResolvedMode(mode === 'system' ? (mediaQuery.matches ? 'dark' : 'light') : mode)
    updateResolvedMode()
    mediaQuery.addEventListener('change', updateResolvedMode)
    return () => mediaQuery.removeEventListener('change', updateResolvedMode)
  }, [mode])

  // The instance's default, read once: the sign-in page and an account without a choice take it
  useEffect(() => {
    let live = true
    loadInstanceTheme().then((theme) => {
      if (!live || !theme) return
      cacheInstanceTheme(theme)
      setInstanceThemeState((prev) => (prev.family === theme.family && prev.mode === theme.mode ? prev : theme))
    })
    return () => { live = false }
  }, [])

  // Apply theme: the palette is CSS, keyed on these two attributes.
  useEffect(() => {
    const root = document.documentElement
    root.setAttribute('data-theme', themeFamily)
    root.setAttribute('data-mode', resolvedMode)
  }, [themeFamily, resolvedMode])

  // The browser keeps the own choice only; a value it follows is not stored
  useEffect(() => {
    try {
      localStorage.setItem(FORMAT_KEY, '2')
      if (ownFamily) localStorage.setItem('ucm-theme-family', ownFamily)
      else localStorage.removeItem('ucm-theme-family')
      if (ownMode) localStorage.setItem('ucm-theme-mode', ownMode)
      else localStorage.removeItem('ucm-theme-mode')
    } catch {
      // localStorage unavailable
    }
  }, [ownFamily, ownMode])

  // Server-side preferences (issue #73): on each prefs change, sync local
  // theme state. Triggered when AuthContext applies values from the server.
  // At a sign-in, a value the account's copy lacks follows the instance; a session restored by a reload
  // keeps the stored choice (no repaint, nor a choice lost to a save cut short). A sign-out leaves the
  // sign-in page to the instance.
  useEffect(() => {
    const apply = (prefs, event = {}) => {
      if (event.signedOut) {
        setOwnFamily(null)
        setOwnMode(null)
        return
      }
      const atSignIn = event.signedIn === true && arePreferencesLoaded()
      if (typeof prefs.theme_family === 'string' && prefs.theme_family) {
        const chosen = normalizeFamily(prefs.theme_family)
        setOwnFamily(prev => prev !== chosen ? chosen : prev)
      } else if (atSignIn) {
        setOwnFamily(null)
      }
      if (prefs.theme_mode && MODES.includes(prefs.theme_mode)) {
        setOwnMode(prev => prev !== prefs.theme_mode ? prefs.theme_mode : prev)
      } else if (atSignIn) {
        setOwnMode(null)
      }
    }
    apply(getPreferences())
    return subscribePreferences(apply)
  }, [])

  // Wrap setters so user changes propagate to the server when authenticated.
  const setThemeFamilyAndPersist = useCallback((value) => {
    const chosen = normalizeFamily(value)
    setOwnFamily(chosen)
    persistPreference('theme_family', chosen)
  }, [])
  const setModeAndPersist = useCallback((value) => {
    setOwnMode(value)
    persistPreference('theme_mode', value)
  }, [])
  // "Instance theme": both choices dropped, here and in the account's preferences
  const followInstance = useCallback(() => {
    setOwnFamily(null)
    setOwnMode(null)
    persistPreference('theme_family', undefined)
    persistPreference('theme_mode', undefined)
  }, [])
  // After an administrator saved a new default: this page takes it at once
  const setInstanceTheme = useCallback((theme) => {
    const valid = validInstanceTheme(theme)
    cacheInstanceTheme(valid)
    setInstanceThemeState(valid)
  }, [])

  const currentTheme = `${themeFamily}-${resolvedMode}`
  const setCurrentTheme = useCallback((themeId) => {
    if (themeId === 'dark') {
      setThemeFamilyAndPersist('atelier')
      setModeAndPersist('dark')
    } else if (themeId === 'light') {
      setThemeFamilyAndPersist('atelier')
      setModeAndPersist('light')
    } else {
      setThemeFamilyAndPersist(themeId)
    }
  }, [setThemeFamilyAndPersist, setModeAndPersist])

  // Pickers show the accent actually applied in the resolved mode.
  const themes = Object.values(themeFamilies).map((f) => ({ ...f, accent: f.swatch[resolvedMode].accent }))
  const isLight = resolvedMode === 'light'

  return (
    <ThemeContext.Provider value={{
      themeFamily,
      setThemeFamily: setThemeFamilyAndPersist,
      mode,
      setMode: setModeAndPersist,
      resolvedMode,
      isLight,
      themes,
      themeFamilies,
      currentTheme,
      setCurrentTheme,
      ownFamily,
      ownMode,
      followsInstance: ownFamily === null && ownMode === null,
      followInstance,
      instanceTheme,
      setInstanceTheme,
    }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  const context = useContext(ThemeContext)
  if (!context) {
    throw new Error('useTheme must be used within ThemeProvider')
  }
  return context
}

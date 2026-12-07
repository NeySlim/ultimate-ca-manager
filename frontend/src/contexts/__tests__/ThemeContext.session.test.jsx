/**
 * The theme across sessions (#485), with the real preferences store: the account's choice once its
 * preferences are loaded, the instance's theme for an account without one, and the sign-in page in
 * the instance's theme after any sign-out. A reload while signed in never repaints before /auth/verify.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, act } from '@testing-library/react'

vi.mock('../../services/account.service', () => ({ accountService: { updatePreferences: vi.fn().mockResolvedValue({}) } }))
vi.mock('../../lib/instanceTheme', async (importOriginal) => ({
  ...(await importOriginal()),
  loadInstanceTheme: () => Promise.resolve({ family: 'phosphore', mode: 'light' }),
}))

import { ThemeProvider, useTheme } from '../ThemeContext'
import { applyServerPreferences, setAuthenticated } from '../../stores/userPreferencesStore'

let api
function Probe() {
  api = useTheme()
  return null
}
const attr = (n) => document.documentElement.getAttribute(n)
const painted = () => [attr('data-theme'), attr('data-mode')]

async function mount() {
  const view = render(<ThemeProvider><Probe /></ThemeProvider>)
  await act(async () => {})
  return view
}
const signIn = (prefs) => act(() => { setAuthenticated(true); applyServerPreferences(prefs, { signedIn: true }) })
const signOut = () => act(() => { setAuthenticated(false) })

beforeEach(() => {
  localStorage.clear()
  window.matchMedia = vi.fn().mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })
  document.documentElement.removeAttribute('data-theme')
  document.documentElement.removeAttribute('data-mode')
})
afterEach(() => { act(() => { setAuthenticated(false) }) })

describe('ThemeContext across sessions (#485)', () => {
  it('A (Sunset) signs out: the sign-in page is the instance theme; B without a choice: the instance; A again: Sunset', async () => {
    await mount()
    expect(painted()).toEqual(['phosphore', 'light'])
    signIn({ theme_family: 'sunset', theme_mode: 'dark' })
    expect(painted()).toEqual(['sunset', 'dark'])
    signOut()
    expect(painted()).toEqual(['phosphore', 'light'])
    expect(localStorage.getItem('ucm-theme-family')).toBeNull()
    signIn({ language: 'fr' })
    expect(painted()).toEqual(['phosphore', 'light'])
    expect(api.ownFamily).toBeNull()
    signOut()
    signIn({ theme_family: 'sunset', theme_mode: 'dark' })
    expect(painted()).toEqual(['sunset', 'dark'])
  })

  it('an account with a family only takes the instance mode, the family and mode cleared apart', async () => {
    await mount()
    signIn({ theme_family: 'encre', theme_mode: 'dark' })
    signIn({ theme_family: 'encre' })
    expect(painted()).toEqual(['encre', 'light'])
    expect([api.ownFamily, api.ownMode]).toEqual(['encre', null])
  })

  it('a choice left in the browser alone gives way to the account at the next sign-in', async () => {
    await mount()
    act(() => { api.setThemeFamily('metal') })
    expect(attr('data-theme')).toBe('metal')
    signIn({})
    expect(painted()).toEqual(['phosphore', 'light'])
  })

  it('a reload while signed in keeps the stored choice until the account answers, with no repaint', async () => {
    localStorage.setItem('ucm-theme-v', '2')
    localStorage.setItem('ucm-theme-family', 'sunset')
    localStorage.setItem('ucm-theme-mode', 'dark')
    const seen = []
    const observer = new MutationObserver(() => seen.push(attr('data-theme')))
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    await mount()
    act(() => { setAuthenticated(true) })
    expect(painted()).toEqual(['sunset', 'dark'])
    act(() => { applyServerPreferences({ theme_family: 'sunset', theme_mode: 'dark' }) })
    await act(async () => {})
    observer.disconnect()
    expect(painted()).toEqual(['sunset', 'dark'])
    expect(seen.every((family) => family === 'sunset')).toBe(true)
  })

  it('a reload whose account lacks the choice just made (its save cut short) keeps it', async () => {
    localStorage.setItem('ucm-theme-v', '2')
    localStorage.setItem('ucm-theme-mode', 'dark')
    await mount()
    act(() => { setAuthenticated(true); applyServerPreferences({ language: 'en' }) })
    expect(painted()).toEqual(['phosphore', 'dark'])
    act(() => { api.setThemeFamily('encre') })
    expect(painted()).toEqual(['encre', 'dark'])
  })

  it('a session check that finds no session on the sign-in page keeps the choice made there', async () => {
    await mount()
    act(() => { api.setThemeFamily('metal') })
    signOut()
    expect(attr('data-theme')).toBe('metal')
  })
})

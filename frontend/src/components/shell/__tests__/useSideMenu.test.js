/** The menu's fold: the account's choice, its copy in the browser for the first frame, folded by itself in a narrow window. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, renderHook } from '@testing-library/react'

const store = vi.hoisted(() => ({ loaded: false, prefs: {}, subs: new Set(), persist: vi.fn() }))
vi.mock('../../../stores/userPreferencesStore', () => ({
  arePreferencesLoaded: () => store.loaded,
  getPreferences: () => store.prefs,
  persistPreference: store.persist,
  subscribePreferences: (cb) => { store.subs.add(cb); return () => store.subs.delete(cb) },
}))
import { useSideMenu } from '../useSideMenu'

let width
beforeEach(() => {
  width = 1440
  localStorage.clear()
  Object.assign(store, { loaded: true, prefs: {} })
  store.persist.mockReset().mockImplementation((k, v) => { store.prefs = { ...store.prefs, [k]: v } })
  vi.stubGlobal('matchMedia', (q) => ({ matches: width <= Number(q.match(/(\d+)px/)[1]), addEventListener() {}, removeEventListener() {} }))
})
afterEach(() => vi.unstubAllGlobals())
const menu = () => renderHook(() => useSideMenu()).result

describe('useSideMenu', () => {
  it('is whole by default, folds and keeps the choice on the account and in the browser', () => {
    const m = menu()
    expect(m.current).toMatchObject({ rail: false, narrow: false, phone: false })
    act(() => m.current.toggle())
    expect(m.current.rail).toBe(true)
    expect(store.persist).toHaveBeenCalledWith('sidebar_collapsed', true)
    expect(localStorage.getItem('ucm-side-menu-folded')).toBe('1')
    act(() => m.current.toggle())
    expect(m.current.rail).toBe(false)
  })
  it('draws the browser copy first, then the choice of the account when it arrives', () => {
    localStorage.setItem('ucm-side-menu-folded', '1')
    store.loaded = false
    const m = menu()
    expect(m.current.rail).toBe(true)
    store.loaded = true
    store.prefs = { sidebar_collapsed: false }
    act(() => store.subs.forEach((cb) => cb(store.prefs)))
    expect(m.current.rail).toBe(false)
    expect(localStorage.getItem('ucm-side-menu-folded')).toBe('0')
  })
  it('folds by itself under 1200 px without touching the choice; on a phone it is a drawer', () => {
    width = 1199
    expect(menu().current).toMatchObject({ rail: true, narrow: true, phone: false })
    width = 1200
    expect(menu().current).toMatchObject({ rail: false, narrow: false })
    width = 800
    expect(menu().current).toMatchObject({ narrow: true, phone: true })
    expect(store.persist).not.toHaveBeenCalled()
  })
})

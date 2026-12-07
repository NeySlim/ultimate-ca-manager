import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, act } from '@testing-library/react'

const prefs = { value: {} }
const listeners = new Set()
const persistPreference = vi.fn()
vi.mock('../../stores/userPreferencesStore', () => ({
  getPreferences: () => prefs.value,
  // The account's copy is not loaded here: ThemeContext.session.test.jsx drives the real store
  arePreferencesLoaded: () => false,
  subscribePreferences: (cb) => { listeners.add(cb); return () => listeners.delete(cb) },
  persistPreference: (...a) => persistPreference(...a),
}))

// The instance's default as the server answers it; null: not read (no server in these tests)
const instance = vi.hoisted(() => ({ answer: null }))
vi.mock('../../lib/instanceTheme', async (importOriginal) => ({
  ...(await importOriginal()),
  loadInstanceTheme: () => Promise.resolve(instance.answer),
}))

import { ThemeProvider, useTheme } from '../ThemeContext'
import { parseTokens } from '../../lib/__tests__/themeTokensParser'

let api
function Probe() {
  api = useTheme()
  return null
}
const mount = () => render(<ThemeProvider><Probe /></ThemeProvider>)
const attr = (n) => document.documentElement.getAttribute(n)

function mockSystemDark(matches) {
  const mq = { matches, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  window.matchMedia = vi.fn().mockReturnValue(mq)
  return mq
}

beforeEach(() => {
  localStorage.clear()
  prefs.value = {}
  listeners.clear()
  persistPreference.mockClear()
  instance.answer = null
  document.documentElement.removeAttribute('data-theme')
  document.documentElement.removeAttribute('data-mode')
  document.documentElement.removeAttribute('style')
  mockSystemDark(true)
})

describe('ThemeContext', () => {
  it('defaults to atelier and follows the system', () => {
    mount()
    expect(attr('data-theme')).toBe('atelier')
    expect(attr('data-mode')).toBe('dark')
    expect(api.themes.map((t) => t.id)).toEqual(['atelier', 'aurore', 'sunset', 'metal', 'verre', 'encre', 'phosphore'])
  })

  for (const family of ['atelier', 'aurore', 'sunset', 'metal', 'verre', 'encre', 'phosphore']) {
    for (const mode of ['dark', 'light']) {
      it(`sets data-theme=${family} data-mode=${mode}`, () => {
        mount()
        act(() => { api.setThemeFamily(family); api.setMode(mode) })
        expect(attr('data-theme')).toBe(family)
        expect(attr('data-mode')).toBe(mode)
        expect(localStorage.getItem('ucm-theme-family')).toBe(family)
        expect(localStorage.getItem('ucm-theme-mode')).toBe(mode)
        expect(persistPreference).toHaveBeenCalledWith('theme_family', family)
        expect(persistPreference).toHaveBeenCalledWith('theme_mode', mode)
      })
    }
  }

  it('picker accent is the --accent applied for the resolved mode', () => {
    const tokens = parseTokens()
    mount()
    for (const mode of ['dark', 'light']) {
      act(() => { api.setMode(mode) })
      for (const t of api.themes) {
        expect(t.accent.toLowerCase()).toBe(tokens[`${t.id}-${mode}`].accent)
        expect(t.swatch[mode].surface.toLowerCase()).toBe(tokens[`${t.id}-${mode}`].raised)
      }
    }
  })

  it('writes no inline colour variable on <html>', () => {
    mount()
    act(() => { api.setThemeFamily('aurore') })
    expect(document.documentElement.getAttribute('style') || '').not.toMatch(/--/)
  })

  it('reads a stored gray (localStorage) as atelier and persists atelier', () => {
    localStorage.setItem('ucm-theme-family', 'gray')
    mount()
    expect(attr('data-theme')).toBe('atelier')
    expect(localStorage.getItem('ucm-theme-family')).toBe('atelier')
  })

  it('reads a server gray as atelier', () => {
    prefs.value = { theme_family: 'gray', theme_mode: 'light' }
    mount()
    expect(attr('data-theme')).toBe('atelier')
    expect(attr('data-mode')).toBe('light')
  })

  it('a server gray arriving after another family switches to atelier', () => {
    mount()
    act(() => { api.setThemeFamily('aurore') })
    act(() => { listeners.forEach((cb) => cb({ theme_family: 'gray' })) })
    expect(attr('data-theme')).toBe('atelier')
  })

  it("setCurrentTheme('gray') selects atelier", () => {
    mount()
    act(() => { api.setThemeFamily('aurore') })
    act(() => { api.setCurrentTheme('gray') })
    expect(attr('data-theme')).toBe('atelier')
  })

  it('ignores an unknown family', () => {
    localStorage.setItem('ucm-theme-family', 'nope')
    mount()
    expect(attr('data-theme')).toBe('atelier')
  })

  // The families of 2.x and of earlier 3.0 builds are gone: Atelier in the stored mode, nothing written back
  for (const gone of ['purple', 'ocean', 'forest', 'cyber']) {
    it(`a stored ${gone} (localStorage) gives Atelier in the stored mode`, () => {
      localStorage.setItem('ucm-theme-family', gone)
      localStorage.setItem('ucm-theme-mode', 'light')
      mount()
      expect(attr('data-theme')).toBe('atelier')
      expect(attr('data-mode')).toBe('light')
      expect(localStorage.getItem('ucm-theme-family')).toBe('atelier')
      expect(persistPreference).not.toHaveBeenCalled()
    })

    it(`a server ${gone} gives Atelier in the stored mode, over another family kept in the browser`, () => {
      localStorage.setItem('ucm-theme-family', 'aurore')
      prefs.value = { theme_family: gone, theme_mode: 'light' }
      mount()
      expect(attr('data-theme')).toBe('atelier')
      expect(attr('data-mode')).toBe('light')
      expect(api.themeFamily).toBe('atelier')
      expect(persistPreference).not.toHaveBeenCalled()
    })
  }

  it('a retired family pushed again and again settles on Atelier without a write loop', () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    mount()
    act(() => { api.setThemeFamily('aurore') })
    persistPreference.mockClear()
    setItem.mockClear()
    for (let i = 0; i < 5; i++) act(() => { listeners.forEach((cb) => cb({ theme_family: 'purple', theme_mode: 'dark' })) })
    expect(attr('data-theme')).toBe('atelier')
    expect(persistPreference).not.toHaveBeenCalled()
    // One switch to Atelier writes the two keys once; the next identical pushes write nothing
    expect(setItem.mock.calls.filter(([k]) => k === 'ucm-theme-family')).toEqual([['ucm-theme-family', 'atelier']])
    setItem.mockRestore()
  })

  it('a retired family asked through the setters selects Atelier', () => {
    mount()
    act(() => { api.setThemeFamily('aurore') })
    act(() => { api.setCurrentTheme('purple') })
    expect(attr('data-theme')).toBe('atelier')
    act(() => { api.setThemeFamily('aurore') })
    act(() => { api.setThemeFamily('gray') })
    expect(attr('data-theme')).toBe('atelier')
    expect(persistPreference).toHaveBeenLastCalledWith('theme_family', 'atelier')
  })

  it('system mode follows matchMedia changes', () => {
    const mq = mockSystemDark(false)
    mount()
    expect(attr('data-mode')).toBe('light')
    const onChange = mq.addEventListener.mock.calls.find((c) => c[0] === 'change')[1]
    act(() => { mq.matches = true; onChange() })
    expect(attr('data-mode')).toBe('dark')
  })

  // A page the server drew in the saved theme is never painted in another one first
  it.each([
    [{ 'ucm-theme-family': 'aurore', 'ucm-theme-mode': 'light' }, true, 'aurore', 'light'],
    [{ 'ucm-theme-mode': 'system' }, false, 'atelier', 'light'],
    [{}, true, 'atelier', 'dark'],
  ])('applies the saved choice %o from the first write (system dark %s)', (stored, dark, family, mode) => {
    for (const [k, v] of Object.entries(stored)) localStorage.setItem(k, v)
    mockSystemDark(dark)
    const writes = []
    const set = vi.spyOn(document.documentElement, 'setAttribute').mockImplementation(function (name, value) {
      writes.push(`${name}=${value}`)
      return Element.prototype.setAttribute.call(this, name, value)
    })
    mount()
    set.mockRestore()
    expect(writes.filter((w) => w.startsWith('data-'))).toEqual([`data-theme=${family}`, `data-mode=${mode}`])
  })

  // Sunset of 2.x is a family again (#485): a stored choice finds it, from the browser or the account
  it('a stored sunset of 2.x (localStorage) gives Sunset in the stored mode', () => {
    localStorage.setItem('ucm-theme-family', 'sunset')
    localStorage.setItem('ucm-theme-mode', 'light')
    mount()
    expect(attr('data-theme')).toBe('sunset')
    expect(attr('data-mode')).toBe('light')
    expect(persistPreference).not.toHaveBeenCalled()
  })

  it('a server sunset gives Sunset', () => {
    prefs.value = { theme_family: 'sunset', theme_mode: 'dark' }
    mount()
    expect(attr('data-theme')).toBe('sunset')
    expect(api.ownFamily).toBe('sunset')
  })

  describe('the instance default (#485)', () => {
    it('applies to a browser and an account that chose nothing, read from the server and kept', async () => {
      instance.answer = { family: 'phosphore', mode: 'light' }
      mount()
      await act(async () => {})
      expect(attr('data-theme')).toBe('phosphore')
      expect(attr('data-mode')).toBe('light')
      expect(api.followsInstance).toBe(true)
      expect(JSON.parse(localStorage.getItem('ucm-instance-theme'))).toEqual({ family: 'phosphore', mode: 'light' })
      // nothing of it is stored as the browser's own choice
      expect(localStorage.getItem('ucm-theme-family')).toBeNull()
      expect(persistPreference).not.toHaveBeenCalled()
    })

    it('the kept default paints the first frame, before the server answers', () => {
      localStorage.setItem('ucm-instance-theme', JSON.stringify({ family: 'verre', mode: 'dark' }))
      mockSystemDark(false)
      mount()
      expect(attr('data-theme')).toBe('verre')
      expect(attr('data-mode')).toBe('dark')
    })

    it('an own family or mode wins, each on its own', async () => {
      instance.answer = { family: 'sunset', mode: 'dark' }
      localStorage.setItem('ucm-theme-v', '2')
      localStorage.setItem('ucm-theme-mode', 'light')
      mount()
      await act(async () => {})
      expect(attr('data-theme')).toBe('sunset')
      expect(attr('data-mode')).toBe('light')
      act(() => { api.setThemeFamily('encre') })
      expect(attr('data-theme')).toBe('encre')
      expect(api.followsInstance).toBe(false)
    })

    it('an account\'s family wins over the default, even Atelier', async () => {
      instance.answer = { family: 'metal', mode: 'system' }
      prefs.value = { theme_family: 'atelier' }
      mount()
      await act(async () => {})
      expect(attr('data-theme')).toBe('atelier')
    })

    it('a 2.x or 3.0 browser that never chose (atelier, system written by default) follows the default', async () => {
      instance.answer = { family: 'sunset', mode: 'dark' }
      localStorage.setItem('ucm-theme-family', 'atelier')
      localStorage.setItem('ucm-theme-mode', 'system')
      mount()
      await act(async () => {})
      expect(attr('data-theme')).toBe('sunset')
      expect(attr('data-mode')).toBe('dark')
      expect(localStorage.getItem('ucm-theme-v')).toBe('2')
      expect(localStorage.getItem('ucm-theme-family')).toBeNull()
    })

    it('in the current format, a stored atelier is a choice and wins', async () => {
      instance.answer = { family: 'sunset', mode: 'dark' }
      localStorage.setItem('ucm-theme-v', '2')
      localStorage.setItem('ucm-theme-family', 'atelier')
      mount()
      await act(async () => {})
      expect(attr('data-theme')).toBe('atelier')
    })

    it('"Instance theme" drops both choices, here and in the account', async () => {
      instance.answer = { family: 'encre', mode: 'light' }
      mount()
      act(() => { api.setThemeFamily('aurore'); api.setMode('dark') })
      await act(async () => {})
      expect(attr('data-theme')).toBe('aurore')
      act(() => { api.followInstance() })
      expect(attr('data-theme')).toBe('encre')
      expect(attr('data-mode')).toBe('light')
      expect(api.followsInstance).toBe(true)
      expect(persistPreference).toHaveBeenCalledWith('theme_family', undefined)
      expect(persistPreference).toHaveBeenCalledWith('theme_mode', undefined)
      expect(localStorage.getItem('ucm-theme-family')).toBeNull()
      expect(localStorage.getItem('ucm-theme-mode')).toBeNull()
    })

    it('a default saved by an administrator applies at once to a page that follows it', () => {
      mount()
      act(() => { api.setInstanceTheme({ family: 'metal', mode: 'light' }) })
      expect(attr('data-theme')).toBe('metal')
      expect(attr('data-mode')).toBe('light')
      expect(JSON.parse(localStorage.getItem('ucm-instance-theme'))).toEqual({ family: 'metal', mode: 'light' })
    })

    it('an unknown default from the server or the cache reads as Atelier following the browser', async () => {
      localStorage.setItem('ucm-instance-theme', JSON.stringify({ family: 'purple', mode: 'sepia' }))
      mount()
      expect(attr('data-theme')).toBe('atelier')
      expect(api.instanceTheme).toEqual({ family: 'atelier', mode: 'system' })
    })
  })
})

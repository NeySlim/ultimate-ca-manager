/**
 * One dock preference for every page (the mockup's state.dock, height, width, collapsed): the
 * account's `inspector` preference, read by the Certificates dock and by every module dock alike.
 * The old per-browser keys of the module docks are carried over once when the account has none.
 */
import { useState } from 'react'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../AuthContext', () => ({ useAuth: () => ({ isAuthenticated: true }) }))
vi.mock('../MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
const saved = vi.hoisted(() => ({ calls: [] }))
vi.mock('../../services/account.service', () => ({
  accountService: { updatePreferences: (p) => { saved.calls.push(p); return Promise.resolve() } },
}))

import { InspectorProvider, useInspector } from '../InspectorContext'
import { Dock } from '../../components/atelier/Dock'
import { PemFrame } from '../../components/atelier/PemFrame'
import { Zone } from '../../components/atelier/Zone'
import { applyServerPreferences, setAuthenticated } from '../../stores/userPreferencesStore'

/** A page with one open object in its dock; `closable` draws it as the Certificates dock (closable tabs). */
function ModulePage({ id = 'a', closable = false }) {
  const [open, setOpen] = useState(true)
  const tabs = [{ key: id, title: id, icon: 'cert' }]
  return (
    <Zone dock={open && (
      <Dock label={`dock ${id}`} tabsLabel="open" tabs={tabs} activeKey={id} onClose={() => setOpen(false)}
        onCloseTab={closable ? () => setOpen(false) : undefined}>
        <p>{`body ${id}`}</p>
      </Dock>
    )} />
  )
}

function App({ page }) {
  return <InspectorProvider>{page}</InspectorProvider>
}

const LEGACY = ['ucm-atelier-dock-side', 'ucm-atelier-dock-height', 'ucm-atelier-dock-width']
const app = () => document.getElementById('app')
const grip = () => screen.getByRole('separator')
// An entry of the panel's menu
const pick = (name) => {
  fireEvent.click(screen.getByRole('button', { name: 'inspector.panelMenu' }))
  fireEvent.click(screen.getByRole('menuitem', { name }))
}

beforeEach(() => {
  localStorage.clear()
  saved.calls = []
  setAuthenticated(false)
  window.innerWidth = 1600
  window.innerHeight = 1000
})

describe('one dock preference for every page', () => {
  it('stands at the right for an account that chose nothing, and goes where it is put on every page', () => {
    const { rerender } = render(<App page={<ModulePage id="cert" closable />} />)
    expect(app()).toHaveClass('dock-right')
    pick('inspector.dockBottom')
    expect(app()).not.toHaveClass('dock-right')
    rerender(<App page={<ModulePage id="templates" key="templates" />} />)
    expect(screen.getByText('body templates')).toBeInTheDocument()
    expect(app()).not.toHaveClass('dock-right')
    pick('inspector.dockRight')
    rerender(<App page={<ModulePage id="cert" key="cert" closable />} />)
    expect(app()).toHaveClass('dock-right')
  })

  it('keeps the bottom an account had chosen', () => {
    setAuthenticated(true)
    render(<App page={<ModulePage id="users" />} />)
    act(() => applyServerPreferences({ inspector: { position: 'bottom' } }))
    expect(app()).not.toHaveClass('dock-right')
    expect(grip()).toHaveAttribute('aria-label', 'inspector.resizeHeight')
  })

  it('shares the height and the width between pages, and keeps no key of its own in the browser', () => {
    const { rerender } = render(<App page={<ModulePage id="users" />} />)
    pick('inspector.dockBottom')
    fireEvent.keyDown(grip(), { key: 'ArrowUp' })
    expect(grip()).toHaveAttribute('aria-valuenow', '298')
    rerender(<App page={<ModulePage id="hsm" key="hsm" />} />)
    expect(grip()).toHaveAttribute('aria-valuenow', '298')
    pick('inspector.dockRight')
    fireEvent.keyDown(grip(), { key: 'ArrowLeft' })
    rerender(<App page={<ModulePage id="cert" key="cert" closable />} />)
    expect(grip()).toHaveAttribute('aria-valuenow', '480')
    for (const k of LEGACY) expect(localStorage.getItem(k)).toBeNull()
  })

  it('writes the choice to the account preference', async () => {
    setAuthenticated(true)
    applyServerPreferences({ inspector: { position: 'bottom', height: 278, width: 500 } })
    render(<App page={<ModulePage id="rbac" />} />)
    pick('inspector.dockRight')
    await act(async () => { await Promise.resolve() })
    expect(saved.calls.at(-1).inspector).toEqual({ position: 'right', height: 278, width: 500 })
  })

  it('saves a width only once the user set one, even the one they already see', async () => {
    setAuthenticated(true)
    applyServerPreferences({})
    render(<App page={<ModulePage id="rbac" />} />)
    const last = async () => { await act(async () => { await Promise.resolve() }); return JSON.parse(JSON.stringify(saved.calls.at(-1).inspector)) }
    pick('inspector.dockBottom')
    pick('inspector.dockRight')
    expect(await last()).toEqual({ position: 'right', height: 278 })
    expect(JSON.parse(localStorage.getItem('ucm-inspector-prefs'))).toEqual({ position: 'right', height: 278 })
    fireEvent.keyDown(grip(), { key: 'ArrowLeft' })
    fireEvent.keyDown(grip(), { key: 'ArrowRight' })
    expect(await last()).toEqual({ position: 'right', height: 278, width: 460, width_set: true })
    expect(JSON.parse(localStorage.getItem('ucm-inspector-prefs'))).toEqual({ position: 'right', height: 278, width: 460, width_set: true })
  })

  // Up to 3.15 every change of side or height saved 460 with it, chosen or not
  const PEM_PAGE = <Zone dock={<Dock label="d" tabsLabel="t" tabs={[{ key: 1, title: 'vpn', icon: 'cert' }]} activeKey={1} onClose={() => {}}><PemFrame label="PEM">-----BEGIN</PemFrame></Dock>} />
  const at = { position: 'right', height: 278 }
  it.each([
    ['460 of an earlier version', { ...at, width: 460 }, '584'], ['460 chosen', { ...at, width: 460, width_set: true }, '460'],
    ['another width of an earlier version', { ...at, width: 480 }, '480'], ['no width', at, '584'],
  ])('reads the width saved by the account or the browser: %s', (_name, inspector, width) => {
    localStorage.setItem('ucm-inspector-prefs', JSON.stringify(inspector))
    const { unmount } = render(<App page={PEM_PAGE} />)
    expect(grip()).toHaveAttribute('aria-valuenow', width)
    unmount()
    // The account's answer, after or before the page, wins over the width this browser kept
    localStorage.setItem('ucm-inspector-prefs', JSON.stringify({ ...at, width: 600 }))
    setAuthenticated(true)
    const second = render(<App page={PEM_PAGE} />)
    act(() => applyServerPreferences({ inspector }))
    expect(grip()).toHaveAttribute('aria-valuenow', width)
    second.unmount()
    render(<App page={PEM_PAGE} />)
    expect(grip()).toHaveAttribute('aria-valuenow', width)
  })

  it('keeps the fold from page to page; opening another object unfolds it', () => {
    const { rerender } = render(<App page={<ModulePage id="policies" />} />)
    pick('inspector.dockBottom')
    pick('inspector.collapse')
    expect(document.getElementById('inspector')).toHaveClass('collapsed')
    // The Certificates dock shown again (its objects stayed open) keeps the fold, as the mockup's state.collapsed
    rerender(<App page={<ModulePage id="cert" key="cert" closable />} />)
    expect(document.getElementById('inspector')).toHaveClass('collapsed')
    // A module object opened unfolds it, as the mockup's openItem()
    rerender(<App page={<ModulePage id="tsa" key="tsa" />} />)
    expect(document.getElementById('inspector')).not.toHaveClass('collapsed')
  })
})

describe('the certificate shown and those kept', () => {
  let api
  function Probe() {
    api = useInspector()
    return null
  }
  const shown = () => api.opened.map((o) => o.entityId)
  const open = (id, o) => act(() => api.openEntity('certificate', id, o))

  it('puts the one opened in the place of the one shown', () => {
    render(<App page={<Probe />} />)
    open(1)
    open(2)
    expect(shown()).toEqual([2])
    expect(api.activeKey).toBe('certificate:2')
  })

  it('keeps those marked, until they are no longer', () => {
    render(<App page={<Probe />} />)
    open(1)
    act(() => api.toggleKept('certificate:1'))
    open(2)
    open(3)
    expect(shown()).toEqual([1, 3])
    // One already open is shown again, not opened twice
    open(1)
    expect(shown()).toEqual([1, 3])
    act(() => api.toggleKept('certificate:1'))
    open(4)
    expect(shown()).toEqual([4])
  })
})

describe('close on navigate', () => {
  let api
  function Probe() {
    api = useInspector()
    return null
  }
  const PREFS = 'ucm-inspector-prefs'

  it('is off by default: the open objects stay across pages, as the mockup', () => {
    render(<App page={<Probe />} />)
    expect(api.closeOnNav).toBe(false)
  })

  it.each([[true], [false]])('keeps the value %s a browser already set', (value) => {
    localStorage.setItem(PREFS, JSON.stringify({ closeOnNav: value, position: 'right' }))
    render(<App page={<Probe />} />)
    expect(api.closeOnNav).toBe(value)
  })

  it('is still set from the account page', () => {
    render(<App page={<Probe />} />)
    act(() => api.toggleCloseOnNav())
    expect(api.closeOnNav).toBe(true)
    expect(JSON.parse(localStorage.getItem(PREFS)).closeOnNav).toBe(true)
  })
})

describe('the old per-browser dock keys', () => {
  const legacy = () => {
    localStorage.setItem('ucm-atelier-dock-side', JSON.stringify('right'))
    localStorage.setItem('ucm-atelier-dock-width', JSON.stringify(520))
    localStorage.setItem('ucm-atelier-dock-height', JSON.stringify(300))
  }

  it('become the account preference once when the account has none', async () => {
    legacy()
    setAuthenticated(true)
    render(<App page={<ModulePage id="csrs" />} />)
    act(() => applyServerPreferences({ theme: 'dark' }))
    await act(async () => { await Promise.resolve() })
    expect(app()).toHaveClass('dock-right')
    expect(grip()).toHaveAttribute('aria-valuenow', '520')
    expect(saved.calls.at(-1)).toEqual({ theme: 'dark', inspector: { position: 'right', height: 300, width: 520 } })
    for (const k of LEGACY) expect(localStorage.getItem(k)).toBeNull()
  })

  it('give way to the preference the account already has', async () => {
    legacy()
    setAuthenticated(true)
    render(<App page={<ModulePage id="csrs" />} />)
    act(() => applyServerPreferences({ inspector: { position: 'bottom', height: 260, width: 400 } }))
    await act(async () => { await Promise.resolve() })
    expect(app()).not.toHaveClass('dock-right')
    expect(grip()).toHaveAttribute('aria-valuenow', '260')
    expect(saved.calls).toEqual([])
    for (const k of LEGACY) expect(localStorage.getItem(k)).toBeNull()
  })

  it('are carried over when the preferences were loaded before the inspector', async () => {
    legacy()
    setAuthenticated(true)
    applyServerPreferences({})
    render(<App page={<ModulePage id="csrs" />} />)
    await act(async () => { await Promise.resolve() })
    expect(app()).toHaveClass('dock-right')
    expect(saved.calls.at(-1).inspector).toEqual({ position: 'right', height: 300, width: 520 })
  })
})

/**
 * The detail panel: beside the list by default, over it for want of room or once enlarged, under it when put
 * there; its grip, its menu, close and Escape, the kept objects' tabs (closable, keyboard) and its body
 * (section tabs), on a phone a modal dialog; the focus comes back to the row button of the object on close.
 */
import { useState } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

const size = vi.hoisted(() => ({ isMobile: false }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'fr' } }),
}))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: size.isMobile }) }))

import { Dock, DockBody } from '../Dock'
import { PemFrame } from '../PemFrame'
import { Zone } from '../Zone'
import { DOCK_DEFAULTS, DOCK_LIST_WIDTH, DockPreferenceContext, LIST_MIN, widthBeside } from '../dockSide'

const frame = () => new Promise((r) => requestAnimationFrame(r))
const sections = [['overview', 'Aperçu'], ['chain', 'Chaîne'], ['history', 'Historique']]

function Page({ multi = false, onCloseSpy = () => {} }) {
  const [open, setOpen] = useState(true)
  const [tabs, setTabs] = useState([{ key: 1, title: 'vpn', icon: 'cert' }, { key: 2, title: 'api', icon: 'cert' }])
  const [active, setActive] = useState(1)
  const [section, setSection] = useState('overview')
  const dock = open && (
    <Dock label="Inspecteur" tabsLabel="Ouverts" tabs={multi ? tabs : tabs.slice(0, 1)} activeKey={active} onSelectTab={setActive}
      onCloseTab={multi ? (k) => setTabs((all) => all.filter((x) => x.key !== k)) : undefined} onClose={() => { onCloseSpy(); setOpen(false) }}>
      <DockBody icon="cert" title={`Objet ${active}`} badge={<span>Valide</span>} actions={<button type="button">Exporter</button>}
        sections={sections} section={section} onSection={setSection} sectionsLabel="Sections">
        <p>{`panneau ${section}`}</p>
      </DockBody>
    </Dock>
  )
  return (
    <Zone dock={dock}>
      <button type="button" data-open="1">vpn</button>
      <button type="button" onClick={() => setOpen(true)}>rouvrir</button>
    </Zone>
  )
}

beforeEach(() => {
  size.isMobile = false
  localStorage.clear()
  window.innerWidth = 1600
  window.innerHeight = 1000
})

// The content width of the stage, which jsdom does not lay out
const stage = (width) => {
  const spy = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function read() { return this.classList.contains('stage') ? width : 0 })
  return () => spy.mockRestore()
}
const app = () => document.querySelector('#app')
const entry = (name, role = 'menuitem') => {
  fireEvent.click(screen.getByRole('button', { name: 'inspector.panelMenu' }))
  return screen.queryByRole(role, { name })
}
const pick = (name) => fireEvent.click(entry(name))

describe('the width of the panel', () => {
  it('leaves the list its decisive columns: 360 to 720 px beside them, else no room', () => {
    const needs = LIST_MIN + 16
    expect(widthBeside(needs + 359)).toBe(0)
    expect(widthBeside(needs + 360)).toBe(360)
    expect(widthBeside(needs + 500)).toBe(500)
    expect(widthBeside(3000)).toBe(720)
  })
})

describe('the width of a panel that shows a PEM', () => {
  const panel = (content, more = {}) => <Zone dock={<Dock label="d" tabsLabel="t" tabs={[{ key: 1, title: 'vpn', icon: 'cert' }]} activeKey={1} onClose={() => {}} {...more}>{content}</Dock>}><p>list</p></Zone>
  const width = () => screen.getByRole('separator').getAttribute('aria-valuenow')
  const PEM = <PemFrame testId="pem">-----BEGIN CERTIFICATE-----</PemFrame>

  it('makes room for its lines, and keeps it while the panel is open', () => {
    const { rerender } = render(panel(<p>facts</p>))
    expect(width()).toBe('460')
    rerender(panel(PEM))
    expect(screen.getByTestId('pem')).toHaveClass('code-preview')
    expect(width()).toBe('584')
    rerender(panel(<p>facts</p>))
    expect(width()).toBe('584')
  })
  it('has it from the start where one is to come', () => {
    render(panel(<p>facts</p>, { pem: true }))
    expect(width()).toBe('584')
  })
  it('follows the width the user chose, and the room beside the list', () => {
    const at = (w) => <DockPreferenceContext.Provider value={{ ...DOCK_DEFAULTS, width: w, setGeometry: () => {}, collapsed: false, setCollapsed: () => {} }}>{panel(PEM)}</DockPreferenceContext.Provider>
    const { rerender } = render(at(400))
    expect(width()).toBe('400')
    rerender(at(700))
    expect(width()).toBe('700')
    const restore = stage(LIST_MIN + 16 + 500)
    try { rerender(at(undefined)); expect(width()).toBe('500') } finally { restore() }
  })
  it('keeps the width the user chose where it is the one of a panel without a PEM', () => {
    const at = (w) => <DockPreferenceContext.Provider value={{ ...DOCK_DEFAULTS, width: w, setGeometry: () => {}, collapsed: false, setCollapsed: () => {} }}>{panel(PEM)}</DockPreferenceContext.Provider>
    const { rerender } = render(at(DOCK_LIST_WIDTH))
    expect(width()).toBe('460')
    rerender(at(undefined))
    expect(width()).toBe('584')
  })
  it('is reached by the keyboard, under its name, only where its text runs past it', () => {
    const observers = []
    vi.stubGlobal('ResizeObserver', class { constructor(cb) { this.cb = cb; observers.push(this) } observe(el) { this.el = el } disconnect() {} })
    const runs = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(0)
    try {
      render(<PemFrame testId="pem" label="Certificate">-----BEGIN CERTIFICATE-----</PemFrame>)
      const frame = screen.getByTestId('pem')
      expect(screen.queryByRole('region')).toBeNull()
      expect(frame).not.toHaveAttribute('tabindex')
      runs.mockReturnValue(520)
      act(() => observers.filter((o) => o.el === frame).forEach((o) => o.cb()))
      expect(screen.getByRole('region', { name: 'Certificate' })).toBe(frame)
      expect(frame).toHaveAttribute('tabindex', '0')
      runs.mockReturnValue(0)
      act(() => observers.filter((o) => o.el === frame).forEach((o) => o.cb()))
      expect(screen.queryByRole('region')).toBeNull()
    } finally { runs.mockRestore(); vi.unstubAllGlobals() }
  })
  it('draws the frame outside any panel too', () => {
    render(PEM)
    expect(screen.getByTestId('pem')).toHaveTextContent('BEGIN CERTIFICATE')
  })
})

describe('the dock frame', () => {
  it('stands beside the list by default, its width set from the grip within its bounds', () => {
    render(<Page />)
    expect(app()).toHaveClass('dock-right')
    const grip = screen.getByRole('separator', { name: 'inspector.resizeWidth' })
    expect(grip).toHaveAttribute('aria-valuenow', '460')
    fireEvent.keyDown(grip, { key: 'ArrowLeft' })
    expect(grip).toHaveAttribute('aria-valuenow', '480')
    fireEvent.keyDown(grip, { key: 'Home' })
    expect(grip).toHaveAttribute('aria-valuenow', '360')
    fireEvent.keyDown(grip, { key: 'ArrowRight' })
    expect(grip).toHaveAttribute('aria-valuenow', '360')
    expect(document.getElementById('inspector').style.getPropertyValue('--dock-w')).toBe('360px')
  })
  it('gives way to the list on a narrower stage', () => {
    const restore = stage(LIST_MIN + 16 + 400)
    try {
      render(<Page />)
      const grip = screen.getByRole('separator')
      expect(grip).toHaveAttribute('aria-valuenow', '400')
      expect(grip).toHaveAttribute('aria-valuemax', '400')
    } finally { restore() }
  })
  it('covers the list where the two have no room: the page inert, no grip nor enlarge, the focus in the panel', () => {
    const restore = stage(LIST_MIN + 16 + 359)
    try {
      render(<Page />)
      expect(app()).toHaveClass('dock-cover')
      expect(app()).not.toHaveClass('dock-right')
      expect(document.querySelector('.page-content')).toHaveAttribute('inert')
      expect(screen.queryByRole('separator')).toBeNull()
      expect(screen.queryByRole('button', { name: 'inspector.grow' })).toBeNull()
      expect(document.activeElement).toBe(screen.getByRole('button', { name: 'inspector.close' }))
      // Not a dialog: the menu and the bar stay at hand
      expect(screen.queryByRole('dialog')).toBeNull()
      fireEvent.click(screen.getByRole('button', { name: 'inspector.close' }))
      expect(document.querySelector('.page-content')).not.toHaveAttribute('inert')
    } finally { restore() }
  })
  it('takes the focus from the page it covers, and leaves one that is elsewhere', () => {
    const restore = stage(900)
    try {
      const dock = <Dock label="d" tabsLabel="t" tabs={[{ key: 1, title: 'vpn', icon: 'cert' }]} activeKey={1} onClose={() => {}} />
      const page = (open) => <><input aria-label="outside" /><Zone dock={open ? dock : null}><button type="button">row</button></Zone></>
      const { rerender } = render(page(false))
      screen.getByRole('button', { name: 'row' }).focus()
      rerender(page(true))
      expect(screen.getByRole('button', { name: 'inspector.close' })).toHaveFocus()
      rerender(page(false))
      screen.getByRole('textbox', { name: 'outside' }).focus()
      rerender(page(true))
      expect(screen.getByRole('textbox', { name: 'outside' })).toHaveFocus()
    } finally { restore() }
  })
  it('enlarges over the list and back, its width untouched', () => {
    render(<Page />)
    fireEvent.click(screen.getByRole('button', { name: 'inspector.grow' }))
    expect(app()).toHaveClass('dock-cover')
    expect(document.querySelector('.page-content')).toHaveAttribute('inert')
    fireEvent.click(screen.getByRole('button', { name: 'inspector.shrink' }))
    expect(app()).toHaveClass('dock-right')
    expect(document.querySelector('.page-content')).not.toHaveAttribute('inert')
    expect(screen.getByRole('separator')).toHaveAttribute('aria-valuenow', '460')
  })
  it('goes under the list from its menu, resizes there, folds to its name and unfolds', () => {
    render(<Page />)
    expect(entry('inspector.collapse')).toBeNull()
    fireEvent.click(screen.getByRole('menuitem', { name: 'inspector.dockBottom' }))
    expect(app()).not.toHaveClass('dock-right')
    const grip = screen.getByRole('separator', { name: 'inspector.resizeHeight' })
    expect(grip).toHaveAttribute('aria-valuenow', '278')
    fireEvent.keyDown(grip, { key: 'ArrowUp' })
    expect(grip).toHaveAttribute('aria-valuenow', '298')
    fireEvent.keyDown(grip, { key: 'End' })
    expect(grip).toHaveAttribute('aria-valuenow', '450')
    fireEvent.keyDown(grip, { key: 'Home' })
    expect(grip).toHaveAttribute('aria-valuenow', '210')
    pick('inspector.collapse')
    expect(document.getElementById('inspector')).toHaveClass('collapsed')
    expect(screen.queryByText('panneau overview')).toBeNull()
    expect(document.querySelector('.open-tab-label')).toHaveTextContent('vpn')
    fireEvent.click(screen.getByRole('button', { name: 'inspector.expand' }))
    expect(screen.getByText('panneau overview')).toBeInTheDocument()
    pick('inspector.dockRight')
    expect(app()).toHaveClass('dock-right')
  })
  it('stays under the list for an account that put it there', () => {
    render(<DockPreferenceContext.Provider value={{ ...DOCK_DEFAULTS, position: 'bottom', setGeometry: () => {}, collapsed: false, setCollapsed: () => {} }}><Page /></DockPreferenceContext.Provider>)
    expect(app()).not.toHaveClass('dock-right')
    expect(screen.getByRole('separator', { name: 'inspector.resizeHeight' })).toBeInTheDocument()
  })
  it('heads with enlarge, its menu and close only; the menu closes on Escape without closing the panel', () => {
    const spy = vi.fn()
    render(<Page onCloseSpy={spy} />)
    expect([...document.querySelectorAll('.dock-tools > button, .dock-tools > div > button')].map((b) => b.getAttribute('aria-label')))
      .toEqual(['inspector.grow', 'inspector.panelMenu', 'inspector.close'])
    const more = screen.getByRole('button', { name: 'inspector.panelMenu' })
    fireEvent.click(more)
    fireEvent.keyDown(document.activeElement, { key: 'Escape' })
    expect(more).toHaveAttribute('aria-expanded', 'false')
    expect(more).toHaveFocus()
    expect(spy).not.toHaveBeenCalled()
  })
  it('closes on its button and on Escape from anywhere, the focus back on the row button', async () => {
    const spy = vi.fn()
    render(<Page onCloseSpy={spy} />)
    // jsdom draws no box: the row button is said to be on screen
    const row = screen.getByRole('button', { name: 'vpn' })
    row.getClientRects = () => [{ width: 10, height: 10 }]
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(spy).toHaveBeenCalledTimes(1)
    expect(document.getElementById('inspector')).toBeNull()
    await act(frame)
    expect(document.activeElement).toBe(row)
    fireEvent.click(screen.getByRole('button', { name: 'rouvrir' }))
    fireEvent.click(screen.getByRole('button', { name: 'inspector.close' }))
    expect(spy).toHaveBeenCalledTimes(2)
    await act(frame)
    expect(document.activeElement).toBe(row)
  })
  it('leaves Escape to an open dialog or menu', () => {
    const spy = vi.fn()
    render(<><Page onCloseSpy={spy} /><div role="menu">menu</div></>)
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(spy).not.toHaveBeenCalled()
  })
  it('covers the screen as a modal dialog on a phone, its close button focused', () => {
    size.isMobile = true
    render(<Page />)
    const dock = screen.getByRole('dialog', { name: 'Inspecteur' })
    expect(dock).toHaveAttribute('aria-modal', 'true')
    expect(document.activeElement).toBe(within(dock).getByRole('button', { name: 'inspector.close' }))
  })
})

describe('the dock on a phone', () => {
  // jsdom draws no box: every element is said to be on screen
  let rects
  beforeEach(() => {
    size.isMobile = true
    rects = vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 10, height: 10 }])
    return () => rects.mockRestore()
  })
  const Shell = (props) => (
    <>
      <a className="skip" href="#main">skip</a>
      <header className="masthead"><button type="button">menu</button></header>
      <Page {...props} />
    </>
  )

  it('keeps the focus in the dock: 40 Tab presses, then Shift Tab, never leave it', async () => {
    const user = userEvent.setup()
    render(<Shell />)
    const dock = screen.getByRole('dialog', { name: 'Inspecteur' })
    for (let i = 0; i < 40; i += 1) {
      await user.tab()
      expect(dock.contains(document.activeElement)).toBe(true)
    }
    for (let i = 0; i < 12; i += 1) {
      await user.tab({ shift: true })
      expect(dock.contains(document.activeElement)).toBe(true)
    }
  })

  it('makes the page, the bar and the skip link inert behind it, until it closes', () => {
    const { container } = render(<Shell />)
    const behind = [container.querySelector('.page-content'), container.querySelector('.masthead'),
      container.querySelector('.skip')]
    for (const el of behind) expect(el).toHaveAttribute('inert')
    expect(document.getElementById('inspector').closest('[inert]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'inspector.close' }))
    for (const el of behind) expect(el).not.toHaveAttribute('inert')
  })

  it('lifts the inertness of the part of the page that holds a dialog opened over the dock', async () => {
    function WithDialog() {
      const [asking, setAsking] = useState(false)
      return (
        <Zone dock={(
          <Dock label="Inspecteur" tabsLabel="Ouverts" tabs={[{ key: 1, title: 'vpn', icon: 'cert' }]} activeKey={1} onClose={() => {}}>
            <button type="button" onClick={() => setAsking(true)}>Révoquer</button>
          </Dock>
        )}>
          {asking && <dialog open aria-modal="true"><button type="button" onClick={() => setAsking(false)}>Confirmer</button></dialog>}
        </Zone>
      )
    }
    const { container } = render(<WithDialog />)
    const content = container.querySelector('.page-content')
    expect(content).toHaveAttribute('inert')
    fireEvent.click(screen.getByRole('button', { name: 'Révoquer' }))
    await vi.waitFor(() => expect(content).not.toHaveAttribute('inert'))
    expect(screen.getByRole('button', { name: 'Confirmer' }).closest('[inert]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Confirmer' }))
    await vi.waitFor(() => expect(content).toHaveAttribute('inert'))
  })

  it('leaves the page alone on a wider screen', () => {
    size.isMobile = false
    const { container } = render(<Shell />)
    expect(container.querySelector('[inert]')).toBeNull()
  })

  it('gives the focus back to the button of the mobile record, not to the record', async () => {
    function Records() {
      const [open, setOpen] = useState(true)
      return (
        <Zone dock={open && (
          <Dock label="Inspecteur" tabsLabel="Ouverts" tabs={[{ key: 'x1', title: 'vpn', icon: 'cert' }]} activeKey="x1" onClose={() => setOpen(false)}>
            <p>panneau</p>
          </Dock>
        )}>
          <article className="mobile-record" data-open="x1"><button type="button" data-open="x1">vpn</button></article>
        </Zone>
      )
    }
    render(<Records />)
    fireEvent.click(screen.getByRole('button', { name: 'inspector.close' }))
    await act(frame)
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'vpn' }))
  })
})

describe('the open tabs and the body', () => {
  it('repeats no name for a single object: its heading says it', () => {
    const { container } = render(<Page />)
    expect(container.querySelector('.open-tabs')).toBeNull()
    expect(screen.getByRole('heading', { name: 'Objet 1' })).toBeInTheDocument()
  })
  it('selects and closes the open objects, by click, the arrows and Delete', () => {
    const { container } = render(<Page multi />)
    const strip = container.querySelector('.open-tabs')
    const [vpn, api] = within(strip).getAllByRole('button', { pressed: undefined }).filter((b) => b.dataset.active)
    expect(vpn).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(api)
    expect(screen.getByRole('heading', { name: 'Objet 2' })).toBeInTheDocument()
    fireEvent.keyDown(api, { key: 'ArrowLeft' })
    expect(screen.getByRole('heading', { name: 'Objet 1' })).toBeInTheDocument()
    fireEvent.keyDown(api, { key: 'Delete' })
    // One object left: no strip any more
    expect(container.querySelector('.open-tabs')).toBeNull()
  })
  it('closes a tab by its own button', () => {
    const { container } = render(<Page multi />)
    fireEvent.click(screen.getByRole('button', { name: 'inspector.closeTab {"name":"api"}' }))
    expect(container.querySelector('.open-tab')).toBeNull()
  })
  it('marks an object kept open from the menu', () => {
    const onKeep = vi.fn()
    const props = { label: 'd', tabsLabel: 't', tabs: [{ key: 1, title: 'vpn', icon: 'cert' }], activeKey: 1, onClose: () => {}, onKeep }
    const { rerender } = render(<Zone dock={<Dock {...props} />} />)
    expect(entry('inspector.keepOpen', 'menuitemcheckbox')).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(screen.getByRole('menuitemcheckbox', { name: 'inspector.keepOpen' }))
    expect(onKeep).toHaveBeenCalledTimes(1)
    rerender(<Zone dock={<Dock {...props} kept />} />)
    expect(entry('inspector.keepOpen', 'menuitemcheckbox')).toHaveAttribute('aria-checked', 'true')
  })
  it('moves between the sections with the arrows, Home and End', () => {
    render(<Page />)
    const tabs = screen.getByRole('tablist', { name: 'Sections' })
    const [first] = within(tabs).getAllByRole('tab')
    expect(first).toHaveAttribute('aria-selected', 'true')
    expect(first).toHaveAttribute('tabindex', '0')
    fireEvent.keyDown(first, { key: 'ArrowLeft' })
    expect(screen.getByText('panneau history')).toBeInTheDocument()
    fireEvent.keyDown(first, { key: 'Home' })
    expect(screen.getByText('panneau overview')).toBeInTheDocument()
    fireEvent.click(within(tabs).getByRole('tab', { name: 'Chaîne' }))
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'tab-chain')
  })
  it('puts the objects beyond the width in the « +N » menu, the active one shown, the menu closing on a click elsewhere', () => {
    // jsdom measures nothing: the strip is said to hold room for one tab at 120 px
    const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(180)
    const { container } = render(<Page multi />)
    width.mockRestore()
    const more = screen.getByRole('button', { name: /\+1/ })
    expect(container.querySelectorAll('.open-tabs .open-tab')).toHaveLength(1)
    expect(container.querySelector('.open-tabs .open-tab.active')).toHaveTextContent('vpn')
    fireEvent.click(more)
    const menu = screen.getByRole('menu')
    expect(menu).not.toHaveAttribute('hidden')
    expect(document.activeElement).toBe(within(menu).getAllByRole('menuitem')[0])
    fireEvent.pointerDown(document.body)
    expect(document.getElementById('tabs-menu')).toHaveAttribute('hidden')
    fireEvent.click(more)
    fireEvent.click(within(screen.getByRole('menu')).getAllByRole('menuitem')[0])
    expect(screen.getByRole('heading', { name: 'Objet 2' })).toBeInTheDocument()
    expect(container.querySelector('.open-tabs .open-tab.active')).toHaveTextContent('api')
  })
})

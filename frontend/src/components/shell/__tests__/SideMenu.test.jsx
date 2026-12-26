/** The side menu: the plan by rights, the entry lit, the counts, the fold and its tips, the drawer, the foot. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, cleanup, render, screen, within, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter, Routes, Route, useLocation } from 'react-router'
import { ROLES, canFor } from './shellTestUtils'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, o) => (o && Object.keys(o).length ? `${k}|${Object.values(o).join(',')}` : k), i18n: { language: 'en' } }),
}))
vi.mock('../../WebSocketIndicator', () => ({ WebSocketIndicator: () => null }))
const detached = vi.hoisted(() => ({ value: null }))
vi.mock('../../detached/useDetached', () => ({ useDetached: () => detached.value }))
const prefetchModule = vi.hoisted(() => vi.fn())
vi.mock('../../../navigation/prefetch', () => ({ prefetchModule }))

import { SideMenu, MenuDrawer } from '../SideMenu'
import { resetHealthForTests } from '../health'
import { MODULES } from '../../../navigation/registry'

const NO_WORK = { counts: {}, jobs: [] }
const health = (body) => vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'ok', version: '3.13', ...body }) }))
const Where = () => <output data-testid="where">{useLocation().pathname}</output>
function menu({ permissions = ROLES.admin, activeId = 'dashboard', work = NO_WORK, rail = false, narrow = false, ...rest } = {}) {
  const props = { onToggle: vi.fn(), onOpenDrawer: vi.fn(), ...rest }
  render(
    <MemoryRouter>
      <SideMenu can={canFor(permissions)} activeId={activeId} work={work} rail={rail} narrow={narrow} {...props} />
      <Routes><Route path="*" element={<Where />} /></Routes>
    </MemoryRouter>,
  )
  return props
}
const nav = () => screen.getByRole('navigation', { name: 'shell.mainNav' })
const ids = () => within(nav()).getAllByRole('link').map((a) => a.getAttribute('data-module')).filter(Boolean)
const link = (id) => nav().querySelector(`a[data-module="${id}"]`)

beforeEach(() => { detached.value = null; resetHealthForTests(); health({}) })
afterEach(() => vi.unstubAllGlobals())

describe('the side menu', () => {
  it('draws the plan in titled groups, each list named by its title, a page drawn as a tab left out', () => {
    menu()
    expect([...nav().querySelectorAll('.side-title')].map((p) => p.textContent)).toEqual(['common.navPki', 'common.navProtocols', 'common.navGovernance', 'common.navAdmin'])
    expect(within(nav()).getByRole('list', { name: 'common.navPki' })).toContainElement(link('templates'))
    expect(ids().slice(0, 2)).toEqual(['dashboard', 'approvals'])
    expect(ids().at(-1)).toBe('tools')
    for (const m of MODULES.filter((x) => x.tabOf)) expect(link(m.id), m.id).toBeNull()
    // A group whose only entry bears its name has no title of its own
    expect(link('ssh-cas').closest('.side-group').querySelector('.side-title')).toBeNull()
  })

  it('leaves out what the account may not open, and a group left empty', () => {
    menu({ permissions: ROLES.viewer })
    expect(ids()).not.toContain('settings')
    expect(ids()).not.toContain('approvals')
    // Nothing left of a group, no title; the tools are everyone's
    expect(link('tools').closest('.side-group').querySelectorAll('a')).toHaveLength(1)
    cleanup()
    menu({ permissions: ['read:crl'] })
    expect(nav().querySelector('[data-group="protocols"]')).toBeNull()
  })

  it('takes the pages other lots add from the registry it is given', () => {
    const extra = [{ id: 'windows', path: '/windows', labelKey: 'x.windows', group: 'protocols', glyph: 'server', guard: 'admin' }]
    menu({ modules: [...MODULES, ...extra] })
    expect(link('windows').closest('[data-group]')).toHaveAttribute('data-group', 'protocols')
    expect(link('windows')).toHaveAttribute('href', '/windows')
  })

  it('lights the page shown, and the entry of a page drawn as its tab', () => {
    menu({ activeId: 'cas' })
    expect(link('cas')).toHaveAttribute('aria-current', 'page')
    expect(nav().querySelectorAll('[aria-current]')).toHaveLength(1)
  })
  it('lights Activity on the system logs, its second tab', () => {
    menu({ activeId: 'logs' })
    expect(link('audit')).toHaveAttribute('aria-current', 'true')
    expect(nav().querySelectorAll('[aria-current]')).toHaveLength(1)
  })

  it('brings the current entry in view, when the rights add it after the first frame too', () => {
    const seen = []
    Element.prototype.scrollIntoView = function scrollIntoView() { seen.push(this.dataset.module) }
    try {
      const at = (permissions) => <MemoryRouter><SideMenu can={canFor(permissions)} activeId="settings" work={NO_WORK} rail={false} narrow={false} onToggle={() => {}} onOpenDrawer={() => {}} /></MemoryRouter>
      const { rerender } = render(at(ROLES.viewer))
      expect(seen).toEqual([])
      rerender(at(ROLES.admin))
      expect(seen).toEqual(['settings'])
    } finally { delete Element.prototype.scrollIntoView }
  })

  it('says which end of the entries is out of view, and nothing when all of them fit', () => {
    menu()
    const scroll = document.querySelector('.side-scroll')
    const at = (scrollTop, scrollHeight = 900) => {
      Object.entries({ scrollTop, scrollHeight, clientHeight: 600 }).forEach(([k, value]) => Object.defineProperty(scroll, k, { configurable: true, value }))
      fireEvent.scroll(scroll)
      return scroll.dataset.more
    }
    expect(at(0)).toBe('down')
    expect(at(150)).toBe('up down')
    expect(at(300)).toBe('up')
    expect(at(0, 600)).toBe('')
  })

  it('counts what waits on its entry, says it, and keeps it once the link is followed', async () => {
    const user = userEvent.setup()
    menu({ work: { counts: { approvals: 2, certificates: 120 }, jobs: [] } })
    expect(link('approvals').querySelector('.side-count')).toHaveTextContent('2')
    expect(link('certificates').querySelector('.side-count')).toHaveTextContent('99+')
    expect(screen.getByRole('link', { name: /shell\.count\.renewals\|120/ })).toBe(link('certificates'))
    await user.click(link('certificates'))
    expect(screen.getByTestId('where')).toHaveTextContent('/certificates')
    expect(link('certificates').querySelector('.side-count')).toHaveTextContent('99+')
  })
  it('draws no count of nothing, nor of what is not known yet', () => {
    menu({ work: { counts: { approvals: 0, certificates: null }, jobs: [] } })
    expect(nav().querySelector('.side-count')).toBeNull()
  })

  it('loads the code of an entry pointed at or focused', () => {
    menu()
    fireEvent.mouseEnter(link('cas'))
    fireEvent.focus(link('acme'))
    expect(prefetchModule.mock.calls.map(([id]) => id)).toEqual(['cas', 'acme'])
  })

  it('folds and unfolds from its button', async () => {
    const user = userEvent.setup()
    const { onToggle, onOpenDrawer } = menu()
    const button = screen.getByRole('button', { name: 'shell.menu.collapse' })
    expect(button).toHaveAttribute('aria-expanded', 'true')
    await user.click(button)
    expect(onToggle).toHaveBeenCalledTimes(1)
    expect(onOpenDrawer).not.toHaveBeenCalled()
  })
  it('opens the drawer instead in a window too narrow for the whole menu', async () => {
    const user = userEvent.setup()
    const { onToggle, onOpenDrawer } = menu({ rail: true, narrow: true })
    await user.click(screen.getByRole('button', { name: 'shell.menu.expand' }))
    expect(onOpenDrawer).toHaveBeenCalledTimes(1)
    expect(onToggle).not.toHaveBeenCalled()
  })

  it('folded, names an entry on hover and on focus, its count with it, until Escape or the pointer leaves', () => {
    menu({ rail: true, work: { counts: { approvals: 2 }, jobs: [] } })
    const tip = () => document.querySelector('.side-tip')?.textContent
    expect(tip()).toBeUndefined()
    fireEvent.mouseOver(link('approvals'))
    expect(tip()).toBe('common.approvals · shell.count.approvals|2')
    // Escape taken by the tip: the panel under it hears the next one only
    expect(fireEvent.keyDown(link('approvals'), { key: 'Escape' })).toBe(false)
    expect(tip()).toBeUndefined()
    expect(fireEvent.keyDown(link('approvals'), { key: 'Escape' })).toBe(true)
    fireEvent.focus(link('cas'))
    expect(tip()).toBe('shell.bar.cas')
    fireEvent.blur(link('cas'))
    expect(tip()).toBeUndefined()
    // The names stay in the page for assistive technology
    expect(within(nav()).getByRole('link', { name: 'shell.bar.cas' })).toBe(link('cas'))
  })
  it('whole, draws no tip', () => {
    menu()
    fireEvent.mouseOver(link('cas'))
    expect(document.querySelector('.side-tip')).toBeNull()
  })
})

describe('the foot of the menu', () => {
  const service = () => document.querySelector('.side-service')
  it('is one line, a dot and the version: a service that runs is said to assistive technology and in the tip', async () => {
    menu()
    expect(await screen.findByText('shell.version|3.13')).toBeInTheDocument()
    expect(document.querySelector('.side-foot').querySelectorAll('a, button, ul')).toHaveLength(0)
    expect(service().querySelector('[role="status"]')).toHaveTextContent('shell.statusRunning')
    expect(service().querySelector('.sr-only')).toHaveTextContent('shell.statusRunning')
    expect(service()).toHaveAttribute('title', 'shell.statusRunning · shell.version|3.13')
    expect(service().querySelector('.dot')).toHaveClass('good')
    expect(document.getElementById('ha-button')).toBeNull()
  })
  it('says when the service does not answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('down')))
    menu()
    await waitFor(() => expect(document.querySelector('.side-service [role="status"]')).toHaveTextContent('shell.statusUnreachable'))
    // In words on the line: a colour alone would not say it
    expect(service().querySelector('.sr-only')).toBeNull()
    expect(document.querySelector('.side-service .dot')).toHaveClass('bad')
  })
  it('opens the nodes from the cluster line for who may read them; plain text for the others', async () => {
    health({ ha: true, node_id: 'n1', leader: true, cluster: { leader_node_id: 'n1', nodes: 3, stale: 1 } })
    const onShowNodes = vi.fn()
    menu({ onShowNodes })
    fireEvent.click(await screen.findByRole('button', { name: 'shell.haIndicatorLabel|shell.haLate|1' }))
    expect(onShowNodes).toHaveBeenCalledTimes(1)
    expect(service().getAttribute('title')).toContain('shell.haNode|n1 · shell.haLeader')
  })
  it('gives the cluster as text without the right to its nodes', async () => {
    health({ ha: true, node_id: 'n1', leader: false, cluster: { leader_node_id: 'n2', nodes: 2, stale: 0 } })
    menu()
    expect(await screen.findByText('shell.haNodes|2')).toBeInTheDocument()
    expect(document.getElementById('ha-button').tagName).toBe('SPAN')
  })
  it('says safe mode in words', async () => {
    health({ safe_mode: true })
    menu()
    await waitFor(() => expect(service().querySelector('.side-label')).toHaveTextContent('shell.statusSafeMode'))
    expect(service().querySelector('.sr-only')).toBeNull()
  })
  it('leads from a running job to its page', () => {
    menu({ work: { counts: {}, jobs: [{ id: 7, kind: 'backup' }, { id: 8, kind: 'audit_verify' }, { id: 9, kind: 'new_kind' }] } })
    expect([...document.querySelectorAll('[data-job]')].map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
      ['shell.activity.jobs.backup', '/settings?tab=backup'], ['shell.activity.jobs.audit_verify', '/audit'], ['shell.activity.jobs.other', '/'],
    ])
  })
  it('lists the detached windows, the front one first, and brings the one chosen in front', async () => {
    const user = userEvent.setup()
    const front = vi.fn()
    detached.value = { available: true, front, windows: [{ key: 'a', kind: 'certificate', title: 'vpn', z: 1 }, { key: 'b', kind: 'certificate', title: 'api', z: 2 }] }
    menu()
    await user.click(screen.getByRole('button', { name: 'shell.activity.windows|2' }))
    const items = within(screen.getByRole('menu', { name: 'shell.activity.windowsLabel' })).getAllByRole('menuitem')
    expect(items.map((b) => b.textContent)).toEqual(['api', 'vpn'])
    await user.click(items[1])
    expect(front).toHaveBeenCalledWith('a', { focus: true })
  })
})

describe('the drawer', () => {
  // A dialog gives the focus back a frame after it goes: not in the next test
  afterEach(async () => { cleanup(); await new Promise((r) => requestAnimationFrame(r)) })
  const Shell = () => {
    const [open, setOpen] = useState(false)
    return (
      <>
        <button type="button" id="menu-button" onClick={() => setOpen(true)}>open</button>
        {open && <MenuDrawer can={canFor(ROLES.admin)} activeId="cas" work={{ counts: { approvals: 1 }, jobs: [] }} onClose={() => setOpen(false)} />}
        <Where />
      </>
    )
  }
  const draw = () => { render(<MemoryRouter initialEntries={['/cas']}><Shell /></MemoryRouter>); return userEvent.setup() }
  const drawer = () => screen.queryByRole('dialog', { name: 'common.menu' })

  it('holds the same menu, counts and foot, in a modal dialog', async () => {
    const user = draw()
    await user.click(screen.getByRole('button', { name: 'open' }))
    expect(drawer()).toHaveAttribute('aria-modal', 'true')
    expect(ids()).toContain('settings')
    expect(link('cas')).toHaveAttribute('aria-current', 'page')
    expect(link('approvals').querySelector('.side-count')).toHaveTextContent('1')
    expect(drawer().contains(document.activeElement)).toBe(true)
  })
  it('closes on Escape, the focus back on its button', async () => {
    const user = draw()
    await user.click(screen.getByRole('button', { name: 'open' }))
    await user.keyboard('{Escape}')
    expect(drawer()).toBeNull()
    await waitFor(() => expect(screen.getByRole('button', { name: 'open' })).toHaveFocus())
  })
  it('closes once a page is chosen, the current one too', async () => {
    const user = draw()
    await user.click(screen.getByRole('button', { name: 'open' }))
    await user.click(link('acme'))
    expect(drawer()).toBeNull()
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/acme'))
    await user.click(screen.getByRole('button', { name: 'open' }))
    await user.click(link('acme'))
    expect(drawer()).toBeNull()
  })
  it('closes on Back, the page and its history left as they were', async () => {
    const user = draw()
    const marks = () => !!window.history.state?.menuDrawer
    const heard = vi.fn()
    window.addEventListener('popstate', heard)
    try {
      await user.click(screen.getByRole('button', { name: 'open' }))
      expect(marks()).toBe(true)
      act(() => window.history.back())
      await waitFor(() => expect(drawer()).toBeNull())
      expect(marks()).toBe(false)
      await waitFor(() => expect(screen.getByRole('button', { name: 'open' })).toHaveFocus())
      // Closed another way, its entry goes with it; the router hears of neither
      await user.click(screen.getByRole('button', { name: 'open' }))
      await user.keyboard('{Escape}')
      await waitFor(() => expect(marks()).toBe(false))
      expect(heard).not.toHaveBeenCalled()
      expect(screen.getByTestId('where')).toHaveTextContent('/cas')
    } finally { window.removeEventListener('popstate', heard) }
  })
  it('leaves a click with a key held to the browser, which opens a tab of its own', async () => {
    const user = draw()
    await user.click(screen.getByRole('button', { name: 'open' }))
    // Kept from jsdom, which has no tab to open
    let taken
    const last = (e) => { taken = e.defaultPrevented; e.preventDefault() }
    document.addEventListener('click', last)
    fireEvent.click(link('acme'), { ctrlKey: true })
    document.removeEventListener('click', last)
    expect(taken).toBe(false)
    expect(drawer()).not.toBeNull()
    expect(screen.getByTestId('where')).toHaveTextContent('/cas')
  })
  it('closes on a click beside it', async () => {
    const user = draw()
    await user.click(screen.getByRole('button', { name: 'open' }))
    fireEvent.click(drawer())
    expect(drawer()).toBeNull()
  })
})

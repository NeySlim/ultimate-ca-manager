/**
 * The shell's panels, two by two: one open at a time (opening one closes the other), a click outside and
 * Escape close each, and the notifications' cross closes them after another menu was opened.
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { ROLES, tStub } from './shellTestUtils'

const perms = vi.hoisted(() => ({ list: ['*'] }))
const auth = vi.hoisted(() => ({ checked: true, authed: true }))
const probe = vi.hoisted(() => ({ showWarning: vi.fn(), getStats: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: tStub, i18n: { language: 'en', changeLanguage: vi.fn() } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'probe', role: 'admin' }, logout: vi.fn(), permissions: perms.list, authMethod: null, isAuthenticated: auth.authed, sessionChecked: auth.checked }),
}))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), themes: [] }),
}))
vi.mock('../../../contexts/NotificationContext', () => ({ useNotification: () => ({ showWarning: probe.showWarning }) }))
vi.mock('../../WebSocketIndicator', () => ({ WebSocketIndicator: () => null }))
vi.mock('../../../services', () => ({
  certificatesService: { getStats: probe.getStats },
  settingsService: { getExpiryAlerts: vi.fn().mockResolvedValue({ data: {} }) },
  acmeService: {}, crlService: {},
}))
vi.mock('../../../services/dashboard.service', () => ({ dashboardService: { getQueue: vi.fn().mockResolvedValue({ data: { items: [] } }) } }))
vi.mock('../../../services/audit.service', () => ({ default: { getLogs: vi.fn().mockResolvedValue({ data: [] }) } }))
vi.mock('../../CommandPalette', async () => {
  const actual = await vi.importActual('../../CommandPalette')
  return {
    ...actual,
    CommandPalette: ({ open, onOpenChange, can, onOpenHelp }) => (
      <div data-testid="palette" data-open={String(open)} data-read-logs={String(!!can?.isAdmin())}
        data-write-certs={String(!!can?.hasPermission('write:certificates'))}>
        {open && <button type="button" onClick={() => onOpenChange(false)}>close palette</button>}
        {open && onOpenHelp && <button type="button" onClick={() => { onOpenChange(false); onOpenHelp() }}>palette help</button>}
      </div>
    ),
  }
})
vi.mock('../../UpdatePopup', () => ({ UpdatePopup: () => <div data-testid="update-popup" /> }))
vi.mock('../../KofiSupportCard', () => ({ KofiSupportCard: () => <div data-testid="kofi" /> }))

import { AppShell } from '../../AppShell'
import { loadEnglishHelp } from '../../../data/helpData'
import { InspectorProvider } from '../../../contexts/InspectorContext'

beforeAll(async () => { await loadEnglishHelp() })
beforeEach(() => {
  perms.list = ROLES.admin
  auth.checked = true
  auth.authed = true
  probe.getStats.mockReset().mockResolvedValue({ data: {} })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'ok', version: '3.0.0' }) }))
})

const tree = () => (
  <InspectorProvider>
    <MemoryRouter initialEntries={['/certificates']}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="*" element={<p>page body <button type="button">outside</button></p>} />
        </Route>
      </Routes>
    </MemoryRouter>
  </InspectorProvider>
)

function setup() {
  const user = userEvent.setup()
  const { rerender } = render(tree())
  user.rerender = () => rerender(tree())
  return user
}

const button = (id) => document.getElementById(id)
const expanded = (id) => () => button(id)?.getAttribute('aria-expanded') === 'true'
// Each panel: how it opens and how it reads open
const PANELS = {
  notifications: { open: (u) => u.click(button('notif-button')), isOpen: expanded('notif-button') },
  account: { open: (u) => u.click(button('user-button')), isOpen: expanded('user-button') },
  help: { open: (u) => u.click(document.querySelector('.help-button')), isOpen: () => !!screen.queryByTestId('help-dialog') },
  palette: { open: (u) => u.click(button('shell-search')), isOpen: () => screen.getByTestId('palette').dataset.open === 'true' },
}
const names = Object.keys(PANELS)
const POPOVERS = ['notifications', 'account']
// The help and the palette are modal dialogs: the bar behind them is inert, only the other dialog follows them
const MODALS = ['help', 'palette']
const pairs = names.flatMap((a) => names.filter((b) => b !== a && !(MODALS.includes(a) && POPOVERS.includes(b))).map((b) => [a, b]))

describe('the palette and the session check', () => {
  // Rights unknown until the check answers: the request waits for it, then the palette opens
  it('neither Ctrl K nor the search button shows it before the session is checked', async () => {
    auth.checked = false
    const user = setup()
    await user.keyboard('{Control>}k{/Control}')
    await user.click(button('shell-search'))
    expect(screen.getByTestId('palette').dataset.open).toBe('false')
  })

  it('a Ctrl K pressed before the check opens it once the session is checked', async () => {
    auth.checked = false
    const user = setup()
    await user.keyboard('{Control>}k{/Control}')
    expect(screen.getByTestId('palette').dataset.open).toBe('false')
    auth.checked = true
    user.rerender()
    await waitFor(() => expect(screen.getByTestId('palette').dataset.open).toBe('true'))
  })

  it('a Ctrl K pressed before a check that finds no session never shows it', async () => {
    auth.checked = false
    auth.authed = false
    const user = setup()
    await user.keyboard('{Control>}k{/Control}')
    auth.checked = true
    user.rerender()
    expect(screen.getByTestId('palette').dataset.open).toBe('false')
  })

  it('Ctrl K opens it once the session is checked', async () => {
    const user = setup()
    await user.keyboard('{Control>}k{/Control}')
    await waitFor(() => expect(screen.getByTestId('palette').dataset.open).toBe('true'))
  })
})

describe('the panels of the shell', () => {
  it('the drawer of the menu closes the panel open before it, and closes for the help', async () => {
    vi.stubGlobal('matchMedia', (q) => ({ matches: 390 <= Number(q.match(/(\d+)px/)?.[1]), addEventListener() {}, removeEventListener() {} }))
    try {
      const user = setup()
      const drawer = () => screen.queryByTestId('menu-drawer')
      await PANELS.account.open(user)
      await user.click(button('menu-button'))
      expect(drawer()).not.toBeNull()
      expect(PANELS.account.isOpen()).toBe(false)
      fireEvent.keyDown(window, { key: '?' })
      await waitFor(() => expect(PANELS.help.isOpen()).toBe(true))
      expect(drawer()).toBeNull()
    } finally { vi.unstubAllGlobals() }
  })

  it.each(pairs)('opening %s then %s leaves only the second open', async (a, b) => {
    const user = setup()
    await PANELS[a].open(user)
    await waitFor(() => expect(PANELS[a].isOpen()).toBe(true))
    await PANELS[b].open(user)
    await waitFor(() => expect(PANELS[b].isOpen()).toBe(true))
    expect(PANELS[a].isOpen()).toBe(false)
  })

  it.each(POPOVERS)('a click outside closes %s', async (name) => {
    const user = setup()
    await PANELS[name].open(user)
    expect(PANELS[name].isOpen()).toBe(true)
    fireEvent.mouseDown(screen.getByRole('button', { name: 'outside' }))
    expect(PANELS[name].isOpen()).toBe(false)
  })

  it.each(POPOVERS)('Escape closes %s', async (name) => {
    const user = setup()
    await PANELS[name].open(user)
    expect(PANELS[name].isOpen()).toBe(true)
    await user.keyboard('{Escape}')
    expect(PANELS[name].isOpen()).toBe(false)
  })

  it('a click inside the notifications keeps them open; the cross closes them after the account menu was opened', async () => {
    const user = setup()
    await PANELS.notifications.open(user)
    fireEvent.mouseDown(document.getElementById('notif-title'))
    expect(PANELS.notifications.isOpen()).toBe(true)
    await PANELS.account.open(user)
    expect(PANELS.notifications.isOpen()).toBe(false)
    await PANELS.notifications.open(user)
    expect(PANELS.account.isOpen()).toBe(false)
    await user.click(button('notif-close'))
    expect(PANELS.notifications.isOpen()).toBe(false)
    expect(button('notif-button')).toHaveFocus()
  })
})

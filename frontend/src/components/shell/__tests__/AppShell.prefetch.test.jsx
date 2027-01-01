/** The shell around the page: bar, menu, search entries, help, and the overlays it keeps mounted. */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { lazy } from 'react'
import { render, act, cleanup } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'
import { tStub } from './shellTestUtils'

const perms = vi.hoisted(() => ({ list: ['*'] }))
const session = vi.hoisted(() => ({ loading: false }))
const probe = vi.hoisted(() => ({ showWarning: vi.fn(), getStats: vi.fn(), prefetch: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: tStub, i18n: { language: 'en', changeLanguage: vi.fn() } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'probe', role: 'admin' }, logout: vi.fn(), permissions: perms.list, authMethod: null, isAuthenticated: !session.loading, loading: session.loading, sessionChecked: !session.loading }),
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
vi.mock('../../../services/overview.service', () => ({ overviewService: { getQueue: vi.fn().mockResolvedValue({ data: { items: [] } }) } }))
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

vi.mock('../../../navigation/prefetch', () => ({
  prefetchMenuAtIdle: (...a) => { probe.prefetch(...a); return () => {} },
  prefetchModule: vi.fn(),
}))

import { AppShell } from '../../AppShell'

afterEach(() => { cleanup(); probe.prefetch.mockClear(); session.loading = false })

describe('menu prefetch is gated by the page being ready', () => {
  it('nothing while the page chunk is pending, the menu once it is drawn', async () => {
    let release
    const Late = lazy(() => new Promise((r) => { release = () => r({ default: () => <p>late page</p> }) }))
    render(
      <MemoryRouter initialEntries={['/x']}>
        <Routes><Route element={<AppShell />}><Route path="/x" element={<Late />} /></Route></Routes>
      </MemoryRouter>
    )
    expect(probe.prefetch).not.toHaveBeenCalled()
    await act(async () => { release() })
    expect(probe.prefetch).toHaveBeenCalledTimes(1)
  })

  it('nothing while the session is checked: what a guard draws meanwhile is not the page', async () => {
    let release
    const Late = lazy(() => new Promise((r) => { release = () => r({ default: () => <p>late page</p> }) }))
    const Guarded = () => (session.loading ? <p>checking</p> : <Late />)
    const tree = () => (
      <MemoryRouter initialEntries={['/x']}>
        <Routes><Route element={<AppShell />}><Route path="/x" element={<Guarded />} /></Route></Routes>
      </MemoryRouter>
    )
    session.loading = true
    const { rerender, findByText } = render(tree())
    await findByText('checking')
    expect(probe.prefetch).not.toHaveBeenCalled()
    session.loading = false
    await act(async () => { rerender(tree()) })
    expect(probe.prefetch).not.toHaveBeenCalled()
    await act(async () => { release() })
    await findByText('late page')
    expect(probe.prefetch).toHaveBeenCalledTimes(1)
  })
})

/**
 * DiscoveryPage: the views « Expiring within 30 days » and « Expired » count what GET /discovery/stats
 * counts, and ask the server for that set (`expiry`), for the list and for the export alike.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { apiContract } from '../../test/apiContract'

const authState = vi.hoisted(() => ({ permissions: ['*'] }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }),
  useAuth: () => ({ user: { id: 1, username: 'probe' }, permissions: authState.permissions }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true, isTouch: false, isLargeScreen: true, screenWidth: 1440, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn(), resolvedTheme: 'dark', themes: ['light', 'dark'] }),
  useInspector: () => ({ openEntity: vi.fn(), closeWindow: vi.fn(), windows: [], prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn() }),
}))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false, isTablet: false }) }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: authState.permissions }) }))
vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  WebSocketProvider: ({ children }) => children,
  EventType: {},
  ConnectionState: { DISCONNECTED: 'disconnected' },
}))
vi.mock('../../services', () => ({
  discoveryService: {
    getStats: vi.fn(), getAll: vi.fn(), export: vi.fn(),
    getProfiles: vi.fn().mockResolvedValue({ data: [] }),
    getRuns: vi.fn().mockResolvedValue({ data: [] }),
    scan: vi.fn(), scanProfile: vi.fn(), delete: vi.fn(), deleteAll: vi.fn(),
    createProfile: vi.fn(), updateProfile: vi.fn(), deleteProfile: vi.fn(), bulkResolveDns: vi.fn(),
  },
}))

import DiscoveryPage from '../DiscoveryPage'
import { discoveryService } from '../../services'

const views = async () => within(await screen.findByRole('group', { name: 'discovery.filterByState' }))

beforeEach(() => {
  vi.clearAllMocks()
  const stats = apiContract('discovery_stats')
  stats.managed = 2
  stats.expired = 4
  stats.expiring_soon = 7
  discoveryService.getStats.mockResolvedValue({ data: stats })
  discoveryService.getAll.mockResolvedValue({ data: apiContract('discovery_list_expired') })
  discoveryService.export.mockResolvedValue(new Blob(['x']))
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
})

describe('DiscoveryPage: the expiry views', () => {
  it('counts the expired and the expiring certificates as the server does', async () => {
    render(<MemoryRouter initialEntries={['/discovery?tab=discovered']}><DiscoveryPage /></MemoryRouter>)
    const expiring = await (await views()).findByRole('button', { name: /discovery\.found\.view\.expiring/ })
    await waitFor(() => expect(expiring.querySelector('.chip-count').textContent).toBe('7'))
    expect((await views()).getByRole('button', { name: /discovery\.found\.view\.expired/ }).querySelector('.chip-count').textContent).toBe('4')
  })

  it.each(['expired', 'expiring'])('asks the server for the %s view, for the list and the export', async (view) => {
    render(<MemoryRouter initialEntries={['/discovery?tab=discovered']}><DiscoveryPage /></MemoryRouter>)
    fireEvent.click(await (await views()).findByRole('button', { name: new RegExp(`discovery\\.found\\.view\\.${view}\\d*$`) }))
    await waitFor(() => expect(discoveryService.getAll.mock.calls.at(-1)[0].expiry).toBe(view))
    expect(discoveryService.getAll.mock.calls.at(-1)[0].status).toBeUndefined()
    fireEvent.click(screen.getByRole('button', { name: 'common.export' }))
    await waitFor(() => expect(discoveryService.export).toHaveBeenCalled())
    expect(discoveryService.export.mock.calls[0][1]).toMatchObject({ expiry: view })
    expect(discoveryService.export.mock.calls[0][1].status).toBeUndefined()
  })

  it('still sends a state view as a status', async () => {
    render(<MemoryRouter initialEntries={['/discovery?tab=discovered']}><DiscoveryPage /></MemoryRouter>)
    fireEvent.click(await (await views()).findByRole('button', { name: /discovery\.found\.state\.managed/ }))
    await waitFor(() => expect(discoveryService.getAll.mock.calls.at(-1)[0].status).toEqual(['managed']))
    expect(discoveryService.getAll.mock.calls.at(-1)[0].expiry).toBeUndefined()
  })
})

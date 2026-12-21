/**
 * Discovery: the found list shows the answer to its latest request; a slower earlier one never
 * replaces the search typed meanwhile, nor ends its loading, nor shows its error.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const authState = vi.hoisted(() => ({ permissions: ['*'] }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && opts.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useAuth: () => ({ user: { id: 1, username: 'probe' }, permissions: authState.permissions }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: authState.permissions }) }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  WebSocketProvider: ({ children }) => children,
  EventType: {},
  ConnectionState: { DISCONNECTED: 'disconnected' },
}))
const svc = vi.hoisted(() => ({
  getStats: vi.fn(), getProfiles: vi.fn(), getAll: vi.fn(), getRuns: vi.fn(), getById: vi.fn(),
  scan: vi.fn(), scanProfile: vi.fn(), delete: vi.fn(), deleteAll: vi.fn(),
  createProfile: vi.fn(), updateProfile: vi.fn(), deleteProfile: vi.fn(), bulkResolveDns: vi.fn(), export: vi.fn(),
}))
vi.mock('../../services', () => ({ discoveryService: svc }))
const jobsApi = vi.hoisted(() => ({ get: vi.fn(), list: vi.fn(), cancel: vi.fn() }))
vi.mock('../../services/jobs.service', async (importOriginal) => ({ ...(await importOriginal()), default: jobsApi }))

import DiscoveryPage from '../DiscoveryPage'


const found = (target) => ({ data: { items: [{ id: 5, target, port: 443, status: 'unmanaged', subject: `CN=${target}` }], total: 1 } })

describe('DiscoveryPage stale answers', () => {
  let calls
  beforeEach(() => {
    vi.clearAllMocks()
    calls = []
    svc.getProfiles.mockResolvedValue({ data: [] })
    svc.getRuns.mockResolvedValue({ data: { items: [], total: 0 } })
    svc.getStats.mockResolvedValue({ data: { total: 1 } })
    svc.getAll.mockImplementation(() => new Promise((resolve, reject) => calls.push({ resolve, reject })))
  })
  const typeSearch = async () => {
    render(<MemoryRouter initialEntries={['/discovery?tab=discovered']}><DiscoveryPage /></MemoryRouter>)
    fireEvent.change(await screen.findByRole('searchbox'), { target: { value: 'wanted' } })
    await waitFor(() => expect(calls.length).toBeGreaterThanOrEqual(2))
  }

  it('keeps the search results when the opening list arrives after them', async () => {
    await typeSearch()
    const [first, last] = [calls[0], calls.at(-1)]
    await act(async () => last.resolve(found('wanted.example.com')))
    await act(async () => first.resolve(found('other.example.com')))
    expect(screen.getAllByText(/wanted\.example\.com/).length).toBeGreaterThan(0)
    expect(screen.queryByText(/other\.example\.com/)).not.toBeInTheDocument()
  })

  it('shows no read failure from an earlier request that fails after the latest', async () => {
    await typeSearch()
    const [first, last] = [calls[0], calls.at(-1)]
    await act(async () => last.resolve(found('wanted.example.com')))
    await act(async () => first.reject(new Error('slow and failed')))
    expect(screen.queryByText('discovery.errors.loadFailed')).not.toBeInTheDocument()
    expect(screen.getAllByText(/wanted\.example\.com/).length).toBeGreaterThan(0)
  })

  it('stays loading while the latest request is in flight, whatever an earlier one does', async () => {
    await typeSearch()
    await act(async () => calls[0].resolve(found('other.example.com')))
    expect(screen.getByText('table.loadingRows')).toBeInTheDocument()
    expect(screen.queryByText(/other\.example\.com/)).not.toBeInTheDocument()
  })

  // A resolution already ended when the page opens: its reload meets the opening load in flight
  describe('a DNS resolution ending during the opening load', () => {
    const open = async () => {
      jobsApi.list.mockResolvedValueOnce({ data: [{ id: 'j1', kind: 'discovery_dns', state: 'succeeded', result: { data: { updated: 1, total: 1 } } }] })
      render(<MemoryRouter initialEntries={['/discovery?tab=discovered']}><DiscoveryPage /></MemoryRouter>)
      await waitFor(() => expect(calls.length).toBe(2))
    }

    it('shows the failure, not an empty list, when the reload fails and the opening load succeeds', async () => {
      await open()
      await act(async () => calls[1].reject(new Error('reload failed')))
      await act(async () => calls[0].resolve(found('wanted.example.com')))
      expect(await screen.findByText('discovery.errors.loadFailed')).toBeInTheDocument()
    })

    it('keeps the reloaded list when the opening load fails after it', async () => {
      await open()
      await act(async () => calls[1].resolve(found('wanted.example.com')))
      await act(async () => calls[0].reject(new Error('slow and failed')))
      expect(screen.queryByText('discovery.errors.loadFailed')).not.toBeInTheDocument()
      expect(screen.getAllByText(/wanted\.example\.com/).length).toBeGreaterThan(0)
    })
  })
})

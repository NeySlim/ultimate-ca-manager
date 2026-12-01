/**
 * The reverse DNS names of the certificates found (#461): the host cell leads with the name and
 * keeps the address under it, the dock says the name or its absence.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const authState = vi.hoisted(() => ({ permissions: ['*'] }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && Object.keys(opts).length ? `${key}:${JSON.stringify(opts)}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn() }))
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
  createProfile: vi.fn(), updateProfile: vi.fn(), deleteProfile: vi.fn(), export: vi.fn(),
  bulkResolveDns: vi.fn(), dnsResolution: vi.fn(),
}))
vi.mock('../../services', () => ({ discoveryService: svc }))

import DiscoveryPage from '../DiscoveryPage'

const FOUND = [
  { id: 5, target: '192.0.2.10', port: 443, status: 'unmanaged', subject: 'CN=intranet.example.com', dns_hostname: 'web1.example.net', not_after: '2027-01-01T00:00:00Z' },
  { id: 6, target: '192.0.2.11', port: 8443, status: 'unmanaged', subject: 'CN=api', sni_hostname: 'api.example.net', dns_hostname: 'host11.example.net' },
  { id: 7, target: '192.0.2.12', port: 443, status: 'unmanaged', subject: 'CN=bare' },
]
const renderAt = (url = '/discovery?tab=discovered') => render(<MemoryRouter initialEntries={[url]}><DiscoveryPage /></MemoryRouter>)
const hostCell = (name) => screen.getByRole('button', { name }).closest('tr').querySelectorAll('td')[1]

beforeEach(() => {
  vi.clearAllMocks()
  authState.permissions = ['*']
  svc.getProfiles.mockResolvedValue({ data: [] })
  svc.getRuns.mockResolvedValue({ data: [] })
  svc.getAll.mockResolvedValue({ data: { items: FOUND, total: 3 } })
  svc.getStats.mockResolvedValue({ data: { total: 3, managed: 0, unmanaged: 3, errors: 0 } })
  svc.getById.mockResolvedValue({ data: {} })
  svc.dnsResolution.mockResolvedValue({ data: { job: null } })
})

describe('the host of a certificate found', () => {
  it('leads with the reverse DNS name and keeps the address under it, both in the title', async () => {
    renderAt()
    await screen.findByRole('button', { name: 'intranet.example.com' })
    const cell = hostCell('intranet.example.com')
    expect(cell.querySelector('.host-name')).toHaveTextContent('web1.example.net')
    expect(cell.querySelector('.sub')).toHaveTextContent('192.0.2.10:443')
    expect(cell.getAttribute('title')).toContain('web1.example.net')
    expect(cell.getAttribute('title')).toContain('192.0.2.10:443')
  })

  it('prefers the SNI name to the reverse DNS name', async () => {
    renderAt()
    await screen.findByRole('button', { name: 'api' })
    const cell = hostCell('api')
    expect(cell.querySelector('.host-name')).toHaveTextContent('api.example.net')
    expect(cell.querySelector('.sub')).toHaveTextContent('192.0.2.11:8443')
  })

  it('keeps the address alone when there is no name', async () => {
    renderAt()
    await screen.findByRole('button', { name: 'bare' })
    const cell = hostCell('bare')
    expect(cell.querySelector('.host-name')).toBeNull()
    expect(cell).toHaveTextContent(/^192\.0\.2\.12:443$/)
  })
})

describe('the dock of a certificate found', () => {
  const dnsRow = (dock) => within(dock).getByText('discovery.reverseDnsName', { selector: 'dt' }).closest('.row')

  it('says the reverse DNS name', async () => {
    renderAt('/discovery?tab=discovered&item=5')
    const dock = await screen.findByRole('complementary', { name: 'atelier.detailOf' })
    expect(dnsRow(dock).querySelector('dd')).toHaveTextContent('web1.example.net')
  })

  it('says its absence with a dash', async () => {
    renderAt('/discovery?tab=discovered&item=7')
    const dock = await screen.findByRole('complementary', { name: 'atelier.detailOf' })
    const dd = dnsRow(dock).querySelector('dd')
    expect(dd).toHaveClass('absent')
    expect(dd).toHaveTextContent('—')
  })
})

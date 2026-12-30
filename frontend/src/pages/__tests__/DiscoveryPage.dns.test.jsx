/**
 * The reverse DNS names of the certificates found (#461): the host cell leads with the name and
 * keeps the address under it, the dock says the name or its absence; the resolution is a
 * background job on the view's scope, followed to its end, and one host's from its dock.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, within, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const authState = vi.hoisted(() => ({ permissions: ['*'] }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    // The figures of the resolution are shown; any other interpolation keeps its key alone
    t: (key, opts) => (opts && ('updated' in opts || 'done' in opts) ? `${key}:${JSON.stringify(opts)}` : key),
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
const jobsApi = vi.hoisted(() => ({ get: vi.fn(), list: vi.fn(), cancel: vi.fn() }))
vi.mock('../../services/jobs.service', async (importOriginal) => ({ ...(await importOriginal()), default: jobsApi }))

import DiscoveryPage from '../DiscoveryPage'
import { apiContract } from '../../test/apiContract.js'

const FOUND = [
  { id: 5, target: '192.0.2.10', port: 443, status: 'unmanaged', subject: 'CN=intranet.example.com', dns_hostname: 'web1.example.net', not_after: '2027-01-01T00:00:00Z' },
  { id: 6, target: '192.0.2.11', port: 8443, status: 'unmanaged', subject: 'CN=api', sni_hostname: 'api.example.net', dns_hostname: 'host11.example.net' },
  { id: 7, target: '192.0.2.12', port: 443, status: 'unmanaged', subject: 'CN=bare' },
]
const renderAt = (url = '/discovery?tab=discovered') => render(<MemoryRouter initialEntries={[url]}><DiscoveryPage /></MemoryRouter>)
const hostCell = (name) => screen.getByRole('button', { name }).closest('tr').querySelectorAll('td')[2] // after the box and the name

beforeEach(() => {
  vi.clearAllMocks()
  authState.permissions = ['*']
  svc.getProfiles.mockResolvedValue({ data: [{ id: 2, name: 'Site B', targets: ['192.0.2.0/24'], ports: [443] }] })
  svc.getRuns.mockResolvedValue({ data: { ...apiContract('discovery_runs'), items: [], total: 0 } })
  svc.getAll.mockResolvedValue({ data: { items: FOUND, total: 3 } })
  svc.getStats.mockResolvedValue({ data: { total: 3, managed: 0, unmanaged: 3, errors: 0 } })
  svc.getById.mockResolvedValue({ data: {} })
  svc.dnsResolution.mockResolvedValue({ data: { job: null } })
  jobsApi.list.mockResolvedValue({ data: [] })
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

// As the server answers: the 202 holds the job without its result, the page then follows it by
// GET /system/jobs/<id>, running (no result yet), then ended with its result
const STARTED = apiContract('discovery_bulk_resolve_dns')
const RUNNING = apiContract('system_jobs_discovery_dns_running')
const ENDED = apiContract('system_jobs_discovery_dns')
const started = (id = 'j1') => ({ ...STARTED, job: { ...STARTED.job, id } })
const running = (done, total, id = 'j1') => ({ ...RUNNING, id, progress: { done, total } })
const succeeded = (updated, total, id = 'j1') => ({
  ...ENDED, id, progress: { done: total, total },
  result: { ...ENDED.result, data: { ...ENDED.result.data, updated, total, cleared: 0, failed: 0 } },
})

describe('the resolution of the names', () => {
  it('runs on everything found, shows its progress with the button off, then reloads and says how many changed', async () => {
    let finish
    jobsApi.get.mockResolvedValueOnce({ data: running(1, 3) }).mockReturnValue(new Promise((resolve) => { finish = resolve }))
    svc.bulkResolveDns.mockResolvedValue({ data: started() })
    renderAt()
    const button = await screen.findByRole('button', { name: 'discovery.dns.resolveAll' })
    const reads = svc.getAll.mock.calls.length
    fireEvent.click(button)
    expect(svc.bulkResolveDns).toHaveBeenCalledWith({})
    expect(await screen.findByText('discovery.dns.progress:{"done":1,"total":3}', {}, { timeout: 3000 })).toBeInTheDocument()
    const off = document.querySelector('#found-dns')
    expect(off).toBeDisabled()
    expect(off).toHaveTextContent('discovery.dns.resolving')
    finish({ data: succeeded(2, 3) })
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('discovery.dns.done:{"updated":2,"total":3}'), { timeout: 4000 })
    expect(jobsApi.get).toHaveBeenCalledWith('j1')
    expect(svc.getAll.mock.calls.length).toBeGreaterThan(reads)
    await waitFor(() => expect(document.querySelector('#found-dns')).not.toBeDisabled())
    expect(screen.queryByText(/discovery.dns.progress/)).toBeNull()
  })

  it('runs on the profile the list is filtered on, and says so', async () => {
    svc.bulkResolveDns.mockResolvedValue({ data: started() })
    jobsApi.get.mockResolvedValue({ data: succeeded(0, 1) })
    renderAt()
    await screen.findByRole('button', { name: 'discovery.dns.resolveAll' })
    fireEvent.change(document.querySelector('#found-profile'), { target: { value: '2' } })
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.dns.resolveProfile' }))
    expect(svc.bulkResolveDns).toHaveBeenCalledWith({ profile_id: 2 })
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('discovery.dns.done:{"updated":0,"total":1}'), { timeout: 4000 })
  })

  it('resolves one host from its dock', async () => {
    svc.bulkResolveDns.mockResolvedValue({ data: started() })
    jobsApi.get.mockResolvedValue({ data: succeeded(1, 1) })
    renderAt('/discovery?tab=discovered&item=7')
    const dock = await screen.findByRole('complementary', { name: 'atelier.detailOf' })
    fireEvent.click(within(dock).getByRole('button', { name: 'discovery.dns.resolveOne' }))
    expect(svc.bulkResolveDns).toHaveBeenCalledWith({ ids: [7] })
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('discovery.dns.done:{"updated":1,"total":1}'), { timeout: 4000 })
  })

  it('offers neither the resolution nor the dock action without admin:system', async () => {
    authState.permissions = ['read:certificates']
    renderAt('/discovery?tab=discovered&item=7')
    const dock = await screen.findByRole('complementary', { name: 'atelier.detailOf' })
    expect(within(dock).queryByRole('button', { name: 'discovery.dns.resolveOne' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'discovery.dns.resolveAll' })).toBeNull()
    expect(jobsApi.list).not.toHaveBeenCalled()
  })

  it('says a resolution already runs and follows that one', async () => {
    jobsApi.get.mockResolvedValue({ data: succeeded(4, 9, 'j9') })
    svc.bulkResolveDns.mockRejectedValue(Object.assign(new Error('A reverse DNS resolution is already running'), {
      status: 409, data: { details: { job: running(2, 9, 'j9') } },
    }))
    renderAt()
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.dns.resolveAll' }))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('A reverse DNS resolution is already running'))
    expect(await screen.findByText('discovery.dns.progress:{"done":2,"total":9}')).toBeInTheDocument()
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('discovery.dns.done:{"updated":4,"total":9}'), { timeout: 4000 })
    expect(jobsApi.get).toHaveBeenCalledWith('j9')
  })

  it('names another job holding the slot and does not follow it as a resolution', async () => {
    svc.bulkResolveDns.mockRejectedValue(Object.assign(new Error('Another job is active (restore): try again once it ends'), {
      status: 409, data: { details: { job: { id: 'r1', kind: 'restore', state: 'running' } } },
    }))
    renderAt()
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.dns.resolveAll' }))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('Another job is active (restore): try again once it ends'))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(jobsApi.get).not.toHaveBeenCalled()
    expect(notify.showSuccess).not.toHaveBeenCalled()
    expect(screen.queryByText(/discovery.dns.progress/)).toBeNull()
    expect(document.querySelector('#found-dns')).not.toBeDisabled()
  })

  it('follows a resolution still running after a reload', async () => {
    jobsApi.list.mockResolvedValue({ data: [running(5, 8, 'j5')] })
    jobsApi.get.mockReturnValue(new Promise(() => {}))
    renderAt()
    expect(await screen.findByText('discovery.dns.progress:{"done":5,"total":8}')).toBeInTheDocument()
    expect(jobsApi.list).toHaveBeenCalledWith({ kind: 'discovery_dns', state: 'active', limit: 1 })
    expect(document.querySelector('#found-dns')).toBeDisabled()
  })
})

describe('the profile option', () => {
  it('says what it resolves, off by default', async () => {
    renderAt('/discovery')
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.scans.create' }))
    const box = await screen.findByRole('checkbox', { name: 'discovery.reverseDns' })
    expect(box).not.toBeChecked()
    expect(document.getElementById(box.getAttribute('aria-describedby'))).toHaveTextContent('discovery.form.reverseDnsHint')
  })
})

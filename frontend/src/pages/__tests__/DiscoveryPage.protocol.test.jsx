/**
 * The STARTTLS protocol of discovery (#496): chosen in the analysis and quick scan dialogs, shown in
 * the analysis and found certificate docks, kept by a retry, and the hint of a STARTTLS port probed
 * in direct TLS.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && opts.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
  useAuth: () => ({ user: { id: 1, username: 'probe' }, permissions: ['*'] }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['*'] }) }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
const ws = vi.hoisted(() => ({ handlers: {} }))
const emit = (type, data) => act(() => { (ws.handlers[type] || []).forEach((h) => h(data)) })
vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({
    subscribe: (type, h) => { (ws.handlers[type] ||= []).push(h); return () => { ws.handlers[type] = ws.handlers[type].filter((x) => x !== h) } },
    isConnected: true,
  }),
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

import DiscoveryPage from '../DiscoveryPage'
import { apiContract } from '../../test/apiContract.js'

const PROFILES = [
  { id: 1, name: 'Mail', targets: ['mx.example.com'], ports: [2525], protocol: 'smtp', schedule_enabled: false },
  { id: 2, name: 'Web', targets: ['www.example.com'], ports: [443], protocol: 'auto', schedule_enabled: false },
]
const RUNS = apiContract('discovery_runs')
const FOUND = [
  { id: 5, target: '192.0.2.25', port: 2525, protocol: 'smtp', status: 'error', scan_error: 'the server does not offer STARTTLS on SMTP' },
  { id: 6, target: '192.0.2.26', port: 587, protocol: 'tls', status: 'error', scan_error: '[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1010)' },
  { id: 7, target: '192.0.2.27', port: 143, protocol: 'imap', status: 'unmanaged', subject: 'CN=imap.example.com', not_after: '2027-01-01T00:00:00Z' },
]
const renderAt = (url = '/discovery') => render(<MemoryRouter initialEntries={[url]}><DiscoveryPage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  ws.handlers = {}
  svc.getProfiles.mockResolvedValue({ data: PROFILES })
  svc.getRuns.mockResolvedValue({ data: { ...RUNS, items: [], total: 0 } })
  svc.getAll.mockResolvedValue({ data: { items: FOUND, total: FOUND.length } })
  svc.getStats.mockResolvedValue({ data: { total: 3, managed: 0, unmanaged: 1, errors: 2 } })
  svc.getById.mockResolvedValue({ data: {} })
  for (const k of ['scan', 'scanProfile', 'delete', 'deleteAll', 'createProfile', 'updateProfile', 'deleteProfile']) svc[k].mockResolvedValue({ data: {} })
})

const options = (select) => [...select.querySelectorAll('option')].map((o) => [o.value, o.textContent])

describe('Discovery: the STARTTLS protocol', () => {
  it('creates an analysis in auto unless a protocol is chosen, from the full list', async () => {
    renderAt()
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.scans.create' }))
    const dialog = await screen.findByTestId('scan-profile-dialog')
    const select = within(dialog).getByLabelText('common.protocol')
    expect(select).toHaveValue('auto')
    expect(select).toHaveAccessibleDescription('discovery.protocolHint')
    expect(options(select)).toEqual([
      ['auto', 'common.protocolAuto'], ['tls', 'common.protocolTls'], ['smtp', 'SMTP (STARTTLS)'], ['imap', 'IMAP (STARTTLS)'],
      ['pop3', 'POP3 (STARTTLS)'], ['ldap', 'LDAP (STARTTLS)'], ['ftp', 'FTP (STARTTLS)'],
    ])
    fireEvent.change(within(dialog).getByLabelText('common.name'), { target: { value: 'MX' } })
    fireEvent.change(within(dialog).getByLabelText('discovery.form.range'), { target: { value: 'mx.example.com' } })
    fireEvent.change(within(dialog).getByLabelText('discovery.ports'), { target: { value: '2525' } })
    fireEvent.change(select, { target: { value: 'smtp' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.create' }))
    await waitFor(() => expect(svc.createProfile).toHaveBeenCalled())
    expect(svc.createProfile.mock.calls[0][0]).toMatchObject({ name: 'MX', ports: [2525], protocol: 'smtp' })
  })

  it('edits an analysis from its protocol and shows it in its dock', async () => {
    renderAt()
    fireEvent.click(await screen.findByRole('button', { name: 'Mail' }))
    const dock = screen.getByRole('complementary', { name: 'atelier.detailOf' })
    expect(within(dock).getByText('SMTP (STARTTLS)')).toBeInTheDocument()
    fireEvent.click(within(dock).getByRole('button', { name: 'common.edit…' }))
    const dialog = await screen.findByTestId('scan-profile-dialog')
    const select = within(dialog).getByLabelText('common.protocol')
    expect(select).toHaveValue('smtp')
    fireEvent.change(select, { target: { value: 'tls' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(svc.updateProfile).toHaveBeenCalled())
    expect(svc.updateProfile.mock.calls[0]).toEqual([1, expect.objectContaining({ protocol: 'tls' })])
  })

  it('sends the protocol of a quick scan', async () => {
    renderAt()
    fireEvent.click((await screen.findAllByRole('button', { name: 'discovery.quickScanAsk' }))[0])
    const dialog = await screen.findByTestId('quick-scan-dialog')
    fireEvent.change(within(dialog).getByLabelText('discovery.form.range'), { target: { value: '192.0.2.30' } })
    fireEvent.change(within(dialog).getByLabelText('common.protocol'), { target: { value: 'ldap' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'discovery.startScan' }))
    await waitFor(() => expect(svc.scan).toHaveBeenCalled())
    expect(svc.scan.mock.calls[0][0]).toMatchObject({ targets: ['192.0.2.30'], protocol: 'ldap' })
  })

  it('shows the protocol a certificate was read with', async () => {
    renderAt('/discovery?tab=discovered')
    fireEvent.click(await screen.findByRole('button', { name: 'imap.example.com' }))
    const dock = screen.getByRole('complementary', { name: 'atelier.detailOf' })
    expect(within(dock).getByText('common.protocol')).toBeInTheDocument()
    expect(within(dock).getByText('IMAP (STARTTLS)')).toBeInTheDocument()
  })

  it('retries a STARTTLS failure with its protocol', async () => {
    renderAt('/discovery?tab=discovered')
    fireEvent.click(await screen.findByRole('button', { name: '192.0.2.25:2525' }))
    const dock = screen.getByRole('complementary', { name: 'atelier.detailOf' })
    fireEvent.click(within(dock).getByRole('button', { name: 'discovery.retry' }))
    await waitFor(() => expect(svc.scan).toHaveBeenCalledWith({ targets: ['192.0.2.25:2525'], ports: [2525], timeout: 10, protocol: 'smtp' }))
  })

  it('points a STARTTLS port probed in direct TLS at its protocol, and retries it in direct TLS', async () => {
    renderAt('/discovery?tab=discovered')
    fireEvent.click(await screen.findByRole('button', { name: '192.0.2.26:587' }))
    const dock = screen.getByRole('complementary', { name: 'atelier.detailOf' })
    expect(within(dock).getByRole('note')).toHaveTextContent('discovery.errorHintStartTls')
    fireEvent.click(within(dock).getByRole('button', { name: 'discovery.retry' }))
    await waitFor(() => expect(svc.scan).toHaveBeenCalledWith({ targets: ['192.0.2.26:587'], ports: [587], timeout: 10, protocol: 'tls' }))
  })

  it('retries in one auto scan the errors auto read on their ports', async () => {
    const errors = [[25, 'smtp'], [110, 'pop3'], [143, 'imap'], [443, 'tls']].map(([port, protocol], i) => (
      { id: 20 + i, target: '192.0.2.40', port, protocol, status: 'error', scan_error: 'Connection refused' }))
    svc.getAll.mockResolvedValue({ data: { items: errors, total: errors.length } })
    renderAt('/discovery?tab=discovered')
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.retryAllErrors' }))
    await waitFor(() => expect(svc.scan).toHaveBeenCalled())
    expect(svc.scan.mock.calls).toEqual([[{
      targets: ['192.0.2.40:25', '192.0.2.40:110', '192.0.2.40:143', '192.0.2.40:443'], timeout: 10, protocol: 'auto' }]])
  })

  it('runs the groups of a retry one after the other, busy until the last ends', async () => {
    svc.scan.mockResolvedValueOnce({ data: { scan_run_id: 41 } }).mockResolvedValueOnce({ data: { scan_run_id: 42 } })
    renderAt('/discovery?tab=discovered')
    const button = await screen.findByRole('button', { name: 'discovery.retryAllErrors' })
    fireEvent.click(button)
    await waitFor(() => expect(svc.scan).toHaveBeenCalledTimes(1))
    expect(svc.scan.mock.calls[0][0]).toEqual({ targets: ['192.0.2.25:2525'], timeout: 10, protocol: 'smtp' })
    emit('discovery.scan_complete', { scan_run_id: 7 })
    await act(async () => {})
    expect(svc.scan).toHaveBeenCalledTimes(1)
    expect(button).toBeDisabled()
    emit('discovery.scan_complete', { scan_run_id: 41 })
    await waitFor(() => expect(svc.scan).toHaveBeenCalledTimes(2))
    expect(svc.scan.mock.calls[1][0]).toEqual({ targets: ['192.0.2.26:587'], timeout: 10, protocol: 'tls' })
    expect(button).toBeDisabled()
    emit('discovery.scan_complete', { scan_run_id: 42 })
    await waitFor(() => expect(button).not.toBeDisabled())
    expect(svc.scan).toHaveBeenCalledTimes(2)
  })

  it('goes on when a group ends before its start is answered', async () => {
    svc.scan.mockImplementationOnce(async () => {
      emit('discovery.scan_complete', { scan_run_id: 51 })
      return { data: { scan_run_id: 51 } }
    }).mockResolvedValueOnce({ data: { scan_run_id: 52 } })
    renderAt('/discovery?tab=discovered')
    fireEvent.click(await screen.findByRole('button', { name: 'discovery.retryAllErrors' }))
    await waitFor(() => expect(svc.scan).toHaveBeenCalledTimes(2))
  })
})

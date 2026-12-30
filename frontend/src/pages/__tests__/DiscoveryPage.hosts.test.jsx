/**
 * What a scan made of each host, and what is done with a certificate it found (#531): the run's dock
 * counts the outcomes and lists the hosts, while it runs too; a certificate found has its chain, its
 * PEM and its import, and those ticked are imported together through the SSL Checker's panel.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, fireEvent, waitFor, within, act } from '@testing-library/react'
import en from '../../i18n/locales/en.json'
import { apiContract } from '../../test/apiContract.js'
import { renderAtUrl } from '../../test/dockUrl'
import { pickAction } from '../../test/moreActions'

const i18n = vi.hoisted(() => ({ en: null }))
vi.mock('react-i18next', () => {
  const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), i18n.en)
  const t = (key, opts) => {
    const vars = typeof opts === 'object' && opts ? opts : {}
    const template = lookup(key) ?? lookup(`${key}_${vars.count === 1 ? 'one' : 'other'}`)
    return typeof template === 'string' ? template.replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`)) : vars.defaultValue ?? key
  }
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
i18n.en = en

const state = vi.hoisted(() => ({ permissions: ['*'] }))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
const openEntity = vi.hoisted(() => vi.fn())
const svc = vi.hoisted(() => Object.fromEntries(['getStats', 'getProfiles', 'getAll', 'getRuns', 'getRun', 'getRunHosts', 'exportRunHosts', 'getById', 'scan', 'dnsResolution'].map((k) => [k, vi.fn()])))
const importCert = vi.hoisted(() => vi.fn())
const saved = vi.hoisted(() => vi.fn())
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useAuth: () => ({ user: { id: 1, username: 'probe' }, permissions: state.permissions }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: state.permissions }) }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => openEntity }))
vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ subscribe: vi.fn(() => vi.fn()), isConnected: false }), WebSocketProvider: ({ children }) => children, EventType: {}, ConnectionState: {},
}))
vi.mock('../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => saved(...args) }))
vi.mock('../../services', () => ({ discoveryService: svc, certificatesService: { import: importCert }, truststoreService: { add: vi.fn() } }))

import DiscoveryPage from '../DiscoveryPage'

const h = en.discovery.hosts
const RUN = apiContract('discovery_run')
const HOSTS = apiContract('discovery_run_hosts')
const FOUND = apiContract('discovery_found')
const { inspection: _unlisted, ...LISTED } = FOUND
const FAILED = { ...LISTED, id: 900, target: '192.0.2.99', port: 443, status: 'error', subject: null, scan_error: 'WRONG_VERSION_NUMBER' }
const dock = async () => waitFor(() => { const d = document.querySelector('#inspector'); expect(d).toBeTruthy(); return d })
const given = (run) => { svc.getRuns.mockResolvedValue({ data: { items: [run], total: 1 } }); svc.getRun.mockResolvedValue({ data: run }) }

beforeEach(() => {
  vi.clearAllMocks()
  state.permissions = ['*']
  svc.getProfiles.mockResolvedValue({ data: [] })
  svc.getStats.mockResolvedValue({ data: { total: 1, managed: 0, unmanaged: 1, errors: 1 } })
  svc.getAll.mockResolvedValue({ data: { items: [LISTED, FAILED], total: 2 } })
  svc.getById.mockResolvedValue({ data: FOUND })
  svc.getRunHosts.mockResolvedValue({ data: HOSTS })
  svc.dnsResolution.mockResolvedValue({ data: { job: null } })
  importCert.mockResolvedValue({ data: {} })
  given(RUN)
})
afterEach(() => { vi.useRealTimers() })

describe('the hosts of a scan', () => {
  it('counts the outcomes, says each failure in words and narrows the list by one of them', async () => {
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=history&item=${RUN.id}`)
    const d = await dock()
    const chips = await within(d).findByRole('group', { name: h.filter })
    expect(within(chips).getAllByRole('button').map((b) => b.textContent)).toEqual(
      ['All8', `${h.outcome.found}3`, `${h.outcome.tls}1`, `${h.outcome.timeout}4`])
    const silent = d.querySelector('li[data-outcome="timeout"]')
    expect(silent).toHaveTextContent('web-t0:443')
    expect(silent, 'the outcome says it all').not.toHaveTextContent('Connection timed out')
    // A plaintext answer names the likely cause, the message received under it
    expect(d.querySelector('li[data-outcome="tls"]')).toHaveTextContent(en.discovery.errorHintStartTls)
    expect(d.querySelector('li[data-outcome="tls"]')).toHaveTextContent('WRONG_VERSION_NUMBER')
    fireEvent.click(within(chips).getByRole('button', { name: /TLS failure/ }))
    await waitFor(() => expect(svc.getRunHosts).toHaveBeenLastCalledWith(RUN.id, expect.objectContaining({ outcome: 'tls', page: 1 })))
    expect(within(d).queryByText(h.why.timeout)).toBeNull()
    fireEvent.click(within(chips).getByRole('button', { name: /No answer/ }))
    expect(within(d).getByText(h.why.timeout), 'explained once').toBeInTheDocument()
  })

  it('opens the certificate of a host, though the list of certificates does not hold it', async () => {
    const r = renderAtUrl(<DiscoveryPage />, `/discovery?tab=history&item=${RUN.id}`)
    const d = await dock()
    const row = await waitFor(() => { const li = d.querySelector('li[data-outcome="found"]'); expect(li).toBeTruthy(); return li })
    const { id } = HOSTS.items[0].certificate
    svc.getAll.mockResolvedValue({ data: { items: [], total: 0 } })
    svc.getById.mockResolvedValue({ data: { ...FOUND, id } })
    fireEvent.click(within(row).getByRole('button', { name: 'web-c0:443' }))
    await waitFor(() => expect(r.where()).toBe(`/discovery?tab=discovered&item=${id}`))
    await waitFor(() => expect(document.querySelector('#inspector')).toHaveTextContent('tls.test'))
  })

  it('exports what the list shows', async () => {
    svc.exportRunHosts.mockResolvedValue(new Blob(['x']))
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=history&item=${RUN.id}`)
    const d = await dock()
    fireEvent.click(await within(d).findByRole('button', { name: /No answer/ }))
    pickAction(await within(d).findByRole('button', { name: h.export }), 'Export as CSV')
    await waitFor(() => expect(svc.exportRunHosts).toHaveBeenCalledWith(RUN.id, 'csv', { outcome: 'timeout', search: undefined }))
    await waitFor(() => expect(saved).toHaveBeenCalledWith(expect.any(Blob), `discovery_scan_${RUN.id}_hosts.csv`))
  })

  it.each([[RUN.outcomes, h.notKept], [null, h.notRecorded], [{}, h.noneRecorded]])('says when the hosts are not there (%o)', async (outcomes, words) => {
    given({ ...RUN, outcomes, hosts_kept: false })
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=history&item=${RUN.id}`)
    const d = await dock()
    expect(await within(d).findByText(words)).toBeInTheDocument()
    expect(within(d).queryByText(h.outcome.timeout) !== null).toBe(Boolean(outcomes?.timeout))
  })

  it('follows a running scan found on opening the page, from its notice to its last host', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const running = { ...RUN, status: 'running', targets_scanned: 5, outcomes: { found: 3, timeout: 2 }, completed_at: null }
    given(running)
    svc.getRunHosts.mockResolvedValue({ data: { items: HOSTS.items.slice(0, 5), total: 5 } })
    const r = renderAtUrl(<DiscoveryPage />, '/discovery')
    const note = await screen.findByText(/5 of 8 targets/)
    fireEvent.click(within(note.closest('[role=status]')).getByRole('button', { name: h.see }))
    await waitFor(() => expect(r.where()).toBe(`/discovery?tab=history&item=${RUN.id}`))
    const d = await dock()
    await waitFor(() => expect(d.querySelectorAll('li[data-outcome]')).toHaveLength(5))
    // The open run is read again while it goes on
    svc.getRunHosts.mockResolvedValue({ data: { items: HOSTS.items.slice(0, 6), total: 6 } })
    await act(async () => { await vi.advanceTimersByTimeAsync(3500) })
    await waitFor(() => expect(d.querySelectorAll('li[data-outcome]')).toHaveLength(6))
    // One failed read does not end the following
    svc.getRunHosts.mockRejectedValueOnce(new Error('down')).mockResolvedValue({ data: { items: HOSTS.items.slice(0, 7), total: 7 } })
    for (let i = 0; i < 2; i++) await act(async () => { await vi.advanceTimersByTimeAsync(3500) })
    await waitFor(() => expect(d.querySelectorAll('li[data-outcome]')).toHaveLength(7))
    given(RUN)
    svc.getAll.mockClear()
    svc.getRunHosts.mockResolvedValue({ data: HOSTS })
    await act(async () => { await vi.advanceTimersByTimeAsync(5500) })
    await waitFor(() => expect(d.querySelectorAll('li[data-outcome]')).toHaveLength(8))
    await waitFor(() => expect(screen.queryByText(/of 8 targets/)).toBeNull())
    // Its certificates enter the list without a reload of the page
    expect(svc.getAll).toHaveBeenCalled()
    // Ended: nothing is read any more
    svc.getRun.mockClear()
    await act(async () => { await vi.advanceTimersByTimeAsync(11000) })
    expect(svc.getRun).not.toHaveBeenCalled()
  })
})

describe('a certificate found', () => {
  it('shows its TLS version, its chain as sent and its PEM', async () => {
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=discovered&item=${FOUND.id}`)
    const d = await dock()
    expect(await within(d).findByText('TLSv1.3')).toBeInTheDocument()
    fireEvent.click(within(d).getByRole('tab', { name: 'Chain' }))
    expect(within(d).getAllByRole('listitem').map((li) => li.querySelector('strong').textContent)).toEqual(
      FOUND.inspection.chain.map((c) => c.subject.commonName))
    fireEvent.click(within(d).getByRole('tab', { name: 'PEM' }))
    expect(within(d).getByTestId('certificate-pem')).toHaveTextContent('BEGIN CERTIFICATE')
  })

  it('says a certificate read before knows its chain at the next scan', async () => {
    const chain = FOUND.inspection.chain.slice(0, 1)
    svc.getById.mockResolvedValue({ data: { ...FOUND, inspection: { ...FOUND.inspection, handshake_kept: false, tls_version: null, cipher: null, chain } } })
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=discovered&item=${FOUND.id}&section=chain`)
    expect(await screen.findByText(en.discovery.found.handshakeNotKept)).toBeInTheDocument()
  })

  it('imports it, then reads the list again', async () => {
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=discovered&item=${FOUND.id}&section=save`)
    fireEvent.click(await screen.findByRole('button', { name: en.tools.importIntoUcm }))
    await waitFor(() => expect(importCert).toHaveBeenCalledTimes(1))
    expect(importCert.mock.calls[0][0].get('pem_content')).toBe(FOUND.inspection.pem)
    await waitFor(() => expect(svc.getAll).toHaveBeenCalledTimes(2))
  })

  it('opens the CA that holds it', async () => {
    svc.getAll.mockResolvedValue({ data: { items: [{ ...LISTED, status: 'managed' }], total: 1 } })
    svc.getById.mockResolvedValue({ data: { ...FOUND, status: 'managed', ucm_ca_id: 41 } })
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=discovered&item=${FOUND.id}`)
    fireEvent.click(await screen.findByRole('button', { name: en.discovery.found.heldAsCa }))
    expect(openEntity).toHaveBeenCalledWith('ca', 41)
  })

  it('has one tab when it holds no certificate that can be read', async () => {
    svc.getById.mockResolvedValue({ data: { ...FOUND, inspection: null } })
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=discovered&item=${FOUND.id}&section=chain`)
    const d = await dock()
    await waitFor(() => expect(svc.getById).toHaveBeenCalled())
    expect(within(d).getAllByRole('tab').map((x) => x.textContent)).toEqual([en.atelier.overview])
    expect(within(d).getByText(en.discovery.found.inventory, { selector: 'dt' })).toBeInTheDocument()
  })
})

describe('the certificates ticked', () => {
  const tickAll = async () => {
    await screen.findByRole('button', { name: '192.0.2.99:443' })
    fireEvent.click(document.querySelector('thead input[type=checkbox]'))
  }

  it('are imported together, a host without a certificate left out and said', async () => {
    renderAtUrl(<DiscoveryPage />, '/discovery?tab=discovered')
    await tickAll()
    expect(screen.getByText('2 certificates selected')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: en.discovery.found.importSelected }))
    const panel = await screen.findByTestId('found-import')
    expect(await within(panel).findByText('1 selected host has no certificate that can be read: it is left out.')).toBeInTheDocument()
    expect(svc.getById).toHaveBeenCalledTimes(1)
    fireEvent.click(within(panel).getByRole('button', { name: en.tools.importIntoUcm }))
    fireEvent.click(within(await screen.findByTestId('ssl-batch-import-confirm')).getByRole('button', { name: 'Import 1 certificate' }))
    await waitFor(() => expect(importCert).toHaveBeenCalledTimes(1))
    expect(await within(panel).findByText(/1 imported/)).toBeInTheDocument()
    await waitFor(() => expect(svc.getAll).toHaveBeenCalledTimes(2))
  })

  it('have no box beside an open panel while none is ticked', async () => {
    renderAtUrl(<DiscoveryPage />, `/discovery?tab=discovered&item=${FOUND.id}`)
    await dock()
    expect(document.querySelector('thead input[type=checkbox]')).toBeNull()
  })

  it('cannot be ticked without the permission to import', async () => {
    state.permissions = ['read:certificates', 'admin:system']
    renderAtUrl(<DiscoveryPage />, '/discovery?tab=discovered')
    await screen.findByRole('button', { name: 'tls.test' })
    expect(document.querySelector('thead input[type=checkbox]')).toBeNull()
  })
})

describe('the state chips of the found certificates', () => {
  const all = () => within(screen.getByRole('group', { name: en.discovery.filterByState })).getAllByRole('button')[0].textContent
  it('count under All every row of the list, those in error too, whichever analysis is chosen', async () => {
    svc.getProfiles.mockResolvedValue({ data: [{ id: 7, name: 'Paris', targets: ['192.0.2.0/24'], ports: [443] }] })
    svc.getStats.mockImplementation(async (profile) => ({ data: profile
      ? { total: 5, managed: 2, unmanaged: 3, errors: 4 } : { total: 14, managed: 0, unmanaged: 14, errors: 3 } }))
    renderAtUrl(<DiscoveryPage />, '/discovery?tab=discovered')
    await waitFor(() => expect(all()).toBe('All17'))
    fireEvent.change(screen.getByDisplayValue(en.discovery.allProfiles), { target: { value: '7' } })
    await waitFor(() => expect(all()).toBe('All9'))
    expect(svc.getStats).toHaveBeenLastCalledWith('7')
  })
})

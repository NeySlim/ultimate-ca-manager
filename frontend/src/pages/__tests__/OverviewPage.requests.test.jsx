/**
 * The real cards under the real figures strip: a route two of them read is requested once,
 * at load and at each reload, whether or not its card is shown.
 */
// The setup assistant reads the shared counters; an instance with certificates asks nothing more
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, act, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({ Trans: ({ i18nKey }) => i18nKey, useTranslation: () => ({ t: (k, o) => (o?.defaultValue ?? k) }) }))
const api = vi.hoisted(() => ({
  getQueue: vi.fn(), getHealth: vi.fn(), getCompliance: vi.fn(), getIssuance: vi.fn(), getCertStats: vi.fn(),
  getCas: vi.fn(), getActivity: vi.fn(), getStats: vi.fn(), getStatus: vi.fn(),
  getExpirations: vi.fn(), getRevocation: vi.fn(), getCrls: vi.fn(), getProviders: vi.fn(),
}))
vi.mock('../../services', () => ({
  overviewService: { getQueue: api.getQueue, getHealth: api.getHealth, getCompliance: api.getCompliance, getIssuance: api.getIssuance,
    getExpirations: api.getExpirations, getRevocation: api.getRevocation, expirationQuery: () => ({}) },
  certificatesService: { getStats: api.getCertStats, getAll: vi.fn(() => Promise.resolve({ data: [] })) },
  casService: { getAll: api.getCas },
  crlService: { getAll: api.getCrls },
  hsmService: { getProviders: api.getProviders },
  dashboardService: { getActivityLog: api.getActivity, getStats: api.getStats, getSystemStatus: api.getStatus },
}))
vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ isAdmin: () => true, hasPermission: () => true, canWrite: () => true }),
}))
vi.mock('../../components/KofiSupportCard', () => ({ KofiSupportCard: () => null }))
vi.mock('../../contexts/NotificationContext', () => ({ useNotification: () => ({ showInfo: vi.fn() }) }))
const store = vi.hoisted(() => ({ prefs: {} }))
vi.mock('../../stores/userPreferencesStore', () => ({
  getPreferences: () => store.prefs, persistPreference: vi.fn(), subscribePreferences: () => () => {},
}))

import OverviewPage from '../OverviewPage'

const calls = () => Object.fromEntries(Object.entries(api).map(([name, fn]) => [name, fn.mock.calls.length]))
// No card reads the certificates' own counters any more; the strip's 30 days of expiries and the horizon's weeks are two windows
const ONCE = { ...Object.fromEntries(Object.keys(api).map((name) => [name, 1])), getCertStats: 0, getExpirations: 2 }
const metric = (id) => document.querySelector(`[data-metric="${id}"]`)
const value = (id) => metric(id).querySelector('.value').textContent

beforeEach(() => {
  vi.clearAllMocks()
  store.prefs = {}
  api.getQueue.mockResolvedValue({ data: { items: [{ kind: 'manual_renewal_due', tier: 'warning', id: 1, label: 'cert-one', href_hint: '/certificates/1' }], counts: { manual_renewal_due: 1 }, total: 1 } })
  api.getHealth.mockResolvedValue({ data: { days: 7, protocols: { acme: { periods: [{ date: 'd', ok: 1, failed: 2 }], last_status: 'ok' } } } })
  api.getCompliance.mockResolvedValue({ data: { total: 1, counters: {}, by_key_algorithm: [] } })
  api.getIssuance.mockResolvedValue({ data: { by_ca: [] } })
  api.getCertStats.mockResolvedValue({ data: { total: 4, expiring: 1, expired: 1 } })
  api.getCas.mockResolvedValue({ data: [{ id: 1, refid: 'r', descr: 'Root' }], meta: { total: 1 } })
  api.getActivity.mockResolvedValue({ data: { activity: [{ action: 'create', message: 'made', user: 'u', timestamp: null }] } })
  api.getStats.mockResolvedValue({ data: { total_certificates: 4, total_cas: 1, valid: 2, expiring_soon: 1, expired: 1, revoked: 0 } })
  api.getExpirations.mockResolvedValue({ data: { from: '2026-11-22', total: 0, periods: [{ date: '2026-11-22', total: 0 }] } })
  api.getRevocation.mockResolvedValue({ data: { total: 1, current: 1, items: [] } })
  api.getCrls.mockResolvedValue({ data: [] })
  api.getProviders.mockResolvedValue({ data: [] })
  api.getStatus.mockResolvedValue({ data: {} })
})

const loaded = async () => {
  await waitFor(() => expect(value('failures')).toBe('2'))
  await waitFor(() => expect(document.querySelectorAll('.sk-card')).toHaveLength(0))
}

describe('requests of the overview', () => {
  it('asks each route once when the page opens, the strip and its cards sharing theirs', async () => {
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    expect(calls()).toEqual(ONCE)
    // Both readers got the answer
    expect(value('queue')).toBe('1')
    expect(screen.getByText('cert-one')).toBeTruthy()
    expect(value('certificates')).toBe('4')
    expect(document.getElementById('card-horizon')).not.toBeNull()
    // The strip, the hierarchy, the flow and the tiles read one issuance window, the strip and the health card one health window
    expect(api.getIssuance).toHaveBeenCalledWith(30)
    expect(api.getHealth).toHaveBeenCalledWith(30)
  })

  it('the refresh button asks each card route once more, not twice', async () => {
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'overview.refresh' })) })
    await waitFor(() => expect(api.getActivity).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(api.getQueue).toHaveBeenCalledTimes(2))
    expect(calls()).toEqual({ ...Object.fromEntries(Object.keys(api).map((name) => [name, 2])), getStatus: 1, getCertStats: 0, getExpirations: 4 })
  })

  it('with the queue and health cards hidden, the strip still gets its figures, once', async () => {
    store.prefs = { dashboard: { hidden: ['queue', 'health'] } }
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    expect(document.getElementById('card-queue')).toBeNull()
    expect(calls()).toEqual(ONCE)
    // Each figure brings its card back: the queue the queue, the failures the health card
    expect(metric('failures').getAttribute('href')).toBe('#card-health')
    fireEvent.click(metric('queue'))
    await waitFor(() => expect(document.getElementById('card-queue')).not.toBeNull())
    fireEvent.click(metric('failures'))
    await waitFor(() => expect(document.getElementById('card-health')).not.toBeNull())
  })

  it('a figure of the strip leads to its card when the card is shown', async () => {
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    fireEvent.click(metric('queue'))
    await waitFor(() => expect(document.activeElement).toBe(document.getElementById('card-queue-title')))
  })

  it('the failures figure shows the Automation health card again and focuses it, the queue left as it was', async () => {
    store.prefs = { dashboard: { hidden: ['health'] } }
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    expect(document.getElementById('card-health')).toBeNull()
    fireEvent.click(metric('failures'))
    await waitFor(() => expect(document.activeElement).toBe(document.getElementById('card-health-title')))
    expect(document.getElementById('queue-chip-acme')).toBeNull()
    expect(screen.getByText('cert-one')).toBeTruthy()
  })

  it('the failures figure focuses the health card on screen', async () => {
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    fireEvent.click(metric('failures'))
    await waitFor(() => expect(document.activeElement).toBe(document.getElementById('card-health-title')))
  })

  // The card asked for may still be loading (shown again, or slower than the strip): the request waits for it
  const QUEUE = { data: {
    items: [
      { kind: 'manual_renewal_due', tier: 'warning', id: 1, label: 'cert-one', href_hint: '/certificates/1' },
      { kind: 'acme_order_failed', tier: 'critical', id: 7, label: 'order-seven', href_hint: '/acme?order=7' },
    ],
    counts: { manual_renewal_due: 1, acme_order_failed: 1 }, total: 2 } }
  /** The next queue request answers only on release(). */
  const heldQueue = () => {
    let done
    api.getQueue.mockImplementationOnce(() => new Promise((resolve) => { done = resolve }))
    return () => act(async () => { done(QUEUE) })
  }
  const frames = (n) => act(async () => { for (let i = 0; i < n; i += 1) await new Promise((r) => requestAnimationFrame(r)) })
  const focusedOnAcme = async () => {
    await waitFor(() => expect(document.getElementById('queue-chip-acme')?.getAttribute('aria-pressed')).toBe('true'))
    expect(screen.queryByText('cert-one')).toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(document.getElementById('card-queue-title')))
  }

  const acmeFailures = () => document.querySelector('#card-health [data-protocol="acme"] button.fail-link')

  it('a hidden queue shown by the health card\'s ACME failures is filtered and focused once it has loaded', async () => {
    api.getQueue.mockResolvedValueOnce(QUEUE)
    const release = heldQueue()
    store.prefs = { dashboard: { hidden: ['queue'] } }
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await loaded()
    fireEvent.click(acmeFailures())
    expect(document.querySelector('#card-queue.sk-card')).not.toBeNull()
    await frames(3)
    await release()
    await focusedOnAcme()
  })

  it('the ACME failures clicked while the queue is still loading filter and focus it once loaded', async () => {
    const release = heldQueue()
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await waitFor(() => expect(acmeFailures()).not.toBeNull())
    expect(document.querySelector('#card-queue.sk-card')).not.toBeNull()
    fireEvent.click(acmeFailures())
    await frames(3)
    await release()
    await focusedOnAcme()
  })

  it('a failure shared by two readers reaches both', async () => {
    api.getQueue.mockRejectedValue(Object.assign(new Error('down'), { status: 500 }))
    render(<MemoryRouter><OverviewPage /></MemoryRouter>)
    await waitFor(() => expect(document.getElementById('card-queue').textContent).toContain('overview.state.errorTitle'))
    expect(value('queue')).toBe('–')
    expect(api.getQueue).toHaveBeenCalledTimes(1)
  })
})

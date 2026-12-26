/** One certificate near its end, read in the four places of the overview at once: figure, columns, horizon, queue. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ i18nKey }) => i18nKey }
})
const api = vi.hoisted(() => ({ queue: vi.fn(), expirations: vi.fn(), list: vi.fn() }))
vi.mock('../../../services', async () => {
  const { overviewService } = await vi.importActual('../../../services/overview.service')
  const none = () => Promise.resolve({ data: null })
  return {
    overviewService: { expirationQuery: overviewService.expirationQuery, getQueue: api.queue, getExpirations: api.expirations, getHealth: none, getIssuance: none },
    // The list's own « expiring » leaves out a short-lived certificate early in its life
    dashboardService: { getStats: () => Promise.resolve({ data: { total_certificates: 27, valid: 27, expiring_soon: 0, expired: 0 } }) },
    certificatesService: { getAll: api.list }, acmeService: {}, crlService: {},
  }
})
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: () => true, canWrite: () => true }) }))
vi.mock('../../../contexts/NotificationContext', () => ({ useNotification: () => ({}) }))

import { HorizonCard, MetricStrip, QueueCard } from '..'

const FROM = '2026-12-26'
const answer = (due) => (days) => Promise.resolve({ data: {
  from: FROM, to: '2027-01-25', total: 1, to_renew: due, manual: 1, automatic: 0, automatic_sources: ['acme'],
  filter_hint: { status: ['valid', 'expiring'], expires_to: '2027-01-26' },
  periods: Array.from({ length: days }, (_, i) => ({ date: new Date(Date.parse(`${FROM}T00:00:00Z`) + i * 864e5).toISOString().slice(0, 10),
    total: i === 5 ? 1 : 0, manual: i === 5 ? 1 : 0, automatic: 0, to_renew: i === 5 ? due : 0, cas: 0, signers: 0 })),
} })
const show = async (due) => {
  api.expirations.mockImplementation(answer(due))
  const items = due ? [{ kind: 'manual_renewal_due', tier: 'critical', id: 4, label: 'legacy.example.com', due_at: null, href_hint: '/certificates/4' }] : []
  api.queue.mockResolvedValue({ data: { items, counts: { manual_renewal_due: due }, total: due } })
  api.list.mockResolvedValue({ data: [{ id: 4, common_name: 'legacy.example.com', source: 'manual', status: due ? 'expiring' : 'valid', issuer: 'CN=Example Root CA' }] })
  render(<MemoryRouter><QueueCard /><MetricStrip queueShown /><HorizonCard /></MemoryRouter>)
  await waitFor(() => expect(document.querySelector('.side-list li')).not.toBeNull())
  await waitFor(() => expect(figure().querySelector('.mini-bars')).not.toBeNull())
}
const figure = () => document.querySelector('[data-metric="expiring"]')
const horizon = () => screen.getByTestId('horizon-side')

beforeEach(() => vi.clearAllMocks())

describe('a certificate near its end, in the four places', () => {
  it('early in a short life: it ends within 30 days everywhere, and nothing says « to renew »', async () => {
    await show(0)
    expect(figure().querySelector('.value').textContent).toBe('1')
    expect(figure().querySelector('small').textContent).toBe('0 already expired')
    expect(horizon().querySelector('.fig').textContent).toBe('1')
    expect(horizon().querySelector('.side-chips').textContent).toBe('1 manual')
    expect(document.querySelectorAll('.hz-side .chip.warn')).toHaveLength(0)
    expect(document.getElementById('card-queue').textContent).toContain('Nothing waits for an action.')
  })

  it('in its window: the figure, the horizon and the queue all say it is to renew', async () => {
    await show(1)
    expect(figure().querySelector('.value').textContent).toBe('1')
    expect(figure().querySelector('small').textContent).toBe('1 to renew by hand\u00a0· 0 already expired')
    expect(horizon().querySelector('.side-chips .chip.warn').textContent).toBe('1 to renew by hand')
    expect(horizon().querySelector('.side-list .chip').className).toBe('chip warn')
    expect(document.getElementById('card-queue').textContent).toContain('legacy.example.com')
  })

  it('the figure opens the list its number counts', async () => {
    await show(0)
    expect(figure().getAttribute('href')).toBe('/certificates?status=valid&status=expiring&expires_to=2027-01-26')
  })
})

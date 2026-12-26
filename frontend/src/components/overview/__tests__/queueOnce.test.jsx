/** The shell and the Overview cards read the queue once when the page opens. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, renderHook, screen, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({ Trans: ({ i18nKey }) => i18nKey, useTranslation: () => ({ t: (k) => k }) }))
const get = vi.hoisted(() => vi.fn())
vi.mock('../../../services/apiClient', async (importOriginal) => ({
  ...(await importOriginal()),
  apiClient: { get },
  buildQueryString: (q) => `?limit=${q.limit}`,
}))
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected', lastEvent: null }),
  ConnectionState: { CONNECTED: 'connected' },
}))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: () => true }) }))

import { QueueCard, MetricStrip } from '..'
import { overviewService } from '../../../services/overview.service'
import { useWorkLeft } from '../../shell/useWorkLeft'
import { useNotifications } from '../../shell/notifications'
import { dropSharedRequests, resetReads, setLiveEvents } from '../../../lib/sharedRequest'

const queue = { data: { items: [], total: 0, counts: {}, filter_hints: {} } }

beforeEach(() => {
  dropSharedRequests()
  get.mockReset()
  get.mockResolvedValue(queue)
})

describe('queue reads on opening', () => {
  it('serves the cards from the shell read that just ended', async () => {
    await overviewService.getQueue()
    render(<MemoryRouter><QueueCard /><MetricStrip showCard /></MemoryRouter>)
    await screen.findByText('overview.cards.queue')
    await new Promise((r) => setTimeout(r, 50))
    const queueReads = get.mock.calls.filter(([url]) => url.startsWith('/dashboard/queue'))
    expect(queueReads).toHaveLength(1)
  })

  it('is one request for the side menu, the bell and the cards, the socket connecting between them', async () => {
    resetReads()
    const can = { hasPermission: (p) => ['read:dashboard', 'write:certificates'].includes(p) }
    renderHook(() => { useWorkLeft(can); return useNotifications(can) })
    await act(async () => { await new Promise((r) => setTimeout(r, 5)) })
    setLiveEvents(true)
    render(<MemoryRouter><QueueCard /><MetricStrip showCard /></MemoryRouter>)
    await screen.findByText('overview.cards.queue')
    await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
    expect(get.mock.calls.filter(([url]) => url.startsWith('/dashboard/queue'))).toHaveLength(1)
  })

  it('asks again once the socket comes back: what changed meanwhile was not heard', async () => {
    resetReads()
    setLiveEvents(true)
    await overviewService.getQueue()
    setLiveEvents(false)
    setLiveEvents(true)
    await overviewService.getQueue(100, { reuse: true })
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('asks again for a reload after the opening', async () => {
    await overviewService.getQueue()
    await overviewService.getQueue()
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('the shell opening while the cards read joins their read', async () => {
    let release
    get.mockImplementation(() => new Promise((r) => { release = () => r(queue) }))
    const cards = overviewService.getQueue(100, { reuse: true })
    const can = { hasPermission: (p) => ['read:dashboard', 'write:certificates'].includes(p) }
    renderHook(() => useWorkLeft(can))
    const queueReads = () => get.mock.calls.filter(([url]) => url.startsWith('/dashboard/queue')).length
    await act(async () => { await new Promise((r) => setTimeout(r, 10)) })
    expect(queueReads()).toBe(1)
    await act(async () => { release(); await cards })
  })
})

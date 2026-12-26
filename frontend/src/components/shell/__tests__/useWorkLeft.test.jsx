/** What the side menu counts: only for who may act on it, read again as the data changes, silent on a failure. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { canFor } from './shellTestUtils'

const api = vi.hoisted(() => ({ stats: vi.fn(), queue: vi.fn(), jobs: vi.fn() }))
vi.mock('../../../services/approvals.service', () => ({ approvalsService: { getStats: api.stats } }))
vi.mock('../../../services/overview.service', () => ({ overviewService: { getQueue: api.queue } }))
vi.mock('../../../services/jobs.service', () => ({ default: { list: api.jobs } }))
import { useWorkLeft, WORK_POLL_MS } from '../useWorkLeft'

beforeEach(() => {
  api.stats.mockReset().mockResolvedValue({ data: { pending: 9, decidable: 2 } })
  api.queue.mockReset().mockResolvedValue({ data: { items: [], counts: { manual_renewal_due: 3 } } })
  api.jobs.mockReset().mockResolvedValue({ data: [{ id: 1, kind: 'backup' }] })
})
afterEach(() => vi.useRealTimers())
const work = (permissions) => renderHook(() => useWorkLeft(canFor(permissions)))

describe('useWorkLeft', () => {
  it('counts the approvals the account may decide, not those it sees, and the renewals left to do by hand', async () => {
    const { result } = work(['*'])
    await waitFor(() => expect(result.current).toEqual({ counts: { approvals: 2, certificates: 3 }, jobs: [{ id: 1, kind: 'backup' }] }))
  })
  it('asks nothing for an account that can only read', () => {
    const { result } = work(['read:approvals', 'read:dashboard', 'read:certificates'])
    expect(api.stats).not.toHaveBeenCalled()
    expect(api.queue).not.toHaveBeenCalled()
    expect(api.jobs).not.toHaveBeenCalled()
    expect(result.current).toEqual({ counts: { approvals: null, certificates: null }, jobs: [] })
  })
  it('follows the work done: a change of the data and the minute read it again, and nothing else clears it', async () => {
    vi.useFakeTimers()
    const { result, unmount } = work(['*'])
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    api.stats.mockResolvedValue({ data: { decidable: 1 } })
    await act(async () => { window.dispatchEvent(new Event('ucm:data-changed')); await vi.advanceTimersByTimeAsync(1000) })
    expect(result.current.counts.approvals).toBe(1)
    api.queue.mockResolvedValue({ data: { counts: { manual_renewal_due: 0 } } })
    await act(async () => { await vi.advanceTimersByTimeAsync(WORK_POLL_MS) })
    expect(result.current.counts).toEqual({ approvals: 1, certificates: 0 })
    unmount()
    api.stats.mockClear()
    await vi.advanceTimersByTimeAsync(WORK_POLL_MS)
    expect(api.stats).not.toHaveBeenCalled()
  })
  it('reads once for the changes that come together, as after a connection found again', async () => {
    vi.useFakeTimers()
    const { unmount } = work(['*'])
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    for (const call of Object.values(api)) call.mockClear()
    await act(async () => {
      for (const type of ['certificate', 'ca', 'user', 'group']) window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type } }))
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(Object.values(api).map((call) => call.mock.calls.length)).toEqual([1, 1, 1])
    window.dispatchEvent(new Event('ucm:data-changed'))
    unmount()
    await vi.advanceTimersByTimeAsync(1000)
    expect(api.stats).toHaveBeenCalledTimes(1)
  })
  it('keeps the last count known when a read fails', async () => {
    const { result } = work(['*'])
    await waitFor(() => expect(result.current.counts.approvals).toBe(2))
    api.stats.mockRejectedValue(new Error('down'))
    api.stats.mockClear()
    await act(async () => { window.dispatchEvent(new Event('ucm:data-changed')) })
    await waitFor(() => expect(api.stats).toHaveBeenCalled())
    expect(result.current.counts.approvals).toBe(2)
  })
})

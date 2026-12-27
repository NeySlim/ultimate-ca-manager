/**
 * A list read again on the changes made elsewhere: one that arrives during a read waits for its answer, so that a
 * steady flow of changes never keeps a list from showing.
 */
import { describe, it, expect, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { useChangeReload } from '../useChangeReload'

const changed = (type = 'certificate') => act(async () => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type } })) })
const slow = () => {
  const ends = []
  const load = vi.fn(() => new Promise((resolve, reject) => { ends.push({ resolve, reject }) }))
  return { load, end: (how = 'resolve') => act(async () => { ends.shift()[how](how === 'reject' ? new Error('down') : 'rows') }) }
}

describe('useChangeReload', () => {
  it('a change at rest reads at once, another resource does not', async () => {
    const { load, end } = slow()
    renderHook(() => useChangeReload(load, 'certificate'))
    await changed('ca')
    expect(load).not.toHaveBeenCalled()
    await changed()
    expect(load).toHaveBeenCalledTimes(1)
    await end()
    expect(load).toHaveBeenCalledTimes(1)
  })

  it('the changes heard during a read wait for its answer and cost one read', async () => {
    const { load, end } = slow()
    renderHook(() => useChangeReload(load, 'certificate'))
    for (let i = 0; i < 4; i += 1) await changed()
    expect(load).toHaveBeenCalledTimes(1)
    await end()
    expect(load).toHaveBeenCalledTimes(2)
    await end()
    expect(load).toHaveBeenCalledTimes(2)
  })

  it('a read that fails does not lose the change heard meanwhile, and its caller learns the failure', async () => {
    const { load, end } = slow()
    const { result } = renderHook(() => useChangeReload(load, 'certificate'))
    let told
    await act(async () => { result.current().catch((e) => { told = e.message }) })
    await changed()
    await end('reject')
    expect(told).toBe('down')
    expect(load).toHaveBeenCalledTimes(2)
    await end()
  })

  it('a read of an earlier filter that never answers does not hold the changes back', async () => {
    const hung = slow(), now = slow()
    const { result, rerender } = renderHook(({ load }) => useChangeReload(load, 'certificate'), { initialProps: { load: hung.load } })
    await act(async () => { result.current() })
    rerender({ load: now.load })
    await act(async () => { result.current() })
    await changed()
    await changed()
    expect(now.load).toHaveBeenCalledTimes(1)
    await now.end()
    expect(now.load).toHaveBeenCalledTimes(2)
    // The first one answering at last changes nothing
    await changed()
    await hung.end()
    expect(now.load).toHaveBeenCalledTimes(2)
    await now.end()
    expect(now.load).toHaveBeenCalledTimes(3)
    expect(hung.load).toHaveBeenCalledTimes(1)
  })

  it('the read that follows is the one of the filters of now; a page left reads no more', async () => {
    const before = slow(), after = slow()
    const { rerender, unmount } = renderHook(({ load }) => useChangeReload(load, 'certificate'), { initialProps: { load: before.load } })
    await changed()
    rerender({ load: after.load })
    await changed()
    await before.end()
    expect(before.load).toHaveBeenCalledTimes(1)
    expect(after.load).toHaveBeenCalledTimes(1)
    await changed()
    unmount()
    await after.end()
    expect(after.load).toHaveBeenCalledTimes(1)
  })
})

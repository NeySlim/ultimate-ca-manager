import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { lazyWithRetry } from '../pages'

describe('lazyWithRetry prefetch', () => {
  const reload = vi.fn()
  const original = window.location
  beforeEach(() => {
    reload.mockClear()
    Object.defineProperty(window, 'location', { configurable: true, value: { ...original, reload } })
  })
  afterEach(() => { Object.defineProperty(window, 'location', { configurable: true, value: original }) })

  it('a failed prefetch is silent: no reload, no rejection, no flag set', async () => {
    const Page = lazyWithRetry(() => Promise.reject(new Error('404')))
    await expect(Page.prefetch()).resolves.toBeUndefined()
    expect(reload).not.toHaveBeenCalled()
    expect(sessionStorage.getItem('chunk_reload')).toBeNull()
  })

  it('a click path (preload) still reloads once on failure', async () => {
    const Page = lazyWithRetry(() => Promise.reject(new Error('404')))
    await Page.preload().catch(() => {})
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('a successful prefetch loads the chunk once', async () => {
    const fn = vi.fn(() => Promise.resolve({ default: () => null }))
    const Page = lazyWithRetry(fn)
    await Page.prefetch()
    expect(fn).toHaveBeenCalledTimes(1)
  })
})

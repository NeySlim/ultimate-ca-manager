import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { lazyWithRetry } from '../pages'

describe('lazyWithRetry prefetch', () => {
  const reload = vi.fn()
  const original = window.location
  beforeEach(() => {
    reload.mockClear()
    sessionStorage.clear()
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

  it('code that never loads reloads once, not in a loop, and the error is left to the page', async () => {
    const failing = () => Promise.reject(new Error('404'))
    // Each call stands for the next page load, or for a second chunk of the same page
    for (let i = 0; i < 4; i += 1) await expect(lazyWithRetry(failing).preload()).rejects.toThrow('404')
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('a later failure, past the pause, may reload again', async () => {
    sessionStorage.setItem('chunk_reload', String(Date.now() - 61_000))
    await lazyWithRetry(() => Promise.reject(new Error('404'))).preload().catch(() => {})
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('a failure the second try mends does not reload', async () => {
    const fn = vi.fn().mockRejectedValueOnce(new Error('reset')).mockResolvedValue({ default: () => null })
    await lazyWithRetry(fn).preload()
    expect(reload).not.toHaveBeenCalled()
    expect(fn).toHaveBeenCalledTimes(2)
  })

  it('a successful prefetch loads the chunk once', async () => {
    const fn = vi.fn(() => Promise.resolve({ default: () => null }))
    const Page = lazyWithRetry(fn)
    await Page.prefetch()
    expect(fn).toHaveBeenCalledTimes(1)
  })
})

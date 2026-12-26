import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { ErrorBoundary } from '../ErrorBoundary'

const Broken = () => { throw new Error('boom') }

describe('the error screen reloads by itself without looping', () => {
  const reload = vi.fn()
  const original = window.location
  beforeEach(() => {
    vi.useFakeTimers()
    vi.spyOn(console, 'error').mockImplementation(() => {})
    reload.mockClear()
    sessionStorage.clear()
    Object.defineProperty(window, 'location', { configurable: true, value: { ...original, reload } })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    Object.defineProperty(window, 'location', { configurable: true, value: original })
  })
  const open = async (...answers) => {
    const fetch = vi.fn()
    answers.forEach((ok) => fetch.mockImplementationOnce(async () => ({ ok })))
    vi.stubGlobal('fetch', fetch.mockImplementation(async () => ({ ok: true })))
    const view = render(<ErrorBoundary><Broken /></ErrorBoundary>)
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000) })
    return view
  }

  it('the service up all along: one reload, then the error stays with its button', async () => {
    (await open()).unmount()
    expect(reload).toHaveBeenCalledTimes(1)
    await open()
    expect(reload).toHaveBeenCalledTimes(1)
    expect(screen.queryByText(/reconnect|Service is back/)).toBeNull()
    act(() => screen.getByRole('button', { name: 'Try Again' }).click())
    expect(reload).toHaveBeenCalledTimes(2)
  })

  it.each(['getItem', 'setItem'])('no storage (%s refused): the error stays, no reload', async (method) => {
    vi.spyOn(Storage.prototype, method).mockImplementation(() => { throw new Error('refused') })
    await open()
    expect(reload).not.toHaveBeenCalled()
    expect(screen.queryByText(/reconnect|Service is back/)).toBeNull()
  })

  it('the service back after an outage: reloaded, even right after another reload', async () => {
    (await open()).unmount()
    await open(false, false)
    expect(reload).toHaveBeenCalledTimes(2)
  })
})

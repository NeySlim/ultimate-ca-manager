import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const spies = vi.hoisted(() => ({ prefetch: {} }))
vi.mock('../pages', async () => {
  const { MODULES } = await import('../registry')
  const pages = {}
  for (const m of MODULES) {
    spies.prefetch[m.id] = vi.fn()
    pages[m.id] = { prefetch: spies.prefetch[m.id] }
  }
  return { pages, lazyWithRetry: (f) => f, GuidePage: {} }
})

import { prefetchModule, prefetchMenuAtIdle } from '../prefetch'
import { ROLES, canFor } from '../../components/shell/__tests__/shellTestUtils'
import { PinnedModules } from '../../components/shell/PinnedModules'
import { MODULES } from '../registry'

const started = () => Object.entries(spies.prefetch).filter(([, f]) => f.mock.calls.length).map(([id]) => id)

beforeEach(() => {
  vi.useFakeTimers()
  Object.values(spies.prefetch).forEach(f => f.mockClear())
  delete window.requestIdleCallback
})
afterEach(() => {
  vi.useRealTimers()
  delete navigator.connection
})

describe('menu prefetch', () => {
  it('starts nothing before the idle schedule runs, then every visible page for an admin', () => {
    const cancel = prefetchMenuAtIdle(canFor(ROLES.admin))
    expect(started()).toEqual([])
    vi.advanceTimersByTime(60000)
    expect(started().length).toBe(MODULES.length)
    cancel()
  })

  it('a viewer gets no chunk of a page absent from its menu', () => {
    const can = canFor(ROLES.viewer)
    prefetchMenuAtIdle(can)
    vi.advanceTimersByTime(60000)
    const visible = MODULES.filter(m => m.guard === 'auth').map(m => m.id)
    expect(started().sort()).toEqual(visible.sort())
    expect(started()).not.toContain('settings')
    expect(prefetchModule('settings', can)).toBe(false)
  })

  it('does nothing on a data-saving connection, idle or hover', () => {
    navigator.connection = { saveData: true }
    prefetchMenuAtIdle(canFor(ROLES.admin))
    vi.advanceTimersByTime(60000)
    expect(prefetchModule('settings', canFor(ROLES.admin))).toBe(false)
    expect(started()).toEqual([])
  })

  it('cancel stops the queue', () => {
    const cancel = prefetchMenuAtIdle(canFor(ROLES.admin))
    vi.advanceTimersByTime(250)
    cancel()
    const n = started().length
    vi.advanceTimersByTime(60000)
    expect(started().length).toBe(n)
  })

  it('uses requestIdleCallback when present', () => {
    window.requestIdleCallback = vi.fn((fn) => setTimeout(fn, 0))
    prefetchMenuAtIdle(canFor(ROLES.admin))
    expect(window.requestIdleCallback).toHaveBeenCalled()
    delete window.requestIdleCallback
  })

  it('hovering a pinned entry starts its chunk', () => {
    const { container } = render(
      <MemoryRouter><PinnedModules pins={['settings']} activeId="" can={canFor(ROLES.admin)} /></MemoryRouter>)
    act(() => { container.querySelector('[data-module="settings"]').dispatchEvent(new MouseEvent('mouseover', { bubbles: true })) })
    expect(started()).toEqual(['settings'])
  })
})

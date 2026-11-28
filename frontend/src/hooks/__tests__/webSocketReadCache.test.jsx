/**
 * The tab hears of other changes only through its socket: while it is down nothing is shown from
 * memory (the events of that time are lost), and a reconnection forgets everything kept.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, act } from '@testing-library/react'
import { beginRead, keepRead, peekRead, setReadAccount } from '../../lib/sharedRequest'

const socketHandlers = new Map()
const fakeSocket = {
  on: (evt, cb) => { socketHandlers.set(evt, cb) },
  emit: vi.fn(),
  disconnect: vi.fn(),
  connected: false,
  active: true,
  io: { on: vi.fn() },
}
vi.mock('socket.io-client', () => ({ io: vi.fn(() => fakeSocket) }))

vi.mock('../../contexts/NotificationContext', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn() }),
  NotificationProvider: ({ children }) => children,
}))
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: true }),
  AuthProvider: ({ children }) => children,
}))

import { WebSocketProvider, useWebSocket } from '../useWebSocket'

let socketApi = null
function Probe() {
  socketApi = useWebSocket()
  return null
}

const remember = () => keepRead(beginRead('/cas'), { data: [1] })

describe('the socket and the read memory', () => {
  beforeEach(() => {
    socketHandlers.clear()
    vi.useFakeTimers()
    setReadAccount({ key: 'alice', grant: 'admin' })
    render(<WebSocketProvider><Probe /></WebSocketProvider>)
  })
  afterEach(() => vi.useRealTimers())

  it('never shows what was read before the first connection', () => {
    remember()
    expect(peekRead('/cas')).toBeUndefined()
    act(() => { socketHandlers.get('connect')() })
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('an event of another author forgets its resource at once, before the reload is announced', () => {
    act(() => { socketHandlers.get('connect')() })
    remember()
    const announced = vi.fn()
    window.addEventListener('ucm:data-changed', announced)
    act(() => { socketHandlers.get('event')({ type: 'ca.updated', data: { name: 'x' } }) })
    expect(peekRead('/cas')).toBeUndefined()
    expect(announced).not.toHaveBeenCalled()
    act(() => { vi.advanceTimersByTime(300) })
    expect(announced).toHaveBeenCalled()
    window.removeEventListener('ucm:data-changed', announced)
  })

  it('an event heard while the toasts are muted still forgets its resource, without a reload', () => {
    act(() => { socketHandlers.get('connect')() })
    remember()
    const announced = vi.fn()
    window.addEventListener('ucm:data-changed', announced)
    act(() => { socketApi.muteToasts(3000) })
    act(() => { socketHandlers.get('event')({ type: 'ca.updated', data: { name: 'x' } }) })
    expect(peekRead('/cas')).toBeUndefined()
    act(() => { vi.advanceTimersByTime(300) })
    expect(announced).not.toHaveBeenCalled()
    window.removeEventListener('ucm:data-changed', announced)
  })

  it('shows nothing while the socket is down, and forgets everything at the reconnection', () => {
    act(() => { socketHandlers.get('connect')() })
    remember()
    act(() => { socketHandlers.get('disconnect')('transport close') })
    expect(peekRead('/cas')).toBeUndefined()
    act(() => { socketHandlers.get('connect')() })
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('shows nothing after a refused handshake', () => {
    act(() => { socketHandlers.get('connect')() })
    remember()
    act(() => { socketHandlers.get('connect_error')(new Error('refused')) })
    expect(peekRead('/cas')).toBeUndefined()
  })
})

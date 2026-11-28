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

import { WebSocketProvider } from '../useWebSocket'

const remember = () => keepRead(beginRead('/cas'), { data: [1] })

describe('the socket and the read memory', () => {
  beforeEach(() => {
    socketHandlers.clear()
    vi.useFakeTimers()
    setReadAccount({ key: 'alice', grant: 'admin' })
    render(<WebSocketProvider><div /></WebSocketProvider>)
  })
  afterEach(() => vi.useRealTimers())

  it('shows nothing before the first connection, then what was read', () => {
    remember()
    expect(peekRead('/cas')).toBeUndefined()
    act(() => { socketHandlers.get('connect')() })
    expect(peekRead('/cas')).toEqual({ data: [1] })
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

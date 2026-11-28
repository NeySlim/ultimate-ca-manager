/**
 * The reads the tab keeps belong to the account and the rights /auth/verify gave: a sign-out, a
 * lock, another account or other rights, and a session found gone, forget them.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'
import { AuthProvider, useAuth } from '../AuthContext'
import { authService } from '../../services/auth.service'
import { beginRead, keepRead, peekRead, setLiveEvents } from '../../lib/sharedRequest'
import { clearSharedLock, clearUnconfirmedLock, takeJustLocked, takeSignedOut } from '../../lib/sessionLock'

vi.mock('../../services/auth.service', () => ({
  authService: { getCurrentUser: vi.fn(), login: vi.fn(), logout: vi.fn(), lock: vi.fn() },
}))
vi.mock('../../services/account.service', () => ({
  accountService: { getPreferences: vi.fn().mockResolvedValue({ data: {} }) },
}))

const verified = (username, permissions = ['read:certificates']) => ({
  data: { authenticated: true, user: { id: username.length, username, role: 'operator' }, permissions, auth_method: 'password' },
})

let auth
function Probe() {
  auth = useAuth()
  return <span data-testid="who">{auth.user?.username || ''}</span>
}

async function signedIn(username = 'alice') {
  authService.getCurrentUser.mockResolvedValue(verified(username))
  render(<AuthProvider><Probe /></AuthProvider>)
  await waitFor(() => expect(screen.getByTestId('who').textContent).toBe(username))
}

function remember(value) {
  keepRead(beginRead('/cas'), { data: [value] })
  expect(peekRead('/cas')).toEqual({ data: [value] })
}

describe('AuthContext and the read memory', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    clearSharedLock()
    clearUnconfirmedLock()
    takeJustLocked()
    takeSignedOut()
    setLiveEvents(true)
    authService.logout.mockResolvedValue({})
    authService.lock.mockResolvedValue({})
  })

  it('a sign-out then another account: nothing of the first one is shown', async () => {
    await signedIn('alice')
    remember('alice')
    await act(async () => { await auth.logout() })
    authService.login.mockResolvedValue({ data: { user: { id: 3, username: 'bob' }, permissions: ['read:certificates'] } })
    await act(async () => { await auth.login('bob', 'pw') })
    expect(screen.getByTestId('who').textContent).toBe('bob')
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('a sign-out forgets, even when the same account signs in again', async () => {
    await signedIn('alice')
    remember('alice')
    await act(async () => { await auth.logout() })
    authService.login.mockResolvedValue(verified('alice'))
    await act(async () => { await auth.login('alice', 'pw') })
    expect(screen.getByTestId('who').textContent).toBe('alice')
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('a lock forgets at once', async () => {
    authService.lock.mockReturnValue(new Promise(() => {}))
    await signedIn('alice')
    remember('alice')
    act(() => { auth.lock() })
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('other rights from /auth/verify forget; the same rights keep', async () => {
    await signedIn('alice')
    remember('alice')
    await act(async () => { await auth.checkSession() })
    expect(peekRead('/cas')).toEqual({ data: ['alice'] })
    authService.getCurrentUser.mockResolvedValue(verified('alice', ['read:certificates', 'write:certificates']))
    await act(async () => { await auth.checkSession() })
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('another account from /auth/verify (session replaced) forgets', async () => {
    await signedIn('alice')
    remember('alice')
    authService.getCurrentUser.mockResolvedValue(verified('bob'))
    await act(async () => { await auth.checkSession() })
    expect(screen.getByTestId('who').textContent).toBe('bob')
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('a session /auth/verify finds gone forgets', async () => {
    await signedIn('alice')
    remember('alice')
    authService.getCurrentUser.mockResolvedValue({ data: { authenticated: false } })
    await act(async () => { await auth.checkSession() })
    expect(peekRead('/cas')).toBeUndefined()
  })
})
